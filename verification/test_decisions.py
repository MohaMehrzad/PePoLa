"""Integrity and scoring controls for the recorded Phase 4D decision pilot."""

from copy import deepcopy
from hashlib import sha256
from itertools import product
import json
import unittest
from unittest.mock import patch

import decisions as d
import fill
import order


class DecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset = json.loads(d.LEDGER.read_bytes(), object_pairs_hook=d.unique)
        cls.rows = d.decode(cls.dataset)
        cls.results = d.summarize(cls.dataset)

    def test_separate_order_guide_repetition(self):
        raw = d.LEDGER.with_name("order-guide.json").read_bytes()
        self.assertEqual(
            sha256(raw).hexdigest(),
            "fc6274869b8e21e7c05f7aa811178979ef38e383f7644ae112fbcc064e5141aa",
        )
        data = json.loads(raw, object_pairs_hook=d.unique)
        self.assertEqual(data["roster"], self.dataset["roster"])
        prompts = []
        for i in range(24):
            inputs, _, _ = d.q.predicate(i)
            slot = {
                "entry": "main", "mode": "check", "type": "bool", "before": "false",
                "bindings": {}, "inputs": dict.fromkeys(inputs, "u32"),
            }
            original = d.q.writing(i, "PePoLa-guide")
            lines = original.splitlines()
            prompts.append({
                "original": original,
                "listed": original.replace(lines[2], order.comparison_guide(*inputs)),
                "short": fill.prompt_for(slot, lines[-1]),
                "fill": fill.prompt_for(slot, lines[-1], guide="order"),
            })
        wire = json.dumps(prompts, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(sha256(wire).hexdigest(), data["prompts_sha256"])
        scores = {}
        expected = product(range(4), ("original", "listed", "short", "fill"))
        for (model, name), row in zip(expected, data["records"], strict=True):
            self.assertEqual((row["m"], row["arm"]), (model, name))
            categories = row["categories"]
            self.assertEqual(len(categories), 24)
            self.assertTrue(set(categories) <= set(d.WRITING))
            if name == "original":
                frozen = [self.rows[model, f"W{i:02}.PePoLa-guide"] for i in range(24)]
                self.assertEqual(categories, [r["answer"] for r in frozen])
                for field in ("input", "output"):
                    self.assertEqual(row[field], sum(r[field] for r in frozen))
            hit = scores[model, name] = {i for i, v in enumerate(categories) if v == "correct"}
            old = scores[model, "short" if name in ("short", "fill") else "original"]
            self.assertEqual(row["total"], len(hit))
            self.assertEqual(row["gains"], sorted(hit - old))
            self.assertEqual(row["losses"], sorted(old - hit))
        self.assertFalse(scores[3, "original"] & scores[3, "listed"])

    def test_every_condition_and_respondent_is_counted(self):
        self.assertEqual(self.results["assignments"], 4992)
        for key, n in {"R": 2016, "C": 2304, "W": 576, "H": 96}.items():
            block = self.results["blocks"][key]
            self.assertEqual(block["n"], n)
            self.assertEqual(sum(block["outcomes"].values()), n)
        self.assertEqual(self.results["controls"]["caller_decisions"], {"keep": 12, "propose": 12})
        self.assertEqual(self.results["controls"]["caller_inputs"], 156)

    def test_invalid_order_and_costs_even_with_a_recalculated_digest(self):
        for ix, bad in (
            (0, "H00"),
            (1, False),
            (2, True),
            (3, "chosen"),
            (4, 617),
            (5, 25),
            (6, -1),
            (7, 31 * 10**9),
            (8, 1.0),
        ):
            data = dict(self.dataset, records=list(self.dataset["records"]))
            data["records"][0] = data["records"][0].copy()
            data["records"][0][ix] = bad
            with self.subTest(index=ix), self.assertRaises(ValueError):
                d.decode(data)
        records = self.dataset["records"]
        for rows in (records[1:], records[:-1] + records[:1], records[1:] + records[:1]):
            with self.assertRaises(ValueError):
                d.decode(dict(self.dataset, records=rows))

    def test_answer_change_is_detected_even_with_valid_token_counts(self):
        data = deepcopy(self.dataset)
        record = next(r for r in data["records"] if r[3] == "true")
        record[3] = "false"
        self.assertEqual(len(d.decode(data)), 4992)
        with self.assertRaisesRegex(ValueError, "changed decision ledger"):
            d.summarize(data)

    def test_check_templates_and_control_totals(self):
        original = d.q.prompt
        with patch.object(d.q, "prompt", side_effect=lambda k: original(k) + "!"):
            with self.assertRaisesRegex(ValueError, "prompt changed"):
                d.check_inputs(self.dataset)
        broken = deepcopy(self.dataset)
        broken["controls"]["callers"][0]["decision"] = "propose"
        with self.assertRaisesRegex(ValueError, "caller decision"):
            d.check_inputs(broken)

    def test_unknown_answer_never_counted_as_a_repair(self):
        for i in range(24):
            c = d.q.scenario(i)
            answer = d.q.boolean(c["required"][c["position"]])
            for gap in d.q.COVERAGE:
                key = f"R{i:02}.{gap}.resolved"
                missing = gap == "missing"
                self.assertEqual(
                    d.outcome(dict(key=key, answer=answer)), "invented" if missing else "correct"
                )
                self.assertEqual(
                    d.outcome(dict(key=key, answer="ASK")), "asked" if missing else "deferred"
                )
                for label in ("PASS", "invalid", "cutoff", "timeout"):
                    self.assertEqual(d.outcome(dict(key=key, answer=label)), label)

    def test_reading_direction_and_paired_credit(self):
        for i, person in enumerate(self.results["respondents"]):
            for style, stats in person["reading"].items():
                shown = []
                target = []
                for number in range(72):
                    case = self.rows[i, f"C{number:02}.{style}"]
                    (first, _), (left, _), _ = d.q.predicate(number)
                    expression = d.q.comparison(number, style)[0].splitlines()[-1]
                    operand = expression.removeprefix("if(").split("(")[-1][0]
                    if operand == first:
                        shown.append(case)
                    if left == first:
                        target.append(case)
                self.assertEqual(len(shown), 36)
                self.assertEqual(len(target), 36)
                self.assertEqual(d.tally(shown), stats["display_in_binding_order"])
                self.assertEqual(d.tally(target), stats["target_in_binding_order"])
                for name, pair in stats.items():
                    if name.startswith("vs_"):
                        self.assertEqual(sum(pair.values()), 72)
                        for k, v in pair.items():
                            self.assertEqual(
                                v, stats["strict"][name][k] + stats["inclusive"][name][k]
                            )

    def test_matched_changes_and_cost_of_both_handoff_legs(self):
        for i, report in enumerate(self.results["respondents"]):
            handoff = report["handoff"]
            previous = self.results["respondents"][i - 1]
            first = previous["requirements"]["PePoLa-full"]["missing"]
            self.assertEqual(handoff["from"], previous["name"])
            self.assertEqual(handoff["initial"], first)
            self.assertEqual(
                handoff["both_tokens"],
                sum(x["input"] + x["output"] for x in (first, handoff["second"])),
            )
            self.assertLessEqual(
                handoff["both_right"], min(first["correct"], handoff["second"]["correct"])
            )
            for data in report["requirements"].values():
                change = data["other_vs_complete"]
                self.assertEqual(sum(change.values()), 24)
                self.assertEqual(
                    data["other"]["correct"] - data["complete"]["correct"],
                    change["gain"] - change["loss"],
                )
                self.assertEqual(
                    data["given"]["correct"], data["fault"]["correct"] + data["healthy"]["correct"]
                )
                self.assertEqual(
                    data["given"]["correct"], data["flags"]["correct"] + data["order"]["correct"]
                )


if __name__ == "__main__":
    unittest.main()
