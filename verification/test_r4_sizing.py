"""Stage 0 R4 capacity and negative controls."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import r4_sizing as sizing
from r3_harness import DEFAULT_FROZEN_B, VerificationError


class SizingTests(unittest.TestCase):
    def test_independent_capacity_limits(self):
        for n in (65534, 65535, 65536):
            self.assertEqual(len(sizing.canonical(n)) + 1, n)
        for n in (262143, 262144, 262145):
            files = sizing.packed_sources(10, n)
            embedded = (sizing.ROOT / "stdlib/math.pep").stat().st_size
            self.assertEqual(sum(map(len, files.values())) + embedded, n)
            self.assertLessEqual(max(map(len, files.values())), 65535)
        self.assertEqual(len(sizing.nested_c(2137)), len(sizing.nested_c(2135)) + 2)
        shape = {k: v // 2 for k, v in sizing.LIMITS.items()}
        self.assertEqual(sizing.margins(shape)["live"], 524288)
        for key in shape:
            with self.assertRaises(ValueError):
                sizing.margins({**shape, key: sizing.LIMITS[key]})

    def test_dense_order_and_stale_table_rejection(self):
        files, source, rows = sizing.dense_project("true")
        self.assertEqual(len(files), 4)
        self.assertTrue(all(len(src) <= 65535 for src in files.values()))
        self.assertLess(len(source), 262144)
        self.assertEqual(len(rows), 102801 * 16)
        self.assertGreater(len(rows), sizing.MIB)
        self.assertEqual(sizing.WORD.unpack_from(rows, -16),
                         (source.index(b"true"), source.index(b"true") + 4, 2, 255))
        expected = sizing.operation_id(source, rows)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            raw, table, meta = path / "source.bin", path / "rows.bin", path / "identity.json"
            raw.write_bytes(source)
            table.write_bytes(rows)
            sizing.write_json(meta, expected)
            sizing.verify_pages(path, expected)
            for data in (rows[:-1], rows + rows[:16], rows[16:32] + rows[:16] + rows[32:]):
                table.write_bytes(data)
                with self.assertRaises(ValueError):
                    sizing.verify_pages(path, expected)
            table.write_bytes(rows)
            raw.write_bytes(source.replace(b"true", b"0070"))
            with self.assertRaises(ValueError):
                sizing.verify_pages(path, expected)
            raw.write_bytes(source)
            sizing.write_json(meta, dict(expected, format="wrong"))
            with self.assertRaises(ValueError):
                sizing.verify_pages(path, expected)

    def test_protect_frozen_kit_and_shared_calls(self):
        with self.assertRaises(VerificationError):
            sizing.compiler_pin("0" * 64)
        functions = [
            dict(unit=0, symbol="main", calls=[1, 2]),
            dict(unit=1, symbol="a", calls=[2]),
            dict(unit=2, symbol="b", calls=[]),
        ]
        self.assertEqual(sizing.reachable(functions, "main"), (3, 3))
        with self.assertRaises(ValueError):
            sizing.reachable(functions, "missing")

    def test_frozen_matrix(self):
        configured = os.getenv("PEPOLA_R4_COMPILER") or os.getenv("PEPOLA_R3_COMPILER")
        compiler = Path(configured) if configured else DEFAULT_FROZEN_B
        if not configured and not compiler.is_file():
            self.skipTest("set PEPOLA_R4_COMPILER to the frozen R1 kit")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "matrix"
            result = sizing.verify(root, compiler)
            self.assertTrue(result["ok"])
            self.assertEqual(result["cases"]["P5"]["live"], 640 * 1024)
            self.assertEqual(result["cases"]["P8"]["live"], 832 * 1024)
            self.assertEqual(result["cases"]["dense-bad"]["first_error"]["code"], "T001")
            with self.assertRaises(FileExistsError):
                sizing.verify(root, compiler)
            record = root / "runs.jsonl"
            raw = record.read_bytes()
            rows = list(map(json.loads, raw.splitlines()))
            names = [row["name"] for row in rows]
            self.assertEqual(len(rows), result["commands"])
            for changed in (rows[:-1], [rows[1], *rows[1:]],
                            [dict(rows[0], exit=99), *rows[1:]]):
                record.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in changed))
                with self.assertRaises(ValueError):
                    sizing.validate_record(root, names)
            record.write_bytes(raw)
            (root / "commands" / names[0] / "stdout").write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                sizing.validate_record(root, names)


if __name__ == "__main__":
    unittest.main()
