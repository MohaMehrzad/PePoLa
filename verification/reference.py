"""Record and compare the Stage 0 reference cases on a trusted native host.

Use a new directory and an independently supplied attempt ID for each capture.
Only the Python runner and the selected binaries should control the work area.
This observes explicit launches and the cc driver, not arbitrary grandchildren.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shlex
import subprocess
import sys
import tempfile
import time

if __package__:
    from .evidence import same, strict_json
    from . import reference_cases
else:
    from evidence import same, strict_json
    import reference_cases


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def identity(path, expected):
    resolved = path.resolve(strict=True)
    require(resolved.is_file() and os.access(resolved, os.X_OK), f"not executable: {path}")
    with resolved.open("rb") as image:
        require(image.read(2) != b"#!", f"expected a binary, not a launcher: {path}")
    require(file_digest(resolved) == expected, f"wrong executable: {path}")
    return {"path": str(resolved), "sha256": expected}


def store(folder, data):
    key = digest(data)
    path = folder / "bytes" / key
    if path.exists():
        require(path.read_bytes() == data, f"conflicting bytes for {key}")
    else:
        with path.open("xb") as output:
            output.write(data)
    return key


def read(folder, key):
    require(re.fullmatch("[a-f0-9]{64}", key), "invalid byte reference")
    data = (folder / "bytes" / key).read_bytes()
    require(digest(data) == key, f"changed bytes for {key}")
    return data


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, indent=2).encode() + b"\n"


def plan(cases):
    result = []
    seen = set()
    for case in cases:
        name = case["id"]
        require(re.fullmatch(r"[a-zA-Z0-9_.-]+", name) and name not in (".", ".."), name)
        require(name not in seen, f"duplicate case {name}")
        seen.add(name)
        files = case.get("files", {})
        for path in [*files, *([case["artifact"]] if "artifact" in case else [])]:
            require(not Path(path).is_absolute() and ".." not in Path(path).parts, path)
        result.append({
            **case,
            "stdin": digest(case.get("stdin", b"")),
            "files": {k: digest(v) for k, v in files.items()},
        })
    require(result, "empty case list")
    return result


def invoke(role, selected, args, cwd, stdin, folder, env=None):
    path = Path(selected["path"])
    identity(path, selected["sha256"])
    started = time.time_ns()
    with subprocess.Popen(
        [path, *args], cwd=cwd, env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as child:
        try:
            out, err = child.communicate(stdin, timeout=90)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
    result = {
        "role": role, "parent": os.getpid(), "pid": child.pid, "started_ns": started,
        "cwd": str(cwd), "executable": selected, "args": args,
        "stdin": store(folder, stdin), "stdout": store(folder, out),
        "stderr": store(folder, err), "exit": child.returncode,
    }
    identity(path, selected["sha256"])
    return result


# On Windows both host and explicit builds use ZIG followed by the subcommand
# "cc". Selecting Python as ZIG runs this file in the case directory, directly
# under the PePoLa process. Forward the full Zig argument list to the pinned
# executable without a shell, preserving the actual parent PID and path bytes.
WINDOWS_DRIVER = b"""import os
import sys

sys.path.insert(0, os.environ["PEPOLA_DRIVER_DIRECTORY"])
from reference import driver

