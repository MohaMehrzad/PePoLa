"""Recount the paired, known-location experiment from its public outcome ledger."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

if __package__:
    from .routes import RESPONDENTS, require, unique
else:
    from routes import RESPONDENTS, require, unique

LEDGER = Path(__file__).parent / "results" / "studies" / "expressions.json"
SEALED_REPORT = "3ae0b730e879b5cc31b8d036d5ae2aa2fb17ec277cc4ecb22f2131ec5fab9437"


def tally(rows, tasks):
    counts = Counter(r["kind"] for r in rows)
    faults = [r for r in rows if tasks[r["task"]]["fault"]]
    fixes = sum(r["ok"] for r in faults)
    good = sum(r["ok"] for r in rows)
    tokens = sum(r["input"] + r["output"] for r in rows)
    seconds = sum(r["seconds"] + r["review_seconds"] for r in rows)

    def cost(n):
        if not n:
            return None
        return {"tokens": round(tokens / n, 2), "seconds": round(seconds / n, 6)}

    return {
        "correct": good,
        "repairs": fixes,
        "kept": good - fixes,
        "answers": dict(counts),
        "typed_on_faults": sum(r["kind"] == "expression" for r in faults),
        "missed_by_tests": sum(
            r["kind"] == "expression" and r["tests"] and r["status"] == "counterexample"
            for r in rows
        ),
        "healthy_rewrites": sum(
            r["kind"] == "expression" and not tasks[r["task"]]["fault"] for r in rows
        ),
        "tokens": tokens,
        "seconds": round(seconds, 6),
        "per_decision": cost(good),
        "per_repair": cost(fixes),
        "hit_length": sum(r["stop"] == "length" for r in rows),
        "timed_out": sum(r["timeout"] for r in rows),
    }


def summarize(data):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    require(hashlib.sha256(canonical.encode()).hexdigest() == SEALED_REPORT, "changed report")
    return paired_outcomes(data, "bare", ("named", "bare"))


def paired_outcomes(data, condition, names):
    """Apply the same predeclared screen to two known-slot trials, never pool them."""
    rows, tasks = data["records"], data["tasks"]
    require(len(tasks) == 16 and len(rows) == 128 and data["models"] == RESPONDENTS, "schedule")
    results = []
    for i, name in enumerate(RESPONDENTS):
        arms = []
        winners = []
        for enabled in (False, True):
            group = [r for r in rows if r[condition] is enabled and r["model"] == i]
            require(Counter(r["task"] for r in group) == Counter(tasks.keys()), "unpaired task")
            for row in group:
                fault = tasks[row["task"]]["fault"]
                needed = ("expression", "propose") if fault else ("keep", "keep")
                correct = (row["kind"], row["verdict"]) == needed
                require(row["ok"] is correct, row["id"])
                if correct:
                    require(row["tests"] and row["status"] == "proved_within_scope", row["id"])
            arms.append(tally(group, tasks))
            winners.append({r["task"] for r in group if r["ok"]})
        baseline, treatment = arms
        gain = treatment["correct"] - baseline["correct"]
        good = treatment["correct"]
        floor = (
            good >= 12
            and treatment["repairs"] >= 8
            and treatment["kept"] == 4
            and gain >= 2
            and treatment["tokens"] <= 5500 * good
            and treatment["seconds"] <= 160 * good
        )
        results.append(
            {
                "model": name,
                names[0]: baseline,
                names[1]: treatment,
                "net": gain,
                "wins": sorted(winners[1] - winners[0]),
                "losses": sorted(winners[0] - winners[1]),
                "small_tier_screen": floor if i < 2 else None,
            }
        )
    return {
        "paired": results,
        "advance_to_confirmation": all(s["small_tier_screen"] for s in results[:2])
        and all(s["net"] >= -2 for s in results),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include matched tasks and costs")
    args = parser.parse_args()
    try:
        report = summarize(json.loads(LEDGER.read_bytes(), object_pairs_hook=unique))
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    print("Correct decisions out of 16. Named -> expression only.")
    for row in report["paired"]:
        print(row["model"], row["named"]["correct"], "->", row["bare"]["correct"])
    print("Advance to independent confirmation", report["advance_to_confirmation"])


if __name__ == "__main__":
    main()
