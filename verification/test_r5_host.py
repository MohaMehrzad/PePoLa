"""Exercise failure paths independently of a successful rehearsal."""

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import r5_host as host
import r5_protocol as wire
import r6_rehearsal as rehearsal


class HostTests(unittest.TestCase):
    def test_chunk_boundaries_reorder_damage_and_zero_progress(self):
        raw = b"A\0\xe2\x82\xac"
        packets = list(wire.frames(raw, 42, wire.TRANSPORT, 3))
        self.assertEqual(len(packets), 3)
        for bad in (packets[:-1], packets[::-1], packets + [packets[-1]], packets[1:],
                    [packets[0], packets[0], *packets[1:]], [packets[0][:-1], *packets[1:]],
                    [packets[0], packets[1][:-2] + b"AB", packets[2]],
                    list(wire.frames(raw, 43, wire.TRANSPORT)),
                    list(wire.frames(raw, 42, wire.DIAGNOSTIC))):
            with self.subTest(packet=bad), self.assertRaises(wire.Failure):
                wire.receive(bad, io.BytesIO(), 42, wire.TRANSPORT, 5, wire.sha(raw))
        for fault in ("stop", "zero", "flush", "duplicate", "drop", "replace"):
            with self.subTest(fault=fault), self.assertRaises(wire.Failure):
                wire.transfer(raw, 42, wire.C, 5, first=3, fault=fault)
        with self.assertRaisesRegex(wire.Failure, "L001"):
            wire.transfer(raw, 42, wire.C, 4)
        self.assertEqual(wire.transfer(raw, 42, wire.C, 5, fault="short"), raw)

    def test_flush_fault_occurs_after_all_bytes(self):
        sink = wire.Sink("flush")
        with self.assertRaisesRegex(wire.Failure, "flush_failed"):
            wire.transfer(b"abc", 1, wire.REPLY, 3, sink=sink)
        self.assertEqual((sink.getvalue(), sink.accepted, sink.flushes), (b"abc", 3, 1))

    def test_failed_dependency_recheck_never_returns_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            session = object.__new__(host.Session)
            session.root = work
            session.work = work
            (work / "first").write_bytes(b"original")
            (work / "second").write_bytes(b"candidate")
            initial = rehearsal.project_files()
            key = [wire.sha(host.pack(initial, [7])), wire.sha(b"original"), wire.sha(b"candidate")]
            req = {"reviewed": key, "values": [7], "scores": [8, 2]}
            with mock.patch.object(host, "snapshot", side_effect=[initial, initial[:-1] + [b"new"]]), \
                    mock.patch.object(session, "named", return_value=({"value": "2"}, b"")), \
                    self.assertRaisesRegex(wire.Failure, "changed"):
                session.edit(req, work, work)

    def test_bad_version_and_reused_request_do_not_read_sources(self):
        session = object.__new__(host.Session)
        session.previous, session.hits, session.peak, session.cache = 0, 0, 0, None
        with mock.patch.object(session, "check_install", side_effect=AssertionError("read asset")):
            for i, version in enumerate((True, 1.0, "1", None, 2), 1):
                self.assertEqual(session.execute(dict(id=i, version=version))["status"], "version")
            self.assertEqual(session.execute(dict(id=5, version=1))["status"], "request")

    def test_opaque_image_rejected_on_wrong_target_or_truncation(self):
        image = Path(sys.executable).read_bytes()
        for target in ("mac-arm64", "linux-x86_64", "linux-arm64", "windows-x86_64"):
            for n in (0, 2, 12, 31, 63, 127):
                self.assertFalse(host.r5_images.matches(image[:n], target))
            if target != host.target_name():
                self.assertFalse(host.r5_images.matches(image, target))
        self.assertFalse(host.r5_images.matches(bytes(wire.OUTPUT + 1), host.target_name()))

    def test_executable_replacement_prevents_launch(self):
        with tempfile.TemporaryDirectory() as work, mock.patch.object(host.subprocess, "Popen") as run:
            exe = Path(work) / "same-name"
            exe.write_bytes(b"version match")
            expected = host.digest(exe)
            exe.write_bytes(b"version match\n")
            with self.assertRaisesRegex(wire.Failure, "identity"):
                host.exec_pin([exe], expected, Path(work), [], "alternate")
            run.assert_not_called()

    def test_kit_driver_lookup_and_absence(self):
        configured = os.getenv("PEPOLA_R6_COMPILER")
        if not configured:
            self.skipTest("set PEPOLA_R6_COMPILER to the frozen R1 kit")
        seed = Path(configured).resolve(strict=True)
        self.assertEqual(host.digest(seed), rehearsal.r4_budget.compiler_pin())
        windows = os.name == "nt"
        driver = shutil.which((os.getenv("ZIG") or "zig") if windows else "cc")
        self.assertIsNotNone(driver)
        tool = Path(driver).absolute()
        digest = host.digest(tool)
        with tempfile.TemporaryDirectory(prefix="driver lookup ") as temp:
            work = Path(temp)
            shutil.copyfile(HERE.parent / "examples/previous.pep", work / "previous.pep")
            empty = work / "empty"
            empty.mkdir()
            for route in (["explicit", "path", "missing"] if windows else ["path", "missing"]):
                with self.subTest(route=route):
                    env = os.environ.copy()
                    env.pop("ZIG", None)
                    if route == "explicit":
                        env["ZIG"] = str(tool)
                    if route != "path":
                        env["PATH"] = str(empty)
                    elif windows:
                        env["PATH"] = str(tool.parent)
                    output = work / (route + host.suffix())
                    run = subprocess.run(
                        [seed, "build", "previous.pep", "--json", "--target", "host", "-o", output.name],
                        cwd=work, env=env, capture_output=True, timeout=180)
                    info = json.loads(run.stdout)
                    if route == "missing":
                        self.assertEqual((run.returncode, info["ok"], info["code"]), (5, False, "H001"))
                        self.assertFalse(os.path.lexists(output))
                        continue
                    self.assertEqual((run.returncode, info["ok"]), (0, True), run.stderr)
                    self.assertTrue(host.r5_images.matches(output.read_bytes(), host.target_name()))
                    result = subprocess.run([output, "--json", "42"], cwd=work, timeout=30,
                                            capture_output=True, check=True)
                    report = json.loads(result.stdout)
                    self.assertEqual((report["ok"], report["value"], report["steps"]),
                                     (True, "some(41)", 8))
            self.assertEqual(host.digest(tool), digest)
            self.assertEqual(host.digest(seed), rehearsal.r4_budget.compiler_pin())

    def test_rehearsal_receipt_rejects_partial_or_relabelled_runs(self):
        configured = os.getenv("PEPOLA_R6_EVIDENCE")
        if not configured:
            self.skipTest("set PEPOLA_R6_EVIDENCE for the completed installed rehearsal")
        source = Path(configured)
        ticket = json.loads(source.with_name(source.name + ".ticket.json").read_bytes())
        pin = rehearsal.r4_budget.compiler_pin()
        summary = rehearsal.verify_records(source, pin, ticket["sha256"])
        self.assertEqual(ticket["attempt"], summary["attempt"])
        for fault in ("lost-child", "wrong-exit", "lost-case", "duplicate", "changed-count", "wrong-library"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temp:
                copy = Path(temp) / "receipt"
                shutil.copytree(source, copy)
                path = copy / "requests.jsonl"
                rows = rehearsal.records(path)
                cold = next(r for r in rows if r["label"] == "cold")
                if fault == "wrong-library":
                    libraries = {r["label"]: r["result"] for r in rows if r["label"].startswith("library-")}
                    libraries["library-math"]["output_sha256"] = libraries["library-strings"]["output_sha256"]
                if fault == "lost-child":
                    cold["result"]["events"].pop()
                if fault == "wrong-exit":
                    cold["result"]["events"][-1]["status"] = 99
                if fault == "lost-case":
                    rows.pop()
                if fault == "duplicate":
                    rows[2] = rows[3]
                path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                changed = json.loads((copy / "summary.json").read_bytes())
                changed["files"][path.name] = host.digest(path)
                changed["children"] = sum(len(row["result"]["events"]) for row in rows)
                if fault == "changed-count":
                    changed["negative_controls"] = 0
                rehearsal.write_json(copy / "summary.json", changed)
                with self.assertRaises(ValueError):
                    rehearsal.verify_records(copy, pin)
                with self.assertRaises(ValueError):
                    rehearsal.verify_records(copy, pin, ticket["sha256"])
