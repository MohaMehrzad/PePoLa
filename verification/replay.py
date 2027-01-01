"""Rebuild the reviewed source snapshot in isolation and exercise the published manual on macOS."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import zipfile

from evidence import member_bytes, read_regular, same, strict_json
from receipts import checked_receipts

from chips import ARM, INTEL, ROOT, image, require, sha, zig
from package import MANIFEST, VERSION, catalog, source_names


def stage(directory, archive):
    """Only trusted local names and bytes may become files, even with an external ZIP."""
    names = source_names()
    require(catalog(ROOT, names) == MANIFEST.read_bytes(), "local source manifest is stale")
    names.add(MANIFEST.relative_to(ROOT).as_posix())
    if archive is None:
        return stage_members(directory, names, None)
    with zipfile.ZipFile(BytesIO(archive)) as z:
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
    """Capture each Rust harness separately, including exact case names."""
    groups = re.split(r"^running (\d+) tests$", output, flags=re.M)
    require(len(groups) == 9, "expected four Rust test harnesses")
    tests = {}
    for label, size, count, results in zip(
        ("main", "commands", "native", "resources"),
        (38, 24, 12, 8),
        groups[1::2],
        groups[2::2],
        strict=True,
    ):
        counts = re.findall(
            r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; 0 filtered out;",
            results,
            re.M,
        )
        names = sorted(re.findall(r"^test (\S+) \.\.\. ok$", results, re.M))
        require(
            counts == [count] and len(names) == size == int(count),
            f"unexpected Rust test results for {label}",
        )
        tests[label] = names
    all_names = sorted(name for suite in tests.values() for name in suite)
    require(len(set(all_names)) == len(all_names), "repeated Rust tests")
    return {
        "passed": len(all_names),
        "harnesses": tests,
        "inventory_sha256": sha("\n".join(all_names).encode("utf-8")),
    }


def replay(root, archive):
    src = root / "source copy"
    raw = read_regular(archive, 64 * 1024 * 1024) if archive is not None else None
    result = {"members": stage(src, raw), "from_archive": raw is not None}
    if raw is not None:
        result["source_zip_sha256"] = sha(raw)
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
    current = src / "verification/results" / f"v{VERSION}"
    result["archived_receipts_checked"] = checked_receipts(current)
    result["study_assignments_checked"] = {}
    for study in ("routes", "expressions", "replies"):
        report = json.loads(invoke(sys.executable, "-B", f"verification/{study}.py", "--json"))
        data = json.loads((src / f"verification/results/studies/{study}.json").read_bytes())
        require(data["compiler"] == "0.2.2" and len(report["paired"]) == 4, study)
        result["study_assignments_checked"][study] = len(data["records"])
    study = json.loads(invoke(sys.executable, "-B", "verification/decisions.py", "--json"))
    require(study["assignments"] == 4992 and len(study["respondents"]) == 4, "decision pilot")
    result["study_assignments_checked"]["decisions"] = study["assignments"]
    result["compiler_sha256"] = sha((src / "target/release/pepola").read_bytes())
    expected = strict_json((current / "compiler.json").read_bytes())
    require(expected["version"] == VERSION, "stale archived Rust results")
    require(
        expected["debug"] == expected["release"] and expected["release"]["passed"] == 72,
        "damaged archived 0.2.3 Rust receipt",
    )
    result["same_as_v023_compiler_bytes"] = (
        result["compiler_sha256"] == expected["compiler_sha256"]
    )
    result["profiles"] = {}
    rebuilt_tests = {}
    for profile, flags in (("debug", ()), ("release", ("--release",))):
        tests = compiler_tests(invoke("cargo", "test", "--offline", "--locked", *flags))
        rebuilt_tests[profile] = tests
        result["profiles"][profile] = tests["passed"]
    require(
        rebuilt_tests["debug"] == rebuilt_tests["release"],
        "different debug and release Rust tests",
    )
    result["rust_tests"] = rebuilt_tests["release"]["passed"]
    result["rust_inventory_sha256"] = rebuilt_tests["release"]["inventory_sha256"]
    require(invoke("./pepola", "--version") == version, "launcher after Cargo")
    companions = process(
        sys.executable, "-B", "-E", "-s", "-m", "unittest", "discover",
        "-s", "verification", "-p", "test_*.py", "-v",
    ).stderr.decode("utf-8")
    names = re.findall(r"^(test_\w+) \((test_\w+)\.[^\n]+\) \.\.\. ok$", companions, re.M)
    require(
        len(set(names)) == len(names) == 161
        and re.search(r"^Ran 161 tests in [\d.]+s\n\nOK\s*\Z", companions, re.M),
        "incomplete companion tests",
    )
    result["companion_tests"] = len(names)
    result["companion_inventory_sha256"] = sha(
        "\n".join(sorted(f"{suite}.{name}" for name, suite in names)).encode()
    )

    require(
        result["companion_inventory_sha256"]
        == "fd7968029d117fb12378710d2134d5171c9ec0eff5ce84fba1d4eff4d94624f3",
        "different companion test inventory",
    )
    readme = (src / "README.md").read_text(encoding="utf-8")
    manual = (src / "LANGUAGE.md").read_text(encoding="utf-8")
    snippets = re.findall(r"^```pepola\n(.*?)^```$", readme + manual, re.M | re.S)
    require(len(snippets) == 4, "manual examples")
    for name, source in zip(("score", "fare", "sample", "sum4"), snippets, strict=True):
        require(source.startswith(f"module {name}\n"), name)
        path = f"{name}.pep"
        (src / path).write_text(source, encoding="utf-8")
        invoke("./pepola", "fmt", path, "--check")
        invoke("./pepola", "check", path)
        if name != "sum4":
            require(suite(path) == (3 if name == "score" else 2), path)
    result["manual_tests"] = 7
    require(invoke("./pepola", "run", "fare.pep", "kind(adult)", "7") == "ticket(7,true)", "fare")
    require(invoke("./pepola", "run", "score.pep", "125") == "100", "score")
    sum4_input = root / "sum4-input.bin"
    sum4_input.write_bytes(bytes([10, 32, 3, 4]))
    require(
        invoke("./pepola", "run", "sum4.pep", "--read-file", f"0={sum4_input}", "0") == "ok(42)",
        "sum4",
    )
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
    kit_order = [
        f"examples/{name}.pep"
        for name in ("core", "ticks", "transfer", "counter", "buffer", "message", "real")
    ] + ["examples/scene", scopes, boundary]
    observed = b"".join(process("./pepola", "test", path, "--json").stdout for path in kit_order)
    require(observed == (src / "verification/kit-suites.jsonl").read_bytes(), "kit suite receipts")
    result["kit_suites"] = len(kit_order)
    for name in ("strict", "length"):
        path = f"verification/{name}.pep"
        invoke("./pepola", "fmt", path, "--check")
        require(suite(path) == 3, f"{name} lesson")
    result["lesson_tests"] = 6
    checker = (sys.executable, "-B", "verification/order.py", "verification/strict.pep")
    order = strict_json(invoke(*checker, "--relation", "greater", "--native"))
    boundary_check = strict_json(invoke(*checker, "--relation", "at-least", status=1))
    require(
        order["status"] == "proved_within_scope"
        and order["compiler_sha256"] == result["compiler_sha256"]
        and order["inputs_executed"] == 8
        and order["reference_steps"] == 3
        and order["reference_fits_fuel"] is True
        and boundary_check["reference_steps"] == 5
        and set(order["native_samples"]) == {"0", "2"}
        and sum(int(r["pairs_decimal"]) for r in order["regions"]) == 2**64
        and boundary_check["source_id"] == order["source_id"]
        and boundary_check["status"] == "counterexample"
        and boundary_check["counterexample"]["args"] == ["0", "0"],
        "ordering proof or equality exception",
    )
    result["order_check"] = {"pairs": order["input_pairs_decimal"], "sample_inputs": 8}
    interrupted = record("run", scopes, "--fuel", "81", "3", "1", status=4)
    require(interrupted["code"] == "L001" and interrupted["steps"] == 81, "scope cutoff")
    success = record("run", scopes, "--fuel", "82", "3", "1")
    require(
        success["value"] == 'snapshot(list(1,2),list(1,42),"edited")' and success["steps"] == 82,
        "scope exact fuel",
    )

    guide = record("doc")
    count = 0
    for group, expected in (("forms", 69), ("standard", 3), ("diagnostics", 20)):
        require(len(guide[group]) == expected and len(guide["limits"]) == 17, group)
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

    numeric = strict_json(invoke(sys.executable, "-B", "verification/norms.py"))
    recorded_norms = strict_json((current / "norms.json").read_bytes())
    require(
        numeric["compiler_sha256"] == result["compiler_sha256"]
        and numeric["tool_version"] == VERSION
        and all(
            same(numeric[k], recorded_norms[k])
            for k in (
                "cases",
                "steps",
                "counts",
                "input_sha256",
                "results_sha256",
                "source_id",
                "native",
            )
        ),
        "length corpus",
    )
    result["length_cases"] = numeric["cases"]
    stress = json.loads(invoke(sys.executable, "-B", "verification/stress.py"))
    recorded = strict_json((current / "stress.json").read_bytes())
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
        "results_sha256": numbers["results_sha256"],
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
