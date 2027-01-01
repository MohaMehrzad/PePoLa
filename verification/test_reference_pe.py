"""R1 Windows image comparison controls, runnable without a Windows host."""

from pathlib import Path
import struct
import tempfile
import unittest

if __package__:
    from . import reference as ref, reference_pe as pe
else:
    import reference as ref
    import reference_pe as pe


def image(stamp, checksum=0):
    """One x86-64 text section with 512-byte alignment and a single return."""
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    struct.pack_into("<4sHHIIIHH", data, 128, b"PE\0\0", 0x8664, 1, stamp, 0, 0, 240, 0x22)
    struct.pack_into("<H", data, 152, 0x20B)
    struct.pack_into("<I", data, 168, 4096)
    struct.pack_into("<II", data, 184, 4096, 512)
    struct.pack_into("<III", data, 208, 8192, 512, checksum)
    struct.pack_into("<I", data, 260, 16)
    struct.pack_into("<8sIIII", data, 392, b".text", 1, 4096, 512, 512)
    struct.pack_into("<I", data, 428, 0x60000020)
    data[512] = 0xC3
    return bytes(data)


class PeTests(unittest.TestCase):
    def test_compiler_checksums_must_recompute(self):
        left = image(1_000_000_000, 55607)
        right = image(1_000_000_001, 55608)
        result = pe.differences(left, right)
        self.assertEqual(result["changed_fields"], ["TimeDateStamp", "CheckSum"])
        self.assertEqual(result["changed_offsets"], [136, 216])
        self.assertTrue(result["checksum_verified"])
        for stale in (0, 55607, 55609):
            with self.assertRaisesRegex(ValueError, "PE checksum"):
                pe.differences(left, image(1_000_000_001, stale))

    def test_headers_and_every_other_byte_are_checked(self):
        left = image(10)
        for offset in [136 - 1, 136 + 4, 216 - 1, 216 + 4, 512, 1023]:
            changed = bytearray(image(11))
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                pe.differences(left, bytes(changed))
        for malformed in (left[:63], left[:512], bytes(1024)):
            with self.assertRaises(ValueError):
                pe.differences(malformed, malformed)

    def test_exact_products_and_observed_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "bytes").mkdir()

            def record(attempt, stamp, optimized=0):
                rows = []
                for name in pe.BUILDS:
                    unoptimized = name in pe.UNOPTIMIZED
                    key = ref.store(folder, image(stamp if unoptimized else optimized))
                    cc = dict(image=key, source="same", args=["-O0" if unoptimized else "-O2"],
                              started_ns=10_100_000_000)
                    program = dict(executable=dict(sha256=key), started_ns=11_200_000_000)
                    rows.append(dict(id=name, cc=cc, program=program, image=key))
                return dict(attempt=attempt, cases=rows)

            def check(right):
                return pe.compare(folder, record("a", 10), folder, right)

            result = check(record("b", 11))
            self.assertEqual(set(result), set(pe.BUILDS))
            self.assertEqual(result["build-k-0"]["changed_fields"], ["TimeDateStamp"])
            self.assertEqual(result["build-k-2"]["changed_fields"], [])
            with self.assertRaisesRegex(ValueError, "outside build interval"):
                check(record("b", 12))
            with self.assertRaisesRegex(ValueError, "optimized PE changed"):
                check(record("b", 11, optimized=1))
            missing = record("b", 11)
            missing["cases"].pop()
            with self.assertRaisesRegex(ValueError, "inventory"):
                check(missing)


if __name__ == "__main__":
    unittest.main()
