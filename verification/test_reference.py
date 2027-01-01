"""Independent red controls for Stage 0 reference capture and comparison."""

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import reference as ref
else:
    import reference as ref


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = ref.reference_cases.cases()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        (self.folder / "bytes").mkdir()
        (self.folder / "children").mkdir()
        self.tool = {"path": str(self.folder / "pepola"), "sha256": "a" * 64}
        self.cc = {"path": str(self.folder / "cc"), "sha256": "b" * 64}
        names = ("previous-42", "check-missing", "build-k-2")
        self.cases = [next(c for c in self.inventory if c["id"] == name) for name in names]
        plan = ref.encode(ref.plan(self.cases))
        (self.folder / "plan.json").write_bytes(plan)
        self.rows = []
        for case in self.cases:
            for data in case["files"].values():
                self.save(data)
            cwd = self.folder / case["id"]
            main = dict(role="compiler", executable=self.tool, args=case["args"], stdin=self.save(b""),
                        pid=21, parent=20, started_ns=1, exit=case["exit"], cwd=str(cwd),
                        stdout=self.reply(case["expect"], case["exit"] == 0), stderr=self.save(b""))
            self.rows.append(dict(id=case["id"], attempt="fresh", compiler=main))
        self.build = self.rows[-1]
        main["stdout"] = self.reply(dict(case["expect"], source_id=case["program_expect"]["source_id"]), True)
        product = self.save(b"compiled result")
        self.build["image"] = product
        self.build["cc"] = dict(main, role="cc", parent=22, pid=23, compiler_pid=21, executable=self.cc,
                                stdout=self.save(b""), args=ref.driver_args(case, main), image=product,
                                source=self.save(b"int main(void) {return 0;}\n"))
        self.build["program"] = dict(main, role="program", pid=24, args=case["run"],
                                     executable={"path": str(cwd / case["artifact"]), "sha256": product},
                                     stdout=self.reply(case["program_expect"], True))
        self.child = self.folder / "children/build-k-2.json"
        self.child.write_bytes(ref.encode(self.build["cc"]))
        self.log = self.folder / "attempts.jsonl"
        self.log.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in self.rows))
        self.record = dict(cases=self.rows, attempt="fresh", compiler=self.tool, cc=self.cc,
                           inventory_sha256=ref.digest(plan))
        self.verify()

    def save(self, data):
        return ref.store(self.folder, data)

    def reply(self, expected, ok):
        return self.save(json.dumps({"v": 1, "tool_version": "0.2.3", "ok": ok, **expected}).encode() + b"\n")

    def verify(self, record=None):
        (self.folder / "record.json").write_bytes(ref.encode(record or self.record))
        return ref.verify(self.folder, "fresh", self.tool["sha256"], self.cc["sha256"], self.cases)

    def test_inventory(self):
        rows = ref.plan(self.inventory)
        commands = "doc check fix fmt inspect preview choose run test build emit-c session".split()
        for cmd in commands:
            success = {r["exit"] == 0 for r in rows if r["args"] and r["args"][0] == cmd}
            self.assertEqual(success, {True, False}, cmd)
        self.assertEqual({r["exit"] for r in rows}, set(range(6)))

    def test_four_native_inventories_have_the_same_coverage(self):
        for target in ref.reference_cases.TARGETS:
            with self.subTest(target=target):
                cases = ref.reference_cases.cases(target)
                self.assertEqual(len(ref.plan(cases)), 148)
                self.assertEqual(sum(c["exit"] == 0 for c in cases), 76)
                builds = [case for case in cases if "artifact" in case]
                self.assertEqual(len(builds), 6)
                self.assertEqual(builds[0]["id"], "build-" + target)
                artifact = "answer.exe" if target == "windows-x86_64" else "answer"
                for case in builds:
                    self.assertEqual(case["artifact"], artifact)
                    self.assertEqual(case["expect"]["output"], artifact)
                    self.assertEqual(case["args"][-2:], ["-o", artifact])
                del cases
        with self.assertRaisesRegex(ValueError, "unsupported reference target"):
            ref.reference_cases.cases("wrong")

    def test_compare_uses_the_captured_platform_paths_and_flags(self):
        case = self.cases[-1]
        main = dict(pid=70, cwd=r"C:\job with spaces\build-k-2")
        stage = r"\\?\C:\job with spaces\build-k-2\.pepola-70-0"
        self.assertEqual(ref.driver_args(case, main, "windows-x86_64"), [
            "cc", "-target", "x86_64-windows-gnu", "-g0", "-s",
            "-fsanitize-undefined-strip-path-components=-1", "-std=c11",
            "-ffp-contract=off", "-O2", stage + r"\module.c", "-lshell32",
            "-o", stage + r"\program.exe",
        ])
        main["cwd"] = "/work/build-k-2"
        for target in ["linux-arm64", "linux-x86_64"]:
            self.assertEqual(ref.driver_args(case, main, target), [
                "-std=c11", "-ffp-contract=off", "-O2",
                "/work/build-k-2/.pepola-70-0/module.c",
                "-lm", "-o", "/work/build-k-2/.pepola-70-0/program",
            ])
        wrong = dict(case, args=["build", "--target", "mac-arm64"])
        with self.assertRaisesRegex(ValueError, "incompatible native target"):
            ref.driver_args(wrong, main, "windows-x86_64")

    def test_windows_observer_forwards_to_the_pinned_driver_and_keeps_failed_receipt(self):
        cwd = self.folder / "case with spaces"
        cwd.mkdir()
        (cwd / "cc").write_bytes(ref.WINDOWS_DRIVER)
        source = cwd / "module.c"
        source.write_bytes(b"#error intentional_driver_failure\n")
        args = ["cc", "-target", "x86_64-windows-gnu", str(source), "-o", "program.exe"]
        if os.name == "nt":
            zig = shutil.which(os.getenv("ZIG") or "zig")
            self.assertIsNotNone(zig, "Windows reference tests need Zig")
            tool = Path(zig).resolve(strict=True)
        else:
            tool = Path("/usr/bin/false").resolve(strict=True)
        receipt = self.folder / "children" / "failure.json"
        env = dict(os.environ, PEPOLA_CC=str(tool), PEPOLA_CC_SHA256=ref.file_digest(tool),
                   PEPOLA_RECORD=str(self.folder), PEPOLA_CHILD_RECORD=str(receipt),
                   PEPOLA_DRIVER_DIRECTORY=str(Path(ref.__file__).resolve().parent),
                   PYTHONDONTWRITEBYTECODE="1")
        child = subprocess.run([sys.executable, *args], cwd=cwd, env=env, timeout=100, capture_output=True)
        self.assertNotEqual(child.returncode, 0)
        observed = ref.strict_json(receipt.read_bytes())
        self.assertEqual(observed["exit"], child.returncode)
        self.assertEqual(observed["args"], args)
        self.assertEqual(observed["compiler_pid"], os.getpid())
        self.assertEqual(observed["executable"], ref.identity(tool, ref.file_digest(tool)))
        self.assertEqual(ref.read(self.folder, observed["source"]), source.read_bytes())
        if os.name == "nt":
            self.assertIn(b"intentional_driver_failure", child.stderr)
            self.assertEqual(ref.read(self.folder, observed["stderr"]), child.stderr)
        self.assertFalse((cwd / "program.exe").exists())
        self.assertIsNone(observed["image"])

    def test_driver_from_another_parent_is_rejected(self):
        self.build["cc"]["compiler_pid"] += 1
        with self.assertRaisesRegex(ValueError, "wrong C child"):
            self.verify()

    def test_mismatched_attempt_and_reuse(self):
        self.record["attempt"] = "stale"
        with self.assertRaisesRegex(ValueError, "replayed"):
            self.verify()
        with self.assertRaisesRegex(ValueError, "same attempt"):
            ref.compare(self.record, self.record)

    def test_old_result_with_its_own_ticket_is_still_old(self):
        ticket = self.folder / "ticket"
        ticket.write_bytes(ref.encode(dict(attempt="fresh", cases=len(self.rows),
                                            record_sha256=ref.file_digest(self.folder / "record.json"))))
        pins = (self.tool["sha256"], self.cc["sha256"], self.cases)
        ref.from_ticket(self.folder, ticket, "fresh", *pins)
        with self.assertRaisesRegex(ValueError, "unexpected ticket"):
            ref.from_ticket(self.folder, ticket, "next", *pins)
        (self.folder / "record.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed record"):
            ref.from_ticket(self.folder, ticket, "fresh", *pins)

    def test_missing_failure_duplicate_and_reorder(self):
        for rows in (self.rows[::2], [self.rows[0], *self.rows], self.rows[::-1]):
            with self.assertRaisesRegex(ValueError, "missing, duplicate"):
                self.verify(dict(self.record, cases=rows))

    def test_altered_work_cannot_become_the_reference(self):
        self.rows[0]["compiler"]["stdout"] = self.reply(dict(self.cases[0]["expect"], steps=7), True)
        with self.assertRaisesRegex(ValueError, "steps"):
            self.verify()

    def test_substitute_each_binary(self):
        for role in ("compiler", "cc", "program"):
            record = deepcopy(self.record)
            record["cases"][-1][role]["executable"] = dict(self.tool, sha256="d" * 64)
            with self.assertRaisesRegex(ValueError, f"wrong {role}"):
                self.verify(record)

    def test_missing_child_evidence(self):
        self.child.unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()

    def test_changed_log(self):
        self.log.write_bytes(self.log.read_bytes().splitlines()[0] + b"\n")
        with self.assertRaisesRegex(ValueError, "log differs"):
            self.verify()

    def test_conflicting_flags(self):
        self.build["cc"]["args"].insert(3, "-O0")
        with self.assertRaisesRegex(ValueError, "wrong command"):
            self.verify()

    def test_changed_source_bytes(self):
        (self.folder / "bytes" / self.build["cc"]["source"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed bytes"):
            self.verify()

    def test_emission_agreement(self):
        rows = [
            dict(id="emit-named", compiler=dict(stdout=self.save(b'{"source":"abc"}'))),
            dict(id="emit-raw-named", compiler=dict(stdout=self.save(b"abc"))),
            dict(id="preflight-named", compiler=dict(stdout=self.save(b'{"native":{"c_bytes":3}}'))),
        ]
        ref.check_emission(self.folder, rows)
        rows[2]["compiler"]["stdout"] = self.save(b'{"native":{"c_bytes":1}}')
        with self.assertRaisesRegex(ValueError, "byte count"):
            ref.check_emission(self.folder, rows)
        rows[1]["compiler"]["stdout"] = self.save(b"abd")
        with self.assertRaisesRegex(ValueError, "raw C differs"):
            ref.check_emission(self.folder, rows)

    def test_failed_trace_needs_a_source_identity(self):
        case = next(c for c in self.inventory if c["id"] == "run-divide")
        expected = dict(case["expect"])
        events = b"".join(ref.read(self.folder, self.reply(row, False)) for row in expected.pop("events"))
        with self.assertRaisesRegex(ValueError, "source_id"):
            ref.reference_cases.validate(case, ref.read(self.folder, self.reply(expected, False)), events)

    def test_wrong_binary_and_deleted_file(self):
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            ref.identity(Path(sys.executable), "0" * 64)
        with self.assertRaises(FileNotFoundError):
            ref.identity(self.folder / "missing", "0" * 64)

    def test_reject_launcher_even_with_own_digest(self):
        script = Path(__file__).resolve().parents[1] / "pepola"
        if os.name == "nt":
            # A Windows executable suffix must not let a script pass as the seed.
            script = shutil.copyfile(script, self.folder / "pepola.exe")
        with self.assertRaisesRegex(ValueError, "launcher"):
            ref.identity(script, ref.file_digest(script))


if __name__ == "__main__":
    unittest.main()
