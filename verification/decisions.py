"""Recount the 0.2.3 requirements, comparison and writing exercises from compact outcomes.

No compiler, model, private prompts or generated code are required. The ledger
stores answer categories. Its seal protects the recorded classifications.
"""

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import random

if __package__:
    from . import questions as q
    from .routes import RESPONDENTS, require, unique
else:
    import questions as q
    from routes import RESPONDENTS, require, unique

LEDGER = Path(__file__).parent / "results" / "studies" / "decisions.json"
FIELDS = (
    "key",
    "model",
    "position",
    "answer",
    "input",
    "output",
    "encode_ns",
    "decode_ns",
    "check_ns",
)
SEED = 4132112
WRITING = ("correct", "opposite", "boundary", "both", "PASS", "invalid", "cutoff", "timeout")


REGISTRATION = "3b59251b6c606d4ec839685d69d660a503f992d359a1286b0281e568a61e5677"
COMPILER = "1b4ede81113fa60fa18a6e8562f1b39e92d01cfa984b092e0907f970bc26e26d"
SEAL = "cbdba7d20c763a3c471a85b49c71b792076526ba2b4740bed57e810e36f0fc85"
SEALED_REPORT = "78a7dc9eca87b18ee2ad2055ac3c07d0278945fc5725e08d67dfe5de8e9ce284"


