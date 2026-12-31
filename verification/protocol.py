"""Checks at the boundary between a trusted PePoLa executable and a review.

These checks catch stale, partial and contradictory observations. They do not
establish the trustworthiness of an executable supplied by an untrusted party.
"""

import json
import re

VERSION = "0.2.3"
STANDARD = frozenset({"math", "geometry", "strings"})
TRAPS = frozenset(
    {"trap.divide_zero", "trap.overflow", "trap.nonfinite", "trap.domain", "trap.capacity"}
)
MAX_EVENTS = 1024


class Unresolved(Exception):
    """A required observation could not be completed."""


def ensure(ok, reason):
    if not ok:
        raise Unresolved(reason)


def count(value):
    return type(value) is int and 0 <= value < 2**32


def label(value):
    return type(value) is str and bool(value)


def revision(value, kind="[km]"):
    return label(value) and re.fullmatch(kind + r"-[0-9]+-[0-9a-f]{16}", value)


def graph(row):
    modules = row.get("modules")
    ensure(
        type(modules) is list
        and len(modules) <= 32
        and revision(row.get("source_id"), "m" if modules else "k")
        and count(row.get("bytes"))
        and row["bytes"] <= 65535
        and count(row.get("functions")),
        "incomplete package record",
    )
    identities = set()
    for i, unit in enumerate(modules):
        ensure(
            type(unit) is dict
            and label(unit.get("module"))
            and unit.get("embedded") is (i != 0 and unit["module"] in STANDARD)
            and count(unit.get("bytes"))
            and unit["bytes"] <= 65535
            and revision(unit.get("source_id"), "k")
            and unit["source_id"].startswith(f"k-{unit['bytes']}-")
            and type(unit.get("imports")) is list
            and all(map(label, unit["imports"])),
            "invalid module evidence",
        )
        identities.add((unit["module"], unit["embedded"]))
    names = {n for n, _ in identities}
    # The top-level byte count is canonical. Unit sizes and the graph
    # revision instead cover original bytes with one length per unit.
    if modules:
        size = sum(4 + unit["bytes"] for unit in modules)
        ensure(row["source_id"].startswith(f"m-{size}-"), "wrong graph byte count")
    ensure(
        len(identities) == len(modules) and all(set(unit["imports"]) <= names for unit in modules),
        "incomplete import graph",
    )


def slot(row):
    site(row)
    ensure(
        revision(row.get("source_id"), "m")
        and revision(row.get("module_source_id"), "k")
        and all(label(row.get(key)) for key in ("file", "module", "before", "type", "mode"))
        and type(row.get("embedded")) is bool
        and type(row.get("inputs")) is dict
        and all(label(k) and label(v) for k, v in row["inputs"].items())
        and type(row.get("bindings")) is dict
        and type(row.get("effects")) is list
        and all(
            type(v) is dict and label(v.get("type")) and label(v.get("access"))
            for v in row["bindings"].values()
        )
        and "parent" in row
        and (row["parent"] is None or label(row["parent"])),
        "incomplete slot record",
    )


def decode(raw):
    def unique(items):
        data = dict(items)
        ensure(len(data) == len(items), "duplicate field in tool output")
        return data

    def unsupported(_):
        raise Unresolved("expected integral JSON numbers in tool output")

    try:
        ensure(raw.count(b"\n") == 1 and raw.endswith(b"\n"), "incomplete tool record")
        item = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=unsupported,
            parse_float=unsupported,
        )
        ensure(
            isinstance(item, dict)
            and type(item.get("v")) is int
            and item["v"] == 1
            and item.get("tool_version") == VERSION,
            f"expected PePoLa {VERSION} protocol v1",
        )
        return item
    except (ValueError, RecursionError) as exc:
        raise Unresolved("invalid tool response") from exc


def site(event):
    path = event.get("path")
    ensure(
        label(event.get("symbol"))
        and isinstance(path, list)
        and len(path) < 64
        and all(count(x) and x <= 65535 for x in path),
        "invalid expression site",
    )
    for name in ("span", "source_span"):
        span = event.get(name)
        ensure(
            isinstance(span, list)
            and len(span) == 2
            and all(map(count, span))
            and span[0] < span[1] <= 65535,
            "invalid expression span",
        )


