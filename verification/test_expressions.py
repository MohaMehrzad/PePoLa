"""Public ledger counts must distinguish an explicit keep from an unchanged expression."""

import json
import unittest

import expressions


class ExpressionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(expressions.LEDGER.read_bytes())

    def test_paired_outcomes_and_costs(self):
        report = expressions.summarize(self.data)
        for model in report["paired"]:
            self.assertEqual(model["net"], len(model["wins"]) - len(model["losses"]))
            for arm in ("named", "bare"):
                totals = model[arm]
                self.assertEqual(sum(totals["answers"].values()), 16)
                self.assertEqual(totals["per_repair"] is None, totals["repairs"] == 0)
        self.assertFalse(report["advance_to_confirmation"])

    def test_correct_original_needs_explicit_keep(self):
        report = expressions.summarize(self.data)
        small = report["paired"][1]["bare"]
        self.assertEqual((small["correct"], small["kept"], small["repairs"]), (3, 3, 0))
        self.assertEqual(small["healthy_rewrites"], 1)
        large = report["paired"][3]["bare"]
        self.assertEqual((large["correct"], large["kept"], large["repairs"]), (4, 0, 4))
        self.assertEqual(large["healthy_rewrites"], 3)

    def test_modified_ledger(self):
        self.data["records"][0]["ok"] = True
        with self.assertRaisesRegex(ValueError, "changed report"):
            expressions.summarize(self.data)


if __name__ == "__main__":
    unittest.main()
