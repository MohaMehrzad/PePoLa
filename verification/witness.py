"""Derive one missing Boolean test result from independent, bounded caller requirements.

Only the host supplies facts, rules and the question. This module never reads a
program or calls an agent. The only untrusted answer is a single reply string.
"""

import argparse
import json
import re
import sys

if __package__:
    from . import edits
else:
    import edits

BOOLEANS = ("false", "true")
ORDER = ("less", "equal", "greater")
REPLIES = (*BOOLEANS, "ASK", "PASS")
PROMPT_BYTES = 2048


def order(args):
    left, right = map(int, args)
    return ORDER[1 + (left > right) - (left < right)]


def matches(rule, domain, rows):
    edits.fields(rule, ("expect",), ("when", "order"))
    edits.require(rule["expect"] in BOOLEANS, "expected a Boolean rule result")
    edits.require(("when" in rule) != ("order" in rule), "choose one pattern or order")
    if "order" in rule:
        edits.require(
            len(domain) == 2 and "bool" not in domain and rule["order"] in ORDER,
            "order needs two u32 inputs and less, equal or greater",
        )
        return [row for row in rows if order(row) == rule["order"]]
    pattern = rule["when"]
    edits.require(
        type(pattern) is list
        and len(pattern) == len(domain)
        and all(type(cell) is str for cell in pattern),
        "invalid pattern",
    )
    return [
        row for row in rows if all(x == "*" or x == v for x, v in zip(pattern, row, strict=True))
    ]


def question(rules, args):
    lines = [
        "Predict the required Boolean result for one input.",
        "Reply with exactly true or false. Reply ASK if no rule applies. PASS skips.",
        "A star matches any value. Order compares the first number to the second.",
    ]
    for rule in rules:
        condition = rule["order"] if "order" in rule else "(" + ", ".join(rule["when"]) + ")"
        lines.append(condition + " => " + rule["expect"])
    lines.append("Input (" + ", ".join(args) + ") =>")
    return "\n".join(lines)


def resolve(request):
    data = edits.detached(request)
    edits.fields(data, ("file", "domain", "cases", "rules"), ("query", "reply", "task_id"))
    edits.require(
        edits.text(data["file"]) and re.fullmatch(edits.MODULE_FILE, data["file"]),
        "expected a caller filename",
    )
    edits.require(("reply" in data) == ("task_id" in data), "supply task_id and reply together")
    reply = None
    token = data.pop("task_id", None)
    if "reply" in data:
        edits.require(edits.text(token) and edits.text(data["reply"], 32), "invalid submission")
        reply = data.pop("reply").strip(" \t\r\n")
        edits.require(reply in REPLIES, "reply with true, false, ASK or PASS")
    rows = edits.domain_inputs(data["domain"])
    rules = data["rules"]
    edits.require(type(rules) is list and len(rules) <= edits.MAX_CASES, "invalid rule inventory")
    edits.validate_cases({"file": data["file"], "cases": data["cases"]})
    facts = {}
    for case in data["cases"]:
        key = tuple(case["args"])
        edits.require(
            key in rows and case.get("expect") in BOOLEANS, "expected an in-domain Boolean fact"
        )
        facts[key] = case
    # Check the entire specification. A contradiction outside the current
    # question still precludes using this specification for a caller review.
    table = dict(facts)
    origins = {}
    for i, rule in enumerate(rules):
        covered = matches(rule, data["domain"], rows)
        edits.require(covered, f"rule {i} matches no input")
        for key in covered:
            if key in table:
                edits.require(table[key]["expect"] == rule["expect"], f"conflict at {key}")
            else:
                table[key] = {"args": list(key), "expect": rule["expect"]}
            origins.setdefault(key, []).append(i)
    missing = [key for key in rows if key not in table]
    pending = [key for key in rows if key not in facts]
    result = {"v": 1, "total": len(rows), "given": len(facts), "unresolved": len(missing)}
    if missing:
        result["first_unresolved"] = list(missing[0])
    if "query" in data:
        args = data["query"]
        edits.require(
            type(args) is list and tuple(args) in pending,
            "query must select a missing in-domain input",
        )
    elif pending:
        args = list(missing[0] if missing else pending[0])
    else:
        edits.require(reply is None, "no unanswered test")
        result["decision"] = "complete"
    if pending:
        key = tuple(args)
        prompt = question(rules, args)
        shown = list(range(len(rules)))
        if len(prompt.encode()) > PROMPT_BYTES:
            shown = origins.get(key, [])[:1]
            note = "Showing the first applicable rule." if shown else "No rule applies."
            prompt = note + " All rules were checked.\n" + question([rules[i] for i in shown], args)
        edits.require(len(prompt.encode()) <= PROMPT_BYTES, "oversize question")
        identity = edits.digest(
            edits.encoded(["witness-v1", edits.VERSION, dict(data, query=args), prompt])
        )
        result.update(task_id=identity, query=args, matched_rules=origins.get(key, []))
        if reply is None:
            # A question must always leave room for an answer and a final newline.
            query = dict(data, query=args, task_id=identity, reply="false")
            edits.require(len(edits.wire(query)) + 1 <= edits.MAX_REQUEST, "no room for an answer")
            result["prompt"] = prompt
            result["shown_rules"] = shown
        else:
            edits.require(identity == token, "stale or mismatched question")
        if key not in table:
            result["needs_rule"] = list(key)
        if reply == "PASS":
            return dict(result, decision="declined")
        if key not in table:
            return dict(result, decision="unsupported" if reply in BOOLEANS else "needs_rule")
        if reply == "ASK":
            return dict(result, decision="deferred")
        if reply is not None and reply != table[key]["expect"]:
            return dict(result, decision="contradiction")
        result.update(
            decision="derived" if reply is None else "confirmed",
            case={"args": list(key), "expect": table[key]["expect"]},
        )
    if not missing:
        root = {"file": data["file"], "domain": data["domain"], "cases": [table[k] for k in rows]}
        edits.validate_cases(root)
        edits.require(len(edits.wire(root)) <= edits.MAX_REQUEST, "oversize caller table")
        result["root"] = root
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(edits.MAX_REQUEST + 1)
        edits.require(len(raw) <= edits.MAX_REQUEST, "oversize request")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=edits.unique_object)
        result = resolve(data)
    except (ValueError, RecursionError) as error:
        result = {"v": 1, "decision": "rejected", "error": str(error)}
    print(edits.encoded(result).decode())
    if result["decision"] == "rejected":
        return 2
    return 0 if result["decision"] in ("confirmed", "complete", "derived") else 1


if __name__ == "__main__":
    sys.exit(main())
