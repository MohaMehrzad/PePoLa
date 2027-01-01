"""Check both freshly built kit ZIPs and exercise the Mac verifiers on disposable copies."""

import argparse
from io import BytesIO
import json
import os
import re
from pathlib import Path
import subprocess
import tempfile
import zipfile

from evidence import CURRENT, strict_json, member_bytes, read_regular, provenance, same

from chips import (
    ARM,
    EXAMPLES,
    HERE,
    INTEL,
    LINUX_TARGETS,
    ROOT,
    image,
    require,
    sha,
    verify_decoder,
)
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
        "checks/boundaries.pep": sha((HERE / "boundaries.pep").read_bytes()),
        "checks/suites.jsonl": sha((HERE / "kit-suites.jsonl").read_bytes()),
        "START.md": sha(quickstart(target, report[target]["executed"]).encode()),
        **{name: sha((ROOT / name).read_bytes()) for name in KIT_RESOURCES[target]},
    }
    if target not in LINUX_TARGETS:
        expected["verify.ps1"] = sha((HERE / "verify.ps1").read_bytes())
    if target != INTEL:
        expected["verify.sh"] = sha((HERE / "verify.sh").read_bytes())
    for example in EXAMPLES:
        expected["examples/" + example + ".pep"] = files[Path(example).name + ".pep"]
        if example != "scene/motion":
            label = example.split("/")[0]
            expected["bin/" + label + suffix] = files[example.replace("/", "_") + "2" + suffix]

    snapshot = read_regular(src, 64 * 1024 * 1024)
    with zipfile.ZipFile(BytesIO(snapshot)) as archive:
        names = sorted([*expected, "SHA256SUMS"])
        require(archive.namelist() == [name + "/" + n for n in names], "wrong kit inventory")
        for item in names:
            full = name + "/" + item
            info = archive.getinfo(full)
            require(info.file_size <= 8 * 1024 * 1024, item)
            raw = member_bytes(archive, info, 8 * 1024 * 1024)
            mode = info.external_attr >> 16
            executable = item not in KIT_RESOURCES[target] and not item.endswith(
                (".pep", ".md", ".ps1", ".bin", ".jsonl", "SHA256SUMS")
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
    return base, {"zip_sha256": sha(snapshot), "checked_files": len(expected)}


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
    inventory = base / "checks/suites.jsonl"
    suites = inventory.read_bytes()
    wrong_suite = suites.replace(b'"test_cap"', b'"test_wrap"', 1)
    require(wrong_suite != suites, "missing suite fixture")
    relabeled = original.replace(sha(suites).encode(), sha(wrong_suite).encode())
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
        ("wrong_test_same_total", relabeled, intact, art),
        ("restored", original, intact, art),
    ]:
        manifest.write_bytes(contents)
        inventory.write_bytes(wrong_suite if case == "wrong_test_same_total" else suites)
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
                        "wrong_test_same_total": b"Unexpected test inventory or result",
                    }.get(case, b"Kit manifest must list every expected file exactly once in order")
                else:
                    reason = {
                        "damaged_file": b"Hash mismatch for bin/ticks",
                        "damaged_art": b"Hash mismatch for brand/PePoLa/Editor/pep.svg",
                        "missing_file_and_line": b"Kit manifest is incomplete",
                        "missing_art_and_line": b"Kit manifest is incomplete",
                        "wrong_test_same_total": b"Unexpected test inventory or result",
                    }.get(case, b"Unexpected, repeated or unordered kit member")
                require(
                    p.returncode == 1 and reason in p.stdout + p.stderr,
                    (case, verifier, p.returncode, p.stderr[:300]),
                )
            if ok and verifier == "powershell":
                data = strict_json(p.stdout)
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
    return strict_json(p.stdout)


