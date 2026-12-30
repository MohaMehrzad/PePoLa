"""Check main(n) = min(n, limit) over all u32 inputs in a small, typed PePoLa subset.

One named module, one u32 parameter, no imports. Only parameter or literal leaves and
if branches guarded by lt/eq on such atoms. No source or grammar changes.
"""

import argparse
import itertools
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

MAX_INTERVALS = 128


def ensure(condition, reason):
    if not condition:
        raise edits.Unresolved(reason)


def selectors(tree, body):
    """Check every typed node and reconstruct the complete canonical expression."""
    sig = re.fullmatch(r"fn main\((" + edits.IDENT + r"):u32\)->u32!\{\}", tree["signature"])
    ensure(sig, "need main with exactly one u32 argument and a u32 result")
    parameter = sig[1]
    typed = {tuple(n["path"]): n for n in tree["nodes"]}
    ensure(len(typed) == len(tree["nodes"]), "duplicate expression path")
    literals = set()

    def render(path, kind, atom=False):
        node = typed.get(path)
        ensure(node and node["type"] == kind, "wrong type or missing expression")
        head = node["head"]
        if kind == "bool":
            ensure(head in ("lt", "eq"), "only lt and eq tests are supported")
            children = [render(path + (i,), "u32", True) for i in range(2)]
        elif head == "if" and not atom:
            children = [render(path + (i,), "bool" if i == 0 else "u32") for i in range(3)]
        else:
            if head != parameter:
                ensure(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", head) and int(head) <= edits.U32,
                    "only the argument and u32 literals are allowed as atoms",
                )
                literals.add(int(head))
            children = []
        del typed[path]
        return head + "(" + ",".join(children) + ")" if children else head

    ensure(render((), "u32") == body and not typed, "tree and canonical body disagree")
    return parameter, literals, {tuple(n["path"]): n["head"] for n in tree["nodes"]}


def regions(literals, limit):
    """Each constant forms a singleton. No relation can change within a remaining gap."""
    cuts = {0, edits.U32 + 1}
    for c in literals | {limit}:
        cuts.update((c, c + 1))
    ensure(len(cuts) - 1 <= MAX_INTERVALS, "too many comparison regions")
    return [(lo, end - 1) for lo, end in itertools.pairwise(sorted(cuts))]


def selected(heads, parameter, value):
    """Return the chosen leaf and number of entered expressions for this entire region."""
    path = ()
    steps = 1
    while heads[path] == "if":
        predicate = path + (0,)
        left, right = (heads[predicate + (i,)] for i in range(2))
        a = value if left == parameter else int(left)
        b = value if right == parameter else int(right)
        accept = a < b if heads[predicate] == "lt" else a == b
        path += (1 if accept else 2,)
        # The if node, comparison and its two atoms precede the chosen subtree.
        steps += 4
    return heads[path], steps


def prove(directory, name, tool, limit, fuel, native):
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
    variable, constants, heads = selectors(tree, root["before"])
    plan = []
    for lo, hi in regions(constants, limit):
        leaf, steps = selected(heads, variable, lo)
        ensure(steps <= fuel, f"need {steps} fuel at input {lo}")
        plan.append((lo, hi, leaf, steps))

    builds = {}
    if native:
        for opt in ("0", "2"):
            exe = directory / ("cap-" + opt + (".exe" if sys.platform == "win32" else ""))
            build = observe(
                "build", name, "--target", edits.NATIVE_TARGET, "--opt", opt, "-o", str(exe)
            )
            ensure(build["target"] == edits.NATIVE_TARGET, "unexpected target")
            builds[opt] = exe
    result = {
        "status": "proved_within_scope",
        "domain": [0, edits.U32],
        "claim": "main(n) = min(n, limit)",
        "limit": limit,
        "fuel": fuel,
        "method": "constant order on each interval, identity or literal result",
        "scope": "PePoLa 0.2.2 source semantics for main only",
        "source_id": revision,
        "expression": root["before"],
        "parameter": variable,
        "intervals": [],
        "native_samples": {opt: edits.digest(exe.read_bytes()) for opt, exe in builds.items()},
        "inputs_executed": 0,
    }
    # Both the selected leaf and the contract restrict to an identity or a constant.
    # Equality at both ends therefore suffices even if the interval is very large.
    for lo, hi, leaf, steps in plan:
        endpoints = []
        for n in [lo] if lo == hi else [lo, hi]:
            actual = n if leaf == variable else int(leaf)
            expected = min(n, limit)
            args = ("--fuel", str(fuel), "--", str(n))
            for exe in [None, *builds.values()]:
                prefix = ("run", name) if exe is None else ()
                observed = observe(*prefix, *args, binary=exe)
                ensure(
                    (observed["type"], observed["value"], observed["steps"])
                    == ("u32", str(actual), steps),
                    f"execution disagreed with the typed tree at {n}",
                )
            result["inputs_executed"] += 1
            endpoints.append(actual)
            if actual != expected:
                result.update(status="counterexample")
                result.setdefault(
                    "counterexample", {"input": n, "expected": expected, "actual": actual}
                )
        result["intervals"].append(
            {"from": lo, "through": hi, "leaf": leaf, "steps": steps, "outputs": endpoints}
        )
    return result


def verify(source, limit, compiler=edits.TOOL, *, native=False, fuel=edits.DEFAULT_FUEL):
    """Return an explicit inconclusive status for unsupported or interrupted obligations."""
    try:
        ensure(edits.uint(limit) and edits.uint(fuel), "limit and fuel must be u32")
        source = Path(source).absolute()
        ensure(
            re.fullmatch(edits.MODULE_FILE, source.name),
            "expected a sibling name such as score.pep",
        )
        parent = source.parent.resolve(strict=True)
        files = edits.snapshot(source.parent)
        ensure(source.name in files, "expected an exact filename")
        executable = Path(compiler).absolute()
        binary = executable.resolve(strict=True)
        image = binary.read_bytes()
        driver = edits.backend(native)
        tool = edits.Tool(binary, time.monotonic() + edits.TIMEOUT)
        with tempfile.TemporaryDirectory(prefix="pepola-cap-") as scratch:
            directory = Path(scratch)
            one = {source.name: files[source.name]}
            edits.stage(directory, one)
            result = prove(directory, source.name, tool, limit, fuel, native)
            ensure(edits.snapshot(directory) == one, "staged source changed")
        ensure(
            source.parent.resolve(strict=True) == parent and edits.snapshot(source.parent) == files,
            "input changed",
        )
        ensure(
            executable.resolve(strict=True) == binary
            and image == binary.read_bytes()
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--fuel", type=int, default=edits.DEFAULT_FUEL)
    parser.add_argument("--native", action="store_true", help="also run endpoints at -O0 and -O2")
    parser.add_argument("--tool", type=Path, default=edits.TOOL)
    args = parser.parse_args()
    result = verify(args.source, args.limit, args.tool, native=args.native, fuel=args.fuel)
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return {"proved_within_scope": 0, "counterexample": 1, "inconclusive": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
