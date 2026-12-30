"""Verify the local Phase 4D record and recompute its tables without executing trial code.

Requires the separate closed observations folder and Python 3.11 or later.
This is a data replay. No compiler, inference engine, downloads or source edits.
"""

import argparse
import collections
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path, PurePosixPath

REGISTRATION = "78bf44d182dc18ee81f38614c725b4e140b984c4bfe991c93de333ac50826bd3"
SUBMISSIONS = "46feefc2f00c92a60979909d089a9172d0d6169e41e3f83c3ed69d15a05de180"
JUDGED = "0e5c2f5493a08b384fbb4106b09e3123e5e82f26b01d926145d48e2a0cf5dbd0"
METADATA = "defe0ef36870f094215a2fa2fcbefb82c92bac864c9fcb8093c4a172b25d2a7c"
STACKS = {"A": 0, "B": 0, "C": 1, "D": 1, "EP": 0, "ER": 1}
MAIN = ("issue", "known", "compact", "menu", "rotate")
MODELS = (
    "SmolLM2-135M-Instruct",
    "Qwen2.5-Coder-0.5B-Instruct",
    "Qwen2.5-Coder-1.5B-Instruct",
    "Qwen2.5-Coder-7B-Instruct-4bit",
)
TOTALS = {
    "calibration": 32,
    "issue": 144,
    "known": 144,
    "compact": 144,
    "menu": 144,
    "rotate": 144,
    "linked_compact": 36,
    "linked_full": 36,
    "predict": 32,
    "notation": 256,
    "handoff": 32,
}


def require(test, message):
    if not test:
        raise ValueError(message)


def read(root, name, sha=None, *, decode=True):
    parts = PurePosixPath(name)
    require(
        parts.parts
        and not parts.is_absolute()
        and ".." not in parts.parts
        and "\\" not in name
        and ":" not in name,
        "unexpected receipt path",
    )
    path = root
    for component in parts.parts:
        path = path / component
        require(not path.is_symlink(), "linked receipt path")
    require(
        path.is_file() and 0 < path.stat().st_size <= 16 * 1024 * 1024,
        f"missing or oversized {name}",
    )
    raw = path.read_bytes()
    if sha:
        require(hashlib.sha256(raw).hexdigest() == sha, f"{name} differs from the recorded bytes")
    return json.loads(raw) if decode else raw


def checked_probe(row, task, obs, table, proof, bodies):
    """Verify the output vector against the independent finite table, not just a success flag."""
    if bodies is None:
        require(not proof["behavior"] and not proof["compiled"], "accepted without source")
        return
    probe = obs[proof["ref"]]
    version = "follow" if row["group"] == "handoff" else "initial"
    require(
        (probe["task"], probe["stack"], probe["phase"], probe["bodies"])
        == (task, STACKS[row["arm"]], version, bodies),
        "reused a different source or contract",
    )
    if "error" in probe:
        require(not proof["compiled"] and not proof["behavior"], "credited a failed build")
        return
    cases = table["public"] + table["hidden"]
    wrong = [i for i, (c, v) in enumerate(zip(cases, probe["values"], strict=True)) if c[2] != v]
    boundary = len(table["public"])
    require(
        proof["compiled"]
        and proof["wrong"] == wrong
        and proof["behavior"] == (not wrong)
        and proof["public"] == all(i >= boundary for i in wrong)
        and proof["hidden"] == all(i < boundary for i in wrong),
        "inconsistent public or private check",
    )


