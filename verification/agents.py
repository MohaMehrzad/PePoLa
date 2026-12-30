"""Language usability checks with saved replies and an optional local respondent.

Reply text is untrusted. It never reaches a shell, eval, compiler backend or program
runner. Public K expressions receive a typed preview and an independent finite table.
The module menu evaluates only fixed, developer-written example programs.
"""

from evidence import provenance

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess

from chips import ROOT, TOOL, require, run

HERE = ROOT / "verification"
DATA = HERE / "results" / "agent-trial.jsonl"
PUBLIC = ROOT / "PePoLa-observations.txt"
ARGS = (("a", "b"), ("n",), ("stock", "sold"), ("x",), ("width", "height"), ("x", "y"))
ORACLES = (
    max,
    lambda n: n + 3,
    lambda a, b: max(0, a - b),
    lambda x: 8 if x == 4 else 2,
    lambda w, h: 2 * (w + h),
    lambda x, y: abs(x - y),
)

# Goal, rule, context, output type, baseline body, path, choices, expected output.
MENU = [
    (
        "Change n so main returns 42.",
        "set",
        "",
        "u32",
        "var(n,5,seq(unit,n))",
        [2, 0],
        ["set(n,42)", "unit", "set(n,41)"],
        "42",
    ),
    (
        "Count Unicode scalars in A🌍.",
        "chars",
        "",
        "u32",
        "0",
        [],
        ['len("A🌍")', 'chars("A🌍")', 'chars("A")'],
        "2",
    ),
    (
        "Read the y coordinate.",
        "field",
        "struct pair(x:u32,y:u32)",
        "u32",
        "let(p,pair(7,9),0)",
        [2],
        ["field(p,x)", "0", "field(p,y)"],
        "9",
    ),
    (
        "Return none for a missing element at index 2 in a two-item list.",
        "at",
        "",
        "option(u32)",
        "let(xs,list(7,9),none)",
        [2],
        ["at(xs,2)", "at(xs,1)", "at(xs,0)"],
        "none",
    ),
    (
        "Read the first item with a zero fallback.",
        "borrow",
        "",
        "u32",
        "own(buf,list(9,8),borrow(buf,v,0))",
        [2, 2],
        ["len(v)", "opt(at(v,1),0,n,n)", "opt(at(v,0),0,n,n)"],
        "9",
    ),
    (
        "Get the Euclidean length of v.",
        "geometry",
        "use geometry",
        "f32",
        "let(v,vec3(3.0,4.0,0.0),0.0)",
        [2],
        ["dot(v,v)", "length(v)", "field(v,x)"],
        "5.0",
    ),
    (
        "Return 1 for open and 0 for closed.",
        "match",
        "enum door(closed,open)",
        "u32",
        "let(d,door(open),0)",
        [2],
        ["match(d,closed,1,open,0)", "match(d,closed,0,open,1)", "0"],
        "1",
    ),
    (
        "Add five to x.",
        "i32",
        "",
        "i32",
        "let(x,i32(-2),x)",
        [2],
        ["sub(x,i32(5))", "mul(x,i32(5))", "add(x,i32(5))"],
        "i32(3)",
    ),
]


def archive():
    rows = [json.loads(line) for line in PUBLIC.read_text().splitlines()]
    plan = next(row["data"] for row in rows if row["type"] == "plan" and row["name"] == "study")
    prompts = {
        key: (prompt, answer)
        for key, prompt, answer in plan["cases"]
        if re.fullmatch("[GR][1-6]K", key)
    }
    responses = {}
    for row in rows:
        if row["type"] != "reply" or row["study"] != "study":
            continue
        item = row["data"]
        if item["id"] in prompts:
            responses.setdefault(item["model"], {})[item["id"]] = item["reply"]
    require(
        len(prompts) == 12
        and len(responses) == 4
        and all(x.keys() == prompts.keys() for x in responses.values()),
        "incomplete archive",
    )
    return prompts, responses


