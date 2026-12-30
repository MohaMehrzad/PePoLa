"""Local macOS-only check of the PowerShell transport, never Intel evidence."""

from evidence import provenance

import base64
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import chips


def mac_inventory(text):
    # Replace only the inventory gate. The actual PC verifier still requires
    # GenuineIntel from both Windows CIM and the independently compiled driver.
    start = text.index("$cpu = Get-CimInstance")
    end = text.index("if ($disk)")
    local = """$arch=[Runtime.InteropServices.RuntimeInformation]::ProcessArchitecture.ToString()
if (!$IsMacOS -or $arch -ne 'Arm64') { throw 'Mac ARM required' }
$cpu = @{Name=$arch}
"""
    return text[:start] + local + text[end:]


def require_rejected(callback):
    try:
        callback()
    except ValueError:
        return
    raise ValueError("unexpected acceptance")


def validate(report, payload, files, cases, answers):
    chips.verify_receiver(report, chips.sha(payload), files)
    chips.require(report["processor"] == "Arm64", "expected the Mac")
    require_rejected(lambda: chips.verify(report, cases, answers, chips.INTEL))
    require_rejected(
        lambda: chips.verify_receiver({**report, "cleaned": False}, chips.sha(payload), files)
    )
    # The optimization levels have the same semantic answers. A duplicated
    # block must still fail even if the records have been renumbered.
    repeated = copy.deepcopy(report)
    split = next(i for i, case in enumerate(cases) if case["binary"] == "decoder2")
    repeated["runs"][split : 2 * split] = copy.deepcopy(report["runs"][:split])
    require_rejected(lambda: chips.verify(repeated, cases, answers, chips.ARM))
    for index in range(split, 2 * split):
        repeated["runs"][index]["index"] = index
    require_rejected(lambda: chips.verify(repeated, cases, answers, chips.ARM))
    wrong_order = copy.deepcopy(report)
    wrong_order["runs"][1]["index"] = 2
    require_rejected(lambda: chips.verify(wrong_order, cases, answers, chips.ARM))
    bad = copy.deepcopy(report)
    bad["runs"][1]["result"]["ok"] = 1
    require_rejected(lambda: chips.verify(bad, cases, answers, chips.ARM))
    bad["runs"].pop()
    require_rejected(lambda: chips.verify(bad, cases, answers, chips.ARM))
    chips.verify(report, cases, answers, chips.ARM)


def main():
    shell = Path(sys.argv[1]).resolve()
    env = dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off")
    chips.run(chips.ROOT / "pepola", "--version")
    with tempfile.TemporaryDirectory(prefix="pepola-transport-") as name:
        directory = Path(name)
        files, cases, answers = chips.make_suite(directory, chips.ARM)
        payload = chips.bundle(directory, cases, files)
        script = mac_inventory(chips.receiver(payload))
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        args = [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
        env["TMPDIR"] = name
        for corrupt in (True, False):
            data = payload[:-1] if corrupt else payload
            run = subprocess.run(
                args, input=base64.b64encode(data), env=env, capture_output=True, timeout=120
            )
            chips.require(not list(directory.glob("pepola-*")), "left a transport directory")
            if corrupt:
                chips.require(
                    run.returncode and b"Transfer mismatch" in run.stderr,
                    ("corrupt payload was not rejected by hash", run.stderr[:600]),
                )
                continue
            chips.require(not run.returncode, run.stderr[:1600])
            validate(json.loads(run.stdout), payload, files, cases, answers)

        folder = directory / "offline kit"
        folder.mkdir()
        local_payload = chips.bundle(directory, cases, files)
        local_text = chips.receiver(local_payload, disk=True)
        chips.require(local_payload == payload, "different cases on disk")
        receiver = folder / "verify.ps1"
        receiver.write_bytes(mac_inventory(local_text).encode("ascii"))
        returned = folder / "result.json"
        args = [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", receiver]
        for mode in ("corrupt", "good", "existing"):
            (folder / "tests.zip").write_bytes(payload[:-1] if mode == "corrupt" else payload)
            run = subprocess.run(args, input=b"", env=env, capture_output=True, timeout=120)
            chips.require(not list(directory.glob("pepola-*")), "left a file receiver directory")
            if mode == "corrupt":
                chips.require(
                    run.returncode and b"Transfer mismatch" in run.stderr, run.stderr[:600]
                )
                chips.require(not returned.exists(), "corrupt transfer created a result")
            elif mode == "good":
                chips.require(not run.returncode, run.stderr[:1600])
                good = returned.read_bytes()
                validate(json.loads(good), payload, files, cases, answers)
            else:
                chips.require(
                    run.returncode and b"Use a fresh folder" in run.stderr, run.stderr[:600]
                )
                chips.require(returned.read_bytes() == good, "overwrote result")
        print(
            json.dumps(
                {
                    **provenance(),
                    "powershell": json.loads(good)["powershell"],
                    "transport_only": True,
                    "platform": "macOS arm64",
                    "corrupt_rejected": True,
                    "cases": len(cases),
                    "file_cases": len(cases),
                    "same_payload": True,
                    "existing_preserved": True,
                    "invalid_records_rejected": True,
                    "replayed_block_rejected": True,
                    "cleaned": True,
                }
            )
        )


if __name__ == "__main__":
    main()
