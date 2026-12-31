"""Negative controls on the recorded hardware plan and disposable archive inputs."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chips
import package
import pc_suite
import receipts
from evidence import strict_json, read_regular

ARM, INTEL = chips.ARM, chips.INTEL
RESULTS = package.CURRENT


def read(name):
    return json.loads((RESULTS / (name + ".json")).read_bytes())


class EvidenceTests(unittest.TestCase):
    def test_verify_actual_inventory_and_negative_controls(self):
        self.assertEqual(receipts.checked_receipts(RESULTS), 23)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for src in RESULTS.glob("*.json"):
                if src.stem != "allocations":
                    (root / src.name).write_bytes(src.read_bytes())
            with self.assertRaisesRegex(ValueError, "missing"):
                receipts.checked_receipts(root)
            (root / "allocations.json").write_text('{"key":true,"key":false}')
            with self.assertRaisesRegex(ValueError, "repeated"):
                receipts.checked_receipts(root)
        for content in (b'{"test":false,"test":true}', b'{"number":1e999}', b"NaN"):
            with self.assertRaises(ValueError):
                strict_json(content)

    def test_second_pc_observation_requires_the_same_payload_and_separate_run(self):
        snapshot, repeat = read("chips"), read("windows-repeat")
        receipts.check_repeat(snapshot, repeat)
        raw_copy = [
            {k: row[k] for k in ("index", "binary", "exit", "result")}
            for row in snapshot[INTEL]["runs"]
        ]
        extra_key = copy.deepcopy(raw_copy)
        extra_key[0]["result"] = {**extra_key[0]["result"], "extra": 1}
        for item in (
            snapshot[INTEL],
            dict(repeat, runs=raw_copy),
            dict(repeat, runs=extra_key),
            dict(repeat, processor="Intel other"),
            dict(repeat, archive="0" * 64),
            dict(repeat, runs=repeat["runs"][:-1]),
            dict(repeat, cleaned=False),
        ):
            with self.assertRaises(ValueError):
                receipts.check_repeat(snapshot, item)

    def test_cross_build_plan_compares_windows_kit_without_claiming_hardware_runs(self):
        import kit_checks

        report = read("chips")
        kit = read("windows-kit")["verified"]
        expected = kit_checks.build_results(kit, INTEL, report)
        keys = ("files", "bundle_sha256", "planned_cases", "compiler_cases", "compiler_sha256", "file_bytes")
        plan = copy.deepcopy(report)
        plan[INTEL] = {**{k: report[INTEL][k] for k in keys}, "executed": False}
        self.assertEqual(kit_checks.build_results(kit, INTEL, plan), expected)
        # Missing runs when executed=True, non-Intel processor on unexecuted plan, or stray runs
        # when executed=False must all fail cleanly with ValueError (never KeyError).
        for bad_kit, bad_report in (
            (dict(kit, processor="Apple M4 Pro"), plan),
            (kit, {**plan, INTEL: {**plan[INTEL], "runs": []}}),
            (kit, {**plan, INTEL: {**plan[INTEL], "executed": True}}),
        ):
            with self.assertRaises(ValueError):
                kit_checks.build_results(bad_kit, INTEL, bad_report)

    def test_incremental_session_and_fallback_receipts_cannot_be_omitted_or_mutated(self):
        base = {
            n: read(n)
            for n in (
                "allocations",
                "host",
                "hardening",
                "launcher",
                "powershell-transport",
                "agents",
                "corrective",
                "incremental",
                "stress",
            )
        }
        receipts.check_regressions(base)
        missing_sessions = copy.deepcopy(base)
        missing_sessions["incremental"]["session"] = []
        with self.assertRaisesRegex(ValueError, "incremental session inventory"):
            receipts.check_regressions(missing_sessions)
        changed_session = copy.deepcopy(base)
        changed_session["incremental"]["session"][1]["reused"]["tests"] = 0
        with self.assertRaisesRegex(ValueError, "incremental session row"):
            receipts.check_regressions(changed_session)
        malformed_session = copy.deepcopy(base)
        malformed_session["incremental"]["session"][26] = None
        with self.assertRaisesRegex(ValueError, "incremental session row"):
            receipts.check_regressions(malformed_session)
        changed_fallback = copy.deepcopy(base)
        changed_fallback["incremental"]["fallback"][2]["calls"] = []
        changed_fallback["incremental"]["fallback"][2]["reused"]["tests"] = 1
        with self.assertRaisesRegex(ValueError, "fallback invalidation"):
            receipts.check_regressions(changed_fallback)

    def test_value_receipts_need_each_mode_and_outcome(self):
        for defect in (
            "clone",
            "program",
            "histogram",
            "bool",
            "truncated",
            "leak",
            "observed",
            "omitted",
            "wrong_host",
            "size",
            "pc_length",
            "same_wrong_results",
            "pc_input",
            "pc_cleanup",
        ):
            rows = {
                n: read(n)
                for n in (
                    "chips",
                    "values",
                    "storage",
                    "windows-values",
                    "norms",
                    "windows-norms",
                    "allocations",
                )
            }
            pc = rows["windows-values"]
            if defect == "clone":
                pc["O2"] = pc["O0"]
            elif defect == "program":
                pc["O2"]["files"]["norm.exe"] = pc["O0"]["files"]["norm.exe"]
            elif defect == "histogram":
                pc["O2"]["exits"] = {"0": 1769}
            elif defect == "bool":
                pc["O0"]["cleaned"] = 1
            elif defect == "truncated":
                pc["O0"]["files"].pop("boundary.exe")
            elif defect == "leak":
                rows["allocations"]["programs"][-1]["live"] = 1
            elif defect == "observed":
                rows["values"]["leak_checks"][0]["observed_leaks"] = 1
            elif defect == "omitted":
                rows["values"]["leak_checks"] = []
            elif defect == "wrong_host":
                rows["storage"]["windows_executed"] = True
            elif defect == "size":
                rows["storage"]["extra_word_rejected"][INTEL] = "ok"
            elif defect == "pc_length":
                rows["windows-norms"]["native"].pop("O2")
            elif defect == "same_wrong_results":
                for side in ("norms", "windows-norms"):
                    rows[side]["results_sha256"] = "a" * 64
            elif defect == "pc_input":
                rows["windows-norms"]["input_sha256"] = "b" * 64
            elif defect == "pc_cleanup":
                rows["windows-norms"]["cleaned"] = 1
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                if defect == "leak":
                    receipts.check_regressions(rows)
                else:
                    receipts.check_values(rows)

    def test_altered_local_builds_are_rejected(self):
        for defect in ("wrong_scene", "wrong_frame", "bool_opt", "wrong_program", "missing_suite"):
            rows = {n: read(n) for n in ("chips", "kits", "windows-kit", "windows-control")}
            mac = rows["kits"]["mac_native_build"]
            if defect == "wrong_scene":
                mac["scene"]["steps"] -= 1
            elif defect == "wrong_frame":
                mac["frames"]["rows"] = 0
            elif defect == "bool_opt":
                mac["local_build"]["builds"][0]["optimization"] = False
            elif defect == "wrong_program":
                mac["local_build"]["builds"][0]["source_id"] = mac["scene"]["source_id"]
            elif defect == "missing_suite":
                mac["suite_sha256"] = "0" * 64
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                receipts.check_kits(rows, rows["kits"]["windows_receipt_sha256"])

    def test_changed_receiver_inputs_are_not_repaired(self):
        snapshot = read("chips")
        original = snapshot[INTEL]
        for i, key, value in (
            (2, "arguments", ["--json", chips.FRAME, "5"]),
            (1, "input", "AAAA"),
            (1, "extra", True),
            (0, "index", False),
        ):
            row = copy.deepcopy(original)
            row["runs"][i][key] = value
            before = copy.deepcopy(row)
            with self.subTest(i=i, key=key):
                with self.assertRaises(ValueError):
                    pc_suite.compare(snapshot, row)
                self.assertEqual(row, before)

    def test_archive_and_raw_receiver_have_distinct_contracts(self):
        snapshot = read("chips")
        record = copy.deepcopy(snapshot[INTEL])
        for row in record["runs"]:
            row.pop("arguments")
            row.pop("input", None)
        with self.assertRaises(ValueError):
            pc_suite.compare(snapshot, record)
        for key in (
            "executed",
            "planned_cases",
            "compiler_cases",
            "compiler_sha256",
            "bundle_sha256",
            "file_bytes",
        ):
            record.pop(key)
        before = copy.deepcopy(record)
        self.assertEqual(pc_suite.compare(snapshot, record)["matched"], 102)
        self.assertEqual(before, record)

    def test_hardware_replay_rechecks_both_sides(self):
        for defect in (
            "rows",
            "repeat",
            "inventory",
            "sizes",
            "source",
            "relabel",
            "count",
            "both",
        ):
            check = read("chips")
            mac = check[ARM]
            if defect == "rows":
                mac["runs"][0]["result"]["rows"] = 0
            elif defect == "repeat":
                mac["runs"][0]["result"]["repeat"][-1] -= 1
            elif defect == "inventory":
                del mac["files"]["motion.pep"]
            elif defect == "sizes":
                mac["file_bytes"]["core0"] = False
            elif defect == "source":
                mac["files"]["motion.pep"] = "0" * 64
            elif defect == "relabel":
                for target in (ARM, INTEL):
                    check[target]["runs"][2]["arguments"][-1] = "5"
            elif defect == "count":
                mac["compiler_cases"] = 26.0
            elif defect == "both":
                for target in (ARM, INTEL):
                    check[target]["runs"][2]["result"] = {}
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                pc_suite.compare(check, check[INTEL])

    def test_no_evidence_from_empty_session_or_reopened_archive(self):
        rows = {n: read(n) for n in ("allocations", "host", "hardening")}
        rows["hardening"]["session"][package.VERSION].clear()
        with self.assertRaisesRegex(ValueError, "hardening controls"):
            receipts.check_regressions(rows)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence"
            path.write_bytes(b"original")
            raw = read_regular(path, 8)
            path.write_bytes(b"replacement")
            self.assertEqual(raw, b"original")
            with self.assertRaises(ValueError):
                read_regular(path, 8)

    def test_changed_source_between_catalog_and_zip_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "part.pep"
            path.write_bytes(b"first")
            stub = root / "inputs.sha256"
            write = package.write_zip

            def edit(*args, **kwargs):
                path.write_bytes(b"later")
                write(*args, **kwargs)

            with (
                patch.object(package, "ROOT", root),
                patch.object(package, "MANIFEST", stub),
                patch.object(package, "source_names", return_value={"part.pep"}),
                patch.object(package, "write_zip", edit),
                self.assertRaises(ValueError),
            ):
                package.sources(root, True)
            self.assertFalse(list(root.glob("*.zip")))


if __name__ == "__main__":
    unittest.main()
