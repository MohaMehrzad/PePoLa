"""DEF-01: stream NUL-delimited argv without retaining an entire argument.

The installed worker reads one page at a time. A 64-byte query window can
begin anywhere inside an argument, including inside a UTF-8 character.
The 1 MiB request cap includes terminators. R2's old fixture reader stays
frozen as the negative control at 65536 bytes.
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from . import r2_reader as r2, r4_budget
else:
    import r2_reader as r2
    import r4_budget

HERE = Path(__file__).resolve().parent
PEP = HERE / "r5_argv.pep"
ENTRY = "parse_argv_channel"
CAP = 1 << 20
PAGE = 65536
MAX = 2**32 - 1


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StreamingArgvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = os.environ.get("PEPOLA_R6_COMPILER") or os.environ.get("PEPOLA_R3_COMPILER")
        if not compiler:
            raise unittest.SkipTest("set PEPOLA_R6_COMPILER to the frozen R1 kit")
        b = Path(compiler).resolve(strict=True)
        cls.compiler = b
        cls.pin = r4_budget.compiler_pin(digest(b))
        tmp = tempfile.TemporaryDirectory(prefix="r5-argv-")
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.routes = {"interp": [b, "run", PEP, "--entry", ENTRY]}
        cls.images = {b: cls.pin}
        for opt in ("0", "2"):
            path = cls.work / ("argv-" + opt + (".exe" if os.name == "nt" else ""))
            command = [b, "build", PEP, "--entry", ENTRY, "--target", "host",
                       "--opt", opt, "-o", path, "--json"]
            built = subprocess.run(command, capture_output=True, check=True, timeout=180)
            if json.loads(built.stdout)["ok"] is not True or digest(b) != cls.pin:
                raise ValueError("argv build failed or used a different compiler")
            cls.routes["O" + opt] = [path]
            cls.images[path] = digest(path)

    def report(self, data, page, query, start, *, fixture=None, trace=False):
        raw = self.work / "input"
        raw.write_bytes(data)
        flags = ["--fuel", str(MAX), "--max-bytes", str(PAGE), "--read-file", f"0={raw}"]
        if fixture is not None:
            fix = self.work / "input.fix"
            fix.write_bytes(fixture)
            flags += ["--io-fixture", fix]
        if trace:
            flags.append("--resource-trace")
        tail = ["--json", *flags, "--", "0", str(page), str(query), str(start)]
        baseline = None
        for route, prefix in self.routes.items():
            self.assertEqual(digest(prefix[0]), self.images[prefix[0]])
            p = subprocess.run([*prefix, *tail], capture_output=True, timeout=180)
            self.assertEqual(p.returncode, 0, (route, p.stdout[:512], p.stderr[:512]))
            result = json.loads(p.stdout)
            self.assertIs(result["ok"], True)
            self.assertEqual(result["symbol"], ENTRY)
            if trace:
                usage = r2.verify_resource_conservation(p.stderr.decode(), max_bytes=PAGE)
                self.assertEqual(usage["end_live_bytes"], 0)
                self.assertEqual(usage["end_open_files"], 0)
                self.assertEqual(usage["peak_bytes"], min(max(page, 1), PAGE))
                reads = [row["bytes"] for row in map(json.loads, p.stderr.splitlines())
                         if row["event"] == "file_read"]
                self.assertEqual(sum(reads), min(len(data), CAP + 1))
                if len(data) <= CAP:
                    self.assertEqual(reads[-1], 0)
            else:
                self.assertFalse(p.stderr)
            if baseline is None:
                baseline = result
            self.assertEqual(result, baseline, route)
        return r2.decode_argv_report(r2.parse_pepola_value(baseline["value"]))

    def valid(self, args, page, query, start, **kw):
        raw = b"".join(a + b"\0" for a in args)
        self.assertLessEqual(len(raw), CAP)
        result = self.report(raw, page, query, start, **kw)
        selected = args[query] if query < len(args) else b""
        marker = args.index(b"--") if b"--" in args else None
        expected = {
            "status": "ok", "arg_count": len(args), "empty_args": args.count(b""),
            "dashdash_index": marker,
            "after_dashdash": len(args) - marker - 1 if marker is not None else 0,
            "selected_exists": query < len(args), "selected_len": len(selected),
            "selected_window": selected[start:start+64],
            "selected_truncated": len(selected) > start + 64,
            "stream_digest": r2.independent_digest2(raw),
            "selected_digest": r2.independent_digest2(selected),
            "err_offset": 0, "io_fail": ("none", []),
        }
        self.assertEqual(result, expected)
        return result

    def test_frozen_reader_boundary_and_new_tail(self):
        raw = self.work / "old-limit"
        raw.write_bytes(b"a" * 65535 + b"\0")
        p = subprocess.run([self.compiler, "run", HERE / "r2_reader.pep", "--entry", ENTRY,
                            "--json", "--fuel", str(MAX), "--read-file", f"0={raw}", "--",
                            "0", "4096", "0", "65530"], capture_output=True, timeout=90, check=True)
        old = r2.decode_argv_report(r2.parse_pepola_value(json.loads(p.stdout)["value"]))
        self.assertEqual((old["status"], old["err_offset"]), ("limit_exceeded", 65535))
        for length in (65534, 65535, 65536, 65537):
            with self.subTest(length=length):
                self.valid([b"a" * (length-1)], 4096, 0, 65530, trace=True)
        prefix = b"a" * 65536
        left = self.valid([prefix + b"x"], PAGE, 0, 65535)
        right = self.valid([prefix + b"y"], PAGE, 0, 65535)
        self.assertNotEqual(left["selected_digest"], right["selected_digest"])
        self.assertNotEqual(left["selected_window"], right["selected_window"])

    def test_page_splits_and_double_dash(self):
        # Every possible split inside a four-byte scalar at the first 64 KiB boundary.
        for width in (1, 2, 3):
            data = b"a" * (PAGE - width) + "\U0001f30d".encode() + b"z"
            self.valid([data], PAGE, 0, PAGE-3)
        args = [b"a" * (PAGE-2), b"--", b"", b"--json", b"-1", b"--", b"two words"]
        for query in (1, 2, 3, 4, 5, 6):
            self.valid(args, PAGE, query, 0)
        self.valid(args, 7, 3, 0)
        self.valid([b"--x", b"--", b"\xe2\x82\xac", b""], 1, 2, 1)
        self.valid([b"a"*129], 63, 0, 64)
        self.valid([b"a"*129], 65, 0, 65)
        self.valid([b"missing"], MAX, MAX, MAX)
        self.valid([], PAGE, 0, 0)

    def test_cap_and_first_extra_byte(self):
        self.valid([b"x" * (CAP-2)], PAGE, 0, CAP-5, trace=True)
        self.valid([b"x" * (CAP-1)], PAGE, 0, CAP-5, trace=True)
        result = self.report(b"x" * CAP + b"\0", PAGE, 0, CAP-5, trace=True)
        self.assertEqual((result["status"], result["err_offset"]), ("limit_exceeded", CAP))
        self.assertFalse(result["selected_exists"])

    def test_malformed_tail_and_failed_cleanup(self):
        prefix = b"A"*65535
        for tail, status, offset in (
            (b"\xff\0", "bad_utf8", 65535),
            (b"\xe2\0", "bad_utf8", 65536),
            (b"\xe2\x82", "bad_utf8", 65537),
            (b"tail", "bad_frame", 65539),
        ):
            with self.subTest(tail=tail):
                result = self.report(prefix + tail, PAGE, 0, 65530)
                self.assertEqual((result["status"], result["err_offset"]), (status, offset))
                self.assertEqual(result["selected_window"], b"")
        fault = (b"slot=0\nbytes_hex=61006200\nread_error=read_failed\n"
                 b"read_error_after=3\nclose_error=close_failed\n")
        result = self.report(b"other\0", 2, 0, 0, fixture=fault)
        self.assertEqual(result["status"], "io_err")
        self.assertEqual(result["io_fail"], ("some", [("io_failure", [
            ("io_error", ["read_failed"]), ("some", [("io_error", ["close_failed"])]), 0])]))
        self.valid([b"again"], 2, 0, 0)


if __name__ == "__main__":
    unittest.main()