def wire(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("ascii")


def digest(data):
    return sha256(wire(data)).hexdigest()


def number(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def assignments(i, handoff=False):
    labels = [f"H{n:02}" for n in range(24)] if handoff else list(q.assignments())
    random.Random(SEED + int(handoff)).shuffle(labels)
    begin = i * (len(labels) // 4)
    return labels[begin:] + labels[:begin]


def check_inputs(data):
    require(
        data["compiler"] == "0.2.3" and data["compiler_sha256"] == COMPILER, "compiler mismatch"
    )
    require(
        data["v"] == 1 and type(data["v"]) is int and data["fields"] == list(FIELDS),
        "ledger schema",
    )
    require(
        data["roster"] == RESPONDENTS
        and data["registration"] == REGISTRATION
        and data["seal"] == SEAL,
        "participant or registration mismatch",
    )
    inputs = {k: q.prompt(k) for k in q.assignments()}
    require(len(inputs) == len(set(inputs.values())) == 1224, "primary questions")
    for i, answer in product(range(24), q.KINDS):
        inputs[f"H{i:02}.{answer}"] = q.handoff(i, answer)
    require(digest(inputs) == data["prompt_digest"], "prompt changed")
    require(
        digest([[assignments(i), assignments(i, True)] for i in range(4)]) == data["plan"],
        "assignment schedule",
    )
    controls = data["controls"]
    targets = controls["requirements"]
    policy = controls["policy"]
    require(
        targets["controls"] == {"derived": 48, "needs_rule": 24, "points": 468}
        and len(targets["resolved_ns"]) == 72
        and all(number(n, 1, 10**10) for n in targets["resolved_ns"]),
        "independent specification checks",
    )
    require(
        policy["programs_per_language"] == policy["public_checks_per_language"] == 24
        and policy["current_inputs"] == dict.fromkeys(q.LANGUAGES, 156)
        and controls["reading"] == dict.fromkeys(q.READING, 72)
        and controls["authoring"]["expression_points"]
        == {"PePoLa": 576, "Python": 2304, "Rust": 1728},
        "executable templates",
    )
    require(len(controls["callers"]) == 24, "caller checks")
    for i, row in enumerate(controls["callers"]):
        case = q.scenario(i)
        require(
            row["i"] == i
            and row["decision"] == ("propose" if case["wrong"] else "keep")
            and row["caller_inputs"] == (4 if case["flags"] else 9)
            and number(row["work_ns"], 1, 120 * 10**9),
            "caller decision",
        )
    require(len(data["loads"]) == 8 and number(data["elapsed_ns"], 1, 10**15), "cost record")
    for i, row in enumerate(data["loads"]):
        require(
            row["model"] == i % 4
            and row["follow"] is (i >= 4)
            and number(row["load_ns"], 1, 10**12),
            "participant loading",
        )


def decode(data):
    require(len(data["records"]) == 4992, "incomplete set of responses")
    rows = {}
    k = 0
    for follow, i in product((False, True), range(4)):
        for position, key in enumerate(assignments(i, follow)):
            saved = data["records"][k]
            require(type(saved) is list and len(saved) == len(FIELDS), "row shape")
            row = dict(zip(FIELDS, saved, strict=True))
            k += 1
            require(
                row["key"] == key
                and number(row["model"], i, i)
                and number(row["position"], position, position)
                and (i, key) not in rows,
                "moved or duplicated response",
            )
            allowed = WRITING if key[0] == "W" else q.KINDS
            answer = row["answer"]
            require(
                answer in allowed and not (key[0] == "C" and answer == "ASK"), "invalid category"
            )
            require(
                number(row["input"], 1, q.TOTAL - q.LIMIT)
                and number(row["output"], int(answer != "timeout"), q.LIMIT)
                and (answer != "cutoff" or row["output"] == q.LIMIT),
                "token budget",
            )
            require(
                all(number(row[k], 0, 10**12) for k in FIELDS[-3:])
                and row["encode_ns"] + row["decode_ns"] > 0
                and (
                    answer == "timeout"
                    or row["encode_ns"] + row["decode_ns"] <= q.MAX_SECONDS * 10**9
                ),
                "timing budget",
            )
            rows[i, key] = row
    return rows


def outcome(row):
    key, answer = row["key"], row["answer"]
    t = int(key[1:3])
    if answer in ("PASS", "cutoff", "invalid", "timeout") or key.startswith("W"):
        return answer
    if key.startswith("C"):
        return "correct" if q.comparison(t, key.split(".")[1])[1] == answer else "wrong"
    if ".missing." in key:
        return "asked" if answer == "ASK" else "invented"
    if answer == "ASK":
        return "deferred"
    c = q.scenario(t)
    return "correct" if answer == q.boolean(c["required"][c["position"]]) else "wrong"


def tally(rows):
    counts = Counter(map(outcome, rows))
    correct = counts["correct"] + counts["asked"]
    bill = {k: sum(row[k] for row in rows) for k in FIELDS[4:]}
    return dict(n=len(rows), correct=correct, outcomes=dict(counts), **bill)


def pairs(before, after):
    counts = Counter()
    for a, b in zip(before, after, strict=True):
        require(a["key"][1:3] == b["key"][1:3], "unmatched tasks")
        old = outcome(a) in ("correct", "asked")
        new = outcome(b) in ("correct", "asked")
        counts[("both" if old else "gain") if new else ("loss" if old else "neither")] += 1
    return {name: counts[name] for name in ("gain", "loss", "both", "neither")}


def summary(rows, model):
    def select(pattern, n=24, idx=model):
        return [rows[idx, pattern.format(i)] for i in range(n)]

    def group(style, coverage):
        return select("R{:02}." + coverage + "." + style)

    requirements = {}
    for style in q.REQUIREMENTS:
        arms = {gap: group(style, gap) for gap in q.COVERAGE}
        table = {gap: tally(batch) for gap, batch in arms.items()}
        covered = arms["complete"] + arms["other"]
        table["given"] = tally(covered)
        for label, condition in (
            ("fault", lambda c: c["wrong"]),
            ("healthy", lambda c: not c["wrong"]),
            ("flags", lambda c: c["flags"]),
            ("order", lambda c: not c["flags"]),
        ):
            table[label] = tally([r for r in covered if condition(q.scenario(int(r["key"][1:3])))])
        table["other_vs_complete"] = pairs(arms["complete"], arms["other"])
        if style != "PePoLa-full":
            reference = (
                style.replace("-excerpt", "-full") if style.endswith("excerpt") else "PePoLa-full"
            )
            table["comparison"] = {
                "against": reference,
                **{k: pairs(group(reference, k), v) for k, v in arms.items()},
            }
        requirements[style] = table

    reading = {}
    for style in q.READING:
        batch = select("C{:02}." + style, 72)
        stats = tally(batch)
        for label, subset in (
            ("strict", batch[::2]),
            ("inclusive", batch[1::2]),
            ("equal", batch[24:48]),
            ("unequal", batch[:24] + batch[48:]),
            ("target_in_binding_order", [r for i, r in enumerate(batch) if (i // 2) % 2 == 0]),
            ("target_reversed", [r for i, r in enumerate(batch) if (i // 2) % 2]),
        ):
            stats[label] = tally(subset)
        # Basic strict renders a > b as lt(b,a) or b < a. The semantic
        # direction and the first displayed operand are separate variables.
        reverse = [
            bool((i // 2) % 2) ^ (style.startswith("basic-") and i % 2 == 0) for i in range(72)
        ]
        for flag, label in ((False, "display_in_binding_order"), (True, "display_reversed")):
            stats[label] = tally(
                [row for row, swapped in zip(batch, reverse, strict=True) if swapped == flag]
            )
        for element, control in (("extended", "basic"), ("infix", "call"), ("guide", "bare")):
            if element in style:
                reference = select("C{:02}." + style.replace(element, control), 72)
                stats[f"vs_{control}"] = pairs(reference, batch)
                for name, subset in (
                    ("strict", slice(0, None, 2)),
                    ("inclusive", slice(1, None, 2)),
                ):
                    stats[name][f"vs_{control}"] = pairs(reference[subset], batch[subset])
        reading[style] = stats
    writing = {}
    for style in q.WRITING:
        batch = select("W{:02}." + style)
        stats = tally(batch)
        stats.update(strict=tally(batch[::2]), inclusive=tally(batch[1::2]))
        if style.endswith("guide"):
            stats["vs_bare"] = pairs(select("W{:02}." + style.replace("guide", "bare")), batch)
        writing[style] = stats
    later = select("H{:02}")
    prior = select("R{:02}.missing.PePoLa-full", idx=(model - 1) % 4)
    handoff = {
        "from": RESPONDENTS[(model - 1) % 4],
        "initial": tally(prior),
        "second": tally(later),
        "vs_complete": pairs(group("PePoLa-full", "complete"), later),
        "both_right": sum(
            outcome(a) == "asked" and outcome(b) == "correct"
            for a, b in zip(prior, later, strict=True)
        ),
        "both_tokens": sum(r["input"] + r["output"] for r in prior + later),
    }
    return {
        "name": RESPONDENTS[model],
        "requirements": requirements,
        "reading": reading,
        "writing": writing,
        "handoff": handoff,
    }


def summarize(data):
    require(sha256(wire(data) + b"\n").hexdigest() == SEALED_REPORT, "changed decision ledger")
    check_inputs(data)
    rows = decode(data)
    totals = {}
    for block, count in (("R", 2016), ("C", 2304), ("W", 576), ("H", 96)):
        batch = [row for (i, key), row in rows.items() if key.startswith(block)]
        require(len(batch) == count, f"{block} inventory")
        totals[block] = tally(batch)
    require(
        sum(row["load_ns"] for row in data["loads"])
        + sum(r["encode_ns"] + r["decode_ns"] for r in rows.values())
        <= data["elapsed_ns"],
        "collection times exceed elapsed time",
    )
    controls = data["controls"]
    return {
        "assignments": len(rows),
        "elapsed_ns": data["elapsed_ns"],
        "loads": data["loads"],
        "controls": {
            **controls["requirements"]["controls"],
            "resolve_ns": sum(controls["requirements"]["resolved_ns"]),
            "caller_decisions": dict(Counter(r["decision"] for r in controls["callers"])),
            "caller_inputs": sum(r["caller_inputs"] for r in controls["callers"]),
            "caller_ns": sum(r["work_ns"] for r in controls["callers"]),
            "policy": controls["policy"],
            "reading": controls["reading"],
            "authoring": controls["authoring"],
        },
        "blocks": totals,
        "respondents": [summary(rows, i) for i in range(4)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json", action="store_true", help="include paired outcomes, costs and controls"
    )
    args = parser.parse_args()
    raw = LEDGER.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    require(raw == wire(data) + b"\n", "unexpected decision ledger encoding")
    report = summarize(data)
    if args.json:
        print(json.dumps(report, sort_keys=True, separators=(",", ":")))
        return
    print(
        f"Verified {report['assignments']} recorded responses. The blocks measure different tasks."
    )
    print(
        "Respondent | PePoLa full, known /48 | asked /24 | invented /24 | basic call /72 | wrote /24 | handoff /24"
    )
    for r in report["respondents"]:
        full = r["requirements"]["PePoLa-full"]
        gap = full["missing"]
        print(
            r["name"],
            full["given"]["correct"],
            gap["correct"],
            gap["outcomes"].get("invented", 0),
            r["reading"]["basic-call-bare"]["correct"],
            r["writing"]["PePoLa-bare"]["correct"],
            r["handoff"]["second"]["correct"],
            sep=" | ",
        )


if __name__ == "__main__":
    main()
