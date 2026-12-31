"""Package, run by SSH or check the same Intel suite against trusted Mac observations."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile
import zipfile

from evidence import CURRENT, strict_json, member_bytes, read_regular, same

from chips import (
    ARM,
    EXAMPLES,
    INTEL,
    bundle,
    case_source,
    image,
    pc_execute,
    receiver,
    require,
    sha,
    verify,
    verify_receiver,
)
from package import DISTRIBUTION_FILES, HEADER, VERSION, catalog, copy_resources, write_zip

# Frozen order, argument lists, stdin bytes and expected exits from the
# independently rerun 102-invocation plan. Results and timings are excluded.
PLAN_SHA256 = "92b800e1f27d87c7ec46965006760886fd17e4d09f59507243b8c13b18b9761f"
# The same wrong answer on both machines must still fail. Pin deterministic
# 0.2.3 outcomes separately from invocations. Decoder rows vary by host.
ANSWERS_SHA256 = "226dda21d95e6b5bf90c7dc1e1e9c7b6601f8322d1d5f3e856bae4f9edbc05e8"


def inventory(snapshot):
    shared = {"frames.bin": "3307fb266424d2af3f01e5b385ae40a916f669e9a286d62e5263e041bc908fc4"}
    shared.update(
        {
            Path(name).name + ".pep": sha(case_source(name).read_bytes())
            for name in (*EXAMPLES, "scopes")
        }
    )
    for target, suffix in ((ARM, ""), (INTEL, ".exe")):
        chip = snapshot[target]
        binaries = {"pepola" + suffix} | {
            name.replace("/", "_") + opt + suffix
            for name in (*EXAMPLES, "decoder", "scopes")
            if name != "scene/motion"
            for opt in ("0", "2")
        }
        files, sizes = chip["files"], chip["file_bytes"]
        require(
            files.keys() == sizes.keys() == binaries | shared.keys()
            and all(type(n) is int and 0 < n <= 16 * 1024 * 1024 for n in sizes.values())
            and all(type(v) is str and re.fullmatch("[0-9a-f]{64}", v) for v in files.values())
            and files["pepola" + suffix] == chip["compiler_sha256"]
            and all(files[k] == v for k, v in shared.items()),
            "chip file inventory mismatch",
        )
        require(
            same([chip["planned_cases"], chip["compiler_cases"]], [102, 26]),
            "incorrect suite inventory",
        )
    require(
        snapshot[ARM]["compiler_sha256"] == snapshot["compiler_sha256"]
        and all(
            snapshot[ARM]["file_bytes"][name] == snapshot[INTEL]["file_bytes"][name]
            for name in shared
        ),
        "different shared fixtures or compiler",
    )
    require(
        snapshot[ARM]["processor"].startswith("Apple ")
        and snapshot[ARM]["os"].startswith("macOS ")
        and re.fullmatch("[0-9a-f]{64}", snapshot[INTEL]["bundle_sha256"]),
        "missing hardware identity",
    )


def plan(snapshot):
    """Keep the cases and answers under Mac control. A returned report supplies observations only."""
    mac, pc = snapshot[ARM], snapshot[INTEL]
    inventory(snapshot)
    require(mac["executed"] is True and len(mac["runs"]) == 102, "need a full Mac run")
    require(
        all(
            "arguments" in r
            and type(r["arguments"]) is list
            and all(type(a) is str for a in r["arguments"])
            and ("input" not in r or type(r["input"]) is str)
            for r in mac["runs"]
        )
        and sum(r["binary"] == "pepola" for r in mac["runs"]) == 26,
        "incomplete or repeated suite",
    )
    mac_cases, cases, answers = [], [], []
    for row in mac["runs"]:
        name = row["binary"] + ".exe"
        require(name in pc["files"], name)
        case = {k: row[k] for k in ("arguments", "exit", "input") if k in row}
        mac_cases.append({"binary": row["binary"], **case})
        cases.append({"binary": name, **case})
        answers.append(None if name in ("decoder0.exe", "decoder2.exe") else row["result"])
    require(
        sha(json.dumps(mac_cases, sort_keys=True, separators=(",", ":")).encode()) == PLAN_SHA256,
        "invocation plan changed",
    )
    require(
        sha(json.dumps(answers, sort_keys=True, separators=(",", ":")).encode()) == ANSWERS_SHA256,
        "deterministic answers changed",
    )
    verify(mac, mac_cases, answers, ARM)
    return cases, answers


def create(snapshot, built, output):
    cases, _ = plan(snapshot)
    pc = snapshot[INTEL]
    directory = built / INTEL
    for name, digest in pc["files"].items():
        require(Path(name).name == name and "\\" not in name, "invalid file name")
        path = directory / name
        require(path.is_file() and not path.is_symlink(), name)
        require(
            path.stat().st_size == pc["file_bytes"][name] and sha(path.read_bytes()) == digest, name
        )
        if name.endswith(".exe"):
            image(path, INTEL)
    payload = bundle(directory, cases, pc["files"])
    script = receiver(payload, disk=True)
    require(sha(payload) == pc["bundle_sha256"], "suite differs from the SSH test payload")
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"PePoLa-{VERSION}-intel-checks.zip"
    require(not destination.exists() and not destination.is_symlink(), "choose a fresh output path")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        (stage / "tests.zip").write_bytes(payload)
        (stage / "verify.ps1").write_bytes(script.encode("ascii"))
        copy_resources(stage, DISTRIBUTION_FILES)
        (stage / "START.md").write_text(
            f"""{HEADER}

