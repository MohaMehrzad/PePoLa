"""Rebuild the reviewed source snapshot in isolation and exercise the published manual on macOS."""

import argparse
import json
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile

from evidence import member_bytes, regular

from chips import ARM, INTEL, ROOT, image, require, sha, zig
from package import MANIFEST, VERSION, catalog, source_names


def stage(directory, archive):
    """Only trusted local names and bytes may become files, even with an external ZIP."""
    names = source_names()
    require(catalog(ROOT, names) == MANIFEST.read_bytes(), "local source manifest is stale")
    names.add(MANIFEST.relative_to(ROOT).as_posix())
    if archive is None:
        return stage_members(directory, names, None)
    regular(archive, 64 * 1024 * 1024)
    with zipfile.ZipFile(archive) as z:
        return stage_members(directory, names, z)


def stage_members(directory, names, archive):
    prefix = f"PePoLa-{VERSION}-source/"
    if archive:
        require(archive.namelist() == [prefix + n for n in sorted(names)], "source member list")
    for name in sorted(names):
        path = ROOT / name
        data = path.read_bytes()
        mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
        if archive:
            info = archive.getinfo(prefix + name)
            require(info.external_attr >> 16 == (0o100000 | mode), f"mode of {name}")
            require(info.file_size == len(data), f"size of {name}")
            extracted = member_bytes(archive, info, len(data))
            require(extracted == data, f"content of {name}")
            data = extracted
        dest = directory / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(data)
        dest.chmod(mode)
    return len(names)


def clean_environment(root):
    sysroot = subprocess.check_output(
        ["rustc", "--print", "sysroot"], text=True, timeout=15
    ).strip()
    compiler = Path(zig()).resolve(strict=True)
    for location in ("home", "temp", "cargo"):
        (root / location).mkdir()
    return {
        "HOME": str(root / "home"),
        "TMPDIR": str(root / "temp") + "/",
        "PATH": f"{sysroot}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "CARGO_HOME": str(root / "cargo"),
        "CARGO_NET_OFFLINE": "true",
        "LANG": "C",
        "ZIG": str(compiler),
        "ZIG_LOCAL_CACHE_DIR": str(root / "zig-local"),
        "ZIG_GLOBAL_CACHE_DIR": str(root / "zig-global"),
    }


def compiler_tests(output):
    """A matched count alone could hide a removed or skipped regression."""
    counts = [
        int(n)
        for n in re.findall(
            r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;",
            output,
            re.M,
        )
    ]
    require(counts == [36, 21, 11], f"Rust test counts {counts}")
    names = sorted(re.findall(r"^test (\S+) \.\.\. ok$", output, re.M))
    require(
        len(names) == len(set(names)) == sum(counts), "incomplete or repeated Rust test results"
    )
    return {"passed": len(names), "tests": names}


