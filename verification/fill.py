"""Ask for one PePoLa expression and check the answer against its callers.

The trusted host supplies the location, rule and verification roots. Only send
the prompt to the author. This tool does not call a model or edit the project.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

if __package__:
    from . import edits
else:
    import edits

PROMPT_BYTES = 2048
REQUIRED = ("file", "entry", "path", "roots", "rule")


def prompt_for(slot, rule):
    """Describe only the selected slot, preserving compiler-reported access modes."""
    inputs = ", ".join(f"{n}:{t}" for n, t in slot["inputs"].items())
    lines = [
        f"PePoLa function {slot['entry']}. Replace one expression.",
        f"Inputs: {inputs or 'none'}. Result: {slot['type']} ({slot['mode']}).",
    ]
    for name, binding in slot["bindings"].items():
        lines.append(f"{name}:{binding['type']} access {binding['access']}.")
    types = set(slot["inputs"].values()) | {b["type"] for b in slot["bindings"].values()}
    if slot["type"] == "bool" and types <= {"bool"}:
        lines.extend(
            (
                "Boolean values are true and false. eq(a,b) tests whether a and b agree.",
                "if(c,t,f) returns t when c is true and f when c is false.",
            )
        )
    elif slot["type"] in ("u32", "bool"):
        lines.extend(
            (
                "add(a,b) is a+b. sub(a,b) is a-b. mul(a,b) is a*b.",
                "div(a,b) divides integers. rem(a,b) gives the remainder.",
                "lt(a,b) tests a<b. eq(a,b) tests equality. if(test,yes,no) selects a value.",
            )
        )
    lines.extend(
        (
            f"Current expression: {slot['before']}",
            f"Required: {rule}",
            "Return just the new expression on one line. No assignment, explanation or backticks.",
            "Return KEEP if already correct. Return PASS if unsure.",
        )
    )
    prompt = "\n".join(lines)
    edits.require(len(prompt.encode()) <= PROMPT_BYTES, "choose a smaller slot or use edits.py")
    return prompt


def fill(project, request, compiler=edits.TOOL, *, native=False):
    """First obtain a prompt. Repeat with the task ID and one verbatim reply."""
    edits.fields(request, REQUIRED, ("fuel", "task_id", "reply"))
    submit = "reply" in request
    edits.require(submit == ("task_id" in request), "supply task_id and reply together")
    rule = request["rule"]
    edits.require(
        edits.text(rule, PROMPT_BYTES) and rule.strip() and rule.isprintable(),
        "expected a single printable rule",
    )
    target = {k: v for k, v in request.items() if k not in ("rule", "task_id", "reply")}
    edits.require(len(edits.encoded(request)) <= edits.MAX_REQUEST, "oversize request")
    if submit:
        edits.require(edits.text(request["reply"]), "expected a short reply")
        reply = request["reply"].strip(" \t\r\n")
        edits.require(reply and reply.replace("\t", " ").isprintable(), "expected exactly one line")
    inspection = edits.review(project, target, compiler, native=native)
    prompt = prompt_for(inspection["slot"], rule)
    # The review base already binds the project, obligations, compiler and target.
    task_id = edits.digest(edits.encoded([1, inspection["base"], prompt]))
    result = {"v": 1, "task_id": task_id}
    if not submit:
        minimal = {**request, "task_id": task_id, "reply": "KEEP"}
        edits.require(
            len(edits.encoded(minimal)) < edits.MAX_REQUEST, "no room to submit this task"
        )
        return {**result, "prompt": prompt}
    edits.require(
        request["task_id"] == task_id, "stale task, rule, source or verification settings"
    )
    if reply == "PASS":
        return {**result, "answer": "pass", "decision": "declined"}
    keep = reply == "KEEP"
    comparison = {
        **target,
        "base": inspection["base"],
        "before": inspection["before"],
        "candidates": [inspection["before"] if keep else reply],
    }
    edits.require(len(edits.encoded(comparison)) <= edits.MAX_REQUEST, "oversize comparison")
    review = edits.review(project, comparison, compiler, native=native)
    decision = review["decision"]
    # The original can win even when the submitted expression is wrong.
    if decision == "keep" and not keep:
        decision = "unsupported"
    if review["reports"]["0"]["status"] == "invalid" and decision != "inconclusive":
        decision = "rejected"
    return {
        **result,
        "answer": "keep" if keep else "expression",
        "decision": decision,
        "review": review,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--tool", type=Path, default=edits.TOOL)
    parser.add_argument(
        "--native", action="store_true", help="check both native optimization levels"
    )
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(edits.MAX_REQUEST + 1)
        edits.require(len(raw) <= edits.MAX_REQUEST, "oversize request")
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=edits.unique_object)
        result = fill(args.project, request, args.tool, native=args.native)
    except (ValueError, RecursionError) as exc:
        result = {"v": 1, "decision": "rejected", "error": str(exc)}
    except (edits.Unresolved, OSError, subprocess.TimeoutExpired, RuntimeError) as exc:
        result = {"v": 1, "decision": "inconclusive", "error": str(exc)}
    print(edits.encoded(result).decode())
    return {None: 0, "keep": 0, "propose": 0, "rejected": 2, "inconclusive": 3}.get(
        result.get("decision"), 1
    )


if __name__ == "__main__":
    sys.exit(main())
