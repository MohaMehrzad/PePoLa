"""Exercise the single-expression format against a real compiler and disposable callers."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import edits
import fill

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL)).resolve()
CALLER = """module app
use costs
fn main(q:u32)->u32!{}=line(q)
fn test_private()->bool!{}=eq(main(0),4)
"""
BROKEN = "module costs\nfn line(quantity:u32)->u32!{}=add(quantity,3)\n"


class FillTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="PePoLa task ")
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.caller = self.project / "main.pep"
        self.helper = self.project / "costs.pep"
        self.caller.write_bytes(CALLER.encode())
        self.helper.write_bytes(BROKEN.encode())
        self.request = {
            "file": "costs.pep",
            "entry": "line",
            "path": [],
            "rule": "Return quantity plus four.",
            "roots": [
                {
                    "file": "main.pep",
                    "domain": [[0, 2]],
                    "cases": [{"args": [str(i)], "expect": str(4 + i)} for i in range(3)],
                }
            ],
        }

    def task(self, **settings):
        return fill.fill(self.project, self.request, TOOL, **settings)

    def submit(self, reply, task=None, **settings):
        task = task or self.task(**settings)
        request = dict(self.request, task_id=task["task_id"], reply=reply)
        before = edits.snapshot(self.project)
        try:
            return fill.fill(self.project, request, TOOL, **settings)
        finally:
            self.assertEqual(edits.snapshot(self.project), before)

    def cli(self, data, code):
        proc = subprocess.run(
            [sys.executable, "-B", fill.__file__, str(self.project), "--tool", str(TOOL)],
            input=data,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(proc.returncode, code, (proc.stdout[:400], proc.stderr[:400]))
        return json.loads(proc.stdout)

    def test_prompt_exposes_only_the_rule_and_slot(self):
        task = self.task()
        self.assertEqual(set(task), {"v", "prompt", "task_id", "reply_json_bytes"})
        for text in ("quantity:u32", "add(quantity,3)", "quantity plus four"):
            self.assertIn(text, task["prompt"])
        for text in (self.project.name, "test_private", "main.pep", "add(quantity,4)", "expect"):
            self.assertNotIn(text, task["prompt"])
        self.assertLessEqual(len(task["prompt"].encode()), fill.PROMPT_BYTES)

    def test_real_repair_and_protected_original(self):
        row = self.submit("  add(quantity,4)\r\n")
        self.assertEqual((row["answer"], row["decision"]), ("expression", "propose"))
        self.assertEqual(row["review"]["reports"]["0"]["status"], "proved_within_scope")
        self.assertEqual(row["review"]["source"], BROKEN.replace("quantity,3", "quantity,4"))
        self.assertEqual(row["review"]["reports"]["original"]["status"], "counterexample")

    def test_native_review_checks_the_selected_import_at_both_levels(self):
        result = self.submit("add(quantity,4)", native=True)
        self.assertEqual(result["decision"], "propose")
        report = result["review"]["reports"]["0"]["roots"][0]
        self.assertEqual([build["opt"] for build in report["native_builds"]], ["0", "2"])
        self.assertEqual(report["status"], "proved_within_scope")
        self.assertEqual(report["cases"], 3)

    def test_change_between_reinspection_and_comparison_is_rejected(self):
        task = self.task()
        inspect = edits.review

        def change(*args, **kwargs):
            reviewed = inspect(*args, **kwargs)
            self.caller.write_bytes((CALLER + "\n").encode())
            return reviewed

        with (
            patch.object(edits, "review", side_effect=change),
            self.assertRaisesRegex(edits.Invalid, "stale"),
        ):
            fill.fill(
                self.project,
                dict(self.request, task_id=task["task_id"], reply="add(quantity,4)"),
                TOOL,
            )
        self.assertEqual(self.helper.read_bytes(), BROKEN.encode())

    def test_constant_shortcut_fails_at_another_input(self):
        row = self.submit("4")
        self.assertEqual(row["decision"], "none")
        evidence = row["review"]["reports"]["0"]["roots"][0]
        self.assertTrue(evidence["tests"]["ok"])
        self.assertEqual(evidence["counterexample"]["actual"], "4")

    def test_keep_and_pass_differ_from_a_failed_proposal(self):
        self.assertEqual(self.submit("KEEP")["decision"], "none")
        refusal = self.submit("PASS")
        self.assertEqual(refusal["decision"], "declined")
        self.assertNotIn("review", refusal)
        self.helper.write_bytes(BROKEN.replace("quantity,3", "quantity,4").encode())
        self.assertEqual(self.submit("KEEP")["decision"], "keep")
        wrong = self.submit("0")
        self.assertEqual(wrong["decision"], "unsupported")
        self.assertEqual(wrong["review"]["decision"], "keep")
        self.assertEqual(self.submit("add(quantity,4)")["decision"], "unsupported")
        self.assertEqual(self.submit("add(4,quantity)")["decision"], "ambiguous")

    def test_one_expression_cannot_retarget_the_task(self):
        task = self.task()
        for reply in ("line=add(quantity,4)", "fn other()->u32!{}=1", "true"):
            row = self.submit(reply, task)
            self.assertEqual(row["decision"], "rejected", reply)
            self.assertNotIn("source", row["review"])
        for reply in ("", " ", "\nPASS\nKEEP", "4\x00", "x" * 8193, None, 1):
            with self.assertRaises(edits.Invalid):
                self.submit(reply, task)

    def test_changed_rule_obligation_source_and_compiler_settings(self):
        task = self.task()
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.submit("PASS", task, native=True)
        self.request["rule"] += " Preserve every input."
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.submit("PASS", task)
        task = self.task()
        self.request["roots"][0]["cases"][1]["expect"] = "8"
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.submit("KEEP", task)
        task = self.task()
        self.helper.write_bytes((BROKEN + "\n").encode())
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.submit("add(quantity,4)", task)

    def test_ownership_and_access_information_survive(self):
        shutil.copyfile(ROOT / "examples/buffer.pep", self.project / "buffer.pep")
        self.request = {
            "file": "buffer.pep",
            "entry": "replace",
            "path": [2, 1, 2],
            "rule": "Write n at i using v.",
            "roots": [{"file": "buffer.pep", "cases": [{"args": ["1", "7"], "expect": "11"}]}],
        }
        task = self.task()
        self.assertIn("access locked", task["prompt"])
        row = self.submit("freeze(buf)", task)
        self.assertEqual(row["decision"], "rejected")
        self.assertEqual(row["review"]["reports"]["0"]["error"]["code"], "R001")

    def test_order_guide_uses_actual_names_and_keeps_equality_explicit(self):
        self.caller.write_bytes(
            b"module app\nuse costs\nfn main(x:u32,y:u32)->bool!{}=line(x,y)\n"
            b"fn test_lower()->bool!{}=eq(main(0,1),false)\n"
        )
        self.helper.write_bytes(
            b"module costs\nfn line(z:u32,a:u32)->bool!{}=if(lt(z,a),false,true)\n"
        )
        self.request["rule"] = "Return true exactly when z is greater than a."
        root = self.request["roots"][0]
        root["domain"] = [[0, 1], [0, 1]]
        root["cases"] = [
            {"args": [str(x), str(y)], "expect": str(x > y).lower()}
            for x in range(2)
            for y in range(2)
        ]
        default = self.task()
        self.assertNotIn(" -> ", default["prompt"])
        self.request["guide"] = "order"
        task = self.task()
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.submit("lt(a,z)", default)
        self.assertIn("z greater than a -> lt(a,z)", task["prompt"])
        self.assertIn("z greater than or equal to a -> if(lt(z,a),false,true)", task["prompt"])
        self.assertEqual(task["prompt"].count(" -> "), 6)
        self.assertNotIn("test_lower", task["prompt"])
        self.assertNotEqual(self.submit("KEEP", task)["decision"], "keep")
        result = self.submit("lt(a,z)", task)
        self.assertEqual(result["decision"], "propose")
        self.assertEqual(result["review"]["reports"]["0"]["status"], "proved_within_scope")

    def test_optional_guide_fits_budget_and_never_mentions_unbound_names(self):
        slot = {
            "entry": "test", "mode": "value", "type": "bool", "before": "true",
            "bindings": {}, "inputs": {"credit": "u32", "cost": "u32"},
        }
        full = fill.prompt_for(slot, "Compare.", guide="order")
        self.assertIn("credit less than cost -> lt(credit,cost)", full)
        with patch.object(fill, "PROMPT_BYTES", len(full.encode()) - 1):
            with self.assertRaisesRegex(edits.Invalid, "omit the guide"):
                fill.prompt_for(slot, "Compare.", guide="order")
            short = fill.prompt_for(slot, "Compare.")
            self.assertNotIn(" -> ", short)
            self.assertIn("Required: Compare.", short)
        for other in (
            {"inputs": {"p": "u32", "q": "bool"}},
            {"inputs": {"p": "u32"}},
            {"bindings": {"held": {"type": "u32", "access": "read"}}},
            {"type": "u32"},
        ):
            with self.assertRaisesRegex(edits.Invalid, "order guide"):
                fill.prompt_for({**slot, **other}, "Compare.", guide="order")
        for invalid in (False, None, "all", []):
            self.request["guide"] = invalid
            with self.assertRaisesRegex(edits.Invalid, "unknown guide"):
                self.task()

    def test_boolean_task_covers_all_truth_values(self):
        self.caller.write_bytes(
            b"module app\nuse costs\nfn main(p:bool,q:bool)->bool!{}=line(p,q)\n"
            b"fn test_equal()->bool!{}=main(true,true)\n"
        )
        self.helper.write_bytes(b"module costs\nfn line(p:bool,q:bool)->bool!{}=p\n")
        self.request["rule"] = "Return true when both flags agree."
        root = self.request["roots"][0]
        root["domain"] = ["bool", "bool"]
        flags = ("false", "true")
        root["cases"] = [
            {"args": [p, q], "expect": str(p == q).lower()} for p in flags for q in flags
        ]
        task = self.task(native=True)
        self.assertNotIn("add(", task["prompt"])
        self.assertIn("eq(", task["prompt"])
        self.assertIn("if(", task["prompt"])
        answer = self.submit("eq(p,q)", task, native=True)
        self.assertEqual(answer["decision"], "propose")
        verified = answer["review"]["reports"]["0"]["roots"][0]
        self.assertEqual(verified["status"], "proved_within_scope")
        self.assertEqual(verified["cases"], 4)
        self.assertEqual([row["opt"] for row in verified["native_builds"]], ["0", "2"])
        witness = answer["review"]["reports"]["original"]["roots"][0]
        self.assertTrue(witness["tests"]["ok"])
        self.assertEqual(witness["counterexample"]["args"], ["false", "false"])
        root["cases"].pop()
        with self.assertRaisesRegex(edits.Invalid, "one case per input tuple"):
            self.task()
        del root["domain"]
        self.assertEqual(
            self.submit("eq(p,q)")["review"]["reports"]["0"]["status"], "samples_passed"
        )

    def test_task_reserves_space_for_keep_in_both_encodings(self):
        self.request["rule"] = "sum"
        expr = "add(0," * 20 + "add(quantity,3)" + ")" * 20
        self.helper.write_bytes(BROKEN.replace("add(quantity,3)", expr).encode())
        query = dict(self.request, task_id="0" * 64, reply="KEEP")
        target = {k: v for k, v in self.request.items() if k != "rule"}
        comparison = dict(target, base="0" * 64, before=expr, candidates=[expr])
        small = len(edits.encoded(query)) + 1
        fits = len(edits.encoded(comparison)) + 1
        self.assertLess(small, fits)
        for cap in (small, fits - 1):
            with patch.object(edits, "MAX_REQUEST", cap), self.assertRaises(edits.Invalid):
                self.task()
        with patch.object(edits, "MAX_REQUEST", fits):
            self.assertIn("decision", self.submit("KEEP"))

    def test_single_line_text_allows_joined_emoji_and_nonbreaking_spaces(self):
        for value in ("👩\u200d💻", "a\u00a0b"):
            literal = f'"{value}"'
            self.caller.write_bytes(
                (
                    'module app\nfn main()->text!{}="old"\n'
                    f"fn test_word()->bool!{{}}=eq(main(),{literal})\n"
                ).encode()
            )
            self.request = dict(
                file="main.pep",
                entry="main",
                path=[],
                rule="Return " + literal,
                roots=[dict(file="main.pep", cases=[dict(args=[], expect=literal, steps=1)])],
            )
            result = self.submit(literal)
            self.assertEqual(result["decision"], "propose")
            self.assertIn(literal, result["review"]["source"])
        for ch in ("\n", "\r", "\v", "\u0085", "\u2028", "\u2029", "\x7f"):
            with self.subTest(ch=repr(ch)), self.assertRaises(edits.Invalid):
                self.submit(f'"a{ch}b"')

    def test_author_gets_size_of_encoded_reply_that_fits_a_review(self):
        self.request["rule"] = "sum"
        expr = "add(0," * 20 + "quantity" + ")" * 20
        self.helper.write_bytes(BROKEN.replace("add(quantity,3)", expr).encode())
        answer = expr.replace("quantity", "add(quantity,4)")
        target = {k: v for k, v in self.request.items() if k != "rule"}
        internal = dict(target, base="0" * 64, before=expr, candidates=[answer])
        fits = len(edits.wire(internal)) + 1
        with patch.object(edits, "MAX_REQUEST", fits):
            task = self.task()
            self.assertEqual(task["reply_json_bytes"], len(edits.wire(answer)))
            self.assertEqual(self.submit(answer, task)["decision"], "propose")
        with patch.object(edits, "MAX_REQUEST", fits - 1):
            task = self.task()
            self.assertLess(task["reply_json_bytes"], len(edits.wire(answer)))

    def test_no_unanswerable_author_task(self):
        root = self.request["roots"][0]
        del root["domain"]
        self.request["fuel"] = 10
        root["cases"][0]["steps"] = 11
        with self.assertRaisesRegex(edits.Invalid, "fuel"):
            self.task()
        root["cases"] = []
        with self.assertRaisesRegex(edits.Invalid, "cases"):
            self.task()

    def test_missing_evidence_cannot_approve(self):
        self.caller.write_bytes(CALLER.split("fn test_")[0].encode())
        self.assertEqual(self.submit("add(quantity,4)")["decision"], "inconclusive")
        self.caller.unlink()
        self.request.update(scope="all", roots=[])
        with self.assertRaises(edits.Invalid):
            self.task()

    def test_cli_round_trip_and_malformed_requests(self):
        task = self.cli(edits.encoded(self.request), 0)
        for reply, code in (("add(quantity,4)", 0), ("PASS", 1), ("true", 2), ("--json", 2)):
            query = dict(self.request, task_id=task["task_id"], reply=reply)
            self.cli(edits.encoded(query), code)
        for raw in (b"", b"{}", b'{"rule":1,"rule":2}', b"\xff", b" " * (edits.MAX_REQUEST + 1)):
            self.assertEqual(self.cli(raw, 2)["decision"], "rejected")
        for change in ({"rule": " "}, {"rule": "a\nb"}, {"reply": "KEEP"}, {"other": 1}):
            self.cli(edits.encoded({**self.request, **change}), 2)
        with (
            patch.object(fill, "PROMPT_BYTES", 64),
            self.assertRaisesRegex(edits.Invalid, "smaller"),
        ):
            self.task()


if __name__ == "__main__":
    unittest.main()
