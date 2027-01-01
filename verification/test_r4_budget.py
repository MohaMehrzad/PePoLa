"""Stage 0 budget accounting and replay controls."""

import json
import os
from pathlib import Path
import tempfile
import unittest

if __package__:
    from . import r4_budget as budget
else:
    import r4_budget as budget


class BudgetTests(unittest.TestCase):
    def test_budget_boundaries(self):
        self.assertEqual(budget.charge(0, 0), "charge(verdict(exhausted),0,none,none,0)")
        self.assertEqual(budget.charge(0, 3), "charge(verdict(done),3,none,some(0),0)")
        self.assertEqual(budget.charge(999997, 999999), "charge(verdict(exhausted),999999,some(4),none,1)")
        self.assertEqual(budget.charge(999997, 1000000), "charge(verdict(done),1000000,none,some(0),1)")
        self.assertEqual(budget.charge(4294967292, 4294967295),
                         "charge(verdict(done),4294967295,none,some(0),256)")
        self.assertEqual(budget.charge(4294967295, 4294967295),
                         "charge(verdict(exhausted),4294967295,some(4),none,256)")

    def test_out_of_order_resource_activity(self):
        fake = json.dumps({"source_id": "sample", "v": 1, "event": "buf_alloc", "id": 1, "bytes": 8})
        with self.assertRaises(budget.r3.VerificationError):
            budget.resource_trace(fake, "sample", 8, ["buf_alloc"])
        with self.assertRaises(budget.r3.VerificationError):
            budget.outer_trace("compiler-start\nuser-start\ncompiler-resume\n", "sample")

    def test_wrong_pin_is_rejected_before_execution(self):
        with self.assertRaises(budget.r3.VerificationError):
            budget.compiler_pin("0" * 64)

    def test_live_and_replay_controls(self):
        configured = os.environ.get("PEPOLA_R4_COMPILER") or os.environ.get("PEPOLA_R3_COMPILER")
        compiler = Path(configured) if configured else budget.r3.DEFAULT_FROZEN_B
        if not configured and not compiler.is_file():
            self.skipTest("set PEPOLA_R4_COMPILER to the R1 kit for a fresh run")
        with tempfile.TemporaryDirectory() as tmp:
            evidence = Path(tmp) / "run"
            result = budget.verify(evidence, compiler)
            self.assertEqual(result["parity_cases"], 49)
            self.assertEqual(result["launches"], 189)
            self.assertEqual(result["trials"]["user/1048576"]["peak_bytes"], 1048576)
            self.assertEqual(result["trials"]["user/1048576"]["routes"], 4)
            self.assertGreater(result["trials"]["resume/finished"]["steps"], 0)
            self.assertEqual(result["trials"]["max-candidates/16"]["peak_bytes"], 4096)
            self.assertIn("comparisons(15,1,none", result["trials"]["max-candidates/0"]["expected"])
            self.assertEqual(budget.verify(evidence), result)
            with self.assertRaises(FileExistsError):
                budget.verify(evidence, compiler)
            log = evidence / "runs.jsonl"
            original = log.read_bytes()
            rows = [json.loads(line) for line in original.splitlines()]
            copied = list(rows)
            copied[-1] = rows[-2]
            altered = [*rows[:-1], dict(rows[-1], exit=99)]
            substituted = [*rows[:-1], dict(rows[-1], stdout=rows[-2]["stdout"])]
            for changed in (copied, altered, substituted, rows[:-1], rows + [rows[-1]]):
                log.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in changed))
                with self.assertRaises(budget.r3.VerificationError):
                    budget.verify(evidence)
            log.write_bytes(original)
            self.assertEqual(budget.verify(evidence), result)


if __name__ == "__main__":
    unittest.main()
