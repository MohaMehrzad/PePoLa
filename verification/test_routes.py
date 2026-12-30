"""Regression checks for the published, paired route ledger."""

import json
import unittest

import routes


class RouteLedgerTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(routes.LEDGER.read_bytes(), object_pairs_hook=routes.unique)
        self.rows = self.data["records"]

    def test_all_assignments_contribute_once(self):
        report = routes.summarize(self.data)
        self.assertEqual(report["public_menu_host"], 11)
        self.assertEqual(report["public_menu_ties"], 2)
        for pair in report["paired"]:
            changes = pair["changes"]["revise"]
            self.assertEqual(len(changes["wins"]) - len(changes["losses"]), pair["net"])
            for side in ("with", "without"):
                arm = pair[side]
                self.assertEqual(sum(arm["final_answers"].values()), 16)
                self.assertEqual(arm["correct"], arm["fixes"] + arm["kept"])
                self.assertEqual(arm["per_fix"] is None, arm["fixes"] == 0)
                self.assertLessEqual(arm["joint_fixes"], arm["fixes"])
                self.assertEqual(arm["trace_calls"] > 0, side == "with")

    def test_missing_session(self):
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            routes.summarize(self.data)

    def test_same_arm_twice(self):
        self.rows[16].update({k: v for k, v in self.rows[0].items() if k != "id"})
        with self.assertRaisesRegex(ValueError, "repeated"):
            routes.summarize(self.data)

    def test_correct_keep_requires_a_healthy_program(self):
        row = next(r for r in self.rows if self.data["tasks"][r["task"]]["fault"])
        row["outcomes"]["revise"] = True
        row["final"] = {"kind": "keep", "ok": True}
        row["invalid"] = [q for q in row["invalid"] if q != "revise"]
        with self.assertRaises(ValueError):
            routes.summarize(self.data)

    def test_passing_samples_cannot_stand_in_for_a_correct_helper(self):
        row = next(r for r in self.rows if self.data["tasks"][r["task"]]["fault"])
        row["outcomes"]["revise"] = True
        row["final"] = {
            "kind": "edit",
            "key": "a" * 64,
            "ok": True,
            "visible": True,
            "caller": True,
            "helper": False,
        }
        row["invalid"] = [q for q in row["invalid"] if q != "revise"]
        with self.assertRaises(ValueError):
            routes.summarize(self.data)

    def test_visible_winner_can_be_wrong(self):
        task = next(t for t in self.data["tasks"].values() if t["offer"] == "PASS")
        self.assertEqual(len(task["public_choices"]), 1)
        task["host_correct"] = True
        with self.assertRaises(ValueError):
            routes.summarize(self.data)

    def test_costs_stay_with_their_matching_arm(self):
        row = next(r for r in self.rows if not r["trace"])
        row["trace_calls"] = 1
        with self.assertRaises(ValueError):
            routes.summarize(self.data)


if __name__ == "__main__":
    unittest.main()
