"""Check both freshly built kit ZIPs and exercise the Mac verifiers on disposable copies."""

import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import zipfile

from evidence import member_bytes, regular, provenance

from chips import ARM, EXAMPLES, HERE, INTEL, ROOT, image, require, sha
from package import KIT_RESOURCES, VERSION, catalog, quickstart


def extract_checked(directory, target, report, scratch):
    suffix = ".exe" if target == INTEL else ""
    name = f"PePoLa-{VERSION}-{target}"
    src = directory / (name + ".zip")
    base = scratch / name
    files = report[target]["files"]
    # Compare every byte with the trusted compiler run and the local kit scripts.
    expected = {
        "pepola" + suffix: files["pepola" + suffix],
        "checks/decoder" + suffix: files["decoder2" + suffix],
        "checks/frames.bin": files["frames.bin"],
        "checks/scopes" + suffix: files["scopes2" + suffix],
        "checks/scopes.pep": files["scopes.pep"],
        "verify.ps1": sha((HERE / "verify.ps1").read_bytes()),
        "checks/boundaries.pep": sha((HERE / "boundaries.pep").read_bytes()),
        "START.md": sha(quickstart(target, report[target]["executed"]).encode()),
        **{name: sha((ROOT / name).read_bytes()) for name in KIT_RESOURCES[target]},
    }
    if target == ARM:
        expected["verify.sh"] = sha((HERE / "verify.sh").read_bytes())
    for example in EXAMPLES:
        expected["examples/" + example + ".pep"] = files[Path(example).name + ".pep"]
        if example != "scene/motion":
            label = example.split("/")[0]
            expected["bin/" + label + suffix] = files[example.replace("/", "_") + "2" + suffix]

    regular(src, 64 * 1024 * 1024)
    with zipfile.ZipFile(src) as archive:
        names = sorted([*expected, "SHA256SUMS"])
        require(archive.namelist() == [name + "/" + n for n in names], "wrong kit inventory")
        for item in names:
            full = name + "/" + item
            info = archive.getinfo(full)
            require(info.file_size <= 8 * 1024 * 1024, item)
            raw = member_bytes(archive, info, 8 * 1024 * 1024)
            mode = info.external_attr >> 16
            executable = item not in KIT_RESOURCES[target] and not item.endswith(
                (".pep", ".md", ".ps1", ".bin", "SHA256SUMS")
            )
            require(mode == (0o100755 if executable else 0o100644), ("mode", item))
            require(item == "SHA256SUMS" or sha(raw) == expected[item], item)
            path = base / item
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            path.chmod(mode & 0o777)
            if executable and item != "verify.sh":
                image(path, target)
        require(
            (base / "SHA256SUMS").read_bytes() == catalog(base, expected),
            "incorrect internal hashes",
        )
    return base, {"zip_sha256": sha(src.read_bytes()), "checked_files": len(expected)}


def test_mac(base, pwsh):
    commands = {
        "shell": [base / "verify.sh"],
        "powershell": [
            pwsh,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            base / "verify.ps1",
        ],
    }
    manifest = base / "SHA256SUMS"
    original = manifest.read_bytes()
    lines = original.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.endswith(b"  bin/ticks\n"))
    binary = base / "bin/ticks"
    intact = binary.read_bytes()
    artwork = base / "brand/PePoLa/Editor/pep.svg"
    art = artwork.read_bytes()
    art_line = next(line for line in lines if line.endswith(b"  brand/PePoLa/Editor/pep.svg\n"))
    env = dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off")
    results = {}
    for case, contents, program, icon in [
        ("intact", original, intact, art),
        ("missing_file_and_line", b"".join(lines[:index] + lines[index + 1 :]), None, art),
        ("repeated_member", original + lines[index], intact, art),
        ("reordered_members", b"".join(lines[::-1]), intact, art),
        ("damaged_file", original, intact[:-1], art),
        ("missing_art_and_line", original.replace(art_line, b""), intact, None),
        ("damaged_art", original, intact, art[:-1]),
        ("restored", original, intact, art),
    ]:
        manifest.write_bytes(contents)
        if program is not None:
            binary.write_bytes(program)
            binary.chmod(0o755)
        else:
            binary.unlink()
        if icon is None:
            artwork.unlink()
        else:
            artwork.write_bytes(icon)
        results[case] = {}
        for verifier, command in commands.items():
            p = subprocess.run(command, cwd=base, capture_output=True, timeout=60, env=env)
            ok = case in ("intact", "restored")
            require((p.returncode == 0) == ok, (case, verifier, p.returncode, p.stderr[:300]))
            if not ok:
                # A crash, missing tool, or unrelated script error cannot pass a negative case.
                if verifier == "shell":
                    reason = {
                        "damaged_file": b"bin/ticks: FAILED",
                        "damaged_art": b"brand/PePoLa/Editor/pep.svg: FAILED",
                    }.get(case, b"Kit manifest must list every expected file exactly once in order")
                else:
                    reason = {
                        "damaged_file": b"Hash mismatch for bin/ticks",
                        "damaged_art": b"Hash mismatch for brand/PePoLa/Editor/pep.svg",
                        "missing_file_and_line": b"Kit manifest is incomplete",
                        "missing_art_and_line": b"Kit manifest is incomplete",
                    }.get(case, b"Unexpected, repeated or unordered kit member")
                require(
                    p.returncode == 1 and reason in p.stdout + p.stderr,
                    (case, verifier, p.returncode, p.stderr[:300]),
                )
            if ok and verifier == "powershell":
                data = json.loads(p.stdout)
                require(
                    data["tests"] == 31
                    and data["scopeTests"] == 3
                    and data["boundaryTests"] == 3
                    and data["binaries"] == 10
                    and data["frames"]["rows"] == 11276,
                    "kit results",
                )
            if ok and verifier == "shell":
                require(b"Verified the Apple silicon kit" in p.stdout, "shell verification")
            results[case][verifier] = p.returncode
    return results


