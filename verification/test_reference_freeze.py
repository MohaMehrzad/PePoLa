"""Reject overbroad platform exceptions and incomplete R1 evidence."""

import json
from pathlib import Path
import struct
import tempfile
import unittest

if __package__:
    from . import reference_freeze as freeze
else:
    import reference_freeze as freeze


class FreezeTests(unittest.TestCase):
    def test_native_inventory_covers_both_windows_jobs(self):
        lock = freeze.load(freeze.LOCK)
        hosts = lock["native"]["hosts"]
        self.assertEqual(set(hosts), set(freeze.host.ROLES))
        self.assertEqual(lock["base"], freeze.host.BASE)
        self.assertEqual(lock["manifest"], freeze.host.MANIFEST)
        self.assertEqual(len(lock["native"]["case_sha256"]), 148)
        jobs = lock["runs"][str(freeze.NATIVE)]["jobs"]
        a, b = freeze.WINDOWS
        for key in ("runner", "job", "artifact_sha256"):
            self.assertNotEqual(jobs[a][key], jobs[b][key])
        for role, target in freeze.host.ROLES.items():
            self.assertEqual(hosts[role]["compilers"]["kit"], freeze.host.KITS[target][1])
            cases = freeze.ref.reference_cases.cases(target)
            encoded = freeze.ref.encode(freeze.ref.plan(cases))
            self.assertEqual(hosts[role]["inventory"], freeze.ref.digest(encoded))
            self.assertEqual(hosts[role]["comparison"]["cases"], 148)
        self.assertEqual(hosts[a]["cc"], hosts[b]["cc"])
        self.assertNotEqual(hosts[a]["records"]["kit"], hosts[b]["records"]["kit"])

    def test_message_exception_is_limited_to_three_cases_on_windows(self):
        text = b"No such file or directory (os error 2)"
        for name in ("check-missing", "import-first", "fixture-missing"):
            self.assertIn(b"specified.", freeze.expected_stdout(text, name, "windows-x86_64"))
            self.assertEqual(freeze.expected_stdout(text, name, "linux-arm64"), text)
        self.assertEqual(freeze.expected_stdout(text, "other", "windows-x86_64"), text)

    def test_target_exception_cannot_hide_a_changed_value_or_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bytes").mkdir()
            def row(target, value, status):
                data = json.dumps({"target": target, "value": value}, separators=(",", ":")).encode()
                return [{"id": "build-" + target, "compiler": {"stdout": freeze.ref.store(root, data),
                         "exit": status, "stdin": "in", "stderr": "err"}}]
            mac = row("mac-arm64", 42, 0)
            role = "linux-arm64"
            freeze.behavior(root, mac, role, row(role, 42, 0))
            for wrong in (row(role, 41, 0), row(role, 42, 5), row(role, 42, False)):
                with self.assertRaises(ValueError):
                    freeze.behavior(root, mac, role, wrong)

    def test_metadata_does_not_allow_a_single_extra_changed_byte(self):
        image = bytearray(128)
        image[:8] = bytes.fromhex("cffaedfe0c000001")
        struct.pack_into("<II", image, 16, 2, 40)
        struct.pack_into("<II", image, 32, 0x1B, 24)
        struct.pack_into("<IIII", image, 56, 0x1D, 16, 112, 16)
        other = bytearray(image)
        other[40] = other[-1] = 1
        self.assertEqual(freeze.mac_images(image, other), {"uuid": 1, "signature": 1})
        other[111] = 1
        with self.assertRaisesRegex(ValueError, "unexpected Mach-O"):
            freeze.mac_images(image, other)
        struct.pack_into("<II", other, 64, 72, 56)
        with self.assertRaisesRegex(ValueError, "layouts"):
            freeze.mac_images(image, other)

    def test_renaming_a_record_invalidates_the_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "first"
            original.write_bytes(b"same")
            before = freeze.fingerprint(root)
            original.rename(root / "second")
            self.assertNotEqual(before, freeze.fingerprint(root))
            with self.assertRaisesRegex(ValueError, "inventory"):
                freeze.verify(root)


if __name__ == "__main__":
    unittest.main()
