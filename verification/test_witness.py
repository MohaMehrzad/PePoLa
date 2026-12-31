"""Independent requirements, missing facts and end-to-end caller review."""

from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import edits
import witness

TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL)).resolve()


def order_request():
    return {
        "file": "main.pep",
        "domain": [[1, 3], [1, 3]],
        "cases": [{"args": ["1", "2"], "expect": "false"}],
        "rules": [{"order": "less", "expect": "false"}, {"order": "greater", "expect": "true"}],
        "query": ["2", "2"],
    }


class WitnessTests(unittest.TestCase):
    def submit(self, data, answer):
        task = witness.resolve(data)
        return witness.resolve(dict(data, task_id=task["task_id"], reply=answer))

    def test_missing_equality_remains_open_for_every_reply(self):
        req = order_request()
        with patch.object(
            edits.Tool, "call", side_effect=AssertionError("read the implementation")
        ):
            for reply, decision in (
                ("false", "unsupported"),
                ("true", "unsupported"),
                ("ASK", "needs_rule"),
                ("PASS", "declined"),
            ):
                result = self.submit(req, reply)
                self.assertEqual((result["decision"], result["unresolved"]), (decision, 3))
                self.assertNotIn("root", result)
                self.assertNotIn("case", result)
                self.assertEqual(result["needs_rule"], ["2", "2"])
                self.assertEqual(result["first_unresolved"], ["1", "1"])
                self.assertEqual(result["matched_rules"], [])
        del req["query"]
        self.assertEqual(witness.resolve(req)["query"], ["1", "1"])

    def test_decisive_fact_works_despite_unrelated_gaps(self):
        req = order_request()
        req["query"] = ["2", "1"]
        result = self.submit(req, " true\n")
        self.assertEqual(result["case"], {"args": ["2", "1"], "expect": "true"})
        self.assertEqual(result["matched_rules"], [1])
        self.assertNotIn("needs_rule", result)
        self.assertEqual(result["first_unresolved"], ["1", "1"])
        self.assertNotIn("root", result)
        for answer, decision in (
            ("ASK", "deferred"),
            ("false", "contradiction"),
            ("PASS", "declined"),
        ):
            result = self.submit(req, answer)
            self.assertEqual(result["decision"], decision)
            self.assertNotIn("case", result)

    def test_unspecified_and_conflicting_claims_outside_the_query(self):
        req = order_request()
        req["rules"].append({"when": ["3", "2"], "expect": "false"})
        with self.assertRaisesRegex(edits.Invalid, "conflict"):
            witness.resolve(req)
        req["rules"].pop()
        req["cases"][0]["expect"] = "true"
        with self.assertRaisesRegex(edits.Invalid, "conflict"):
            witness.resolve(req)
        req["rules"] = []
        self.assertEqual(witness.resolve(req)["unresolved"], 8)

    def test_no_access_to_source_or_processes(self):
        req = order_request()
        blocked = AssertionError("unexpected access")
        with (
            patch("builtins.open", side_effect=blocked),
            patch.object(os, "open", side_effect=blocked),
            patch.object(Path, "open", side_effect=blocked),
            patch.object(edits, "snapshot", side_effect=blocked),
            patch.object(subprocess, "run", side_effect=blocked),
        ):
            self.assertEqual(self.submit(req, "true")["decision"], "unsupported")
            req["rules"].append({"order": "equal", "expect": "true"})
            self.assertIn("root", self.submit(req, "true"))

    def test_short_prompt_after_checking_the_full_rule_set(self):
        req = {
            "file": "main.pep",
            "domain": [[0, 255]],
            "cases": [],
            "rules": [{"when": [str(i)], "expect": "true"} for i in range(255)],
        }
        task = witness.resolve(req)
        self.assertEqual(task["shown_rules"], [])
        self.assertEqual(task["needs_rule"], ["255"])
        req["query"] = ["254"]
        task = witness.resolve(req)
        self.assertEqual(task["shown_rules"], [254])
        self.assertLessEqual(len(task["prompt"].encode()), witness.PROMPT_BYTES)
        req["rules"].append({"when": ["0"], "expect": "false"})
        with self.assertRaisesRegex(edits.Invalid, "conflict"):
            witness.resolve(req)

    def test_every_partial_two_flag_contract(self):
        axes = ("false", "true")
        rows = list(product(axes, repeat=2))
        for table in product((*axes, None), repeat=4):
            rules = [
                {"when": list(row), "expect": truth}
                for row, truth in zip(rows, table, strict=True)
                if truth is not None
            ]
            for i, row in enumerate(rows):
                req = {
                    "file": "main.pep",
                    "domain": ["bool", "bool"],
                    "cases": [],
                    "rules": rules,
                    "query": list(row),
                }
                result = witness.resolve(req)
                self.assertEqual(result["unresolved"], table.count(None))
                self.assertEqual("root" in result, None not in table)
                self.assertEqual(result.get("case", {}).get("expect"), table[i])
                for output in axes:
                    result = self.submit(req, output)
                    self.assertEqual("case" in result, table[i] == output)
                    self.assertEqual("root" in result, table[i] == output and None not in table)

    def test_preserves_work_limits_and_complete_facts(self):
        req = {
            "file": "main.pep",
            "domain": ["bool", [4294967295, 4294967295]],
            "cases": [{"args": ["true", "4294967295"], "expect": "true", "steps": 5}],
            "rules": [{"when": ["*", "4294967295"], "expect": "true"}],
        }
        task = witness.resolve(req)
        self.assertEqual(task["query"], ["false", "4294967295"])
        replay = witness.resolve(
            dict(req, query=task["query"], task_id=task["task_id"], reply="true")
        )
        self.assertEqual(replay["decision"], "confirmed")
        task["case"]["expect"] = "false"
        task["case"]["args"][0] = "true"
        self.assertEqual(
            task["root"]["cases"][0], {"args": ["false", "4294967295"], "expect": "true"}
        )
        self.assertEqual(task["root"]["cases"][1]["steps"], 5)
        result = witness.resolve(dict(req, cases=task["root"]["cases"]))
        self.assertEqual(result["decision"], "complete")
        self.assertNotIn("task_id", result)
        result["root"]["cases"][1]["steps"] = 9
        self.assertEqual(task["root"]["cases"][1]["steps"], 5)

    def test_rerouting_a_question_invalidates_the_answer(self):
        req = order_request()
        tid = witness.resolve(req)["task_id"]
        for change in (
            {"file": "other.pep"},
            {"query": ["1", "1"]},
            {"rules": []},
            {"cases": []},
            {"domain": [[1, 4], [1, 3]]},
        ):
            with self.assertRaisesRegex(edits.Invalid, "stale"):
                witness.resolve(dict(req, task_id=tid, reply="true", **change))

    def test_invalid_specification_or_answer(self):
        req = order_request()
        for update in (
            {"domain": [[0, 2**32 - 1]]},
            {"query": ["01", "2"]},
            {"query": ["1", "2"]},
            {"query": []},
            {"query": [[], []]},
            {"query": ["4", "1"]},
            {"domain": ["bool"]},
            {"file": "../main.pep"},
            {"cases": [{"args": ["2", "2"], "trap": "trap.domain"}]},
            {"rules": [{"when": ["*", "4"], "expect": "true"}]},
            {"rules": [{"order": "gte", "expect": "false"}]},
            {"rules": [{"order": "less", "expect": False}]},
            {"reply": "true"},
            {"other": 0},
        ):
            with self.subTest(update=update), self.assertRaises(ValueError):
                witness.resolve(dict(req, **update))
        for reply in ("true false", "TRUE", "true\nfalse", False, "yes", None, ""):
            with self.assertRaises(ValueError):
                self.submit(req, reply)

    def test_generated_caller_rejects_false_equality_and_accepts_only_the_fix(self):
        req = order_request()
        req["rules"].append({"order": "equal", "expect": "false"})
        root = self.submit(req, "false")["root"]
        expected = [("true" if a > b else "false") for a, b in product(range(1, 4), repeat=2)]
        self.assertEqual([row["expect"] for row in root["cases"]], expected)
        bad = b"module logic\nfn select(a:u32,b:u32)->bool!{}=if(lt(a,b),false,true)\n"
        app = b"module app\nuse logic\nfn main(a:u32,b:u32)->bool!{}=select(a,b)\nfn test_low()->bool!{}=eq(main(1,2),false)\n"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "logic.pep").write_bytes(bad)
            (folder / "main.pep").write_bytes(app)
            review = {
                "file": "logic.pep",
                "entry": "select",
                "path": [],
                "scope": "all",
                "roots": [root],
            }
            info = edits.review(folder, review, TOOL)
            query = dict(
                review, base=info["base"], before=info["before"], candidates=["false", "lt(b,a)"]
            )
            verdict = edits.review(folder, query, TOOL)
            self.assertEqual((verdict["decision"], verdict["choice"]), ("propose", 1))
            self.assertEqual(verdict["reports"]["original"]["status"], "counterexample")
            self.assertEqual(verdict["reports"]["1"]["status"], "proved_within_scope")
            self.assertEqual((folder / "logic.pep").read_bytes(), bad)

    def test_cli_outputs_one_record_and_never_accepts_duplicate_keys(self):
        source = order_request()
        for raw, code in (
            (b"{}", 2),
            (b'{"query":0,"query":1}', 2),
            (b"\xff", 2),
            (edits.wire(source), 1),
            (edits.wire(dict(source, query=["3", "1"])), 0),
        ):
            result = subprocess.run(
                [sys.executable, "-B", witness.__file__], input=raw, capture_output=True, timeout=10
            )
            self.assertEqual(result.returncode, code, result.stdout)
            self.assertEqual(result.stderr, b"")
            self.assertEqual(len(result.stdout.splitlines()), 1)
            self.assertEqual(json.loads(result.stdout)["v"], 1)


if __name__ == "__main__":
    unittest.main()
