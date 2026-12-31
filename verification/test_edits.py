"""Integration checks for the optional Phase 4D review companion. Uses only temporary sources."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import edits

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", str(edits.TOOL))).resolve()
APP = """module app
use rate
fn main(n:u32)->u32!{}=price(n)
fn test_small()->bool!{}=eq(main(0),2)
"""
LATE = """module late
use rate
fn main(n:u32)->u32!{}=add(price(n),1)
fn test_more()->bool!{}=eq(main(2),5)
"""
RATE = """module rate
fn tag()->text!{}="🌍"
fn price(n:u32)->u32!{}= add( n,1 )"""


def cases(outputs):
    return [{"args": [str(i)], "expect": str(v)} for i, v in enumerate(outputs)]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="PePoLa review ")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.write("main.pep", APP)
        self.write("late.pep", LATE)
        self.write("rate.pep", RATE.replace("\n", "\r\n"))
        self.req = {
            "file": "rate.pep",
            "entry": "price",
            "path": [],
            "roots": [
                {"file": "main.pep", "cases": cases([2])},
                {"file": "late.pep", "cases": cases([3, 4, 5]), "domain": [[0, 2]]},
            ],
        }

    def write(self, name, text):
        (self.folder / name).write_bytes(text.encode())

    def test_limits_count_utf8_and_expanded_references(self):
        args = ['"' + "é" * 122 + '"'] * 12
        case = {"args": args, "expect": "true"}
        edits.validate_cases({"file": "app.pep", "cases": [case]})
        self.assertLess(len(edits.wire(args)), edits.MAX_INPUT_BYTES)
        args *= 3
        with self.assertRaises(edits.Invalid):
            edits.validate_cases({"file": "app.pep", "cases": [case]})
        shared = ["x" * 1024] * 64
        with self.assertRaisesRegex(edits.Invalid, "oversize request"):
            edits.detached([shared] * 5)
        with (
            patch.object(edits, "MAX_REQUEST", 64),
            patch.object(edits, "wire", side_effect=AssertionError),
        ):
            for expanded in ([10**40] * 3, [edits.U32] * 7):
                with self.assertRaises(edits.Invalid):
                    edits.detached(expanded)
        for options in ({"native": "false"}, {"full": 1}):
            with self.assertRaises(edits.Invalid):
                edits.review(self.folder, self.req, TOOL, **options)

    def pending(self, *choices, native=False):
        result = edits.review(self.folder, self.req, TOOL, native=native)
        return dict(
            self.req, base=result["base"], before=result["before"], candidates=list(choices)
        )

    def compare(self, *choices, native=False):
        before = edits.snapshot(self.folder)
        outcome = edits.review(
            self.folder, self.pending(*choices, native=native), TOOL, native=native
        )
        self.assertEqual(edits.snapshot(self.folder), before)
        return outcome

    def test_caller_mutation_cannot_weaken_review(self):
        request = self.pending("2")
        compare = edits.compare

        def change(*args):
            request["roots"].pop()
            return compare(*args)

        with patch.object(edits, "compare", change):
            answer = edits.review(self.folder, request, TOOL, full=True)
        self.assertEqual(answer["decision"], "none")
        self.assertEqual(len(answer["reports"]["0"]["roots"]), 2)
        request["roots"][0]["cases"].clear()
        self.assertEqual(answer["cases"][0]["cases"], cases([2]))
        self.assertNotIn("source", answer)

    def test_inconsistent_evidence_cannot_select_an_edit(self):
        self.req["roots"] = self.req["roots"][:1]
        original = edits.Tool.call
        for defect in ("test", "total", "missing", "steps", "symbol", "type", "trace"):

            def altered(tool, directory, *args, **options):
                row = original(tool, directory, *args, **options)
                if args[0] == "test" and row["ok"]:
                    if defect == "test":
                        row["tests"][0].update(ok=False, failure={"code": "false"})
                    if defect == "total":
                        row["steps"] += 1
                    if defect == "missing":
                        row["tests"].clear()
                        row["steps"] = 0
                if args[0] == "run" and row.get("value") == "2":
                    if defect == "trace":
                        del row["events"][1]
                    elif defect in ("steps", "symbol", "type"):
                        row[defect] = True if defect == "steps" else "other"
                return row

            with self.subTest(defect=defect), patch.object(edits.Tool, "call", altered):
                answer = self.compare("add(n,2)")
                self.assertEqual(answer["decision"], "inconclusive")
                self.assertNotIn("source", answer)

    def test_protocol_rejects_duplicate_fields_aliases_and_stray_events(self):
        tool = edits.Tool(TOOL, time.monotonic() + 5)
        start = ('{"v":1,"tool_version":"' + edits.VERSION + '","ok":true').encode()
        for suffix, stderr in (
            (b',"ok":true}', b""),
            (b',"bytes":NaN}', b""),
            (b',"bytes":1e999}', b""),
            (b"}", b'{"event":"truncated"}\n'),
            (b"}", b""),
        ):
            raw = start + suffix
            if suffix == b"}" and not stderr:
                raw = raw.replace(b'"v":1', b'"v":true')
            process = subprocess.CompletedProcess([], 0, raw + b"\n", stderr)
            with patch.object(edits.subprocess, "run", return_value=process):
                with self.assertRaises(edits.Unresolved):
                    tool.call(self.folder, "check", "main.pep")

    def test_all_callers_find_transitive_and_untaken_paths(self):
        self.write("middle.pep", "module middle\nuse rate\nfn pass(n:u32)->u32!{}=price(n)")
        self.write(
            "side.pep",
            "module side\nuse middle\nfn main(n:u32)->u32!{}=if(eq(n,1),pass(n),0)\n"
            "fn test_else()->bool!{}=eq(main(0),0)",
        )
        self.write("unused.pep", "module unused\nuse rate\nfn main()->u32!{}=1")
        self.write(
            "other.pep", "module other\nfn price(n:u32)->u32!{}=n\nfn main()->u32!{}=price(1)"
        )
        self.write("kernel.pep", "fn main()->u32!{}=0")
        query = dict(self.req, scope="all", roots=[])
        result = edits.review(self.folder, query, TOOL)
        scan = result["discovery"]
        self.assertEqual(scan["required"], ["late.pep", "main.pep", "side.pep"])
        self.assertEqual(scan["missing"], scan["required"])
        self.assertEqual(scan["anonymous"], ["kernel.pep"])
        self.assertEqual(scan["scanned"], 8)
        self.req["scope"] = "all"
        with self.assertRaisesRegex(edits.Invalid, "side.pep"):
            self.compare("add(n,2)")
        self.req["roots"].append({"file": "side.pep", "cases": cases([0])})
        self.assertEqual(self.compare("add(n,2)")["decision"], "inconclusive")
        self.req["roots"][-1]["cases"] = cases([0, 3])
        self.assertEqual(self.compare("add(n,2)")["decision"], "propose")
        self.write("unknown.pep", "module broken\nuse missing\nfn f()->u32!{}=0")
        with self.assertRaises(edits.Invalid):
            edits.review(self.folder, query, TOOL)

    def test_sibling_tests_and_scope_cannot_be_dropped(self):
        self.write("checks.pep", "module checks\nuse rate\nfn test_one()->bool!{}=eq(price(1),2)")
        change = self.pending("add(n,2)")
        change["scope"] = "all"
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            edits.review(self.folder, change, TOOL)
        self.req["scope"] = "all"
        answer = self.compare("add(n,2)")
        self.assertEqual(answer["discovery"]["test_only"], ["checks.pep"])
        self.assertEqual(answer["decision"], "none")
        self.assertEqual(answer["reports"]["0"]["additional"][0]["tests"]["failed"], 1)
        self.write("checks.pep", "module checks\nuse rate\nfn test_one()->bool!{}=eq(price(1),3)")
        self.assertEqual(self.compare("add(n,2)")["decision"], "propose")

    def test_trap_expectations_pin_location_and_work_without_accepting_cutoffs(self):
        self.write(
            "main.pep",
            "module app\nfn main(n:u32)->u32!{}=div(4,n)\nfn test_valid()->bool!{}=eq(main(2),2)",
        )
        failure = {
            "args": ["0"],
            "trap": "trap.divide_zero",
            "steps": 3,
            "at": {"symbol": "main", "path": []},
        }
        root = {
            "file": "main.pep",
            "domain": [[0, 1]],
            "cases": [failure, {"args": ["1"], "expect": "4", "steps": 3}],
        }
        self.req.update(file="main.pep", entry="main", roots=[root])
        answer = self.compare("if(eq(n,0),0,div(4,n))", native=True)
        self.assertEqual(answer["decision"], "keep")
        self.assertEqual(answer["reports"]["original"]["status"], "proved_within_scope")
        self.assertEqual(answer["reports"]["0"]["roots"][0]["counterexample"]["actual"], "0")
        for change in (
            {"trap": "trap.overflow"},
            {"steps": 4},
            {"at": {"symbol": "main", "path": [0]}},
        ):
            root["cases"][0] = dict(failure, **change)
            self.assertEqual(self.compare("0")["decision"], "none")
        for change in (
            {"trap": "L001"},
            {"steps": True},
            {"steps": 0},
            {"expect": "0"},
            {"at": {"symbol": "main", "path": [False]}},
        ):
            root["cases"][0] = dict(failure, **change)
            with self.assertRaises(edits.Invalid):
                self.pending("0")
        root["cases"][0] = failure
        self.req["fuel"] = 2
        self.assertEqual(self.compare("0")["decision"], "inconclusive")

    def test_detached_request_preserves_compact_utf8_budget(self):
        self.write("main.pep", "module app\nfn main(t:text)->text!{}=t")
        values = ['"' + "é" * 122 + str(i) + '"' for i in range(256)]
        query = {
            "file": "main.pep",
            "entry": "main",
            "path": [],
            "roots": [{"file": "main.pep", "cases": [{"args": [s], "expect": s} for s in values]}],
        }
        self.assertLess(len(edits.wire(query)), edits.MAX_REQUEST)
        self.assertGreater(len(edits.encoded(query)), edits.MAX_REQUEST)
        self.assertEqual(edits.review(self.folder, query, TOOL)["before"], "t")
        with patch.object(edits, "MAX_REQUEST", len(edits.wire(query)) - 1):
            with self.assertRaises(edits.Invalid):
                edits.review(self.folder, query, TOOL)

    def test_corrupt_branch_and_trap_attribution_are_inconclusive(self):
        source = (
            "module app\nfn main(n:u32)->u32!{}=if(eq(n,0),1,2)\n"
            "fn test_other()->bool!{}=eq(main(1),3)"
        )
        self.write("main.pep", source)
        root = {"file": "main.pep", "cases": cases([1])}
        self.req.update(file="main.pep", entry="main", path=[2], roots=[root])
        original = edits.Tool.call

        def corrupt(tool, directory, *args, **settings):
            row = original(tool, directory, *args, **settings)
            if args[0] == "run":
                if row["ok"]:
                    self.assertEqual(row["events"][-1]["path"], [1])
                    row["events"][-1]["path"] = [2]
                else:
                    row["path"] = [99]
            return row

        with patch.object(edits.Tool, "call", corrupt):
            with self.assertRaises(edits.Unresolved):
                self.compare("3")
            root["cases"] = [
                {"args": ["0"], "trap": "trap.divide_zero", "at": {"symbol": "main", "path": [99]}}
            ]
            self.write("main.pep", source.replace("if(eq(n,0),1,2)", "div(3,n)"))
            self.req.update(path=[])
            with self.assertRaises(edits.Unresolved):
                self.compare("3")

    def test_all_scope_never_loses_a_module_or_test_only_edge(self):
        self.req["scope"] = "all"
        self.write("checks.pep", "module checks\nuse rate\nfn test_old()->bool!{}=eq(price(0),1)")
        self.write("kernel.pep", "fn main()->u32!{}=0")
        self.write("unrelated.pep", "module unrelated\nfn local()->u32!{}=0")
        original = edits.Tool.call
        for defect in (
            "missing",
            "anonymous",
            "kernel.pep",
            "unrelated.pep",
            "stale_import",
            "edge",
        ):

            def corrupt(tool, directory, *args, **kwargs):
                row = original(tool, directory, *args, **kwargs)
                if args[:2] == ("check", "checks.pep") and defect == "missing":
                    del row["modules"]
                elif args[:2] == ("check", "checks.pep") and defect == "anonymous":
                    row["modules"] = []
                elif args[:2] == ("check", "checks.pep") and defect.endswith(".pep"):
                    row = original(tool, directory, "check", defect)
                elif args[:2] == ("check", "checks.pep") and defect == "stale_import":
                    source = row["modules"][1]
                    source["source_id"] = source["source_id"][:-16] + "0" * 16
                elif args[:2] == ("inspect", "checks.pep") and defect == "edge":
                    if "add(n,2)" in (directory / "rate.pep").read_text(encoding="utf-8"):
                        row["functions"][0]["calls"].clear()
                return row

            with self.subTest(defect=defect), patch.object(edits.Tool, "call", corrupt):
                if defect == "edge":
                    self.assertEqual(self.compare("add(n,2)")["decision"], "inconclusive")
                else:
                    with self.assertRaises(edits.Unresolved):
                        self.pending("add(n,2)")

    def test_all_scope_discovers_packages_running_imported_tests(self):
        # Reconstruct all five H1 layouts (direct, transitive, both tests imported,
        # local untaken edge, local indirect untaken edge) plus an unrelated import control.
        base = {
            "rate.pep": (
                "module rate\n"
                "fn price(n:u32)->u32!{}=n\n"
                "fn unrelated()->u32!{}=1\n"
                "fn test_rate()->bool!{}=eq(price(0),0)\n"
            ),
            "main.pep": (
                "module app\nuse rate\n"
                "fn main(n:u32)->u32!{}=price(n)\n"
                "fn test_local()->bool!{}=true\n"
            ),
            "irrelevant.pep": (
                "module irrelevant\n"
                "fn only_helper()->u32!{}=2\n"
                "fn test_irrelevant()->bool!{}=eq(only_helper(),2)\n"
            ),
        }
        for layout in (
            "direct",
            "transitive",
            "both_imported",
            "local_edge",
            "local_indirect_edge",
        ):
            with tempfile.TemporaryDirectory(prefix="PePoLa h1 ") as tmp:
                folder = Path(tmp)
                files = dict(base)
                indirect = layout in ("transitive", "local_indirect_edge")
                imports = "use bridge\n" if indirect else "use rate\n"
                if indirect:
                    files["bridge.pep"] = (
                        "module bridge\nuse rate\nfn relay()->u32!{}=price(0)\n"
                    )
                if layout == "both_imported":
                    files["aux.pep"] = (
                        "module aux\nfn local()->u32!{}=11\n"
                        "fn test_cheap()->bool!{}=eq(local(),11)\n"
                    )
                    imports += "use aux\n"
                    helper = ""
                elif layout in ("local_edge", "local_indirect_edge"):
                    callee = "relay()" if indirect else "price(0)"
                    helper = (
                        "fn always()->bool!{}=true\n"
                        f"fn test_cheap()->bool!{{}}=if(true,always(),eq({callee},0))\n"
                    )
                else:
                    helper = "fn test_cheap()->bool!{}=eq(main(),11)\n"
                files["other.pep"] = "module other\n" + imports + "fn main()->u32!{}=11\n" + helper
                for name, body in files.items():
                    (folder / name).write_bytes(body.encode())
                # Manually declaring other.pep as a root must fail because its main does not reach price.
                bad_root = {
                    "file": "rate.pep",
                    "entry": "price",
                    "path": [],
                    "scope": "all",
                    "roots": [
                        {"file": "main.pep", "cases": [{"args": ["1"], "expect": "2"}]},
                        {"file": "other.pep", "cases": [{"args": [], "expect": "11"}]},
                    ],
                }
                with self.subTest(layout=layout, check="explicit_other"), self.assertRaisesRegex(
                    edits.Invalid, "no main reaching"
                ):
                    edits.review(folder, bad_root, TOOL)
                # Discovery must find only main.pep as required and include other.pep under test_only.
                for budget, expected_decision in ((10, "inconclusive"), (11, "propose")):
                    with self.subTest(layout=layout, budget=budget):
                        req = {
                            "file": "rate.pep",
                            "entry": "price",
                            "path": [],
                            "scope": "all",
                            "fuel": budget,
                            "roots": [
                                {"file": "main.pep", "cases": [{"args": ["1"], "expect": "2"}]}
                            ],
                        }
                        info = edits.review(folder, req, TOOL)
                        self.assertEqual(info["discovery"]["required"], ["main.pep"])
                        self.assertIn("other.pep", info["discovery"]["test_only"])
                        self.assertIn("rate.pep", info["discovery"]["test_only"])
                        self.assertNotIn("irrelevant.pep", info["discovery"]["test_only"])
                        verdict = edits.review(
                            folder,
                            dict(
                                req,
                                base=info["base"],
                                before=info["before"],
                                candidates=["mul(n,2)"],
                            ),
                            TOOL,
                        )
                        self.assertEqual(verdict["decision"], expected_decision)
                        if budget == 10:
                            self.assertNotIn("source", verdict)
                            self.assertEqual(verdict["reports"]["0"]["status"], "inconclusive")

    def test_unrelated_import_without_reaching_test_is_not_added_to_test_only(self):
        with tempfile.TemporaryDirectory(prefix="PePoLa h1-ctrl ") as tmp:
            folder = Path(tmp)
            (folder / "rate.pep").write_text(
                "module rate\nfn price(n:u32)->u32!{}=n\n"
                "fn fee()->u32!{}=5\n"
                "fn test_fee()->bool!{}=eq(fee(),5)\n",
                encoding="utf-8",
            )
            (folder / "main.pep").write_text(
                "module app\nuse rate\nfn main(n:u32)->u32!{}=price(n)\n"
                "fn test_app()->bool!{}=eq(main(0),0)\n",
                encoding="utf-8",
            )
            (folder / "bystander.pep").write_text(
                "module bystander\nuse rate\nfn main()->u32!{}=fee()\n"
                "fn test_bystander()->bool!{}=eq(main(),5)\n",
                encoding="utf-8",
            )
            req = {
                "file": "rate.pep",
                "entry": "price",
                "path": [],
                "scope": "all",
                "roots": [],
            }
            scan = edits.review(folder, req, TOOL)["discovery"]
            self.assertEqual(scan["required"], ["main.pep"])
            self.assertEqual(scan["test_only"], [])

    def test_no_main_imported_test_sibling_and_incomplete_baseline_sibling(self):
        with tempfile.TemporaryDirectory(prefix="PePoLa h1-nomain ") as tmp:
            folder = Path(tmp)
            (folder / "rate.pep").write_text(
                "module rate\nfn price(n:u32)->u32!{}=n\n"
                "fn test_rate()->bool!{}=eq(price(0),0)\n",
                encoding="utf-8",
            )
            (folder / "main.pep").write_text(
                "module app\nuse rate\nfn main(n:u32)->u32!{}=price(n)\n"
                "fn test_app()->bool!{}=true\n",
                encoding="utf-8",
            )
            # Sibling has no main() and no local test reaching price; it only imports rate.
            (folder / "suite_only.pep").write_text(
                "module suite_only\nuse rate\nfn helper()->u32!{}=11\n"
                "fn test_helper()->bool!{}=eq(helper(),11)\n",
                encoding="utf-8",
            )
            # At fuel=8 even the baseline sibling suite (9 steps) cannot complete -> inconclusive.
            for budget, expected in ((8, "inconclusive"), (10, "inconclusive"), (11, "propose")):
                with self.subTest(budget=budget):
                    req = {
                        "file": "rate.pep",
                        "entry": "price",
                        "path": [],
                        "scope": "all",
                        "fuel": budget,
                        "roots": [
                            {"file": "main.pep", "cases": [{"args": ["1"], "expect": "2"}]}
                        ],
                    }
                    info = edits.review(folder, req, TOOL)
                    self.assertEqual(info["discovery"]["required"], ["main.pep"])
                    self.assertIn("suite_only.pep", info["discovery"]["test_only"])
                    verdict = edits.review(
                        folder,
                        dict(
                            req,
                            base=info["base"],
                            before=info["before"],
                            candidates=["mul(n,2)"],
                        ),
                        TOOL,
                    )
                    self.assertEqual(verdict["decision"], expected)

    def test_preview_inconsistent_with_its_own_source_id(self):
        original = edits.Tool.call

        def changed(tool, directory, *args, **kwargs):
            row = original(tool, directory, *args, **kwargs)
            if args[0] == "preview":
                row["source"] = row["source"].replace("=0\n", "=add(n,2)\n")
            return row

        with patch.object(edits.Tool, "call", changed), self.assertRaises(edits.Unresolved):
            self.compare("0")

    def test_stale_or_incomplete_preview_never_breaks_a_tie(self):
        original = edits.Tool.call

        def changed(tool, directory, *args, **kwargs):
            if args[0] == "preview" and args[-1] == "0":
                return original(tool, directory, *args[:-1], "add(n,2)", **kwargs)
            if args[0] == "preview" and args[-1] == "add(2,n)":
                return {"ok": False, "code": "P001"}
            if args[0] == "preview" and args[-1] == "add(n, 2)":
                return original(tool, directory, *args[:-1], "true", **kwargs)
            return original(tool, directory, *args, **kwargs)

        with patch.object(edits.Tool, "call", changed):
            for options in (["0"], ["add(n,2)", "add(2,n)"], ["add(2,n)", "add(n, 2)"]):
                with self.assertRaises(edits.Unresolved):
                    self.compare(*options)

    def test_second_caller_and_splice(self):
        for options in (["2", "add(n,2)"], ["add(n,2)", "2"]):
            answer = self.compare(*options)
            self.assertEqual(answer["decision"], "propose")
            self.assertEqual(answer["choice"], options.index("add(n,2)"))
            self.assertEqual(
                answer["source"], RATE.replace("\n", "\r\n").replace("add( n,1 )", "add(n,2)")
            )
            wrong = answer["reports"][str(options.index("2"))]["roots"]
            self.assertEqual([r["status"] for r in wrong], ["samples_passed", "counterexample"])
            self.assertEqual(wrong[1]["counterexample"]["actual"], "3")
            right = answer["reports"][str(answer["choice"])]["roots"]
            self.assertEqual(right[1]["status"], "proved_within_scope")
            self.assertEqual(answer["reports"]["original"]["status"], "counterexample")

    def test_notation_duplicate_and_ambiguity(self):
        row = self.compare("add(n,2)", " add(n,2) ", "add( n,1 )")
        self.assertEqual(row["decision"], "propose")
        self.assertEqual(row["reports"]["1"]["same_as"], "0")
        self.assertEqual(row["reports"]["2"]["same_as"], "original")
        self.req["roots"].pop()
        self.assertEqual(self.compare("add(n,2)", "2")["decision"], "ambiguous")
        row = self.compare("n", "1", "true")
        self.assertEqual((row["decision"], row["reports"]["2"]["status"]), ("none", "invalid"))
        self.assertNotIn("source", row)

    def test_mixed_domains_follow_the_caller_signature(self):
        self.write(
            "main.pep",
            "module app\nuse rate\n"
            "fn main(z:bool,a:u32)->u32!{}=if(z,price(a),0)\n"
            "fn test_zero()->bool!{}=eq(main(false,1),0)\n",
        )
        table = [
            {"args": [flag, str(n)], "expect": str(n + 2 if flag == "true" else 0)}
            for flag in ("true", "false")
            for n in (2, 1)
        ]
        root = {"file": "main.pep", "cases": table, "domain": ["bool", [1, 2]]}
        self.req["roots"] = [root]
        result = self.compare("3", "add(n,2)")
        self.assertEqual(result["choice"], 1)
        self.assertEqual(result["reports"]["1"]["status"], "proved_within_scope")
        self.assertEqual(
            result["reports"]["0"]["roots"][0]["counterexample"]["args"], ["true", "2"]
        )
        self.write(
            "main.pep",
            "module app\nuse rate\nfn main(a:u32,z:bool)->u32!{}=if(z,price(a),0)\n",
        )
        with self.assertRaises(edits.Invalid):
            self.pending("add(n,2)")

    def test_adjacent_declarations_splice_without_merging_tokens(self):
        # M1: replacing an expression directly before `fn` must separate word/numeric endings
        # while leaving punctuation endings and all bytes outside the span unchanged.
        for gap in ("", "\n"):
            src = f"module app\nfn main(n:u32)->u32!{{}}=add(n,1){gap}fn test_id()->bool!{{}}=eq(main(2),2)\n"
            self.write("app.pep", src)
            self.req = {
                "file": "app.pep",
                "entry": "main",
                "path": [],
                "roots": [{"file": "app.pep", "cases": [{"args": ["2"], "expect": "2"}]}],
            }
            for options, expected_source in (
                (["n"], src.replace("add(n,1)", "n" if gap else "n ")),
                (["n "], src.replace("add(n,1)", "n" if gap else "n ")),
                (["add(n,0)", "3"], src.replace("add(n,1)", "add(n,0)")),
            ):
                with self.subTest(gap=repr(gap), options=options):
                    answer = self.compare(*options)
                    self.assertEqual(answer["decision"], "propose")
                    self.assertEqual(answer["choice"], 0)
                    self.assertEqual(answer["source"], expected_source)
                    if len(options) == 2:
                        self.assertEqual(answer["reports"]["1"]["status"], "counterexample")

    def test_parameter_declaration_order_survives_cli_json_key_sorting(self):
        # S3: CLI JSON sorts object keys, so input_order and contexts[*].parameters must
        # expose exact declaration order explicitly across both Python and CLI interfaces.
        self.write(
            "main.pep",
            "module app\nfn main(z:bool,a:u32)->bool!{}=if(z,eq(a,1),false)\n"
            "fn test_one()->bool!{}=main(true,1)\n",
        )
        req = {
            "file": "main.pep",
            "entry": "main",
            "path": [],
            "roots": [
                {
                    "file": "main.pep",
                    "cases": [{"args": ["true", "1"], "expect": "true"}],
                }
            ],
        }
        py = edits.review(self.folder, req, TOOL, full=True)
        proc = subprocess.run(
            [sys.executable, "-B", edits.__file__, self.folder, "--tool", TOOL, "--full"],
            input=edits.encoded(req),
            capture_output=True,
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli = json.loads(proc.stdout)
        expected_params = [{"name": "z", "type": "bool"}, {"name": "a", "type": "u32"}]
        for view in (py, cli):
            self.assertEqual(view["slot"]["input_order"], ["z", "a"])
            self.assertEqual(view["contexts"]["main.pep"]["parameters"], expected_params)
        self.assertEqual(list(cli["slot"]["inputs"].keys()), ["a", "z"])

    def test_boolean_domain_rejects_aliases_missing_rows_and_overflow(self):
        valid = [{"args": [a], "expect": a} for a in ("false", "true")]
        base = {"file": "main.pep", "cases": valid, "domain": ["bool"]}
        edits.validate_cases(base)
        for domain in (
            ["BOOL"],
            ["true"],
            [True],
            [None],
            [["false", "true"]],
            [["bool"]],
            ["bool"] * 64,
            ["bool", [0, 2**32 - 1]],
        ):
            with self.subTest(domain=domain), self.assertRaises(edits.Invalid):
                edits.validate_cases(dict(base, domain=domain))
        for flag in ("0", "1", "True", "true ", "false"):
            with self.subTest(flag=flag), self.assertRaises(edits.Invalid):
                edits.validate_cases(
                    dict(base, cases=[valid[0], {"args": [flag], "expect": "true"}])
                )

    def test_native_and_finite_domain(self):
        self.req["roots"] = self.req["roots"][1:]
        row = self.compare("add(n,2)", native=True)
        self.assertEqual(row["decision"], "propose")
        correct = row["reports"]["0"]["roots"][0]
        self.assertEqual([b["opt"] for b in correct["native_builds"]], ["0", "2"])
        self.assertEqual(correct["cases"], 3)
        self.assertEqual(correct["status"], "proved_within_scope")

    def test_only_imported_tests_and_unvisited_arm(self):
        self.write(
            "main.pep", "module app\nuse rate\nfn main(n:u32)->u32!{}=if(eq(n,0),2,price(n))\n"
        )
        self.write("rate.pep", RATE + "\nfn test_rate()->bool!{}=eq(price(0),2)\n")
        self.req["roots"].pop()
        row = self.compare("2")
        self.assertEqual(row["decision"], "inconclusive")
        check = row["reports"]["0"]["roots"][0]
        self.assertTrue(check["tests"]["ok"])
        self.assertFalse(check["covered"])
        self.write("rate.pep", RATE)
        self.assertEqual(self.compare("2")["decision"], "inconclusive")

    def test_counterexample_reports_its_own_coverage(self):
        for broken, expected in [("div(1,n)", False), ("fold(500,j,x,1,add(x,1))", None)]:
            self.write(
                "main.pep",
                "module app\nuse rate\nfn main(n:u32)->u32!{}=if(eq(n,0),"
                + broken
                + ",price(n))\nfn test_entry()->bool!{}=eq(main(1),3)\n",
            )
            self.req["roots"] = [{"file": "main.pep", "cases": cases([2, 3])}]
            result = self.compare("add(n,2)")
            root = result["reports"]["0"]["roots"][0]
            self.assertTrue(root["covered"])
            self.assertIs(root["counterexample"]["slot_visited"], expected)
            if expected is False:
                self.assertEqual(root["counterexample"]["trap"], "trap.divide_zero")
                self.assertEqual(root["counterexample"]["failure_at"]["symbol"], "main")
                self.assertEqual(root["counterexample"]["failure_at"]["path"], [1])

    def test_no_obligation_and_budget_are_unresolved(self):
        self.req["roots"].pop()
        self.req["roots"][0]["cases"] = []
        self.assertEqual(self.compare("add(n,2)")["decision"], "inconclusive")
        self.req["roots"][0]["cases"] = cases([2])
        self.req["fuel"] = 0
        row = self.compare("add(n,2)")
        self.assertEqual(row["decision"], "inconclusive")
        self.assertFalse(row["reports"]["0"]["roots"][0]["tests"]["complete"])

    def test_scene(self):
        for name in ("motion.pep", "main.pep"):
            shutil.copyfile(ROOT / "examples" / "scene" / name, self.folder / name)
        self.req = {
            "file": "motion.pep",
            "entry": "advance",
            "path": [0],
            "roots": [
                {
                    "file": "main.pep",
                    "cases": [{"args": ["4", "0.5"], "expect": "vec3(5.0,2.0,1.0)"}],
                }
            ],
        }
        row = self.compare("mode(paused)", "state")
        self.assertEqual(row["decision"], "keep")
        check = row["reports"]["0"]["roots"][0]
        self.assertTrue(check["preflight"])
        self.assertEqual(check["counterexample"]["actual"], "vec3(1.0,2.0,3.0)")
        self.assertEqual(
            [t["symbol"] for t in check["tests"]["tests"] if not t["ok"]],
            ["test_position", "test_stop"],
        )
        self.assertNotIn("source", row)

    def test_buffer(self):
        shutil.copyfile(ROOT / "examples/buffer.pep", self.folder / "buffer.pep")
        self.req = {
            "file": "buffer.pep",
            "entry": "replace",
            "path": [2, 1, 2],
            "roots": [{"file": "buffer.pep", "cases": [{"args": ["1", "7"], "expect": "11"}]}],
        }
        row = self.compare("write(v,i,38)", "write(v,i,42)", "freeze(buf)")
        self.assertEqual(row["reports"]["2"]["error"]["code"], "R001")
        self.assertEqual(row["reports"]["2"]["status"], "invalid")
        self.assertEqual(row["decision"], "keep")
        self.assertEqual(row["slot"]["bindings"]["buf"]["access"], "locked")
        check = row["reports"]["0"]["roots"][0]
        self.assertTrue(check["tests"]["ok"])
        self.assertEqual(check["counterexample"]["actual"], "42")

    def test_changed_caller_settings_and_oracle(self):
        request = self.pending("add(n,2)")
        for override in ({"before": "0"}, {"fuel": 5}, {"roots": self.req["roots"][:1]}):
            with self.assertRaises(edits.Invalid):
                edits.review(self.folder, {**request, **override}, TOOL)
        with self.assertRaises(edits.Invalid):
            edits.review(self.folder, request, TOOL, native=True)
        self.write("late.pep", LATE + "\n")
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            edits.review(self.folder, request, TOOL)

    def test_changed_project_alias(self):
        # Identical contents make path identity the only way to catch the change.
        for name in ("first", "second"):
            project = self.folder / name / "project"
            project.mkdir(parents=True)
            for path in self.folder.glob("*.pep"):
                shutil.copyfile(path, project / path.name)
        link = self.folder / "alias"

        def point_to(name):
            if os.name == "nt":
                # Directory junctions do not require Developer Mode. Only fixed
                # relative names are sent to cmd, in this disposable directory.
                shell = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
                subprocess.run(
                    [shell, "/d", "/c", "mklink", "/J", "alias", name],
                    cwd=self.folder, check=True, timeout=10, capture_output=True,
                )
            else:
                link.symlink_to(self.folder / name, target_is_directory=True)
            self.assertEqual(link.resolve(strict=True), (self.folder / name).resolve())
            self.assertFalse(edits.real_directory(link))
            with self.assertRaises(edits.Invalid):
                edits.snapshot(link)

        point_to("first")
        with self.assertRaisesRegex(edits.Invalid, "real directory"):
            edits.review(link, self.req, TOOL)
        project = link / "project"
        info = edits.review(project, self.req, TOOL)
        req = dict(self.req, base=info["base"], before=info["before"], candidates=["add(n,2)"])
        original = edits.compare

        def repoint(*args):
            result = original(*args)
            if os.name == "nt":
                link.rmdir()
            else:
                link.unlink()
            point_to("second")
            return result

        with patch.object(edits, "compare", repoint), self.assertRaises(edits.Unresolved):
            edits.review(project, req, TOOL)

    def test_caller_limit_only_for_longer_candidate(self):
        self.req["roots"] = self.req["roots"][:1]
        header = APP.replace("use rate", "use rate\nuse aa\nuse bb\nuse dd")
        self.write("main.pep", header.ljust(65535))
        for module in ("aa", "bb", "dd"):
            self.write(
                module + ".pep", f"module {module}\nfn value_{module}()->u32!{{}}=0\n".ljust(65535)
            )
        # 4 * 65535 leaves only four bytes for rate. Reduce the last pad
        # by the rate size so the original package has four bytes free.
        size = (self.folder / "rate.pep").stat().st_size
        self.write("dd.pep", "module dd\nfn value_dd()->u32!{}=0\n".ljust(65535 - size))
        result = self.compare("add(n,2)", "add(add(n,1),1)")
        self.assertEqual(result["reports"]["0"]["status"], "samples_passed")
        self.assertEqual(result["reports"]["1"]["status"], "inconclusive")
        self.assertIn("L001", result["reports"]["1"]["reason"])
        self.assertEqual(result["decision"], "inconclusive")

    def test_change_during_check_never_accepted(self):
        request = self.pending("add(n,2)")
        real = edits.compare

        def conflict(*args):
            row = real(*args)
            self.write("late.pep", LATE.replace("1)", "2)"))
            return row

        with patch.object(edits, "compare", conflict), self.assertRaises(edits.Unresolved):
            edits.review(self.folder, request, TOOL)
        self.assertEqual((self.folder / "late.pep").read_text(), LATE.replace("1)", "2)"))

    def test_scalar_aliases_and_impossible_answers(self):
        self.req["roots"] = self.req["roots"][:1]
        for value in (" 0 ", "00", "+0", "1_000", "4294967296"):
            for field in ("args", "expect"):
                with self.subTest(value=value, field=field), self.assertRaises(edits.Invalid):
                    case = {"args": ["1"], "expect": "3"}
                    case[field] = [value] if field == "args" else value
                    self.req["roots"][0]["cases"] = cases([2]) + [case]
                    self.pending("add(n,2)")

    def test_malformed_domains_and_requests(self):
        for change in (
            {"path": [True]},
            {"path": [-1]},
            {"path": [0] * 64},
            {"fuel": -1},
            {"file": "../x.pep"},
            {"entry": "test_override"},
            {"file": "."},
            {"roots": []},
            {"roots": self.req["roots"] * 2},
            {"unknown": 1},
            {"before": "bad"},
            {"base": "x", "before": "x", "candidates": []},
            {"roots": [{"file": "main.pep", "cases": cases([1, 2]), "domain": [[1, 2]]}]},
            {"roots": [{"file": "main.pep", "cases": cases([1, 2]), "domain": [[0, 2]]}]},
            {"roots": [{"file": "main.pep", "cases": cases([1]) * 2}]},
            {"roots": [{"file": "main.pep", "cases": cases([1]), "domain": [[0, 2**32 - 1]]}]},
        ):
            with self.subTest(change=change), self.assertRaises(edits.Invalid):
                edits.validate({**self.req, **change})

    def test_unrelated_and_shadowed(self):
        self.write("late.pep", "module late\nfn main(n:u32)->u32!{}=n\n")
        with self.assertRaises(edits.Invalid):
            self.pending("2")
        self.req["roots"].pop()
        self.write("math.pep", RATE.replace("module rate", "module math"))
        self.write("main.pep", "module app\nuse math\nfn main(n:u32)->u32!{}=n\n")
        self.req["file"] = "math.pep"
        with self.assertRaises(edits.Invalid):
            self.pending("2")

    def test_file_kinds(self):
        link = self.folder / "link.pep"
        link.mkdir()
        with self.assertRaises(edits.Invalid):
            edits.snapshot(self.folder)
        link.rmdir()
        link.hardlink_to(self.folder / "rate.pep")
        with self.assertRaises(edits.Invalid):
            edits.snapshot(self.folder)
        link.unlink()
        if os.name != "nt":
            link.symlink_to("rate.pep")
            with self.assertRaises(edits.Invalid):
                edits.snapshot(self.folder)
            link.unlink()
            os.mkfifo(link)
            with self.assertRaises(edits.Invalid):
                edits.snapshot(self.folder)
            link.unlink()
        self.assertEqual(len(edits.snapshot(self.folder)), 3)

    def test_bad_preview_is_not_a_losing_vote(self):
        original = edits.Tool.call

        def stale(tool, directory, *args, **options):
            if args[0] == "preview" and args[-1] == "1":
                return {"ok": False, "code": "V001", "message": "the graph was changed"}
            return original(tool, directory, *args, **options)

        with patch.object(edits.Tool, "call", stale):
            row = self.compare("add(n,2)", "1")
        self.assertEqual(row["decision"], "inconclusive")
        self.assertNotIn("source", row)

    def test_shared_type_spelling(self):
        self.write(
            "rate.pep", "module rate\nstruct token(n:u32)\nfn price(n:u32)->token!{}=token(n)\n"
        )
        self.write(
            "other.pep", "module other\nstruct token(n:bool)\nfn other_flag()->bool!{}=true\n"
        )
        self.write(
            "main.pep",
            "module app\nuse rate\nuse other\n"
            "fn main(n:u32)->u32!{}=field(price(n),n)\n"
            "fn test_old()->bool!{}=eq(main(1),1)\n",
        )
        self.req["roots"] = [{"file": "main.pep", "cases": cases([0, 1, 2])}]
        result = self.compare("token(2)")
        self.assertEqual(result["decision"], "keep")

    def test_wrong_case_import_is_rejected(self):
        (self.folder / "rate.pep").rename(self.folder / "Rate.pep")
        self.req.update(file="main.pep", entry="main", roots=self.req["roots"][:1])
        with self.assertRaises(edits.Invalid):
            self.pending("2")

    def test_coverage_exhausted_only_on_alternative(self):
        self.req.update(fuel=20, roots=self.req["roots"][:1])
        row = self.compare("add(n,2)", "fold(100,j,x,0,add(x,1))")
        self.assertEqual(row["decision"], "inconclusive")
        self.assertEqual(row["reports"]["0"]["status"], "samples_passed")
        self.assertNotIn("source", row)

    def test_executor_timeout(self):
        with patch.object(edits, "TIMEOUT", 0), self.assertRaises(edits.Unresolved):
            self.pending("2")

    def test_source_splices_are_raw_byte_offsets(self):
        row = self.compare("add(n,2)")
        lo, hi = row["slot"]["source_span"]
        self.assertEqual((self.folder / "rate.pep").read_bytes()[lo:hi], b"add( n,1 )")
        self.assertEqual(row["source"].encode().count(b"\r\n"), 2)

    def test_public_shortcut_and_constant(self):
        self.write("rate.pep", "module rate\nfn price(n:u32)->u32!{}=n\n")
        self.write(
            "main.pep",
            APP.split("fn test_")[0] + "fn test_limit()->bool!{}=eq(main(100),100)\n"
            "fn test_over()->bool!{}=eq(main(101),100)\n",
        )
        root = self.req["roots"][0]
        self.req["roots"] = [root]
        root.update(
            domain=[[98, 125]],
            cases=[{"args": [str(n)], "expect": str(min(n, 100))} for n in range(98, 126)],
        )
        row = self.compare("if(eq(n,101),100,n)", "0", "if(lt(100,n),100,n)")
        self.assertEqual((row["decision"], row["choice"]), ("propose", 2))
        self.assertEqual(row["reports"]["2"]["status"], "proved_within_scope")
        shortcut = row["reports"]["0"]["roots"][0]
        self.assertTrue(shortcut["tests"]["ok"])
        self.assertEqual(shortcut["counterexample"]["args"], ["102"])
        self.assertEqual(row["reports"]["1"]["roots"][0]["counterexample"]["args"], ["98"])
        del root["domain"]
        root["cases"] = [{"args": ["125"], "expect": "100"}]
        single = self.compare("if(eq(n,101),100,n)")
        self.assertEqual(single["decision"], "none")
        self.assertEqual(single["reports"]["0"]["roots"][0]["counterexample"]["actual"], "125")

    def test_evaluation_order_traps_branches_and_fuel(self):
        # Division and subtraction would both trap. Only the left operand may run.
        self.write(
            "order.pep",
            "module order\n"
            "fn main(n:u32)->bool!{}=if(eq(n,0),lt(div(1,n),sub(n,1)),"
            "if(eq(n,1),lt(sub(0,n),div(3,0)),let(a,sub(n,1),let(b,div(8,n),lt(b,a)))))\n"
            "fn test_eq()->bool!{}=eq(main(2),false)\n",
        )
        tool = edits.Tool(TOOL, time.monotonic() + edits.TIMEOUT)
        runs = []
        for n, steps, code, path, value in (
            (0, 8, "trap.divide_zero", [1, 0], None),
            (1, 12, "trap.overflow", [2, 1, 0], None),
            (2, 19, None, None, "false"),
            (3, 19, None, None, "false"),  # equal after both bindings
            (4, 19, None, None, "true"),
        ):
            for fuel in (0, steps - 1, steps):
                argv = ("--fuel", str(fuel), "--", str(n))
                actual = tool.call(self.folder, "run", "order.pep", "--trace", *argv)
                self.assertEqual(actual["steps"], fuel)
                self.assertEqual(actual.get("code"), code if fuel == steps else "L001")
                self.assertEqual(actual.get("value"), value if fuel == steps else None)
                if fuel == steps:
                    self.assertEqual(actual.get("path"), path)
                    entries = [e["path"] for e in actual["events"] if e["event"] == "enter"]
                    self.assertEqual(len(entries), steps)
                    if n >= 2:
                        self.assertEqual(entries.count([2, 2, 1]), 1)
                        self.assertEqual(entries.count([2, 2, 2, 1]), 1)
                    else:
                        self.assertNotIn(path[:-1] + [1], entries)
                runs.append((argv, actual))
        for opt in ("0", "2"):
            exe = self.folder / ("checking" + opt + (".exe" if os.name == "nt" else ""))
            tool.checked(
                self.folder,
                "build",
                "order.pep",
                "--target",
                edits.NATIVE_TARGET,
                "--opt",
                opt,
                "-o",
                str(exe),
            )
            for argv, expected in runs:
                row = tool.call(self.folder, *argv, binary=exe)
                for field in (
                    "source_id",
                    "ok",
                    "type",
                    "symbol",
                    "value",
                    "steps",
                    "code",
                    "path",
                    "span",
                    "source_span",
                    "stage",
                ):
                    self.assertEqual(row.get(field), expected.get(field), (argv, opt, field))

    def test_disagreeing_native_type_blocks(self):
        self.req["roots"] = self.req["roots"][:1]
        original = edits.Tool.call

        def mismatch(tool, directory, *args, **options):
            row = original(tool, directory, *args, **options)
            if options.get("binary") and row.get("value") == "2":
                row["type"] = "i32"
            return row

        with patch.object(edits.Tool, "call", mismatch):
            row = self.compare("add(n,2)", native=True)
        self.assertEqual(row["decision"], "inconclusive")
        self.assertIn("native disagreement", row["reports"]["0"]["roots"][0]["reasons"][0])
        self.assertNotIn("source", row)

    def run_cli(self, folder, request, *flags, expected=0):
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "verification/edits.py"),
                str(folder),
                "--tool",
                str(TOOL),
                *flags,
            ],
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=150,
            check=False,
        )
        self.assertEqual(process.returncode, expected, (process.stdout[:400], process.stderr[:400]))
        self.assertEqual(process.stderr, b"")
        return json.loads(process.stdout)

    def test_cli_import_repair_and_recheck(self):
        project = self.folder / "scene"
        project.mkdir()
        for file in ("motion.pep", "main.pep"):
            shutil.copyfile(ROOT / "examples/scene" / file, project / file)
        path = project / "motion.pep"
        original = path.read_bytes()
        wrong = original.replace(b"match(state,", b"match(mode(paused),")
        self.assertNotEqual(original, wrong)
        path.write_bytes(wrong)
        req = {
            "file": "motion.pep",
            "entry": "advance",
            "path": [0],
            "roots": [
                {
                    "file": "main.pep",
                    "cases": [{"args": ["2", "0.5"], "expect": "vec3(3.0,2.0,2.0)"}],
                }
            ],
        }
        packet = self.run_cli(project, req, "--native", "--full")
        self.assertEqual(packet["before"], "mode(paused)")
        self.assertEqual(packet["cases"], req["roots"])
        self.assertEqual(set(packet["files"]), {"motion.pep", "main.pep"})
        self.assertEqual(packet["contexts"]["main.pep"]["source_id"], packet["callers"]["main.pep"])
        update = dict(
            req, base=packet["base"], before=packet["before"], candidates=["state", "mode(stopped)"]
        )
        result = self.run_cli(project, update, "--native")
        self.assertEqual(result["decision"], "propose")
        self.assertEqual(result["choice"], 0)
        self.assertEqual(result["source"].encode(), original)
        self.assertEqual(path.read_bytes(), wrong)
        self.assertEqual(result["reports"]["0"]["status"], "samples_passed")
        self.assertEqual(len(result["reports"]["0"]["roots"][0]["native_builds"]), 2)
        self.assertEqual(result["reports"]["original"]["status"], "counterexample")
        path.write_bytes(original)
        stale = self.run_cli(project, update, "--native", expected=2)
        self.assertEqual(stale["decision"], "rejected")
        self.assertIn("stale", stale["error"])
        after = self.run_cli(project, req)
        keep = self.run_cli(
            project,
            dict(req, base=after["base"], before=after["before"], candidates=["mode(paused)"]),
        )
        self.assertEqual(keep["decision"], "keep")
        self.assertEqual(path.read_bytes(), original)

    def test_cli_allows_no_selection(self):
        self.req["roots"].pop()
        result = self.run_cli(self.folder, self.pending("2", "add(n,2)"), expected=1)
        self.assertEqual(result["decision"], "ambiguous")
        self.assertNotIn("source", result)
        result = self.run_cli(self.folder, self.pending("1", "n"), expected=1)
        self.assertEqual(result["decision"], "none")
        self.assertNotIn("source", result)
        self.req["roots"][0]["cases"] = []
        result = self.run_cli(self.folder, self.pending("add(n,2)"), expected=1)
        self.assertEqual(result["decision"], "inconclusive")
        self.assertNotIn("source", result)

    def test_cli_rejects_oversized_request(self):
        result = self.run_cli(
            self.folder, dict(self.req, unexpected="a" * edits.MAX_REQUEST), expected=2
        )
        self.assertEqual(result["decision"], "rejected")
        self.assertIn("oversize", result["error"])

    def test_finite_domain_two_dimensions(self):
        self.write(
            "main.pep",
            "module app\nuse rate\nfn main(n:u32,m:u32)->u32!{}=add(price(n),m)\n"
            "fn test_total()->bool!{}=eq(main(0,1),3)\n",
        )
        values = [
            {"args": [str(n), str(m)], "expect": str(n + m + 2)} for n in [3, 4] for m in [1, 2, 3]
        ]
        self.req["roots"] = [
            {"file": "main.pep", "domain": [[3, 4], [1, 3]], "cases": values[::-1]}
        ]
        result = self.compare("add(n,2)", "5")
        self.assertEqual(result["decision"], "propose")
        self.assertEqual(result["reports"]["0"]["status"], "proved_within_scope")
        self.req["roots"][0]["cases"][0] = {"args": ["5", "1"], "expect": "8"}
        with self.assertRaises(edits.Invalid):
            self.pending("add(n,2)")

    def test_cli_guards(self):
        for raw in ('{"path":[],"path":[]}', "[]", "{}", "{", '{"entry":NaN}'):
            p = subprocess.run(
                [sys.executable, "-B", str(ROOT / "verification/edits.py"), str(self.folder)],
                input=raw.encode(),
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(p.returncode, 2)
            self.assertEqual(json.loads(p.stdout)["decision"], "rejected")


if __name__ == "__main__":
    unittest.main()