def checked_receipts(directory):
    """Check the archived observations against each other, without claiming a new PC run."""
    from kit_checks import build_results
    from pc_suite import compare

    records = {
        f.stem: json.loads(f.read_bytes())
        for f in directory.glob("*.json")
        if f.stem not in ("references", "embedded")
    }
    chips = records["chips"]
    for key, record in records.items():
        require(record["tool_version"] == VERSION, f"receipt version: {key}")
        target = INTEL if key in ("windows-kit", "windows-control", "windows-tests") else ARM
        digest = record["compiler_sha256"]
        if key == "hardening":
            digest = digest[VERSION]
        require(digest == chips[target]["compiler_sha256"], f"compiler digest: {key}")
    for target, tool in ((ARM, "pepola"), (INTEL, "pepola.exe")):
        chip = chips[target]
        require(
            chip["executed"] is True
            and chip["files"][tool] == chip["compiler_sha256"]
            and chip["lf_records"] == len(chip["runs"]) == 102,
            target,
        )
    require(compare(chips, chips[INTEL])["matched"] == 102, "archived PC results")
    kits, win = records["kits"], records["windows-kit"]
    require(
        kits["windows_receipt_sha256"] == sha((directory / "windows-kit.json").read_bytes())
        and kits[INTEL]["zip_sha256"] == win["zip_sha256"]
        and win["windows_kit_executed"] is True
        and kits["matched_local_builds"] == 16
        and build_results(kits["mac_native_build"], ARM, chips)
        == build_results(win["verified"], INTEL, chips),
        "local compilation comparison",
    )
    windows = records["windows-tests"]
    suites = windows["harnesses"]
    names = [name for suite in suites.values() for name in suite["tests"]]
    unix_only = {
        "descriptor_edits_use_stream_bytes_and_keep_checked_identities",
        "malformed_command_line_encoding_precedes_typed_input_validation",
        "broken_stdout_is_a_host_error_in_both_execution_paths",
        "closed_diagnostic_pipes_return_host_errors",
    }
    require(
        windows["processor"] == chips[INTEL]["processor"]
        and [suites[k]["passed"] for k in ("main", "commands", "native")] == [36, 20, 8]
        and windows["passed"] == len(names) == len(set(names)) == 64
        and set(names) == set(records["compiler"]["release"]["tests"]) - unix_only,
        "Windows test inventory",
    )
    extended = records["windows-values"]
    expected = (
        sum(records["values"]["reference_cases"].values())
        + records["storage"]["mac_comparisons"]["O2"]
    )
    require(
        extended["value_cases"] == records["values"]["reference_cases"] and expected == 1609,
        "value case inventory",
    )
    for opt in ("O0", "O2"):
        observation = extended[opt]
        require(
            observation["matched"] == observation["lf_records"] == expected
            and observation["cleaned"] is True
            and observation["processor"] == chips[INTEL]["processor"]
            and sum(observation["exits"].values()) == expected,
            opt,
        )
    return len(records)


