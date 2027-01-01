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

if __package__:
    from . import protocol
else:
    if sys.flags.isolated:
        # diagnose.py starts this script with -I. Resolve its trusted sibling
        # from the script's actual directory, never the reviewed checkout.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    import protocol

VERSION = protocol.VERSION
Unresolved = protocol.Unresolved
TOOL = (
    Path(__file__).resolve().parents[1]
    / "target/release"
    / ("pepola.exe" if os.name == "nt" else "pepola")
)
NATIVE_TARGET = "windows-x86_64" if os.name == "nt" else "host"
IDENT = r"[a-z][a-z0-9_]{0,63}"
MODULE_FILE = IDENT + r"\.pep"
STANDARD = protocol.STANDARD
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


def require(condition, message):
    if not condition:
        raise Invalid(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def wire(value):
    """Request capacity is measured as compact UTF-8, separately from versioned IDs."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def unique_object(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "duplicate JSON field")
    return obj


def detached(request):
    """Copy before validation. Never bind the review ID to a mutable caller view."""
    # A Python caller may repeat references. Bound the expanded copy before
    # materializing it, then check the precise compact UTF-8 length below.
    remaining = MAX_REQUEST

    def consume(size):
        nonlocal remaining
        remaining -= size
        require(remaining >= 0, "oversize request")

    def copy(item, depth):
        require(depth <= 12, "request exceeds nesting limit")
        consume(1)
        if type(item) is list:
            return [copy(v, depth + 1) for v in item]
        if type(item) is dict:
            for k in item:
                require(type(k) is str, "expected string field names")
                consume(len(k) + 3)
            return {k: copy(v, depth + 1) for k, v in item.items()}
        require(item is None or type(item) in (str, int, bool), "unexpected request value")
        if type(item) is str:
            consume(len(item) + 1)
        elif type(item) is int:
            require(0 <= item <= U32, "expected a u32 request integer")
            consume(len(str(item)) - 1)
        elif type(item) is bool or item is None:
            consume(4 if item is False else 3)
        return item

    value = copy(request, 0)
    require(len(wire(value)) <= MAX_REQUEST, "oversize request")
    return value


def compiler_bytes(path):
    before = path.stat()
    require(stat.S_ISREG(before.st_mode), "compiler must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NOFOLLOW", 0)), "rb") as stream:
        require(
            os.path.samestat(before, os.fstat(stream.fileno())), "compiler changed while opening"
        )
        return stream.read()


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
        fields(case, ("args",), ("expect", "trap", "steps", "at"))
        require(("expect" in case) != ("trap" in case), "supply exactly one value or trap")
        if "trap" in case:
            require(text(case["trap"]) and case["trap"] in protocol.TRAPS, "unknown expected trap")
        if "at" in case:
            fields(case["at"], ("symbol", "path"))
            at = case["at"]
            require(
                "trap" in case
                and text(at["symbol"])
                and isinstance(at["path"], list)
                and len(at["path"]) < 64
                and all(uint(i, 65535) for i in at["path"]),
                "trap attribution requires a symbol and path",
            )
        if "steps" in case:
            require(uint(case["steps"]) and case["steps"] > 0, "steps must be a positive u32")
        args = case["args"]
        require(
            isinstance(args, list)
            and len(args) <= 64
            and all(map(text, args))
            and len(wire(args)) <= MAX_INPUT_BYTES
            and ("trap" in case or text(case["expect"])),
            "cases need an array of PePoLa value strings and an expected value string",
        )
        require(tuple(args) not in seen, "duplicate case arguments")
        seen.add(tuple(args))
    if "domain" in root:
        rows = domain_inputs(root["domain"])
        require(len(rows) == len(seen), "the domain needs one case per input tuple")
        require(all(row in seen for row in rows), "domain and cases differ")


def domain_inputs(bounds):
    """The same finite domain definition serves case synthesis and caller review."""
    require(isinstance(bounds, list) and 1 <= len(bounds) <= 64, "invalid domain")
    require(
        all(
            b == "bool"
            or (isinstance(b, list) and len(b) == 2 and all(map(uint, b)) and b[0] <= b[1])
            for b in bounds
        ),
        "expected bool or an inclusive u32 interval per argument",
    )
    size = math.prod(2 if b == "bool" else b[1] - b[0] + 1 for b in bounds)
    require(size <= MAX_CASES, "domain exceeds caller case limit")
    axes = [("false", "true") if b == "bool" else map(str, range(b[0], b[1] + 1)) for b in bounds]
    return list(itertools.product(*axes))


def validate(req):
    fields(
        req, ("file", "entry", "path", "roots"), ("fuel", "base", "before", "candidates", "scope")
    )
    require(req.get("scope", "declared") in ("declared", "all"), "expected declared or all scope")
    roots = req["roots"]
    discover = req.get("scope") == "all" and "candidates" not in req
    require(
        isinstance(roots, list) and int(not discover) <= len(roots) <= MAX_TARGETS,
        "expected 1 to 8 roots, or an empty list for discovery",
    )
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
            and all(text(choice) and not choice.startswith("--") for choice in choices),
            "expected 1 to 16 expression strings",
        )


def real_directory(folder):
    """Inspect the leaf before resolving it. Windows junctions are not symlinks."""
    try:
        entry = folder.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISDIR(entry.st_mode) and not (
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def snapshot(folder):
    """The small input boundary includes even currently unreferenced .pep siblings."""
    require(real_directory(folder), "expected a regular project directory")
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
        return protocol.response(process, args, binary)

    def checked(self, directory, *args):
        result = self.call(directory, *args)
        protocol.ensure(
            isinstance(result, dict) and type(result.get("ok")) is bool, "missing response status"
        )
        if not result["ok"]:
            protocol.ensure(text(result.get("code")), "missing tool error")
            kind = Unresolved if result["code"] in {"L001", "H001", "V001"} else Invalid
            raise kind(f"{args[0]} {args[1]}: {result['code']} {result.get('message', '')}")
        if args[0] == "check":
            protocol.graph(result)
        if args[0] == "inspect" and "--path" in args:
            protocol.slot(result)
        if args[0] == "fmt":
            protocol.ensure(text(result.get("source"), MAX_SOURCE), "missing formatted source")
        return result


def qualified(module, name):
    return ("root::" if module in STANDARD else "") + module + "::" + name


def stage(directory, files):
    for name, raw in files.items():
        (directory / name).write_bytes(raw)


def source_label(data, kind="k"):
    """Repeat the compiler's raw, non-authoritative revision label on staged bytes."""
    value = 14_695_981_039_346_656_037
    for byte in data:
        value = ((value ^ byte) * 1_099_511_628_211) & 0xFFFFFFFFFFFFFFFF
    return f"{kind}-{len(data)}-{value:016x}"


def inventory(tool, directory, name, *, allow_kernel=False):
    result = tool.checked(directory, "check", name)
    # A valid record for a different sibling must never make an application
    # disappear from discovery, even when it appears to be anonymous.
    if not result["modules"]:
        require(allow_kernel, "expected a named module (.pep)")
        protocol.ensure(
            result["source_id"] == source_label((directory / name).read_bytes()),
            "anonymous source revision differs from input",
        )
        return result
    exact_names = {p.name for p in directory.iterdir()}
    package = bytearray()
    for index, unit in enumerate(result["modules"]):
        filename = name if index == 0 else unit["module"] + ".pep"
        if unit["embedded"]:
            source = Path(__file__).resolve().parents[1] / "stdlib" / filename
        else:
            require(filename in exact_names, "import filename must match case exactly")
            source = directory / filename
        raw = source.read_bytes()
        protocol.ensure(
            unit["source_id"] == source_label(raw), "module revision differs from input"
        )
        package.extend(len(raw).to_bytes(4, "little"))
        package.extend(raw)
    protocol.ensure(
        result["source_id"] == source_label(package, "m"), "package revision differs from input"
    )
    return result


def functions(tool, directory, name, graph):
    """Resolve numeric edges only inside one checked revision."""
    view = tool.checked(directory, "inspect", name)
    rows, signatures = view.get("functions"), view.get("signatures")
    protocol.ensure(
        view.get("source_id") == graph["source_id"]
        and type(rows) is list
        and type(signatures) is list
        and len(rows) == graph["functions"] == len(signatures),
        "invalid call graph inventory",
    )
    seen = set()
    for row, signature in zip(rows, signatures, strict=True):
        protocol.ensure(
            type(row) is dict
            and text(row.get("symbol"))
            and row["symbol"] not in seen
            and type(signature) is str
            and signature.startswith("fn " + row["symbol"] + "(")
            and uint(row.get("unit"), len(graph["modules"]) - 1),
            "inconsistent call graph symbol",
        )
        calls = row.get("calls")
        protocol.ensure(
            type(calls) is list
            and all(uint(i, len(rows) - 1) for i in calls)
            and calls == sorted(set(calls)),
            "invalid call graph edge",
        )
        seen.add(row["symbol"])
    return rows


def spelling(symbol):
    return symbol.rsplit("::", 1)[-1]


def test_names(rows):
    return [row["symbol"] for row in rows if spelling(row["symbol"]).startswith("test_")]


def discover(tool, directory, files, req, local):
    """Find every sibling main with a static path to the edited function.

    A complete scan fails closed on a broken sibling. Only compiler-resolved
    edges count. An unrelated import or a same-spelled function is insufficient.
    """
    required, extra_tests, anonymous = [], [], []
    for name in sorted(files):
        require(re.fullmatch(MODULE_FILE, name), "all scope requires canonical sibling filenames")
        graph = inventory(tool, directory, name, allow_kernel=True)
        if not graph["modules"]:
            anonymous.append(name)
            continue
        target_units = set()
        for i, unit in enumerate(graph["modules"]):
            filename = name if i == 0 else unit["module"] + ".pep"
            if unit["embedded"]:
                continue
            require(filename in files, "import filename must match case exactly")
            if filename == req["file"]:
                protocol.ensure(
                    unit["source_id"] == local["module_source_id"]
                    and unit["module"] == local["module"],
                    "inconsistent edit unit",
                )
                target_units.add(i)
        if not target_units:
            continue
        rows = functions(tool, directory, name, graph)
        target = [
            i
            for i, row in enumerate(rows)
            if row["unit"] in target_units and spelling(row["symbol"]) == req["entry"]
        ]
        protocol.ensure(len(target) == 1, "missing or ambiguous edited function")
        parents = [[] for _ in rows]
        for caller, row in enumerate(rows):
            for child in row["calls"]:
                parents[child].append(caller)
        reachable, work = set(target), list(target)
        while work:
            for caller in parents[work.pop()]:
                if caller not in reachable:
                    reachable.add(caller)
                    work.append(caller)
        local_names = [spelling(rows[i]["symbol"]) for i in reachable if rows[i]["unit"] == 0]
        if "main" in local_names:
            required.append(name)
        elif any(spelling(rows[i]["symbol"]).startswith("test_") for i in reachable):
            extra_tests.append(name)
    supplied = {r["file"] for r in req["roots"]}
    require(supplied <= set(required), "declared root has no main reaching this function")
    return {
        "required": required,
        "missing": sorted(set(required) - supplied),
        "test_only": extra_tests,
        "anonymous": anonymous,
        "scanned": len(files),
    }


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
        typed = list(zip(parameters, case["args"], strict=True))
        if "expect" in case:
            typed.append((main["type"], case["expect"]))
        for kind, val in typed:
            if kind == "u32":
                require(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", val) and int(val) <= U32,
                    "use canonical u32 literals",
                )
            elif kind == "bool":
                require(val in ("true", "false"), "use canonical boolean literals")


def matches(case, actual):
    if "steps" in case and case["steps"] != actual["steps"]:
        return False
    if "expect" in case:
        return actual["ok"] and actual["value"] == case["expect"]
    return (
        not actual["ok"]
        and actual.get("code") == case["trap"]
        and all(actual.get(k) == v for k, v in case.get("at", {}).items())
    )


def describe(tool, directory, req):
    edit = inventory(tool, directory, req["file"])
    module = edit["modules"][0]["module"]
    local = slot_at(tool, directory, req, module, req["file"])
    protocol.ensure(
        local["source_id"] == edit["source_id"]
        and local["module_source_id"] == edit["modules"][0]["source_id"],
        "edited slot used a different revision",
    )
    contexts = {}
    for root in req["roots"]:
        name = root["file"]
        graph = inventory(tool, directory, name)
        index = functions(tool, directory, name, graph)
        origin = graph["modules"][0]["module"]
        main = tool.checked(
            directory, "inspect", name, "--entry", qualified(origin, "main"), "--path", "[]"
        )
        require(main["file"] == name and not main["embedded"], "root must own main")
        validate_values(root, main)
        if "domain" in root:
            require(
                list(main["inputs"].values())
                == ["bool" if axis == "bool" else "u32" for axis in root["domain"]],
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
            "main": main["symbol"],
            "parameters": [{"name": k, "type": v} for k, v in main["inputs"].items()],
            "return": main["type"],
            "test_names": test_names(index),
            "symbol": selected["symbol"],
            "source_span": selected["source_span"],
            "span": selected["span"],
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
    packet["input_order"] = list(local["inputs"].keys())
    return local, packet, contexts


def _word_byte(byte):
    return 48 <= byte <= 57 or 65 <= byte <= 90 or 97 <= byte <= 122 or byte == 95


def splice(original, lo, hi, replacement):
    """Preserve raw bytes outside [lo, hi] while preventing adjacent token merges."""
    prefix, suffix = original[:lo], original[hi:]
    left = (
        b" "
        if prefix and replacement and _word_byte(prefix[-1]) and _word_byte(replacement[0])
        else b""
    )
    right = (
        b" "
        if replacement
        and suffix
        and _word_byte(replacement[-1])
        and (_word_byte(suffix[0]) or suffix[0] in b".-")
        else b""
    )
    return prefix + left + replacement + right + suffix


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
    protocol.ensure(type(response.get("ok")) is bool, "missing preview status")
    if not response["ok"]:
        protocol.ensure(text(response.get("code")), "missing preview error")
        if response["code"] in {"E001", "E002", "N001", "P001", "R001", "S001", "T001"}:
            protocol.ensure(
                protocol.revision(response.get("source_id"))
                and response.get("base") == local["source_id"]
                and response.get("submitted") == expr
                and response.get("requested_symbol") == local["symbol"]
                and encoded(response.get("requested_path")) == encoded(req["path"])
                and response.get("file") in ("<expression>", "<preview>")
                and text(response.get("stage"))
                and text(response.get("message")),
                "incomplete expression diagnostic",
            )
        return None, response
    protocol.ensure(
        response.get("base") == local["source_id"]
        and response.get("symbol") == local["symbol"]
        and encoded(response.get("path")) == encoded(req["path"])
        and response.get("submitted") == expr
        and text(response.get("source"), MAX_SOURCE),
        "inconsistent preview",
    )
    path = directory / name
    try:
        path.write_bytes(response["source"].encode())
        revised_slot = slot_at(tool, directory, req, local["module"], name)
        protocol.ensure(
            response.get("source_id") == revised_slot["source_id"],
            "preview text differs from its checked revision",
        )
        replacement = revised_slot["before"]
        lo, hi = local["source_span"]
        revised = (
            original
            if replacement == local["before"]
            else splice(original, lo, hi, replacement.encode())
        )
        if len(revised) > MAX_SOURCE:
            return None, {"code": "L001", "message": "raw edit exceeds the file limit"}
        path.write_bytes(revised)
        actual = tool.call(directory, "fmt", name)
        protocol.ensure(
            isinstance(actual, dict) and type(actual.get("ok")) is bool, "missing fmt status"
        )
        if not actual["ok"]:
            protocol.ensure(text(actual.get("code")), "missing fmt error")
            if actual["code"] == "L001":
                return None, {
                    "code": "L001",
                    "message": actual.get("message", "raw edit exceeds package limit"),
                }
            raise Invalid(f"fmt {name}: {actual['code']} {actual.get('message', '')}")
        protocol.ensure(text(actual.get("source"), MAX_SOURCE), "missing formatted source")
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
    budget = req.get("fuel", DEFAULT_FUEL)
    if preflight["ok"]:
        native_check = preflight.get("native")
        protocol.ensure(
            isinstance(native_check, dict)
            and native_check.get("symbol") == context["main"]
            and uint(native_check.get("c_bytes"))
            and native_check["c_bytes"] > 0,
            "unexpected preflight target",
        )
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
    if not protocol.suite(tests, context["test_names"], budget):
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
            if build["ok"] and (
                build.get("target") != NATIVE_TARGET or build.get("symbol") != context["main"]
            ):
                raise Unresolved("unexpected native target")
            if not build["ok"]:
                problems.append(f"build -O{opt} failed")
                continue
            binaries.append(exe)
            record["native_builds"].append({"opt": opt, "sha256": digest(exe.read_bytes())})

    for index, case in enumerate(root["cases"]):
        inputs = (*fuel, "--", *case["args"])
        run = observe("run", name, *bindings, "--trace", *inputs)
        protocol.execution(
            run, budget, entry=context["main"], result_type=context["return"], traced=True
        )
        events = run.get("events", ())
        visited = any(
            e.get("event") == "enter"
            and e.get("symbol") == context["symbol"]
            and e.get("path") == req["path"]
            and e.get("span") == context["span"]
            and e.get("source_span") == context["source_span"]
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
        if not matches(case, run):
            record.setdefault(
                "counterexample",
                {
                    **case,
                    "expected": {k: v for k, v in case.items() if k != "args"},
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
            if any(
                type(run.get(k)) is not type(actual.get(k)) or run.get(k) != actual.get(k)
                for k in fields_to_match
            ):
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
    return (
        graph["entry"],
        graph["symbol"],
        graph["type"],
        graph["main"],
        graph["return"],
        graph["test_names"],
        units,
    )


def assess(tool, files, req, contexts, native, discovery):
    with tempfile.TemporaryDirectory(prefix="pepola-check-") as folder:
        directory = Path(folder)
        stage(directory, files)
        local, _, current = describe(tool, directory, req)
        results = []
        additional = []
        incomplete_additional = False
        if req.get("scope") == "all":
            scan = discover(tool, directory, files, req, local)
            protocol.ensure(
                scan == discovery and not scan["missing"], "changed caller inventory after edit"
            )
            budget = req.get("fuel", DEFAULT_FUEL)
            for name in scan["test_only"]:
                graph = inventory(tool, directory, name)
                expected = test_names(functions(tool, directory, name, graph))
                observed = tool.call(directory, "test", name, "--fuel", str(budget))
                protocol.ensure(
                    observed.get("source_id") == graph["source_id"],
                    "unexpected sibling test revision",
                )
                if not protocol.suite(observed, expected, budget):
                    incomplete_additional = True
                additional.append({"file": name, "tests": observed})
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
    if incomplete_additional:
        outcomes.add("inconclusive")
    if any(not item["tests"]["ok"] for item in additional):
        outcomes.add("counterexample")
    verdict = next(
        v
        for v in ("inconclusive", "counterexample", "samples_passed", "proved_within_scope")
        if v in outcomes
    )
    return {
        "status": verdict,
        "roots": results,
        "sha256": digest(files[req["file"]]),
        **({"additional": additional} if additional else {}),
    }


def compare(tool, directory, files, req, local, contexts, native, discovery):
    original = files[req["file"]]
    baseline = assess(tool, files, req, contexts, native, discovery)
    reports = {"original": baseline}
    versions = {"original": original}
    for index, expr in enumerate(req["candidates"]):
        key = str(index)
        revised, error = candidate(tool, directory, req, local, original, expr)
        if error is not None:
            reports[key] = {
                "status": "invalid"
                if error["code"] in {"E001", "E002", "N001", "P001", "R001", "S001", "T001"}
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
            reports[key] = assess(
                tool, {**files, req["file"]: revised}, req, contexts, native, discovery
            )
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
    require(type(native) is bool and type(full) is bool, "native and full must be Boolean")
    request = detached(request)
    validate(request)
    folder = folder.absolute()
    require(real_directory(folder), "root must be a real directory")
    original_folder = folder
    original_tool = compiler.absolute()
    folder = folder.resolve(strict=True)
    binary = original_tool.resolve(strict=True)
    tool = Tool(binary, time.monotonic() + TIMEOUT)
    raw_tool = compiler_bytes(binary)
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
        if request.get("scope") == "all":
            scan = discover(tool, directory, files, request, local)
            answer["discovery"] = scan
            if "candidates" in request:
                require(
                    not scan["missing"],
                    "missing caller obligations for " + ", ".join(scan["missing"]),
                )
        if full:
            answer.update(
                contexts=contexts,
                files=stamp["sources"],
                parent=local["parent"],
                cases=config["roots"],
            )
        if "candidates" in request:
            require(request["before"] == local["before"], "slot differs from before")
            answer.update(
                compare(
                    tool,
                    directory,
                    files,
                    request,
                    local,
                    contexts,
                    native,
                    answer.get("discovery"),
                )
            )
        require(snapshot(directory) == files, "scratch inputs changed")
    if (
        not real_directory(original_folder)
        or original_folder.resolve(strict=True) != folder
        or original_tool.resolve(strict=True) != binary
        or compiler_bytes(binary) != raw_tool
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