def build_results(data, target, report):
    """Compare semantic output by program and optimization, independent of image bytes."""
    chip = report[target]
    verify_decoder(data["frames"], target)
    suites = (HERE / "kit-suites.jsonl").read_bytes()
    ids = [strict_json(line)["source_id"] for line in suites.splitlines()]
    require(len(ids) == 10, "kit test ledger")
    executed = chip.get("executed")
    require(type(executed) is bool, "missing chip execution status")
    if executed:
        runs = chip.get("runs")
        require(type(runs) is list, "missing chip runs")
        scene = next(
            (
                row["result"]
                for row in runs
                if isinstance(row, dict)
                and "result" in row
                and row.get("binary") == ("scene_main2" if target == ARM else "scene_main2.exe")
                and row.get("arguments") == ["--json", "4", "0.5"]
            ),
            None,
        )
        require(scene is not None, "missing scene result in chip record")
        processor_ok = type(chip.get("processor")) is str and data["processor"] == chip["processor"]
    else:
        mac = report.get(ARM)
        require(
            target == INTEL
            and isinstance(mac, dict)
            and not chip.keys() & {"runs", "archive", "lf_records"}
            and mac.get("executed") is True,
            "incomplete cross-build plan",
        )
        from pc_suite import plan

        plan(report)
        scene = next(
            (
                row["result"]
                for row in mac["runs"]
                if isinstance(row, dict)
                and "result" in row
                and row.get("binary") == "scene_main2"
                and row.get("arguments") == ["--json", "4", "0.5"]
            ),
            None,
        )
        require(scene is not None, "missing scene reference in Mac record")
        processor_ok = (
            type(data.get("processor")) is str
            and bool(data["processor"].strip())
            and "Intel" in data["processor"]
        )
    require(
        data["tool_version"] == VERSION
        and processor_ok
        and data["compiler_sha256"] == chip["compiler_sha256"]
        and same(
            [data["tests"], data["scopeTests"], data["boundaryTests"], data["binaries"]],
            [31, 3, 3, 10],
        )
        and data["suite_sha256"] == sha(suites)
        and same(data["scene"], scene)
        and scene["value"] == "vec3(5.0,2.0,1.0)"
        and scene["steps"] == 245
        and data["os"].startswith("Unix " if target == ARM else "Microsoft Windows ")
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", data["powershell"]),
        "kit run differs from chip record",
    )
    batch = data["local_build"]
    require(
        batch["driver"] == (report["toolchain"] if target == ARM else "Zig " + report["zig"])
        and same(
            [batch["invalidPathsRejected"], batch["extraValues"], batch["byteComparisons"]],
            [2, 24, 16],
        )
        and batch["cleaned"] is batch["lfStdoutAndStderr"] is batch["spacedPath"] is True
        and len(batch["builds"]) == 16,
        "incomplete native local build run",
    )
    expected = {
        "core": (ids[0], "42", 16),
        "scene": (ids[7], "vec3(5.0,2.0,1.0)", 245),
        "packet": (
            ids[9],
            "packet(u8(0),[2,3,4],some(u8(3)),9,0,255.0,-1.0,4.2949673e9,true,true,unit)",
            28,
        ),
        "blend": (ids[9], "0.0", 55),
        "magnitude": (ids[9], "1.00000002e20", 9),
        "norm": (ids[9], "some(vec3(1.0,0.0,0.0))", 92),
        "snapshot": (ids[9], "some(10)", 12),
        "tie": (ids[6], "1.00195312", 1),
    }
    results = {}
    for row in batch["builds"]:
        key = (row["program"], row["optimization"])
        require(
            type(row["optimization"]) is int
            and row["program"] in expected
            and key not in results
            and re.fullmatch("[0-9a-f]{64}", row["sha256"]),
            "build identity",
        )
        results[key] = (row["source_id"], row["value"], row["steps"])
        require(same(results[key], expected[row["program"]]), "unexpected local build result")
    require(set(results) == {(n, opt) for n in expected for opt in (0, 2)}, "missing build")
    return results


