"""Check paired Phase 4D outcomes without reading private transcripts or running a model."""

import argparse
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

LEDGER = Path(__file__).parent / "results" / "studies" / "routes.json"
QUESTIONS = ("locate", "explain", "write", "revise", "choose")
HELPERS = {"dispatch": 1, "merge": 2, "pipeline": 3, "sum": 2}
RESPONDENTS = [
    "SmolLM2-135M-Instruct",
    "Qwen2.5-Coder-0.5B-Instruct",
    "Qwen2.5-Coder-1.5B-Instruct",
    "Qwen2.5-Coder-7B-Instruct-4bit",
]
REGISTRATION = "44e5a141b2ec5e70621b520e45830c5b0e0043cc2876ffe16543cb3b65bb82d2"
SEAL = "c4e0e96036ff12cc3e00d963edac6c08c84c600b0e86a3fd55d416e365566053"
SEALED_REPORT = "4077a78c59ad6256ce257bc10c2da658ca67d699e3655c0917533a00f1f65150"


def require(condition, issue):
    if not condition:
        raise ValueError(issue)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON field")
    return result


def check_tasks(tasks):
    require(len(tasks) == 16, "expected sixteen tasks")
    for name, task in tasks.items():
        require(task["helpers"] == HELPERS[task["shape"]], name)
        require(task["fault"] is (task["offer"] != "KEEP"), name)
        options = task["public_choices"]
        require(len(set(options)) == len(options) and set(options) <= {"A", "B", "C", "KEEP"}, name)
        require(("KEEP" in options) == (not task["fault"]), name)
        require(bool(options) and (task["offer"] == "PASS" or task["offer"] in options), name)
        host = options[0] if len(options) == 1 else "TIE"
        require(task["host"] == host and task["host_correct"] is (host == task["offer"]), name)
    require(
        Counter(t["offer"] for t in tasks.values()) == Counter(A=3, B=3, C=3, KEEP=4, PASS=3),
        "unbalanced offers",
    )
    for shape in HELPERS:
        group = [t for t in tasks.values() if t["shape"] == shape]
        require(len(group) == 4 and sum(t["fault"] for t in group) == 3, shape)


def check_row(row, task):
    label = row["id"]
    outcome = row["outcomes"]
    require(
        set(outcome) == set(QUESTIONS) and all(type(x) is bool for x in outcome.values()), label
    )
    invalid = row["invalid"]
    require(invalid == [q for q in QUESTIONS if q in invalid], label)
    require(not any(outcome[q] for q in invalid), label)
    require(row["exhausted"] is None or row["exhausted"] in invalid, label)
    require(row["choice"] in {"A", "B", "C", "KEEP", "PASS", "INVALID", "MISSING"}, label)
    require(("choose" in invalid) == (row["choice"] in {"INVALID", "MISSING"}), label)
    require(outcome["choose"] == (row["choice"] == task["offer"]), label)
    for phase, q in (("first", "write"), ("final", "revise")):
        decision = row[phase]
        kind = decision["kind"]
        require(kind in {"edit", "keep", "pass", "invalid", "error", "missing"}, label)
        require((q in invalid) == (kind in {"invalid", "missing"}), label)
        if kind in {"edit", "error"}:
            require(re.fullmatch("[0-9a-f]{64}", decision["key"]), label)
        correct = kind == "keep" and not task["fault"]
        if kind == "edit":
            require(all(type(decision[k]) is bool for k in ("visible", "caller", "helper")), label)
            require(not decision["caller"] or decision["visible"], label)
            correct = task["fault"] and decision["caller"] and decision["helper"]
        require(decision["ok"] is correct and outcome[q] is correct, label)
    require(type(row["trace"]) is bool, label)
    require(
        all(
            type(row[k]) is int and row[k] >= 0
            for k in ("input_tokens", "output_tokens", "trace_calls", "cli_calls")
        ),
        label,
    )
    require(
        row["output_tokens"] <= 5 * 72 and row["input_tokens"] + row["output_tokens"] <= 4096, label
    )
    require(math.isfinite(row["seconds"]) and 0 <= row["trace_seconds"] <= row["seconds"], label)
    require(row["seconds"] <= 120 or row["exhausted"] is not None, label)
    require(row["cli_calls"] in {5, 6, 10}, label)
    if row["trace"]:
        examined = row["trace_calls"] - 3 - task["helpers"]
        require(examined in (1, 2, 3) and (examined == 3 or task["fault"]), label)
    else:
        require(row["trace_calls"] == row["trace_seconds"] == 0, label)


def pairs(data):
    require(data["v"] == 1 and data["compiler"] == "0.2.2", "unexpected format")
    require(data["registration"] == REGISTRATION and data["models"] == RESPONDENTS, "unknown study")
    require(data["seal"] == SEAL, "unknown submission seal")
    tasks = data["tasks"]
    check_tasks(tasks)
    rows = data["records"]
    require(len(rows) == 128, "incomplete study")
    groups = []
    for index, name in enumerate(RESPONDENTS):
        group = {}
        for position in range(16):
            start = 32 * index + position
            a, b = rows[start], rows[start + 16]
            require(a["task"] == b["task"] and a["task"] not in group, "unpaired task")
            task = tasks[a["task"]]
            for i, row in ((start, a), (start + 16, b)):
                require(row["id"] == f"r{i + 1:03}" and row["model"] == index, "wrong assignment")
                check_row(row, task)
            require(a["trace"] != b["trace"], "repeated condition")
            group[a["task"]] = (b, a) if a["trace"] else (a, b)
        first = [tasks[k] for k, (a, b) in group.items() if b["id"] < a["id"]]
        require(Counter(t["shape"] for t in first) == Counter(dict.fromkeys(HELPERS, 2)), name)
        require(sum(t["fault"] for t in first) == 6, name)
        for answer in ("A", "B", "C", "PASS"):
            require(sum(t["offer"] == answer for t in first) in (1, 2), name)
        groups.append(group)
    for key in tasks:
        require(sum(g[key][1]["id"] < g[key][0]["id"] for g in groups) == 2, key)
    return groups