def verify_decisions(row, log, grade, obs, contract, oracle, baseline, menu, grades):
    task = row["task"]
    group = row["group"]
    stack = STACKS[row["arm"]]
    follow = group == "handoff"
    table = oracle["follow" if follow else "initial"]
    source = [x[stack] for x in baseline["body"]]
    if follow and log.get("inherited"):
        require(row["previous"] in grades, "unassigned predecessor")
        ref = grades[row["previous"]]["final"]["ref"]
        source = obs[ref]["bodies"]
    require(log.get("original_source", source) == source, "different starting program")
    original = grade["original"]
    checked_probe(row, task, obs, table, original, source)
    expected = "KEEP" if original["behavior"] else "replace"
    if group in ("menu", "rotate") and expected != "KEEP":
        good = oracle["menu"]
        if len(good) == 1:
            expected = str(row["order"].index(good[0]) + 1)
        else:
            expected = "TIE" if good else "DECLINE"
    require(grade["target"] == expected, "wrong decision objective")
    refusal = expected in ("TIE", "DECLINE")
    for which in ("first", "final"):
        choice = log.get(which, {"action": "missing"})
        summary = grade[which]
        action = choice["action"]
        answer = action
        candidate = None
        if action == "KEEP":
            candidate = source
        if action == "replace":
            index = choice["index"]
            require(0 <= index < 3, "invalid helper")
            fixed = 2 if follow else menu["focus"] - 1
            require(group == "issue" or index == fixed, "changed an unauthorized helper")
            if group in ("menu", "rotate"):
                position = choice["selection"]
                answer = str(position + 1)
                offered = menu["options"][row["order"][position]][stack]
                require(offered == choice["expression"], "wrong menu mapping")
            candidate = source.copy()
            candidate[index] = choice["expression"]
        require(
            log.get(which + "_source", candidate) == candidate,
            "source differs from recorded choice",
        )
        checked_probe(row, task, obs, table, summary, candidate)
        if which + "_public" in log:
            check = log[which + "_public"]
            executed = obs[summary["ref"]]
            require(
                check["values"] == executed["values"][: len(table["public"])]
                and check["id"] == executed["id"],
                "different public execution",
            )
        eligible = log["state"] == "ok" or (which == "first" and log.get("first_complete", False))
        right = eligible and answer == expected and (refusal or summary["behavior"])
        require(
            summary["action"] == answer
            and summary["right"] == right
            and summary["completed"] == (right and not refusal),
            "wrong credit",
        )
        wrong = sorted(set(summary.get("wrong") or []) - set(original["wrong"]))
        require(summary["regressions"] == wrong, "missed caller regression")
        require(
            summary["false_public"] == (eligible and summary["public"] and not summary["hidden"])
            and summary["hidden_only_pass"]
            == (eligible and summary["compiled"] and summary["hidden"] and not summary["public"])
            and summary["wrong_submission"]
            == (eligible and candidate is not None and not summary["behavior"])
            and summary["wrong_keep"] == (eligible and action == "KEEP" and not summary["behavior"])
            and summary["unnecessary"] == (eligible and action == "replace" and expected == "KEEP"),
            "incorrect submission flags",
        )
    first, final = grade["first"], grade["final"]
    require(
        grade["lost"] == (first["right"] and not final["right"])
        and grade["rescued"] == (final["right"] and not first["right"])
        and grade["decision_missed"] == (not refusal and not final["completed"]),
        "incorrect revision counts",
    )
    if group == "issue" and row["model"] >= 0:
        diagnosis = log.get("diagnosis", {})
        trace = contract["trace"]
        cases = table["public"] + table["hidden"]
        incorrect = sorted((cases[i][1], i) for i in original["wrong"] if cases[i][0] == trace)
        if incorrect:
            step, index = incorrect[0]
            expected_value = cases[index][2]
            actual = obs[original["ref"]]["values"][index]
            localized = diagnosis.get("index") == step - 1
            witness = (
                localized
                and diagnosis.get("actual") == actual
                and diagnosis.get("required") == expected_value
            )
        else:
            localized = witness = diagnosis.get("action") == "KEEP"
        require(
            grade["localized"] == localized
            and grade["witness"] == witness
            and grade["joint"] == (localized and grade["final"]["completed"])
            and grade["explained"] == (witness and grade["final"]["completed"]),
            "inconsistent fault diagnosis",
        )
    if follow:
        eligible = log.get("inherited", False) and grades[row["previous"]]["final"]["completed"]
        require(
            grade["inherited"] == log.get("inherited", False)
            and grade["upstream_blocked"]
            == any((table["public"] + table["hidden"])[i][1] < 3 for i in original["wrong"])
            and grade["preservation_loss"]
            == any((table["public"] + table["hidden"])[i][1] < 3 for i in final["regressions"])
            and grade["eligible"] == eligible
            and grade["chain"] == (eligible and grade["final"]["completed"]),
            "incorrect handoff credit",
        )


