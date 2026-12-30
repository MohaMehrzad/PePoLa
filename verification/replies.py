"""Recount the Boolean reply experiment and reconstruct its deterministic controls."""

import argparse
import hashlib
import json
from itertools import product
from pathlib import Path

if __package__:
    from .expressions import paired_outcomes
    from .routes import require, unique
else:
    from expressions import paired_outcomes
    from routes import require, unique

LEDGER = Path(__file__).parent / "results" / "studies" / "replies.json"
SEALED_REPORT = "8f54e46a415d35360aefa386327f88dd469744aa68aa2cdaaa693472fb1bad9b"
EMBEDDED = (0, 3, 7)


def catalogue():
    """Eight output bits per expression. p changes slowest and r fastest."""
    atoms = {
        "p": "00001111",
        "q": "00110011",
        "r": "01010101",
        "true": "11111111",
        "false": "00000000",
    }
    values = dict(atoms)
    for a, b in product(atoms, repeat=2):
        values[f"eq({a},{b})"] = "".join(
            "1" if x == y else "0" for x, y in zip(atoms[a], atoms[b], strict=True)
        )
    for a, b, c in product(atoms, repeat=3):
        values[f"if({a},{b},{c})"] = "".join(
            yes if flag == "1" else no
            for flag, yes, no in zip(atoms[a], atoms[b], atoms[c], strict=True)
        )
    return values


def controls(tasks, observed):
    table = catalogue()
    require(len({t["truth"] for t in tasks.values()}) == len(tasks) == 16, "Boolean cases")
    require(len(table) * 8 == observed["cells"] == 1240, "catalogue size")
    require(len(set(table.values())) == observed["distinct_masks"], "distinct functions")
    require(tasks.keys() == observed["tasks"].keys(), "control coverage")
    summary = {}
    for mode, columns in (("tests", EMBEDDED), ("complete", range(8))):
        correct = repairs = 0
        reviews = 0.0
        for key, task in tasks.items():
            truth, before = task["truth"], task["before"]
            require(before in table and truth in table.values(), key)
            require(task["fault"] is (table[before] != truth), key)
            passing = [x for x, bits in table.items() if all(bits[j] == truth[j] for j in columns)]
            if mode == "tests":
                require(task["embedded_pass"] is (before in passing), key)
            choice = "KEEP" if before in passing else min(passing, key=lambda s: (len(s), s))
            good = table[before if choice == "KEEP" else choice] == truth
            saved = observed["tasks"][key][mode]
            require(saved["picked"] == choice and saved["matching"] == len(passing), key)
            require(saved["ok"] is good and saved["seconds"] > 0, key)
            correct += good
            repairs += good and task["fault"]
            reviews += saved["seconds"]
        require(correct == observed["totals"][mode], mode)
        summary[mode] = {
            "correct": correct,
            "repairs": repairs,
            "kept": correct - repairs,
            "review_seconds": round(reviews, 6),
        }
    summary["setup_seconds"] = round(observed["compile_seconds"], 6)
    return summary


def summarize(data):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    require(hashlib.sha256(canonical.encode()).hexdigest() == SEALED_REPORT, "changed report")
    rows, tasks = data["records"], data["tasks"]
    report = paired_outcomes(data, "masked", ("free", "masked"))
    report["controls"] = controls(tasks, data["catalogue"])
    require(sum(task["fault"] for task in tasks.values()) == 12, "fault balance")
    require(len({r["id"] for r in rows}) == len(rows), "duplicate assignment")
    for i, model in enumerate(report["paired"]):
        pairs = {}
        for masked, name in ((False, "free"), (True, "masked")):
            group = [r for r in rows if r["model"] == i and r["masked"] is masked]
            for row in group:
                key = row["task"]
                require(row["output"] <= 72 and row["input"] + 72 <= 640, key)
                require(0 <= row["changed_tokens"] <= row["output"], key)
                require(0 <= row["forced_tokens"] <= row["output"], key)
                if masked:
                    require(row["input"] == pairs[key]["input"], "prompt lengths differ")
                    if not row["timeout"]:
                        require(
                            row["stop"] == "eos"
                            and row["kind"] in ("keep", "expression", "abstained"),
                            key,
                        )
                else:
                    require(row["forced_tokens"] == row["changed_tokens"] == 0, key)
                    pairs[key] = row
            model[name].update(
                wrong_expressions=sum(
                    r["kind"] == "expression" and r["status"] == "counterexample" for r in group
                ),
                wrong_keeps=sum(r["kind"] == "keep" and not r["ok"] for r in group),
                equivalent_healthy=sum(
                    r["kind"] == "expression"
                    and not tasks[r["task"]]["fault"]
                    and r["status"] == "proved_within_scope"
                    for r in group
                ),
                changed_tokens=sum(r["changed_tokens"] for r in group),
                forced_tokens=sum(r["forced_tokens"] for r in group),
            )
        model["malformed_to_correct"] = sum(
            pairs[key]["kind"] == "malformed" for key in model["wins"]
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="include paired decisions, controls and costs"
    )
    args = parser.parse_args()
    try:
        report = summarize(json.loads(LEDGER.read_bytes(), object_pairs_hook=unique))
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
        return
    print("Correct decisions out of 16. Free -> masked.")
    for row in report["paired"]:
        print(row["model"], row["free"]["correct"], "->", row["masked"]["correct"])
    control = report["controls"]
    print(
        "Host with 3 examples -> all 8 rows",
        control["tests"]["correct"],
        "->",
        control["complete"]["correct"],
    )
    print("Advance to independent confirmation", report["advance_to_confirmation"])


if __name__ == "__main__":
    main()
