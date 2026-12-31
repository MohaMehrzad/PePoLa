"""Check order proofs against independent truth tables and disposable programs."""

from collections import Counter
from itertools import combinations, product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import edits
import order

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL)).resolve()
MAX = edits.U32
RULES = {
    "less": ("lt(a,b)", "100"),
    "at-most": ("if(lt(b,a),false,true)", "110"),
    "equal": ("eq(a,b)", "010"),
    "different": ("if(eq(a,b),false,true)", "101"),
    "greater": ("lt(b,a)", "001"),
    "at-least": ("if(lt(a,b),false,true)", "011"),
}


class OrderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="PePoLa order ")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "policy.pep"

    def write(self, expr, signature="a:u32,b:u32"):
        self.path.write_bytes(
            f"module policy\nfn main({signature})->bool!{{}}= {expr}\r\n".encode()
        )

    def verify(self, relation="greater", **settings):
        before = edits.snapshot(self.path.parent)
        result = order.verify(self.path, relation, TOOL, **settings)
        self.assertEqual(edits.snapshot(self.path.parent), before)
        if result["status"] != "inconclusive":
            self.assertEqual(result["input_pairs_decimal"], "18446744073709551616")
            self.assertEqual(sum(int(r["pairs_decimal"]) for r in result["regions"]), 2**64)
            points = [tuple(p) for r in result["regions"] for p in r["samples"]]
            self.assertEqual(len(points), result["inputs_executed"])
            self.assertEqual(len(points), len(set(points)))
        return result

    def test_all_six_manual_rows_in_interpreter_and_both_native_modes(self):
        manual = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
        self.assertEqual(set(order.RELATIONS), set(RULES))
        for relation, (expr, bits) in RULES.items():
            with self.subTest(relation=relation):
                labels = ["true" if v == "1" else "false" for v in bits]
                self.assertIn(" | ".join([f"`{expr}`", *labels]), manual)
                self.write(expr)
                row = self.verify(relation, native=True)
                self.assertEqual(row["status"], "proved_within_scope", row)
                self.assertEqual(row["reference_expression"], expr)
                self.assertIs(row["reference_fits_fuel"], True)
                self.assertEqual({r["steps"] for r in row["regions"]}, {row["reference_steps"]})
                self.assertEqual(set(row["native_samples"]), {"0", "2"})
                self.assertEqual(row["inputs_executed"], 8)
                table = {r["order"]: r["actual"] for r in row["regions"]}
                self.assertEqual(
                    [table[k] for k in ("less", "equal", "greater")], [b == "1" for b in bits]
                )
                self.assertEqual(
                    {r["steps"] for r in row["regions"]}, {5 if expr.startswith("if") else 3}
                )

    def test_regions_partition_every_small_domain_exactly_once(self):
        for last in range(8):
            values = range(last + 1)
            for size in range(last + 2):
                for literals in combinations(values, size):
                    counted = Counter()
                    for x, y, kind, count, samples in order.regions(literals, last):
                        points = {
                            (a, b)
                            for a, b in product(range(x[0], x[1] + 1), range(y[0], y[1] + 1))
                            if ("less" if a < b else "equal" if a == b else "greater") == kind
                        }
                        self.assertEqual(len(points), count)
                        self.assertTrue(samples and set(samples) <= points)
                        for n in literals:
                            for lo, hi in (x, y):
                                self.assertTrue(n < lo or n > hi or n == lo == hi)
                        counted.update(points)
                    self.assertEqual(counted, Counter(product(values, repeat=2)))
        with self.assertRaisesRegex(edits.Unresolved, "too many"):
            list(order.regions({3, 7, 11, 15, 19, 23}))

    def test_one_hidden_pair_and_exact_steps(self):
        self.write("if(eq(a,3000000001),if(eq(b,a),true,lt(b,a)),lt(b,a))")
        row = self.verify(fuel=11, native=True)
        self.assertEqual(row["status"], "counterexample", row)
        self.assertEqual(
            row["counterexample"],
            {
                "args": ["3000000001", "3000000001"],
                "order": "equal",
                "expected": "false",
                "actual": "true",
                "steps": 9,
            },
        )
        self.assertEqual(
            sum(int(r["pairs_decimal"]) for r in row["regions"] if r["actual"] != r["expected"]), 1
        )
        self.assertEqual(self.verify(fuel=10)["status"], "inconclusive")

    def test_declared_order_is_used_even_when_identifiers_sort_differently(self):
        self.write("lt(low,zero)", "zero:u32,low:u32")
        row = self.verify(fuel=3)
        self.assertEqual(row["status"], "proved_within_scope", row)
        self.assertEqual(row["parameters"], ["zero", "low"])
        self.assertEqual(row["reference_expression"], "lt(low,zero)")
        wrong = self.verify("less")
        self.assertEqual(wrong["status"], "counterexample", wrong)
        self.assertEqual(wrong["counterexample"]["order"], "less")
        self.assertEqual(wrong["reference_expression"], "lt(zero,low)")

    def test_lazy_work_and_boolean_equality(self):
        self.write("if(lt(b,a),true,if(eq(a,b),false,false))")
        row = self.verify(fuel=9)
        self.assertEqual(row["status"], "proved_within_scope", row)
        self.assertEqual(
            {x["order"]: x["steps"] for x in row["regions"]}, {"less": 9, "equal": 9, "greater": 5}
        )
        self.assertEqual(self.verify(fuel=8)["status"], "inconclusive")
        self.write("eq(lt(a,b),false)")
        self.assertEqual(self.verify("at-least", fuel=5)["status"], "proved_within_scope")
        self.assertEqual(self.verify()["counterexample"]["order"], "equal")

    def test_extreme_literals_and_wrong_constant(self):
        self.write("if(eq(a,0),false,if(eq(b,4294967295),false,lt(b,a)))")
        row = self.verify()
        self.assertEqual(row["status"], "proved_within_scope", row)
        self.assertTrue(any(r["second"] == [MAX, MAX] for r in row["regions"]))
        self.write("false")
        result = self.verify(fuel=1)
        self.assertEqual(result["counterexample"]["args"], ["1", "0"])
        self.assertEqual(result["reference_steps"], 3)
        self.assertIs(result["reference_fits_fuel"], False)
        self.assertIs(self.verify(fuel=3)["reference_fits_fuel"], True)
        self.assertIs(self.verify("at-least", fuel=4)["reference_fits_fuel"], False)
        self.assertEqual(self.verify(fuel=0)["status"], "inconclusive")

    def test_out_of_scope_even_in_an_unused_arm(self):
        for expr in (
            "if(true,lt(b,a),lt(div(1,0),b))",
            "lt(add(a,0),b)",
            "eq(if(true,a,b),b)",
            "let(c,a,lt(b,c))",
            "other()",
            "if(eq(a,b),false,other())",
        ):
            with self.subTest(expr=expr):
                self.write(expr)
                with self.path.open("ab") as f:
                    f.write(b"fn other()->bool!{}=true\n")
                self.assertEqual(self.verify()["status"], "inconclusive")
        self.write("true", "a:u32")
        self.assertEqual(self.verify()["status"], "inconclusive")
        self.write("true", "a:i32,b:i32")
        self.assertEqual(self.verify()["status"], "inconclusive")
        self.write("lt(b,a)")
        self.path.write_bytes(self.path.read_bytes().replace(b"fn main", b"use geometry\nfn main"))
        self.assertEqual(self.verify()["status"], "inconclusive")

    def test_invalid_bounds_and_malformed_observations_are_inconclusive(self):
        self.write("lt(b,a)")
        for args in ({"relation": "guess"}, {"fuel": False}, {"fuel": MAX + 1}, {"native": 1}):
            self.assertEqual(self.verify(**args)["status"], "inconclusive")
        original = edits.Tool.call
        for fault in (
            "duplicate",
            "missing",
            "stale",
            "disguised",
            "wrong_entry",
            "cost",
            "value",
            "revision",
        ):

            def corrupt(tool, folder, *args, fault=fault, **kwargs):
                row = original(tool, folder, *args, **kwargs)
                if args[0] == "inspect" and "nodes" in row:
                    if fault == "duplicate":
                        row["nodes"].append(row["nodes"][1])
                    if fault == "missing":
                        row["nodes"].pop()
                    if fault == "disguised":
                        row["nodes"][1]["path"] = [False]
                if args[0] == "inspect" and "before" in row and fault == "stale":
                    row["source_span"] = [0, 1]
                if args[0] == "run":
                    if fault == "wrong_entry":
                        row["symbol"] = "other"
                    if fault == "cost":
                        row["steps"] += 1
                    if fault == "value":
                        row["value"] = "0"
                    if fault == "revision":
                        row["source_id"] = "k-0-0000000000000000"
                return row

            with self.subTest(fault=fault), patch.object(edits.Tool, "call", corrupt):
                self.assertEqual(self.verify()["status"], "inconclusive")

    def test_equality_can_be_the_only_long_path(self):
        self.write("if(eq(z,a),eq(lt(z,a),false),lt(a,z))", "z:u32,a:u32")
        result = self.verify("at-least", fuel=9)
        self.assertEqual(result["status"], "proved_within_scope", result)
        self.assertEqual(
            {x["order"]: x["steps"] for x in result["regions"]},
            {"less": 7, "equal": 9, "greater": 7},
        )
        self.assertEqual(self.verify("at-least", fuel=8)["status"], "inconclusive")

    def test_repeated_or_abbreviated_claims_never_earn_a_proof(self):
        self.write("lt(b,a)")
        for options in (
            ["--relation", "less", "--relation=greater"],
            ["--relation", "greater", "--fuel", "03"],
            ["--relation", "greater", "--fuel", "2", "--fuel", "3"],
            ["--relation", "greater", "--tool", TOOL, "--tool", TOOL],
            ["--relation", "greater", "--native", "--native"],
            ["--rel", "greater"],
        ):
            with self.subTest(args=options):
                proc = subprocess.run(
                    [sys.executable, "-B", order.__file__, self.path, *options],
                    capture_output=True,
                    timeout=20,
                )
                self.assertEqual((proc.returncode, proc.stderr), (3, b""))
                self.assertEqual(json.loads(proc.stdout)["status"], "inconclusive")

    def test_json_cli(self):
        self.write("lt(b,a)")
        for relation, code in (("greater", 0), ("at-least", 1), ("unknown", 3)):
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    order.__file__,
                    self.path,
                    "--tool",
                    TOOL,
                    "--relation",
                    relation,
                ],
                capture_output=True,
                timeout=20,
            )
            self.assertEqual((proc.returncode, proc.stderr), (code, b""))
            self.assertEqual(order.contracts.EXIT[json.loads(proc.stdout)["status"]], code)


if __name__ == "__main__":
    unittest.main()
