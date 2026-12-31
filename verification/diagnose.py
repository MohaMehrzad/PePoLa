"""Show the executed PePoLa functions before asking for an edit location.

Read a root file and public cases as one JSON object on stdin. No model, guessed
fault, writable workspace or stored session is required. Never publish changes.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import edits
else:
    import edits

BODY_BYTES = 256
BRIEF_EVENTS = 12
BRIEF_BYTES = 768


def validate(request):
    edits.fields(request, ("file", "cases"), ("fuel", "revision", "focus"))
    root = {k: request[k] for k in ("file", "cases")}
    fuel = request.get("fuel", edits.DEFAULT_FUEL)
    edits.validate_cases(root)
    edits.require(root["cases"], "supply at least one public case")
    edits.require(edits.uint(fuel), "fuel must be a u32")
    if "revision" in request:
        edits.require(edits.text(request["revision"], 64), "invalid revision")
    if "focus" in request:
        focus = request["focus"]
        edits.fields(focus, ("symbol", "path"))
        edits.require(
            "revision" in request and edits.text(focus["symbol"]),
            "focus requires the recorded revision and symbol",
        )
        edits.require(
            isinstance(focus["path"], list)
            and len(focus["path"]) < 64
            and all(edits.uint(i, 65535) for i in focus["path"]),
            "expected an expression path",
        )
    return root, fuel


def observed_case(tool, directory, root, entry, revision, fuel, main):
    first = None
    for i, case in enumerate(root["cases"]):
        run = tool.call(
            directory,
            "run",
            root["file"],
            "--entry",
            entry,
            "--trace",
            "--fuel",
            str(fuel),
            "--",
            *case["args"],
        )
        if run.get("source_id") != revision:
            raise edits.Unresolved("case used a different revision")
        edits.protocol.execution(
            run, fuel, entry=main["symbol"], result_type=main["type"], traced=True
        )
        trapped = run.get("code", "").startswith("trap.")
        if not run["ok"] and not trapped:
            raise edits.Unresolved(f"case {i} failed at {run.get('code', 'input')}")
        row = {
            "index": i,
            "args": case["args"],
            "expected": {k: v for k, v in case.items() if k != "args"},
            "actual": run.get("value"),
            "steps": run["steps"],
        }
        if "expect" in case:
            row["expect"] = case["expect"]
        if trapped:
            edits.protocol.ensure(edits.text(run.get("file")), "missing trap file")
            row["trap"] = {
                k: run[k] for k in ("code", "file", "symbol", "path", "source_span") if k in run
            }
        events = run.get("events", [])
        if not edits.matches(case, run):
            return ("trap" if trapped else "mismatch"), row, events, i + 1
        if first is None:
            first = (row, events)
    return "samples_passed", *first, len(root["cases"])


def observed_route(events, functions):
    """Keep the first bounded prefix of actual calls and branch choices, in order."""
    route = []
    decisions = [event for event in events if event["event"] in ("branch", "call")]
    for event in decisions[:BRIEF_EVENTS]:
        kind = event["event"]
        path = ",".join(map(str, event["path"]))
        site = f"{event['symbol']}[{path}]"
        if kind == "branch":
            fact = f"{site} chose argument {event['argument']}"
        else:
            callee = event["callee"]
            info = functions[callee]
            owner = ("built-in " if info.get("embedded") else "") + info["file"]
            fact = f"{site} called {callee} in {owner}"
        if len(edits.encoded([*route, fact])) > BRIEF_BYTES:
            break
        route.append(fact)
    return {"route": route, "omitted": len(decisions) - len(route)}


def explain(tool, directory, root, fuel, files, full, *, brief=False):
    filename = root["file"]
    graph = edits.inventory(tool, directory, filename)
    revision = graph["source_id"]
    entry = edits.qualified(graph["modules"][0]["module"], "main")

    def slot(symbol):
        item = tool.checked(directory, "inspect", filename, "--entry", symbol, "--path", "[]")
        if item["source_id"] != revision:
            raise edits.Unresolved("inspection used a different revision")
        return item

    main = slot(entry)
    edits.require(main["file"] == filename and not main["embedded"], "the root must own main")
    edits.validate_values(root, main)
    status, case, events, checked = observed_case(
        tool, directory, root, entry, revision, fuel, main
    )
    if not events or any(e.get("event") == "truncated" for e in events):
        raise edits.Unresolved("incomplete trace for the illustrated input")
    entered = [(e["symbol"], tuple(e["path"])) for e in events if e["event"] == "enter"]
    if not entered or entered[0] != (main["symbol"], ()) or len(entered) != case["steps"]:
        raise edits.Unresolved("trace does not cover every entered expression")
    locations = {}
    for event in events:
        if event["event"] == "enter":
            key = (event["symbol"], tuple(event["path"]))
            spans = (event["span"], event["source_span"])
            if locations.setdefault(key, spans) != spans:
                raise edits.Unresolved("expression changed location during execution")

    functions = {}
    calls = {}
    for symbol, path in entered:
        if path:
            continue
        if symbol in functions:
            functions[symbol]["visits"] += 1
            continue
        item = slot(symbol)
        if item["symbol"] != symbol or locations[symbol, ()] != (item["span"], item["source_span"]):
            raise edits.Unresolved("inspection resolved a different function")
        local = symbol.split("::")[-1]
        info = {"file": item["file"], "entry": local, "type": item["type"], "visits": 1}
        if item["embedded"]:
            info["embedded"] = True
        elif full or len(item["before"].encode()) <= BODY_BYTES:
            info["body"] = item["before"]
        else:
            info["body_omitted"] = True
        if full:
            info.update(
                module=item["module"],
                source_span=item["source_span"],
                inputs=item["inputs"],
                input_order=list(item["inputs"].keys()),
            )
        functions[symbol] = info
    if "trap" in case:
        trap_sym = case["trap"]["symbol"]
        if trap_sym in functions and case["trap"].get("file") != functions[trap_sym]["file"]:
            raise edits.Unresolved("trap file disagrees with inspected function")
    for event in events:
        if event["event"] != "call":
            continue
        key = event["symbol"], tuple(event["path"]), event["callee"]
        if key[0] not in functions or key[2] not in functions:
            raise edits.Unresolved("call has no matching function")
        calls[key] = calls.get(key, 0) + 1
    result = {
        "status": status,
        "case": case,
        "checked": checked,
        "total": len(root["cases"]),
        "source_id": revision,
        "functions": functions,
        "calls": [
            {"from": a, "path": list(path), "to": b, "count": count}
            for (a, path, b), count in calls.items()
        ],
    }
    if brief:
        del result["functions"], result["calls"]
        result.update(observed_route(events, functions))
    if full:
        local_files = [filename] + [
            unit["module"] + ".pep" for unit in graph["modules"][1:] if not unit["embedded"]
        ]
        result.update(
            modules=graph["modules"],
            sources={name: files[name].decode("utf-8") for name in local_files},
            cases=root["cases"],
            trace=events,
        )
    return result, locations


def inspect_focus(folder, detail, tool):
    """Bound the entire independent review by the time remaining for this diagnosis."""
    with tempfile.TemporaryDirectory(prefix="pepola-focus-") as tmp:
        cmd = [sys.executable, "-I", "-B", edits.__file__, folder, "--tool", tool.exe, "--full"]
        data = edits.wire(detail)
        if len(data) > edits.MAX_REQUEST:
            raise edits.Unresolved("inspection exceeds the review request limit")
        remaining = tool.deadline - time.monotonic()
        if remaining <= 0:
            raise edits.Unresolved("diagnosis deadline exceeded before focus")
        process = subprocess.run(
            cmd,
            input=data,
            capture_output=True,
            check=False,
            timeout=remaining,
            env={**os.environ, "TEMP": tmp, "TMP": tmp, "TMPDIR": tmp},
        )
    try:
        record = json.loads(process.stdout, object_pairs_hook=edits.unique_object)
    except ValueError as exc:
        raise edits.Unresolved("unreadable review response") from exc
    if not isinstance(record, dict) or type(record.get("v")) is not int or record["v"] != 1:
        raise edits.Unresolved("unknown review protocol")
    if process.returncode == 2 and record.get("decision") == "rejected":
        raise edits.Invalid(record.get("error", "invalid review request"))
    if (
        process.returncode
        or process.stderr
        or "decision" in record
        or not {"slot", "before", "base", "files", "compiler_sha256", "callers", "contexts"}
        <= record.keys()
    ):
        raise edits.Unresolved(record.get("error", "incomplete review inspection"))
    filename = detail["roots"][0]["file"]
    edits.protocol.ensure(
        type(record["contexts"]) is dict
        and type(record["contexts"].get(filename)) is dict
        and type(record["callers"]) is dict
        and filename in record["callers"]
        and type(record["slot"]) is dict
        and record["slot"].get("file") == detail["file"]
        and record["slot"].get("entry") == detail["entry"]
        and record["slot"].get("before") == record["before"]
        and edits.encoded(record["slot"].get("path")) == edits.encoded(detail["path"])
        and edits.text(record["base"], 64),
        "incomplete review target",
    )
    return record


def diagnose(project, request, compiler=edits.TOOL, *, full=False, brief=False):
    """Produce a diagnostic record. A focus adds a review request for exactly this root."""
    edits.require(type(full) is bool and type(brief) is bool, "full and brief must be Boolean")
    request = edits.detached(request)
    root, fuel = validate(request)
    edits.require(
        not brief or (not full and "focus" not in request),
        "brief cannot include focus or full output",
    )
    start = time.monotonic()
    folder = Path(project).absolute()
    parent = folder.resolve(strict=True)
    files = edits.snapshot(folder)
    name = root["file"]
    edits.require(edits.text(name) and name in files, "expected an exact sibling filename")
    # Apply the same filename policy as a review before passing anything to the CLI.
    edits.validate({"file": name, "entry": "main", "path": [], "roots": [root], "fuel": fuel})
    path = Path(compiler).absolute()
    binary = path.resolve(strict=True)
    image = edits.compiler_bytes(binary)
    tool = edits.Tool(binary, start + edits.TIMEOUT)
    hashes = {k: edits.digest(v) for k, v in files.items()}
    fingerprint = edits.digest(image)
    stamp = edits.digest(
        edits.encoded(
            {
                "v": 1,
                "root": root,
                "fuel": fuel,
                "project": str(parent),
                "sources": hashes,
                "tool": fingerprint,
            }
        )
    )
    edits.require(
        request.get("revision", stamp) == stamp, "stale input, caller cases, settings or compiler"
    )
    with tempfile.TemporaryDirectory(prefix="pepola-trace-") as copy:
        scratch = Path(copy)
        edits.stage(scratch, files)
        report, entered = explain(tool, scratch, root, fuel, files, full, brief=brief)
        edits.require(edits.snapshot(scratch) == files, "staged input changed")
    report.update(v=1, revision=stamp, fuel=fuel, file=name)
    if full:
        report.update(compiler_sha256=fingerprint)
    if "focus" in request:
        focus = request["focus"]
        symbol = focus["symbol"]
        edits.require((symbol, tuple(focus["path"])) in entered, "focus did not run for this input")
        info = report["functions"][symbol]
        edits.require(not info.get("embedded"), "embedded code is read only")
        detail = {
            "file": info["file"],
            "entry": info["entry"],
            "path": focus["path"],
            "roots": [root],
            "fuel": fuel,
        }
        packet = inspect_focus(folder, detail, tool)
        if (
            packet["files"] != hashes
            or packet["compiler_sha256"] != fingerprint
            or packet["callers"][name] != report["source_id"]
            or packet["contexts"][name].get("symbol") != symbol
        ):
            raise edits.Unresolved("the review resolved different inputs")
        context = packet["contexts"][name]
        if entered[symbol, tuple(focus["path"])] != (context["span"], context["source_span"]):
            raise edits.Unresolved("focused expression does not match the trace location")
        request_for_review = edits.detached(
            {**detail, "base": packet["base"], "before": packet["before"]}
        )
        # Reserve one LF. The allowance includes the encoded array's brackets and quotes.
        empty = edits.wire(dict(request_for_review, candidates=[]))
        available = edits.MAX_REQUEST - len(empty) + len(b"[]") - 1
        if available < len(edits.encoded(["0"])):
            raise edits.Unresolved("no space for candidates in the review request")
        report.update(
            slot=packet["slot"], review_request=request_for_review, candidate_array_bytes=available
        )
    if (
        folder.resolve(strict=True) != parent
        or edits.snapshot(folder) != files
        or path.resolve(strict=True) != binary
        or edits.compiler_bytes(binary) != image
        or time.monotonic() >= tool.deadline
    ):
        raise edits.Unresolved("time budget exhausted or source or tool changed")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--tool", type=Path, default=edits.TOOL)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--brief",
        action="store_true",
        help="report the illustrated case and first observed calls and branches only",
    )
    modes.add_argument(
        "--full",
        action="store_true",
        help="include the resolved project files and illustrated trace",
    )
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read(edits.MAX_REQUEST + 1)
        edits.require(len(data) <= edits.MAX_REQUEST, "oversize request")
        request = json.loads(data.decode("utf-8"), object_pairs_hook=edits.unique_object)
        result = diagnose(args.project, request, args.tool, full=args.full, brief=args.brief)
        code = 0 if result["status"] == "samples_passed" else 1
    except (ValueError, RecursionError) as exc:
        result, code = {"v": 1, "status": "rejected", "reason": str(exc)}, 2
    except (edits.Unresolved, OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
        result, code = {"v": 1, "status": "inconclusive", "reason": str(exc)}, 3
    print(edits.encoded(result).decode())
    return code


if __name__ == "__main__":
    sys.exit(main())