# PePoLa {VERSION} Intel verification

[MIT License](LICENSE)

Extract the outer archive to a new writable folder on the intended Intel x64 Windows PC.
Keep `tests.zip` intact. Use 64-bit Windows PowerShell 5.1 or newer in that folder.
If local policy permits running the script, run `.\\verify.ps1`. No network, installer,
compiler toolchain or administrator access is needed.

The script checks CPU identity and hashes, runs {len(cases)} invocations, then removes its
scratch directory. It leaves a new `result.json` beside the script. That file includes
processor and OS versions, test outputs, hashes and memory observations. Keep it private.
The script refuses to overwrite an earlier result. Use a fresh folder for another run.

A result file alone does not establish a pass. Compare the returned file with the
trusted Mac source snapshot using `python3 -B verification/pc_suite.py check PATH_TO_RESULT`.
Review the processor name and the two decoder measurements. This check never modifies the
source or the published evidence. An interrupted run can leave a temporary directory.
""",
            encoding="utf-8",
        )
        names = ["tests.zip", "verify.ps1", "START.md", *DISTRIBUTION_FILES]
        (stage / "SHA256SUMS").write_bytes(catalog(stage, names))
        write_zip(stage, names + ["SHA256SUMS"], destination)


def read_payload(snapshot, archive):
    plan(snapshot)
    # Only the payload recorded by this trusted checkout may reach a PC.
    # Use the local receiver and ignore any script bundled in the outer ZIP.
    raw = read_regular(archive, 20 * 1024 * 1024)
    member = f"PePoLa-{VERSION}-intel-checks/tests.zip"
    with zipfile.ZipFile(BytesIO(raw)) as z:
        require(z.namelist().count(member) == 1, "missing or repeated PC payload")
        require(z.getinfo(member).file_size <= 16 * 1024 * 1024, "payload too large")
        payload = member_bytes(z, z.getinfo(member), 16 * 1024 * 1024)
    require(sha(payload) == snapshot[INTEL]["bundle_sha256"], "wrong PC payload")
    return payload


def compare(snapshot, report):
    cases, answers = plan(snapshot)
    pc = snapshot[INTEL]
    verify_receiver(report, pc["bundle_sha256"], pc["files"])
    if "executed" in report:
        require(
            report["executed"] is True and report["bundle_sha256"] == report["archive"],
            "incomplete Intel archive",
        )
    require("Intel" in report["processor"], "processor identity")
    require("Windows" in report["os"], "expected a Windows report")
    verify(report, cases, answers, INTEL)
    return {
        "tool_version": snapshot["tool_version"],
        "compiler_sha256": pc["files"]["pepola.exe"],
        "powershell": report["powershell"],
        "lf_records": report["lf_records"],
        "processor": report["processor"],
        "os": report["os"],
        "matched": len(cases),
        "archive": report["archive"],
        "cleaned": report["cleaned"],
        "decoders": [
            r["result"]
            for r, expected in zip(report["runs"], answers, strict=True)
            if expected is None
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("make", help="use the directory retained with chips.py --keep")
    make.add_argument("--built", required=True, type=Path)
    make.add_argument("--output", required=True, type=Path)
    connect = sub.add_parser(
        "connect", help="run a matching test archive on the intended PC by SSH"
    )
    connect.add_argument("--pc", required=True, help="trusted SSH alias")
    connect.add_argument("archive", type=Path, help="Intel check archive")
    connect.add_argument(
        "--report", type=Path, help="new file for the complete verified observations"
    )
    check = sub.add_parser(
        "check", help="compare a returned JSON file to the trusted local evidence"
    )
    check.add_argument("result", type=Path)
    args = parser.parse_args()
    snapshot = strict_json((CURRENT / "chips.json").read_bytes())
    if args.action == "make":
        create(snapshot, args.built, args.output)
    elif args.action == "connect":
        if args.report:
            require(
                args.report.parent.is_dir()
                and not args.report.exists()
                and not args.report.is_symlink(),
                "use an unused file in an existing directory for the report",
            )
        payload = read_payload(snapshot, args.archive)
        report = pc_execute(payload, snapshot[INTEL]["files"], args.pc)
        result = compare(snapshot, report)
        if args.report:
            with args.report.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
                stream.write("\n")
        print(json.dumps(result, indent=2))
    else:
        raw = read_regular(args.result, 2 * 1024 * 1024)
        print(json.dumps(compare(snapshot, strict_json(raw)), indent=2))


if __name__ == "__main__":
    main()
