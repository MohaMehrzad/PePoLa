"""The Boolean recount separates a valid answer, a passing test and a correct decision."""

import json
import unittest

import replies


class ReplyLedgerTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(replies.LEDGER.read_bytes())

    def test_catalogue_and_controls(self):
        table = replies.catalogue()
        self.assertEqual((len(table), len(set(table.values()))), (155, 35))
        self.assertEqual(table["eq(p,q)"], "11000011")
        self.assertEqual(table["if(p,q,r)"], "01010011")
        control = replies.summarize(self.data)["controls"]
        self.assertEqual((control["tests"]["correct"], control["tests"]["repairs"]), (4, 0))
        self.assertEqual((control["complete"]["correct"], control["complete"]["repairs"]), (16, 12))

    def test_well_formed_wrong_replies(self):
        report = replies.summarize(self.data)
        weakest, small, middle, largest = report["paired"]
        self.assertEqual(weakest["free"]["answers"], {"malformed": 16})
        self.assertEqual(weakest["masked"]["wrong_expressions"], 9)
        self.assertEqual(weakest["masked"]["equivalent_healthy"], 3)
        self.assertEqual(weakest["masked"]["correct"], 0)
        self.assertIsNone(weakest["masked"]["per_decision"])
        self.assertEqual((small["masked"]["kept"], small["masked"]["wrong_keeps"]), (2, 7))
        self.assertEqual(middle["masked"]["answers"], {"abstained": 16})
        self.assertEqual(largest["wins"], ["banner", "motor"])
        self.assertEqual(largest["malformed_to_correct"], 2)
        self.assertFalse(report["advance_to_confirmation"])

    def test_totals_and_pairing(self):
        rows = replies.summarize(self.data)["paired"]
        for arm, total, wrong in (("free", 8, 7), ("masked", 10, 20)):
            self.assertEqual(sum(r[arm]["correct"] for r in rows), total)
            self.assertEqual(sum(r[arm]["wrong_expressions"] for r in rows), wrong)
            for row in rows:
                self.assertEqual(sum(row[arm]["answers"].values()), 16)
                self.assertEqual(row["net"], len(row["wins"]) - len(row["losses"]))

    def test_control_rejects_changed_selection(self):
        self.data["catalogue"]["tasks"]["panels"]["complete"]["picked"] = "KEEP"
        with self.assertRaisesRegex(ValueError, "panels"):
            replies.controls(self.data["tasks"], self.data["catalogue"])

    def test_digest_binds_token_cost(self):
        self.data["records"][0]["input"] += 1
        with self.assertRaisesRegex(ValueError, "changed report"):
            replies.summarize(self.data)


if __name__ == "__main__":
    unittest.main()
