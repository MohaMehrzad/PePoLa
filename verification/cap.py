"""Check main(n) = min(n, limit) over all u32 inputs in a small, typed PePoLa subset.

One named module, one u32 parameter, no imports. Only parameter or literal leaves and
if branches guarded by lt/eq on such atoms. No source or grammar changes.
"""

import itertools
import re
import sys

if __package__:
    from . import contracts, edits
else:
    import contracts
    import edits

ensure = contracts.ensure
MAX_INTERVALS = 128


def selectors(tree, body):
    """Check every typed node and reconstruct the complete canonical expression."""
    sig = re.fullmatch(r"fn main\((" + edits.IDENT + r"):u32\)->u32!\{\}", tree["signature"])
    ensure(sig, "need main with exactly one u32 argument and a u32 result")
    parameter = sig[1]
    ensure(
        isinstance(tree["nodes"], list)
        and all(
            isinstance(n, dict)
            and isinstance(n.get("path"), list)
            and len(n["path"]) < 64
            and all(edits.uint(x, 65535) for x in n["path"])
            for n in tree["nodes"]
        ),
        "invalid expression path",
    )
    typed = {tuple(n["path"]): n for n in tree["nodes"]}
    ensure(len(typed) == len(tree["nodes"]), "duplicate expression path")
    literals = set()

    def render(path, kind, atom=False):
        node = typed.get(path)
        ensure(node and node["type"] == kind, "wrong type or missing expression")
        head = node["head"]
        if kind == "bool":
            ensure(head in ("lt", "eq"), "only lt and eq tests are supported")
            children = [render(path + (i,), "u32", True) for i in range(2)]
        elif head == "if" and not atom:
            children = [render(path + (i,), "bool" if i == 0 else "u32") for i in range(3)]
        else:
            if head != parameter:
                ensure(
                    re.fullmatch(r"0|[1-9][0-9]{0,9}", head) and int(head) <= edits.U32,
                    "only the argument and u32 literals are allowed as atoms",
                )
                literals.add(int(head))
            children = []
        del typed[path]
        return head + "(" + ",".join(children) + ")" if children else head

    ensure(render((), "u32") == body and not typed, "tree and canonical body disagree")
    return parameter, literals, {tuple(n["path"]): n["head"] for n in tree["nodes"]}


def regions(literals, limit):
    """Each constant forms a singleton. No relation can change within a remaining gap."""
    cuts = {0, edits.U32 + 1}
    for c in literals | {limit}:
        cuts.update((c, c + 1))
    ensure(len(cuts) - 1 <= MAX_INTERVALS, "too many comparison regions")
    return [(lo, end - 1) for lo, end in itertools.pairwise(sorted(cuts))]


def selected(heads, parameter, value):
    """Return the chosen leaf and number of entered expressions for this entire region."""
    path = ()
    steps = 1
    while heads[path] == "if":
        predicate = path + (0,)
        left, right = (heads[predicate + (i,)] for i in range(2))
        a = value if left == parameter else int(left)
        b = value if right == parameter else int(right)
        accept = a < b if heads[predicate] == "lt" else a == b
        path += (1 if accept else 2,)
        # The if node, comparison and its two atoms precede the chosen subtree.
        steps += 4
    return heads[path], steps


def prove(directory, name, tool, limit, fuel, native):
    ensure(edits.uint(limit), "limit must be a u32")
    tree, root, observe = contracts.main_entry(directory, name, tool)
    revision = root["source_id"]
    variable, constants, heads = selectors(tree, root["before"])
    ensure(
        root["path"] == []
        and root["type"] == "u32"
        and root["inputs"] == {variable: "u32"}
        and root["embedded"] is False
        and root["module_source_id"] == tree["module_source_id"],
        "inconsistent root slot",
    )
    plan = []
    for lo, hi in regions(constants, limit):
        leaf, steps = selected(heads, variable, lo)
        ensure(steps <= fuel, f"need {steps} fuel at input {lo}")
        plan.append((lo, hi, leaf, steps))

    builds = contracts.executables(directory, name, observe, native)
    result = {
        "status": "proved_within_scope",
        "domain": [0, edits.U32],
        "claim": "main(n) = min(n, limit)",
        "limit": limit,
        "fuel": fuel,
        "method": "constant order on each interval, identity or literal result",
        "scope": f"PePoLa {edits.VERSION} source semantics for main only",
        "source_id": revision,
        "expression": root["before"],
        "parameter": variable,
        "intervals": [],
        "native_samples": {opt: edits.digest(exe.read_bytes()) for opt, exe in builds.items()},
        "inputs_executed": 0,
    }
    # Both the selected leaf and the contract restrict to an identity or a constant.
    # Equality at both ends therefore suffices even if the interval is very large.
    for lo, hi, leaf, steps in plan:
        endpoints = []
        for n in [lo] if lo == hi else [lo, hi]:
            actual = n if leaf == variable else int(leaf)
            expected = min(n, limit)
            contracts.compare(observe, builds, name, fuel, [n], "u32", str(actual), steps)
            result["inputs_executed"] += 1
            endpoints.append(actual)
            if actual != expected:
                result.update(status="counterexample")
                result.setdefault(
                    "counterexample", {"input": n, "expected": expected, "actual": actual}
                )
        result["intervals"].append(
            {"from": lo, "through": hi, "leaf": leaf, "steps": steps, "outputs": endpoints}
        )
    return result


def verify(source, limit, compiler=edits.TOOL, *, native=False, fuel=edits.DEFAULT_FUEL):
    return contracts.staged(source, prove, limit, compiler, native=native, fuel=fuel)


def main():
    return contracts.cli(__doc__, verify, "--limit", type=contracts.bound)


if __name__ == "__main__":
    sys.exit(main())
