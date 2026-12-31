"""Check the full u32 score contract using disposable modules and the current compiler."""

import itertools
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cap
import edits

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL)).resolve()
MAX = edits.U32
FULL = "if(lt(n,100),n,100)"


class CapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="PePoLa cap ")
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "score.pep"

    def write(self, body, signature="main(n:u32)->u32"):
        self.file.write_bytes(f"module score\nfn {signature}!{{}}={body}\n".encode("ascii"))

    def check(self, limit=100, **settings):
        before = self.file.read_bytes()
        result = cap.verify(self.file, limit, TOOL, **settings)
        self.assertEqual(self.file.read_bytes(), before)
        if "intervals" in result:
            rows = result["intervals"]
            self.assertEqual(rows[0]["from"], 0)
            self.assertEqual(rows[-1]["through"], MAX)
            for a, b in itertools.pairwise(rows):
                self.assertEqual(a["through"] + 1, b["from"])
            self.assertEqual(sum(r["through"] - r["from"] + 1 for r in rows), MAX + 1)
        return result

    def test_guide_and_shortcut_on_native_targets(self):
        program = (
            (ROOT / "README.md")
            .read_text(encoding="utf-8")
            .split("```pepola\n", 1)[1]
            .split("```", 1)[0]
        )
        self.file.write_bytes(program.encode("ascii"))
        result = self.check(native=True)
        self.assertEqual(result["status"], "proved_within_scope", result)
        self.assertEqual(result["inputs_executed"], 5)
        self.assertEqual(set(result["native_samples"]), {"0", "2"})
        self.assertEqual([i["through"] for i in result["intervals"]], [99, 100, MAX])
        self.file.write_bytes(
            program.replace(
                "if(lt(points,100),points,100)", "if(eq(points,101),100,points)"
            ).encode("ascii")
        )
        tests = subprocess.run(
            [TOOL, "test", self.file, "--json"], capture_output=True, check=True, timeout=20
        )
        self.assertEqual(len(json.loads(tests.stdout)["tests"]), 3)
        result = self.check(native=True)
        self.assertEqual(result["status"], "counterexample", result)
        self.assertEqual(result["counterexample"], {"input": 102, "actual": 102, "expected": 100})

    def test_extremes_and_constant(self):
        for expr, k, ok in [
            ("0", 0, True),
            ("n", MAX, True),
            ("0", 100, False),
            ("n", MAX - 1, False),
            ("if(lt(0,n),0,n)", 0, True),
            ("if(eq(n,4294967295),1,n)", MAX, False),
        ]:
            with self.subTest(expr=expr, limit=k):
                self.write(expr)
                result = self.check(k)
                if ok:
                    self.assertEqual(result["status"], "proved_within_scope", result)
                else:
                    self.assertEqual(result["status"], "counterexample", result)
                    self.assertEqual(result["counterexample"]["input"], MAX if expr != "0" else 1)

    def test_hidden_single_point_and_budget(self):
        self.write("if(eq(n,3000000001),99," + FULL + ")")
        case = self.check(fuel=9)
        self.assertEqual(
            case["counterexample"], {"input": 3000000001, "expected": 100, "actual": 99}
        )
        self.assertEqual(self.check(fuel=8)["status"], "inconclusive")
        self.write("if(lt(100,n),100,if(eq(n,n),n,9))")
        case = self.check(fuel=9)
        self.assertEqual(case["status"], "proved_within_scope")
        self.assertEqual({x["steps"] for x in case["intervals"]}, {5, 9})
        self.assertEqual(self.check(fuel=0)["status"], "inconclusive")

    def test_partition_includes_output_constants(self):
        for k in [0, 1, 6, 11, MAX]:
            result = cap.regions({0, 3, 4, 8, MAX - 1, MAX}, k)
            for left, right in result:
                for c in (0, 3, 4, 8, MAX - 1, MAX, k):
                    self.assertTrue(c < left or c > right or c == left == right)
        self.assertEqual(len(cap.regions(set(range(127)), 0)), 128)
        with self.assertRaises(edits.Unresolved):
            cap.regions(set(range(128)), 0)

    def test_generated_decision_trees(self):
        rng = random.Random(741)
        # Construct actual programs, derive expected case values without using the verifier.
        for n in range(12):
            k = rng.randrange(1, 8)
            expr = f"if(lt({k},n),{k},n)"
            changes = {}
            for _ in range(3):
                x, y = rng.randrange(12), rng.randrange(12)
                expr = f"if(eq({x},n),{y},{expr})"
                changes[x] = y
            self.write(expr)
            result = self.check(k)
            failures = [i for i in range(12) if changes.get(i, min(i, k)) != min(i, k)]
            with self.subTest(index=n):
                if failures:
                    self.assertEqual(result["counterexample"]["input"], min(failures))
                else:
                    self.assertEqual(result["status"], "proved_within_scope")
                for item in result["intervals"]:
                    for i in range(item["from"], min(item["through"] + 1, 12)):
                        want = changes.get(i, min(i, k))
                        self.assertEqual(i if item["leaf"] == "n" else int(item["leaf"]), want)

    def test_unreachable_and_unsupported_operations(self):
        for expr in (
            "add(n,0)",
            "if(eq(n,n),n,div(1,0))",
            "if(lt(add(n,0),100),n,100)",
            "if(eq(n,0),0,other())",
            "if(eq(n,n),n,let(x,100,x))",
        ):
            with self.subTest(expr=expr):
                self.write(expr)
                with self.file.open("ab") as file:
                    file.write(b"fn other()->u32!{}=0\n")
                self.assertEqual(self.check()["status"], "inconclusive")
        self.write("n", "main(n:u32,z:u32)->u32")
        self.assertEqual(self.check()["status"], "inconclusive")
        self.write("lt(n,99)", "main(n:u32)->bool")
        self.assertEqual(self.check()["status"], "inconclusive")
        self.write("1", "main()->u32")
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_extra_missing_duplicate_and_disguised_nodes(self):
        atom = {"path": [], "head": "n", "type": "u32"}
        for nodes, body in [
            ([atom], "n()"),
            ([atom, atom], "n"),
            ([atom, dict(atom, path=[0])], "n"),
            ([], "n"),
            ([dict(atom, type="u8")], "n"),
        ]:
            with self.assertRaises(edits.Unresolved):
                cap.selectors({"signature": "fn main(n:u32)->u32!{}", "nodes": nodes}, body)

    def test_imports_and_invalid_input(self):
        self.file.write_bytes(b"module score\nuse logic\nfn main(n:u32)->u32!{}=n\n")
        (self.file.parent / "logic.pep").write_bytes(b"module logic\nfn zero()->u32!{}=0\n")
        self.assertEqual(self.check(MAX)["status"], "inconclusive")
        self.file.write_bytes(b"")
        self.assertEqual(self.check()["status"], "inconclusive")
        self.write(FULL)
        for wrong in (True, -1, 2**32, 1.5, "99"):
            self.assertEqual(self.check(wrong)["status"], "inconclusive")
            self.assertEqual(self.check(fuel=wrong)["status"], "inconclusive")
        self.file.unlink()
        self.assertEqual(cap.verify(self.file, 100, TOOL)["status"], "inconclusive")

    def test_timeout_stale_and_mismatched_execution(self):
        self.write(FULL)
        with patch.object(edits, "TIMEOUT", 0):
            self.assertEqual(self.check()["status"], "inconclusive")
        raw = edits.Tool.call

        self.assertEqual(self.check(native="false")["status"], "inconclusive")

        def wrong_entry(tool, folder, *args, **kw):
            row = raw(tool, folder, *args, **kw)
            if args and args[0] == "run":
                row["symbol"] = "unrelated"
            return row

        with patch.object(edits.Tool, "call", wrong_entry):
            self.assertEqual(self.check()["status"], "inconclusive")

        def disagree(tool, folder, *args, **kw):
            row = raw(tool, folder, *args, **kw)
            if kw.get("binary"):
                row["steps"] += 1
            return row

        with patch.object(edits.Tool, "call", disagree):
            outcome = self.check(native=True)
            self.assertEqual(outcome["status"], "inconclusive")
            self.assertIn("disagreed", outcome["reason"])

        def change(tool, folder, *args, **kw):
            row = raw(tool, folder, *args, **kw)
            if args[0] == "run":
                self.write("0")
            return row

        with patch.object(edits.Tool, "call", change):
            changed = cap.verify(self.file, 100, TOOL)
            self.assertEqual(changed, {"status": "inconclusive", "reason": "input changed"})

    def test_invalid_cli_bounds_are_machine_readable(self):
        self.write(FULL)
        for flag, value in (
            ("--limit", "ten"),
            ("--fuel", "3.2"),
            ("--limit", "9" * 5000),
            ("--limit", "0100"),
        ):
            args = ["--limit", "100"] if flag == "--fuel" else []
            proc = subprocess.run(
                [sys.executable, "-B", cap.__file__, self.file, *args, flag, value, "--tool", TOOL],
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 3)
            self.assertEqual(json.loads(proc.stdout)["status"], "inconclusive")
            self.assertEqual(proc.stderr, b"")

    def test_cli(self):
        for expr, status, code in (
            (FULL, "proved_within_scope", 0),
            ("0", "counterexample", 1),
            ("add(1,n)", "inconclusive", 3),
        ):
            self.write(expr)
            run = subprocess.run(
                [sys.executable, "-B", cap.__file__, self.file, "--limit", "100", "--tool", TOOL],
                capture_output=True,
                check=False,
                timeout=30,
            )
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(json.loads(run.stdout)["status"], status)


if __name__ == "__main__":
    unittest.main()