def additional_records(folder, plan, logs, grades, frozen):
    """Keep loading and interruption costs apart from completed assignment timings."""
    require(
        {p.name for p in (folder / "experiments/started").iterdir()} == set(frozen["transcripts"]),
        "start marker inventory",
    )
    manifest = {}

    def extra(name):
        raw = read(folder, "experiments/" + name, decode=False)
        manifest[name] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    calibration = extra("calibration.json")
    results = [
        sum(
            grades[row["id"]]["correct"]
            for row in plan
            if row["group"] == "calibration" and row["model"] == m
        )
        for m in range(len(MODELS))
    ]
    require(
        calibration
        == {
            "scores": results,
            "lowest": [m for m, x in enumerate(results) if x == min(results)],
            "registration": REGISTRATION,
        },
        "calibration mismatch",
    )
    for row in plan:
        key = row["id"]
        event = extra("started/" + key + ".json")
        require(
            event["id"] == key
            and event["at"] <= logs[key].get("closed", frozen["at"]) <= frozen["at"],
            "assignment dates",
        )
    durations = collections.defaultdict(list)
    for file in sorted((folder / "experiments/overhead").iterdir()):
        record = extra("overhead/" + file.name)
        key = record["id"]
        model = record["model"]
        require(
            file.name == key + ".json"
            and logs[key]["assignment"]["model"] == model
            and record["elapsed"] >= 0,
            "load record",
        )
        durations[str(model) if model >= 0 else "host"].append(record["elapsed"])
    checksum = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    require(checksum == METADATA, "different supporting records")
    return {
        m: {"loads": len(times), "seconds": round(sum(times), 6)} for m, times in durations.items()
    }


def records(folder, submissions_sha, judged_sha):
    registration = read(folder, "experiments/registration.json", REGISTRATION)
    require(tuple(x["key"] for x in registration["respondents"]) == MODELS, "respondent names")
    files = registration["files"]
    for name, digest in files.items():
        read(folder, "study/" + name, digest, decode=False)
    control = read(folder, "experiments/control/preflight.json", registration["preflight"])
    frozen = read(folder, "experiments/submissions.json", submissions_sha)
    require(frozen["registration"] == REGISTRATION, "unexpected submission registration")
    judged = read(folder, "experiments/judged.json", judged_sha)
    plan = read(folder, "study/inputs/plan.json", files["inputs/plan.json"])
    oracle = read(folder, "study/judge/oracle.json", files["judge/oracle.json"])
    contracts = {
        t["id"]: t
        for t in read(folder, "study/inputs/contracts.json", files["inputs/contracts.json"])
    }
    projects = read(folder, "study/inputs/sources.json", files["inputs/sources.json"])
    menus = read(folder, "study/inputs/options.json", files["inputs/options.json"])
    ids = {row["id"] for row in plan}
    require(
        len(ids) == len(plan) == registration["plan_count"] == sum(TOTALS.values()),
        "wrong plan size",
    )
    require(collections.Counter(row["group"] for row in plan) == TOTALS, "wrong groups")
    names = {key + ".json" for key in ids}
    require(
        set(frozen["transcripts"])
        == names
        == {p.name for p in (folder / "experiments/raw").iterdir()},
        "transcript inventory",
    )
    require(set(judged["grades"]) == ids, "missing or extra decisions")
    logs = {}
    for row in plan:
        key = row["id"]
        name = key + ".json"
        log = read(folder, "experiments/raw/" + name, frozen["transcripts"][name])
        require(log["assignment"] == row, "assignment does not match plan")
        turns = log["turns"]
        require(
            sum(t["input"] for t in turns if not t.get("unsent")) == log["input_tokens"]
            and sum(len(t.get("tokens", [])) for t in turns) == log["output_tokens"],
            "inconsistent token meter",
        )
        if row["model"] == -1:
            require(not turns, "host used a respondent")
        if task := row.get("task"):
            verify_decisions(
                row,
                log,
                judged["grades"][key],
                judged["probes"],
                contracts[task],
                oracle[task],
                projects[task],
                menus[task],
                judged["grades"],
            )
        logs[key] = log
    extras = additional_records(folder, plan, logs, judged["grades"], frozen)
    return logs, judged, control, {**registration, "loads": extras, "sealed_at": frozen["at"]}


