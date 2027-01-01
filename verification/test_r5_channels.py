"""Independent controls for the pre-install captures and R5 channel verifier."""

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest

if __package__:
    from . import r5_channels as channels, r5_protocol as protocol
else:
    import r5_channels as channels
    import r5_protocol as protocol


class ChannelTests(unittest.TestCase):
    def test_package_changes_only_the_last_padding_byte(self):
        main, deps = channels.package(0)
        other, trimmed = channels.package(1)
        self.assertFalse(main.endswith(b"\n"))
        self.assertEqual(other, main)
        self.assertEqual(len(main) + sum(map(len, deps)), 262144)
        self.assertLessEqual(max(map(len, deps)), 65535)
        self.assertEqual(trimmed, deps[:3] + [deps[3][:-1]])
        self.assertEqual(deps[-1][-1:], b" ")

    def test_framed_transfer_controls_with_split_utf8(self):
        cases = {tag: (wire, reason) for tag, wire, reason in channels.wire_cases()}
        wire, status = cases["intact"]
        self.assertEqual(status, 0)
        self.assertEqual(len(wire), 56)
        self.assertEqual(struct.unpack_from(">BIIII", wire), (1, 7, 42, 0, 3))
        self.assertEqual(struct.unpack_from(">BIIII", wire, 20), (1, 7, 42, 3, 2))
        self.assertEqual(wire[17:20] + wire[37:39], b"A\x00\xe2\x82\xac")
        self.assertEqual(struct.unpack_from(">BIIII", wire, 39), (2, 7, 42, 5, 5))
        self.assertEqual(cases["missing"], (wire[:39], 1))
        self.assertEqual(cases["duplicate"], (wire[:20] + wire, 5))
        self.assertEqual(cases["reorder"], (wire[20:39] + wire[:20] + wire[39:], 6))
        self.assertEqual(cases["excess"], (wire + b"x", 9))
        self.assertEqual(struct.unpack_from(">I", cases["request"][0], 1), (8,))

    def test_versioned_channel_detects_identity_length_and_byte_changes(self):
        raw = channels.FIVE
        packets = list(protocol.frames(raw, 7, protocol.DIAGNOSTIC, first=3))
        for bad in (packets[:-1], packets[::-1], packets[:1] + packets,
                    [packets[0][:-1], *packets[1:]],
                    list(protocol.frames(raw, 8, protocol.DIAGNOSTIC)),
                    list(protocol.frames(raw, 7, protocol.REPLY))):
            with self.subTest(bad=bad), self.assertRaises(protocol.Failure):
                protocol.receive(bad, protocol.Sink(), 7, protocol.DIAGNOSTIC, 5, protocol.sha(raw))
        with self.assertRaisesRegex(protocol.Failure, "integrity"):
            protocol.transfer(raw, 7, protocol.DIAGNOSTIC, 5, first=3, fault="replace")
        self.assertEqual(protocol.transfer(raw, 7, protocol.DIAGNOSTIC, 5, first=3, fault="short"), raw)
        sink = protocol.Sink("flush")
        with self.assertRaisesRegex(protocol.Failure, "flush_failed"):
            protocol.transfer(raw, 7, protocol.DIAGNOSTIC, 5, first=3, sink=sink)
        self.assertEqual((sink.accepted, sink.flushes), (len(raw), 1))

    def test_command_success_does_not_hide_bad_semantics(self):
        for wrong in ({}, {"raw_ok": 1}, {"raw_ok": False}):
            with self.assertRaisesRegex(ValueError, "raw_ok"):
                channels.check_fields("package", wrong, {"raw_ok": True})
        with self.assertRaisesRegex(ValueError, "reply_exits"):
            channels.check_fields("session", {"reply_exits": [0, 2]}, {"reply_exits": [2, 0]})

    def test_pinned_reference_streams_and_mutation_controls(self):
        default = Path(__file__).resolve().parents[1] / "target" / "release"
        path = default / ("pepola.exe" if os.name == "nt" else "pepola")
        compiler = os.environ.get("PEPOLA_R6_COMPILER")
        if compiler is None and not path.is_file():
            self.skipTest("Build the release compiler or set PEPOLA_R6_COMPILER")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            records = channels.prepare(Path(compiler) if compiler else path, work)["records"]
            self.assertEqual([r["exit"] for r in records], [0, 0, 4, 4, 4])
            inputs = work / "channel-inputs"
            self.assertEqual((inputs / "fix.out").read_bytes(), channels.FIX)
            raw = (inputs / "allocations.err").read_bytes()
            channels.trace_order(raw)
            rows = raw.splitlines(keepends=True)
            self.assertEqual(len(rows), 2225)
            self.assertEqual(json.loads(rows[1024])["event"], "truncated")
            with self.assertRaises(ValueError):
                channels.trace_order(b"".join(rows[:-1]))
            rows[1025], rows[1026] = rows[1026], rows[1025]
            with self.assertRaisesRegex(ValueError, "out-of-order"):
                channels.trace_order(b"".join(rows))
            with self.assertRaises(FileExistsError):
                channels.prepare(Path(compiler) if compiler else path, work)


if __name__ == "__main__":
    unittest.main()