def execution(row, fuel, *, entry=None, result_type=None, traced=False):
    """Validate result shape, attribution, trace order and exact visit accounting."""
    ok, code, steps = row.get("ok"), row.get("code"), row.get("steps")
    ensure(type(ok) is bool, "invalid execution status")
    if ok:
        ensure(
            "code" not in row
            and label(row.get("value"))
            and label(row.get("type"))
            and label(row.get("symbol"))
            and (result_type is None or row["type"] == result_type)
            and (entry is None or row["symbol"] == entry),
            "unattributed execution result",
        )
    elif code in ("input", "usage"):
        ensure("value" not in row and "events" not in row, "contradictory rejected input")
        return
    else:
        ensure(
            label(code)
            and (code in TRAPS or code == "L001")
            and row.get("stage") == "eval"
            and "value" not in row
            and "type" not in row,
            "invalid execution failure",
        )
        site(row)
    ensure(
        count(steps) and (steps == fuel if code == "L001" else 0 < steps <= fuel),
        "invalid execution work count",
    )
    if not traced:
        ensure("events" not in row, "unexpected trace")
        return
    events = row.get("events", [])
    ensure(isinstance(events, list) and len(events) <= MAX_EVENTS + 1, "invalid trace length")
    entered = 0
    stack = []
    current = entry
    pending = None
    visited = set()

    def location(item):
        return (tuple(item["path"]), tuple(item["span"]), tuple(item["source_span"]))

    for index, event in enumerate(events):
        ensure(
            isinstance(event, dict)
            and event.get("source_id") == row["source_id"]
            and event.get("tool_version") == VERSION
            and type(event.get("v")) is int
            and event["v"] == 1,
            "unattributed trace",
        )
        kind = event.get("event")
        if kind == "truncated":
            ensure(index == MAX_EVENTS and index == len(events) - 1, "misplaced truncation")
            return
        ensure(index < MAX_EVENTS, "missing trace truncation marker")
        site(event)
        if pending is not None:
            ensure(
                kind == "enter" and event["path"] == pending,
                "trace skipped the selected expression",
            )
            pending = None
        if kind == "enter":
            entered += 1
            visited.add(location(event))
            if entered == 1:
                ensure(not event["path"], "missing root expression")
                current = current or event["symbol"]
        ensure(
            count(event.get("steps")) and 0 < entered == event["steps"] <= steps,
            "inconsistent trace steps",
        )
        if kind == "return":
            ensure(stack and event.get("callee") == current, "unmatched return")
            current, caller, visited = stack.pop()
            ensure(location(event) == caller, "return to a different call site")
        ensure(event["symbol"] == current, "trace left the active function")
        ensure(location(event) in visited, "event outside entered expressions")
        if kind == "call":
            ensure(label(event.get("callee")), "missing callee")
            stack.append((current, location(event), visited))
            visited = set()
            current = event["callee"]
            pending = []
        elif kind in ("iteration", "branch"):
            ensure(
                count(event.get("index" if kind == "iteration" else "argument")),
                "missing trace index",
            )
            pending = [*event["path"], 4 if kind == "iteration" else event["argument"]]
        else:
            ensure(kind in ("enter", "return"), "unknown trace event")
    ensure(entered == steps and (not ok or not stack), "incomplete execution trace")
    if pending is not None:
        ensure(
            code == "L001" and row.get("path") == pending and row.get("symbol") == current,
            "unfinished trace action",
        )
    if not ok and code in TRAPS:
        ensure(
            row["symbol"] == current and location(row) in visited,
            "trap outside entered expressions",
        )


def suite(row, expected, fuel):
    """Return false for no suite or interrupted work. Contradictions are errors."""
    if row.get("complete") is not True:
        ensure(row.get("ok") is False, "missing suite completion")
        return False
    ensure(
        not row.keys() & {"failure", "unstarted", "interrupted", "code"},
        "completed test suite also reports interruption",
    )
    tests = row.get("tests")
    ensure(
        isinstance(tests, list)
        and len(tests) == len(expected)
        and all(isinstance(r, dict) for r in tests)
        and [r.get("symbol") for r in tests] == expected
        and len(set(expected)) == len(expected),
        "test inventory changed",
    )
    failed = total = 0
    for test in tests:
        ensure(
            type(test.get("ok")) is bool
            and count(test.get("steps"))
            and test["steps"] > 0
            and "failure" in test,
            "invalid test row",
        )
        total += test["steps"]
        error = test["failure"]
        if test["ok"]:
            ensure(error is None, "successful test reports a failure")
        else:
            failed += 1
            if error != {"code": "false"}:
                ensure(
                    isinstance(error, dict)
                    and error.get("ok") is False
                    and error.get("steps") == test["steps"],
                    "invalid test trap",
                )
                execution(error, fuel)
                ensure(error["code"] in TRAPS, "unexpected test error")
    ensure(
        count(row.get("failed"))
        and failed == row["failed"]
        and row.get("ok") is (failed == 0)
        and count(row.get("steps"))
        and total == row["steps"] <= fuel
        and "code" not in row,
        "inconsistent test summary",
    )
    return bool(tests)


def response(process, args, binary):
    command = "run" if binary else args[0]
    flags = args[: args.index("--")] if "--" in args else args
    traced = command == "run" and not binary and "--trace" in flags
    row = decode(process.stdout)
    status = process.returncode
    ensure(row.get("ok") is (status == 0) and "events" not in row, "inconsistent tool status")
    code = row.get("code")
    if status == 0:
        ensure("code" not in row, "successful tool response with an error code")
    elif command == "test" and row.get("complete") is True:
        ensure(status == 1 and "code" not in row, "incorrect test exit")
    else:
        ensure(label(code), "missing failure code")
        expected = (
            2 if code in ("usage", "input") else 3 if code in TRAPS else 4 if code == "L001" else 1
        )
        ensure(expected == status and code != "H001", "inconsistent error exit")
    if row["ok"] or traced:
        ensure(revision(row.get("source_id")), "missing source revision")
    if process.stderr:
        ensure(traced, "unexpected compiler output")
        events = [decode(line) for line in process.stderr.splitlines(keepends=True)]
        row["events"] = events
    if command == "run" and (
        row["ok"] or code in TRAPS or (code == "L001" and row.get("stage") == "eval")
    ):
        fuel = int(flags[flags.index("--fuel") + 1]) if "--fuel" in flags else 1_000_000
        execution(row, fuel, traced=traced)
    return row
