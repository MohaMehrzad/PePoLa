"""Diagnose and review imported edits without a supplied location."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import diagnose
import edits

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path(os.environ.get("PEPOLA_TEST_TOOL", edits.TOOL)).resolve()
MOTION = "vec3(3.0,2.0,2.0)"


def public(*pairs):
    return {"file": "main.pep", "cases": [{"args": args, "expect": want} for args, want in pairs]}


class DiagnoseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="PePoLa diagnosis ")
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.write(
            "main",
            "module app\nuse rates\nfn main(x:u32)->u32!{}=if(eq(x,0),0,cost(x))\nfn test_cost()->bool!{}=eq(main(2),6)\n",
        )
        self.write("rates", "module rates\nfn cost(x:u32)->u32!{}=mul(x,2)\n")
        self.request = public((["0"], "0"), (["2"], "6"), (["3"], "9"))

    def write(self, name, text):
        (self.path / (name + ".pep")).write_bytes(text.encode())

    def test_non_boolean_options_cannot_disclose_sources(self):
        for opts in ({"full": "false"}, {"brief": 1}):
            with self.assertRaises(edits.Invalid):
                self.inspect(**opts)

    def inspect(self, request=None, **kwargs):
        prior = edits.snapshot(self.path)
        report = diagnose.diagnose(
            self.path, self.request if request is None else request, TOOL, **kwargs
        )
        self.assertEqual(edits.snapshot(self.path), prior)
        return report

    def focus(self, revision, symbol="cost", path=()):
        return dict(self.request, revision=revision, focus={"symbol": symbol, "path": list(path)})

    def cli(self, data, expected, *flags):
        proc = subprocess.run(
            [sys.executable, "-B", diagnose.__file__, self.path, "--tool", TOOL, *flags],
            capture_output=True,
            input=data,
            check=False,
            timeout=30,
        )
        self.assertEqual(proc.returncode, expected, proc.stderr)
        return json.loads(proc.stdout)

    def test_brief_route_is_the_illustrated_case_not_the_whole_suite(self):
        before = edits.snapshot(self.path)
        short = self.cli(edits.encoded(self.request), 1, "--brief")
        normal = self.inspect()
        for key in ("case", "status", "checked", "total", "revision", "source_id"):
            self.assertEqual(short[key], normal[key])
        self.assertEqual(
            short["route"], ["main[] chose argument 2", "main[2] called cost in rates.pep"]
        )
        self.assertEqual(short["omitted"], 0)
        self.assertTrue({"functions", "calls", "sources", "trace"}.isdisjoint(short))
        self.assertEqual(self.inspect(self.focus(short["revision"]))["slot"]["before"], "mul(x,2)")
        self.assertEqual(edits.snapshot(self.path), before)

    def test_brief_preserves_incomplete_and_trap_status(self):
        self.write("main", "module app\nuse rates\nfn main(x:u32)->u32!{}=add(div(1,x),cost(x))\n")
        brief = self.inspect(brief=True)
        self.assertEqual((brief["status"], brief["route"], brief["omitted"]), ("trap", [], 0))
        self.assertEqual(brief["case"]["trap"]["code"], "trap.divide_zero")
        self.assertEqual(brief["case"]["trap"]["file"], "main.pep")
        with self.assertRaises(edits.Unresolved):
            self.inspect(dict(self.request, fuel=0), brief=True)
        with self.assertRaises(edits.Invalid):
            self.inspect(self.focus(brief["revision"]), brief=True)
        with self.assertRaises(edits.Invalid):
            self.inspect(brief=True, full=True)

    def test_brief_and_full_preserve_actual_trap_file_after_route_truncation(self):
        # S2: even after 12 branch choices omit the call to rates.pep from route,
        # case.trap keeps the actual file/span separately from expected.at and caller file.
        self.write(
            "main",
            "module app\nuse rates\nfn main(n:u32)->u32!{}=fold(13,i,x,0,if(eq(i,12),cost(n),x))\n",
        )
        self.write("rates", "module rates\nfn cost(n:u32)->u32!{}=div(4,n)\n")
        req = {
            "file": "main.pep",
            "cases": [
                {"args": ["0"], "trap": "trap.divide_zero", "at": {"symbol": "main", "path": []}}
            ],
        }
        brief = self.cli(edits.encoded(req), 1, "--brief")
        full = self.cli(edits.encoded(req), 1, "--full")
        self.assertGreater(brief["omitted"], 0)
        for view in (brief, full):
            self.assertEqual(view["status"], "trap")
            self.assertEqual(view["file"], "main.pep")
            self.assertNotIn("at", view["case"])
            self.assertEqual(view["case"]["expected"]["at"], {"symbol": "main", "path": []})
            self.assertEqual(
                view["case"]["trap"],
                {
                    "code": "trap.divide_zero",
                    "file": "rates.pep",
                    "symbol": "cost",
                    "path": [],
                    "source_span": [36, 44],
                },
            )

    def test_brief_reports_only_a_bounded_prefix(self):
        for name in ("main.pep", "motion.pep"):
            shutil.copyfile(ROOT / "examples/scene" / name, self.path / name)
        request = public((["2", "0.5"], MOTION))
        brief = self.cli(edits.encoded(request), 0, "--brief")
        self.assertEqual(brief["status"], "samples_passed")
        self.assertIn("simulate[4,1] called clamp_f32 in built-in std/math.pep", brief["route"])
        self.assertEqual(len(brief["route"]), 12)
        self.assertEqual(brief["omitted"], 4)
        with patch.object(diagnose, "BRIEF_BYTES", 45):
            sample = self.inspect(request, brief=True)
        self.assertEqual(sample["route"], brief["route"][:1])
        self.assertEqual(sample["omitted"], 15)
        self.assertLessEqual(len(edits.encoded(sample["route"])), 45)
        long_run = public((["500", "0.5"], MOTION))
        self.assertEqual(self.cli(edits.encoded(long_run), 3, "--brief")["status"], "inconclusive")

    def test_expected_trap_and_work_are_distinct_from_actual_outcome(self):
        self.write("main", "module a\nfn main(n:u32)->u32!{}=div(4,n)")
        case = {
            "args": ["0"],
            "trap": "trap.divide_zero",
            "steps": 3,
            "at": {"symbol": "main", "path": []},
        }
        request = {"file": "main.pep", "cases": [case, {"args": ["2"], "expect": "2"}]}
        result = self.inspect(request)
        self.assertEqual(result["status"], "samples_passed")
        self.assertEqual(result["checked"], 2)
        case["trap"] = "trap.domain"
        self.assertEqual(result["case"]["expected"]["trap"], "trap.divide_zero")
        failed = self.inspect(request)
        self.assertEqual(failed["case"]["expected"]["trap"], "trap.domain")
        self.assertEqual(failed["case"]["trap"]["code"], "trap.divide_zero")
        self.assertEqual(failed["status"], "trap")

    def test_issue_to_proposal(self):
        self.write("unreferenced", "module unreferenced\nfn unrelated()->u32!{}=44\n")
        before = edits.snapshot(self.path)
        report = self.cli(edits.encoded(self.request), 1)
        self.assertEqual((report["status"], report["checked"], report["total"]), ("mismatch", 2, 3))
        self.assertEqual((report["case"]["index"], report["case"]["actual"]), (1, "4"))
        self.assertEqual(report["functions"]["cost"]["file"], "rates.pep")
        self.assertEqual(report["calls"], [{"from": "main", "to": "cost", "path": [2], "count": 1}])
        self.assertNotIn("sources", report)
        self.assertNotIn("review_request", report)
        second = self.focus(report["revision"], path=[1])
        request = self.cli(edits.encoded(second), 1)["review_request"]
        full = self.inspect(second, full=True)
        self.assertEqual(set(full["sources"]), {"main.pep", "rates.pep"})
        self.assertEqual(full["review_request"], request)
        self.assertEqual(request["before"], "2")
        self.assertEqual(full["slot"]["type"], "u32")
        outcome = edits.review(self.path, dict(request, candidates=["3", "4"]), TOOL)
        self.assertEqual((outcome["decision"], outcome["choice"]), ("propose", 0))
        self.assertEqual(
            outcome["source"], before["rates.pep"].decode().replace("mul(x,2)", "mul(x,3)")
        )
        self.assertEqual(edits.snapshot(self.path), before)

    def test_focus_needs_the_actual_spans_of_a_visited_expression(self):
        self.write("main", "module app\nfn main(n:u32)->u32!{}=add(div(1,n),99)\n")
        self.request = public((["0"], "99"))
        requested = self.focus(self.inspect()["revision"], "main", [1])
        original = edits.Tool.call

        def corrupt(tool, folder, *args, **kwargs):
            row = original(tool, folder, *args, **kwargs)
            if args[0] == "run":
                for event in row["events"]:
                    if event.get("path") == [0, 1]:
                        event["path"] = [1]
            return row

        with self.assertRaises(edits.Invalid):
            self.inspect(requested)
        with patch.object(edits.Tool, "call", corrupt), self.assertRaises(edits.Unresolved):
            self.inspect(requested)

    def test_review_payload_is_independent_of_the_illustrated_case(self):
        self.write("main", "module app\nfn main(n:u32)->u32!{}=div(1,n)\n")
        case = dict(args=["0"], trap="trap.divide_zero", at=dict(symbol="main", path=[]), steps=3)
        self.request = dict(file="main.pep", cases=[case])
        result = self.inspect(self.focus(self.inspect()["revision"], "main"), full=True)
        result["case"]["expected"]["at"]["path"].append(0)
        result["cases"][0]["args"][0] = "2"
        self.assertEqual(result["review_request"]["roots"], [self.request])

    def test_pass_is_not_complete_or_a_fault(self):
        self.request = public((["0"], "0"), (["2"], "4"))
        result = self.cli(edits.encoded(self.request), 0)
        self.assertEqual(
            (result["status"], result["checked"], result["case"]["index"]), ("samples_passed", 2, 0)
        )
        self.assertEqual(set(result["functions"]), {"main"})
        self.assertEqual(result["calls"], [])
        with self.assertRaisesRegex(edits.Invalid, "did not run"):
            self.inspect(self.focus(result["revision"]))
        with self.assertRaisesRegex(edits.Invalid, "did not run"):
            self.inspect(self.focus(result["revision"], "main", [2]))

    def test_discovery_does_not_silently_retarget_a_change(self):
        obj = self.focus(self.inspect()["revision"])
        self.cli(edits.encoded(dict(obj, fuel=999)), 2)
        self.cli(edits.encoded(dict(obj, cases=self.request["cases"][:-1])), 2)
        self.write("unused", "module unused\nfn seven()->u32!{}=7\n")
        self.assertIn("stale", self.cli(edits.encoded(obj), 2)["reason"])
        obj = self.focus(self.inspect()["revision"])
        self.write("rates", "module rates\nfn cost(x:u32)->u32!{}=mul(x,3)\n")
        with self.assertRaisesRegex(edits.Invalid, "stale"):
            self.inspect(obj)

    def test_current_scene_and_embedded_code(self):
        for file in ("main.pep", "motion.pep"):
            shutil.copyfile(ROOT / "examples/scene" / file, self.path / file)
        self.request = public((["2", "0.5"], MOTION))
        report = self.inspect()
        self.assertEqual(report["functions"]["advance"]["visits"], 2)
        self.assertTrue(report["functions"]["scale"]["embedded"])
        self.assertNotIn("body", report["functions"]["scale"])
        with self.assertRaisesRegex(edits.Invalid, "read only"):
            self.inspect(self.focus(report["revision"], "scale"))
        focused = self.inspect(self.focus(report["revision"], "advance", [0]))
        self.assertEqual(focused["slot"]["before"], "state")
        answer = edits.review(
            self.path, dict(focused["review_request"], candidates=["mode(paused)", "state"]), TOOL
        )
        self.assertEqual(answer["decision"], "keep")
        self.assertEqual(answer["reports"]["0"]["roots"][0]["tests"]["failed"], 2)
        long_run = public((["500", "0.5"], MOTION))
        row = self.cli(edits.encoded(long_run), 3)
        self.assertEqual(row["status"], "inconclusive")
        self.assertNotIn("review_request", row)

    def test_shared_spelling_through_transitive_imports(self):
        self.write(
            "main", "module app\nuse a\nuse b\nfn main(x:u32)->u32!{}=add(first(x),last(x))\n"
        )
        self.write("a", "module a\nuse left\nfn first(x:u32)->u32!{}=sum(x)\n")
        self.write("b", "module b\nuse right\nfn last(x:u32)->u32!{}=sum(x)\n")
        self.write("left", "module left\nfn sum(x:u32)->u32!{}=add(x,1)\n")
        self.write("right", "module right\nfn sum(x:u32)->u32!{}=add(x,2)\n")
        r = self.inspect()
        brief = self.inspect(brief=True)
        self.assertIn("first[] called left::sum in left.pep", brief["route"])
        self.assertIn("last[] called right::sum in right.pep", brief["route"])
        self.assertEqual(r["functions"]["left::sum"]["body"], "add(x,1)")
        self.assertEqual(r["functions"]["right::sum"]["body"], "add(x,2)")
        with self.assertRaisesRegex(edits.Invalid, "did not run"):
            self.inspect(self.focus(r["revision"], "sum"))
        packet = self.inspect(self.focus(r["revision"], "right::sum"))["review_request"]
        self.assertEqual(
            (packet["file"], packet["entry"], packet["before"]), ("right.pep", "sum", "add(x,2)")
        )

    def test_trap_and_insufficient_fuel(self):
        self.write("main", "module app\nuse rates\nfn main(x:u32)->u32!{}=add(div(1,x),cost(x))\n")
        r = self.inspect()
        self.assertEqual(r["status"], "trap")
        self.assertEqual(r["case"]["trap"]["code"], "trap.divide_zero")
        self.assertEqual(r["case"]["trap"]["path"], [0])
        self.assertEqual(set(r["functions"]), {"main"})
        result = self.cli(edits.encoded(dict(self.request, fuel=0)), 3)
        self.assertEqual(result["status"], "inconclusive")
        with self.assertRaises(edits.Unresolved), patch.object(edits, "TIMEOUT", 0):
            self.inspect()

    def test_compact_omits_a_whole_long_expression(self):
        self.write(
            "rates", "module rates\nfn cost(x:u32)->u32!{}=" + "add(0," * 39 + "x" + ")" * 39 + "\n"
        )
        row = self.inspect()
        self.assertTrue(row["functions"]["cost"]["body_omitted"])
        self.assertNotIn("body", row["functions"]["cost"])
        full = self.inspect(dict(self.request, revision=row["revision"]), full=True)
        self.assertGreater(len(full["functions"]["cost"]["body"]), 256)
        self.assertIn("trace", full)

    def test_input_is_exact(self):
        for data in (
            b"{}",
            b'{"file":"main.pep","file":"no.pep","cases":[]}',
            b"\xff",
            b" " * 262145,
        ):
            self.assertEqual(self.cli(data, 2)["status"], "rejected")
        for data in [
            dict(self.request, file="../main.pep"),
            dict(self.request, file=[]),
            public(),
            dict(self.request, focus={"symbol": "cost", "path": []}),
            dict(self.request, focus={"symbol": [], "path": [True]}, revision="x"),
            public((["2"], "6"), (["2"], "9")),
        ]:
            with self.assertRaises(edits.Invalid):
                self.inspect(data)

    def test_review_request_capacity(self):
        request = self.focus(self.inspect()["revision"])
        result = self.inspect(request)
        wire = edits.encoded(dict(result["review_request"], candidates=["0"])) + b"\n"
        self.assertEqual(
            len(wire) + result["candidate_array_bytes"] - len(b'["0"]'), edits.MAX_REQUEST
        )
        with patch.object(edits, "MAX_REQUEST", len(wire)):
            self.assertEqual(self.inspect(request)["candidate_array_bytes"], len(b'["0"]'))
        with (
            patch.object(edits, "MAX_REQUEST", len(wire) - 1),
            self.assertRaisesRegex(edits.Unresolved, "no space"),
        ):
            self.inspect(request)

    def test_focus_shares_the_original_deadline(self):
        # Stop before starting another inspection when discovery used the last unit of time.
        tool = edits.Tool(TOOL, 11.0)
        with (
            patch.object(diagnose.time, "monotonic", return_value=11.0),
            patch.object(subprocess, "run") as run,
        ):
            with self.assertRaisesRegex(edits.Unresolved, "deadline exceeded before focus"):
                diagnose.inspect_focus(self.path, {}, tool)
            run.assert_not_called()
        with (
            patch.object(diagnose.time, "monotonic", return_value=10.5),
            patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired("inspection", 0.5)
            ) as run,
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                diagnose.inspect_focus(self.path, {}, tool)
            self.assertEqual(run.call_args.kwargs["timeout"], 0.5)

    def test_mutation_during_trace(self):
        raw = edits.Tool.call

        def changed(tool, folder, *args, **kw):
            result = raw(tool, folder, *args, **kw)
            if args[0] == "run":
                self.write("rates", "module rates\nfn cost(x:u32)->u32!{}=mul(x,9)\n")
            return result

        with patch.object(edits.Tool, "call", changed), self.assertRaises(edits.Unresolved):
            diagnose.diagnose(self.path, self.request, TOOL)


if __name__ == "__main__":
    unittest.main()