def replay(root, archive):
    src = root / "source copy"
    result = {"members": stage(src, archive), "from_archive": archive is not None}
    if archive is not None:
        result["source_zip_sha256"] = sha(archive.read_bytes())
    result["manifest_sha256"] = sha((src / MANIFEST.relative_to(ROOT)).read_bytes())
    env = clean_environment(root)

    def process(*args, data="", status=0):
        p = subprocess.run(
            args, cwd=src, env=env, input=data.encode("utf-8"), capture_output=True, timeout=240
        )
        require(p.returncode == status, (args, p.returncode, p.stderr[-800:], p.stdout[-400:]))
        return p

    def invoke(*args, **kwargs):
        return process(*args, **kwargs).stdout.decode("utf-8").strip()

    def record(*args, **kwargs):
        return json.loads(invoke("./pepola", *args, "--json", **kwargs))

    def suite(path):
        test = record("test", path)
        require(test["complete"] and test["ok"] and test["failed"] == 0, path)
        return len(test["tests"])

    manifest = MANIFEST.relative_to(ROOT)
    invoke("shasum", "-a", "256", "--check", manifest)
    require(not (src / "target").exists(), "unexpected prebuilt source")
    version = invoke("./pepola", "--version")
    require(version == f"pepola {VERSION} (K + modules)", "compiler version")
    result["version"] = version
    result["tool_version"] = VERSION
    result["archived_receipts_checked"] = checked_receipts(src / "verification/results")
    result["study_assignments_checked"] = {}
    for study in ("routes", "expressions", "replies"):
        report = json.loads(invoke(sys.executable, "-B", f"verification/{study}.py", "--json"))
        data = json.loads((src / f"verification/results/studies/{study}.json").read_bytes())
        require(data["compiler"] == VERSION and len(report["paired"]) == 4, study)
        result["study_assignments_checked"][study] = len(data["records"])
    result["compiler_sha256"] = sha((src / "target/release/pepola").read_bytes())
    expected = json.loads((src / "verification/results/compiler.json").read_bytes())
    require(expected["version"] == VERSION, "stale Rust results")
    result["same_mac_compiler_bytes"] = result["compiler_sha256"] == expected["compiler_sha256"]
    result["profiles"] = {}
    for profile, flags in (("debug", ()), ("release", ("--release",))):
        tests = compiler_tests(invoke("cargo", "test", "--offline", "--locked", *flags))
        require(tests == expected[profile], f"{profile} Rust test inventory")
        result["profiles"][profile] = tests["passed"]
    require(expected["debug"] == expected["release"], "different debug and release tests")
    result["rust_tests"] = expected["release"]["passed"]
    require(invoke("./pepola", "--version") == version, "launcher after Cargo")

    readme = (src / "README.md").read_text(encoding="utf-8")
    manual = (src / "LANGUAGE.md").read_text(encoding="utf-8")
    snippets = re.findall(r"^```pepola\n(.*?)^```$", readme + manual, re.M | re.S)
    require(len(snippets) == 3, "manual examples")
    for name, source in zip(("score", "fare", "sample"), snippets, strict=True):
        require(source.startswith(f"module {name}\n"), name)
        path = f"{name}.pep"
        (src / path).write_text(source, encoding="utf-8")
        invoke("./pepola", "fmt", path, "--check")
        invoke("./pepola", "check", path)
        require(suite(path) == (3 if name == "score" else 2), path)
    result["manual_tests"] = 7
    require(invoke("./pepola", "run", "fare.pep", "kind(adult)", "7") == "ticket(7,true)", "fare")
    require(invoke("./pepola", "run", "score.pep", "125") == "100", "score")
    rows = re.findall(r"^\| .*? \| `(run .*?)` \| `(.*?)` \|$", readme, re.M)
    require(len(rows) == 9, "example table")
    for cmd, answer in rows:
        args = shlex.split(cmd)
        require(args[:1] == ["run"] and args[1].startswith("examples/"), cmd)
        require(invoke("./pepola", *args) == answer, cmd)
    result["example_rows"] = len(rows)
    examples = sorted((src / "examples").rglob("*.pep"))
    libraries = sorted((src / "stdlib").glob("*.pep"))
    require(len(examples) == 11 and len(libraries) == 3, "example and library counts")
    for path in examples + libraries:
        invoke("./pepola", "fmt", path.relative_to(src), "--check")
    suites = [p.relative_to(src) for p in examples if "fn test_" in p.read_text(encoding="utf-8")]
    result["example_tests"] = sum(suite(p) for p in suites)
    require(len(suites) == 8 and result["example_tests"] == 31, "example suites")
    boundary = "verification/boundaries.pep"
    invoke("./pepola", "fmt", boundary, "--check")
    result["boundary_tests"] = suite(boundary)
    require(result["boundary_tests"] == 3, "boundary suite")
    scopes = "verification/scopes.pep"
    invoke("./pepola", "fmt", scopes, "--check")
    result["scope_tests"] = suite(scopes)
    require(result["scope_tests"] == 3, "scope suite")
    interrupted = record("run", scopes, "--fuel", "81", "3", "1", status=4)
    require(interrupted["code"] == "L001" and interrupted["steps"] == 81, "scope cutoff")
    success = record("run", scopes, "--fuel", "82", "3", "1")
    require(
        success["value"] == 'snapshot(list(1,2),list(1,42),"edited")' and success["steps"] == 82,
        "scope exact fuel",
    )

    guide = record("doc")
    count = 0
    for group, expected in (("forms", 54), ("standard", 3), ("diagnostics", 18)):
        require(len(guide[group]) == expected and len(guide["limits"]) == 16, group)
        for item in guide[group]:
            topic = item["code"] if group == "diagnostics" else item["name"]
            entry = record("doc", topic)
            require(entry[group] == [item] and entry["limits"] == guide["limits"], topic)
            if group == "standard":
                require(
                    (src / f"stdlib/{topic}.pep").read_bytes() == item["source"].encode(), topic
                )
            count += 1
    result["guide_topics"] = count

    score = src / "score.pep"
    for before in ("100", "99"):
        source = snippets[0].replace("points,100)\n", f"points,{before})\n")
        score.write_text(source, encoding="utf-8")
        if before == "99":
            failed = record("test", score.name, status=1)
            require(failed["complete"] and failed["failed"] == 2, "boundary regression")
        slot = record("inspect", score.name, "--path", "[2]")
        require(slot["before"] == before, "score slot")
        choice = record(
            "choose",
            score.name,
            "--path",
            "[2]",
            "--before",
            before,
            "--base",
            slot["source_id"],
            "--candidate",
            "99",
            "--candidate",
            "100",
        )
        require(choice["choice"] == 1 and choice["source"] == snippets[0], "tested repair")
        require(score.read_bytes() == source.encode(), "unexpected change by choose")
    locked = snippets[2].replace("write(v,i,42)", "eq(freeze(buf),list(1,2))")
    require(record("check", "-", data=locked, status=1)["code"] == "R001", "active loan")
    inspected = record("inspect", "examples/buffer.pep", "--entry", "replace", "--path", "[2,1,2]")
    access = {k: v["access"] for k, v in inspected["bindings"].items()}
    require(access == {"buf": "locked", "v": "edit"}, "loan state")
    previous = "examples/previous.pep"
    trace = process("./pepola", "run", previous, "1", "--trace", "--json")
    answer = json.loads(trace.stdout)
    events = [json.loads(line) for line in trace.stderr.splitlines()]
    require(answer["value"] == "some(0)" and answer["steps"] == 8, "traced result")
    require([e["steps"] for e in events if e["event"] == "enter"] == list(range(1, 9)), "trace")
    require([e["argument"] for e in events if e["event"] == "branch"] == [2], "branch")
    require(all(e["source_id"] == answer["source_id"] for e in events), "trace source")
    preview = record("preview", previous, "--path", "[0,1]", "--before", "0", "--expr", "add(0,0)")
    require("eq(n,add(0,0))" in preview["source"], "preview")
    msg = record("run", "examples/message.pep", "--stdin", data='"世界"\n')
    require(msg["value"] == 'greeting("Hi, 世界",10,6)', "UTF-8 input")
    neg = invoke("./pepola", "run", "examples/real.pep", "--json", "--", "-3.45678")
    require(json.loads(neg)["value"] == "-3.45677996", "negative float")

    scene = "examples/scene"
    native = record("check", scene, "--native")
    require(native["native"]["symbol"] == "main" and native["native"]["c_bytes"] > 0, "preflight")
    result["native_preflight"] = native["native"]
    invoke("./pepola", "check", scene)
    require(suite(scene) == 5, "scene tests")
    ref = record("run", scene, "4", "0.5")
    require(ref["value"] == "vec3(5.0,2.0,1.0)" and ref["steps"] == 245, "scene runner")
    session = invoke("./pepola", "session", scene, data="check\ntest\ntest\nrun\t4\t0.5\nquit\n")
    commands = [json.loads(line) for line in session.splitlines()]
    require(len(commands) == 4 and all(c["ok"] and c["exit"] == 0 for c in commands), "session")
    require([c["reused"]["tests"] for c in commands] == [0, 0, 5, 0], "cached tests")
    require(all(commands[-1][k] == v for k, v in ref.items()), "session result")
    for target, output in ((ARM, "my-scene"), (INTEL, "my-scene.exe")):
        invoke("./pepola", "build", scene, "--target", target, "-o", output)
        image(src / output, target)
        if target == ARM:
            native = json.loads(invoke("./" + output, "4", "0.5", "--json"))
            require(native == ref, "native result")
        result[target] = {"executed": target == ARM, "sha256": sha((src / output).read_bytes())}
    result["scene"] = ref

    stress = json.loads(invoke(sys.executable, "-B", "verification/stress.py"))
    recorded = json.loads((src / "verification/results/stress.json").read_bytes())
    require(
        stress["compiler_sha256"] == result["compiler_sha256"]
        and stress["tool_version"] == VERSION
        and stress["target"] == ARM
        and stress["modules"] == recorded["modules"]
        and stress["modules"]["loaded"] == 32
        and stress["modules"]["recovered_sum"] == 806,
        "module limit and session recovery",
    )
    numbers = stress["numbers"]
    require(
        numbers["optimized_matches"] == 4096
        and numbers["max_unit_length_error"] < 3e-7
        and all(
            numbers[key] == recorded["numbers"][key]
            for key in ("seed", "session_input_sha256", "entries", "endpoints", "zero_vectors")
        ),
        "numerical stress cases",
    )
    result["stress"] = {
        "numeric_matches": numbers["optimized_matches"],
        "package_checks": stress["modules"]["distinct_cold_and_warm_matches"],
    }
    invoke("shasum", "-a", "256", "--check", manifest)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="source ZIP matching this trusted checkout")
    args = parser.parse_args()
    require(
        (platform.system(), platform.machine()) == ("Darwin", "arm64"), "requires Apple silicon"
    )
    with tempfile.TemporaryDirectory(prefix="pepola clean ") as tmp:
        print(json.dumps(replay(Path(tmp), args.archive), indent=2))


if __name__ == "__main__":
    main()