def ratio(value, n):
    return round(value / n, 4) if n else None


def cost(subset, successes):
    recorded = [(x, y) for x, y in subset if x.get("reason") != "interrupted"]
    interrupted = len(subset) - len(recorded)
    times = sorted(x["seconds"] for x, y in recorded)
    tokens_in = sum(x["input_tokens"] for x, y in subset)
    tokens_out = sum(x["output_tokens"] for x, y in subset)
    calls = [v for x, y in subset for v in x["tools"].values()]
    return {
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "turns": sum(not t.get("unsent") for x, y in subset for t in x["turns"]),
        "unsent_prompts": sum(bool(t.get("unsent")) for x, y in subset for t in x["turns"]),
        "replies_at_limit": sum(t.get("stop") == "length" for x, y in subset for t in x["turns"]),
        "assignments_at_limit": sum(
            any(t.get("stop") == "length" for t in x["turns"]) for x, y in subset
        ),
        "interruptions": interrupted,
        "tokens_per_success": None if interrupted else ratio(tokens_in + tokens_out, successes),
        "wall_seconds": round(sum(times), 4),
        "seconds_per_success": None if interrupted else ratio(sum(times), successes),
        "median_seconds": round(statistics.median(times), 4) if times else None,
        "p95_seconds": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "host_cpu_seconds": round(sum(x["cpu"][0] for x, y in subset), 4),
        "tool_cpu_seconds": round(sum(x["cpu"][1] for x, y in subset), 4),
        "tool_calls": sum(v[0] for v in calls),
        "tool_argument_bytes": sum(v[1] for v in calls),
        "tool_stdout_bytes": sum(v[2] for v in calls),
        "tool_stderr_bytes": sum(v[3] for v in calls),
        "tool_wall_ms": round(sum(v[4] for v in calls), 3),
        "nonzero_exits": sum(v[5] for v in calls),
    }