def test_linux(base, target):
    manifest = base / "SHA256SUMS"
    original = manifest.read_bytes()
    lines = original.splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.endswith(b"  bin/ticks\n"))
    binary = base / "bin/ticks"
    intact = binary.read_bytes()
    artwork = base / "brand/PePoLa/Editor/pep.svg"
    art = artwork.read_bytes()
    inventory = base / "checks/suites.jsonl"
    suites = inventory.read_bytes()
    wrong_suite = suites.replace(b'"test_cap"', b'"test_wrap"', 1)
    require(wrong_suite != suites, "missing suite fixture")
    relabeled = original.replace(sha(suites).encode(), sha(wrong_suite).encode())
    art_line = next(line for line in lines if line.endswith(b"  brand/PePoLa/Editor/pep.svg\n"))
    results = {}
    extra_file = base / "unexpected-extra.txt"
    for case, contents, program, icon in [
        ("intact", original, intact, art),
        ("missing_file_and_line", b"".join(lines[:index] + lines[index + 1 :]), None, art),
        ("repeated_member", original + lines[index], intact, art),
        ("reordered_members", b"".join(lines[::-1]), intact, art),
        ("damaged_file", original, intact[:-1], art),
        ("missing_art_and_line", original.replace(art_line, b""), intact, None),
        ("damaged_art", original, intact, art[:-1]),
        ("wrong_test_same_total", relabeled, intact, art),
        ("extra_unlisted_file", original, intact, art),
        ("restored", original, intact, art),
    ]:
        manifest.write_bytes(contents)
        inventory.write_bytes(wrong_suite if case == "wrong_test_same_total" else suites)
        if case == "extra_unlisted_file":
            extra_file.write_bytes(b"extra\n")
        elif extra_file.exists():
            extra_file.unlink()
        if program is not None:
            binary.write_bytes(program)
            binary.chmod(0o755)
        else:
            binary.unlink()
        if icon is None:
            artwork.unlink()
        else:
            artwork.write_bytes(icon)
        p = subprocess.run([base / "verify.sh"], cwd=base, capture_output=True, timeout=120)
        ok = case in ("intact", "restored")
        require((p.returncode == 0) == ok, (case, p.returncode, p.stderr[:300]))
        if not ok:
            reason = {
                "damaged_file": b"bin/ticks: FAILED",
                "damaged_art": b"brand/PePoLa/Editor/pep.svg: FAILED",
                "wrong_test_same_total": b"Unexpected test inventory or result",
                "extra_unlisted_file": b"Unexpected extra or missing files in kit directory",
            }.get(case, b"Kit manifest must list every expected file exactly once in order")
            require(
                p.returncode == 1 and reason in p.stdout + p.stderr,
                (case, p.returncode, p.stdout[:200], p.stderr[:200]),
            )
        else:
            require(f"Verified the {target} kit".encode() in p.stdout, "Linux shell verification")
        results[case] = {"shell": p.returncode}
    return results