sys.exit(driver(["cc", *sys.argv[1:]]))
"""


def driver(args):
    """Record the selected cc or Zig process and its actual output."""
    folder = Path(os.environ["PEPOLA_RECORD"])
    cc = identity(Path(os.environ["PEPOLA_CC"]), os.environ["PEPOLA_CC_SHA256"])
    output = Path(args[-1])
    source, = (Path(arg) for arg in args if Path(arg).name == "module.c")
    data = source.read_bytes()
    result = invoke("cc", cc, args, Path.cwd(), b"", folder)
    result.update(
        source=store(folder, data), compiler_pid=os.getppid(),
        image=store(folder, output.read_bytes()) if result["exit"] == 0 else None,
    )
    require(data == source.read_bytes(), "C source changed during build")
    with Path(os.environ["PEPOLA_CHILD_RECORD"]).open("xb") as out:
        out.write(encode(result))
    sys.stdout.buffer.write(read(folder, result["stdout"]))
    sys.stderr.buffer.write(read(folder, result["stderr"]))
    return result["exit"]


def run_case(folder, work, case, compiler, env, attempt):
    name = case["id"]
    cwd = work / name
    cwd.mkdir()
    for path, data in case.get("files", {}).items():
        store(folder, data)
        target = cwd / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(data)
    receipt = folder / "children" / (name + ".json")
    result = {"id": name, "attempt": attempt}
    windows_build = os.name == "nt" and "artifact" in case
    if windows_build:
        with (cwd / "cc").open("xb") as script:
            script.write(WINDOWS_DRIVER)
    result["compiler"] = invoke(
        "compiler", compiler, case["args"], cwd, case.get("stdin", b""), folder,
        {**env, "PEPOLA_CHILD_RECORD": str(receipt)},
    )
    if windows_build:
        require((cwd / "cc").read_bytes() == WINDOWS_DRIVER, f"{name} changed Zig observer")
        (cwd / "cc").unlink()
    if receipt.exists():
        result["cc"] = strict_json(receipt.read_bytes())
    if "artifact" in case and result["compiler"]["exit"] == 0:
        path = cwd / case["artifact"]
        require(path.is_file() and not path.is_symlink(), f"{name} missing build")
        key = store(folder, path.read_bytes())
        result["image"] = key
        require(result.get("cc", {}).get("image") == key, f"{name} unobserved build")
        if "run" in case:
            result["program"] = invoke(
                "program", identity(path, key), case["run"], cwd, b"", folder,
            )
    expected = dict(case.get("files", {}))
    if "image" in result:
        expected[case["artifact"]] = read(folder, result["image"])
    actual = {p.relative_to(cwd).as_posix(): p.read_bytes() for p in cwd.rglob("*") if p.is_file()}
    require(actual == expected, f"{name} unexpected files or changed input")
    return result


def case_directory(main, target):
    path = PureWindowsPath if target == "windows-x86_64" else PurePosixPath
    return path(main["cwd"])


def driver_args(case, main, target=None):
    """A fresh case has no pre-existing staging directory or cache hit."""
    if target is None:
        target = reference_cases.host_target()
    args = case["args"]
    opt = args[args.index("--opt") + 1] if "--opt" in args else "2"
    requested = args[args.index("--target") + 1] if "--target" in args else "host"
    require(requested in ("host", target), "incompatible native target")
    parent = (case_directory(main, target) / case["artifact"]).parent
    prefix, links, binary = [], [], "program"
    if target == "windows-x86_64":
        # Rust's canonicalize uses the extended-length spelling on Windows.
        parent = PureWindowsPath("\\\\?\\" + str(parent))
        prefix = ["cc", "-target", "x86_64-windows-gnu", "-g0", "-s",
                  "-fsanitize-undefined-strip-path-components=-1"]
        links, binary = ["-lshell32"], "program.exe"
    elif target in ("linux-arm64", "linux-x86_64"):
        links = ["-lm"]
    elif requested == "mac-arm64":
        prefix = ["-arch", "arm64"]
    stage = parent / f".pepola-{main['pid']}-0"
    return [
        *prefix, "-std=c11", "-ffp-contract=off", "-O" + opt, str(stage / "module.c"),
        *links, "-o", str(stage / binary),
    ]


def validate_row(folder, row, case, attempt, compiler, cc, target=None):
    if target is None:
        target = reference_cases.host_target()
    name = case["id"]
    require(row["id"] == name and row["attempt"] == attempt, f"wrong case or stale result: {name}")
    main = row["compiler"]
    cwd = case_directory(main, target)
    require(cwd.is_absolute() and cwd.name == name, f"{name} wrong directory")

    def check(role, selected, args, stdin):
        entry = row[role]
        require(entry["role"] == role and entry["executable"] == selected, f"{name} wrong {role}")
        require(entry["cwd"] == str(cwd) and entry["args"] == args, f"{name} wrong command")
        require(all(type(entry[k]) is int and entry[k] > 0 for k in ("pid", "parent", "started_ns")),
                f"{name} missing process evidence")
        require(read(folder, entry["stdin"]) == stdin, f"{name} wrong stdin")
        return read(folder, entry["stdout"]), read(folder, entry["stderr"])

    for data in case.get("files", {}).values():
        require(read(folder, digest(data)) == data, f"{name} wrong fixture")
    out, err = check("compiler", compiler, case["args"], case.get("stdin", b""))
    require(same(main["exit"], case["exit"]), f"{name} exit {main['exit']} instead of {case['exit']}")
    reference_cases.validate(case, out, err)
    expected = {"id", "attempt", "compiler"}
    if "artifact" in case:
        expected.update(("cc", "image"))
        child = row["cc"]
        check("cc", cc, driver_args(case, main, target), b"")
        require(same(child["compiler_pid"], main["pid"]) and same(child["exit"], 0), f"{name} wrong C child")
        require(child["image"] == row["image"] and read(folder, child["image"]), f"{name} image mismatch")
        require(read(folder, child["source"]), f"{name} missing C source")
        if "run" in case:
            expected.add("program")
            image = {"path": str(cwd / case["artifact"]), "sha256": row["image"]}
            out, err = check("program", image, case["run"], b"")
            require(row["program"]["parent"] == main["parent"], f"{name} wrong runner")
            reference_cases.validate_program(case, row["program"]["exit"], out, err)
    require(row.keys() == expected, f"{name} unexpected or missing invocation")


def capture(folder, attempt, compiler, cc, cases):
    target = reference_cases.host_target()
    require(attempt.strip(), "supply a fresh attempt ID")
    inventory = plan(cases)
    folder.mkdir(parents=True)
    (folder / "bytes").mkdir()
    (folder / "children").mkdir()
    (folder / "plan.json").write_bytes(encode(inventory))
    rows = []
    with tempfile.TemporaryDirectory(prefix="pepola-r1-") as tmp:
        work = Path(tmp).resolve()
        env = {
            **os.environ,
            "PEPOLA_CC": cc["path"], "PEPOLA_CC_SHA256": cc["sha256"],
            "PEPOLA_RECORD": str(folder),
        }
        if os.name == "nt":
            env.update(ZIG=sys.executable, PYTHONDONTWRITEBYTECODE="1",
                       PEPOLA_DRIVER_DIRECTORY=str(Path(__file__).resolve().parent))
        else:
            shim = work / "cc"
            command = shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), "_cc"])
            shim.write_text('#!/bin/sh\nexec ' + command + ' "$@"\n')
            shim.chmod(0o700)
            if sys.platform == "darwin":
                (work / "clang").symlink_to(shim)
            env["PATH"] = str(work) + os.pathsep + os.environ["PATH"]
        for case in cases:
            try:
                row = run_case(folder, work, case, compiler, env, attempt)
                with (folder / "attempts.jsonl").open("ab") as log:
                    log.write(json.dumps(row, sort_keys=True).encode() + b"\n")
                validate_row(folder, row, case, attempt, compiler, cc, target)
                rows.append(row)
            except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                raise ValueError(f"{case['id']}: {exc}") from exc
    check_emission(folder, rows)
    record = {
        "attempt": attempt, "compiler": compiler, "cc": cc,
        "inventory_sha256": digest(encode(inventory)), "cases": rows,
    }
    with (folder / "record.json").open("xb") as out:
        out.write(encode(record))
    return record


def check_emission(folder, rows):
    by_name = {row["id"]: row["compiler"]["stdout"] for row in rows}
    for grammar in ("k", "named"):
        key = "emit-" + grammar
        if key not in by_name:
            continue
        source = read(folder, by_name["emit-raw-" + grammar])
        reply = strict_json(read(folder, by_name[key]))
        require(reply["source"].encode() == source, f"{grammar} raw C differs from JSON")
        # K preflight measures the hosted program. K emit-c is freestanding.
        if grammar == "named":
            info = strict_json(read(folder, by_name["preflight-named"]))
            require(same(len(source), info["native"]["c_bytes"]), "wrong named C byte count")


def verify(folder, attempt, compiler_hash, cc_hash, cases, target=None):
    record = strict_json((folder / "record.json").read_bytes())
    require(record["attempt"] == attempt, "unexpected or replayed attempt")
    require(record["compiler"]["sha256"] == compiler_hash, "unexpected compiler digest")
    require(record["cc"]["sha256"] == cc_hash, "unexpected C driver digest")
    expected = encode(plan(cases))
    require((folder / "plan.json").read_bytes() == expected, "case plan changed")
    require(record["inventory_sha256"] == digest(expected), "wrong inventory identity")
    rows = record["cases"]
    require([r["id"] for r in rows] == [c["id"] for c in cases], "missing, duplicate or reordered case")
    for row, case in zip(rows, cases, strict=True):
        validate_row(folder, row, case, attempt, record["compiler"], record["cc"], target)
        if "cc" in row:
            receipt = folder / "children" / (case["id"] + ".json")
            require(same(strict_json(receipt.read_bytes()), row["cc"]), "wrong child record")
    log = (folder / "attempts.jsonl").read_bytes().splitlines()
    require(same([strict_json(line) for line in log], rows), "attempt log differs")
    check_emission(folder, rows)
    return record


def from_ticket(folder, ticket, attempt, compiler_hash, cc_hash, cases, target=None):
    receipt = strict_json(ticket.read_bytes())
    require(receipt["attempt"] == attempt, "unexpected ticket for this attempt")
    require(file_digest(folder / "record.json") == receipt["record_sha256"], "changed record")
    require(receipt["cases"] == len(cases), "wrong ticket count")
    return verify(folder, attempt, compiler_hash, cc_hash, cases, target)


def compare(first, second):
    require(first["attempt"] != second["attempt"], "same attempt presented twice")
    require(first["inventory_sha256"] == second["inventory_sha256"], "different inventories")
    changed = []
    for left, right in zip(first["cases"], second["cases"], strict=True):
        name = left["id"]
        require(right["id"] == name, f"{name} missing case")
        for role in ("compiler", "cc", "program"):
            if role in left or role in right:
                a, b = left[role], right[role]
                require(a["cwd"] != b["cwd"], f"{name} reused directory")
                for key in ("stdin", "stdout", "stderr", "exit"):
                    require(same(a[key], b[key]), f"{name} {role} {key} mismatch")
        if "cc" in left:
            require(left["cc"]["source"] == right["cc"]["source"], f"{name} C changed")
            if left["image"] != right["image"]:
                changed.append(name)
    return {"cases": len(first["cases"]), "different_image_bytes": changed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    record = actions.add_parser("capture", help="store a fresh attempt in a new directory")
    record.add_argument("--compiler", type=Path, required=True)
    record.add_argument("--cc", type=Path, required=True)
    record.add_argument("--attempt", required=True)
    record.add_argument("--output", type=Path, required=True)
    pair = actions.add_parser("compare", help="check two attempts against the current inventory")
    pair.add_argument("first", type=Path)
    pair.add_argument("second", type=Path)
    pair.add_argument("--first-ticket", type=Path, required=True)
    pair.add_argument("--second-ticket", type=Path, required=True)
    pair.add_argument("--first-id", required=True, help="expected ID from the original request")
    pair.add_argument("--second-id", required=True, help="expected ID from the original request")
    pair.add_argument("--second-sha256", help="independent pin for a separate second build")
    pair.add_argument("--target", choices=reference_cases.TARGETS,
                      help="native target that made both captures (defaults to local host)")
    for command in (record, pair):
        command.add_argument("--sha256", required=True, help="expected compiler digest")
        command.add_argument("--cc-sha256", required=True, help="expected C driver digest")
    args = parser.parse_args()
    target = args.target if args.action == "compare" else reference_cases.host_target()
    cases = reference_cases.cases(target)
    if args.action == "capture":
        compiler = identity(args.compiler, args.sha256)
        cc = identity(args.cc, args.cc_sha256)
        result = capture(args.output.resolve(), args.attempt, compiler, cc, cases)
        print(json.dumps({"attempt": args.attempt, "cases": len(result["cases"]),
                          "record_sha256": file_digest(args.output / "record.json")}))
    else:
        first = from_ticket(args.first, args.first_ticket, args.first_id, args.sha256, args.cc_sha256, cases, target)
        other = args.second_sha256 or args.sha256
        second = from_ticket(args.second, args.second_ticket, args.second_id, other, args.cc_sha256, cases, target)
        print(json.dumps(compare(first, second)))


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["_cc"]:
            sys.exit(driver(sys.argv[2:]))
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"reference check failed: {error}")
