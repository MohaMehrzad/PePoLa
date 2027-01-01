"""Self-contained controls for the R1 evidence reader. No private artifacts required."""

import copy
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import zipfile

import reference_platforms as reference


class ReferencePlatformsTests(unittest.TestCase):
    def test_missing_or_substituted_inventory_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "artifact count"):
                reference.snapshot(root)
            folder = root / "ci" / "job"
            folder.mkdir(parents=True)
            (root / "final-4platform-comparison.json").write_bytes(b'{"ok":true}')
            for i in range(32):
                (folder / f"{i}.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "evidence inventory"):
                reference.snapshot(root)

    def test_equal_count_cannot_hide_a_different_result_or_case(self):
        cases, runs, expected = [], [], []
        for i in range(102):
            name = f"decoder{i}" if i < 2 else "pepola"
            case = dict(index=i, binary=name + ".exe", arguments=[str(i)], exit=i % 2)
            cases.append(case)
            row = dict(case, binary=name, result={"steps": i})
            runs.append(row)
            if i >= 2:
                expected.append({k: row[k] for k in ("index", "binary", "exit", "result")})
        digest = reference.json_digest(expected)
        reference.check_runs(runs, cases, digest)
        for field, value in (
            ("index", 99), ("binary", "alternate"), ("exit", False),
            ("arguments", []), ("result", {"steps": 101}),
        ):
            with self.subTest(field=field):
                altered = copy.deepcopy(runs)
                altered[100][field] = value
                with self.assertRaises(ValueError):
                    reference.check_runs(altered, cases, digest)
        with self.assertRaisesRegex(ValueError, "case counts"):
            reference.check_runs(runs[:-1], cases, digest)

    def test_kit_must_carry_the_compiler_used_for_the_summary(self):
        def check(image, catalog_digest):
            stream = BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                archive.writestr("kit/pepola", image)
                archive.writestr("kit/SHA256SUMS", f"{catalog_digest}  pepola\n")
            raw = stream.getvalue()
            sha = reference.digest(raw)
            summary = {
                "target": "linux-arm64",
                "kit": {"zip_name": "kit.zip", "zip_sha256": sha, "zip_bytes": len(raw)},
                "compiler_sha256": reference.digest(b"good"),
                "chips": {"compiler_bytes": 4},
            }
            comparison = {"kits": {"linux_arm64_gcc_zip_sha256": sha}}
            return reference.check_kit(raw, summary, comparison)

        expected = reference.digest(b"good")
        self.assertEqual(check(b"good", expected)["compiler_sha256"], expected)
        with self.assertRaisesRegex(ValueError, "catalog"):
            check(b"swap", expected)
        with self.assertRaisesRegex(ValueError, "executable"):
            check(b"swap", reference.digest(b"swap"))


if __name__ == "__main__":
    unittest.main()
