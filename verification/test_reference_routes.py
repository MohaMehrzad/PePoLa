"""Portable rejection checks for the Apple silicon route evidence."""

import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

if __package__:
    from . import reference_routes as routes
else:
    import reference_routes as routes


class RouteTests(unittest.TestCase):
    def test_each_driver_requires_its_own_search_path_rejection(self):
        trials = [
            {"role": role, "expected": routes.CLANG, "rejected": "other", "selector": selector,
             "path": "/alternate/" + selector, "args": ["module.c", "-o", "program"]}
            for role, selector in [("contract-driver", "cc"), ("decoder-clang", "clang"),
                                   ("clang-child", "clang")]
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / "driver-guards.jsonl"
            evidence.write_text("".join(json.dumps(row) + "\n" for row in trials))
            self.assertEqual(routes.check_drivers(root), trials)
            for i in range(len(trials)):
                rows = deepcopy(trials)
                rows.pop(i)
                evidence.write_text("".join(json.dumps(row) + "\n" for row in rows))
                with self.assertRaisesRegex(ValueError, "missing driver control"):
                    routes.check_drivers(root)

    def test_same_answer_needs_the_image_from_this_contract_build(self):
        builds = [{"role": "native-contract", "cwd": directory, "args": ["-o", name],
                   "artifact": name + directory}
                  for directory in ("initial", "control") for name in ("contract-0", "contract-2")]
        good = [{"role": "contract-program", "path": row["args"][-1], "cwd": "initial",
                 "sha256": row["artifact"], "expected": row["artifact"], "stdout": "same"}
                for row in builds[:2]]
        bad = {**good[0], "pid": 5, "cwd": "control", "expected": builds[2]["artifact"],
               "sha256": builds[3]["artifact"]}
        rows = [*builds, *(good * 8), bad]
        self.assertTrue(routes.check_contract(rows)["same_stdout"])
        bad["sha256"] = builds[1]["artifact"]
        with self.assertRaisesRegex(ValueError, "wrong contract control"):
            routes.check_contract(rows)

    def test_parent_and_generated_object_are_bound_to_the_same_driver(self):
        machine, artifact, driver = routes.OBJECTS["rv32imac"]
        self.assertEqual(machine, 243)
        build = {"role": "object-rv32imac", "pid": 1, "sha256": routes.HOST, "artifact": artifact}
        child = {
            "role": "object-rv32imac-driver", "sha256": driver, "exit": 0,
            "compiler_pid": 1, "compiler_sha256": routes.HOST, "artifact": artifact,
            "files": {"module.c": "test"},
        }
        routes.check_children([child, build])
        for incorrect in ([], [child, child], [{**child, "compiler_pid": 2}],
                          [{**child, "compiler_sha256": routes.DEFAULT}],
                          [{**child, "sha256": routes.CLANG}], [{**child, "exit": 1}],
                          [{**child, "files": {}}], [{**child, "artifact": "other"}]):
            with self.subTest(incorrect=incorrect), self.assertRaises(ValueError):
                routes.check_children([*incorrect, build])
        with self.assertRaisesRegex(ValueError, "wrong object"):
            routes.check_children([{**child, "artifact": "other"}, {**build, "artifact": "other"}])

    def test_substitution_cannot_be_credited_to_another_selector(self):
        rows = []
        program = "d" * 64
        other = "e" * 64
        pins = {
            **routes.SELECTORS,
            "chips-generated": program,
            "kit-generated": "2f5cb6169c651299b578761ded94f6b491049ab99f0f1bebbec0d76c83587f1b",
        }
        for role, pin in pins.items():
            swap = (routes.DEFAULT if pin == routes.HOST else routes.HOST)
            if role.endswith("generated"):
                swap = other
            for value in (pin, swap):
                rows.append({"role": role, "expected": pin, "sha256": value,
                             "pid": len(rows) + 1, "stdout": "unchanged"})
        controls = routes.controls(rows, program, other)
        self.assertEqual(len(controls), 19)
        self.assertTrue(all(control["same_stdout"] for control in controls.values()))
        for change in ("omit", "duplicate", "wrong", "relabel"):
            modified = deepcopy(rows)
            if change == "omit":
                modified.pop(1)
            elif change == "duplicate":
                modified.append(rows[1])
            elif change == "wrong":
                modified[1]["sha256"] = "unknown"
            else:
                modified[1]["role"] = rows[2]["role"]
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "incomplete control"):
                routes.controls(modified, program, other)

    def test_ticket_requires_an_independent_request_and_unchanged_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "record.json"
            path.write_text(json.dumps({"attempt": "original"}))
            ticket = {"attempt": "original", "record_sha256": routes.digest(path)}
            with self.assertRaisesRegex(ValueError, "ticket"):
                routes.verify(root, "replay", ticket)
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "ticket"):
                routes.verify(root, "original", ticket)

    def test_unknown_archive_is_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "candidate.zip"
            archive.write_bytes(b"unreviewed")
            with self.assertRaisesRegex(ValueError, "wrong archive"):
                routes.unpack(archive, routes.SOURCE, root / "destination")
            self.assertFalse((root / "destination").exists())