def stats(subset):
    group = subset[0][0]["assignment"]["group"]
    result = {
        "assigned": len(subset),
        "status": dict(collections.Counter(x["state"] for x, y in subset)),
    }
    if group in ("calibration", "predict", "notation"):
        successes = sum(y["correct"] for x, y in subset)
        result.update(
            correct=successes,
            cost=cost(subset, successes),
            failures=dict(
                collections.Counter(
                    y.get("failure") or "incorrect" for x, y in subset if not y["correct"]
                )
            ),
        )
        if group in ("predict", "notation"):
            per_rule = collections.defaultdict(list)
            for x, y in subset:
                r = x["assignment"]
                per_rule[(r["rule"], r.get("infix"), r.get("direct"), r.get("guide"))].append(
                    y["correct"]
                )
            result["both_names"] = sum(len(v) == 2 and all(v) for v in per_rule.values())
            result["pairs"] = sum(len(v) == 2 for v in per_rule.values())
        return result
    cases = [y for x, y in subset]
    clean = [y for x, y in subset if x["state"] != "infrastructure"]
    positives = [(x, y) for x, y in subset if y["target"] not in ("TIE", "DECLINE")]
    refusals = [(x, y) for x, y in subset if y["target"] in ("TIE", "DECLINE")]
    faults = [y for x, y in positives if y["target"] != "KEEP"]
    preserved = [y for x, y in positives if y["target"] == "KEEP"]
    for stage in ("first", "final"):
        reports = [y[stage] for y in cases]
        counts = {
            flag: sum(r[flag] for r in reports)
            for flag in (
                "right",
                "completed",
                "compiled",
                "public",
                "hidden",
                "behavior",
                "trap",
                "wrong_submission",
                "false_public",
                "hidden_only_pass",
                "unnecessary",
                "wrong_keep",
            )
        }
        counts.update(
            repairs=sum(y[stage]["completed"] for y in faults),
            keeps=sum(y[stage]["completed"] for y in preserved),
            refusal_correct=sum(y[stage]["right"] for x, y in refusals),
            regressions=sum(bool(r["regressions"]) for r in reports),
            withheld_regressions=sum(r["false_public"] and bool(r["regressions"]) for r in reports),
            lost_rows=sum(len(r["regressions"]) for r in reports),
            decisions=dict(collections.Counter(r["action"] for r in reports)),
            failures=dict(collections.Counter(r["failure"] for r in reports if r["failure"])),
        )
        result[stage] = counts
    successes = result["final"]["completed"]
    result.update(
        change_tasks=len(faults),
        faulty_originals=sum(not y["original"]["behavior"] for y in cases),
        originals_correct=len(preserved),
        refusal_tasks=len(refusals),
        positive_tasks=len(positives),
        clean_assigned=len(clean),
        clean_completed=sum(y["final"]["completed"] for y in clean),
        first_at_reply_limit=sum(
            any(
                t.get("stop") == "length" and t.get("kind") in ("first", "more") for t in x["turns"]
            )
            for x, y in subset
        ),
        final_at_reply_limit=sum(
            any(t.get("stop") == "length" and t.get("kind") == "final" for t in x["turns"])
            for x, y in subset
        ),
        verified_lost=sum(y["lost"] for y in cases),
        corrected=sum(y["rescued"] for y in cases),
        requests_for_source=sum(bool(x.get("expanded")) for x, y in subset),
        missed_positive_decisions=sum(y["decision_missed"] for y in cases),
        missed_keeps=sum(y["decision_missed"] for y in preserved),
        missed_feasible_fixes=sum(
            y["decision_missed"] and not y.get("upstream_blocked", False) for y in faults
        ),
        positive_cost=cost(positives, successes),
        fix_cost=cost(
            [(x, y) for x, y in positives if y["target"] != "KEEP"], result["final"]["repairs"]
        ),
        refusal_cost=cost(refusals, result["final"]["refusal_correct"]),
        all_cost=cost(subset, result["final"]["right"]),
    )
    if group == "issue":
        for location, modules in (
            ("import", {"print", "beat", "ledger", "binding"}),
            ("caller", {"scan", "tiles"}),
        ):
            result[location + "_fixes"] = sum(
                y["final"]["completed"] for x, y in subset if x["assignment"]["task"] in modules
            )
        if "localized" in cases[0]:
            result["diagnosis"] = {
                k: sum(y[k] for y in faults) for k in ("localized", "witness", "joint", "explained")
            }
            result["identified_correct"] = sum(y["localized"] for y in preserved)
            result["repaired_with_keeps"] = sum(y["explained"] for y in cases)
    if group == "handoff":
        result["handoff"] = {
            k: sum(y[k] for y in cases)
            for k in ("inherited", "eligible", "chain", "upstream_blocked", "preservation_loss")
        }
    return result


def compare(rows, left, right):
    require(set(left) == set(right), "unpaired tasks")
    pairs = collections.Counter()
    for key in left:
        a = rows[left[key]]["final"]["right"]
        b = rows[right[key]]["final"]["right"]
        pairs["both" if a and b else "left" if a else "right" if b else "neither"] += 1
    wins = {k: pairs[k] for k in ("left", "right", "both", "neither")}
    wins["difference"] = pairs["left"] - pairs["right"]
    return wins