def counts(tasks, rows):
    faults = [r for r in rows if tasks[r["task"]]["fault"]]
    clean = [r for r in rows if not tasks[r["task"]]["fault"]]
    multiple = [r for r in faults if tasks[r["task"]]["helpers"] > 1]
    seconds = math.fsum(r["seconds"] for r in rows)
    tokens = sum(r["input_tokens"] + r["output_tokens"] for r in rows)
    correct = sum(r["outcomes"]["revise"] for r in rows)
    fixes = sum(r["outcomes"]["revise"] for r in faults)

    def costs(n):
        if not n:
            return None
        return {"tokens": round(tokens / n, 2), "seconds": round(seconds / n, 6)}

    return {
        "correct": correct,
        "located": sum(r["outcomes"]["locate"] for r in faults),
        "explained": sum(r["outcomes"]["explain"] for r in faults),
        "first_fixes": sum(r["outcomes"]["write"] for r in faults),
        "fixes": fixes,
        "multi_fixes": sum(r["outcomes"]["revise"] for r in multiple),
        "joint_fixes": sum(
            all(r["outcomes"][q] for q in ("locate", "explain", "revise")) for r in faults
        ),
        "kept": correct - fixes,
        "edited_clean": sum(r["final"]["kind"] in ("edit", "error") for r in clean),
        "visible_only": sum(
            r["final"].get("visible", False) and not r["final"]["ok"] for r in faults
        ),
        "menu": sum(r["outcomes"]["choose"] for r in rows),
        "declined_bad_menu": sum(r["choice"] == tasks[r["task"]]["offer"] == "PASS" for r in rows),
        "invalid": {q: sum(q in r["invalid"] for r in rows) for q in QUESTIONS},
        "final_answers": dict(Counter(r["final"]["kind"] for r in rows)),
        "exhausted": sum(r["exhausted"] is not None for r in rows),
        "tokens": tokens,
        "input_tokens": sum(r["input_tokens"] for r in rows),
        "output_tokens": sum(r["output_tokens"] for r in rows),
        "seconds": round(seconds, 6),
        "trace_seconds": round(math.fsum(r["trace_seconds"] for r in rows), 6),
        "trace_calls": sum(r["trace_calls"] for r in rows),
        "cli_calls": sum(r["cli_calls"] for r in rows),
        "per_success": costs(correct),
        "per_fix": costs(fixes),
    }


def summarize(data):
    tasks = data["tasks"]
    summaries = []
    for name, matched in zip(RESPONDENTS, pairs(data), strict=True):
        plain, trace = [counts(tasks, list(arm)) for arm in zip(*matched.values(), strict=True)]
        changes = {}
        for q in QUESTIONS:
            wins = [k for k, (a, b) in matched.items() if b["outcomes"][q] and not a["outcomes"][q]]
            losses = [
                k for k, (a, b) in matched.items() if a["outcomes"][q] and not b["outcomes"][q]
            ]
            changes[q] = {"wins": wins, "losses": losses}
        gain = trace["correct"] - plain["correct"]
        good = trace["correct"]
        floor = (
            good >= 12
            and trace["fixes"] >= 8
            and trace["kept"] == 4
            and trace["joint_fixes"] >= 6
            and gain >= 2
            and trace["multi_fixes"] > plain["multi_fixes"]
            and trace["tokens"] <= 5500 * good
            and trace["seconds"] <= 160 * good
        )
        summaries.append(
            {
                "model": name,
                "without": plain,
                "with": trace,
                "changes": changes,
                "net": gain,
                "small_tier_screen": floor if name in RESPONDENTS[:2] else None,
            }
        )
    return {
        "public_menu_host": sum(t["host_correct"] for t in tasks.values()),
        "public_menu_ties": sum(t["host"] == "TIE" for t in tasks.values()),
        "advance_to_confirmation": all(s["small_tier_screen"] for s in summaries[:2])
        and all(s["net"] >= -2 for s in summaries),
        "paired": summaries,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="show counts, costs and changed tasks")
    args = parser.parse_args()
    try:
        data = json.loads(LEDGER.read_bytes(), object_pairs_hook=unique)
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
        require(hashlib.sha256(canonical.encode()).hexdigest() == SEALED_REPORT, "changed report")
        report = summarize(data)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError) as error:
        parser.error(f"inconsistent route ledger: {error}")
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    print("Final decisions (/16), repairs (/12), correct keeps (/4). Without route -> with route.")
    for row in report["paired"]:
        print(row["model"])
        for key in ("correct", "fixes", "kept"):
            print(f"  {key:8s} {row['without'][key]:2} -> {row['with'][key]:2}")
    print("Public-only menu control", report["public_menu_host"], "of 16")
    print("Advance to independent confirmation", report["advance_to_confirmation"])


if __name__ == "__main__":
    main()
