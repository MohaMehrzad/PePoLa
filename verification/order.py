"""Verify one named ordering relation for every pair of u32 inputs.

The required relation compares the first declared parameter to the second.
The source is read-only. This checker covers the typed main function, never
an enclosing project, the correctness of its requirements, or all machine code.
"""

from itertools import pairwise, product
import operator
import re
import sys

if __package__:
    from . import contracts, edits
else:
    import contracts
    import edits

ensure = contracts.ensure
MAX_REGIONS = 128
RELATIONS = {
    "less": (operator.lt, "lt({a},{b})", 3),
    "at-most": (operator.le, "if(lt({b},{a}),false,true)", 5),
    "equal": (operator.eq, "eq({a},{b})", 3),
    "different": (operator.ne, "if(eq({a},{b}),false,true)", 5),
    "greater": (operator.gt, "lt({b},{a})", 3),
    "at-least": (operator.ge, "if(lt({a},{b}),false,true)", 5),
}


def comparison_guide(first, second):
    """Spell the six cases with bound parameters, without choosing a rule."""
    labels = {
        "less": "less than",
        "at-most": "less than or equal to",
        "equal": "equal to",
        "different": "different from",
        "greater": "greater than",
        "at-least": "greater than or equal to",
    }
    return "\n".join(
        f"{first} {labels[key]} {second} -> {pattern.format(a=first, b=second)}"
        for key, (_, pattern, _) in RELATIONS.items()
    )


def expression(tree, root):
    """Account for every node, including both arms of every conditional."""
    param = f"({edits.IDENT}):u32"
    signature = re.fullmatch(rf"fn main\({param},{param}\)->bool!\{{\}}", tree["signature"])
    ensure(signature, "expected two u32 parameters and a Boolean result")
    names = signature.groups()
    ensure(
        names[0] != names[1]
        and root["type"] == "bool"
        and list(root["inputs"].items()) == [(name, "u32") for name in names],
        "parameter order or type differs from main",
    )
    nodes = {}
    ensure(type(tree["nodes"]) is list, "missing typed nodes")
    for node in tree["nodes"]:
        ensure(type(node) is dict and type(node.get("path")) is list, "invalid node")
        path = tuple(node["path"])
        ensure(
            len(path) < 64 and all(edits.uint(i, 2) for i in path) and path not in nodes,
            "unexpected or duplicate path",
        )
        nodes[path] = node
    literals = set()

    def parse(path, kind):
        row = nodes.pop(path, None)
        ensure(row and row["type"] == kind, "incomplete or inconsistent typed expression")
        head = row["head"]
        if kind == "u32":
            if head not in names:
                ensure(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", head) and int(head) <= edits.U32,
                    "order operands must be u32 parameters or literals",
                )
                literals.add(int(head))
            children = ()
        elif kind == "bool" and head in ("false", "true"):
            children = ()
        elif kind == "bool" and head == "if":
            children = ("bool", "bool", "bool")
        elif kind == "bool" and head in ("lt", "eq"):
            operand = nodes.get(path + (0,), {}).get("type")
            ensure(
                operand == "u32" or (head == "eq" and operand == "bool"),
                "unsupported comparison",
            )
            children = (operand, operand)
        else:
            raise edits.Unresolved("expected lt, eq, if or a Boolean literal")
        return head, tuple(parse(path + (i,), t) for i, t in enumerate(children))

    def render(pair):
        head, children = pair
        return head + ("(" + ",".join(map(render, children)) + ")" if children else "")

    expr = parse((), "bool")
    ensure(not nodes and render(expr) == root["before"], "tree and canonical body disagree")
    return names, literals, expr


def evaluate(expr, bindings):
    """One unit per entered node. Only the selected arm spends fuel."""
    head, children = expr
    if not children:
        if head in bindings:
            return bindings[head], 1
        if head in ("true", "false"):
            return head == "true", 1
        return int(head), 1
    a, left = evaluate(children[0], bindings)
    if head == "if":
        result, right = evaluate(children[1 if a else 2], bindings)
    else:
        b, right = evaluate(children[1], bindings)
        result = a < b if head == "lt" else a == b
    return result, 1 + left + right


