"""R6 packet, emitter and real C bridge regression controls."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import r6_program as program
    from .r6_wire import pack
else:
    import r6_program as program
    from r6_wire import pack


ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
EXE = ".exe" if os.name == "nt" else ""


def sources():
    return [f"module m{i:02d}\nfn shared()->u32!{{}}={i}\n".encode("ascii")
            for i in range(31)] + [(ROOT / "stdlib/math.pep").read_bytes()]


class R6PacketTests(unittest.TestCase):
    def test_wire_layout_and_boundaries(self):
        raw = sources()
        raw[8] = b"\x00\xe2\x82\xac\r\n"
        packet = pack(raw, [10, 20, 7], offset=19)
        self.assertEqual(packet[:12], b"R6\x01\x00\x13\x00\x00\x00\x03\x00\x00\x00")
        for i, source in enumerate(raw):
            self.assertEqual(struct.unpack_from("<BBH", packet, 12 + 4*i),
                             (i, int(i == 31), len(source)))
        self.assertEqual(packet[140:], b"".join(raw) + b"10\n20\n7\n")
        for bad in ([], [-1], [True], [2**32], [3] * 65):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pack(raw, bad)
        for bad in (raw[:-1], raw + [b"extra"], [b"x" * 65536] + raw[1:],
                    [b"x" * 8193] * 32):
            with self.assertRaises(ValueError):
                pack(bad, [1])

    def test_refuses_disagreeing_emit_c_before_using_cc(self):
        with tempfile.TemporaryDirectory() as tmp:
            cc = Path(tmp) / "driver"
            cc.write_bytes(b"unused fixture")
            commands = []

            def mismatch(cmd, **kwargs):
                commands.append(cmd)
                if cmd[1] == "check":
                    data = b'{"ok":true,"source_id":"a","native":{"symbol":"r6_entry","c_bytes":2}}'
                elif "--json" in cmd:
                    data = b'{"ok":true,"source_id":"a","source":"ac"}'
                else:
                    data = b"ab"
                return subprocess.CompletedProcess(cmd, 0, data, b"")

            target = Path(tmp) / "program"
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                program.build(cc, cc, target, run=mismatch)
            self.assertEqual([cmd[1] for cmd in commands], ["check", "emit-c", "emit-c"])
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(tmp).iterdir()), [cc])


class R6WorkerTests(unittest.TestCase):
    """Local regression fallback is never used to freeze a reference compiler."""

    @classmethod
    def setUpClass(cls):
        compiler = next((os.environ[name] for name in
                         ("PEPOLA_R6_COMPILER", "PEPOLA_R3_COMPILER", "PEPOLA_R2_COMPILER")
                         if os.environ.get(name)), None)
        cls.compiler = Path(compiler) if compiler else ROOT / "target/release" / ("pepola" + EXE)
        if compiler is None and not cls.compiler.is_file():
            raise unittest.SkipTest("Build the release compiler or set PEPOLA_R6_COMPILER")
        cls.compiler = cls.compiler.resolve(strict=True)
        directory = tempfile.TemporaryDirectory(prefix="r6 test ")
        cls.addClassCleanup(directory.cleanup)
        cls.base = Path(directory.name)
        cls.worker = cls.base / ("worker" + EXE)
        cls.snapshot = cls.base / "raw input"
        cls.sources = sources()
        cls.cc = shutil.which(os.environ.get("ZIG", "zig") if EXE else "cc")
        if not cls.cc:
            raise RuntimeError("Missing C tool for the R6 worker")
        cls.flags = ("cc", "-target", "x86_64-windows-gnu", "-g0", "-s",
                     "-fsanitize-undefined-strip-path-components=-1") if EXE else ()
        cls.record = program.build(cls.compiler, cls.cc, cls.worker, cflags=cls.flags)

    def invoke(self, data, *, mode=2, pad=0, reuse=0, fuel=10**9, quota=MIB,
               fixture=None, status=0, code="ok"):
        self.snapshot.write_bytes(data)
        cmd = [self.worker, self.snapshot, *map(str, (mode, pad, reuse, fuel, quota))]
        if fixture is not None:
            path = self.base / "input.fix"
            path.write_bytes(fixture)
            cmd.append(path)
        result = subprocess.run(cmd, cwd=self.base, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result.stderr)
        info = json.loads(result.stderr)
        self.assertIs(info["ok"], status == 0)
        self.assertEqual(info["code"], code)
        self.assertEqual((info["live"], info["handles"]), (0, 0))
        self.assertEqual(info["bytes"], len(result.stdout))
        return info, result.stdout

    def test_connected_emitter_changes_header_and_executed_result(self):
        self.assertEqual(hashlib.sha256(self.worker.read_bytes()).hexdigest(),
                         self.record["sha256"])
        with self.assertRaises(FileExistsError):
            program.build(self.compiler, self.cc, self.worker, cflags=self.flags)
        for mode, values, offset in ((1, [10, 20], 0), (2, [10, 20, 7], 0),
                                     (2, [10, 20, 251], 42)):
            with self.subTest(mode=mode, values=values):
                raw = pack(self.sources, values, offset=offset)
                info, emitted = self.invoke(raw, mode=mode)
                self.assertEqual(emitted, program.expected_c(self.sources, values, mode, 0, offset))
                self.assertEqual((info["count"], info["sum"]), (len(values), sum(values)))
                self.assertEqual(info["offset"], offset + sum(len(str(x)) + 1 for x in values[:-1]))
                self.assertEqual(info["width"], len(str(values[-1])))
                self.assertEqual((info["shared"], info["rollbacks"], info["files"]), (1, 1, 32))
                source = self.base / "generated.c"
                source.write_bytes(emitted)
                image = self.base / (f"sum-{mode}-{offset}" + EXE)
                cmd = [self.cc, *self.flags, "-std=c11", "-ffp-contract=off",
                       "-O2", "-I", ROOT / "native", source, "-o", image]
                if mode == 1:
                    cmd.append(ROOT / "verification/r6_caller.c")
                if sys.platform == "linux":
                    cmd.append("-lm")
                subprocess.run(cmd, check=True, timeout=180, cwd=self.base)
                result = subprocess.run([image], capture_output=True, timeout=10, cwd=self.base)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, f"{sum(values)}\n".encode(), b""))

    def test_real_split_and_interpreter_agree_with_bridge(self):
        raw = pack(self.sources, [4294967295])
        info, emitted = self.invoke(raw)
        self.assertEqual(info["sum"], 4294967295)
        self.assertEqual(emitted, program.expected_c(self.sources, [4294967295], 2, 0))
        p = subprocess.run(
            [self.compiler, "run", ROOT / "verification/r6_program.pep", "--entry", program.ENTRY,
             "--json", "--read-file", f"0={self.snapshot}", "--resource-trace",
             "--fuel", "1000000000", "--", "2", "0", "0"],
            check=True, capture_output=True, timeout=60,
        )
        reads = [row["bytes"] for row in map(json.loads, p.stderr.splitlines())
                 if row["event"] == "file_read"]
        self.assertEqual(reads[:2], [140, sum(map(len, self.sources[:8])) + 1])
        self.assertEqual((sum(reads), reads[-1]), (len(raw), 0))
        self.assertEqual(json.loads(p.stdout)["steps"], info["steps"])
        changed = self.sources.copy()
        changed[8] = changed[8].replace(b"shared", b"unique")
        after, code = self.invoke(pack(changed, [4294967295]))
        self.assertEqual(after["shared"], 0)
        self.assertNotEqual(after["ninth"], info["ninth"])
        self.assertNotEqual(code, emitted)

    def test_rejects_header_and_record_faults_and_recovers(self):
        packet = pack(self.sources, [10, 20, 7])
        baseline = self.invoke(packet)
        duplicate = bytearray(packet)
        duplicate[12 + 9 * 4] = 8
        for broken in (packet[:139], packet[1:], duplicate, pack(self.sources, [7], embedded=9),
                       pack([b""] + self.sources[1:], [7])):
            with self.subTest(length=len(broken)):
                _, body = self.invoke(broken, status=1, code="bad_snapshot")
                self.assertEqual(body, b"")
                self.assertEqual(self.invoke(packet), baseline)
        for broken in (packet[:-1], packet[:-2] + b"07\n", packet + b"1\n",
                       packet[:-2] + b"4294967296\n", packet[:-2] + b"@\n",
                       pack(self.sources, [4294967295, 1]),
                       pack(self.sources, [0], offset=4294967295)):
            with self.subTest(tail=broken[-14:]):
                _, body = self.invoke(broken, status=1, code="bad_record")
                self.assertEqual(body, b"")
                self.assertEqual(self.invoke(packet), baseline)

    def test_read_cleanup_quota_and_fuel_isolation(self):
        raw = pack(self.sources, [10, 20])
        good = self.invoke(raw)
        for fault, code, secondary in (
            (b"open_error=open_denied", "open_denied", ""),
            (b"read_error=read_failed\nclose_error=close_failed", "read_failed", "close_failed"),
            (b"cancel_on_read=1", "cancelled", ""),
            (b"close_uncertain=1", "close_uncertain", ""),
        ):
            with self.subTest(fault=fault):
                info, body = self.invoke(raw, status=5, code=code,
                                         fixture=b"slot=0\nbytes_hex=01020304\n" + fault + b"\n")
                self.assertEqual((info["secondary"], body), (secondary, b""))
                self.assertEqual(self.invoke(raw), good)
        info = good[0]
        self.assertEqual(self.invoke(raw, quota=info["peak"], fuel=info["steps"]), good)
        self.invoke(raw, quota=info["peak"] - 1, status=5, code="quota_exceeded")
        self.invoke(raw, fuel=info["steps"] - 1, status=4, code="L001")
        self.invoke(raw, fuel=0, status=4, code="L001")
        self.assertEqual(self.invoke(raw), good)

    def test_transfer_boundaries_and_cache_decision(self):
        raw = b"A\x00\xe2\x82\xac" + bytes(range(256)) * 256
        self.assertEqual(self.invoke(raw, mode=0)[1], raw)
        self.assertEqual(self.invoke(b"", mode=0)[1], b"")
        packet = pack(self.sources, [0])
        for mask in (0, 7, 11, 13, 14, 15, 31):
            self.assertEqual(self.invoke(packet, reuse=mask)[0]["reuse"], int(mask == 15))
        for pad in (MIB + 1, 8 * MIB - len(program.expected_c(self.sources, [0], 2, 0))):
            info, body = self.invoke(packet, pad=pad)
            self.assertEqual(body, program.expected_c(self.sources, [0], 2, pad))
            self.assertGreater(info["chunks"], 16)
            self.assertLess(info["peak"], MIB)
        self.assertEqual(self.invoke(packet, pad=pad + 1, status=4, code="L001")[1], b"")

    def test_maximum_snapshot_and_operation_count(self):
        modules = [b"x" * 8192 for _ in range(32)]
        values = list(range(64))
        info, body = self.invoke(pack(modules, values))
        self.assertEqual(body, program.expected_c(modules, values, 2, 0))
        self.assertEqual((info["files"], info["sum"], info["count"]), (32, 2016, 64))


if __name__ == "__main__":
    unittest.main()