def local_builds(base, pwsh):
    command = [pwsh, "-NoProfile", "-NonInteractive", "-File", base / "verify.ps1", "-Build"]
    p = subprocess.run(
        command,
        cwd=base,
        capture_output=True,
        timeout=300,
        env=dict(os.environ, POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off"),
    )
    require(p.returncode == 0, ("local builds", p.stderr[:500]))
    return json.loads(p.stdout)


def build_results(data, target, report):
    """Compare semantic output by program and optimization, independent of image bytes."""
    chip = report[target]
    require(
        data["tool_version"] == VERSION
        and data["processor"] == chip["processor"]
        and data["compiler_sha256"] == chip["compiler_sha256"]
        and (data["tests"], data["scopeTests"], data["boundaryTests"], data["binaries"])
        == (31, 3, 3, 10)
        and data["frames"]["cpu"] == ("Apple-arm64" if target == ARM else "GenuineIntel-x86_64")
        and data["frames"]["rows"] == data["frames"]["one_short"] == 11276,
        "kit run differs from chip record",
    )
    batch = data["local_build"]
    require(
        batch["invalidPathsRejected"] == 2
        and batch["cleaned"] is batch["lfStdoutAndStderr"] is batch["spacedPath"] is True
        and batch["extraValues"] == batch["byteComparisons"] == len(batch["builds"]) == 16,
        "incomplete native local build run",
    )
    results = {}
    for row in batch["builds"]:
        key = (row["program"], row["optimization"])
        require(
            key not in results and re.fullmatch("[0-9a-f]{64}", row["sha256"]), "build identity"
        )
        results[key] = (row["source_id"], row["value"], row["steps"])
    names = ("core", "scene", "packet", "blend", "magnitude", "norm", "snapshot", "tie")
    require(set(results) == {(n, opt) for n in names for opt in (0, 2)}, "missing build")
    require(all(results[n, 0] == results[n, 2] for n in names), "optimization difference")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pwsh", required=True, type=Path)
    parser.add_argument("--build", action="store_true", help="compile inside a fresh Mac kit")
    parser.add_argument(
        "--windows-report", type=Path, help="also compare an actual Windows -Build receipt"
    )
    args = parser.parse_args()
    if args.windows_report and not args.build:
        parser.error("--windows-report requires --build")
    report = json.loads((HERE / "results/chips.json").read_text())
    with tempfile.TemporaryDirectory(prefix="pepola kit ") as tmp:
        scratch = Path(tmp)
        base, mac = extract_checked(args.directory, ARM, report, scratch)
        _, windows = extract_checked(args.directory, INTEL, report, scratch)
        pwsh = args.pwsh.resolve(strict=True)
        local = {}
        if args.build:
            built = local_builds(base, pwsh)
            observed = build_results(built, ARM, report)
            local["mac_native_build"] = built
            if args.windows_report:
                regular(args.windows_report, 256 * 1024)
                raw = args.windows_report.read_bytes()
                evidence = json.loads(raw)
                require(
                    evidence["windows_kit_executed"] is True
                    and evidence["tool_version"] == VERSION
                    and evidence["compiler_sha256"] == report[INTEL]["compiler_sha256"]
                    and all(evidence[k] == v for k, v in windows.items()),
                    "Windows receipt does not match this kit",
                )
                pc = build_results(evidence["verified"], INTEL, report)
                require(pc == observed, "different local build results")
                local.update(windows_receipt_sha256=sha(raw), matched_local_builds=len(pc))
        results = test_mac(base, pwsh)
        print(
            json.dumps(
                {
                    **provenance(base / "pepola"),
                    "windows_compiler_sha256": report[INTEL]["files"]["pepola.exe"],
                    ARM: mac,
                    INTEL: windows,
                    "mac_verifiers": results,
                    "windows_kit_executed_here": False,
                    **local,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