def regions(literals, maximum=edits.U32):
    """Partition at every literal and split each diagonal square by operand order."""
    cuts = {0, maximum + 1}
    for n in literals:
        ensure(edits.uint(n, maximum), "literal outside domain")
        cuts.update((n, n + 1))
    points = sorted(cuts)
    ranges = [(a, b - 1) for a, b in pairwise(points)]
    count = len(ranges) ** 2 + 2 * sum(a < b for a, b in ranges)
    ensure(count <= MAX_REGIONS, "too many order regions")
    for x, y in product(ranges, repeat=2):
        lo, hi = x
        width = hi - lo + 1
        if x != y:
            relation = "less" if hi < y[0] else "greater"
            yield x, y, relation, width * (y[1] - y[0] + 1), sorted(set(product(x, y)))
            continue
        yield x, y, "equal", width, sorted({(lo, lo), (hi, hi)})
        if lo < hi:
            pairs = width * (width - 1) // 2
            vertices = {(lo, lo + 1), (lo, hi), (hi - 1, hi)}
            yield x, y, "less", pairs, sorted(vertices)
            yield x, y, "greater", pairs, sorted((b, a) for a, b in vertices)


def prove(directory, name, tool, relation, fuel, native):
    ensure(type(relation) is str and relation in RELATIONS, "unknown required relation")
    required, pattern, reference_steps = RELATIONS[relation]
    tree, root, observe = contracts.main_entry(directory, name, tool)
    names, literals, expr = expression(tree, root)
    plan = []
    for x, y, order, count, points in regions(literals):
        first = points[0]
        actual, steps = evaluate(expr, dict(zip(names, first, strict=True)))
        ensure(steps <= fuel, f"need {steps} fuel at input {first}")
        plan.append((x, y, order, count, points, actual, steps, required(*first)))
    ensure(sum(row[3] for row in plan) == 2**64, "incomplete partition")
    builds = contracts.executables(directory, name, observe, native)
    result = {
        "status": "proved_within_scope",
        "scope": f"PePoLa {edits.VERSION} source semantics for main only",
        "source_id": root["source_id"],
        "parameters": list(names),
        "relation": relation,
        "expression": root["before"],
        "reference_expression": pattern.format(a=names[0], b=names[1]),
        "reference_steps": reference_steps,
        "reference_fits_fuel": reference_steps <= fuel,
        "fuel": fuel,
        "domain": [[0, edits.U32], [0, edits.U32]],
        "input_pairs_decimal": str(2**64),
        "regions": [],
        "inputs_executed": 0,
        "native_samples": {opt: edits.digest(exe.read_bytes()) for opt, exe in builds.items()},
    }
    for x, y, order, count, points, actual, steps, expected in plan:
        for pair in points:
            ensure(required(*pair) is expected, "requirement varies within region")
            contracts.compare(observe, builds, name, fuel, pair, "bool", str(actual).lower(), steps)
            result["inputs_executed"] += 1
        if actual is not expected:
            result["status"] = "counterexample"
            result.setdefault(
                "counterexample",
                {
                    "args": list(map(str, points[0])),
                    "expected": str(expected).lower(),
                    "actual": str(actual).lower(),
                    "steps": steps,
                    "order": order,
                },
            )
        result["regions"].append(
            {
                "first": list(x),
                "second": list(y),
                "order": order,
                "pairs_decimal": str(count),
                "samples": [list(point) for point in points],
                "expected": expected,
                "actual": actual,
                "steps": steps,
            }
        )
    return result


def verify(source, relation, compiler=edits.TOOL, *, native=False, fuel=edits.DEFAULT_FUEL):
    return contracts.staged(source, prove, relation, compiler, native=native, fuel=fuel)


def main():
    return contracts.cli(__doc__, verify, "--relation", help=", ".join(RELATIONS))


if __name__ == "__main__":
    sys.exit(main())
