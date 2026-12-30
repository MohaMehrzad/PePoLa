"""Inspect one PePoLa slot or validate alternatives in private copies of all declared callers.

Read one JSON request on stdin. Never publish a change. See docs/phase-4d.md.
"""

import argparse
import hashlib
import itertools
import json
import math
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

VERSION = "0.2.2"
TOOL = (
    Path(__file__).resolve().parents[1]
    / "target/release"
    / ("pepola.exe" if os.name == "nt" else "pepola")
)
NATIVE_TARGET = "windows-x86_64" if os.name == "nt" else "host"
IDENT = r"[a-z][a-z0-9_]{0,63}"
MODULE_FILE = IDENT + r"\.pep"
STANDARD = {"math", "geometry", "strings"}
MAX_REQUEST = 256 * 1024
MAX_CASES = 256
MAX_TARGETS = 8
MAX_FILES = 64
MAX_SOURCE = 65535
MAX_GRAPH_BYTES = 1024 * 1024
MAX_INPUT_BYTES = 8192
DEFAULT_FUEL = 1_000_000
U32 = 2**32 - 1
TIMEOUT = 120
PER_COMMAND = 20


class Invalid(ValueError):
    """Invalid request or project. No evidence can be issued."""


class Unresolved(Exception):
    """A required observation could not be completed."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def unique_object(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "duplicate JSON field")
    return obj


def fields(obj, required, optional=()):
    require(
        isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional),
        f"expected {', '.join(required)} with optional {', '.join(optional)}",
    )


def text(value, limit=MAX_INPUT_BYTES):
    return isinstance(value, str) and "\0" not in value and 0 < len(value.encode("utf-8")) <= limit


def uint(value, maximum=U32):
    return type(value) is int and 0 <= value <= maximum


def validate_cases(root):
    fields(root, ("file", "cases"), ("domain",))
    cases = root["cases"]
    require(isinstance(cases, list) and len(cases) <= MAX_CASES, "invalid caller case list")
    seen = set()
    for case in cases:
        fields(case, ("args", "expect"))
        args = case["args"]
        require(
            isinstance(args, list)
            and len(args) <= 64
            and all(map(text, args))
            and len(encoded(args)) <= MAX_INPUT_BYTES
            and text(case["expect"]),
            "cases need an array of PePoLa value strings and an expected value string",
        )
        require(tuple(args) not in seen, "duplicate case arguments")
        seen.add(tuple(args))
    if "domain" in root:
        bounds = root["domain"]
        require(isinstance(bounds, list) and 1 <= len(bounds) <= 64, "invalid domain")
        require(
            all(
                b == "bool"
                or (isinstance(b, list) and len(b) == 2 and all(map(uint, b)) and b[0] <= b[1])
                for b in bounds
            ),
            "expected bool or an inclusive u32 interval per argument",
        )
        # Reject large products before itertools.product materializes its inputs.
        size = math.prod(2 if b == "bool" else b[1] - b[0] + 1 for b in bounds)
        require(size == len(seen), "the domain needs one case per input tuple")
        axes = [
            ("false", "true") if b == "bool" else map(str, range(b[0], b[1] + 1))
            for b in bounds
        ]
        require(all(row in seen for row in itertools.product(*axes)), "domain and cases differ")


def validate(req):
    fields(req, ("file", "entry", "path", "roots"), ("fuel", "base", "before", "candidates"))
    roots = req["roots"]
    require(isinstance(roots, list) and 1 <= len(roots) <= MAX_TARGETS, "expected 1 to 8 roots")
    for root in roots:
        validate_cases(root)
    names = [root["file"] for root in roots]
    require(
        all(text(name) and re.fullmatch(MODULE_FILE, name) for name in [*names, req["file"]]),
        "use sibling filenames such as main.pep",
    )
    require(len(names) == len(set(names)), "duplicate root")
    require(
        text(req["entry"])
        and re.fullmatch(IDENT, req["entry"])
        and not req["entry"].startswith("test_"),
        "expected a non-test function name",
    )
    path = req["path"]
    require(
        isinstance(path, list) and len(path) < 64 and all(uint(i, 65535) for i in path),
        "invalid slot path",
    )
    require(uint(req.get("fuel", DEFAULT_FUEL)), "fuel must be a u32")
    if req.keys() & {"base", "before", "candidates"}:
        require(
            all(k in req for k in ("base", "before", "candidates")),
            "comparison needs base, before and candidates",
        )
        choices = req["candidates"]
        require(
            text(req["base"])
            and text(req["before"], MAX_SOURCE)
            and isinstance(choices, list)
            and 0 < len(choices) <= 16
            and all(map(text, choices)),
            "expected 1 to 16 expression strings",
        )


def snapshot(folder):
    """The small input boundary includes even currently unreferenced .pep siblings."""
    require(folder.is_dir() and not folder.is_symlink(), "expected a regular project directory")
    data = {}
    total = 0
    for path in folder.iterdir():
        if not path.name.lower().endswith(".pep"):
            continue
        before = path.lstat()
        require(
            stat.S_ISREG(before.st_mode)
            and before.st_nlink == 1
            and not (getattr(before, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            f"expected unlinked regular file {path.name}",
        )
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as fp:
            require(os.path.samestat(before, os.fstat(fp.fileno())), "file changed while opening")
            raw = fp.read(MAX_SOURCE + 1)
        total += len(raw)
        require(
            len(raw) <= MAX_SOURCE and total <= MAX_GRAPH_BYTES and len(data) < MAX_FILES,
            "flat project exceeds companion limits",
        )
        data[path.name] = raw
    return data


@dataclass(frozen=True)
class Tool:
    exe: Path
    deadline: float

    def call(self, directory, *args, binary=None):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise Unresolved("comparison deadline exceeded")
        process = subprocess.run(
            [binary, "--json", *args] if binary else [self.exe, args[0], "--json", *args[1:]],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            check=False,
            capture_output=True,
            timeout=min(
                remaining, 90 if args and args[0] == "build" and not binary else PER_COMMAND
            ),
        )
        if process.returncode not in (0, 1, 2, 3, 4):
            raise Unresolved(f"tool error {process.returncode} at {args[0]}")
        try:
            result = json.loads(process.stdout)
            events = [json.loads(line) for line in process.stderr.splitlines()]
        except (ValueError, UnicodeError) as e:
            raise Unresolved("invalid tool response") from e
        if (
            not isinstance(result, dict)
            or result.get("v") != 1
            or result.get("tool_version") != VERSION
        ):
            raise Unresolved("expected PePoLa 0.2.2 protocol v1")
        if result.get("ok") is not (process.returncode == 0):
            raise Unresolved("inconsistent tool status")
        if any(
            not isinstance(e, dict) or e.get("source_id") != result.get("source_id") for e in events
        ):
            raise Unresolved("unattributed trace")
        if events:
            result["events"] = events
        return result

    def checked(self, directory, *args):
        result = self.call(directory, *args)
        if not result["ok"]:
            kind = Unresolved if result["code"] in {"L001", "H001", "V001"} else Invalid
            raise kind(f"{args[0]} {args[1]}: {result['code']} {result.get('message', '')}")
        return result


def qualified(module, name):
    return ("root::" if module in STANDARD else "") + module + "::" + name


def stage(directory, files):
    for name, raw in files.items():
        (directory / name).write_bytes(raw)


def inventory(tool, directory, name):
    result = tool.checked(directory, "check", name)
    require(result["modules"], "expected a named module (.pep)")
    exact_names = {p.name for p in directory.iterdir()}
    for unit in result["modules"][1:]:
        if not unit["embedded"]:
            require(
                unit["module"] + ".pep" in exact_names, "import filename must match case exactly"
            )
    return result


def slot_at(tool, directory, req, module, entry_file):
    slot = tool.checked(
        directory,
        "inspect",
        entry_file,
        "--entry",
        qualified(module, req["entry"]),
        "--path",
        encoded(req["path"]).decode(),
    )
    require(
        not slot["embedded"]
        and slot["file"] == req["file"]
        and slot["module"] == module
        and slot["path"] == req["path"],
        "slot does not belong to the selected file",
    )
    return slot


def validate_values(root, main):
    # Exhaustive tables use canonical literals for both supported argument types.
    parameters = list(main["inputs"].values())
    for case in root["cases"]:
        require(len(case["args"]) == len(parameters), "caller argument count mismatch")
        typed = [*zip(parameters, case["args"]), (main["type"], case["expect"])]
        for kind, val in typed:
            if kind == "u32":
                require(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", val) and int(val) <= U32,
                    "use canonical u32 literals",
                )
            elif kind == "bool":
                require(val in ("true", "false"), "use canonical boolean literals")


def describe(tool, directory, req):
    edit = inventory(tool, directory, req["file"])
    module = edit["modules"][0]["module"]
    local = slot_at(tool, directory, req, module, req["file"])
    contexts = {}
    for root in req["roots"]:
        name = root["file"]
        graph = inventory(tool, directory, name)
        origin = graph["modules"][0]["module"]
        main = tool.checked(
            directory, "inspect", name, "--entry", qualified(origin, "main"), "--path", "[]"
        )
        require(main["file"] == name and not main["embedded"], "root must own main")
        validate_values(root, main)
        if "domain" in root:
            require(
                list(main["inputs"].values()) == [
                    "bool" if axis == "bool" else "u32" for axis in root["domain"]
                ],
                "finite domains must match the caller's parameter types in order",
            )
        selected = slot_at(tool, directory, req, module, name)
        # A caller with another type of the same name can add a module qualifier.
        for field in ("module_source_id", "source_span", "before", "mode"):
            require(selected[field] == local[field], "caller resolves a different expression")
        require(
            selected["source_id"] == main["source_id"] == graph["source_id"],
            "inconsistent root revision",
        )
        contexts[name] = {
            "entry": qualified(origin, "main"),
            "symbol": selected["symbol"],
            "type": selected["type"],
            "source_id": graph["source_id"],
            "modules": graph["modules"],
        }
    packet = {
        k: local[k]
        for k in (
            "file",
            "module",
            "path",
            "before",
            "type",
            "mode",
            "inputs",
            "bindings",
            "effects",
            "source_span",
        )
    }
    packet["entry"] = req["entry"]
    return local, packet, contexts


def candidate(tool, directory, req, local, original, expr):
    """Splice one raw UTF-8 range, never replace the file with a formatted preview."""
    name = req["file"]
    response = tool.call(
        directory,
        "preview",
        name,
        "--entry",
        qualified(local["module"], req["entry"]),
        "--path",
        encoded(req["path"]).decode(),
        "--base",
        local["source_id"],
        "--before",
        local["before"],
        "--expr",
        expr,
    )
    if not response["ok"]:
        return None, response
    require(response["base"] == local["source_id"], "preview used a different revision")
    path = directory / name
    try:
        path.write_bytes(response["source"].encode())
        replacement = slot_at(tool, directory, req, local["module"], name)["before"]
        lo, hi = local["source_span"]
        revised = (
            original
            if replacement == local["before"]
            else (original[:lo] + replacement.encode() + original[hi:])
        )
        if len(revised) > MAX_SOURCE:
            return None, {"code": "L001", "message": "raw edit exceeds the file limit"}
        path.write_bytes(revised)
        actual = tool.checked(directory, "fmt", name)
        require(actual["source"] == response["source"], "spliced bytes changed the preview")
        return revised, None
    finally:
        path.write_bytes(original)


def verify_root(tool, directory, req, root, context, native):
    name = root["file"]
    bindings = ("--entry", context["entry"])
    fuel = ("--fuel", str(req.get("fuel", DEFAULT_FUEL)))
    revision = context["source_id"]

    def observe(*args, binary=None):
        response = tool.call(directory, *args, binary=binary)
        if response.get("source_id") != revision:
            raise Unresolved(f"{name}: unexpected runtime revision")
        return response

    preflight = observe("check", name, "--native", *bindings)
    tests = observe("test", name, *fuel)
    record = {
        "file": name,
        "source_id": revision,
        "preflight": preflight["ok"],
        "tests": tests,
        "native_builds": [],
        "cases": 0,
        "covered": False,
    }
    problems = []
    if not preflight["ok"]:
        problems.append(f"native preflight: {preflight['code']}")
    if not tests.get("complete") or not tests.get("tests"):
        problems.append("test suite missing or incomplete")
    if not root["cases"]:
        problems.append("no independent caller cases")
    binaries = []
    if not problems and native:
        for opt in ("0", "2"):
            exe = directory / (f"run-{name[:-4]}-{opt}" + (".exe" if os.name == "nt" else ""))
            build = observe(
                "build", name, *bindings, "--target", NATIVE_TARGET, "--opt", opt, "-o", str(exe)
            )
            if build["ok"] and build.get("target") != NATIVE_TARGET:
                raise Unresolved("unexpected native target")
            if not build["ok"]:
                problems.append(f"build -O{opt} failed")
                continue
            binaries.append(exe)
            record["native_builds"].append({"opt": opt, "sha256": digest(exe.read_bytes())})

    for index, case in enumerate(root["cases"]):
        inputs = (*fuel, "--", *case["args"])
        run = observe("run", name, *bindings, "--trace", *inputs)
        events = run.get("events", ())
        visited = any(
            e.get("event") == "enter"
            and e.get("symbol") == context["symbol"]
            and e.get("path") == req["path"]
            for e in events
        )
        if visited:
            record["covered"] = True
        elif any(e.get("event") == "truncated" for e in events):
            visited = None
        if not run["ok"] and not run.get("code", "").startswith("trap."):
            problems.append(f"case {index}: {run['code']}")
            break
        record["cases"] += 1
        if not run["ok"] or run["value"] != case["expect"]:
            record.setdefault(
                "counterexample",
                {
                    **case,
                    "actual": run.get("value"),
                    "trap": run.get("code"),
                    "slot_visited": visited,
                    "failure_at": {
                        k: run[k]
                        for k in ("file", "symbol", "path", "span", "source_span")
                        if k in run
                    }
                    if not run["ok"]
                    else None,
                    "steps": run["steps"],
                },
            )
        for binary in binaries:
            actual = observe(*inputs, binary=binary)
            fields_to_match = (
                "ok",
                "value",
                "steps",
                "code",
                "symbol",
                "path",
                "source_span",
                "span",
                "stage",
                "type",
            )
            if any(run.get(k) != actual.get(k) for k in fields_to_match):
                problems.append(f"native disagreement at case {index} in {binary.name}")
                break
        if problems and problems[-1].startswith("native disagreement"):
            break
    if not record["covered"]:
        problems.append("caller cases did not demonstrate a visit to the slot")
    if problems:
        record.update(status="inconclusive", reasons=problems)
    elif not tests["ok"] or tests["failed"] or "counterexample" in record:
        record["status"] = "counterexample"
    elif "domain" in root:
        record.update(
            status="proved_within_scope",
            domain=root["domain"],
            method="exhaustive agreement with the supplied finite table",
        )
    else:
        record["status"] = "samples_passed"
    return record


def graph_identity(graph):
    units = [(u["module"], u["embedded"], u["imports"]) for u in graph["modules"]]
    return graph["entry"], graph["symbol"], graph["type"], units


def assess(tool, files, req, contexts, native):
    with tempfile.TemporaryDirectory(prefix="pepola-check-") as folder:
        directory = Path(folder)
        stage(directory, files)
        _, _, current = describe(tool, directory, req)
        results = []
        for root in req["roots"]:
            name = root["file"]
            current_root = current[name]

            require(
                graph_identity(contexts[name]) == graph_identity(current_root),
                "caller type, binding or import graph changed",
            )
            results.append(verify_root(tool, directory, req, root, current_root, native))
        require(snapshot(directory) == files, "staged source changed")
    outcomes = {r["status"] for r in results}
    verdict = next(
        v
        for v in ("inconclusive", "counterexample", "samples_passed", "proved_within_scope")
        if v in outcomes
    )
    return {"status": verdict, "roots": results, "sha256": digest(files[req["file"]])}


def compare(tool, directory, files, req, local, contexts, native):
    original = files[req["file"]]
    baseline = assess(tool, files, req, contexts, native)
    reports = {"original": baseline}
    versions = {"original": original}
    for index, expr in enumerate(req["candidates"]):
        key = str(index)
        revised, error = candidate(tool, directory, req, local, original, expr)
        if error is not None:
            reports[key] = {
                "status": "invalid"
                if error["code"] in {"N001", "P001", "R001", "S001", "T001"}
                else "inconclusive",
                "error": error,
            }
            continue
        previous = next((i for i, value in versions.items() if value == revised), None)
        if previous is not None:
            reports[key] = {"status": "duplicate", "same_as": previous}
            continue
        versions[key] = revised
        try:
            reports[key] = assess(tool, {**files, req["file"]: revised}, req, contexts, native)
        except Unresolved as error:
            reports[key] = {"status": "inconclusive", "reason": str(error)}
    passing = [
        i for i, r in reports.items() if r["status"] in ("samples_passed", "proved_within_scope")
    ]
    result = {"reports": reports, "passing": passing}
    if any(r["status"] == "inconclusive" for r in reports.values()):
        result["decision"] = "inconclusive"
    elif len(passing) != 1:
        result["decision"] = "ambiguous" if passing else "none"
    elif passing[0] == "original":
        result["decision"] = "keep"
    else:
        selected = passing[0]
        result.update(
            decision="propose", choice=int(selected), source=versions[selected].decode("utf-8")
        )
    return result


def backend(native):
    if not native:
        return None
    compiler = (os.getenv("ZIG") or "zig") if os.name == "nt" else "cc"
    location = shutil.which(compiler)
    if location is None or not Path(location).is_absolute():
        raise Unresolved("native checks need a trusted compiler on an absolute search path")
    with Path(location).open("rb") as handle:
        return {
            "target": NATIVE_TARGET,
            "driver": Path(location).name,
            "sha256": hashlib.file_digest(handle, "sha256").hexdigest(),
        }


def review(folder, request, compiler=TOOL, *, native=False, full=False):
    """Check a single request. No approval, publication or write to the source tree."""
    validate(request)
    folder = folder.absolute()
    require(not folder.is_symlink(), "root must be a real directory")
    original_folder = folder
    original_tool = compiler.absolute()
    folder = folder.resolve(strict=True)
    binary = original_tool.resolve(strict=True)
    require(binary.is_file(), "compiler must be a file")
    tool = Tool(binary, time.monotonic() + TIMEOUT)
    raw_tool = binary.read_bytes()
    files = snapshot(folder)
    required = [request["file"], *(root["file"] for root in request["roots"])]
    require(all(name in files for name in required), "missing edit file or caller")
    config = {k: v for k, v in request.items() if k not in ("base", "before", "candidates")}
    config.setdefault("fuel", DEFAULT_FUEL)
    stamp = {
        "protocol": 1,
        "tool": digest(raw_tool),
        "version": VERSION,
        "native": native,
        "backend": backend(native),
        "host": [platform.system(), platform.machine()],
        "project": str(folder),
        "sources": {k: digest(v) for k, v in files.items()},
        "settings": config,
    }
    base = digest(encoded(stamp))
    if "candidates" in request:
        require(base == request["base"], "stale project, compiler, settings or caller obligations")
    with tempfile.TemporaryDirectory(prefix="pepola-review-") as tmp:
        directory = Path(tmp)
        stage(directory, files)
        local, packet, contexts = describe(tool, directory, request)
        answer = {
            "v": 1,
            "base": base,
            "before": local["before"],
            "slot": packet,
            "compiler_sha256": stamp["tool"],
            "backend": stamp["backend"],
            "native": native,
            "callers": {name: info["source_id"] for name, info in contexts.items()},
        }
        if full:
            answer.update(
                contexts=contexts,
                files=stamp["sources"],
                parent=local["parent"],
                cases=config["roots"],
            )
        if "candidates" in request:
            require(request["before"] == local["before"], "slot differs from before")
            answer.update(compare(tool, directory, files, request, local, contexts, native))
        require(snapshot(directory) == files, "scratch inputs changed")
    if (
        original_folder.is_symlink()
        or original_folder.resolve(strict=True) != folder
        or original_tool.resolve(strict=True) != binary
        or binary.read_bytes() != raw_tool
        or snapshot(folder) != files
        or backend(native) != stamp["backend"]
    ):
        raise Unresolved("source or compiler changed during review")
    if time.monotonic() >= tool.deadline:
        raise Unresolved("comparison deadline exceeded")
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--tool", type=Path, default=TOOL, help="trusted compiler binary")
    parser.add_argument(
        "--native", action="store_true", help="build and execute both optimization levels"
    )
    parser.add_argument(
        "--full", action="store_true", help="include caller obligations and import provenance"
    )
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        require(len(raw) <= MAX_REQUEST, "oversize request")
        req = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        result = review(args.project, req, args.tool, native=args.native, full=args.full)
        code = 0 if result.get("decision") in (None, "propose", "keep") else 1
    except (Invalid, ValueError, RecursionError) as e:
        result, code = {"v": 1, "decision": "rejected", "error": str(e)}, 2
    except (Unresolved, OSError, subprocess.TimeoutExpired) as e:
        result, code = {"v": 1, "decision": "inconclusive", "error": str(e)}, 3
    print(encoded(result).decode())
    return code


if __name__ == "__main__":
    sys.exit(main())
