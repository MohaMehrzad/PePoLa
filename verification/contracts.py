"""Shared staging and executable checks for bounded source contracts.

The individual proofs supply an independent value and exact cost for each
sample. A source result is withheld whenever the supporting observations differ.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import edits
else:
    import edits

ensure = edits.protocol.ensure
EXIT = {"proved_within_scope": 0, "counterexample": 1, "inconclusive": 3}


def main_entry(directory, name, tool):
    check = edits.inventory(tool, directory, name)
    ensure(
        len(check["modules"]) == 1 and not check["modules"][0]["imports"], "imports outside scope"
    )
    revision = check["source_id"]

    def observe(*args, binary=None):
        record = tool.call(directory, *args, binary=binary)
        ensure(record.get("source_id") == revision, "different source revision")
        ensure(record["ok"], "incomplete check " + str(record.get("code", "")))
        return record

    tree = observe("inspect", name, "--entry", "main")
    root = observe("inspect", name, "--entry", "main", "--path", "[]")
    ensure(root["file"] == tree["file"] == name and root["symbol"] == "main", "unexpected entry")
    edits.protocol.slot(root)
    module = check["modules"][0]
    ensure(
        root["module_source_id"] == tree["module_source_id"] == module["source_id"]
        and root["module"] == tree["module"] == module["module"]
        and root["embedded"] is tree["embedded"] is False
        and root["path"] == []
        and not root["effects"]
        and not root["bindings"],
        "inconsistent main function",
    )
    # Both contract languages exclude quoted literals. Only whitespace may
    # differ between their canonical body and the recorded raw span.
    start, end = root["source_span"]
    raw = (directory / name).read_bytes()
    ensure(
        end <= len(raw) and b"".join(raw[start:end].split()) == root["before"].encode(),
        "body differs from original input",
    )
    return tree, root, observe


def executables(directory, name, observe, native):
    builds = {}
    if native:
        for opt in ("0", "2"):
            exe = directory / ("contract-" + opt + (".exe" if sys.platform == "win32" else ""))
            build = observe(
                "build", name, "--target", edits.NATIVE_TARGET, "--opt", opt, "-o", str(exe)
            )
            ensure(
                build["target"] == edits.NATIVE_TARGET and build["symbol"] == "main",
                "unexpected target",
            )
            builds[opt] = exe
    return builds


def compare(observe, builds, name, fuel, values, kind, spelling, steps):
    for exe in [None, *builds.values()]:
        prefix = ("run", name) if exe is None else ()
        observed = observe(*prefix, "--fuel", str(fuel), "--", *map(str, values), binary=exe)
        edits.protocol.execution(observed, fuel, entry="main", result_type=kind)
        ensure(
            (observed["type"], observed["value"], observed["steps"]) == (kind, spelling, steps),
            f"execution disagreed with the typed tree at {values}",
        )


def staged(source, prove, requirement, compiler, *, native, fuel):
    """Return an explicit inconclusive status for unsupported or interrupted obligations."""
    try:
        ensure(type(native) is bool, "native must be Boolean")
        ensure(edits.uint(fuel), "fuel must be a u32")
        source = Path(source).absolute()
        ensure(
            re.fullmatch(edits.MODULE_FILE, source.name),
            "expected a sibling name such as main.pep",
        )
        parent = source.parent.resolve(strict=True)
        files = edits.snapshot(source.parent)
        ensure(source.name in files, "expected an exact filename")
        executable = Path(compiler).absolute()
        binary = executable.resolve(strict=True)
        image = edits.compiler_bytes(binary)
        driver = edits.backend(native)
        tool = edits.Tool(binary, time.monotonic() + edits.TIMEOUT)
        with tempfile.TemporaryDirectory(prefix="pepola-contract-") as scratch:
            directory = Path(scratch)
            one = {source.name: files[source.name]}
            edits.stage(directory, one)
            result = prove(directory, source.name, tool, requirement, fuel, native)
            ensure(edits.snapshot(directory) == one, "staged source changed")
        ensure(
            source.parent.resolve(strict=True) == parent and edits.snapshot(source.parent) == files,
            "input changed",
        )
        ensure(
            executable.resolve(strict=True) == binary
            and image == edits.compiler_bytes(binary)
            and driver == edits.backend(native),
            "tool changed",
        )
        ensure(time.monotonic() < tool.deadline, "deadline exceeded")
        result.update(
            source_sha256=edits.digest(files[source.name]),
            compiler_sha256=edits.digest(image),
            backend=driver,
        )
        return result
    except (
        edits.Unresolved,
        ValueError,
        OSError,
        RuntimeError,
        subprocess.TimeoutExpired,
        KeyError,
        TypeError,
    ) as exc:
        return {"status": "inconclusive", "reason": str(exc)}


def bound(value):
    # Keep malformed bounds inside verify's machine-readable failure path.
    return int(value) if re.fullmatch("0|[1-9][0-9]{0,9}", value) else None


class ContractParser(argparse.ArgumentParser):
    def error(self, message):
        raise edits.Unresolved(message)


def cli(description, verify, flag, **kwargs):
    """A repeated requirement or tool must never silently override the first one."""
    parser = ContractParser(description=description, allow_abbrev=False)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        flag, dest="claim", metavar=flag[2:].upper(), action="append", required=True, **kwargs
    )
    parser.add_argument("--fuel", action="append", type=bound)
    parser.add_argument("--native", action="count", default=0, help="run samples at -O0 and -O2")
    parser.add_argument("--tool", action="append", type=Path)
    try:
        args = parser.parse_args()
        fuel = args.fuel or [edits.DEFAULT_FUEL]
        tool = args.tool or [edits.TOOL]
        ensure(
            len(fuel) == len(tool) == len(args.claim) == 1 and args.native <= 1, "repeated option"
        )
        result = verify(args.source, args.claim[0], tool[0], native=bool(args.native), fuel=fuel[0])
    except edits.Unresolved as exc:
        result = {"status": "inconclusive", "reason": str(exc)}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return EXIT[result["status"]]