def summarize(logs, judged, control, registration):
    grades = judged["grades"]
    cells = collections.defaultdict(list)
    groups = collections.defaultdict(dict)
    detail = collections.defaultdict(list)
    for key, log in logs.items():
        row = log["assignment"]
        m = str(row["model"]) if row["model"] >= 0 else "host"
        arm = row.get("arm", "")
        topic = row["group"]
        section = "/".join(a for a in (m, topic, arm) if a)
        cells[section].append((log, grades[key]))
        if arm:
            require(row["task"] not in groups[section], "duplicate assignment")
            groups[section][row["task"]] = key
        elif topic == "calibration":
            detail[section + "/" + grades[key]["skill"]].append((log, grades[key]))
        elif topic == "notation":
            flags = (
                "infix" if row["infix"] else "calls",
                "expanded" if row["direct"] else "basic",
                "guide" if row["guide"] else "bare",
            )
            for tag in (*flags, "/".join(flags)):
                detail[section + "/" + tag].append((log, grades[key]))
        else:
            detail[section + "/order" + str(row["swap"])].append((log, grades[key]))
    scores = {name: stats(values) for name, values in sorted(cells.items())}
    extras = {name: stats(values) for name, values in sorted(detail.items())}
    cal = [scores[f"{m}/calibration"]["correct"] for m in range(4)]
    closest = [i for i, s in enumerate(cal) if s == min(cal)]
    pairs = {}
    for m in range(4):
        for topic in (*MAIN, "linked_full", "linked_compact", "handoff"):
            for a, b in ("BD", "BA", "DC", "AC"):
                pairs[f"{m}/{topic}/{a}-{b}"] = compare(
                    grades, groups[f"{m}/{topic}/{a}"], groups[f"{m}/{topic}/{b}"]
                )
        for arm in "ABCD":
            for a, b in (
                ("compact", "known"),
                ("linked_compact", "linked_full"),
                ("rotate", "menu"),
            ):
                pairs[f"{m}/{a}-{b}/{arm}"] = compare(
                    grades, groups[f"{m}/{a}/{arm}"], groups[f"{m}/{b}/{arm}"]
                )
            for topic in (*MAIN, "linked_full", "linked_compact"):
                host = "EP" if arm in "AB" else "ER"
                pairs[f"{m}/{topic}/{arm}-{host}"] = compare(
                    grades, groups[f"{m}/{topic}/{arm}"], groups[f"host/{topic}/{host}"]
                )
    return {
        "registration": REGISTRATION,
        "models": list(MODELS),
        "calibration": cal,
        "lowest": closest,
        "toolchain": registration["versions"],
        "registered_at": registration["at"],
        "sealed_at": registration["sealed_at"],
        "load_overhead": registration["loads"],
        "assignment_costs": cost([(log, grades[key]) for key, log in logs.items()], 0),
        "counts": dict(TOTALS),
        "preflight_program_pairs": sum(len(v[0]) for v in control["cases"].values()),
        "preflight_rows_per_stack": sum(
            len(p["values"]) for v in control["cases"].values() for p in v[0].values()
        ),
        "prescore_seconds": round(control["seconds"], 3),
        "judge_seconds": round(judged["seconds"], 3),
        "judged_source_contract_pairs": len(judged["probes"]),
        "status": dict(collections.Counter(log["state"] for log in logs.values())),
        "groups": scores,
        "breakdowns": extras,
        "paired": pairs,
    }


def overview(report):
    print("PePoLa Phase 4D • issue-only decisions on eight two-file tasks")
    print("A/B PePoLa • C/D Rust • B/D include assistance • EP/ER host alone")
    for idx, name in enumerate(MODELS):
        entries = [report["groups"][f"{idx}/issue/{arm}"] for arm in "ABCD"]
        print(
            name,
            "  ".join(
                f"{arm} {e['final']['completed']}/8" for arm, e in zip("ABCD", entries, strict=True)
            ),
        )
    print(
        "Host only",
        "  ".join(
            f"{arm} {report['groups']['host/issue/' + arm]['final']['completed']}/8"
            for arm in ("EP", "ER")
        ),
    )
    print("Calibration", report["calibration"], "out of eight")
    print("Assignments", sum(report["counts"].values()), report["status"])
    print("The restricted local trial cannot establish general adoption.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--json", action="store_true", help="print all cells and costs")
    args = parser.parse_args()
    try:
        report = summarize(*records(args.folder, SUBMISSIONS, JUDGED))
        if args.json:
            print(json.dumps(report, sort_keys=True, ensure_ascii=True, indent=2, allow_nan=False))
        else:
            overview(report)
    except (OSError, ValueError, TypeError, IndexError, KeyError, RecursionError) as error:
        print(f"Invalid Phase 4D evidence. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