def questions(public):
    prompts = [{"id": key, "prompt": text} for key, (text, _) in public.items()]
    solutions = {}
    checks = []
    for i, (goal, rule, context, ty, body, path, choices, answer) in enumerate(MENU, 1):
        src = f"module trial\n{context}\nfn main()->{ty}!{{}}={body}\n".encode()
        address = json.dumps(path, separators=(",", ":"))
        slot = json.loads(run(TOOL, "inspect", "-", "--path", address, "--json", data=src))
        view = {k: slot[k] for k in ("before", "type", "inputs", "bindings")}
        reference = run(TOOL, "doc", rule).decode().strip()
        valid = []
        for j, expr in enumerate(choices):
            revised = run(
                TOOL,
                "preview",
                "-",
                "--path",
                address,
                "--before",
                slot["before"],
                "--expr",
                expr,
                data=src,
            )
            if run(TOOL, "run", "-", data=revised).decode().strip() == answer:
                valid.append(str(j))
        require(len(valid) == 1, f"ambiguous task {i}")
        key = f"M{i}"
        solutions[key] = valid[0]
        fixed_test = src + f"fn test_goal()->bool!{{}}=eq(main(),{answer})\n".encode()
        for order in itertools.permutations(range(len(choices))):
            command = [TOOL, "choose", "-", "--path", address, "--before", slot["before"], "--json"]
            for index in order:
                command.extend(["--candidate", choices[index]])
            response = json.loads(run(*command, data=fixed_test))
            picked = order[response["choice"]]
            require(
                str(picked) == valid[0] and response["verdicts"].count("pass") == 1,
                f"choice depended on order in {key}",
            )
            verify = json.loads(run(TOOL, "test", "-", "--json", data=response["source"].encode()))
            require(
                verify["ok"] and verify["source_id"] == response["result_id"], "candidate replay"
            )
            checks.append(
                {"id": key, "order": order, "choice": response["choice"], "verified": True}
            )
        options = "\n".join(f"{j} = {x}" for j, x in enumerate(choices))
        prompt = (
            f"PePoLa program\n{src.decode()}Rule\n{reference}\n"
            f"Selected slot\n{json.dumps(view, ensure_ascii=False, separators=(',', ':'))}\n"
            f"Goal\n{goal}\nChoose one slot replacement.\n{options}\n"
            "Return only the digit 0, 1 or 2. No other text."
        )
        prompts.append({"id": key, "prompt": prompt})
    return prompts, solutions, checks


def truth_table(expr, names):
    # A purpose-built parser computes a mathematical vector per node, with
    # None representing checked failure. No model-supplied program is run.
    tokens = re.findall(r"[a-z][a-z0-9_]*|[0-9]+|[(),]|[^ \t\r\n]", expr)
    rows = list(itertools.product(range(11), repeat=len(names)))
    fields = {name: [row[i] for row in rows] for i, name in enumerate(names)}
    functions = {
        "add": lambda a, b: a + b,
        "sub": lambda a, b: a - b,
        "mul": lambda a, b: a * b,
        "eq": lambda a, b: a == b,
        "lt": lambda a, b: a < b,
    }
    it = iter(tokens)

    def consume(s):
        require(next(it) == s, "grammar")

    def vector(depth):
        require(depth <= 64, "depth")
        t = next(it)
        if t in fields:
            return fields[t]
        if t.isdecimal() and t.isascii():
            return [int(t)] * len(rows)
        require(t == "if" or t in functions, "unknown form")
        consume("(")
        a = vector(depth + 1)
        consume(",")
        b = vector(depth + 1)
        if t == "if":
            consume(",")
            c = vector(depth + 1)
            values = [None if pred is None else x if pred else y for pred, x, y in zip(a, b, c)]
        else:
            values = [None if x is None or y is None else functions[t](x, y) for x, y in zip(a, b)]
        consume(")")
        return [n if n is not None and 0 <= n <= 2**32 - 1 else None for n in values]

    data = vector(1)
    require(next(it, None) is None, "extra tokens")
    return rows, data