def linux_local_builds(base, target, report):
    p = subprocess.run([base / "verify.sh", "--build"], cwd=base, capture_output=True, timeout=300)
    require(p.returncode == 0, ("Linux kit local builds", p.stderr[:500]))
    # verify.sh prints sha256sum lines before JSON; extract the final JSON object.
    text = p.stdout.decode("utf-8")
    start = text.index("\n{\n") + 1
    data = strict_json(text[start:].encode("utf-8"))
    verify_decoder(data["frames"], target)
    suites = (HERE / "kit-suites.jsonl").read_bytes()
    ids = [strict_json(line)["source_id"] for line in suites.splitlines()]
    scene = next(
        (
            row["result"]
            for row in report[target]["runs"]
            if isinstance(row, dict)
            and "result" in row
            and row.get("binary") == "scene_main2"
            and row.get("arguments") == ["--json", "4", "0.5"]
        ),
        None,
    )
    require(scene is not None, "missing Linux scene result in chip record")
    require(
        data["tool_version"] == VERSION
        and data["target"] == target
        and data["compiler_sha256"] == report[target]["compiler_sha256"]
        and data["suite_sha256"] == sha(suites)
        and same(
            [data["tests"], data["scopeTests"], data["boundaryTests"], data["binaries"]],
            [31, 3, 3, 10],
        )
        and same(data["scene"], scene)
        and data["scene"]["value"] == "vec3(5.0,2.0,1.0)"
        and data["scene"]["steps"] == 245,
        "Linux kit run differs from chip record",
    )
    batch = data["local_build"]
    require(
        batch["driver"] == report["toolchain"]
        and batch["invalidPathsRejected"] == 2
        and batch["extraValues"] == 24
        and batch["byteComparisons"] == 16
        and batch["explicitTargetChecked"] is True
        and batch["spacedPath"] is True
        and batch["lfStdoutAndStderr"] is True
        and batch["cleaned"] is True
        and len(batch["builds"]) == 16,
        "incomplete Linux kit local build run",
    )
    expected = {
        "core": (ids[0], "42", 16),
        "scene": (ids[7], "vec3(5.0,2.0,1.0)", 245),
        "packet": (
            ids[9],
            "packet(u8(0),[2,3,4],some(u8(3)),9,0,255.0,-1.0,4.2949673e9,true,true,unit)",
            28,
        ),
        "blend": (ids[9], "0.0", 55),
        "magnitude": (ids[9], "1.00000002e20", 9),
        "norm": (ids[9], "some(vec3(1.0,0.0,0.0))", 92),
        "snapshot": (ids[9], "some(10)", 12),
        "tie": (ids[6], "1.00195312", 1),
    }
    seen = {}
    for row in batch["builds"]:
        key = (row["program"], row["optimization"])
        require(
            type(row["optimization"]) is int
            and row["program"] in expected
            and key not in seen
            and re.fullmatch("[0-9a-f]{64}", row["sha256"]),
            "Linux build identity",
        )
        seen[key] = (row["source_id"], row["value"], row["steps"])
        require(same(seen[key], expected[row["program"]]), "unexpected Linux kit build result")
    require(set(seen) == {(n, opt) for n in expected for opt in (0, 2)}, "missing Linux build")
    return data, seen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--pwsh", type=Path)
    parser.add_argument("--target", choices=LINUX_TARGETS, help="verify a single Linux kit")
    parser.add_argument("--report", type=Path, help="chips.py JSON report for --target")
    parser.add_argument("--build", action="store_true", help="compile inside a fresh kit")
    parser.add_argument(
        "--windows-report", type=Path, help="also compare an actual Windows -Build receipt"
    )
    args = parser.parse_args()
    if args.target:
        if not args.report:
            parser.error("--target requires --report")
        report = strict_json(args.report.read_bytes())
        with tempfile.TemporaryDirectory(prefix="pepola linux kit ") as tmp:
            base, info = extract_checked(args.directory, args.target, report, Path(tmp))
            local = {}
            if args.build:
                first_data, first_seen = linux_local_builds(base, args.target, report)
                with tempfile.TemporaryDirectory(prefix="pepola linux kit repeat ") as tmp2:
                    base2, _ = extract_checked(args.directory, args.target, report, Path(tmp2))
                    second_data, second_seen = linux_local_builds(base2, args.target, report)
                require(first_seen == second_seen, "non-deterministic Linux kit repeat")
                local["linux_native_build"] = first_data
                local["linux_native_build_repeat"] = second_data
            verifiers = test_linux(base, args.target)
            print(
                json.dumps(
                    {
                        **provenance(base / "pepola"),
                        args.target: info,
                        "linux_verifiers": verifiers,
                        **local,
                    },
                    indent=2,
                )
            )
        return
    if not args.pwsh:
        parser.error("--pwsh is required unless verifying a Linux kit with --target")
    if args.windows_report and not args.build:
        parser.error("--windows-report requires --build")
    report = strict_json((CURRENT / "chips.json").read_bytes())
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
                raw = read_regular(args.windows_report, 256 * 1024)
                evidence = strict_json(raw)
                require(
                    evidence["windows_kit_executed"] is True
                    and evidence["tool_version"] == VERSION
                    and evidence["compiler_sha256"] == report[INTEL]["compiler_sha256"]
                    and all(same(evidence[k], v) for k, v in windows.items()),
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