def score(answers, public):
    results = []
    for key, (_, target) in public.items():
        reply = (answers[key] or "").strip(" \t\r\n")
        if key[0] == "R":
            results.append({"task": key, "correct": reply == target})
            continue
        i = int(key[1]) - 1
        names = ARGS[i]
        params = ",".join(n + ":u32" for n in names)
        src = f"fn main({params})->u32!{{}}=0\n".encode()
        typed = False
        if 0 < len(reply) <= 1024 and re.fullmatch("[a-z0-9_(), \\r\\n\\t]+", reply):
            attempt = subprocess.run(
                [TOOL, "preview", "-", "--json", "--path", "[]", "--before", "0", "--expr", reply],
                input=src,
                capture_output=True,
                timeout=5,
            )
            require(attempt.returncode in (0, 1, 2, 4), "compiler failure")
            typed = attempt.returncode == 0
        correct = False
        checked = 0
        if typed:
            try:
                inputs, values = truth_table(reply, names)
                checked = len(inputs)
                correct = all(actual == ORACLES[i](*args) for args, actual in zip(inputs, values))
            except (StopIteration, ValueError):
                pass
        results.append({"task": key, "previewed": typed, "tuples": checked, "correct": correct})
    return {
        "write": sum(r["correct"] for r in results if r["task"].startswith("G")),
        "read": sum(r["correct"] for r in results if r["task"].startswith("R")),
        "typed": sum(r.get("previewed", False) for r in results),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--collect", type=Path, help="optional path to the compiled Apple on-device probe"
    )
    parser.add_argument("--observations", type=Path, default=DATA)
    args = parser.parse_args()
    run(ROOT / "pepola", "--version")
    public, saved = archive()
    prompts, solutions, checks = questions(public)
    prompt_bytes = json.dumps(prompts, ensure_ascii=False, separators=(",", ":")).encode()
    digest = hashlib.sha256(prompt_bytes).hexdigest()
    if args.collect:
        require(not args.observations.exists(), "choose a new observations path")
        result = subprocess.run(
            [args.collect.resolve()],
            input=prompt_bytes,
            capture_output=True,
            timeout=600,
            check=True,
        )
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        require([r["id"] for r in rows] == [q["id"] for q in prompts], "missing probe replies")
        with args.observations.open("x") as out:
            for row, q in zip(rows, prompts):
                out.write(json.dumps({**q, **row}, ensure_ascii=False) + "\n")
    fresh = [json.loads(line) for line in args.observations.read_text().splitlines()]
    recorded = [{"id": row["id"], "prompt": row["prompt"]} for row in fresh]
    recorded_sha = hashlib.sha256(
        json.dumps(recorded, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    changes = [a["id"] for a, b in zip(recorded, prompts, strict=True) if a != b]
    if changes:
        # The raw trial is historical. The corrected rules for set and
        # geometry changed only the help text in these two questions.
        require(
            changes == ["M1", "M6"]
            and not args.collect
            and hashlib.sha256(args.observations.read_bytes()).hexdigest()
            == "40dbf4a4f9d9221ee36fefabeaaef52a6300b93f72c2940d3bfcdcc04edf4944",
            "stale prompt set",
        )
        for old, new in zip(recorded, prompts, strict=True):
            if old["id"] in changes:
                require(
                    old["id"] == new["id"]
                    and old["prompt"].split("Rule\n")[0] == new["prompt"].split("Rule\n")[0]
                    and old["prompt"].split("Selected slot\n")[1]
                    == new["prompt"].split("Selected slot\n")[1],
                    "changed program, slot or answer choices",
                )
    answers = {r["id"]: r.get("reply") for r in fresh}
    local = score(answers, public)
    local["menu"] = [
        {"id": k, "expected": v, "correct": (answers[k] or "").strip(" \t\r\n") == v}
        for k, v in solutions.items()
    ]
    local["menu_passed"] = sum(x["correct"] for x in local["menu"])
    report = {
        **provenance(),
        "observations_sha256": hashlib.sha256(args.observations.read_bytes()).hexdigest(),
        "prompt_sha256": recorded_sha,
        "current_prompt_sha256": digest,
        "changed_rule_text": changes,
        "new_inference": bool(args.collect),
        "unchanged_menu": {
            "count": len(local["menu"]) - len(changes),
            "passed": sum(x["correct"] for x in local["menu"] if x["id"] not in changes),
        },
        "archived": {k: score(v, public) for k, v in saved.items()},
        "on_device": local,
        "test_guided_order_checks": checks,
        "inference_errors": sum("error" in row for row in fresh),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
