#!/usr/bin/env python3
"""Stage 0 R2 verification harness and independent oracle for verification/r2_reader.pep.

All byte retention, chunked reading, framed transfer verification, UTF-8/escape/limit
scanning, canonical span mapping, one-read edit rechecking, line/byte-column calculation,
package accounting, and channel parsing are executed inside PePoLa
(verification/r2_core.pep, verification/r2_channels.pep, verification/r2_reader.pep)
via the frozen Phase 5 reference compiler B (interpreter + compiled native -O0 and -O2).

Python only builds fixtures, validates compiler identity, runs B and the compiled PePoLa
executables with bounded timeouts, computes independent expected answers, checks
per-identity resource conservation, executes planted negative controls in disposable
copies across all routes, validates bundle completeness, and records complete evidence.

Every verification check uses ``require()`` raising ``VerificationError`` so disabled
Python assertions (``python3 -O``) cannot bypass verification.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import platform
import queue
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
R2_CORE_PEP = ROOT / "verification" / "r2_core.pep"
R2_CHANNELS_PEP = ROOT / "verification" / "r2_channels.pep"
R2_PEP = ROOT / "verification" / "r2_reader.pep"
R2_MODULES = (R2_CORE_PEP, R2_CHANNELS_PEP, R2_PEP)

R2_ENTRIES = (
    "read_transport",
    "read_framed",
    "analyze_source",
    "recheck_edit",
    "check_package",
    "read_typed_line",
    "read_session_stream",
    "validate_fixture_channel",
    "parse_argv_channel",
)

# Pinned frozen Phase 5 reference compiler B identities (commit 5ec213aad9e322932cee98390b799a825b1adc6a).
PINNED_B_COMMIT = "5ec213aad9e322932cee98390b799a825b1adc6a"
PINNED_B_VERSION = "pepola 0.2.3 (K + modules)"
PINNED_B_SHA256_BY_PLATFORM: dict[tuple[str, str], str] = {
    ("Darwin", "arm64"): "1642511e292ba72d3898b9e334ffea1c48d6f7300be533846ff362e8b61317e8",
}

EXPECTED_TEST_IDS: tuple[str, ...] = (
    "T1.1_five_bytes_all_splits_file",
    "T1.2_five_bytes_splits_fixture",
    "T1.3_exact_cap_vs_plus_one",
    "T1.4_empty_transport",
    "T1.5_faults_recovery_cancel_reclaim",
    "T2.1_valid_framed_transfer_all_chunks",
    "T2.2_framed_protocol_rejections",
    "T2.3_same_length_substitution_detected",
    "T3.1_handoff_ex1_previous_splits",
    "T3.2_handoff_ex2_multibyte_splits",
    "T3.3_handoff_ex3_whole_and_isolated",
    "T3.4_escapes_arrows_utf8_split_reads",
    "T3.5_reordered_effects_and_discontiguous",
    "T4.1_lf_crlf_cr_parity_and_distinct_ids",
    "T5.1_lexical_encoding_size_boundaries",
    "T6.1_package_262144_deps_shared_embedded",
    "T6.2_one_read_edit_recheck_and_stdin",
    "T7.1_ch1_command_args",
    "T7.2_ch3_typed_values_16mib",
    "T7.3_ch4_session_requests",
    "T7.4_ch5_io_fixtures",
    "T7.5_ch6_replies_broken_pipe_route_order",
    "T7.6_ch7_trace_records_and_routing",
    "T8.1_documented_b_limitations",
    "T9.1_planted_negative_controls_and_restore",
)

# Cases whose PePoLa execution must cover all 3 routes (interp, O0, O2)
REQUIRED_THREE_ROUTE_TEST_IDS = frozenset(
    {
        "T1.1_five_bytes_all_splits_file",
        "T1.2_five_bytes_splits_fixture",
        "T1.3_exact_cap_vs_plus_one",
        "T1.4_empty_transport",
        "T1.5_faults_recovery_cancel_reclaim",
        "T2.1_valid_framed_transfer_all_chunks",
        "T2.2_framed_protocol_rejections",
        "T2.3_same_length_substitution_detected",
        "T3.1_handoff_ex1_previous_splits",
        "T3.2_handoff_ex2_multibyte_splits",
        "T3.3_handoff_ex3_whole_and_isolated",
        "T3.4_escapes_arrows_utf8_split_reads",
        "T3.5_reordered_effects_and_discontiguous",
        "T4.1_lf_crlf_cr_parity_and_distinct_ids",
        "T5.1_lexical_encoding_size_boundaries",
        "T6.1_package_262144_deps_shared_embedded",
        "T6.2_one_read_edit_recheck_and_stdin",
        "T7.1_ch1_command_args",
        "T7.2_ch3_typed_values_16mib",
        "T7.3_ch4_session_requests",
        "T7.4_ch5_io_fixtures",
        "T9.1_planted_negative_controls_and_restore",
    }
)

# Cases that must include direct frozen-B host cross-check invocations
REQUIRED_HOST_B_TEST_IDS = frozenset(
    {
        "T3.1_handoff_ex1_previous_splits",
        "T3.2_handoff_ex2_multibyte_splits",
        "T3.4_escapes_arrows_utf8_split_reads",
        "T3.5_reordered_effects_and_discontiguous",
        "T4.1_lf_crlf_cr_parity_and_distinct_ids",
        "T5.1_lexical_encoding_size_boundaries",
        "T6.1_package_262144_deps_shared_embedded",
        "T6.2_one_read_edit_recheck_and_stdin",
        "T7.1_ch1_command_args",
        "T7.2_ch3_typed_values_16mib",
        "T7.3_ch4_session_requests",
        "T7.4_ch5_io_fixtures",
        "T7.5_ch6_replies_broken_pipe_route_order",
        "T7.6_ch7_trace_records_and_routing",
        "T8.1_documented_b_limitations",
    }
)

REQUIRED_NATIVE_O2_TEST_IDS = frozenset(
    {
        "T7.4_ch5_io_fixtures",
        "T7.5_ch6_replies_broken_pipe_route_order",
    }
)

REQUIRED_MUTANT_IDS: tuple[str, ...] = ("nc1", "nc2", "nc3", "nc4", "nc5", "nc6", "nc7", "nc8")

DEFAULT_CMD_TIMEOUT_S = 120.0
LARGE_CMD_TIMEOUT_S = 300.0
INLINE_CAPTURE_LIMIT = 8192


class VerificationError(RuntimeError):
    """Assertion-safe verification failure (never stripped under python3 -O)."""


def require(cond: bool, message: str) -> None:
    if not cond:
        raise VerificationError(message)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Recursive-descent parser for PePoLa printed structured values
# ---------------------------------------------------------------------------


class _ValParser:
    def __init__(self, text: str) -> None:
        self.s = text
        self.n = len(text)
        self.i = 0

    def _ws(self) -> None:
        while self.i < self.n and self.s[self.i] in " \t\r\n":
            self.i += 1

    def parse(self) -> Any:
        self._ws()
        if self.i >= self.n:
            raise VerificationError("unexpected end of PePoLa value")
        ch = self.s[self.i]
        if ch.isdigit() or (ch == "-" and self.i + 1 < self.n and self.s[self.i + 1].isdigit()):
            j = self.i + (1 if ch == "-" else 0)
            while j < self.n and (self.s[j].isdigit() or self.s[j] in ".e-"):
                j += 1
            tok = self.s[self.i : j]
            self.i = j
            return int(tok) if "." not in tok and "e" not in tok else float(tok)
        if ch.isalpha() or ch == "_":
            j = self.i
            while j < self.n and (self.s[j].isalnum() or self.s[j] == "_"):
                j += 1
            ident = self.s[self.i : j]
            self.i = j
            self._ws()
            if self.i < self.n and self.s[self.i] == "(":
                self.i += 1
                args = []
                self._ws()
                if self.i < self.n and self.s[self.i] == ")":
                    self.i += 1
                    return (ident, args)
                while True:
                    args.append(self.parse())
                    self._ws()
                    if self.i < self.n and self.s[self.i] == ",":
                        self.i += 1
                        continue
                    if self.i < self.n and self.s[self.i] == ")":
                        self.i += 1
                        break
                    raise VerificationError(f"expected ',' or ')' at {self.i} in {self.s!r}")
                return (ident, args)
            if ident == "true":
                return True
            if ident == "false":
                return False
            if ident == "none":
                return ("none", [])
            if ident == "unit":
                return ("unit", [])
            return ident
        raise VerificationError(f"unexpected char {ch!r} at {self.i} in {self.s!r}")


def parse_pepola_value(text: str) -> Any:
    p = _ValParser(text)
    val = p.parse()
    p._ws()
    if p.i != p.n:
        raise VerificationError(f"trailing text {text[p.i:]!r} in {text!r}")
    return val


def decode_enum(val: Any, enum_name: str) -> str:
    require(
        isinstance(val, tuple) and val[0] == enum_name and len(val[1]) == 1 and isinstance(val[1][0], str),
        f"expected {enum_name}(variant), got {val!r}",
    )
    return val[1][0]


def decode_u8_list(val: Any, expected_len: int) -> list[int]:
    require(
        isinstance(val, tuple) and val[0] == "list" and len(val[1]) == expected_len,
        f"expected list(u8,{expected_len}), got {val!r}",
    )
    out: list[int] = []
    for idx, item in enumerate(val[1]):
        require(
            isinstance(item, tuple) and item[0] == "u8" and len(item[1]) == 1 and isinstance(item[1][0], int),
            f"expected u8(...) at index {idx}, got {item!r}",
        )
        out.append(item[1][0])
    return out


def decode_byte_window(val: Any) -> bytes:
    require(isinstance(val, tuple) and val[0] == "byte_window" and len(val[1]) == 2, f"expected byte_window, got {val!r}")
    count, lst = val[1]
    require(isinstance(count, int) and 0 <= count <= 64, f"invalid byte_window count {count!r}")
    raw = decode_u8_list(lst, 64)
    require(
        not any(b != 0 for b in raw[count:]),
        f"non-zero padding after count={count} in byte_window: {raw[count:]!r}",
    )
    return bytes(raw[:count])


def decode_loc(val: Any) -> tuple[int, int]:
    require(isinstance(val, tuple) and val[0] == "loc" and len(val[1]) == 2, f"expected loc, got {val!r}")
    return (val[1][0], val[1][1])


def decode_span(val: Any) -> tuple[int, int]:
    require(isinstance(val, tuple) and val[0] == "span" and len(val[1]) == 2, f"expected span, got {val!r}")
    return (val[1][0], val[1][1])


def decode_digest2(val: Any) -> tuple[int, int]:
    require(isinstance(val, tuple) and val[0] == "digest2" and len(val[1]) == 2, f"expected digest2, got {val!r}")
    return (val[1][0], val[1][1])


def decode_opt_u32(val: Any) -> int | None:
    if val == ("none", []):
        return None
    require(
        isinstance(val, tuple) and val[0] == "some" and len(val[1]) == 1 and isinstance(val[1][0], int),
        f"expected option(u32), got {val!r}",
    )
    return val[1][0]


def decode_transport_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "transport_report" and len(val[1]) == 13, f"bad transport_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "file_id": a[1],
        "origin": decode_enum(a[2], "origin_kind"),
        "byte_len": a[3],
        "eof_proven": a[4],
        "chunks_read": a[5],
        "line_breaks": a[6],
        "chunk_breaks": a[7],
        "err_offset": a[8],
        "excess_byte": a[9],
        "io_fail": a[10],
        "target_loc": decode_loc(a[11]),
        "window": decode_byte_window(a[12]),
    }


def decode_framed_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "framed_report" and len(val[1]) == 9, f"bad framed_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "file_id": a[1],
        "byte_len": a[2],
        "eof_proven": a[3],
        "chunks_accepted": a[4],
        "err_reason": a[5],
        "err_offset": a[6],
        "io_fail": a[7],
        "window": decode_byte_window(a[8]),
    }


def decode_source_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "source_report" and len(val[1]) == 22, f"bad source_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "file_id": a[1],
        "origin": decode_enum(a[2], "origin_kind"),
        "is_named": a[3],
        "eof_proven": a[4],
        "chunks_read": a[5],
        "raw_len": a[6],
        "fmt_len": a[7],
        "fmt_over_limit": a[8],
        "fmt_map": decode_enum(a[9], "fmt_map_kind"),
        "line_breaks": a[10],
        "arrows": a[11],
        "err_offset": a[12],
        "err_end": a[13],
        "diag_span": decode_span(a[14]),
        "diag_loc": decode_loc(a[15]),
        "io_fail": a[16],
        "focus_loc": decode_loc(a[17]),
        "raw_span": decode_span(a[18]),
        "fmt_span": decode_span(a[19]),
        "raw_slice": decode_byte_window(a[20]),
        "fmt_slice": decode_byte_window(a[21]),
    }


def decode_edit_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "edit_report" and len(val[1]) == 15, f"bad edit_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "file_id": a[1],
        "origin": decode_enum(a[2], "origin_kind"),
        "recheck_ok": a[3],
        "orig_survived": a[4],
        "src_opens": a[5],
        "orig_len": a[6],
        "cand_len": a[7],
        "focus_loc": decode_loc(a[8]),
        "edit_span": decode_span(a[9]),
        "orig_digest": decode_digest2(a[10]),
        "cand_digest": decode_digest2(a[11]),
        "io_fail": a[12],
        "orig_window": decode_byte_window(a[13]),
        "cand_window": decode_byte_window(a[14]),
    }


def decode_package_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "package_report" and len(val[1]) == 11, f"bad package_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "entry_raw_len": a[1],
        "entry_fmt_len": a[2],
        "imports_raw_len": a[3],
        "raw_total": a[4],
        "fmt_total": a[5],
        "raw_ok": a[6],
        "fmt_ok": a[7],
        "unique_deps": a[8],
        "embedded_deps": a[9],
        "failed_slot": a[10],
    }


def decode_typed_line_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "typed_line_report" and len(val[1]) == 14, f"bad typed_line_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "raw_bytes": a[1],
        "line_bytes": a[2],
        "sig_len": a[3],
        "preview_truncated": a[4],
        "saw_nl": a[5],
        "saw_crlf": a[6],
        "extra_after_nl": a[7],
        "err_offset": a[8],
        "chunks_read": a[9],
        "u32_parsed": decode_opt_u32(a[10]),
        "line_digest": decode_digest2(a[11]),
        "io_fail": a[12],
        "payload": decode_byte_window(a[13]),
    }


def decode_session_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "session_report" and len(val[1]) == 16, f"bad session_report: {val!r}")
    a = val[1]
    rc = a[6]
    wlen = a[7]
    require(isinstance(wlen, int) and 0 <= wlen <= 64, f"invalid reply_window_len {wlen!r}")
    exits_all = decode_u8_list(a[8], 64)
    require(
        not any(b != 0 for b in exits_all[wlen:]),
        f"non-zero padding after reply_window_len={wlen} in session_report: {exits_all[wlen:]!r}",
    )
    return {
        "ok_replies": a[0],
        "recoverable_errors": a[1],
        "disallowed_flags": a[2],
        "unknown_flags": a[3],
        "bare_cr_seen": a[4],
        "frames_seen": a[5],
        "reply_count": rc,
        "reply_window_len": wlen,
        "reply_exits": exits_all[:wlen],
        "replies_digest": decode_digest2(a[9]),
        "last_exit": a[10],
        "quit_seen": a[11],
        "terminal_err": a[12],
        "terminal_status": decode_enum(a[13], "status_kind"),
        "terminal_offset": a[14],
        "io_fail": a[15],
    }


def decode_fixture_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "fixture_report" and len(val[1]) == 9, f"bad fixture_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "framing_ok": a[1],
        "semantic_ok": a[2],
        "byte_len": a[3],
        "eof_proven": a[4],
        "kv_lines": a[5],
        "err_line": a[6],
        "err_offset": a[7],
        "io_fail": a[8],
    }


def decode_argv_report(val: Any) -> dict[str, Any]:
    require(isinstance(val, tuple) and val[0] == "argv_report" and len(val[1]) == 13, f"bad argv_report: {val!r}")
    a = val[1]
    return {
        "status": decode_enum(a[0], "status_kind"),
        "arg_count": a[1],
        "empty_args": a[2],
        "dashdash_index": decode_opt_u32(a[3]),
        "after_dashdash": a[4],
        "err_offset": a[5],
        "selected_exists": a[6],
        "selected_len": a[7],
        "selected_truncated": a[8],
        "stream_digest": decode_digest2(a[9]),
        "selected_digest": decode_digest2(a[10]),
        "io_fail": a[11],
        "selected_window": decode_byte_window(a[12]),
    }


# ---------------------------------------------------------------------------
# Independent Python reference oracles & resource conservation checker
# ---------------------------------------------------------------------------


def independent_loc_and_breaks(raw: bytes, target_offset: int) -> tuple[tuple[int, int], int]:
    """Independent reference: 1-based line, 1-based BYTE column, CRLF counts as 1 break."""
    line = 1
    col = 1
    breaks = 0
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        is_crlf = b == 13 and i + 1 < n and raw[i + 1] == 10
        if is_crlf:
            breaks += 1
            if i < target_offset:
                line += 1
                col = 1
            i += 2
        elif b in (10, 13):
            breaks += 1
            if i < target_offset:
                line += 1
                col = 1
            i += 1
        else:
            if i < target_offset:
                col += 1
            i += 1
    return (line, col), breaks


def independent_digest2(data: bytes) -> tuple[int, int]:
    """Independent Python reference for r2_core.pep dual-prime polynomial digest."""
    h1, h2 = 1, 1
    for b in data:
        h1 = (h1 * 131 + b + 1) % 16777213
        h2 = (h2 * 137 + b + 17) % 16777199
    return (h1, h2)


def pack_framed_wire(frames: list[tuple[int, int, int, int, int, bytes]]) -> bytes:
    """Pack framed wire packets: (kind, req_id, file_id, offset, declared_len, payload)."""
    out = bytearray()
    for kind, req_id, file_id, offset, declared_len, payload in frames:
        out.extend(struct.pack(">BIIII", kind, req_id, file_id, offset, declared_len))
        out.extend(payload)
    return bytes(out)


def closed_pipe_write_fd() -> int:
    """Create a pipe whose read end is closed and PROVE write raises BrokenPipeError before returning."""
    rd, wr = os.pipe()
    os.close(rd)
    try:
        try:
            os.write(wr, b"x")
        except BrokenPipeError:
            return wr
        except OSError as exc:
            if exc.errno == errno.EPIPE or (os.name == "nt" and exc.errno == errno.EINVAL):
                return wr
            raise
        raise VerificationError("closed_pipe_write_fd failed: write to closed pipe did not raise EPIPE")
    except Exception:
        os.close(wr)
        raise


RESOURCE_EVENTS = frozenset(
    {
        "buf_alloc",
        "buf_free",
        "buf_alloc_fail",
        "file_open",
        "file_open_fail",
        "file_read",
        "file_read_fail",
        "file_cancel",
        "file_close",
        "file_close_fail",
        "file_close_uncertain",
        "recovery_transfer",
        "abort_halt",
        "supervisor_reclaim",
    }
)


def verify_resource_conservation(
    stderr_text: str,
    max_bytes: int | None = None,
    *,
    require_events: bool = True,
) -> dict[str, Any]:
    """Parse --resource-trace NDJSON on stderr and verify strict per-identity conservation & sequences."""
    events: list[dict[str, Any]] = []
    for raw_line in stderr_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if obj.get("event") in RESOURCE_EVENTS:
            events.append(obj)

    if require_events:
        require(bool(events), f"expected >= 1 resource trace events, got 0 from stderr:\n{stderr_text}")

    all_seen_ids: set[int] = set()
    live_bufs: dict[int, int] = {}
    live_files: set[int] = set()
    uncertain_files: set[int] = set()
    recoveries: set[int] = set()
    reclaims: list[dict[str, Any]] = []
    abort_seen = False
    pending_reclaim: set[int] = set()
    file_opens_by_slot: dict[int, int] = {}
    file_open_fails_by_slot: dict[int, int] = {}
    slot_open_close_seq: list[tuple[str, int, int | None]] = []
    peak_bytes = 0
    live_bytes = 0

    for ev in events:
        op = ev["event"]
        if abort_seen and op != "supervisor_reclaim":
            raise VerificationError(f"unexpected resource event {op!r} after abort_halt: {ev}")
        if op == "buf_alloc":
            rid = ev["id"]
            require(isinstance(rid, int) and rid not in all_seen_ids, f"duplicate/reused buf_alloc id {rid}")
            cap = ev["bytes"]
            require(isinstance(cap, int) and cap >= 0, f"invalid buf_alloc bytes: {ev}")
            all_seen_ids.add(rid)
            live_bufs[rid] = cap
            live_bytes += cap
            peak_bytes = max(peak_bytes, live_bytes)
            require(ev["live_bytes"] == live_bytes, f"live_bytes mismatch: {ev} vs {live_bytes}")
            require(ev["peak_bytes"] == peak_bytes, f"peak_bytes mismatch: {ev} vs {peak_bytes}")
        elif op == "buf_free":
            rid = ev["id"]
            require(rid in live_bufs, f"buf_free for unknown/inactive buf {rid}")
            cap = live_bufs.pop(rid)
            require(ev["bytes"] == cap, f"buf_free bytes mismatch: {ev} vs {cap}")
            live_bytes -= cap
            require(ev["live_bytes"] == live_bytes, f"live_bytes mismatch on buf_free: {ev}")
            if "peak_bytes" in ev:
                require(ev["peak_bytes"] == peak_bytes, f"peak_bytes mismatch on buf_free: {ev}")
        elif op == "buf_alloc_fail":
            require(isinstance(ev.get("bytes"), int) and ev["bytes"] >= 0, f"invalid buf_alloc_fail: {ev}")
            require(isinstance(ev.get("error"), str), f"missing error in buf_alloc_fail: {ev}")
        elif op == "file_open":
            rid = ev["id"]
            slot = ev.get("slot")
            require(isinstance(rid, int) and rid not in all_seen_ids, f"duplicate/reused file_open id {rid}")
            require(isinstance(slot, int) and 0 <= slot < 8, f"invalid file_open slot: {ev}")
            all_seen_ids.add(rid)
            live_files.add(rid)
            file_opens_by_slot[slot] = file_opens_by_slot.get(slot, 0) + 1
            slot_open_close_seq.append(("open", rid, slot))
        elif op == "file_open_fail":
            slot = ev.get("slot")
            require(isinstance(slot, int), f"invalid file_open_fail slot: {ev}")
            require(isinstance(ev.get("error"), str), f"missing error in file_open_fail: {ev}")
            file_open_fails_by_slot[slot] = file_open_fails_by_slot.get(slot, 0) + 1
        elif op == "file_read":
            rid = ev.get("id")
            bid = ev.get("buf_id")
            nbytes = ev.get("bytes")
            require(isinstance(rid, int) and rid in live_files, f"file_read for inactive/unknown file id {rid}: {ev}")
            require(isinstance(bid, int) and bid in live_bufs, f"file_read for inactive/unknown buf_id {bid}: {ev}")
            require(
                isinstance(nbytes, int) and 0 <= nbytes <= live_bufs[bid],
                f"file_read bytes {nbytes} out of range for buf cap {live_bufs[bid]}: {ev}",
            )
        elif op == "file_read_fail":
            rid = ev.get("id")
            require(isinstance(rid, int) and rid in live_files, f"file_read_fail for inactive/unknown file id {rid}: {ev}")
            require(isinstance(ev.get("error"), str), f"missing error in file_read_fail: {ev}")
        elif op == "file_cancel":
            rid = ev.get("id")
            require(isinstance(rid, int) and rid in live_files, f"file_cancel for inactive/unknown file id {rid}: {ev}")
        elif op in ("file_close", "file_close_fail"):
            rid = ev["id"]
            require(rid in live_files, f"{op} for unknown/inactive file {rid}")
            live_files.remove(rid)
            slot_open_close_seq.append((op, rid, None))
        elif op == "file_close_uncertain":
            rid = ev["id"]
            require(rid in live_files, f"file_close_uncertain for unknown/inactive file {rid}")
            live_files.remove(rid)
            uncertain_files.add(rid)
            slot_open_close_seq.append((op, rid, None))
        elif op == "recovery_transfer":
            rid = ev["id"]
            require(rid in uncertain_files, f"recovery_transfer without file_close_uncertain for id {rid}")
            uncertain_files.remove(rid)
            recoveries.add(rid)
            if "recovery_live" in ev:
                require(ev["recovery_live"] == len(recoveries), f"recovery_live mismatch: {ev}")
        elif op == "abort_halt":
            require(not abort_seen, f"duplicate abort_halt event: {ev}")
            ids = ev.get("identities")
            expected_ids = sorted(set(live_files) | set(live_bufs.keys()))
            require(ids == expected_ids, f"abort_halt identities {ids} != active {expected_ids}")
            abort_seen = True
            pending_reclaim = set(expected_ids)
        elif op == "supervisor_reclaim":
            require(abort_seen, f"supervisor_reclaim without prior abort_halt: {ev}")
            rid = ev["id"]
            require(rid in pending_reclaim, f"supervisor_reclaim for unexpected/duplicate id {rid}: {ev}")
            pending_reclaim.remove(rid)
            kind = ev["kind"]
            if kind == "buf":
                require(rid in live_bufs, f"supervisor_reclaim for unknown buf {rid}")
                cap = live_bufs.pop(rid)
                require(ev["bytes"] == cap, f"supervisor_reclaim bytes mismatch: {ev}")
                live_bytes -= cap
                reclaims.append(ev)
            elif kind == "file":
                require(rid in live_files, f"supervisor_reclaim for unknown file {rid}")
                live_files.remove(rid)
                reclaims.append(ev)
            else:
                raise VerificationError(f"unknown supervisor_reclaim kind: {ev}")

    require(not live_bufs, f"leaked byte_bufs at exit: {live_bufs}")
    require(not live_files, f"leaked file handles at exit: {live_files}")
    require(not uncertain_files, f"untransferred uncertain files at exit: {uncertain_files}")
    require(not pending_reclaim, f"unreclaimed abort_halt identities at exit: {sorted(pending_reclaim)}")
    require(live_bytes == 0, f"non-zero live_bytes at exit: {live_bytes}")
    if max_bytes is not None:
        require(peak_bytes <= max_bytes, f"peak_bytes {peak_bytes} > max_bytes {max_bytes}")
    return {
        "event_count": len(events),
        "peak_bytes": peak_bytes,
        "end_live_bytes": live_bytes,
        "end_open_files": len(live_files),
        "recoveries": sorted(recoveries),
        "reclaims": len(reclaims),
        "file_opens_by_slot": {str(k): v for k, v in sorted(file_opens_by_slot.items())},
        "file_open_fails_by_slot": {str(k): v for k, v in sorted(file_open_fails_by_slot.items())},
        "slot_open_close_seq": slot_open_close_seq,
    }


# ---------------------------------------------------------------------------
# Compiler identity verification (Finding 10)
# ---------------------------------------------------------------------------


def normalize_host_system(val: str) -> str:
    """Normalize OS/platform identifiers (e.g. 'macOS-27.2.1-...' or 'Darwin') to canonical names."""
    s = val.strip().lower()
    if s.startswith("darwin") or s.startswith("macos") or s.startswith("mac os"):
        return "Darwin"
    if s.startswith("linux"):
        return "Linux"
    if s.startswith("win") or s.startswith("msys") or s.startswith("cygwin"):
        return "Windows"
    return val.strip()


def normalize_machine(val: str) -> str:
    """Normalize architecture identifiers (e.g. 'aarch64' -> 'arm64', 'AMD64' -> 'x86_64')."""
    s = val.strip().lower()
    if s in ("arm64", "aarch64"):
        return "arm64"
    if s in ("amd64", "x86_64", "x64"):
        return "x86_64"
    return val.strip()


def native_exe_name(stem: str, *, host_system: str | None = None) -> str:
    """Return platform-appropriate native executable filename ('.exe' on Windows)."""
    sys_name = normalize_host_system(host_system or platform.system())
    if sys_name == "Windows" and not stem.endswith(".exe"):
        return f"{stem}.exe"
    return stem


def expected_b_sha256_for_platform(system: str, machine: str) -> str | None:
    return PINNED_B_SHA256_BY_PLATFORM.get((normalize_host_system(system), normalize_machine(machine)))


def default_dev_compiler() -> Path:
    """Explicitly development-only compiler lookup (NEVER used by authoritative verify mode)."""
    env_b = os.environ.get("PEPOLA_R2_COMPILER")
    if env_b:
        return Path(env_b)
    rel = ROOT / "target" / "release" / ("pepola.exe" if os.name == "nt" else "pepola")
    if rel.exists():
        return rel
    return ROOT / "pepola"


def expected_b_sha256_for_host() -> str | None:
    return expected_b_sha256_for_platform(platform.system(), platform.machine())


def verify_compiler_identity(
    compiler: Path,
    *,
    mode: str,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify compiler executable identity BEFORE executing it in authoritative mode.

    In ``verify`` mode:
    - Compiler must exist and be a regular file.
    - When a host platform pin exists in ``PINNED_B_SHA256_BY_PLATFORM``, caller-supplied
      ``expected_sha256`` MUST NOT override it (only ``None`` or the exact pin is accepted).
    - SHA-256 is verified BEFORE invoking ``--version`` or any compiler subcommand so an
      untrusted/wrong same-version binary is never executed.
    - Then ``--version`` and an identity probe (``examples/previous.pep``) run.
    In ``dev`` mode:
    - Records actual SHA-256 and marks ``verified_b=False`` unless it matches a known pin.
    """
    require(mode in ("verify", "dev"), f"unknown mode {mode!r}")
    cpath = compiler.resolve()
    require(cpath.is_file(), f"compiler not found: {cpath}")
    actual_sha = sha256_file(cpath)

    host_pin = expected_b_sha256_for_host()
    if host_pin is not None:
        if mode == "verify":
            require(
                expected_sha256 is None or expected_sha256 == host_pin,
                f"verify mode forbids overriding pinned host B SHA-256 ({host_pin}) with {expected_sha256}",
            )
        pinned: str | None = host_pin
    else:
        pinned = expected_sha256

    if mode == "verify":
        require(
            pinned is not None,
            f"verify mode requires a pinned B SHA-256 for {(normalize_host_system(platform.system()), normalize_machine(platform.machine()))} "
            f"or explicit --expected-compiler-sha256",
        )
        require(
            actual_sha == pinned,
            f"compiler identity mismatch in verify mode: {cpath} has SHA-256 {actual_sha}, "
            f"expected pinned frozen B {pinned} (same-version compiler rejected before execution)",
        )
    verified_b = pinned is not None and actual_sha == pinned

    ver_proc = run_cmd([str(cpath), "--version"], timeout=15.0)
    require(
        ver_proc.exit_code == 0 and not ver_proc.timed_out,
        f"compiler --version failed (rc={ver_proc.exit_code}, timed_out={ver_proc.timed_out}): {ver_proc.stderr_text}",
    )
    ver_str = ver_proc.stdout_text.strip()
    require(ver_str == PINNED_B_VERSION, f"expected compiler version {PINNED_B_VERSION!r}, got {ver_str!r}")

    # Smoke-probe real execution on examples/previous.pep so a stub script printing --version fails immediately
    probe_src = ROOT / "examples" / "previous.pep"
    if probe_src.is_file():
        probe = run_cmd([str(cpath), "run", str(probe_src), "--json", "--", "42"], timeout=30.0)
        require(
            probe.exit_code == 0 and not probe.timed_out,
            f"compiler identity probe failed on previous.pep: rc={probe.exit_code} {probe.stdout_text} {probe.stderr_text}",
        )
        pj = probe.json_stdout()
        require(
            pj.get("ok") is True and pj.get("value") == "some(41)" and pj.get("tool_version") == "0.2.3",
            f"unexpected compiler identity probe payload: {pj}",
        )

    return {
        "mode": mode,
        "compiler_path": str(cpath),
        "compiler_sha256": actual_sha,
        "expected_sha256": pinned,
        "verified_b": verified_b,
        "version": ver_str,
        "pinned_commit": PINNED_B_COMMIT,
    }


# ---------------------------------------------------------------------------
# Bounded wall-clock deadline I/O helpers for interactive / pipe subprocesses
# ---------------------------------------------------------------------------


class ThreadedFdReader:
    """Demand-driven threaded deadline reader for raw pipe FDs (Windows-safe: no select.select).

    Issues os.read() ONLY on explicit demand so mid-stream pipe closure (e.g. reading 64 bytes
    of emit-c before closing stdout to trigger EPIPE) never eagerly drains the pipe buffer.
    """

    def __init__(self, fd: int) -> None:
        self.fd = fd
        self._req_q: queue.Queue[int | None] = queue.Queue()
        self._res_q: queue.Queue[bytes] = queue.Queue()
        self._carry = bytearray()
        self._inflight = False
        self._eof = False
        self._closed = False
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    @property
    def is_done(self) -> bool:
        return self._eof or self._closed

    def _worker(self) -> None:
        try:
            while True:
                nbytes = self._req_q.get()
                if nbytes is None:
                    break
                try:
                    chunk = os.read(self.fd, nbytes)
                except OSError:
                    chunk = b""
                self._res_q.put(chunk)
                if not chunk:
                    break
        finally:
            self._eof = True

    def _read_chunk(self, max_bytes: int, deadline: float) -> tuple[bytes, bool]:
        if self._eof:
            return b"", False
        if not self._inflight:
            self._req_q.put(max_bytes)
            self._inflight = True
        rem = deadline - time.monotonic()
        try:
            if rem <= 0.0:
                chunk = self._res_q.get_nowait()
            else:
                chunk = self._res_q.get(timeout=rem)
        except queue.Empty:
            return b"", True
        self._inflight = False
        if not chunk:
            self._eof = True
        return chunk, False

    def read_line(
        self,
        deadline: float,
        carry: bytearray,
        *,
        max_line_bytes: int = 1_048_576,
    ) -> tuple[bytes, bool]:
        if self._carry:
            carry.extend(self._carry)
            self._carry.clear()
        nl_idx = carry.find(b"\n")
        if nl_idx != -1:
            out = bytes(carry[: nl_idx + 1])
            del carry[: nl_idx + 1]
            return out, False
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                partial = bytes(carry)
                carry.clear()
                return partial, True
            chunk, timed_out = self._read_chunk(4096, deadline)
            if timed_out:
                partial = bytes(carry)
                carry.clear()
                return partial, True
            if not chunk:
                eof_bytes = bytes(carry)
                carry.clear()
                return eof_bytes, False
            carry.extend(chunk)
            nl_idx = carry.find(b"\n")
            if nl_idx != -1:
                out = bytes(carry[: nl_idx + 1])
                del carry[: nl_idx + 1]
                return out, False
            require(len(carry) <= max_line_bytes, f"line exceeded max_line_bytes={max_line_bytes} before LF")

    def read_exact(self, nbytes: int, deadline: float) -> tuple[bytes, bool]:
        buf = bytearray()
        if self._carry:
            take = min(nbytes, len(self._carry))
            buf.extend(self._carry[:take])
            del self._carry[:take]
        while len(buf) < nbytes:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return bytes(buf), True
            need = nbytes - len(buf)
            chunk, timed_out = self._read_chunk(need, deadline)
            if timed_out:
                return bytes(buf), True
            if not chunk:
                return bytes(buf), False
            buf.extend(chunk[:need])
            if len(chunk) > need:
                self._carry.extend(chunk[need:])
        return bytes(buf), False

    def drain(self, deadline: float, *, max_bytes: int = 4_194_304) -> tuple[bytes, bool]:
        buf = bytearray()
        if self._carry:
            take = min(max_bytes, len(self._carry))
            buf.extend(self._carry[:take])
            self._carry.clear()
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0.0:
                return bytes(buf), True
            chunk, timed_out = self._read_chunk(4096, deadline)
            if timed_out:
                return bytes(buf), True
            if not chunk:
                return bytes(buf), False
            if len(buf) < max_bytes:
                buf.extend(chunk[: max_bytes - len(buf)])

    def has_data_within(self, timeout_s: float, carry: bytearray) -> bool:
        if carry or self._carry:
            return True
        if self._eof:
            return True
        chunk, timed_out = self._read_chunk(4096, time.monotonic() + timeout_s)
        if timed_out:
            return False
        if chunk:
            carry.extend(chunk)
        return True

    def close(self, *, join_timeout_s: float = 0.5) -> None:
        if self._closed:
            return
        self._closed = True
        self._req_q.put(None)
        if self._thread.is_alive():
            self._thread.join(timeout=join_timeout_s)


_FD_READERS_LOCK = threading.Lock()
_FD_READERS: dict[int, ThreadedFdReader] = {}


def _get_threaded_reader(fd: int) -> ThreadedFdReader:
    with _FD_READERS_LOCK:
        reader = _FD_READERS.get(fd)
        if reader is None or reader.is_done:
            reader = ThreadedFdReader(fd)
            _FD_READERS[fd] = reader
        return reader


def release_fd_reader(fd: int, *, join_timeout_s: float = 0.5) -> None:
    """Release any threaded deadline reader bound to fd (no-op when unused)."""
    with _FD_READERS_LOCK:
        reader = _FD_READERS.pop(fd, None)
    if reader is not None:
        reader.close(join_timeout_s=join_timeout_s)


def has_data_within_deadline(fd: int, timeout_s: float, carry: bytearray) -> bool:
    """Return True if fd becomes readable (data or EOF) or carry is non-empty within timeout_s."""
    if carry:
        return True
    if os.name == "nt":
        return _get_threaded_reader(fd).has_data_within(timeout_s, carry)
    ready, _, _ = select.select([fd], [], [], timeout_s)
    return bool(ready)


def read_line_with_deadline(
    fd: int,
    deadline: float,
    carry: bytearray,
    *,
    max_line_bytes: int = 1_048_576,
) -> tuple[bytes, bool]:
    """Read one LF-terminated line from raw fd under a hard wall-clock deadline.

    Never uses buffered ``readline()`` (which can block indefinitely after ``select``
    reports a partial line). On Windows uses ``ThreadedFdReader`` (since ``select.select``
    does not support pipes on Windows). Returns ``(data, timed_out)``. On EOF before LF,
    returns ``(remaining_bytes, False)``. On timeout, returns ``(partial_bytes, True)``.
    """
    if os.name == "nt":
        return _get_threaded_reader(fd).read_line(deadline, carry, max_line_bytes=max_line_bytes)

    nl_idx = carry.find(b"\n")
    if nl_idx != -1:
        out = bytes(carry[: nl_idx + 1])
        del carry[: nl_idx + 1]
        return out, False

    while True:
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            partial = bytes(carry)
            carry.clear()
            return partial, True
        ready, _, _ = select.select([fd], [], [], min(rem, 0.1))
        if not ready:
            continue
        chunk = os.read(fd, 4096)
        if not chunk:
            eof_bytes = bytes(carry)
            carry.clear()
            return eof_bytes, False
        carry.extend(chunk)
        nl_idx = carry.find(b"\n")
        if nl_idx != -1:
            out = bytes(carry[: nl_idx + 1])
            del carry[: nl_idx + 1]
            return out, False
        require(len(carry) <= max_line_bytes, f"line exceeded max_line_bytes={max_line_bytes} before LF")


def read_exact_with_deadline(fd: int, nbytes: int, deadline: float) -> tuple[bytes, bool]:
    """Read up to ``nbytes`` from raw fd under a hard wall-clock deadline."""
    if os.name == "nt":
        return _get_threaded_reader(fd).read_exact(nbytes, deadline)

    buf = bytearray()
    while len(buf) < nbytes:
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            return bytes(buf), True
        ready, _, _ = select.select([fd], [], [], min(rem, 0.1))
        if not ready:
            continue
        chunk = os.read(fd, nbytes - len(buf))
        if not chunk:
            return bytes(buf), False
        buf.extend(chunk)
    return bytes(buf), False


def drain_fd_with_deadline(fd: int, deadline: float, *, max_bytes: int = 4_194_304) -> tuple[bytes, bool]:
    """Drain remaining bytes from raw fd until EOF or wall-clock deadline."""
    if os.name == "nt":
        data, timed_out = _get_threaded_reader(fd).drain(deadline, max_bytes=max_bytes)
        if not timed_out:
            release_fd_reader(fd)
        return data, timed_out

    buf = bytearray()
    while True:
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            return bytes(buf), True
        ready, _, _ = select.select([fd], [], [], min(rem, 0.1))
        if not ready:
            continue
        chunk = os.read(fd, 4096)
        if not chunk:
            return bytes(buf), False
        if len(buf) < max_bytes:
            buf.extend(chunk[: max_bytes - len(buf)])


def terminate_and_reap(proc: subprocess.Popen[bytes], *, grace_s: float = 2.0) -> tuple[int, str]:
    """Ensure child process terminates cleanly or is forcibly killed and reaped."""
    rc = proc.poll()
    if rc is not None:
        return rc, "exited"
    try:
        rc = proc.wait(timeout=grace_s)
        return rc, "exited"
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        rc = proc.wait(timeout=grace_s)
        return rc, "terminated"
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.kill()
    except OSError:
        pass
    rc = proc.wait(timeout=5.0)
    return rc, "killed"


# ---------------------------------------------------------------------------
# Process execution, raw-run audit logging, and compiled R2 binary cache
# ---------------------------------------------------------------------------


@dataclass
class RunResult:
    argv: list[str]
    exit_code: int
    stdout: bytes
    stderr: bytes
    elapsed_s: float
    timed_out: bool = False

    @property
    def stdout_text(self) -> str:
        return self.stdout.decode("utf-8", errors="replace")

    @property
    def stderr_text(self) -> str:
        return self.stderr.decode("utf-8", errors="replace")

    def json_stdout(self) -> dict[str, Any]:
        return json.loads(self.stdout.decode("utf-8"))


def run_cmd(
    argv: list[Any],
    *,
    stdin_bytes: bytes | None = None,
    cwd: Path | None = None,
    timeout: float = DEFAULT_CMD_TIMEOUT_S,
) -> RunResult:
    t0 = time.monotonic()
    str_argv = [a.decode("latin1") if isinstance(a, bytes) else str(a) for a in argv]
    try:
        proc = subprocess.run(
            argv,
            input=stdin_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
            timeout=timeout,
            check=False,
        )
        return RunResult(str_argv, proc.returncode, proc.stdout, proc.stderr, time.monotonic() - t0, False)
    except subprocess.TimeoutExpired as exc:
        out_b = exc.stdout if isinstance(exc.stdout, bytes) else (exc.stdout or "").encode("utf-8", errors="replace")
        err_b = exc.stderr if isinstance(exc.stderr, bytes) else (exc.stderr or "").encode("utf-8", errors="replace")
        return RunResult(str_argv, -1, out_b, err_b, time.monotonic() - t0, True)


def compute_config_key(
    *,
    test_id: str,
    route: str,
    canonical_cmd: list[str] | tuple[str, ...],
    stdin_bytes: int | None = None,
    stdin_sha256: str | None = None,
    pipe_check: str | None = None,
    interactive_session: bool = False,
) -> str:
    """Deterministic SHA-256 identity of one planned/observed subprocess invocation."""
    payload = {
        "test_id": test_id,
        "route": route,
        "cmd": list(canonical_cmd),
        "stdin_bytes": stdin_bytes,
        "stdin_sha256": stdin_sha256,
        "pipe_check": pipe_check,
        "interactive_session": bool(interactive_session),
    }
    return sha256_bytes(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))


def canonicalize_cmd_args(
    cmd: list[str],
    *,
    compiler_path: str,
    evidence_dir_recorded: str,
    root_dir_recorded: str,
) -> list[str]:
    """Canonicalize absolute compiler/evidence/repo paths and Windows '.exe' suffixes in argv."""
    comp_norm = compiler_path.replace("\\", "/")
    ev_norm = evidence_dir_recorded.replace("\\", "/").rstrip("/")
    root_norm = root_dir_recorded.replace("\\", "/").rstrip("/")
    out_cmd: list[str] = []
    for idx, tok in enumerate(cmd):
        require(isinstance(tok, str), f"non-string cmd token at index {idx}: {tok!r}")
        prefix = ""
        body = tok
        if len(tok) >= 2 and tok[0].isdigit() and tok[1] == "=":
            prefix = tok[:2]
            body = tok[2:]
        body_norm = body.replace("\\", "/")
        strip_exe = (idx == 0) or (idx > 0 and cmd[idx - 1] == "-o")
        if not prefix and body_norm == comp_norm:
            out_cmd.append("<COMPILER>")
        elif ev_norm and (body_norm == ev_norm or body_norm.startswith(ev_norm + "/")):
            cand = "<EV>" + body_norm[len(ev_norm) :]
            if strip_exe and cand.endswith(".exe"):
                cand = cand[:-4]
            out_cmd.append(prefix + cand)
        elif root_norm and (body_norm == root_norm or body_norm.startswith(root_norm + "/")):
            out_cmd.append(prefix + "<ROOT>" + body_norm[len(root_norm) :])
        else:
            out_cmd.append(tok)
    return out_cmd


class _R2PlanBuilder:
    """Pure, deterministic pre-execution catalog builder for every planned R2 subprocess run."""

    def __init__(self, host_system: str) -> None:
        self.host_system = normalize_host_system(host_system)
        self.entries: list[dict[str, Any]] = []
        self._seen_case_keys: set[str] = set()
        self._seen_config_keys: set[str] = set()
        self._test_id = "build_all"

    def set_test_id(self, tid: str) -> None:
        self._test_id = tid

    def add(
        self,
        case_label: str,
        route: str,
        canonical_cmd: list[str],
        *,
        expected_exit: int = 0,
        stdin_bytes: bytes | None = None,
        pipe_check: str | None = None,
        interactive_session: bool = False,
        expected_count: int = 1,
    ) -> None:
        case_key = f"{self._test_id}::{case_label}::{route}"
        s_len = len(stdin_bytes) if stdin_bytes is not None else None
        s_sha = sha256_bytes(stdin_bytes) if stdin_bytes is not None else None
        cfg_key = compute_config_key(
            test_id=self._test_id,
            route=route,
            canonical_cmd=canonical_cmd,
            stdin_bytes=s_len,
            stdin_sha256=s_sha,
            pipe_check=pipe_check,
            interactive_session=interactive_session,
        )
        require(case_key not in self._seen_case_keys, f"duplicate planned case_key: {case_key}")
        require(cfg_key not in self._seen_config_keys, f"duplicate planned config_key for {case_key}: {canonical_cmd}")
        self._seen_case_keys.add(case_key)
        self._seen_config_keys.add(cfg_key)
        self.entries.append(
            {
                "case_key": case_key,
                "test_id": self._test_id,
                "route": route,
                "config_key": cfg_key,
                "canonical_cmd": canonical_cmd,
                "stdin_bytes": s_len,
                "stdin_sha256": s_sha,
                "pipe_check": pipe_check,
                "interactive_session": bool(interactive_session),
                "expected_exit": expected_exit,
                "expected_count": expected_count,
            }
        )

    def add_entry_routes(
        self,
        case_label: str,
        entry: str,
        args: list[str],
        *,
        routes: tuple[str, ...] = ("interp", "O0", "O2"),
        read_files: list[tuple[int, str]] | None = None,
        io_fixture: str | None = None,
        fuel: int | None = None,
        max_bytes: int | None = None,
        resource_trace: bool = True,
        expect_exit: int = 0,
    ) -> None:
        flags: list[str] = ["--json"]
        if fuel is not None:
            flags += ["--fuel", str(fuel)]
        if max_bytes is not None:
            flags += ["--max-bytes", str(max_bytes)]
        if resource_trace:
            flags.append("--resource-trace")
        if io_fixture is not None:
            flags += ["--io-fixture", io_fixture]
        for slot, path in read_files or []:
            flags += ["--read-file", f"{slot}={path}"]
        for route in routes:
            if route == "interp":
                cmd = ["<COMPILER>", "run", "<ROOT>/verification/r2_reader.pep", "--entry", entry] + flags + ["--"] + args
            elif route == "O0":
                cmd = [f"<EV>/bin/{entry}-O0"] + flags + ["--"] + args
            elif route == "O2":
                cmd = [f"<EV>/bin/{entry}-O2"] + flags + ["--"] + args
            else:
                raise VerificationError(f"unknown planned route {route}")
            self.add(case_label, route, cmd, expected_exit=expect_exit)


def build_expected_r2_plan(*, host_system: str | None = None) -> list[dict[str, Any]]:
    """Construct the exact pre-execution plan of every subprocess run in the R2 matrix."""
    p = _R2PlanBuilder(host_system or platform.system())

    # --- build_all ---
    p.set_test_id("build_all")
    for mod in ("verification/r2_core.pep", "verification/r2_channels.pep", "verification/r2_reader.pep"):
        p.add(f"fmt_check:{mod}", "build", ["<COMPILER>", "fmt", f"<ROOT>/{mod}", "--check", "--json"])
    p.add("check_r2_reader", "build", ["<COMPILER>", "check", "<ROOT>/verification/r2_reader.pep", "--json"])
    for entry in R2_ENTRIES:
        p.add(
            f"preflight:{entry}",
            "build",
            ["<COMPILER>", "check", "<ROOT>/verification/r2_reader.pep", "--native", "--entry", entry, "--json"],
        )
        for opt in (0, 2):
            p.add(
                f"build:{entry}",
                f"build-O{opt}",
                [
                    "<COMPILER>",
                    "build",
                    "<ROOT>/verification/r2_reader.pep",
                    "--entry",
                    entry,
                    "--target",
                    "host",
                    "--opt",
                    str(opt),
                    "-o",
                    f"<EV>/bin/{entry}-O{opt}",
                    "--json",
                ],
            )

    # --- T1 ---
    p.set_test_id("T1.1_five_bytes_all_splits_file")
    for fc in (0, 1, 2, 3, 4, 5, 6):
        for nc in (0, 1, 2, 3, 5):
            p.add_entry_routes(
                f"split_{fc}_{nc}",
                "read_transport",
                ["0", "101", "origin_kind(local)", "16", str(fc), str(nc), "0", "0"],
                read_files=[(0, "<EV>/fixtures/t1/five.bin")],
            )

    p.set_test_id("T1.2_five_bytes_splits_fixture")
    for fc, nc in ((0, 1), (1, 1), (2, 1), (3, 1), (3, 2), (4, 1), (5, 2)):
        p.add_entry_routes(
            f"fix_split_{fc}_{nc}",
            "read_transport",
            ["0", "102", "origin_kind(local)", "16", str(fc), str(nc), "0", "0"],
            io_fixture="<EV>/fixtures/t1/five.fix",
        )

    p.set_test_id("T1.3_exact_cap_vs_plus_one")
    p.add_entry_routes(
        "exact_5",
        "read_transport",
        ["0", "103", "origin_kind(local)", "5", "3", "2", "0", "0"],
        read_files=[(0, "<EV>/fixtures/t1/five.bin")],
    )
    p.add_entry_routes(
        "over_6",
        "read_transport",
        ["0", "104", "origin_kind(local)", "5", "3", "2", "0", "0"],
        read_files=[(0, "<EV>/fixtures/t1/six.bin")],
    )

    p.set_test_id("T1.4_empty_transport")
    p.add_entry_routes(
        "empty_0",
        "read_transport",
        ["0", "105", "origin_kind(local)", "5", "3", "1", "0", "0"],
        read_files=[(0, "<EV>/fixtures/t1/empty.bin")],
    )

    p.set_test_id("T1.5_faults_recovery_cancel_reclaim")
    for name, max_b in (
        ("read_after_3", None),
        ("double_fail", None),
        ("close_uncertain", None),
        ("cancel_on_read", None),
        ("fail_alloc_at_1", None),
        ("quota_exceeded", 4),
    ):
        p.add_entry_routes(
            f"fault_{name}",
            "read_transport",
            ["0", "106", "origin_kind(local)", "16", "3", "2", "0", "0"],
            io_fixture=f"<EV>/fixtures/t1/fault_{name}.fix",
            max_bytes=max_b,
        )
    p.add_entry_routes(
        "fuel_abort_reclaim",
        "read_transport",
        ["0", "107", "origin_kind(local)", "16", "1", "1", "0", "0"],
        read_files=[(0, "<EV>/fixtures/t1/five.bin")],
        fuel=200,
        expect_exit=4,
    )

    # --- T2 ---
    p.set_test_id("T2.1_valid_framed_transfer_all_chunks")
    for cs in (0, 1, 3, 7, 17, 64):
        p.add_entry_routes(
            f"valid_cs_{cs}",
            "read_framed",
            ["0", "7", "42", "512", "16", str(cs), "0"],
            read_files=[(0, "<EV>/fixtures/t2/valid.wire")],
        )
    p.add_entry_routes(
        "exact_wire_cap_56",
        "read_framed",
        ["0", "7", "42", "56", "16", "7", "0"],
        read_files=[(0, "<EV>/fixtures/t2/valid.wire")],
    )
    p.add_entry_routes(
        "wire_cap_garbage",
        "read_framed",
        ["0", "7", "42", "56", "16", "7", "0"],
        read_files=[(0, "<EV>/fixtures/t2/wire_cap_garbage.wire")],
    )
    p.add_entry_routes(
        "wire_73_over_cap",
        "read_framed",
        ["0", "7", "42", "56", "16", "7", "0"],
        read_files=[(0, "<EV>/fixtures/t2/wire_73.wire")],
    )

    p.set_test_id("T2.2_framed_protocol_rejections")
    for name in (
        "missing_eof",
        "truncated_header",
        "wrong_req_id",
        "wrong_file_id",
        "duplicate_chunk",
        "reordered_gap",
        "zero_len_chunk",
        "payload_overflow",
        "trailing_after_eof",
        "eof_len_mismatch",
        "unknown_kind",
    ):
        cap = 5 if name == "payload_overflow" else 16
        p.add_entry_routes(
            f"bad_{name}",
            "read_framed",
            ["0", "7", "42", "512", str(cap), "7", "0"],
            read_files=[(0, f"<EV>/fixtures/t2/bad_{name}.wire")],
        )

    p.set_test_id("T2.3_same_length_substitution_detected")
    p.add_entry_routes(
        "tampered_wire",
        "read_framed",
        ["0", "7", "42", "512", "16", "5", "0"],
        read_files=[(0, "<EV>/fixtures/t2/tampered.wire")],
    )

    # --- T3 ---
    p.set_test_id("T3.1_handoff_ex1_previous_splits")
    p.add("b_inspect_ex1", "host_b", ["<COMPILER>", "inspect", "<EV>/fixtures/t3/ex1.pep", "--path", "[2]", "--json"])
    p.add("b_fmt_ex1", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t3/ex1.pep", "--json"])
    ex1_len = len(b"fn previous(n:u32)->option(u32)!{} = if(eq(n,0), none, some(sub(n,1)))\r\n")
    critical_ex1 = {1, 19, 71, 72}
    for sp in range(1, ex1_len + 1):
        routes = ("interp", "O0", "O2") if sp in critical_ex1 else ("O2",)
        p.add_entry_routes(
            f"ex1_split_{sp}",
            "analyze_source",
            ["0", "201", "origin_kind(local)", str(sp), "1" if sp < ex1_len else str(ex1_len), "55", "69"],
            routes=routes,
            read_files=[(0, "<EV>/fixtures/t3/ex1.pep")],
        )

    p.set_test_id("T3.2_handoff_ex2_multibyte_splits")
    p.add("b_check_ex2", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t3/ex2.pep", "--json"], expected_exit=1)
    ex2_len = len('module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'.encode("utf-8"))
    critical_ex2 = {1, 9, 20, 35, 36, ex2_len}
    for sp in range(1, ex2_len + 1):
        routes = ("interp", "O0", "O2") if sp in critical_ex2 else ("O2",)
        p.add_entry_routes(
            f"ex2_split_{sp}",
            "analyze_source",
            ["0", "202", "origin_kind(local)", str(sp), "1" if sp < ex2_len else "64", "40", "46"],
            routes=routes,
            read_files=[(0, "<EV>/fixtures/t3/ex2.pep")],
        )

    p.set_test_id("T3.3_handoff_ex3_whole_and_isolated")
    ex3_file_len = len(b"fn main()->u32!{}=add(10,20)\n")
    ex3_expr_len = len(b"add(10,20)")
    for sp in range(1, ex3_file_len + 1):
        routes = ("interp", "O0", "O2") if sp in (1, 10, ex3_file_len) else ("O2",)
        p.add_entry_routes(
            f"ex3_whole_split_{sp}",
            "analyze_source",
            ["0", "203", "origin_kind(local)", str(sp), "1", "25", "27"],
            routes=routes,
            read_files=[(0, "<EV>/fixtures/t3/ex3a.pep")],
        )
    for sp in range(1, ex3_expr_len + 1):
        routes = ("interp", "O0", "O2") if sp in (1, 5, ex3_expr_len) else ("O2",)
        p.add_entry_routes(
            f"ex3_iso_split_{sp}",
            "analyze_source",
            ["0", "204", "origin_kind(local)", str(sp), "1", "7", "9"],
            routes=routes,
            read_files=[(0, "<EV>/fixtures/t3/ex3b.pep")],
        )

    p.set_test_id("T3.4_escapes_arrows_utf8_split_reads")
    esc_src = 'module m\r\nfn main()->text!{} =  "a\\"b\\\\c\\nd\\re\\tf€"  \r\n'.encode("utf-8")
    p.add("b_fmt_escapes", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t3/escapes.pep", "--json"])
    q_start = esc_src.index(b'"')
    q_end = esc_src.rindex(b'"') + 1
    bs_positions = {i + 1 for i, b in enumerate(esc_src) if b == ord("\\")}
    critical_esc = bs_positions | {1, 9, 20, len(esc_src)}
    for sp in range(1, len(esc_src) + 1):
        routes = ("interp", "O0", "O2") if sp in critical_esc else ("O2",)
        p.add_entry_routes(
            f"esc_split_{sp}",
            "analyze_source",
            ["0", "205", "origin_kind(local)", str(sp), "1", str(q_start), str(q_end)],
            routes=routes,
            read_files=[(0, "<EV>/fixtures/t3/escapes.pep")],
        )

    p.set_test_id("T3.5_reordered_effects_and_discontiguous")
    eff_specs: list[tuple[str, int, list[tuple[str, int, int]]]] = [
        (
            "reordered_2",
            len(b"module m\nfn main()->u32!{io,alloc}=0\n"),
            [
                ("whole", 24, 34),
                ("io", 25, 27),
                ("alloc", 28, 33),
                ("discontig_lbrace_io", 24, 27),
                ("discontig_io_comma", 25, 28),
                ("discontig_comma_only", 27, 28),
                ("discontig_comma_alloc", 27, 33),
            ],
        ),
        (
            "already_sorted",
            len(b"module m\nfn main()->u32!{alloc,io}=0\n"),
            [
                ("whole", 24, 34),
                ("alloc", 25, 30),
                ("alloc_comma", 25, 31),
                ("comma_only", 30, 31),
                ("comma_io", 30, 33),
                ("io", 31, 33),
                ("c_comma_i", 29, 32),
            ],
        ),
        (
            "spaced_sorted",
            len(b"module m\nfn main()->u32!{ alloc , io }=0\n"),
            [
                ("whole", 24, 38),
                ("alloc_comma", 26, 33),
                ("comma_only", 32, 33),
                ("comma_io", 32, 36),
            ],
        ),
        (
            "sorted_3",
            len(b"module m\nfn main()->u32!{alloc,cancel,io}=0\n"),
            [
                ("whole", 24, 41),
                ("alloc_comma", 25, 31),
                ("comma_cancel_comma", 30, 38),
                ("comma_io", 37, 40),
                ("comma1", 30, 31),
                ("comma2", 37, 38),
            ],
        ),
        (
            "spaced_reordered",
            len(b"module m\nfn main()->u32!{ io , alloc }=0\n"),
            [
                ("whole", 24, 38),
                ("io", 26, 28),
                ("alloc", 31, 36),
                ("discontig_io_comma", 26, 30),
                ("discontig_comma", 29, 30),
                ("discontig_comma_alloc", 29, 36),
            ],
        ),
        (
            "crlf_reordered",
            len(b"module m\r\nfn main()->u32!{io,alloc}=0\r\n"),
            [("whole", 25, 35), ("io", 26, 28), ("alloc", 29, 34)],
        ),
        (
            "reordered_3",
            len(b"module m\nfn main()->u32!{io,cancel,alloc}=0\n"),
            [
                ("whole", 24, 41),
                ("io", 25, 27),
                ("cancel", 28, 34),
                ("alloc", 35, 40),
                ("discontig_io_comma", 25, 28),
                ("discontig_io_cancel", 25, 34),
            ],
        ),
    ]
    for cname, raw_len, selections in eff_specs:
        pf_s = f"<EV>/fixtures/t3/eff_{cname}.pep"
        p.add(f"b_fmt_{cname}", "host_b", ["<COMPILER>", "fmt", pf_s, "--json"])
        for sname, s, e in selections:
            for fc in (1, 9, 26, raw_len):
                routes = ("interp", "O0", "O2") if fc in (1, 26) else ("O2",)
                p.add_entry_routes(
                    f"eff_{cname}_{sname}_fc_{fc}",
                    "analyze_source",
                    ["0", "207", "origin_kind(local)", str(fc), "1", str(s), str(e)],
                    routes=routes,
                    read_files=[(0, pf_s)],
                )
    p.add("b_fmt_kw_val", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t3/kw_val.pep", "--json"])
    p.add("b_inspect_kw_val", "host_b", ["<COMPILER>", "inspect", "<EV>/fixtures/t3/kw_val.pep", "--path", "[]", "--json"])
    p.add_entry_routes(
        "kw_val",
        "analyze_source",
        ["0", "206", "origin_kind(local)", "1", "1", "25", "28"],
        read_files=[(0, "<EV>/fixtures/t3/kw_val.pep")],
    )
    em_src = 'module m\r\n   fn main()->u32!{} =  let(s, "😀€", bad(0))\r\n'.encode("utf-8")
    pos_b = em_src.index(b"bad(0)")
    em_split = em_src.index(b"\xf0\x9f") + 2
    p.add("b_check_emoji4", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t3/emoji4.pep", "--json"], expected_exit=1)
    p.add_entry_routes(
        "emoji4",
        "analyze_source",
        ["0", "208", "origin_kind(local)", str(em_split), "1", str(pos_b), str(pos_b + 6)],
        read_files=[(0, "<EV>/fixtures/t3/emoji4.pep")],
    )
    p.add("b_check_eff_dup", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t3/eff_duplicate_io.pep", "--json"], expected_exit=1)
    p.add_entry_routes(
        "eff_dup",
        "analyze_source",
        ["0", "209", "origin_kind(local)", "1", "1", "25", "27"],
        read_files=[(0, "<EV>/fixtures/t3/eff_duplicate_io.pep")],
    )
    for bad_s, bad_e in ((18, 999), (20, 1), (4294967295, 4294967295)):
        p.add_entry_routes(
            f"sel20_oob_{bad_s}_{bad_e}",
            "analyze_source",
            ["0", "210", "origin_kind(local)", "1", "1", str(bad_s), str(bad_e)],
            read_files=[(0, "<EV>/fixtures/t3/sel20.pep")],
        )
    for ok_s, ok_e in ((0, 0), (20, 20), (18, 19)):
        p.add_entry_routes(
            f"sel20_ok_{ok_s}_{ok_e}",
            "analyze_source",
            ["0", "211", "origin_kind(local)", "1", "1", str(ok_s), str(ok_e)],
            read_files=[(0, "<EV>/fixtures/t3/sel20.pep")],
        )

    # --- T4 ---
    p.set_test_id("T4.1_lf_crlf_cr_parity_and_distinct_ids")
    for label, eol in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
        valid_src = b"module m" + eol + b'  fn main()->u32!{} =  let(s, "\xe2\x82\xac", add(10, 20))' + eol
        err_src = b"module m" + eol + b'  fn main()->u32!{} = let(s, "\xe2\x82\xac", bad(0))' + eol
        pos20 = valid_src.index(b"20")
        pos_bad = err_src.index(b"bad(0)")
        p.add(f"b_fmt_valid_{label}", "host_b", ["<COMPILER>", "fmt", f"<EV>/fixtures/t4/valid_{label}.pep", "--json"])
        p.add_entry_routes(
            f"valid_{label}",
            "analyze_source",
            ["0", "301", "origin_kind(local)", "1", "1", str(pos20), str(pos20 + 2)],
            read_files=[(0, f"<EV>/fixtures/t4/valid_{label}.pep")],
        )
        p.add(f"b_check_err_{label}", "host_b", ["<COMPILER>", "check", f"<EV>/fixtures/t4/err_{label}.pep", "--json"], expected_exit=1)
        p.add_entry_routes(
            f"err_{label}",
            "analyze_source",
            ["0", "302", "origin_kind(local)", "9", "1", str(pos_bad), str(pos_bad + 6)],
            read_files=[(0, f"<EV>/fixtures/t4/err_{label}.pep")],
        )
        p.add_entry_routes(
            f"transport_{label}",
            "read_transport",
            ["0", "303", "origin_kind(local)", "128", "9", "1", str(pos_bad), str(pos_bad)],
            read_files=[(0, f"<EV>/fixtures/t4/err_{label}.pep")],
        )

    # --- T5 ---
    p.set_test_id("T5.1_lexical_encoding_size_boundaries")
    p.add("b_check_empty", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/empty.pep", "--json"], expected_exit=1)
    p.add_entry_routes("empty", "analyze_source", ["0", "401", "origin_kind(local)", "1", "1", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/empty.pep")])
    p.add("b_check_name64", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/name64.pep", "--json"])
    p.add("b_check_name65", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/name65.pep", "--json"], expected_exit=4)
    p.add_entry_routes("name64", "analyze_source", ["0", "402", "origin_kind(local)", "17", "17", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/name64.pep")])
    p.add_entry_routes("name65", "analyze_source", ["0", "403", "origin_kind(local)", "17", "17", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/name65.pep")])
    p.add("b_check_text255", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/text255.pep", "--json"])
    p.add("b_check_text256", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/text256.pep", "--json"], expected_exit=1)
    p.add_entry_routes("text255", "analyze_source", ["0", "404", "origin_kind(local)", "29", "13", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/text255.pep")])
    p.add_entry_routes("text256", "analyze_source", ["0", "405", "origin_kind(local)", "29", "13", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/text256.pep")])
    p.add("b_check_65535_ok", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/size_65535_ok.pep", "--json"])
    p.add("b_check_65535_fmtover", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t5/size_65535_fmtover.pep", "--json"], expected_exit=4)
    p.add_entry_routes("size_65535_ok", "analyze_source", ["0", "406", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/size_65535_ok.pep")], fuel=50_000_000)
    p.add_entry_routes("size_65535_fmtover", "analyze_source", ["0", "407", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, "<EV>/fixtures/t5/size_65535_fmtover.pep")], fuel=50_000_000)
    for ov_label, ov_name in (("space", "size_65536_space.pep"), ("Z", "size_65536_Z.pep")):
        p.add(f"b_check_65536_{ov_label}", "host_b", ["<COMPILER>", "check", f"<EV>/fixtures/t5/{ov_name}", "--json"], expected_exit=4)
        p.add_entry_routes(f"size_65536_{ov_label}", "analyze_source", ["0", "408", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, f"<EV>/fixtures/t5/{ov_name}")], fuel=50_000_000)

    prefix_len = len(b'module m\nfn main()->text!{}="')
    mal_specs = [
        ("utf8_overlong", prefix_len + 4, prefix_len),
        ("utf8_surrogate", prefix_len + 5, prefix_len + 1),
        ("utf8_above_max", prefix_len + 6, prefix_len + 1),
        ("utf8_ff", prefix_len + 3, prefix_len),
        ("utf8_stray_cont", prefix_len + 3, prefix_len),
        ("utf8_truncated_before_quote", prefix_len + 4, prefix_len + 2),
        ("utf8_and_bad_escape_precedence", prefix_len + 5, prefix_len + 1),
        ("utf8_unterminated_precedence", prefix_len + 1, prefix_len - 1),
        ("utf8_outside_string", 11, 9),
        ("incomplete_escape_eof", prefix_len + 4, prefix_len + 3),
        ("unknown_escape_x", prefix_len + 7, prefix_len + 3),
        ("control_nul_in_str", prefix_len + 5, prefix_len + 1),
        ("control_lf_in_str", prefix_len + 5, prefix_len + 1),
        ("unterminated_string", prefix_len + 5, prefix_len - 1),
    ]
    for name, clen, exp_off in mal_specs:
        pf_s = f"<EV>/fixtures/t5/mal_{name}.pep"
        p.add(f"b_check_mal_{name}", "host_b", ["<COMPILER>", "check", pf_s, "--json"], expected_exit=1)
        for fc in (min(clen, exp_off + 1), 1):
            p.add_entry_routes(f"mal_{name}_fc_{fc}", "analyze_source", ["0", "409", "origin_kind(local)", str(fc), "1", "0", "0"], read_files=[(0, pf_s)])

    for fc, nc in ((1, 1), (3, 3), (20, 20)):
        p.add_entry_routes(
            f"partial_read_{fc}_{nc}",
            "analyze_source",
            ["0", "410", "origin_kind(local)", str(fc), str(nc), "2", "3"],
            io_fixture="<EV>/fixtures/t5/partial_read_after3.fix",
        )

    for nm, b_exit in (
        ("text256_then_at", 1),
        ("text256_then_ff", 1),
        ("text256_alone", 1),
        ("dup_eff_then_at", 1),
        ("text256_then_dup_eff", 1),
        ("name65_then_at", 4),
    ):
        pf_s = f"<EV>/fixtures/t5/comp_{nm}.pep"
        p.add(f"b_check_comp_{nm}", "host_b", ["<COMPILER>", "check", pf_s, "--json"], expected_exit=b_exit)
        for fc in (1, 4096):
            p.add_entry_routes(f"comp_{nm}_fc_{fc}", "analyze_source", ["0", "411", "origin_kind(local)", str(fc), str(fc), "0", "0"], read_files=[(0, pf_s)])

    # --- T6.1 ---
    p.set_test_id("T6.1_package_262144_deps_shared_embedded")
    all_local_7 = "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))"
    p.add("b_check_pkg_262144", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/pkg_262144_raw", "--json"])
    p.add("b_fmt_pkg_262144", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t6/pkg_262144_raw/main.pep", "--json"], expected_exit=4)
    p.add_entry_routes(
        "pkg_262144",
        "check_package",
        ["0", "origin_kind(local)", "4", "list(1,2,3,4,0,0,0)", "list(11,12,13,14,0,0,0)", all_local_7, "8192"],
        read_files=[(0, "<EV>/fixtures/t6/pkg_262144_raw/main.pep")] + [(i, f"<EV>/fixtures/t6/pkg_262144_raw/d{i}.pep") for i in range(1, 5)],
        fuel=100_000_000,
    )
    p.add("b_fmt_pkg_262143", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t6/pkg_262143_trimmed/main.pep", "--json"])
    p.add_entry_routes(
        "pkg_262143",
        "check_package",
        ["0", "origin_kind(local)", "4", "list(1,2,3,4,0,0,0)", "list(11,12,13,14,0,0,0)", all_local_7, "8192"],
        read_files=[(0, "<EV>/fixtures/t6/pkg_262143_trimmed/main.pep")] + [(i, f"<EV>/fixtures/t6/pkg_262143_trimmed/d{i}.pep") for i in range(1, 5)],
        fuel=100_000_000,
    )
    p.add("b_check_pkg_formatted", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/pkg_262144_formatted", "--json"])
    d7_files = [(0, "<EV>/fixtures/t6/deps7/main.pep")] + [(k, f"<EV>/fixtures/t6/deps7/dep{k}.pep") for k in range(1, 8)]
    p.add_entry_routes("deps0", "check_package", ["0", "origin_kind(local)", "0", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=[(0, "<EV>/fixtures/t6/deps7/main.pep")])
    p.add_entry_routes("deps7", "check_package", ["0", "origin_kind(local)", "7", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=d7_files)
    p.add_entry_routes("deps8", "check_package", ["0", "origin_kind(local)", "8", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=d7_files)
    p.add_entry_routes("deps_missing_slot7", "check_package", ["0", "origin_kind(local)", "7", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=d7_files[:-1])
    p.add("b_check_shared_embedded", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/shared_embedded", "--json"])
    sh_rfiles = [
        (0, "<EV>/fixtures/t6/shared_embedded/main.pep"),
        (1, "<EV>/fixtures/t6/shared_embedded/a.pep"),
        (2, "<EV>/fixtures/t6/shared_embedded/b.pep"),
        (3, "<EV>/fixtures/t6/shared_embedded/shared.pep"),
        (4, "<ROOT>/stdlib/math.pep"),
    ]
    sh_origs = "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(embedded),origin_kind(local),origin_kind(local))"
    p.add_entry_routes("shared_embedded", "check_package", ["0", "origin_kind(local)", "5", "list(1,2,3,3,4,0,0)", "list(11,22,33,33,44,0,0)", sh_origs, "64"], read_files=sh_rfiles, fuel=10_000_000)
    p.add_entry_routes("stdin_alias", "check_package", ["0", "origin_kind(stdin)", "1", "list(0,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=[(0, "<EV>/fixtures/t6/stdin_main.pep")])
    p.add_entry_routes("stdin_legit_pkg", "check_package", ["0", "origin_kind(stdin)", "5", "list(1,2,3,3,4,0,0)", "list(11,22,33,33,44,0,0)", sh_origs, "64"], read_files=sh_rfiles, fuel=10_000_000)
    for bname, bslots, bids, borigs in (
        ("same_slot_diff_id", "list(1,1,3,4,5,6,7)", "list(10,20,3,4,5,6,7)", all_local_7),
        ("same_id_diff_slot", "list(1,2,3,4,5,6,7)", "list(10,10,3,4,5,6,7)", all_local_7),
        ("same_id_diff_origin", "list(1,1,3,4,5,6,7)", "list(10,10,3,4,5,6,7)", "list(origin_kind(local),origin_kind(embedded),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))"),
        ("dep_claims_stdin", "list(1,2,3,4,5,6,7)", "list(10,20,3,4,5,6,7)", "list(origin_kind(stdin),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))"),
        ("dep_id_zero_conflicts_entry", "list(1,2,3,4,5,6,7)", "list(0,20,3,4,5,6,7)", all_local_7),
    ):
        p.add_entry_routes(
            f"bad_binding_{bname}",
            "check_package",
            ["0", "origin_kind(local)", "2", bslots, bids, borigs, "64"],
            read_files=[(0, "<EV>/fixtures/t6/stdin_main.pep"), (1, "<EV>/fixtures/t6/deps7/dep1.pep"), (2, "<EV>/fixtures/t6/deps7/dep2.pep")],
        )
    p.add("b_check_b3_ok", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/b3_import_ok", "--json"])
    p.add("b_fmt_b3_ok", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t6/b3_import_ok/main.pep", "--json"])
    p.add("b_check_b3_over", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/b3_import_fmtover", "--json"], expected_exit=4)
    p.add("b_fmt_b3_over", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t6/b3_import_fmtover/main.pep", "--json"], expected_exit=4)
    p.add_entry_routes("b3_ok", "check_package", ["0", "origin_kind(local)", "1", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"], read_files=[(0, "<EV>/fixtures/t6/b3_import_ok/main.pep"), (1, "<EV>/fixtures/t6/b3_import_ok/m.pep")], fuel=50_000_000)
    p.add_entry_routes("b3_over", "check_package", ["0", "origin_kind(local)", "1", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"], read_files=[(0, "<EV>/fixtures/t6/b3_import_fmtover/main.pep"), (1, "<EV>/fixtures/t6/b3_import_fmtover/m.pep")], fuel=50_000_000)
    p.add_entry_routes("b3_entry_over", "check_package", ["0", "origin_kind(local)", "0", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"], read_files=[(0, "<EV>/fixtures/t6/b3_import_fmtover/m.pep")], fuel=50_000_000)
    p.add("b_check_pkg_262145", "host_b", ["<COMPILER>", "check", "<EV>/fixtures/t6/pkg_262145_rawover", "--json"], expected_exit=4)
    p.add("b_fmt_pkg_262145", "host_b", ["<COMPILER>", "fmt", "<EV>/fixtures/t6/pkg_262145_rawover/main.pep", "--json"], expected_exit=4)
    p.add_entry_routes(
        "pkg_262145",
        "check_package",
        ["0", "origin_kind(local)", "4", "list(1,2,3,4,0,0,0)", "list(11,12,13,14,0,0,0)", all_local_7, "8192"],
        read_files=[(0, "<EV>/fixtures/t6/pkg_262145_rawover/main.pep")] + [(i, f"<EV>/fixtures/t6/pkg_262145_rawover/d{i}.pep") for i in range(1, 5)],
        fuel=100_000_000,
    )

    # --- T6.2 ---
    p.set_test_id("T6.2_one_read_edit_recheck_and_stdin")
    er = "<EV>/fixtures/t6/edit_recheck"
    p.add_entry_routes("valid_edit", "recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, f"{er}/stdin1.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    p.add_entry_routes("stale_edit", "recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, f"{er}/stdin2.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    for bsl, rsl in (("0", "2"), ("1", "0")):
        p.add_entry_routes(f"reuse_slot_{bsl}_{rsl}", "recheck_edit", ["0", bsl, rsl, "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, f"{er}/stdin1.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    p.add_entry_routes("bad_file_id", "recheck_edit", ["0", "1", "2", "701", "999", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, f"{er}/stdin1.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    for es, ee in (("30", "29"), ("29", "33")):
        p.add_entry_routes(f"oob_{es}_{ee}", "recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", es, ee, "0"], read_files=[(0, f"{er}/stdin1.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    p.add_entry_routes("crlf_mb", "recheck_edit", ["0", "1", "2", "702", "702", "origin_kind(stdin)", "7", "40", "46", "0"], read_files=[(0, f"{er}/crlf_mb.pep"), (1, f"{er}/cbef.txt"), (2, f"{er}/crep.txt")])
    p.add_entry_routes("cand_overflow", "recheck_edit", ["0", "1", "2", "703", "703", "origin_kind(stdin)", "4096", "65533", "65534", "0"], read_files=[(0, f"{er}/e65535.pep"), (1, f"{er}/before_1.txt"), (2, f"{er}/rep2b.txt")], fuel=50_000_000)
    p.add_entry_routes("repl_65536_overflow", "recheck_edit", ["0", "1", "2", "704", "704", "origin_kind(stdin)", "4096", "5", "6", "0"], read_files=[(0, f"{er}/s10.pep"), (1, f"{er}/b5.txt"), (2, f"{er}/blob_65536.txt")], fuel=50_000_000)
    p.add_entry_routes("before_65536_overflow", "recheck_edit", ["0", "1", "2", "705", "705", "origin_kind(stdin)", "4096", "0", "65535", "0"], read_files=[(0, f"{er}/s65535_x.pep"), (1, f"{er}/blob_65536.txt"), (2, f"{er}/b5.txt")], fuel=50_000_000)
    p.add_entry_routes("a1_unbound7", "recheck_edit", ["7", "1", "2", "706", "706", "origin_kind(local)", "8", "18", "19", "0"], read_files=[(1, f"{er}/before_1.txt"), (2, f"{er}/repl_2.txt")])
    for fid, fname in (
        ("707", "a1_open_fail.fix"),
        ("708", "a1_read_fail.fix"),
        ("709", "a1_double_fail.fix"),
        ("710", "a1_close_fail.fix"),
        ("711", "a1_bef_fail.fix"),
        ("712", "a1_repl_fail.fix"),
    ):
        p.add_entry_routes(f"a1_{fid}", "recheck_edit", ["0", "1", "2", fid, fid, "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f"{er}/{fname}")
    p.add("b_check_a2_src_ov", "host_b", ["<COMPILER>", "check", f"{er}/a2_65536_Z.pep", "--json"], expected_exit=4)
    p.add_entry_routes("a2_src_ov", "recheck_edit", ["0", "1", "2", "713", "713", "origin_kind(local)", "4096", "0", "1", "0"], read_files=[(0, f"{er}/a2_65536_Z.pep"), (1, f"{er}/a2_before_lower_m.txt"), (2, f"{er}/a2_repl_upper_m.txt")], fuel=50_000_000)
    p.add_entry_routes("a2_src_ok", "recheck_edit", ["0", "1", "2", "714", "714", "origin_kind(local)", "4096", "0", "1", "0"], read_files=[(0, f"{er}/a2_65535_ok.pep"), (1, f"{er}/a2_before_lower_m.txt"), (2, f"{er}/a2_repl_upper_m.txt")], fuel=50_000_000)
    src1 = b"fn main(n:u32)->u32!{}=add(n,1)\n"
    src2 = b"fn main(n:u32)->u32!{}=add(n,2)\n"
    p.add("b_stdin_check", "host_b", ["<COMPILER>", "check", "-", "--json"], stdin_bytes=src1)
    p.add("b_stdin_preview_ok", "host_b", ["<COMPILER>", "preview", "-", "--path", "[1]", "--before", "1", "--expr", "2", "--json"], stdin_bytes=src1)
    p.add("b_stdin_preview_stale", "host_b", ["<COMPILER>", "preview", "-", "--path", "[1]", "--before", "1", "--expr", "2", "--json"], stdin_bytes=src2, expected_exit=1)
    p.add("b_stdin_conflict", "host_b", ["<COMPILER>", "run", "-", "--stdin", "--json"], stdin_bytes=src1, expected_exit=2)
    p.add("b_stdin_fix", "host_b", ["<COMPILER>", "fix", "-", "--json"], stdin_bytes=b"fn main(n:u32)->u32!{}=add(m,1)")
    p.add("b_stdin_fmt", "host_b", ["<COMPILER>", "fmt", "-", "--json"], stdin_bytes=b"module m\r\nuse math\r\nfn main()->f32!{} =  abs_f32(0.0)\r\n")

    # --- T7.1 ---
    p.set_test_id("T7.1_ch1_command_args")
    p.add_entry_routes("argv_basic_5", "parse_argv_channel", ["0", "7", "5", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_argv.bin")])
    for q_idx in (1, 2, 6):
        p.add_entry_routes(f"argv_q_{q_idx}", "parse_argv_channel", ["0", "7", str(q_idx), "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_argv.bin")])
    for tag in ("65a", "65b"):
        for off in ("0", "64"):
            p.add_entry_routes(f"argv_{tag}_at_{off}", "parse_argv_channel", ["0", "7", "3", off], read_files=[(0, f"<EV>/fixtures/t7/ch1_{tag}.bin")])
    for blen in (63, 64):
        p.add_entry_routes(f"argv_len_{blen}", "parse_argv_channel", ["0", "11", "3", "0"], read_files=[(0, f"<EV>/fixtures/t7/ch1_{blen}.bin")])
    for off in ("0", "64"):
        p.add_entry_routes(f"argv_split_utf8_at_{off}", "parse_argv_channel", ["0", "5", "3", off], read_files=[(0, "<EV>/fixtures/t7/ch1_split_utf8_64.bin")])
    p.add_entry_routes("argv_badutf8", "parse_argv_channel", ["0", "3", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_badutf8.bin")])
    p.add_entry_routes("argv_65535", "parse_argv_channel", ["0", "4096", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_65535.bin")], fuel=30_000_000)
    p.add_entry_routes("argv_65536", "parse_argv_channel", ["0", "4096", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_65536.bin")], fuel=30_000_000)
    p.add_entry_routes("argv_nonul", "parse_argv_channel", ["0", "0", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_nonul.bin")])
    p.add_entry_routes("argv_truncu8", "parse_argv_channel", ["0", "2", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_truncu8.bin")])
    p.add_entry_routes("argv_empty", "parse_argv_channel", ["0", "4", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch1_empty.bin")])
    p.add_entry_routes("argv_u32_max_off", "parse_argv_channel", ["0", "7", "0", "4294967295"], read_files=[(0, "<EV>/fixtures/t7/ch1_argv.bin")])
    p.add("b_neg_arg", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch1_neg.pep", "--json", "--", "-3.45678", '"--json"'])
    if p.host_system != "Windows":
        p.add("b_nonutf8_arg", "host_b", ["<COMPILER>", "check", "--json", "\xff"], expected_exit=2)

    # --- T7.2 ---
    p.set_test_id("T7.2_ch3_typed_values_16mib")
    p.add("build_u32_O2", "build-O2", ["<COMPILER>", "build", "<EV>/fixtures/t7/ch3_u32.pep", "--target", "host", "--opt", "2", "-o", "<EV>/bin/t7_ch3_u32-O2", "--json"])
    p.add_entry_routes("7_64sp", "read_typed_line", ["0", "128", "16", "0"], read_files=[(0, "<EV>/fixtures/t7/ch3_7_64sp.txt")])
    p.add_entry_routes("7_63sp_8_at_0", "read_typed_line", ["0", "128", "16", "0"], read_files=[(0, "<EV>/fixtures/t7/ch3_7_63sp_8.txt")])
    p.add_entry_routes("7_63sp_8_at_64", "read_typed_line", ["0", "128", "16", "64"], read_files=[(0, "<EV>/fixtures/t7/ch3_7_63sp_8.txt")])
    b_7sp = b"7" + b" " * 64 + b"\n"
    b_7sp8 = b"7" + b" " * 63 + b"8\n"
    for mode, cmd in (
        ("host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch3_u32.pep", "--stdin", "--json"]),
        ("native_u32", ["<EV>/bin/t7_ch3_u32-O2", "--stdin", "--json"]),
    ):
        p.add(f"xchk_7_64sp_{mode}", mode, cmd, stdin_bytes=b_7sp, expected_exit=0)
        p.add(f"xchk_7_63sp_8_{mode}", mode, cmd, stdin_bytes=b_7sp8, expected_exit=2)
    for nm in ("zero", "lead_zero", "max_u32", "over_u32", "len_63", "len_64", "len_65", "sp70_8"):
        p.add_entry_routes(f"u32_{nm}", "read_typed_line", ["0", "256", "7", "0"], read_files=[(0, f"<EV>/fixtures/t7/ch3_u32_{nm}.txt")])
    for off in ("0", "64"):
        p.add_entry_routes(f"split_utf8_at_{off}", "read_typed_line", ["0", "256", "5", off], read_files=[(0, "<EV>/fixtures/t7/ch3_split_utf8_64.txt")])
    p.add_entry_routes("u32_max_off", "read_typed_line", ["0", "128", "16", "4294967295"], read_files=[(0, "<EV>/fixtures/t7/ch3_7_64sp.txt")])
    for name in (
        "exact_16_crlf",
        "exact_16_lf",
        "unterminated_eof",
        "text_with_space",
        "bare_cr_in_text",
        "over_by_1",
        "bare_cr_at_eof_over",
        "bare_cr_mid_over",
        "bare_cr_then_nul_over",
        "nul_byte",
        "bad_utf8",
        "extra_record",
        "empty_line",
    ):
        for cs in (1, 3, 16):
            routes = ("interp", "O0", "O2") if cs in (1, 16) else ("O2",)
            p.add_entry_routes(
                f"small_{name}_cs_{cs}",
                "read_typed_line",
                ["0", "16", str(cs), "0"],
                routes=routes,
                read_files=[(0, f"<EV>/fixtures/t7/ch3_{name}.txt")],
            )
    p.add_entry_routes("16m_ok", "read_typed_line", ["0", "16777216", "65536", "0"], read_files=[(0, "<EV>/fixtures/t7/ch3_16m_ok.txt")], fuel=1_000_000_000, max_bytes=65536)
    p.add_entry_routes("16m_over", "read_typed_line", ["0", "16777216", "65536", "0"], read_files=[(0, "<EV>/fixtures/t7/ch3_16m_over.txt")], fuel=1_000_000_000, max_bytes=65536)
    b16_raw = b" " * (16_777_216 - 1) + b"7\r\n"
    b16_over = b" " * 16_777_216 + b"7\r\n"
    for mode, cmd in (
        ("host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch3_u32.pep", "--stdin", "--json"]),
        ("native_u32", ["<EV>/bin/t7_ch3_u32-O2", "--stdin", "--json"]),
    ):
        p.add(f"16m_ok_{mode}", mode, cmd, stdin_bytes=b16_raw, expected_exit=0)
        p.add(f"16m_over_{mode}", mode, cmd, stdin_bytes=b16_over, expected_exit=2)
        for btag, bad_in in (("nul", b"7\x00\n"), ("ff", b"\xff\n"), ("extra", b"7\n8\n"), ("empty", b"")):
            p.add(f"bad_{btag}_{mode}", mode, cmd, stdin_bytes=bad_in, expected_exit=2)
        p.add(f"unterm_{mode}", mode, cmd, stdin_bytes=b"7", expected_exit=0)
    p.add("k_stdin_reject", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch3_k.pep", "--stdin", "--json"], stdin_bytes=b"7\n", expected_exit=2)
    p.add("stdin_plus_pos_reject", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch3_u32.pep", "--stdin", "--json", "--", "7"], stdin_bytes=b"7\n", expected_exit=2)

    # --- T7.3 ---
    p.set_test_id("T7.3_ch4_session_requests")
    sess_cmd = ["<COMPILER>", "session", "<EV>/fixtures/t7/ch3_u32.pep"]
    long_sess = (b"a" * 50000 + b"\n") * 3 + b"check\nquit\n"
    p.add("b_long_3x50k", "host_b", sess_cmd, stdin_bytes=long_sess)
    for cs in (1, 7, 64, 4096, 65536):
        routes = ("interp", "O0", "O2") if cs in (1, 4096) else ("O2",)
        p.add_entry_routes(f"long_3x50k_cs_{cs}", "read_session_stream", ["0", "65535", "262144", str(cs), "0"], routes=routes, read_files=[(0, "<EV>/fixtures/t7/ch4_long_3x50k.txt")], fuel=200_000_000)
    sess_67a = b"check\n" * 64 + b"bad\ncheck\ncheck\nquit\n"
    sess_67b = b"check\n" * 64 + b"check\nbad\ncheck\nquit\n"
    p.add("b_67a", "host_b", sess_cmd, stdin_bytes=sess_67a)
    p.add("b_67b", "host_b", sess_cmd, stdin_bytes=sess_67b)
    p.add_entry_routes("67a_at_0", "read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_67a.txt")])
    p.add_entry_routes("67b_at_0", "read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_67b.txt")])
    p.add_entry_routes("67a_at_64", "read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, "<EV>/fixtures/t7/ch4_67a.txt")])
    p.add_entry_routes("67b_at_64", "read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, "<EV>/fixtures/t7/ch4_67b.txt")])
    p.add_entry_routes("67a_at_max", "read_session_stream", ["0", "65535", "65535", "64", "4294967295"], read_files=[(0, "<EV>/fixtures/t7/ch4_67a.txt")])
    for ncnt in (63, 64, 65):
        p.add_entry_routes(f"cnt_{ncnt}_at_0", "read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, f"<EV>/fixtures/t7/ch4_cnt_{ncnt}.txt")])
        if ncnt == 65:
            p.add_entry_routes("cnt_65_at_64", "read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, "<EV>/fixtures/t7/ch4_cnt_65.txt")])
    for cs in (1, 4, 4096):
        p.add_entry_routes(f"f2_read_cs_{cs}", "read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture="<EV>/fixtures/t7/ch4_f2_read_after6.fix")
        p.add_entry_routes(f"f2_close_cs_{cs}", "read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture="<EV>/fixtures/t7/ch4_f2_close_fail.fix")
        p.add_entry_routes(f"f2_both_cs_{cs}", "read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture="<EV>/fixtures/t7/ch4_f2_both_fail.fix")
    for f3_nm, f3_bytes in (
        ("ff_first_65536", b"\xff" + b"x" * 65535 + b"\n"),
        ("ff_last_65536", b"x" * 65535 + b"\xff\n"),
        ("u8_only_65535", b"x" * 65534 + b"\xff\n"),
        ("len_only_65536", b"x" * 65536 + b"\n"),
        ("u8_crlf_65535", b"\xff" + b"x" * 65534 + b"\r\n"),
        ("u8_bare_cr_eof_65536", b"\xff" + b"x" * 65534 + b"\r"),
    ):
        p.add(f"b_f3_{f3_nm}", "host_b", sess_cmd, stdin_bytes=b"check\n" + f3_bytes + b"check\n", expected_exit=2)
        for cs in (1, 4096):
            routes = ("interp", "O0", "O2") if cs == 4096 else ("O2",)
            p.add_entry_routes(f"f3_{f3_nm}_cs_{cs}", "read_session_stream", ["0", "65535", "200000", str(cs), "0"], routes=routes, read_files=[(0, f"<EV>/fixtures/t7/ch4_f3_{f3_nm}.txt")], fuel=80_000_000)
    for cs in (1, 7, 64, 4096):
        routes = ("interp", "O0", "O2") if cs in (1, 4096) else ("O2",)
        p.add_entry_routes(f"many_budget_cs_{cs}", "read_session_stream", ["0", "65535", "4000", str(cs), "0"], routes=routes, read_files=[(0, "<EV>/fixtures/t7/ch4_many.txt")], fuel=50_000_000)
    for nm, lim in (
        ("cr_mid_5", 5),
        ("cr_eof_5", 5),
        ("crlf_ok_5", 5),
        ("cr_mid_65535", 65535),
        ("crlf_ok_65535", 65535),
        ("over_65536", 65535),
    ):
        cs_list = (1, 6, 4096) if lim == 5 else (4096,)
        for cs in cs_list:
            p.add_entry_routes(f"cr_{nm}_cs_{cs}", "read_session_stream", ["0", str(lim), "262144", str(cs), "0"], read_files=[(0, f"<EV>/fixtures/t7/ch4_{nm}.txt")], fuel=50_000_000)
    unk_stream = b"check\t--resouXXXXXXXXX\ncheck\t--resource-trace\nquit\n"
    p.add("b_unknown_vs_disallowed", "host_b", sess_cmd, stdin_bytes=unk_stream)
    p.add_entry_routes("unknown_vs_disallowed", "read_session_stream", ["0", "256", "65535", "5", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_unknown_vs_disallowed.txt")])
    run_dis_stream = b"run\t--stdin\nrun\t--trace\t--\t7\nrun\t--resource-trace\t--\t7\ncheck\nquit\n"
    p.add("b_run_disallowed", "host_b", sess_cmd, stdin_bytes=run_dis_stream)
    p.add_entry_routes("run_disallowed", "read_session_stream", ["0", "65535", "65535", "7", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_run_disallowed.txt")])
    per_cmd_stream = (
        b"check\t--fuel\t10\n"
        b"check\t--path\t[0]\n"
        b"check\t--json\t--json\n"
        b"test\t--native\n"
        b"check\t--entry\tmain\n"
        b"build\n"
        b"run\t--\t7\n"
        b"check\t--native\t--entry\tmain\n"
        b"quit\n"
    )
    p.add("b_per_cmd_opts", "host_b", sess_cmd, stdin_bytes=per_cmd_stream)
    p.add_entry_routes("per_cmd_opts", "read_session_stream", ["0", "65535", "65535", "7", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_per_cmd_opts.txt")])
    sess_mixed = b"check\r\nbad\ncheck\t--stdin\ncheck\t--trace\ncheck\t--resource-trace\ncheck\rfoo\ncheck\nquit\n"
    p.add("b_mixed", "host_b", sess_cmd, stdin_bytes=sess_mixed)
    for cs in (1, 17, 4096):
        p.add_entry_routes(f"mixed_cs_{cs}", "read_session_stream", ["0", "65535", "65535", str(cs), "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_mixed.txt")])
    p.add_entry_routes("unterm", "read_session_stream", ["0", "65535", "65535", "2", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_unterm.txt")])
    p.add_entry_routes("badutf8", "read_session_stream", ["0", "65535", "65535", "3", "0"], read_files=[(0, "<EV>/fixtures/t7/ch4_badutf8.txt")])
    p.add("b_s_over", "host_b", sess_cmd, stdin_bytes=b"check\n" + b"a" * 65536 + b"\n", expected_exit=2)
    p.add("b_s_u8", "host_b", sess_cmd, stdin_bytes=b"check\n\xff\n", expected_exit=2)
    p.add("b_s_empty", "host_b", sess_cmd, stdin_bytes=b"")
    p.add("b_s_restart", "host_b", sess_cmd, stdin_bytes=b"check\n")
    p.add("b_interactive_session", "host_b", sess_cmd, stdin_bytes=b"bad\ncheck\nquit\n", interactive_session=True)

    # --- T7.4 ---
    p.set_test_id("T7.4_ch5_io_fixtures")
    fx_plan: list[tuple[str, int | None]] = [
        ("65535_ok", 0),
        ("slot0_valid", 0),
        ("slot0_trailing_cr_eof", 0),
        ("lead_cr_valid", 0),
        ("key_cr_valid", 0),
        ("val_cr_space_valid", 0),
        ("val_double_cr_valid", 0),
        ("comment_cr_valid", 0),
        ("slot_comment_cr_valid", 0),
        ("hex_cr_spaces_valid", 0),
        ("65536_over", 4),
        ("nul", 2),
        ("bad_utf8", 2),
        ("prec_slot8_then_nul", 2),
        ("prec_slot8_then_ff", 2),
        ("prec_slot8_then_65536", 4),
        ("missing_eq", 2),
        ("bare_cr_mid_val", 2),
        ("cr_comment_after_val", 2),
        ("cr_eq_after_val", 2),
        ("slot8_oob", 2),
        ("bad_hex", 2),
        ("odd_hex", 2),
        ("no_preceding_slot", 2),
        ("unknown_key", 2),
        ("fail_alloc_zero", 2),
        ("bogus_read_err", 2),
        ("bad_bool", 2),
    ]
    for name, b_exp_exit in fx_plan:
        pf_s = f"<EV>/fixtures/t7/ch5_{name}.fix"
        p.add_entry_routes(f"fx_{name}", "validate_fixture_channel", ["0", "4096"], read_files=[(0, pf_s)], fuel=50_000_000)
        if b_exp_exit is not None:
            p.add(f"b_fx_{name}", "host_b", ["<COMPILER>", "run", "<ROOT>/verification/r2_reader.pep", "--entry", "read_transport", "--json", "--io-fixture", pf_s, "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=b_exp_exit)
            p.add(f"n_fx_{name}", "native_O2", ["<EV>/bin/read_transport-O2", "--json", "--io-fixture", pf_s, "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=b_exp_exit)
    p.add_entry_routes("fx_nbsp", "validate_fixture_channel", ["0", "4096"], read_files=[(0, "<EV>/fixtures/t7/ch5_nbsp_route_diff.fix")])
    p.add("b_fx_nbsp", "host_b", ["<COMPILER>", "run", "<ROOT>/verification/r2_reader.pep", "--entry", "read_transport", "--json", "--io-fixture", "<EV>/fixtures/t7/ch5_nbsp_route_diff.fix", "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=0)
    p.add("n_fx_nbsp", "native_O2", ["<EV>/bin/read_transport-O2", "--json", "--io-fixture", "<EV>/fixtures/t7/ch5_nbsp_route_diff.fix", "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=2)
    p.add_entry_routes("fx_override", "read_transport", ["0", "501", "origin_kind(local)", "16", "4", "4", "0", "0"], read_files=[(0, "<EV>/fixtures/t7/ch5_real.bin")], io_fixture="<EV>/fixtures/t7/ch5_65535_ok.fix")
    p.add("b_fx_absent", "host_b", ["<COMPILER>", "run", "<ROOT>/verification/r2_reader.pep", "--entry", "read_transport", "--json", "--io-fixture", "<EV>/fixtures/t7/does_not_exist.fix", "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=5)
    p.add("n_fx_absent", "native_O2", ["<EV>/bin/read_transport-O2", "--json", "--io-fixture", "<EV>/fixtures/t7/does_not_exist.fix", "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=5)

    # --- T7.5 ---
    p.set_test_id("T7.5_ch6_replies_broken_pipe_route_order")
    p.add("b_fix_ok", "host_b", ["<COMPILER>", "fix", "<EV>/fixtures/t7/ch6_fix_ok.pep"])
    p.add("b_fix_rep", "host_b", ["<COMPILER>", "fix", "<EV>/fixtures/t7/ch6_fix_rep.pep"])
    p.add("prelaunch_closed_interp", "host_b", ["<COMPILER>", "run", "<ROOT>/examples/previous.pep", "--json", "--", "1"], pipe_check="prelaunch_closed_interp", expected_exit=5)
    p.add("mid_stream_emit_c", "host_b", ["<COMPILER>", "emit-c", "<ROOT>/verification/r2_reader.pep", "--entry", "analyze_source"], pipe_check="mid_stream_emit_c", expected_exit=5)
    p.add("isolated_linewriter_fix", "host_b", ["<COMPILER>", "fix", "<EV>/fixtures/t7/ch6_fix_ok.pep"], pipe_check="isolated_linewriter_fix", expected_exit=5)
    p.add("isolated_native_iofbf", "native_O2", ["<EV>/bin/t7_ch3_u32-O2", "--json", "--", "7"], pipe_check="isolated_native_iofbf", expected_exit=5)
    p.add("session_reply2_broken_pipe", "host_b", sess_cmd, stdin_bytes=b"check\ncheck\n", pipe_check="session_reply2_broken_pipe", expected_exit=5)
    p.add("route_order_interp", "host_b", ["<COMPILER>", "run", "<ROOT>/verification/r2_reader.pep", "--entry", "read_transport", "--json", "--io-fixture", "<EV>/fixtures/t7/ch6_absent.fix", "--", "x", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=2)
    p.add("route_order_native", "native_O2", ["<EV>/bin/read_transport-O2", "--json", "--io-fixture", "<EV>/fixtures/t7/ch6_absent.fix", "--", "x", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], expected_exit=5)

    # --- T7.6 ---
    p.set_test_id("T7.6_ch7_trace_records_and_routing")
    p.add("ch7_alloc600", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t7/ch7_alloc600.pep", "--trace", "--resource-trace", "--json"])
    p.add("tr_only", "host_b", ["<COMPILER>", "run", "<ROOT>/examples/previous.pep", "--fuel", "7", "--trace", "--", "1"], expected_exit=4)
    p.add("tr_json", "host_b", ["<COMPILER>", "run", "<ROOT>/examples/previous.pep", "--fuel", "7", "--trace", "--json", "--", "1"], expected_exit=4)
    p.add("rt_only", "host_b", ["<COMPILER>", "run", "<ROOT>/examples/previous.pep", "--fuel", "7", "--resource-trace", "--", "1"], expected_exit=4)
    p.add("broken_stderr_h001", "host_b", ["<COMPILER>", "run", "<ROOT>/examples/previous.pep", "--fuel", "7", "--trace", "--json", "--", "1"], pipe_check="broken_stderr_h001", expected_exit=5)

    # --- T8.1 ---
    p.set_test_id("T8.1_documented_b_limitations")
    p.add("slot8_run", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t8/lim_slot8.pep", "--json"])
    p.add("slot8_cli", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t8/lim_slot8.pep", "--read-file", "8=<EV>/fixtures/t8/lim_slot8.pep", "--json"], expected_exit=2)
    p.add("buf_arg", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t8/lim_buf_arg.pep", "--json", "--", "byte_buf(0)"], expected_exit=2)
    p.add("buf_ret", "host_b", ["<COMPILER>", "run", "<EV>/fixtures/t8/lim_buf_ret.pep", "--json"])

    # --- T9.1 ---
    p.set_test_id("T9.1_planted_negative_controls_and_restore")
    nc_dep_files = [(0, "<EV>/fixtures/t9/nc_dep_main.pep")] + [(k, f"<EV>/fixtures/t9/nc_dep{k}.pep") for k in range(1, 8)]
    mutants = [
        ("nc1", "analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "40", "46"], [(0, "<EV>/fixtures/t9/nc_ex2.pep")]),
        ("nc2", "analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "40", "46"], [(0, "<EV>/fixtures/t9/nc_ex2.pep")]),
        ("nc3", "read_transport", ["0", "1", "origin_kind(local)", "5", "3", "2", "0", "0"], [(0, "<EV>/fixtures/t9/nc_six.bin")]),
        ("nc4", "recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], [(0, "<EV>/fixtures/t9/nc_stale.pep"), (1, "<EV>/fixtures/t9/nc_bef1.txt"), (2, "<EV>/fixtures/t9/nc_rep2.txt")]),
        ("nc5", "check_package", ["0", "origin_kind(local)", "8", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], nc_dep_files),
        ("nc6", "read_framed", ["0", "7", "42", "512", "16", "7", "0"], [(0, "<EV>/fixtures/t9/nc_valid.wire")]),
        ("nc7", "analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "25", "31"], [(0, "<EV>/fixtures/t9/nc_canon_eff.pep")]),
        ("nc8", "check_package", ["0", "origin_kind(stdin)", "1", "list(0,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], [(0, "<EV>/fixtures/t9/nc_stdin_alias.pep")]),
    ]
    for mname, entry, margs, mfiles in mutants:
        mpep = f"<EV>/fixtures/t9/mutant_{mname}/r2_reader.pep"
        for opt in (0, 2):
            p.add(
                f"mutant_{mname}_build",
                f"mutant-{mname}-build-O{opt}",
                ["<COMPILER>", "build", mpep, "--entry", entry, "--target", "host", "--opt", str(opt), "-o", f"<EV>/fixtures/t9/mutant_{mname}/{entry}-O{opt}", "--json"],
            )
        mflags = ["--json"]
        for sl, fp in mfiles:
            mflags += ["--read-file", f"{sl}={fp}"]
        p.add(f"mutant_{mname}", f"mutant-{mname}-interp", ["<COMPILER>", "run", mpep, "--entry", entry] + mflags + ["--"] + margs)
        p.add(f"mutant_{mname}", f"mutant-{mname}-O0", [f"<EV>/fixtures/t9/mutant_{mname}/{entry}-O0"] + mflags + ["--"] + margs)
        p.add(f"mutant_{mname}", f"mutant-{mname}-O2", [f"<EV>/fixtures/t9/mutant_{mname}/{entry}-O2"] + mflags + ["--"] + margs)
    p.add_entry_routes("restored_ex2", "analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "40", "46"], read_files=[(0, "<EV>/fixtures/t9/nc_ex2.pep")])
    p.add_entry_routes("restored_six", "read_transport", ["0", "1", "origin_kind(local)", "5", "3", "2", "0", "0"], read_files=[(0, "<EV>/fixtures/t9/nc_six.bin")])
    p.add_entry_routes("restored_stale", "recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, "<EV>/fixtures/t9/nc_stale.pep"), (1, "<EV>/fixtures/t9/nc_bef1.txt"), (2, "<EV>/fixtures/t9/nc_rep2.txt")])
    p.add_entry_routes("restored_deps8", "check_package", ["0", "origin_kind(local)", "8", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=nc_dep_files)
    p.add_entry_routes("restored_wire", "read_framed", ["0", "7", "42", "512", "16", "7", "0"], read_files=[(0, "<EV>/fixtures/t9/nc_valid.wire")])
    p.add_entry_routes("restored_nc7", "analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "25", "31"], read_files=[(0, "<EV>/fixtures/t9/nc_canon_eff.pep")])
    p.add_entry_routes("restored_nc8", "check_package", ["0", "origin_kind(stdin)", "1", "list(0,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"], read_files=[(0, "<EV>/fixtures/t9/nc_stdin_alias.pep")])

    return p.entries


def build_predictions_manifest(*, host_system: str | None = None) -> dict[str, Any]:
    """Independent pre-run expectations & full per-case plan saved BEFORE executing any R2 suite."""
    norm_sys = normalize_host_system(host_system or platform.system())
    planned_runs = build_expected_r2_plan(host_system=norm_sys)
    return {
        "schema": "pepola-r2-predictions-v3",
        "generated_before_execution": True,
        "host_system": norm_sys,
        "expected_entries": list(R2_ENTRIES),
        "expected_test_ids": list(EXPECTED_TEST_IDS),
        "required_three_route_test_ids": sorted(REQUIRED_THREE_ROUTE_TEST_IDS),
        "planned_runs_count": sum(item["expected_count"] for item in planned_runs),
        "planned_runs": planned_runs,
        "independent_expectations": {
            "T1.1_five_bytes_all_splits_file": "5 bytes 41 00 E2 82 AC preserved across all 35 (fc,nc) splits on interp/O0/O2",
            "T1.2_five_bytes_splits_fixture": "5 bytes preserved via --io-fixture across 7 split boundaries on interp/O0/O2",
            "T1.3_exact_cap_vs_plus_one": "cap=5 accepts 5 bytes (eof=true) and rejects 6 bytes (limit_exceeded, excess=0x21)",
            "T1.4_empty_transport": "0 bytes accepted with eof=true, loc=(1,1)",
            "T1.5_faults_recovery_cancel_reclaim": "partial read, double fail, close_uncertain transfer, cancel, alloc_fail, quota, fuel abort supervisor_reclaim [1,2]",
            "T2.1_valid_framed_transfer_all_chunks": "framed 5-byte transfer across chunk sizes 0..64, exact wire_cap=56 ok, >56 rejected reason 8",
            "T2.2_framed_protocol_rejections": "all 11 malformed/out-of-order/overflow framed attacks rejected with exact reason codes",
            "T2.3_same_length_substitution_detected": "same-length byte change 0xAC->0xAD detected via lossless retained bytes",
            "T3.1_handoff_ex1_previous_splits": "previous.pep CRLF+spaces raw [55,69) -> fmt [51,65) loc (1,56) across EVERY split 1..72",
            "T3.2_handoff_ex2_multibyte_splits": "€+CRLF before bad(0) raw [40,46) -> fmt [39,45) loc (2,31) across EVERY split 1..49",
            "T3.3_handoff_ex3_whole_and_isolated": "add(10,20) whole [25,27) & isolated [7,9) across EVERY split",
            "T3.4_escapes_arrows_utf8_split_reads": "escapes, ->, €, CRLF preserved across EVERY split 1..len",
            "T3.5_reordered_effects_and_discontiguous": "io [25,27)->[31,33), alloc [28,33)->[25,30), whole [24,34)->[24,34), discontiguous [24,27)->discontiguous, 3-effect, spaced, CRLF, keyword-val, emoji4",
            "T4.1_lf_crlf_cr_parity_and_distinct_ids": "LF/CRLF/CR produce identical canonical bytes and 3 distinct raw source_ids",
            "T5.1_lexical_encoding_size_boundaries": "64/65 ident, 255/256 text, 65535/65536 overflow with excess byte ' '/'Z', both first-invalid-byte and B diagnostic token span on malformed UTF-8, partial-read loc (2,2)",
            "T6.1_package_262144_deps_shared_embedded": "262144 raw ok / fmt L001, 262143 raw+fmt ok, formatted reread ok, dep_count 0/7 ok vs 8 rejected limit_exceeded, missing slot io_err, shared dedup, embedded math.pep",
            "T6.2_one_read_edit_recheck_and_stdin": "PePoLa recheck_edit 1 file_open on slot 0, valid edit ok + orig_survived, stale same-len edit rejected matching B V001 [29,30), reopen denied 0 opens, CRLF+€, OOB, bad_identity, 65536 candidate overflow + separate B stdin checks",
            "T7.1_ch1_command_args": "argv 65B a/b distinguished at win_offset=0 (digests+truncated) and win_offset=64, 63/64/65B, split UTF-8, spaces, empty, negative, literal --json after --",
            "T7.2_ch3_typed_values_16mib": "7+64sp -> some(7) vs 7+63sp+8 -> none + continuation @64='8' matching B/native, u32 limits, 16 MiB+CRLF ok (peak 65536 B) vs +1 rejected",
            "T7.3_ch4_session_requests": "chunk-size-independent 3x50000+check+quit across cs=1..65536 matching B [2,2,2,0], stream_budget_exceeded at 4000, bare CR exact offset 5 & 65535, unknown vs disallowed flags matching B, interactive B flush check",
            "T7.4_ch5_io_fixtures": "framing vs semantic validation rejecting slot=8, bytes_hex=XX, unknown=42, fail_alloc_at=0, read_error=bogus matching B exit 2 input",
            "T7.5_ch6_replies_broken_pipe_route_order": "plain fix exact bytes, pre-launch closed pipe proven before launch exit 5, mid-stream emit-c exit 5, isolated flush checks (LineWriter fix, libc native, live session reply 2), route error order",
            "T7.6_ch7_trace_records_and_routing": "1024 exec + 1 trunc + 1200 resource events in order, 7-step routing, broken stderr H001 retaining L001 cause",
            "T8.1_documented_b_limitations": "L1 slot 8 MAX_FILES vs 32 modules, L2 opaque byte_buf handle",
            "T9.1_planted_negative_controls_and_restore": "all 8 behavioral mutants NC1..NC8 build cleanly and fail as expected across interp/O0/O2; restored clean code passes across interp/O0/O2",
        },
    }


@dataclass
class R2Runner:
    compiler: Path
    evidence_dir: Path
    mode: str = "verify"
    expected_compiler_sha256: str | None = None
    allow_existing_dir: bool = False
    pep_path: Path = R2_PEP
    enforce_plan: bool = True
    binaries: dict[tuple[str, int], Path] = field(default_factory=dict)
    records: list[dict[str, Any]] = field(default_factory=list)
    compiler_identity: dict[str, Any] = field(init=False)
    host_system: str = field(init=False)
    host_machine: str = field(init=False)
    predictions_manifest: dict[str, Any] = field(init=False)
    predictions_sha256: str = field(init=False)
    _plan_by_config_key: dict[str, dict[str, Any]] = field(init=False)
    bin_dir: Path = field(init=False)
    fix_dir: Path = field(init=False)
    art_dir: Path = field(init=False)
    raw_log_path: Path = field(init=False)
    _run_seq: int = field(default=0, init=False)
    _current_test_id: str = field(default="setup", init=False)
    _routes_by_test: dict[str, set[str]] = field(default_factory=dict, init=False)
    _route_counts_by_test: dict[str, dict[str, int]] = field(default_factory=dict, init=False)

    def __post_init__(self) -> None:
        self.evidence_dir = self.evidence_dir.resolve()
        if not self.allow_existing_dir:
            require(
                not self.evidence_dir.exists(),
                f"evidence directory already exists (refusing to reuse/overwrite): {self.evidence_dir}",
            )
        self.host_system = normalize_host_system(platform.system())
        self.host_machine = normalize_machine(platform.machine())
        self.compiler_identity = verify_compiler_identity(
            self.compiler,
            mode=self.mode,
            expected_sha256=self.expected_compiler_sha256,
        )
        self.compiler = Path(self.compiler_identity["compiler_path"])
        self.evidence_dir.mkdir(parents=True, exist_ok=self.allow_existing_dir)
        self.bin_dir = self.evidence_dir / "bin"
        self.fix_dir = self.evidence_dir / "fixtures"
        self.art_dir = self.evidence_dir / "artifacts"
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.fix_dir.mkdir(parents=True, exist_ok=True)
        self.art_dir.mkdir(parents=True, exist_ok=True)
        self.raw_log_path = self.evidence_dir / "raw-runs.jsonl"
        # Save independent predictions & complete per-case plan BEFORE running any verification work
        self.predictions_manifest = build_predictions_manifest(host_system=self.host_system)
        self._plan_by_config_key = {item["config_key"]: item for item in self.predictions_manifest["planned_runs"]}
        pred_path = self.evidence_dir / "predictions.json"
        if not pred_path.exists():
            pred_path.write_text(json.dumps(self.predictions_manifest, indent=2) + "\n", encoding="utf-8")
        self.predictions_sha256 = sha256_file(pred_path)

    def set_test_id(self, test_id: str) -> None:
        self._current_test_id = test_id

    def suite_dir(self, name: str) -> Path:
        p = self.fix_dir / name
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _capture_stream(self, data: bytes, seq: int, kind: str) -> dict[str, Any]:
        info: dict[str, Any] = {"bytes": len(data), "sha256": sha256_bytes(data)}
        if len(data) <= INLINE_CAPTURE_LIMIT:
            info["text"] = data.decode("utf-8", errors="replace")
        else:
            out_f = self.art_dir / f"run-{seq:05d}.{kind}"
            out_f.write_bytes(data)
            info["file"] = out_f.relative_to(self.evidence_dir).as_posix()
            info["preview"] = data[:256].decode("utf-8", errors="replace")
        return info

    def _resolve_plan_metadata(
        self,
        *,
        test_id: str,
        route: str,
        str_cmd: list[str],
        stdin_bytes: bytes | None,
        pipe_check: str | None,
        interactive_session: bool,
    ) -> tuple[str, str, int | None]:
        canonical_cmd = canonicalize_cmd_args(
            str_cmd,
            compiler_path=str(self.compiler),
            evidence_dir_recorded=str(self.evidence_dir),
            root_dir_recorded=str(ROOT),
        )
        cfg_key = compute_config_key(
            test_id=test_id,
            route=route,
            canonical_cmd=canonical_cmd,
            stdin_bytes=len(stdin_bytes) if stdin_bytes is not None else None,
            stdin_sha256=sha256_bytes(stdin_bytes) if stdin_bytes is not None else None,
            pipe_check=pipe_check,
            interactive_session=interactive_session,
        )
        planned = self._plan_by_config_key.get(cfg_key)
        if self.enforce_plan:
            require(
                planned is not None,
                f"unplanned R2 subprocess run ({test_id} [{route}]): canonical_cmd={canonical_cmd} "
                f"stdin_len={len(stdin_bytes) if stdin_bytes is not None else None} pipe_check={pipe_check!r} "
                f"interactive={interactive_session}",
            )
            return planned["case_key"], cfg_key, planned["expected_exit"]
        return f"{test_id}::ad_hoc::{route}", cfg_key, None

    def _record_route_count(self, route: str) -> None:
        if not route.startswith("build") and "-build-" not in route:
            self._routes_by_test.setdefault(self._current_test_id, set()).add(route)
            rc = self._route_counts_by_test.setdefault(self._current_test_id, {})
            rc[route] = rc.get(route, 0) + 1

    def log_custom_run(
        self,
        cmd: list[Any],
        *,
        route: str,
        exit_code: int,
        stdout: bytes,
        stderr: bytes,
        elapsed_s: float,
        timed_out: bool = False,
        stdin_bytes: bytes | None = None,
        input_files: list[Path] | None = None,
        termination_cause: str = "exited",
        exchange: list[dict[str, Any]] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> int:
        """Append a raw-run audit record for interactive or custom-pipe subprocesses."""
        self._run_seq += 1
        seq = self._run_seq
        str_cmd = [a.decode("latin1") if isinstance(a, bytes) else str(a) for a in cmd]
        pipe_check = extra.get("pipe_check") if extra else None
        interactive_session = bool(extra.get("interactive_session", False)) if extra else False
        case_key, config_key, planned_exit = self._resolve_plan_metadata(
            test_id=self._current_test_id,
            route=route,
            str_cmd=str_cmd,
            stdin_bytes=stdin_bytes,
            pipe_check=pipe_check,
            interactive_session=interactive_session,
        )
        in_meta = []
        for fp in input_files or []:
            if fp.is_file():
                in_meta.append({"path": str(fp), "bytes": fp.stat().st_size, "sha256": sha256_file(fp)})
            else:
                in_meta.append({"path": str(fp), "missing": True})
        entry: dict[str, Any] = {
            "seq": seq,
            "test_id": self._current_test_id,
            "case_key": case_key,
            "config_key": config_key,
            "route": route,
            "cmd": str_cmd,
            "inputs": in_meta,
            "exit_code": exit_code,
            "expected_exit": planned_exit,
            "timed_out": timed_out,
            "termination_cause": termination_cause,
            "elapsed_s": round(elapsed_s, 5),
            "stdout": self._capture_stream(stdout, seq, "stdout"),
            "stderr": self._capture_stream(stderr, seq, "stderr"),
        }
        if stdin_bytes is not None:
            entry["stdin"] = {"bytes": len(stdin_bytes), "sha256": sha256_bytes(stdin_bytes)}
        if exchange is not None:
            entry["exchange"] = exchange
        if extra is not None:
            entry.update(extra)
        with self.raw_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        self._record_route_count(route)
        return seq

    def logged_run(
        self,
        argv: list[Any],
        *,
        route: str = "host_b",
        stdin_bytes: bytes | None = None,
        input_files: list[Path] | None = None,
        cwd: Path | None = None,
        timeout: float = DEFAULT_CMD_TIMEOUT_S,
        trace_summary: dict[str, Any] | None = None,
    ) -> RunResult:
        rr = run_cmd(argv, stdin_bytes=stdin_bytes, cwd=cwd, timeout=timeout)
        self._run_seq += 1
        seq = self._run_seq
        case_key, config_key, planned_exit = self._resolve_plan_metadata(
            test_id=self._current_test_id,
            route=route,
            str_cmd=rr.argv,
            stdin_bytes=stdin_bytes,
            pipe_check=None,
            interactive_session=False,
        )
        in_meta = []
        for fp in input_files or []:
            if fp.is_file():
                in_meta.append({"path": str(fp), "bytes": fp.stat().st_size, "sha256": sha256_file(fp)})
            else:
                in_meta.append({"path": str(fp), "missing": True})
        entry: dict[str, Any] = {
            "seq": seq,
            "test_id": self._current_test_id,
            "case_key": case_key,
            "config_key": config_key,
            "route": route,
            "cmd": rr.argv,
            "inputs": in_meta,
            "exit_code": rr.exit_code,
            "expected_exit": planned_exit,
            "timed_out": rr.timed_out,
            "termination_cause": "timed_out" if rr.timed_out else "exited",
            "elapsed_s": round(rr.elapsed_s, 5),
            "stdout": self._capture_stream(rr.stdout, seq, "stdout"),
            "stderr": self._capture_stream(rr.stderr, seq, "stderr"),
        }
        if stdin_bytes is not None:
            entry["stdin"] = {
                "bytes": len(stdin_bytes),
                "sha256": sha256_bytes(stdin_bytes),
            }
        if trace_summary is not None:
            entry["trace_summary"] = trace_summary
        with self.raw_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        self._record_route_count(route)
        require(not rr.timed_out, f"command timed out after {timeout}s ({self._current_test_id} [{route}]): {rr.argv}")
        return rr

    def build_all(self) -> dict[str, dict[str, Any]]:
        self.set_test_id("build_all")
        meta: dict[str, dict[str, Any]] = {}
        for mod in R2_MODULES:
            fmt_chk = self.logged_run([str(self.compiler), "fmt", str(mod), "--check", "--json"], route="build", input_files=[mod])
            require(
                fmt_chk.exit_code == 0 and fmt_chk.json_stdout().get("ok") is True,
                f"fmt --check failed on {mod}: {fmt_chk.stdout_text} {fmt_chk.stderr_text}",
            )

        chk = self.logged_run([str(self.compiler), "check", str(self.pep_path), "--json"], route="build", input_files=list(R2_MODULES))
        require(chk.exit_code == 0, f"check failed: {chk.stdout_text} {chk.stderr_text}")
        chk_j = chk.json_stdout()
        require(chk_j.get("ok") is True, f"check not ok: {chk_j}")

        for entry in R2_ENTRIES:
            pref = self.logged_run(
                [str(self.compiler), "check", str(self.pep_path), "--native", "--entry", entry, "--json"],
                route="build",
                input_files=list(R2_MODULES),
            )
            require(pref.exit_code == 0, f"native preflight failed for {entry}: {pref.stdout_text}")
            pref_j = pref.json_stdout()
            entry_info: dict[str, Any] = {"c_bytes": pref_j["native"]["c_bytes"]}
            for opt in (0, 2):
                out_bin = self.bin_dir / native_exe_name(f"{entry}-O{opt}", host_system=self.host_system)
                res = self.logged_run(
                    [
                        str(self.compiler),
                        "build",
                        str(self.pep_path),
                        "--entry",
                        entry,
                        "--target",
                        "host",
                        "--opt",
                        str(opt),
                        "-o",
                        str(out_bin),
                        "--json",
                    ],
                    route=f"build-O{opt}",
                    input_files=list(R2_MODULES),
                )
                require(res.exit_code == 0, f"build failed {entry} -O{opt}: {res.stdout_text} {res.stderr_text}")
                self.binaries[(entry, opt)] = out_bin
                entry_info[f"O{opt}_bytes"] = out_bin.stat().st_size
                entry_info[f"O{opt}_sha256"] = sha256_file(out_bin)
            meta[entry] = entry_info
        return meta

    def run_entry_routes(
        self,
        entry: str,
        args: list[str],
        *,
        routes: tuple[str, ...] = ("interp", "O0", "O2"),
        read_files: list[tuple[int, Path]] | None = None,
        io_fixture: Path | None = None,
        fuel: int | None = None,
        max_bytes: int | None = None,
        resource_trace: bool = True,
        require_trace_events: bool = True,
        expect_exit: int = 0,
        timeout: float = DEFAULT_CMD_TIMEOUT_S,
    ) -> dict[str, Any]:
        """Run one PePoLa R2 entry across interpreter, native -O0, and native -O2, asserting exact parity."""
        flags: list[str] = ["--json"]
        if fuel is not None:
            flags += ["--fuel", str(fuel)]
        if max_bytes is not None:
            flags += ["--max-bytes", str(max_bytes)]
        if resource_trace:
            flags.append("--resource-trace")
        if io_fixture is not None:
            flags += ["--io-fixture", str(io_fixture)]
        in_files: list[Path] = []
        if io_fixture is not None:
            in_files.append(io_fixture)
        for slot, path in read_files or []:
            flags += ["--read-file", f"{slot}={path}"]
            in_files.append(path)

        out_by_route: dict[str, dict[str, Any]] = {}
        first_payload: dict[str, Any] | None = None
        first_trace: dict[str, Any] | None = None

        for route in routes:
            if route == "interp":
                cmd = [str(self.compiler), "run", str(self.pep_path), "--entry", entry] + flags + ["--"] + args
            elif route == "O0":
                cmd = [str(self.binaries[(entry, 0)])] + flags + ["--"] + args
            elif route == "O2":
                cmd = [str(self.binaries[(entry, 2)])] + flags + ["--"] + args
            else:
                raise VerificationError(f"unknown route {route}")

            rr = self.logged_run(cmd, route=route, input_files=in_files, timeout=timeout)
            require(
                rr.exit_code == expect_exit,
                f"{entry} [{route}] expected exit {expect_exit}, got {rr.exit_code}\n"
                f"cmd={rr.argv}\nstdout={rr.stdout_text}\nstderr={rr.stderr_text}",
            )
            j = rr.json_stdout()
            trace_info = (
                verify_resource_conservation(rr.stderr_text, max_bytes=max_bytes, require_events=require_trace_events)
                if resource_trace
                else None
            )

            self._routes_by_test.setdefault(self._current_test_id, set()).add(route)
            out_by_route[route] = {
                "exit_code": rr.exit_code,
                "json": j,
                "elapsed_s": round(rr.elapsed_s, 4),
                "trace": trace_info,
                "cmd": rr.argv,
            }

            if first_payload is None:
                first_payload = j
                first_trace = trace_info
            else:
                # Documented route difference: standalone native binaries omit only the
                # source-derived 'file', 'message', 'line', 'column' fields on eval aborts,
                # while keeping source_id, code, stage, symbol, path, span, source_span,
                # steps, aborted, and aborted_identities identical.
                if j.get("ok") is False and first_payload.get("ok") is False:
                    def _norm_err(d: dict[str, Any]) -> dict[str, Any]:
                        return {k: v for k, v in d.items() if k not in ("file", "message", "line", "column")}

                    require(
                        _norm_err(j) == _norm_err(first_payload),
                        f"Route error parity mismatch on {entry} ({route} vs {routes[0]}):\n"
                        f"  first={first_payload}\n  curr ={j}",
                    )
                    if route == "O2" and "O0" in out_by_route:
                        require(j == out_by_route["O0"]["json"], f"O0 vs O2 mismatch on {entry}")
                else:
                    require(
                        j == first_payload,
                        f"Route parity mismatch on {entry} ({route} vs {routes[0]}):\n"
                        f"  first={first_payload}\n  curr ={j}",
                    )
                if resource_trace:
                    require(
                        trace_info == first_trace,
                        f"Resource trace mismatch on {entry} ({route} vs {routes[0]}):\n"
                        f"  first={first_trace}\n  curr ={trace_info}",
                    )

        require(first_payload is not None, "no routes executed")
        return {
            "routes": out_by_route,
            "json": first_payload,
            "trace": first_trace,
        }

    def record(self, test_id: str, suite: str, status: str, details: dict[str, Any]) -> None:
        counts = dict(sorted(self._route_counts_by_test.get(test_id, {}).items()))
        observed_routes = list(counts.keys())
        self.records.append(
            {
                "test_id": test_id,
                "suite": suite,
                "verdict": status,
                "routes_executed": observed_routes,
                "route_counts": counts,
                "details": details,
            }
        )


# ---------------------------------------------------------------------------
# Suite T1: Arbitrary-chunk raw byte retention & I/O failure/recovery/abort
# ---------------------------------------------------------------------------


def suite_t1_raw_transport(r: R2Runner) -> None:
    sdir = r.suite_dir("t1")
    five = bytes.fromhex("41 00 E2 82 AC")
    six = five + b"!"
    p_five = sdir / "five.bin"
    p_six = sdir / "six.bin"
    p_empty = sdir / "empty.bin"
    p_five.write_bytes(five)
    p_six.write_bytes(six)
    p_empty.write_bytes(b"")

    # T1.1: Split 41 00 E2 82 AC across all 35 (first_chunk, next_chunk) combinations
    r.set_test_id("T1.1_five_bytes_all_splits_file")
    split_steps: dict[str, int] = {}
    for fc in (0, 1, 2, 3, 4, 5, 6):
        for nc in (0, 1, 2, 3, 5):
            res = r.run_entry_routes(
                "read_transport",
                ["0", "101", "origin_kind(local)", "16", str(fc), str(nc), "0", "0"],
                read_files=[(0, p_five)],
            )
            rep = decode_transport_report(parse_pepola_value(res["json"]["value"]))
            require(rep["status"] == "ok", f"T1.1 split ({fc},{nc}): {rep}")
            require(rep["file_id"] == 101 and rep["origin"] == "local", f"T1.1 meta: {rep}")
            require(rep["byte_len"] == 5 and rep["eof_proven"] is True, f"T1.1 len/eof: {rep}")
            require(rep["window"] == five, f"bytes mismatch at split ({fc},{nc}): {rep['window'].hex()}")
            require(rep["excess_byte"] == ("none", []) and rep["io_fail"] == ("none", []), f"T1.1 err: {rep}")
            split_steps[f"{fc}+{nc}"] = res["json"]["steps"]
    r.record(
        "T1.1_five_bytes_all_splits_file",
        "T1",
        "PASS",
        {
            "input_hex": five.hex(),
            "splits_tested": len(split_steps),
            "split_3_2_steps": split_steps["3+2"],
            "split_3_1_steps": split_steps["3+1"],
        },
    )

    # T1.2: Same 5 bytes via --io-fixture across 7 split boundaries (Finding 11 expanded fixture split coverage!)
    r.set_test_id("T1.2_five_bytes_splits_fixture")
    p_five_fix = sdir / "five.fix"
    p_five_fix.write_text("slot=0\nbytes_hex=4100E282AC\n", encoding="utf-8")
    fix_split_steps: dict[str, int] = {}
    for fc, nc in ((0, 1), (1, 1), (2, 1), (3, 1), (3, 2), (4, 1), (5, 2)):
        res = r.run_entry_routes(
            "read_transport",
            ["0", "102", "origin_kind(local)", "16", str(fc), str(nc), "0", "0"],
            io_fixture=p_five_fix,
        )
        rep = decode_transport_report(parse_pepola_value(res["json"]["value"]))
        require(rep["status"] == "ok" and rep["eof_proven"] is True and rep["window"] == five, f"T1.2 ({fc},{nc}): {rep}")
        fix_split_steps[f"{fc}+{nc}"] = res["json"]["steps"]
    r.record(
        "T1.2_five_bytes_splits_fixture",
        "T1",
        "PASS",
        {"fixture_splits_tested": len(fix_split_steps), "split_3_2_steps": fix_split_steps["3+2"], "hex": five.hex()},
    )

    # T1.3: Exact-capacity (cap=5, 5 bytes) vs +1 overflow probe (cap=5, 6 bytes)
    r.set_test_id("T1.3_exact_cap_vs_plus_one")
    res_exact = r.run_entry_routes(
        "read_transport",
        ["0", "103", "origin_kind(local)", "5", "3", "2", "0", "0"],
        read_files=[(0, p_five)],
    )
    rep_exact = decode_transport_report(parse_pepola_value(res_exact["json"]["value"]))
    require(
        rep_exact["status"] == "ok" and rep_exact["byte_len"] == 5 and rep_exact["eof_proven"] is True and rep_exact["window"] == five,
        f"T1.3 exact: {rep_exact}",
    )

    res_over = r.run_entry_routes(
        "read_transport",
        ["0", "104", "origin_kind(local)", "5", "3", "2", "0", "0"],
        read_files=[(0, p_six)],
    )
    rep_over = decode_transport_report(parse_pepola_value(res_over["json"]["value"]))
    require(
        rep_over["status"] == "limit_exceeded"
        and rep_over["byte_len"] == 5
        and rep_over["eof_proven"] is False
        and rep_over["err_offset"] == 5
        and rep_over["excess_byte"] == ("some", [("u8", [33])])
        and rep_over["window"] == five,
        f"T1.3 over: {rep_over}",
    )
    r.record(
        "T1.3_exact_cap_vs_plus_one",
        "T1",
        "PASS",
        {"exact_steps": res_exact["json"]["steps"], "over_steps": res_over["json"]["steps"], "excess_byte": 33},
    )

    # T1.4: Empty input (0 bytes)
    r.set_test_id("T1.4_empty_transport")
    res_empty = r.run_entry_routes(
        "read_transport",
        ["0", "105", "origin_kind(local)", "5", "3", "1", "0", "0"],
        read_files=[(0, p_empty)],
    )
    rep_empty = decode_transport_report(parse_pepola_value(res_empty["json"]["value"]))
    require(
        rep_empty["status"] == "ok"
        and rep_empty["byte_len"] == 0
        and rep_empty["eof_proven"] is True
        and rep_empty["window"] == b""
        and rep_empty["target_loc"] == (1, 1),
        f"T1.4 empty: {rep_empty}",
    )
    r.record("T1.4_empty_transport", "T1", "PASS", {"steps": res_empty["json"]["steps"]})

    # T1.5: Fault injection, recovery, cancellation, quota, fuel abort + supervisor reclaim
    r.set_test_id("T1.5_faults_recovery_cancel_reclaim")
    fault_cases = [
        ("read_after_3", "slot=0\nbytes_hex=4100E282AC\nread_error=read_failed\nread_error_after=3\n", 3, five[:3], "read_failed", None, None),
        ("double_fail", "slot=0\nbytes_hex=4100E282AC\nread_error=read_failed\nread_error_after=3\nclose_error=close_failed\n", 3, five[:3], "read_failed", "close_failed", None),
        ("close_uncertain", "slot=0\nbytes_hex=4100E282AC\nclose_uncertain=1\n", 5, five, "close_uncertain", None, None),
        ("cancel_on_read", "slot=0\nbytes_hex=4100E282AC\ncancel_on_read=1\n", 0, b"", "cancelled", None, None),
        ("fail_alloc_at_1", "fail_alloc_at=1\nslot=0\nbytes_hex=4100E282AC\n", 0, b"", "alloc_failed", None, None),
        ("quota_exceeded", "slot=0\nbytes_hex=4100E282AC\n", 0, b"", "quota_exceeded", None, 4),
    ]
    fault_summary: dict[str, Any] = {}
    for name, body, exp_len, exp_prefix, exp_prim, exp_sec, max_b in fault_cases:
        pf = sdir / f"fault_{name}.fix"
        pf.write_text(body, encoding="utf-8")
        res = r.run_entry_routes(
            "read_transport",
            ["0", "106", "origin_kind(local)", "16", "3", "2", "0", "0"],
            io_fixture=pf,
            max_bytes=max_b,
        )
        rep = decode_transport_report(parse_pepola_value(res["json"]["value"]))
        require(rep["status"] == "io_err" and rep["eof_proven"] is False, f"{name}: {rep}")
        require(rep["byte_len"] == exp_len and rep["window"] == exp_prefix, f"{name}: {rep}")
        iof = rep["io_fail"]
        require(iof[0] == "some" and iof[1][0][0] == "io_failure", f"{name}: {iof}")
        prim, sec, omitted = iof[1][0][1]
        require(decode_enum(prim, "io_error") == exp_prim, f"{name}: {prim}")
        if exp_sec is None:
            require(sec == ("none", []), f"{name}: {sec}")
        else:
            require(sec[0] == "some" and decode_enum(sec[1][0], "io_error") == exp_sec, f"{name}: {sec}")
        require(omitted == 0, f"{name}: omitted={omitted}")
        if name == "close_uncertain":
            require(len(res["trace"]["recoveries"]) == 1, f"{name}: expected 1 recovery")
        fault_summary[name] = {"steps": res["json"]["steps"], "peak_bytes": res["trace"]["peak_bytes"]}

    res_fuel = r.run_entry_routes(
        "read_transport",
        ["0", "107", "origin_kind(local)", "16", "1", "1", "0", "0"],
        read_files=[(0, p_five)],
        fuel=200,
        expect_exit=4,
    )
    require(res_fuel["json"]["code"] == "L001" and res_fuel["json"]["aborted"] is True, f"fuel: {res_fuel['json']}")
    require(res_fuel["json"]["aborted_identities"] == [1, 2], f"fuel ids: {res_fuel['json']}")
    require(res_fuel["trace"]["reclaims"] == 2, f"fuel reclaims: {res_fuel['trace']}")
    fault_summary["fuel_abort_reclaim"] = {"code": "L001", "aborted_identities": [1, 2], "reclaims": 2}
    r.record("T1.5_faults_recovery_cancel_reclaim", "T1", "PASS", fault_summary)


# ---------------------------------------------------------------------------
# Suite T2: Concrete framed transfer protocol (read_framed)
# ---------------------------------------------------------------------------


def suite_t2_framed_transfer(r: R2Runner) -> None:
    sdir = r.suite_dir("t2")
    five = bytes.fromhex("41 00 E2 82 AC")
    valid_wire = pack_framed_wire(
        [
            (1, 7, 42, 0, 3, five[:3]),
            (1, 7, 42, 3, 2, five[3:]),
            (2, 7, 42, 5, 5, b""),
        ]
    )
    p_valid = sdir / "valid.wire"
    p_valid.write_bytes(valid_wire)

    r.set_test_id("T2.1_valid_framed_transfer_all_chunks")
    for cs in (0, 1, 3, 7, 17, 64):
        res = r.run_entry_routes(
            "read_framed",
            ["0", "7", "42", "512", "16", str(cs), "0"],
            read_files=[(0, p_valid)],
        )
        rep = decode_framed_report(parse_pepola_value(res["json"]["value"]))
        require(
            rep["status"] == "ok" and rep["eof_proven"] is True and rep["byte_len"] == 5 and rep["chunks_accepted"] == 2 and rep["window"] == five,
            f"T2.1 cs={cs}: {rep}",
        )

    res_exact_wc = r.run_entry_routes("read_framed", ["0", "7", "42", "56", "16", "7", "0"], read_files=[(0, p_valid)])
    rep_exact_wc = decode_framed_report(parse_pepola_value(res_exact_wc["json"]["value"]))
    require(rep_exact_wc["status"] == "ok" and rep_exact_wc["eof_proven"] is True and rep_exact_wc["window"] == five, f"exact wc: {rep_exact_wc}")

    p_wire_garbage = sdir / "wire_cap_garbage.wire"
    p_wire_garbage.write_bytes(valid_wire + b"\x99\x88\x77")
    res_wg = r.run_entry_routes("read_framed", ["0", "7", "42", "56", "16", "7", "0"], read_files=[(0, p_wire_garbage)])
    rep_wg = decode_framed_report(parse_pepola_value(res_wg["json"]["value"]))
    require(
        rep_wg["status"] == "limit_exceeded" and rep_wg["eof_proven"] is False and rep_wg["err_reason"] == 8 and rep_wg["err_offset"] == 56,
        f"wire garbage: {rep_wg}",
    )

    wire_3chunk = pack_framed_wire(
        [
            (1, 7, 42, 0, 2, five[:2]),
            (1, 7, 42, 2, 2, five[2:4]),
            (1, 7, 42, 4, 1, five[4:]),
            (2, 7, 42, 5, 5, b""),
        ]
    )
    require(len(wire_3chunk) == 73, f"expected 73, got {len(wire_3chunk)}")
    p_wire_73 = sdir / "wire_73.wire"
    p_wire_73.write_bytes(wire_3chunk)
    res_w73 = r.run_entry_routes("read_framed", ["0", "7", "42", "56", "16", "7", "0"], read_files=[(0, p_wire_73)])
    rep_w73 = decode_framed_report(parse_pepola_value(res_w73["json"]["value"]))
    require(
        rep_w73["status"] == "limit_exceeded" and rep_w73["eof_proven"] is False and rep_w73["err_reason"] == 8 and rep_w73["err_offset"] == 56,
        f"wire 73: {rep_w73}",
    )
    r.record(
        "T2.1_valid_framed_transfer_all_chunks",
        "T2",
        "PASS",
        {"wire_len": len(valid_wire), "exact_wire_cap_ok": True, "wire_cap_overflow_rejected": True, "hex": five.hex()},
    )

    r.set_test_id("T2.2_framed_protocol_rejections")
    bad_frames = [
        ("missing_eof", pack_framed_wire([(1, 7, 42, 0, 3, five[:3]), (1, 7, 42, 3, 2, five[3:])]), "bad_frame", 1),
        ("truncated_header", valid_wire[:10], "bad_frame", 2),
        ("wrong_req_id", pack_framed_wire([(1, 8, 42, 0, 3, five[:3]), (2, 8, 42, 3, 3, b"")]), "bad_frame", 3),
        ("wrong_file_id", pack_framed_wire([(1, 7, 99, 0, 3, five[:3]), (2, 7, 99, 3, 3, b"")]), "bad_frame", 4),
        ("duplicate_chunk", pack_framed_wire([(1, 7, 42, 0, 3, five[:3]), (1, 7, 42, 0, 3, five[:3]), (2, 7, 42, 3, 3, b"")]), "bad_frame", 5),
        ("reordered_gap", pack_framed_wire([(1, 7, 42, 3, 2, five[3:]), (1, 7, 42, 0, 3, five[:3]), (2, 7, 42, 5, 5, b"")]), "bad_frame", 6),
        ("zero_len_chunk", pack_framed_wire([(1, 7, 42, 0, 0, b""), (2, 7, 42, 0, 0, b"")]), "bad_frame", 7),
        ("payload_overflow", pack_framed_wire([(1, 7, 42, 0, 6, five + b"!"), (2, 7, 42, 6, 6, b"")]), "limit_exceeded", 8),
        ("trailing_after_eof", valid_wire + b"\x00", "bad_frame", 9),
        ("eof_len_mismatch", pack_framed_wire([(1, 7, 42, 0, 3, five[:3]), (2, 7, 42, 3, 5, b"")]), "bad_frame", 9),
        ("unknown_kind", pack_framed_wire([(9, 7, 42, 0, 0, b"")]), "bad_frame", 10),
    ]
    bad_summary: dict[str, Any] = {}
    for name, wire, exp_st, exp_reason in bad_frames:
        pw = sdir / f"bad_{name}.wire"
        pw.write_bytes(wire)
        cap = 5 if name == "payload_overflow" else 16
        res = r.run_entry_routes("read_framed", ["0", "7", "42", "512", str(cap), "7", "0"], read_files=[(0, pw)])
        rep = decode_framed_report(parse_pepola_value(res["json"]["value"]))
        require(rep["status"] == exp_st and rep["err_reason"] == exp_reason and rep["eof_proven"] is False, f"{name}: {rep}")
        bad_summary[name] = {"status": rep["status"], "reason": rep["err_reason"]}
    r.record("T2.2_framed_protocol_rejections", "T2", "PASS", bad_summary)

    r.set_test_id("T2.3_same_length_substitution_detected")
    tampered = bytes.fromhex("41 00 E2 82 AD")
    tampered_wire = pack_framed_wire(
        [
            (1, 7, 42, 0, 3, tampered[:3]),
            (1, 7, 42, 3, 2, tampered[3:]),
            (2, 7, 42, 5, 5, b""),
        ]
    )
    p_tamp = sdir / "tampered.wire"
    p_tamp.write_bytes(tampered_wire)
    res_t = r.run_entry_routes("read_framed", ["0", "7", "42", "512", "16", "5", "0"], read_files=[(0, p_tamp)])
    rep_t = decode_framed_report(parse_pepola_value(res_t["json"]["value"]))
    require(rep_t["status"] == "ok" and rep_t["byte_len"] == 5 and rep_t["window"] == tampered and rep_t["window"] != five, f"tampered: {rep_t}")
    r.record(
        "T2.3_same_length_substitution_detected",
        "T2",
        "PASS",
        {"expected_hex": five.hex(), "received_hex": rep_t["window"].hex(), "detected_mismatch": True},
    )


# ---------------------------------------------------------------------------
# Suite T3: Handoff examples, EVERY byte split, reordered effects (Finding 02)
# ---------------------------------------------------------------------------


def suite_t3_handoff_examples_and_splits(r: R2Runner) -> None:
    sdir = r.suite_dir("t3")

    # T3.1: Ex 1 (previous with CRLF & extra spaces) split at EVERY byte boundary 1..len(ex1)
    r.set_test_id("T3.1_handoff_ex1_previous_splits")
    ex1 = b"fn previous(n:u32)->option(u32)!{} = if(eq(n,0), none, some(sub(n,1)))\r\n"
    p_ex1 = sdir / "ex1.pep"
    p_ex1.write_bytes(ex1)
    b_insp = r.logged_run([str(r.compiler), "inspect", str(p_ex1), "--path", "[2]", "--json"], input_files=[p_ex1])
    require(b_insp.exit_code == 0, f"B inspect ex1 failed: {b_insp.stdout_text}")
    bi = b_insp.json_stdout()
    require(bi["source_id"] == "k-72-df0c25e85a96a577", f"ex1 source_id: {bi}")
    require(bi["source_span"] == [55, 69] and bi["span"] == [51, 65], f"ex1 spans: {bi}")
    b_fmt1 = r.logged_run([str(r.compiler), "fmt", str(p_ex1), "--json"], input_files=[p_ex1]).json_stdout()
    fmt1_bytes = b_fmt1["source"].encode("utf-8")

    ex1_loc, ex1_breaks = independent_loc_and_breaks(ex1, 55)
    # Test EVERY split boundary 1..len(ex1) on O2, plus critical splits (0, 1, 19, 71, 72) across all 3 routes!
    critical_ex1 = {1, 19, 71, 72}
    for split_pos in range(1, len(ex1) + 1):
        routes = ("interp", "O0", "O2") if split_pos in critical_ex1 else ("O2",)
        res = r.run_entry_routes(
            "analyze_source",
            ["0", "201", "origin_kind(local)", str(split_pos), "1" if split_pos < len(ex1) else str(len(ex1)), "55", "69"],
            routes=routes,
            read_files=[(0, p_ex1)],
        )
        rep = decode_source_report(parse_pepola_value(res["json"]["value"]))
        require(
            rep["status"] == "ok"
            and rep["file_id"] == 201
            and rep["is_named"] is False
            and rep["eof_proven"] is True
            and rep["raw_len"] == len(ex1) == 72
            and rep["fmt_len"] == len(fmt1_bytes) == 67
            and rep["fmt_map"] == "exact"
            and rep["arrows"] == 1
            and rep["line_breaks"] == ex1_breaks == 1
            and rep["focus_loc"] == ex1_loc == (1, 56)
            and rep["raw_span"] == (55, 69)
            and rep["fmt_span"] == (51, 65)
            and rep["raw_slice"] == ex1[55:69]
            and rep["fmt_slice"] == fmt1_bytes[51:65],
            f"T3.1 split={split_pos}: {rep}",
        )
    r.record(
        "T3.1_handoff_ex1_previous_splits",
        "T3",
        "PASS",
        {"b_source_id": bi["source_id"], "every_byte_splits_tested": len(ex1), "raw_span": [55, 69], "fmt_span": [51, 65]},
    )

    # T3.2: Ex 2 (multibyte € + CRLF before bad(0)) split at EVERY byte boundary 1..len(ex2)
    r.set_test_id("T3.2_handoff_ex2_multibyte_splits")
    ex2 = 'module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'.encode("utf-8")
    p_ex2 = sdir / "ex2.pep"
    p_ex2.write_bytes(ex2)
    b_chk = r.logged_run([str(r.compiler), "check", str(p_ex2), "--json"], input_files=[p_ex2])
    require(b_chk.exit_code == 1, f"B check ex2: {b_chk.stdout_text}")
    bc = b_chk.json_stdout()
    require(bc["code"] == "N001" and bc["line"] == 2 and bc["column"] == 31, f"ex2 B diag: {bc}")
    require(bc["source_span"] == [40, 46] and bc["span"] == [39, 45], f"ex2 B spans: {bc}")
    ex2_loc, ex2_breaks = independent_loc_and_breaks(ex2, 40)
    require(ex2_loc == (2, 31) and ex2_breaks == 2, f"ex2 oracle: {ex2_loc}, {ex2_breaks}")

    critical_ex2 = {1, 9, 20, 35, 36, len(ex2)}
    for split_pos in range(1, len(ex2) + 1):
        routes = ("interp", "O0", "O2") if split_pos in critical_ex2 else ("O2",)
        res = r.run_entry_routes(
            "analyze_source",
            ["0", "202", "origin_kind(local)", str(split_pos), "1" if split_pos < len(ex2) else "64", "40", "46"],
            routes=routes,
            read_files=[(0, p_ex2)],
        )
        rep = decode_source_report(parse_pepola_value(res["json"]["value"]))
        require(
            rep["status"] == "ok"
            and rep["is_named"] is True
            and rep["eof_proven"] is True
            and rep["raw_len"] == 49
            and rep["fmt_len"] == 47
            and rep["fmt_map"] == "exact"
            and rep["line_breaks"] == 2
            and rep["focus_loc"] == (2, 31)
            and rep["raw_span"] == (40, 46)
            and rep["fmt_span"] == (39, 45)
            and rep["raw_slice"] == ex2[40:46]
            and rep["fmt_slice"] == b"bad(0)",
            f"T3.2 split={split_pos}: {rep}",
        )
    r.record(
        "T3.2_handoff_ex2_multibyte_splits",
        "T3",
        "PASS",
        {"b_code": bc["code"], "every_byte_splits_tested": len(ex2), "loc": [2, 31], "raw_span": [40, 46], "fmt_span": [39, 45]},
    )

    # T3.3: Ex 3 whole file [25,27) AND isolated expression [7,9) across EVERY byte split
    r.set_test_id("T3.3_handoff_ex3_whole_and_isolated")
    ex3_file = b"fn main()->u32!{}=add(10,20)\n"
    ex3_expr = b"add(10,20)"
    p_ex3a = sdir / "ex3a.pep"
    p_ex3b = sdir / "ex3b.pep"
    p_ex3a.write_bytes(ex3_file)
    p_ex3b.write_bytes(ex3_expr)
    for split_pos in range(1, len(ex3_file) + 1):
        routes = ("interp", "O0", "O2") if split_pos in (1, 10, len(ex3_file)) else ("O2",)
        rep_a = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "analyze_source",
                    ["0", "203", "origin_kind(local)", str(split_pos), "1", "25", "27"],
                    routes=routes,
                    read_files=[(0, p_ex3a)],
                )["json"]["value"]
            )
        )
        require(
            rep_a["status"] == "ok"
            and rep_a["fmt_map"] == "exact"
            and rep_a["raw_span"] == (25, 27)
            and rep_a["fmt_span"] == (25, 27)
            and rep_a["raw_slice"] == ex3_file[25:27] == b"20"
            and rep_a["fmt_slice"] == b"20",
            f"T3.3 whole split={split_pos}: {rep_a}",
        )
    for split_pos in range(1, len(ex3_expr) + 1):
        routes = ("interp", "O0", "O2") if split_pos in (1, 5, len(ex3_expr)) else ("O2",)
        rep_b = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "analyze_source",
                    ["0", "204", "origin_kind(local)", str(split_pos), "1", "7", "9"],
                    routes=routes,
                    read_files=[(0, p_ex3b)],
                )["json"]["value"]
            )
        )
        require(
            rep_b["status"] == "ok"
            and rep_b["raw_len"] == 10
            and rep_b["fmt_len"] == 10
            and rep_b["fmt_map"] == "exact"
            and rep_b["raw_span"] == (7, 9)
            and rep_b["fmt_span"] == (7, 9)
            and rep_b["raw_slice"] == ex3_expr[7:9] == b"20"
            and rep_b["fmt_slice"] == b"20",
            f"T3.3 iso split={split_pos}: {rep_b}",
        )
    r.record(
        "T3.3_handoff_ex3_whole_and_isolated",
        "T3",
        "PASS",
        {"whole_splits": len(ex3_file), "isolated_splits": len(ex3_expr), "whole_span": [25, 27], "isolated_span": [7, 9]},
    )

    # T3.4: Escapes, arrows, UTF-8, CRLF split at EVERY single byte position
    r.set_test_id("T3.4_escapes_arrows_utf8_split_reads")
    esc_src = 'module m\r\nfn main()->text!{} =  "a\\"b\\\\c\\nd\\re\\tf€"  \r\n'.encode("utf-8")
    p_esc = sdir / "escapes.pep"
    p_esc.write_bytes(esc_src)
    b_fmt_esc = r.logged_run([str(r.compiler), "fmt", str(p_esc), "--json"], input_files=[p_esc])
    require(b_fmt_esc.exit_code == 0 and b_fmt_esc.json_stdout()["ok"] is True, f"B fmt esc: {b_fmt_esc.stdout_text}")
    expected_fmt_esc = b_fmt_esc.json_stdout()["source"].encode("utf-8")
    require(expected_fmt_esc == 'module m\nfn main()->text!{}="a\\"b\\\\c\\nd\\re\\tf€"\n'.encode("utf-8"), f"esc fmt: {expected_fmt_esc!r}")
    q_start = esc_src.index(b'"')
    q_end = esc_src.rindex(b'"') + 1
    bs_positions = {i + 1 for i, b in enumerate(esc_src) if b == ord("\\")}
    critical_esc = bs_positions | {1, 9, 20, len(esc_src)}
    for split_pos in range(1, len(esc_src) + 1):
        routes = ("interp", "O0", "O2") if split_pos in critical_esc else ("O2",)
        rep = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "analyze_source",
                    ["0", "205", "origin_kind(local)", str(split_pos), "1", str(q_start), str(q_end)],
                    routes=routes,
                    read_files=[(0, p_esc)],
                )["json"]["value"]
            )
        )
        require(
            rep["status"] == "ok"
            and rep["fmt_map"] == "exact"
            and rep["fmt_len"] == len(expected_fmt_esc)
            and rep["raw_slice"] == esc_src[q_start:q_end]
            and rep["fmt_slice"] == expected_fmt_esc[rep["fmt_span"][0] : rep["fmt_span"][1]] == esc_src[q_start:q_end],
            f"T3.4 split={split_pos}: {rep}",
        )
    r.record(
        "T3.4_escapes_arrows_utf8_split_reads",
        "T3",
        "PASS",
        {"every_byte_splits_tested": len(esc_src), "fmt_len": len(expected_fmt_esc)},
    )

    # T3.5 (Finding 02 + §C1/§C2): Reordered individual effect spans, unambiguous canonical delimiters, discontiguous reordered commas, invalid selection rejection
    r.set_test_id("T3.5_reordered_effects_and_discontiguous")
    eff_cases: list[tuple[str, bytes, list[tuple[str, int, int, str, tuple[int, int], bytes]]]] = [
        (
            "reordered_2",
            b"module m\nfn main()->u32!{io,alloc}=0\n",
            [
                ("whole", 24, 34, "exact", (24, 34), b"{alloc,io}"),
                ("io", 25, 27, "exact", (31, 33), b"io"),
                ("alloc", 28, 33, "exact", (25, 30), b"alloc"),
                ("discontig_lbrace_io", 24, 27, "discontiguous", (0, 0), b""),
                ("discontig_io_comma", 25, 28, "discontiguous", (0, 0), b""),
                ("discontig_comma_only", 27, 28, "discontiguous", (0, 0), b""),
                ("discontig_comma_alloc", 27, 33, "discontiguous", (0, 0), b""),
            ],
        ),
        (
            "already_sorted",
            b"module m\nfn main()->u32!{alloc,io}=0\n",
            [
                ("whole", 24, 34, "exact", (24, 34), b"{alloc,io}"),
                ("alloc", 25, 30, "exact", (25, 30), b"alloc"),
                ("alloc_comma", 25, 31, "exact", (25, 31), b"alloc,"),
                ("comma_only", 30, 31, "exact", (30, 31), b","),
                ("comma_io", 30, 33, "exact", (30, 33), b",io"),
                ("io", 31, 33, "exact", (31, 33), b"io"),
                ("c_comma_i", 29, 32, "exact", (29, 32), b"c,i"),
            ],
        ),
        (
            "spaced_sorted",
            b"module m\nfn main()->u32!{ alloc , io }=0\n",
            [
                ("whole", 24, 38, "exact", (24, 34), b"{alloc,io}"),
                ("alloc_comma", 26, 33, "exact", (25, 31), b"alloc,"),
                ("comma_only", 32, 33, "exact", (30, 31), b","),
                ("comma_io", 32, 36, "exact", (30, 33), b",io"),
            ],
        ),
        (
            "sorted_3",
            b"module m\nfn main()->u32!{alloc,cancel,io}=0\n",
            [
                ("whole", 24, 41, "exact", (24, 41), b"{alloc,cancel,io}"),
                ("alloc_comma", 25, 31, "exact", (25, 31), b"alloc,"),
                ("comma_cancel_comma", 30, 38, "exact", (30, 38), b",cancel,"),
                ("comma_io", 37, 40, "exact", (37, 40), b",io"),
                ("comma1", 30, 31, "exact", (30, 31), b","),
                ("comma2", 37, 38, "exact", (37, 38), b","),
            ],
        ),
        (
            "spaced_reordered",
            b"module m\nfn main()->u32!{ io , alloc }=0\n",
            [
                ("whole", 24, 38, "exact", (24, 34), b"{alloc,io}"),
                ("io", 26, 28, "exact", (31, 33), b"io"),
                ("alloc", 31, 36, "exact", (25, 30), b"alloc"),
                ("discontig_io_comma", 26, 30, "discontiguous", (0, 0), b""),
                ("discontig_comma", 29, 30, "discontiguous", (0, 0), b""),
                ("discontig_comma_alloc", 29, 36, "discontiguous", (0, 0), b""),
            ],
        ),
        (
            "crlf_reordered",
            b"module m\r\nfn main()->u32!{io,alloc}=0\r\n",
            [
                ("whole", 25, 35, "exact", (24, 34), b"{alloc,io}"),
                ("io", 26, 28, "exact", (31, 33), b"io"),
                ("alloc", 29, 34, "exact", (25, 30), b"alloc"),
            ],
        ),
        (
            "reordered_3",
            b"module m\nfn main()->u32!{io,cancel,alloc}=0\n",
            [
                ("whole", 24, 41, "exact", (24, 41), b"{alloc,cancel,io}"),
                ("io", 25, 27, "exact", (38, 40), b"io"),
                ("cancel", 28, 34, "exact", (31, 37), b"cancel"),
                ("alloc", 35, 40, "exact", (25, 30), b"alloc"),
                ("discontig_io_comma", 25, 28, "discontiguous", (0, 0), b""),
                ("discontig_io_cancel", 25, 34, "discontiguous", (0, 0), b""),
            ],
        ),
    ]
    eff_summary: dict[str, Any] = {}
    for cname, raw_src, selections in eff_cases:
        pf = sdir / f"eff_{cname}.pep"
        pf.write_bytes(raw_src)
        bf = r.logged_run([str(r.compiler), "fmt", str(pf), "--json"], input_files=[pf]).json_stdout()
        require(bf["ok"] is True, f"B fmt {cname}: {bf}")
        b_fmt_bytes = bf["source"].encode("utf-8")
        for sname, s, e, exp_map, exp_fspan, exp_fslice in selections:
            exp_loc, exp_brk = independent_loc_and_breaks(raw_src, s)
            for fc in (1, 9, 26, len(raw_src)):
                routes = ("interp", "O0", "O2") if fc in (1, 26) else ("O2",)
                rep = decode_source_report(
                    parse_pepola_value(
                        r.run_entry_routes(
                            "analyze_source",
                            ["0", "207", "origin_kind(local)", str(fc), "1", str(s), str(e)],
                            routes=routes,
                            read_files=[(0, pf)],
                        )["json"]["value"]
                    )
                )
                require(rep["status"] == "ok" and rep["fmt_len"] == len(b_fmt_bytes), f"{cname}/{sname} fc={fc}: {rep}")
                require(rep["fmt_map"] == exp_map, f"{cname}/{sname} fc={fc} map: {rep}")
                require(rep["raw_span"] == (s, e) and rep["raw_slice"] == raw_src[s:e], f"{cname}/{sname} raw: {rep}")
                require(rep["focus_loc"] == exp_loc and rep["line_breaks"] == exp_brk, f"{cname}/{sname} loc: {rep}")
                require(rep["fmt_span"] == exp_fspan and rep["fmt_slice"] == exp_fslice, f"{cname}/{sname} fmt: {rep}")
                if exp_map == "exact":
                    require(b_fmt_bytes[exp_fspan[0] : exp_fspan[1]] == exp_fslice, f"{cname}/{sname} vs B fmt")
            eff_summary[f"{cname}.{sname}"] = {"map": exp_map, "raw_span": [s, e], "fmt_span": list(exp_fspan)}

    # Declaration keyword used as a value (`fn main(use:u32)->u32!{}=use\n`) + 4-byte emoji '😀€'
    kw_val = b"fn main(use:u32)->u32!{}=use\n"
    p_kw = sdir / "kw_val.pep"
    p_kw.write_bytes(kw_val)
    b_kw_fmt = r.logged_run([str(r.compiler), "fmt", str(p_kw), "--json"], input_files=[p_kw]).json_stdout()
    b_kw_insp = r.logged_run([str(r.compiler), "inspect", str(p_kw), "--path", "[]", "--json"], input_files=[p_kw]).json_stdout()
    require(b_kw_fmt["ok"] is True and b_kw_fmt["source"].encode("utf-8") == kw_val, f"kw fmt: {b_kw_fmt}")
    require(b_kw_insp["span"] == [25, 28] and b_kw_insp["source_span"] == [25, 28], f"kw insp: {b_kw_insp}")
    rep_kw = decode_source_report(
        parse_pepola_value(
            r.run_entry_routes("analyze_source", ["0", "206", "origin_kind(local)", "1", "1", "25", "28"], read_files=[(0, p_kw)])["json"]["value"]
        )
    )
    require(rep_kw["status"] == "ok" and rep_kw["fmt_len"] == 29 and rep_kw["fmt_span"] == (25, 28) and rep_kw["fmt_slice"] == b"use", f"kw rep: {rep_kw}")

    em_src = 'module m\r\n   fn main()->u32!{} =  let(s, "😀€", bad(0))\r\n'.encode("utf-8")
    p_em = sdir / "emoji4.pep"
    p_em.write_bytes(em_src)
    b_em = r.logged_run([str(r.compiler), "check", str(p_em), "--json"], input_files=[p_em]).json_stdout()
    pos_b = em_src.index(b"bad(0)")
    em_loc, em_brk = independent_loc_and_breaks(em_src, pos_b)
    require((b_em["line"], b_em["column"]) == em_loc == (2, 43), f"emoji4 B: {b_em}")
    em_split = em_src.index(b"\xf0\x9f") + 2
    rep_em = decode_source_report(
        parse_pepola_value(
            r.run_entry_routes(
                "analyze_source",
                ["0", "208", "origin_kind(local)", str(em_split), "1", str(pos_b), str(pos_b + 6)],
                read_files=[(0, p_em)],
            )["json"]["value"]
        )
    )
    require(
        rep_em["focus_loc"] == (2, 43)
        and rep_em["line_breaks"] == em_brk == 2
        and list(rep_em["raw_span"]) == b_em["source_span"]
        and list(rep_em["fmt_span"]) == b_em["span"]
        and rep_em["raw_slice"] == b"bad(0)"
        and rep_em["fmt_slice"] == b"bad(0)",
        f"emoji4 rep: {rep_em}",
    )
    eff_summary["kw_fmt_span"] = [25, 28]
    eff_summary["emoji4_loc"] = [2, 43]

    # Duplicate effect {io,io} rejected at duplicate token span [28,30) matching B P001
    dup_eff = b"module m\nfn main()->u32!{io,io}=0\n"
    p_dup_eff = sdir / "eff_duplicate_io.pep"
    p_dup_eff.write_bytes(dup_eff)
    b_dup_eff = r.logged_run([str(r.compiler), "check", str(p_dup_eff), "--json"], input_files=[p_dup_eff]).json_stdout()
    require(b_dup_eff["code"] == "P001", f"B dup eff: {b_dup_eff}")
    rep_dup_eff = decode_source_report(
        parse_pepola_value(
            r.run_entry_routes("analyze_source", ["0", "209", "origin_kind(local)", "1", "1", "25", "27"], read_files=[(0, p_dup_eff)])["json"]["value"]
        )
    )
    require(rep_dup_eff["status"] == "bad_syntax" and rep_dup_eff["raw_span"] == (28, 30) and rep_dup_eff["diag_loc"] == (2, 20), f"P dup eff: {rep_dup_eff}")
    eff_summary["duplicate_effect_rejected"] = True

    # §C2: Invalid selection ranges rejected (out_of_bounds) while empty [0,0), EOF [20,20), and [18,19) stay legitimate!
    sel20 = b"fn main()->u32!{}=1\n"
    p_sel20 = sdir / "sel20.pep"
    p_sel20.write_bytes(sel20)
    for bad_s, bad_e in ((18, 999), (20, 1), (4294967295, 4294967295)):
        rep_oob = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes("analyze_source", ["0", "210", "origin_kind(local)", "1", "1", str(bad_s), str(bad_e)], read_files=[(0, p_sel20)])["json"]["value"]
            )
        )
        require(
            rep_oob["status"] == "out_of_bounds"
            and rep_oob["raw_len"] == 20
            and rep_oob["eof_proven"] is True
            and rep_oob["fmt_map"] == "unmapped"
            and rep_oob["raw_span"] == (0, 0)
            and rep_oob["fmt_span"] == (0, 0)
            and rep_oob["raw_slice"] == b""
            and rep_oob["fmt_slice"] == b"",
            f"sel20 invalid ({bad_s},{bad_e}): {rep_oob}",
        )
    for ok_s, ok_e, exp_map, exp_fspan, exp_rsl, exp_fsl, exp_loc in (
        (0, 0, "unmapped", (0, 0), b"", b"", (1, 1)),
        (20, 20, "unmapped", (0, 0), b"", b"", (2, 1)),
        (18, 19, "exact", (18, 19), b"1", b"1", (1, 19)),
    ):
        rep_ok = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes("analyze_source", ["0", "211", "origin_kind(local)", "1", "1", str(ok_s), str(ok_e)], read_files=[(0, p_sel20)])["json"]["value"]
            )
        )
        require(
            rep_ok["status"] == "ok"
            and rep_ok["fmt_map"] == exp_map
            and rep_ok["raw_span"] == (ok_s, ok_e)
            and rep_ok["fmt_span"] == exp_fspan
            and rep_ok["raw_slice"] == exp_rsl
            and rep_ok["fmt_slice"] == exp_fsl
            and rep_ok["focus_loc"] == exp_loc,
            f"sel20 valid ({ok_s},{ok_e}): {rep_ok}",
        )
    eff_summary["invalid_selections_rejected"] = [[18, 999], [20, 1], [4294967295, 4294967295]]
    eff_summary["valid_selection_controls"] = [[0, 0], [20, 20], [18, 19]]
    r.record("T3.5_reordered_effects_and_discontiguous", "T3", "PASS", eff_summary)


# ---------------------------------------------------------------------------
# Suite T4: LF, CRLF, and bare CR with extra spaces & multibyte before error
# ---------------------------------------------------------------------------


def suite_t4_line_endings(r: R2Runner) -> None:
    sdir = r.suite_dir("t4")
    r.set_test_id("T4.1_lf_crlf_cr_parity_and_distinct_ids")
    fmt_outputs: dict[str, bytes] = {}
    raw_ids: dict[str, str] = {}
    details: dict[str, Any] = {}

    for label, eol in (("lf", b"\n"), ("crlf", b"\r\n"), ("cr", b"\r")):
        valid_src = b"module m" + eol + b'  fn main()->u32!{} =  let(s, "\xe2\x82\xac", add(10, 20))' + eol
        p_val = sdir / f"valid_{label}.pep"
        p_val.write_bytes(valid_src)
        b_f = r.logged_run([str(r.compiler), "fmt", str(p_val), "--json"], input_files=[p_val])
        require(b_f.exit_code == 0, f"T4 fmt {label}: {b_f.stdout_text}")
        fj = b_f.json_stdout()
        fmt_outputs[label] = fj["source"].encode("utf-8")
        raw_ids[label] = fj["source_id"]

        pos20 = valid_src.index(b"20")
        exp_loc, exp_breaks = independent_loc_and_breaks(valid_src, pos20)
        rep_v = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "analyze_source",
                    ["0", "301", "origin_kind(local)", "1", "1", str(pos20), str(pos20 + 2)],
                    read_files=[(0, p_val)],
                )["json"]["value"]
            )
        )
        require(
            rep_v["status"] == "ok"
            and rep_v["line_breaks"] == exp_breaks == 2
            and rep_v["focus_loc"] == exp_loc
            and rep_v["raw_slice"] == b"20"
            and rep_v["fmt_slice"] == b"20"
            and rep_v["fmt_len"] == len(fmt_outputs[label]),
            f"T4 valid {label}: {rep_v}",
        )

        err_src = b"module m" + eol + b'  fn main()->u32!{} = let(s, "\xe2\x82\xac", bad(0))' + eol
        p_err = sdir / f"err_{label}.pep"
        p_err.write_bytes(err_src)
        b_e = r.logged_run([str(r.compiler), "check", str(p_err), "--json"], input_files=[p_err])
        require(b_e.exit_code == 1, f"T4 check {label}: {b_e.stdout_text}")
        ej = b_e.json_stdout()
        pos_bad = err_src.index(b"bad(0)")
        exp_eloc, exp_ebreaks = independent_loc_and_breaks(err_src, pos_bad)
        require((ej["line"], ej["column"]) == exp_eloc and ej["source_span"] == [pos_bad, pos_bad + 6], f"T4 B err {label}: {ej}")

        rep_e = decode_source_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "analyze_source",
                    ["0", "302", "origin_kind(local)", "9", "1", str(pos_bad), str(pos_bad + 6)],
                    read_files=[(0, p_err)],
                )["json"]["value"]
            )
        )
        require(
            rep_e["focus_loc"] == (ej["line"], ej["column"]) == exp_eloc
            and rep_e["line_breaks"] == exp_ebreaks == 2
            and list(rep_e["raw_span"]) == ej["source_span"]
            and list(rep_e["fmt_span"]) == ej["span"]
            and rep_e["raw_slice"] == b"bad(0)"
            and rep_e["fmt_slice"] == b"bad(0)",
            f"T4 err {label}: {rep_e}",
        )

        rep_t = decode_transport_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "read_transport",
                    ["0", "303", "origin_kind(local)", "128", "9", "1", str(pos_bad), str(pos_bad)],
                    read_files=[(0, p_err)],
                )["json"]["value"]
            )
        )
        require(rep_t["line_breaks"] == rep_t["chunk_breaks"] == 2 and rep_t["target_loc"] == exp_eloc, f"T4 transport {label}: {rep_t}")

        details[label] = {
            "raw_id": raw_ids[label],
            "fmt_len": rep_v["fmt_len"],
            "err_loc": list(exp_eloc),
            "raw_span": list(rep_e["raw_span"]),
            "fmt_span": list(rep_e["fmt_span"]),
        }

    require(fmt_outputs["lf"] == fmt_outputs["crlf"] == fmt_outputs["cr"], "canonical bytes differ across EOLs")
    require(len(set(raw_ids.values())) == 3, f"expected 3 distinct source_ids: {raw_ids}")
    r.record("T4.1_lf_crlf_cr_parity_and_distinct_ids", "T4", "PASS", details)


# ---------------------------------------------------------------------------
# Suite T5: Lexical, encoding, overflow, and partial-read diagnostics (Finding 03)
# ---------------------------------------------------------------------------


def suite_t5_boundaries_and_errors(r: R2Runner) -> None:
    sdir = r.suite_dir("t5")
    r.set_test_id("T5.1_lexical_encoding_size_boundaries")
    results: dict[str, Any] = {}

    # 5a. Empty source file (0 bytes)
    p_empty = sdir / "empty.pep"
    p_empty.write_bytes(b"")
    b_emp = r.logged_run([str(r.compiler), "check", str(p_empty), "--json"], input_files=[p_empty])
    be = b_emp.json_stdout()
    require(b_emp.exit_code == 1 and be["code"] == "P001" and be["stage"] == "syntax", f"empty B: {be}")
    rep_emp = decode_source_report(
        parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "401", "origin_kind(local)", "1", "1", "0", "0"], read_files=[(0, p_empty)])["json"]["value"])
    )
    require(
        rep_emp["status"] == "bad_syntax"
        and rep_emp["eof_proven"] is True
        and rep_emp["raw_len"] == 0
        and rep_emp["focus_loc"] == (1, 1)
        and rep_emp["diag_loc"] == (1, 1),
        f"empty P: {rep_emp}",
    )
    results["empty"] = {"b_code": be["code"], "pepola_status": rep_emp["status"]}

    # 5b. 64-byte vs 65-byte identifier
    p_n64 = sdir / "name64.pep"
    p_n65 = sdir / "name65.pep"
    p_n64.write_bytes(f"fn {'a' * 64}()->u32!{{}}=0\n".encode())
    p_n65.write_bytes(f"fn {'a' * 65}()->u32!{{}}=0\n".encode())
    require(r.logged_run([str(r.compiler), "check", str(p_n64), "--json"], input_files=[p_n64]).exit_code == 0, "n64 B failed")
    b_n65 = r.logged_run([str(r.compiler), "check", str(p_n65), "--json"], input_files=[p_n65]).json_stdout()
    require(b_n65["code"] == "L001" and b_n65["source_span"] == [3, 68] and (b_n65["line"], b_n65["column"]) == (1, 4), f"n65 B: {b_n65}")
    rep_n64 = decode_source_report(
        parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "402", "origin_kind(local)", "17", "17", "0", "0"], read_files=[(0, p_n64)])["json"]["value"])
    )
    rep_n65 = decode_source_report(
        parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "403", "origin_kind(local)", "17", "17", "0", "0"], read_files=[(0, p_n65)])["json"]["value"])
    )
    require(rep_n64["status"] == "ok", f"n64 P: {rep_n64}")
    require(
        rep_n65["status"] == "name_too_long"
        and rep_n65["raw_span"] == (3, 68)
        and rep_n65["diag_span"] == (3, 68)
        and rep_n65["focus_loc"] == (1, 4)
        and rep_n65["diag_loc"] == (1, 4),
        f"n65 P: {rep_n65}",
    )
    results["name_64_vs_65"] = {"n64": "ok", "n65_b": b_n65["code"], "n65_span": [3, 68]}

    # 5c. 255-byte vs 256-byte decoded text
    p_t255 = sdir / "text255.pep"
    p_t256 = sdir / "text256.pep"
    p_t255.write_bytes(b'module m\nfn main()->text!{}="' + ("€" * 85).encode("utf-8") + b'"\n')
    p_t256.write_bytes(b'module m\nfn main()->text!{}="' + ("€" * 85).encode("utf-8") + b'\\n"\n')
    require(r.logged_run([str(r.compiler), "check", str(p_t255), "--json"], input_files=[p_t255]).exit_code == 0, "t255 B failed")
    b_t256 = r.logged_run([str(r.compiler), "check", str(p_t256), "--json"], input_files=[p_t256]).json_stdout()
    require(b_t256["code"] == "T001" and b_t256["source_span"] == [28, 287] and (b_t256["line"], b_t256["column"]) == (2, 20), f"t256 B: {b_t256}")
    rep_t255 = decode_source_report(
        parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "404", "origin_kind(local)", "29", "13", "0", "0"], read_files=[(0, p_t255)])["json"]["value"])
    )
    rep_t256 = decode_source_report(
        parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "405", "origin_kind(local)", "29", "13", "0", "0"], read_files=[(0, p_t256)])["json"]["value"])
    )
    require(rep_t255["status"] == "ok", f"t255 P: {rep_t255}")
    require(
        rep_t256["status"] == "text_too_long"
        and rep_t256["raw_span"] == (28, 287)
        and rep_t256["diag_span"] == (28, 287)
        and rep_t256["focus_loc"] == (2, 20)
        and rep_t256["diag_loc"] == (2, 20),
        f"t256 P: {rep_t256}",
    )
    results["text_255_vs_256"] = {"t255": "ok", "t256_b": b_t256["code"], "t256_loc": [2, 20]}

    # 5d. 65,535-byte valid, 65,535-byte fmt-overflow, and 65,536-byte raw overflow with BOTH ' ' and 'Z' (Finding 03!)
    base = b"module m\nfn main()->u32!{}=0\n"
    f65535_ok = b"module m\n" + b" " * (65535 - len(base)) + b"fn main()->u32!{}=0\n"
    p_65535 = sdir / "size_65535_ok.pep"
    p_65536_sp = sdir / "size_65536_space.pep"
    p_65536_z = sdir / "size_65536_Z.pep"
    p_65535.write_bytes(f65535_ok)
    p_65536_sp.write_bytes(f65535_ok + b" ")
    p_65536_z.write_bytes(f65535_ok + b"Z")

    parts = [b"module m\n"]
    idx = 0
    while True:
        cand = f"fn f{idx:04d}()->u32!{{}}=0\n".encode()
        if sum(len(p) for p in parts) + len(cand) + 30 > 65535:
            break
        parts.append(cand)
        idx += 1
    rem = 65535 - sum(len(p) for p in parts)
    parts.append(f"fn {'z' * (rem - 15)}()->u32!{{}}=0".encode())
    f65535_fmt = b"".join(parts)
    require(len(f65535_fmt) == 65535, f"expected 65535, got {len(f65535_fmt)}")
    p_fmt_over = sdir / "size_65535_fmtover.pep"
    p_fmt_over.write_bytes(f65535_fmt)

    require(r.logged_run([str(r.compiler), "check", str(p_65535), "--json"], input_files=[p_65535]).exit_code == 0, "65535 B failed")
    b_fo = r.logged_run([str(r.compiler), "check", str(p_fmt_over), "--json"], input_files=[p_fmt_over]).json_stdout()
    require(b_fo["code"] == "L001" and "canonical module exceeds 65535" in b_fo["message"], f"fmt over B: {b_fo}")

    res_65535 = r.run_entry_routes("analyze_source", ["0", "406", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, p_65535)], fuel=50_000_000)
    rep_65535 = decode_source_report(parse_pepola_value(res_65535["json"]["value"]))
    require(
        rep_65535["status"] == "ok" and rep_65535["raw_len"] == 65535 and rep_65535["fmt_len"] == 29 and rep_65535["fmt_over_limit"] is False,
        f"65535 P: {rep_65535}",
    )

    res_fo = r.run_entry_routes("analyze_source", ["0", "407", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, p_fmt_over)], fuel=50_000_000)
    rep_fo = decode_source_report(parse_pepola_value(res_fo["json"]["value"]))
    require(rep_fo["raw_len"] == 65535 and rep_fo["fmt_len"] == 65536 and rep_fo["fmt_over_limit"] is True, f"fmt over P: {rep_fo}")

    ov_steps: dict[str, int] = {}
    for ov_label, ov_path, exp_byte in (("space", p_65536_sp, b" "), ("Z", p_65536_z, b"Z")):
        b_ov = r.logged_run([str(r.compiler), "check", str(ov_path), "--json"], input_files=[ov_path]).json_stdout()
        require(
            b_ov["code"] == "L001" and b_ov["source_span"] == [65535, 65536] and (b_ov["line"], b_ov["column"]) == (3, 1),
            f"65536 {ov_label} B: {b_ov}",
        )
        res_ov = r.run_entry_routes("analyze_source", ["0", "408", "origin_kind(local)", "4096", "4096", "0", "0"], read_files=[(0, ov_path)], fuel=50_000_000)
        rep_ov = decode_source_report(parse_pepola_value(res_ov["json"]["value"]))
        require(
            rep_ov["status"] == "limit_exceeded"
            and rep_ov["eof_proven"] is False
            and rep_ov["err_offset"] == 65535
            and rep_ov["err_end"] == 65536
            and rep_ov["raw_span"] == (65535, 65536)
            and rep_ov["diag_span"] == (65535, 65536)
            and rep_ov["focus_loc"] == (3, 1)
            and rep_ov["diag_loc"] == (3, 1)
            and rep_ov["raw_slice"] == exp_byte
            and rep_ov["fmt_map"] == "unmapped",
            f"65536 {ov_label} P: {rep_ov}",
        )
        ov_steps[ov_label] = res_ov["json"]["steps"]
    results["size_65535_vs_65536"] = {
        "ok_steps": res_65535["json"]["steps"],
        "fmt_over_steps": res_fo["json"]["steps"],
        "raw_over_space_steps": ov_steps["space"],
        "raw_over_Z_steps": ov_steps["Z"],
    }

    # 5e. Malformed UTF-8, incomplete escape, bad escape, control, unterminated string —
    #     compare BOTH raw_span/focus_loc (first invalid byte) AND diag_span/diag_loc against B! (Finding 03)
    prefix = b'module m\nfn main()->text!{}="'
    bad_cases = [
        ("utf8_overlong", prefix + b"\xc0\x80\"\n", "bad_utf8", len(prefix), (len(prefix) - 1, len(prefix) + 3)),
        ("utf8_surrogate", prefix + b"\xed\xa0\x80\"\n", "bad_utf8", len(prefix) + 1, (len(prefix) - 1, len(prefix) + 4)),
        ("utf8_above_max", prefix + b"\xf4\x90\x80\x80\"\n", "bad_utf8", len(prefix) + 1, (len(prefix) - 1, len(prefix) + 5)),
        ("utf8_ff", prefix + b"\xff\"\n", "bad_utf8", len(prefix), (len(prefix) - 1, len(prefix) + 2)),
        ("utf8_stray_cont", prefix + b"\x80\"\n", "bad_utf8", len(prefix), (len(prefix) - 1, len(prefix) + 2)),
        ("utf8_truncated_before_quote", prefix + b"\xe2\x82\"\n", "bad_utf8", len(prefix) + 2, (len(prefix) - 1, len(prefix) + 3)),
        ("utf8_and_bad_escape_precedence", prefix + b"\xff\\x\"\n", "bad_escape", len(prefix) + 1, (len(prefix) + 1, len(prefix) + 2)),
        ("utf8_unterminated_precedence", prefix + b"\xff", "unterminated_string", len(prefix) - 1, (len(prefix) - 1, len(prefix))),
        ("utf8_outside_string", b"module m\n\xff\n", "bad_utf8", 9, (9, 10)),
        ("incomplete_escape_eof", prefix + b"abc\\", "bad_escape", len(prefix) + 3, (len(prefix) + 3, len(prefix) + 4)),
        ("unknown_escape_x", prefix + b"abc\\x\"\n", "bad_escape", len(prefix) + 3, (len(prefix) + 3, len(prefix) + 4)),
        ("control_nul_in_str", prefix + b"a\x00b\"\n", "bad_control", len(prefix) + 1, (len(prefix) + 1, len(prefix) + 2)),
        ("control_lf_in_str", prefix + b"a\nb\"\n", "bad_control", len(prefix) + 1, (len(prefix) + 1, len(prefix) + 2)),
        ("unterminated_string", prefix + b"hello", "unterminated_string", len(prefix) - 1, (len(prefix) - 1, len(prefix))),
    ]
    bad_res: dict[str, Any] = {}
    for name, content, exp_st, exp_off, exp_diag_span in bad_cases:
        pf = sdir / f"mal_{name}.pep"
        pf.write_bytes(content)
        bc = r.logged_run([str(r.compiler), "check", str(pf), "--json"], input_files=[pf])
        require(bc.exit_code == 1, f"{name} B exit: {bc.stdout_text}")
        bj = bc.json_stdout()
        require(bj["code"] == "P001" and bj["stage"] == "syntax", f"{name} B code/stage: {bj}")
        require(tuple(bj["source_span"]) == exp_diag_span, f"{name} B span {bj['source_span']} != {exp_diag_span}")
        exp_focus_loc, _ = independent_loc_and_breaks(content, exp_off)
        exp_diag_loc, _ = independent_loc_and_breaks(content, exp_diag_span[0])
        require((bj["line"], bj["column"]) == exp_diag_loc, f"{name} B loc ({bj['line']},{bj['column']}) != {exp_diag_loc}")

        split_pts = (min(len(content), exp_off + 1), 1)
        for fc in split_pts:
            rep = decode_source_report(
                parse_pepola_value(
                    r.run_entry_routes(
                        "analyze_source",
                        ["0", "409", "origin_kind(local)", str(fc), "1", "0", "0"],
                        read_files=[(0, pf)],
                    )["json"]["value"]
                )
            )
            require(
                rep["status"] == exp_st
                and rep["err_offset"] == exp_off
                and rep["raw_span"] == (exp_off, rep["err_end"])
                and rep["focus_loc"] == exp_focus_loc
                and rep["diag_span"] == exp_diag_span
                and rep["diag_loc"] == exp_diag_loc == (bj["line"], bj["column"])
                and rep["raw_slice"] == content[exp_off : rep["err_end"]],
                f"{name} fc={fc}: {rep} vs B={bj}",
            )
        bad_res[name] = {
            "b_code": bj["code"],
            "b_stage": bj["stage"],
            "pepola_status": exp_st,
            "first_byte_span": [exp_off, exp_off + 1],
            "first_byte_loc": list(exp_focus_loc),
            "diag_span": list(exp_diag_span),
            "diag_loc": list(exp_diag_loc),
        }
    results["malformed_cases"] = bad_res

    # 5f. Partial-read I/O failure location (Finding 03!): hex 610a626364 read_error_after=3 -> a\nb -> failure point (2,2)!
    p_pr = sdir / "partial_read_after3.fix"
    p_pr.write_text("slot=0\nbytes_hex=610a626364\nread_error=read_failed\nread_error_after=3\n", encoding="utf-8")
    for fc, nc in ((1, 1), (3, 3), (20, 20)):
        res_pr = r.run_entry_routes(
            "analyze_source",
            ["0", "410", "origin_kind(local)", str(fc), str(nc), "2", "3"],
            io_fixture=p_pr,
        )
        rep_pr = decode_source_report(parse_pepola_value(res_pr["json"]["value"]))
        require(
            rep_pr["status"] == "io_err"
            and rep_pr["eof_proven"] is False
            and rep_pr["raw_len"] == 3
            and rep_pr["err_offset"] == 3
            and rep_pr["focus_loc"] == (2, 2)
            and rep_pr["diag_loc"] == (2, 2)
            and rep_pr["diag_span"] == (3, 3)
            and rep_pr["raw_span"] == (0, 3)
            and rep_pr["raw_slice"] == b"a\nb"
            and rep_pr["fmt_map"] == "unmapped"
            and rep_pr["io_fail"][0] == "some",
            f"partial read ({fc},{nc}): {rep_pr}",
        )
    results["partial_read_after_3"] = {"status": "io_err", "failure_loc": [2, 2], "prefix_hex": "610a62", "eof_proven": False}

    # 5g (§D): Competing diagnostics precedence matching B (scanner > parser > type-checker)
    competing_cases = [
        ("text256_then_at", b'module m\nfn main()->text!{}="' + b"a" * 256 + b'"\n@', "P001", "syntax", "bad_syntax", (287, 288), (3, 1), b"@"),
        ("text256_then_ff", b'module m\nfn main()->text!{}="' + b"a" * 256 + b'"\n\xff', "P001", "syntax", "bad_utf8", (287, 288), (3, 1), b"\xff"),
        ("text256_alone", b'module m\nfn main()->text!{}="' + b"a" * 256 + b'"\n', "T001", "types", "text_too_long", (28, 286), (2, 20), b'"' + b"a" * 63),
        ("dup_eff_then_at", b"module m\nfn main()->u32!{io,io}=0\n@", "P001", "syntax", "bad_syntax", (34, 35), (3, 1), b"@"),
        ("text256_then_dup_eff", b'module m\nfn main()->text!{}="' + b"a" * 256 + b'"\nfn f()->u32!{io,io}=0\n', "P001", "syntax", "bad_syntax", (303, 305), (3, 17), b"io"),
        ("name65_then_at", b"fn " + b"a" * 65 + b"()->u32!{}=0\n@", "L001", "syntax", "name_too_long", (3, 68), (1, 4), b"a" * 64),
    ]
    comp_res: dict[str, Any] = {}
    for nm, data, b_code, b_stage, p_status, exp_span, exp_loc, exp_slice in competing_cases:
        pf = sdir / f"comp_{nm}.pep"
        pf.write_bytes(data)
        bc = r.logged_run([str(r.compiler), "check", str(pf), "--json"], input_files=[pf])
        require(bc.exit_code != 0, f"comp {nm} B exit: {bc.stdout_text}")
        bj = bc.json_stdout()
        require(
            bj["code"] == b_code and bj["stage"] == b_stage and tuple(bj["source_span"]) == exp_span and (bj["line"], bj["column"]) == exp_loc,
            f"comp {nm} B mismatch: {bj}",
        )
        for fc in (1, 4096):
            rep_c = decode_source_report(
                parse_pepola_value(
                    r.run_entry_routes("analyze_source", ["0", "411", "origin_kind(local)", str(fc), str(fc), "0", "0"], read_files=[(0, pf)])["json"]["value"]
                )
            )
            require(
                rep_c["status"] == p_status
                and rep_c["raw_span"] == exp_span
                and rep_c["diag_span"] == exp_span
                and rep_c["focus_loc"] == exp_loc
                and rep_c["diag_loc"] == exp_loc
                and rep_c["raw_slice"] == exp_slice,
                f"comp {nm} fc={fc}: {rep_c}",
            )
        comp_res[nm] = {"b_code": b_code, "b_stage": b_stage, "pepola_status": p_status, "span": list(exp_span), "loc": list(exp_loc)}
    results["competing_diagnostics"] = comp_res
    r.record("T5.1_lexical_encoding_size_boundaries", "T5", "PASS", results)


# ---------------------------------------------------------------------------
# Suite T6: Package boundaries, dep_count validation, shared/embedded, & one-read edit recheck
# ---------------------------------------------------------------------------


def _make_padded_dep(name: str, fn_name: str, target_len: int) -> bytes:
    head = f"module {name}\n".encode()
    tail = f"fn {fn_name}()->u32!{{}}=1\n".encode()
    pad = target_len - len(head) - len(tail)
    require(pad >= 0, f"negative pad for {name}")
    out = head + b" " * pad + tail
    require(len(out) == target_len, f"len mismatch {len(out)} != {target_len}")
    return out


def suite_t6_package_boundaries(r: R2Runner) -> None:
    sdir = r.suite_dir("t6")

    # --- T6.1: 262,144 preserved raw vs 262,143 trimmed vs 262,144 formatted, dep_count 0/7/8, missing slot, shared, embedded ---
    r.set_test_id("T6.1_package_262144_deps_shared_embedded")
    entry_raw = b"module main\nuse d1\nuse d2\nuse d3\nuse d4\nfn main()->u32!{}=add(add(f1(),f2()),add(f3(),f4()))"
    require(not entry_raw.endswith(b"\n"), "entry_raw must omit trailing newline")
    rem = 262144 - len(entry_raw)
    q, r_mod = divmod(rem, 4)
    dep_sizes = [q, q, q, q + r_mod]
    require(len(entry_raw) + sum(dep_sizes) == 262144, "sum != 262144")

    # Keep THREE SEPARATE preserved package directories (Finding 10!)
    pkg_262144 = sdir / "pkg_262144_raw"
    pkg_262143 = sdir / "pkg_262143_trimmed"
    pkg_formatted = sdir / "pkg_262144_formatted"
    for d in (pkg_262144, pkg_262143, pkg_formatted):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Exact 262,144 raw bytes -> B check passes, B fmt fails L001, PePoLa raw_ok=true fmt_ok=false
    (pkg_262144 / "main.pep").write_bytes(entry_raw)
    deps_262144 = []
    for i, sz in enumerate(dep_sizes, 1):
        dp = pkg_262144 / f"d{i}.pep"
        dp.write_bytes(_make_padded_dep(f"d{i}", f"f{i}", sz))
        deps_262144.append(dp)
    b_chk = r.logged_run([str(r.compiler), "check", str(pkg_262144), "--json"], input_files=[pkg_262144 / "main.pep"] + deps_262144)
    require(b_chk.exit_code == 0 and b_chk.json_stdout()["ok"] is True, f"262144 B check: {b_chk.stdout_text}")
    b_fmt = r.logged_run([str(r.compiler), "fmt", str(pkg_262144 / "main.pep"), "--json"], input_files=[pkg_262144 / "main.pep"])
    require(b_fmt.exit_code == 4 and b_fmt.json_stdout()["code"] == "L001", f"262144 B fmt: {b_fmt.stdout_text}")

    rfiles_262144 = [(0, pkg_262144 / "main.pep")] + [(i, deps_262144[i - 1]) for i in range(1, 5)]
    res_p1 = r.run_entry_routes(
        "check_package",
        [
            "0",
            "origin_kind(local)",
            "4",
            "list(1,2,3,4,0,0,0)",
            "list(11,12,13,14,0,0,0)",
            "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            "8192",
        ],
        read_files=rfiles_262144,
        fuel=100_000_000,
    )
    rep_p1 = decode_package_report(parse_pepola_value(res_p1["json"]["value"]))
    require(
        rep_p1["status"] == "ok" and rep_p1["raw_total"] == 262144 and rep_p1["fmt_total"] == 262145 and rep_p1["raw_ok"] is True and rep_p1["fmt_ok"] is False and rep_p1["unique_deps"] == 4,
        f"262144 P: {rep_p1}",
    )

    # 2. Separate 262,143-byte trimmed package -> B fmt passes, PePoLa raw_ok=true fmt_ok=true
    (pkg_262143 / "main.pep").write_bytes(entry_raw)
    deps_262143 = []
    for i, sz in enumerate(dep_sizes, 1):
        dp = pkg_262143 / f"d{i}.pep"
        dp.write_bytes(_make_padded_dep(f"d{i}", f"f{i}", sz - (1 if i == 4 else 0)))
        deps_262143.append(dp)
    b_fmt2 = r.logged_run([str(r.compiler), "fmt", str(pkg_262143 / "main.pep"), "--json"], input_files=[pkg_262143 / "main.pep"])
    require(b_fmt2.exit_code == 0 and b_fmt2.json_stdout()["ok"] is True, f"262143 B fmt: {b_fmt2.stdout_text}")

    rfiles_262143 = [(0, pkg_262143 / "main.pep")] + [(i, deps_262143[i - 1]) for i in range(1, 5)]
    res_p2 = r.run_entry_routes(
        "check_package",
        [
            "0",
            "origin_kind(local)",
            "4",
            "list(1,2,3,4,0,0,0)",
            "list(11,12,13,14,0,0,0)",
            "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            "8192",
        ],
        read_files=rfiles_262143,
        fuel=100_000_000,
    )
    rep_p2 = decode_package_report(parse_pepola_value(res_p2["json"]["value"]))
    require(rep_p2["raw_total"] == 262143 and rep_p2["fmt_total"] == 262144 and rep_p2["raw_ok"] is True and rep_p2["fmt_ok"] is True, f"262143 P: {rep_p2}")

    # 3. Separate formatted 262,144-byte package -> B re-check passes
    (pkg_formatted / "main.pep").write_bytes(b_fmt2.json_stdout()["source"].encode("utf-8"))
    for i, dp in enumerate(deps_262143, 1):
        shutil.copyfile(dp, pkg_formatted / f"d{i}.pep")
    b_rechk = r.logged_run([str(r.compiler), "check", str(pkg_formatted), "--json"], input_files=[pkg_formatted / "main.pep"])
    require(b_rechk.exit_code == 0 and b_rechk.json_stdout()["ok"] is True, f"formatted reread B check: {b_rechk.stdout_text}")

    # 4. Dependency count validation (Finding 04!): dep_count=0, dep_count=7 (last slot 7, 225 B), dep_count=8 REJECTED, missing slot io_err
    d7_dir = sdir / "deps7"
    d7_dir.mkdir(exist_ok=True)
    p_d7_main = d7_dir / "main.pep"
    p_d7_main.write_bytes(b"module m\nfn main()->u32!{}=0\n")
    d7_files: list[tuple[int, Path]] = [(0, p_d7_main)]
    for k in range(1, 8):
        dk = d7_dir / f"dep{k}.pep"
        dk.write_bytes(f"module d{k}\nfn f{k}()->u32!{{}}=1\n".encode())
        d7_files.append((k, dk))
    expected_d7_total = sum(p.stat().st_size for _, p in d7_files)
    require(expected_d7_total == 225, f"expected 225 B, got {expected_d7_total}")

    rep_d0 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "0",
                    "list(1,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=[(0, p_d7_main)],
            )["json"]["value"]
        )
    )
    require(rep_d0["status"] == "ok" and rep_d0["unique_deps"] == 0 and rep_d0["raw_total"] == p_d7_main.stat().st_size, f"deps0: {rep_d0}")

    rep_d7 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "7",
                    "list(1,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=d7_files,
            )["json"]["value"]
        )
    )
    require(
        rep_d7["status"] == "ok" and rep_d7["unique_deps"] == 7 and rep_d7["raw_total"] == 225 and rep_d7["raw_ok"] is True and rep_d7["fmt_ok"] is True,
        f"deps7: {rep_d7}",
    )

    # dep_count=8 MUST fail explicitly with limit_exceeded (ZERO file opens!)
    rep_d8 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "8",
                    "list(1,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=d7_files,
                require_trace_events=False,
            )["json"]["value"]
        )
    )
    require(
        rep_d8["status"] == "limit_exceeded"
        and rep_d8["raw_ok"] is False
        and rep_d8["fmt_ok"] is False
        and rep_d8["unique_deps"] == 0
        and rep_d8["failed_slot"] == 8,
        f"deps8 must be rejected: {rep_d8}",
    )

    # Missing slot binding (slot 7 unbound) -> io_err on failed_slot=7
    rep_dmiss = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "7",
                    "list(1,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=d7_files[:-1],
            )["json"]["value"]
        )
    )
    require(rep_dmiss["status"] == "io_err" and rep_dmiss["raw_ok"] is False and rep_dmiss["failed_slot"] == 7, f"missing slot 7: {rep_dmiss}")

    # 5. Shared dependency deduplication + embedded stdlib/math.pep
    sh_dir = sdir / "shared_embedded"
    sh_dir.mkdir(exist_ok=True)
    (sh_dir / "main.pep").write_text("module main\nuse a\nuse b\nuse math\nfn main()->u32!{}=add(fa(),fb())\n", encoding="utf-8")
    (sh_dir / "a.pep").write_text("module a\nuse shared\nfn fa()->u32!{}=s()\n", encoding="utf-8")
    (sh_dir / "b.pep").write_text("module b\nuse shared\nfn fb()->u32!{}=s()\n", encoding="utf-8")
    (sh_dir / "shared.pep").write_text("module shared\nfn s()->u32!{}=7\n", encoding="utf-8")
    b_sh = r.logged_run([str(r.compiler), "check", str(sh_dir), "--json"], input_files=[sh_dir / "main.pep"])
    require(b_sh.exit_code == 0, f"shared B: {b_sh.stdout_text}")
    b_sh_j = b_sh.json_stdout()
    mod_map = {m["module"]: m for m in b_sh_j["modules"]}
    require(mod_map["math"]["embedded"] is True and set(mod_map.keys()) == {"main", "a", "b", "shared", "math"}, f"shared mods: {mod_map}")

    real_math_pep = ROOT / "stdlib" / "math.pep"
    require(real_math_pep.stat().st_size == mod_map["math"]["bytes"], "stdlib/math.pep size mismatch")
    rep_sh = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "5",
                    "list(1,2,3,3,4,0,0)",
                    "list(11,22,33,33,44,0,0)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(embedded),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=[
                    (0, sh_dir / "main.pep"),
                    (1, sh_dir / "a.pep"),
                    (2, sh_dir / "b.pep"),
                    (3, sh_dir / "shared.pep"),
                    (4, real_math_pep),
                ],
                fuel=10_000_000,
            )["json"]["value"]
        )
    )
    expected_total = sum(m["bytes"] for m in b_sh_j["modules"])
    require(rep_sh["unique_deps"] == 4 and rep_sh["embedded_deps"] == 1 and rep_sh["raw_total"] == expected_total, f"shared P: {rep_sh}")

    # 6 (§B1): Single-use stdin slot alias rejected BEFORE opening ANY file (0 trace events!)
    all_local_7 = "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))"
    p_stdin_m = sdir / "stdin_main.pep"
    p_stdin_m.write_bytes(b"module main\nfn main()->u32!{}=1\n")
    res_stdin_alias = r.run_entry_routes(
        "check_package",
        ["0", "origin_kind(stdin)", "1", "list(0,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "64"],
        read_files=[(0, p_stdin_m)],
        require_trace_events=False,
    )
    rep_stdin_alias = decode_package_report(parse_pepola_value(res_stdin_alias["json"]["value"]))
    require(
        rep_stdin_alias["status"] == "bad_identity"
        and rep_stdin_alias["raw_ok"] is False
        and rep_stdin_alias["fmt_ok"] is False
        and rep_stdin_alias["failed_slot"] == 0
        and res_stdin_alias["trace"]["event_count"] == 0,
        f"B1 stdin alias: {rep_stdin_alias}, trace={res_stdin_alias['trace']}",
    )

    # 6b (§B1 valid control): Legitimate stdin entry with distinct slots + shared dep + embedded math.pep!
    res_stdin_ok = r.run_entry_routes(
        "check_package",
        [
            "0",
            "origin_kind(stdin)",
            "5",
            "list(1,2,3,3,4,0,0)",
            "list(11,22,33,33,44,0,0)",
            "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(embedded),origin_kind(local),origin_kind(local))",
            "64",
        ],
        read_files=[
            (0, sh_dir / "main.pep"),
            (1, sh_dir / "a.pep"),
            (2, sh_dir / "b.pep"),
            (3, sh_dir / "shared.pep"),
            (4, real_math_pep),
        ],
        fuel=10_000_000,
    )
    rep_stdin_ok = decode_package_report(parse_pepola_value(res_stdin_ok["json"]["value"]))
    require(
        rep_stdin_ok["status"] == "ok"
        and rep_stdin_ok["raw_ok"] is True
        and rep_stdin_ok["fmt_ok"] is True
        and rep_stdin_ok["unique_deps"] == 4
        and rep_stdin_ok["embedded_deps"] == 1
        and rep_stdin_ok["raw_total"] == expected_total
        and res_stdin_ok["trace"]["file_opens_by_slot"] == {"0": 1, "1": 1, "2": 1, "3": 1, "4": 1},
        f"B1 legitimate stdin pkg: {rep_stdin_ok}, trace={res_stdin_ok['trace']}",
    )

    # 7 (§B2): Contradictory bindings rejected BEFORE opening ANY file (0 trace events!)
    for bname, bslots, bids, borigs, exp_fslot in (
        ("same_slot_diff_id", "list(1,1,3,4,5,6,7)", "list(10,20,3,4,5,6,7)", all_local_7, 1),
        ("same_id_diff_slot", "list(1,2,3,4,5,6,7)", "list(10,10,3,4,5,6,7)", all_local_7, 2),
        (
            "same_id_diff_origin",
            "list(1,1,3,4,5,6,7)",
            "list(10,10,3,4,5,6,7)",
            "list(origin_kind(local),origin_kind(embedded),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            1,
        ),
        (
            "dep_claims_stdin",
            "list(1,2,3,4,5,6,7)",
            "list(10,20,3,4,5,6,7)",
            "list(origin_kind(stdin),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            1,
        ),
        ("dep_id_zero_conflicts_entry", "list(1,2,3,4,5,6,7)", "list(0,20,3,4,5,6,7)", all_local_7, 1),
    ):
        res_badb = r.run_entry_routes(
            "check_package",
            ["0", "origin_kind(local)", "2", bslots, bids, borigs, "64"],
            read_files=[(0, p_stdin_m), (1, d7_files[1][1]), (2, d7_files[2][1])],
            require_trace_events=False,
        )
        rep_badb = decode_package_report(parse_pepola_value(res_badb["json"]["value"]))
        require(
            rep_badb["status"] == "bad_identity"
            and rep_badb["raw_ok"] is False
            and rep_badb["fmt_ok"] is False
            and rep_badb["failed_slot"] == exp_fslot
            and res_badb["trace"]["event_count"] == 0,
            f"B2 {bname}: {rep_badb}",
        )

    # 8 (§B3): Per-module canonical eligibility (imported size_65535_fmtover vs size_65535_ok) + 262,145-byte raw package admissibility!
    b3_ok_dir = sdir / "b3_import_ok"
    b3_over_dir = sdir / "b3_import_fmtover"
    b3_ok_dir.mkdir(exist_ok=True)
    b3_over_dir.mkdir(exist_ok=True)
    app_src = b"module main\nuse m\nfn app()->u32!{}=0\n"
    base_m = b"module m\nfn main()->u32!{}=0\n"
    m_65535_ok = b"module m\n" + b" " * (65535 - len(base_m)) + b"fn main()->u32!{}=0\n"
    fo_parts = [b"module m\n"]
    fo_idx = 0
    while True:
        cand_fn = f"fn f{fo_idx:04d}()->u32!{{}}=0\n".encode()
        if sum(len(x) for x in fo_parts) + len(cand_fn) + 30 > 65535:
            break
        fo_parts.append(cand_fn)
        fo_idx += 1
    fo_rem = 65535 - sum(len(x) for x in fo_parts)
    fo_parts.append(f"fn {'z' * (fo_rem - 15)}()->u32!{{}}=0".encode())
    m_65535_fmtover = b"".join(fo_parts)
    require(len(m_65535_ok) == 65535 and len(m_65535_fmtover) == 65535, "b3 dep sizes")

    (b3_ok_dir / "main.pep").write_bytes(app_src)
    (b3_ok_dir / "m.pep").write_bytes(m_65535_ok)
    (b3_over_dir / "main.pep").write_bytes(app_src)
    (b3_over_dir / "m.pep").write_bytes(m_65535_fmtover)

    require(r.logged_run([str(r.compiler), "check", str(b3_ok_dir), "--json"], input_files=[b3_ok_dir / "main.pep", b3_ok_dir / "m.pep"]).exit_code == 0, "B3 ok check")
    require(r.logged_run([str(r.compiler), "fmt", str(b3_ok_dir / "main.pep"), "--json"], input_files=[b3_ok_dir / "main.pep", b3_ok_dir / "m.pep"]).exit_code == 0, "B3 ok fmt")
    b3_ov_chk = r.logged_run([str(r.compiler), "check", str(b3_over_dir), "--json"], input_files=[b3_over_dir / "main.pep", b3_over_dir / "m.pep"])
    b3_ov_fmt = r.logged_run([str(r.compiler), "fmt", str(b3_over_dir / "main.pep"), "--json"], input_files=[b3_over_dir / "main.pep", b3_over_dir / "m.pep"])
    require(b3_ov_chk.exit_code == 4 and b3_ov_chk.json_stdout()["code"] == "L001", f"B3 over check: {b3_ov_chk.stdout_text}")
    require(b3_ov_fmt.exit_code == 4 and b3_ov_fmt.json_stdout()["code"] == "L001", f"B3 over fmt: {b3_ov_fmt.stdout_text}")

    rep_b3_ok = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                ["0", "origin_kind(local)", "1", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"],
                read_files=[(0, b3_ok_dir / "main.pep"), (1, b3_ok_dir / "m.pep")],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(rep_b3_ok["status"] == "ok" and rep_b3_ok["raw_total"] == 65572 and rep_b3_ok["fmt_total"] == 65572 and rep_b3_ok["raw_ok"] is True and rep_b3_ok["fmt_ok"] is True, f"B3 ok P: {rep_b3_ok}")

    rep_b3_over = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                ["0", "origin_kind(local)", "1", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"],
                read_files=[(0, b3_over_dir / "main.pep"), (1, b3_over_dir / "m.pep")],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(rep_b3_over["status"] == "limit_exceeded" and rep_b3_over["raw_ok"] is False and rep_b3_over["fmt_ok"] is False and rep_b3_over["failed_slot"] == 1, f"B3 over P: {rep_b3_over}")

    # Entry alone exceeding canonical 65,535 -> limit_exceeded, raw_ok=False, fmt_ok=False
    rep_b3_entry_over = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                ["0", "origin_kind(local)", "0", "list(1,2,3,4,5,6,7)", "list(1,2,3,4,5,6,7)", all_local_7, "4096"],
                read_files=[(0, b3_over_dir / "m.pep")],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(
        rep_b3_entry_over["status"] == "limit_exceeded"
        and rep_b3_entry_over["entry_raw_len"] == 65535
        and rep_b3_entry_over["entry_fmt_len"] == 65536
        and rep_b3_entry_over["raw_ok"] is False
        and rep_b3_entry_over["fmt_ok"] is False
        and rep_b3_entry_over["failed_slot"] == 0,
        f"B3 entry over P: {rep_b3_entry_over}",
    )

    # 262,145-byte raw package whose entry shrinks on format (hypothetical fmt_total=262,143 <= 262,144): raw_ok=False AND fmt_ok=False matching B!
    pkg_262145 = sdir / "pkg_262145_rawover"
    pkg_262145.mkdir(exist_ok=True)
    entry_262145 = b"module main\nuse d1\nuse d2\nuse d3\nuse d4\nfn main()->u32!{} = add(add(f1(),f2()),add(f3(),f4()))\n"
    rem_145 = 262145 - len(entry_262145)
    q_145, r_145 = divmod(rem_145, 4)
    (pkg_262145 / "main.pep").write_bytes(entry_262145)
    rfiles_262145 = [(0, pkg_262145 / "main.pep")]
    for i, sz in enumerate([q_145, q_145, q_145, q_145 + r_145], 1):
        dp = pkg_262145 / f"d{i}.pep"
        dp.write_bytes(_make_padded_dep(f"d{i}", f"f{i}", sz))
        rfiles_262145.append((i, dp))
    b_145_chk = r.logged_run([str(r.compiler), "check", str(pkg_262145), "--json"], input_files=[p for _, p in rfiles_262145])
    b_145_fmt = r.logged_run([str(r.compiler), "fmt", str(pkg_262145 / "main.pep"), "--json"], input_files=[p for _, p in rfiles_262145])
    require(b_145_chk.exit_code == 4 and b_145_chk.json_stdout()["code"] == "L001", f"B 262145 check: {b_145_chk.stdout_text}")
    require(b_145_fmt.exit_code == 4 and b_145_fmt.json_stdout()["code"] == "L001", f"B 262145 fmt: {b_145_fmt.stdout_text}")
    rep_145 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                ["0", "origin_kind(local)", "4", "list(1,2,3,4,0,0,0)", "list(11,12,13,14,0,0,0)", all_local_7, "8192"],
                read_files=rfiles_262145,
                fuel=100_000_000,
            )["json"]["value"]
        )
    )
    require(
        rep_145["status"] == "limit_exceeded"
        and rep_145["raw_total"] == 262145
        and rep_145["fmt_total"] == 262143
        and rep_145["raw_ok"] is False
        and rep_145["fmt_ok"] is False,
        f"B3 262145 P: {rep_145}",
    )

    r.record(
        "T6.1_package_262144_deps_shared_embedded",
        "T6",
        "PASS",
        {
            "pkg_262144_raw_ok_fmt_fail": True,
            "pkg_262143_raw_ok_fmt_ok": True,
            "pkg_formatted_reread_ok": True,
            "deps0_ok": True,
            "deps7_bytes": 225,
            "deps8_rejected_status": rep_d8["status"],
            "missing_slot_failed_slot": rep_dmiss["failed_slot"],
            "shared_dedup_total": expected_total,
            "embedded_math_bytes": mod_map["math"]["bytes"],
            "stdin_alias_rejected_0_opens": True,
            "stdin_legitimate_pkg_ok": True,
            "contradictory_bindings_rejected_0_opens": True,
            "imported_fmtover_rejected_l001_parity": True,
            "raw_262145_fmt_262143_both_false": True,
        },
    )

    # --- T6.2 (Finding 01): Compiled PePoLa one-read edit recheck on original bytes + separate B real-stdin checks ---
    r.set_test_id("T6.2_one_read_edit_recheck_and_stdin")
    edir = sdir / "edit_recheck"
    edir.mkdir(exist_ok=True)
    src1 = b"fn main(n:u32)->u32!{}=add(n,1)\n"
    src2 = b"fn main(n:u32)->u32!{}=add(n,2)\n"
    p_src1 = edir / "stdin1.pep"
    p_src2 = edir / "stdin2.pep"
    p_bef1 = edir / "before_1.txt"
    p_rep2 = edir / "repl_2.txt"
    p_src1.write_bytes(src1)
    p_src2.write_bytes(src2)
    p_bef1.write_bytes(b"1")
    p_rep2.write_bytes(b"2")

    # (a) PePoLa recheck_edit accepts matching src1 -> candidate src2, proves slot 0 opened ONCE and closed before slot 1/2, and original bytes survived!
    res_e1 = r.run_entry_routes(
        "recheck_edit",
        ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"],
        read_files=[(0, p_src1), (1, p_bef1), (2, p_rep2)],
    )
    rep_e1 = decode_edit_report(parse_pepola_value(res_e1["json"]["value"]))
    require(
        rep_e1["status"] == "ok"
        and rep_e1["recheck_ok"] is True
        and rep_e1["orig_survived"] is True
        and rep_e1["src_opens"] == 1
        and rep_e1["orig_len"] == 32
        and rep_e1["cand_len"] == 32
        and rep_e1["focus_loc"] == (1, 30)
        and rep_e1["edit_span"] == (29, 30)
        and rep_e1["orig_window"] == src1
        and rep_e1["cand_window"] == src2
        and rep_e1["orig_digest"] == independent_digest2(src1)
        and rep_e1["cand_digest"] == independent_digest2(src2)
        and rep_e1["orig_digest"] != rep_e1["cand_digest"],
        f"recheck_edit valid: {rep_e1}",
    )
    # Prove from --resource-trace that slot 0 opened ONCE and closed BEFORE slot 1 opened!
    seq_e1 = res_e1["trace"]["slot_open_close_seq"]
    require(res_e1["trace"]["file_opens_by_slot"] == {"0": 1, "1": 1, "2": 1}, f"opens: {res_e1['trace']}")
    require(seq_e1[0][0] == "open" and seq_e1[0][2] == 0 and seq_e1[1][0] == "file_close" and seq_e1[1][1] == seq_e1[0][1], f"slot 0 lifecycle: {seq_e1}")

    # (b) PePoLa recheck_edit REJECTS same-length stale src2 with before="1" -> stale_edit, original survives!
    res_e2 = r.run_entry_routes(
        "recheck_edit",
        ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"],
        read_files=[(0, p_src2), (1, p_bef1), (2, p_rep2)],
    )
    rep_e2 = decode_edit_report(parse_pepola_value(res_e2["json"]["value"]))
    require(
        rep_e2["status"] == "stale_edit"
        and rep_e2["recheck_ok"] is False
        and rep_e2["orig_survived"] is True
        and rep_e2["src_opens"] == 1
        and rep_e2["orig_len"] == 32
        and rep_e2["focus_loc"] == (1, 30)
        and rep_e2["orig_window"] == src2
        and rep_e2["orig_digest"] == independent_digest2(src2),
        f"recheck_edit stale: {rep_e2}",
    )
    require(res_e2["trace"]["file_opens_by_slot"] == {"0": 1, "1": 1}, f"stale opens: {res_e2['trace']}")

    # (c) Deny reusing consumed src_slot (before_slot==src_slot or repl_slot==src_slot) -> bad_identity, 0 opens!
    for bsl, rsl in (("0", "2"), ("1", "0")):
        res_reuse = r.run_entry_routes(
            "recheck_edit",
            ["0", bsl, rsl, "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"],
            read_files=[(0, p_src1), (1, p_bef1), (2, p_rep2)],
            require_trace_events=False,
        )
        rep_reuse = decode_edit_report(parse_pepola_value(res_reuse["json"]["value"]))
        require(rep_reuse["status"] == "bad_identity" and rep_reuse["src_opens"] == 0 and res_reuse["trace"]["event_count"] == 0, f"reuse ({bsl},{rsl}): {rep_reuse}")

    # (d) Mismatched file_id -> bad_identity, 0 opens!
    res_mid = r.run_entry_routes(
        "recheck_edit",
        ["0", "1", "2", "701", "999", "origin_kind(stdin)", "3", "29", "30", "0"],
        read_files=[(0, p_src1), (1, p_bef1), (2, p_rep2)],
        require_trace_events=False,
    )
    rep_mid = decode_edit_report(parse_pepola_value(res_mid["json"]["value"]))
    require(rep_mid["status"] == "bad_identity" and rep_mid["src_opens"] == 0 and res_mid["trace"]["event_count"] == 0, f"bad id: {rep_mid}")

    # (e) Out-of-bounds range (start > end AND end > len) -> out_of_bounds
    for es, ee in (("30", "29"), ("29", "33")):
        rep_oob = decode_edit_report(
            parse_pepola_value(
                r.run_entry_routes(
                    "recheck_edit",
                    ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", es, ee, "0"],
                    read_files=[(0, p_src1), (1, p_bef1), (2, p_rep2)],
                )["json"]["value"]
            )
        )
        require(rep_oob["status"] == "out_of_bounds" and rep_oob["orig_survived"] is True and rep_oob["orig_window"] == src1, f"oob ({es},{ee}): {rep_oob}")

    # (f) CRLF + multibyte € edit recheck (replace bad(0) -> ok0(0))
    crlf_mb = 'module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'.encode("utf-8")
    crlf_cand = 'module m\r\nfn main()->u32!{}=let(s,"€",ok0(0))\r\n'.encode("utf-8")
    p_cmb = edir / "crlf_mb.pep"
    p_cbef = edir / "cbef.txt"
    p_crep = edir / "crep.txt"
    p_cmb.write_bytes(crlf_mb)
    p_cbef.write_bytes(b"bad(0)")
    p_crep.write_bytes(b"ok0(0)")
    rep_cmb = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "702", "702", "origin_kind(stdin)", "7", "40", "46", "0"],
                read_files=[(0, p_cmb), (1, p_cbef), (2, p_crep)],
            )["json"]["value"]
        )
    )
    require(
        rep_cmb["status"] == "ok"
        and rep_cmb["recheck_ok"] is True
        and rep_cmb["orig_survived"] is True
        and rep_cmb["focus_loc"] == (2, 31)
        and rep_cmb["orig_window"] == crlf_mb
        and rep_cmb["cand_window"] == crlf_cand
        and rep_cmb["orig_digest"] == independent_digest2(crlf_mb)
        and rep_cmb["cand_digest"] == independent_digest2(crlf_cand),
        f"crlf_mb edit: {rep_cmb}",
    )

    # (g) Candidate exceeding 65,535 bytes -> limit_exceeded
    p_65535_e = edir / "e65535.pep"
    p_65535_e.write_bytes(b"fn main()->u32!{}=" + b" " * (65535 - 20) + b"1\n")
    p_rep2b = edir / "rep2b.txt"
    p_rep2b.write_bytes(b"22")
    rep_eov = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "703", "703", "origin_kind(stdin)", "4096", "65533", "65534", "0"],
                read_files=[(0, p_65535_e), (1, p_bef1), (2, p_rep2b)],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(rep_eov["status"] == "limit_exceeded" and rep_eov["cand_len"] == 65536 and rep_eov["orig_survived"] is True, f"cand overflow: {rep_eov}")

    # (g2) 65,536-byte repl_slot AND 65,536-byte before_slot explicitly rejected with limit_exceeded (never silently truncated!)
    p_65536_blob = edir / "blob_65536.txt"
    p_65536_blob.write_bytes(b"x" * 65536)
    p_s10 = edir / "s10.pep"
    p_s10.write_bytes(b"0123456789")
    p_b5 = edir / "b5.txt"
    p_b5.write_bytes(b"5")
    rep_rov = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "704", "704", "origin_kind(stdin)", "4096", "5", "6", "0"],
                read_files=[(0, p_s10), (1, p_b5), (2, p_65536_blob)],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(rep_rov["status"] == "limit_exceeded" and rep_rov["cand_len"] == 65536 and rep_rov["orig_survived"] is True, f"repl 65536 overflow: {rep_rov}")

    p_s65535_x = edir / "s65535_x.pep"
    p_s65535_x.write_bytes(b"x" * 65535)
    rep_bov = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "705", "705", "origin_kind(stdin)", "4096", "0", "65535", "0"],
                read_files=[(0, p_s65535_x), (1, p_65536_blob), (2, p_b5)],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(rep_bov["status"] == "limit_exceeded" and rep_bov["recheck_ok"] is False and rep_bov["orig_survived"] is True, f"before 65536 overflow: {rep_bov}")

    # (g3) §A1 & §A2: Accurate open/survival/cleanup reporting across all failure modes + source overflow location (3,1)
    p_a1_s20 = edir / "a1_s20.pep"
    p_a1_s20.write_bytes(b"fn main()->u32!{}=1\n")
    res_unbound7 = r.run_entry_routes(
        "recheck_edit",
        ["7", "1", "2", "706", "706", "origin_kind(local)", "8", "18", "19", "0"],
        read_files=[(1, p_bef1), (2, p_rep2)],
    )
    rep_unbound7 = decode_edit_report(parse_pepola_value(res_unbound7["json"]["value"]))
    require(
        rep_unbound7["status"] == "io_err"
        and rep_unbound7["src_opens"] == 0
        and rep_unbound7["orig_survived"] is False
        and rep_unbound7["orig_len"] == 0
        and res_unbound7["trace"]["file_opens_by_slot"] == {}
        and res_unbound7["trace"]["file_open_fails_by_slot"] == {"7": 1},
        f"A1 unbound slot 7: {rep_unbound7}, trace={res_unbound7['trace']}",
    )

    f_a1_ofail = edir / "a1_open_fail.fix"
    f_a1_ofail.write_text("slot=0\nopen_error=open_failed\nslot=1\nbytes_hex=31\nslot=2\nbytes_hex=32\n", encoding="utf-8")
    res_a1_ofail = r.run_entry_routes("recheck_edit", ["0", "1", "2", "707", "707", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_ofail)
    rep_a1_ofail = decode_edit_report(parse_pepola_value(res_a1_ofail["json"]["value"]))
    require(
        rep_a1_ofail["status"] == "io_err"
        and rep_a1_ofail["src_opens"] == 0
        and rep_a1_ofail["orig_survived"] is False
        and res_a1_ofail["trace"]["file_opens_by_slot"] == {}
        and res_a1_ofail["trace"]["file_open_fails_by_slot"] == {"0": 1},
        f"A1 open_failed: {rep_a1_ofail}",
    )

    f_a1_rfail = edir / "a1_read_fail.fix"
    f_a1_rfail.write_text("slot=0\nbytes_hex=666e206d61696e\nread_error=read_failed\nread_error_after=3\nslot=1\nbytes_hex=31\nslot=2\nbytes_hex=32\n", encoding="utf-8")
    res_a1_rfail = r.run_entry_routes("recheck_edit", ["0", "1", "2", "708", "708", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_rfail)
    rep_a1_rfail = decode_edit_report(parse_pepola_value(res_a1_rfail["json"]["value"]))
    require(
        rep_a1_rfail["status"] == "io_err"
        and rep_a1_rfail["src_opens"] == 1
        and rep_a1_rfail["orig_survived"] is False
        and rep_a1_rfail["orig_len"] == 3
        and rep_a1_rfail["orig_window"] == b"fn "
        and res_a1_rfail["trace"]["file_opens_by_slot"] == {"0": 1},
        f"A1 read_failed partial: {rep_a1_rfail}",
    )

    f_a1_dfail = edir / "a1_double_fail.fix"
    f_a1_dfail.write_text("slot=0\nbytes_hex=666e206d61696e\nread_error=read_failed\nread_error_after=3\nclose_error=close_failed\nslot=1\nbytes_hex=31\nslot=2\nbytes_hex=32\n", encoding="utf-8")
    res_a1_dfail = r.run_entry_routes("recheck_edit", ["0", "1", "2", "709", "709", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_dfail)
    rep_a1_dfail = decode_edit_report(parse_pepola_value(res_a1_dfail["json"]["value"]))
    df_prim, df_sec, _ = rep_a1_dfail["io_fail"][1][0][1]
    require(
        rep_a1_dfail["status"] == "io_err"
        and rep_a1_dfail["src_opens"] == 1
        and rep_a1_dfail["orig_survived"] is False
        and decode_enum(df_prim, "io_error") == "read_failed"
        and df_sec[0] == "some"
        and decode_enum(df_sec[1][0], "io_error") == "close_failed",
        f"A1 double_fail: {rep_a1_dfail}",
    )

    f_a1_cfail = edir / "a1_close_fail.fix"
    f_a1_cfail.write_text(f"slot=0\nbytes_hex={b'fn main()->u32!{}=1\n'.hex()}\nclose_error=close_failed\nslot=1\nbytes_hex=31\nslot=2\nbytes_hex=32\n", encoding="utf-8")
    res_a1_cfail = r.run_entry_routes("recheck_edit", ["0", "1", "2", "710", "710", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_cfail)
    rep_a1_cfail = decode_edit_report(parse_pepola_value(res_a1_cfail["json"]["value"]))
    require(
        rep_a1_cfail["status"] == "io_err"
        and rep_a1_cfail["src_opens"] == 1
        and rep_a1_cfail["orig_survived"] is True
        and rep_a1_cfail["orig_len"] == 20
        and res_a1_cfail["trace"]["file_opens_by_slot"] == {"0": 1},
        f"A1 close_failed complete: {rep_a1_cfail}",
    )

    f_a1_bef_fail = edir / "a1_bef_fail.fix"
    f_a1_bef_fail.write_text(f"slot=0\nbytes_hex={b'fn main()->u32!{}=1\n'.hex()}\nslot=1\nopen_error=open_failed\nslot=2\nbytes_hex=32\n", encoding="utf-8")
    rep_a1_bf = decode_edit_report(parse_pepola_value(r.run_entry_routes("recheck_edit", ["0", "1", "2", "711", "711", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_bef_fail)["json"]["value"]))
    require(rep_a1_bf["status"] == "io_err" and rep_a1_bf["recheck_ok"] is False and rep_a1_bf["orig_survived"] is True and rep_a1_bf["src_opens"] == 1, f"A1 before_fail: {rep_a1_bf}")

    f_a1_rep_fail = edir / "a1_repl_fail.fix"
    f_a1_rep_fail.write_text(f"slot=0\nbytes_hex={b'fn main()->u32!{}=1\n'.hex()}\nslot=1\nbytes_hex=31\nslot=2\nopen_error=open_failed\n", encoding="utf-8")
    rep_a1_rf = decode_edit_report(parse_pepola_value(r.run_entry_routes("recheck_edit", ["0", "1", "2", "712", "712", "origin_kind(local)", "8", "18", "19", "0"], io_fixture=f_a1_rep_fail)["json"]["value"]))
    # Note: recheck_ok=True indicates original matched before_slot; callers MUST require status == 'ok' before accepting candidate!
    require(
        rep_a1_rf["status"] == "io_err"
        and rep_a1_rf["recheck_ok"] is True
        and rep_a1_rf["orig_survived"] is True
        and rep_a1_rf["src_opens"] == 1
        and rep_a1_rf["cand_len"] == 0
        and rep_a1_rf["cand_window"] == b"",
        f"A1 repl_fail: {rep_a1_rf}",
    )

    # §A2: Source overflow (size_65536_Z.pep) reports overflow location (3,1) matching B L001, NOT edit_start (1,1)!
    # Plus valid 65,535-byte source edit control.
    p_a2_src_ok = edir / "a2_65535_ok.pep"
    p_a2_src_ov = edir / "a2_65536_Z.pep"
    p_a2_m = edir / "a2_before_lower_m.txt"
    p_a2_M = edir / "a2_repl_upper_m.txt"
    p_a2_src_ok.write_bytes(m_65535_ok)
    p_a2_src_ov.write_bytes(m_65535_ok + b"Z")
    p_a2_m.write_bytes(b"m")
    p_a2_M.write_bytes(b"M")
    b_a2_z = r.logged_run([str(r.compiler), "check", str(p_a2_src_ov), "--json"], input_files=[p_a2_src_ov]).json_stdout()
    require(b_a2_z["code"] == "L001" and b_a2_z["source_span"] == [65535, 65536] and (b_a2_z["line"], b_a2_z["column"]) == (3, 1), f"A2 B: {b_a2_z}")
    rep_a2_ov = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "713", "713", "origin_kind(local)", "4096", "0", "1", "0"],
                read_files=[(0, p_a2_src_ov), (1, p_a2_m), (2, p_a2_M)],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(
        rep_a2_ov["status"] == "limit_exceeded"
        and rep_a2_ov["src_opens"] == 1
        and rep_a2_ov["orig_survived"] is False
        and rep_a2_ov["orig_len"] == 65535
        and rep_a2_ov["focus_loc"] == (3, 1)
        and rep_a2_ov["edit_span"] == (65535, 65536)
        and rep_a2_ov["orig_window"] == b"Z",
        f"A2 src 65536 overflow: {rep_a2_ov}",
    )
    rep_a2_ok = decode_edit_report(
        parse_pepola_value(
            r.run_entry_routes(
                "recheck_edit",
                ["0", "1", "2", "714", "714", "origin_kind(local)", "4096", "0", "1", "0"],
                read_files=[(0, p_a2_src_ok), (1, p_a2_m), (2, p_a2_M)],
                fuel=50_000_000,
            )["json"]["value"]
        )
    )
    require(
        rep_a2_ok["status"] == "ok"
        and rep_a2_ok["recheck_ok"] is True
        and rep_a2_ok["orig_survived"] is True
        and rep_a2_ok["src_opens"] == 1
        and rep_a2_ok["orig_len"] == 65535
        and rep_a2_ok["cand_len"] == 65535
        and rep_a2_ok["focus_loc"] == (1, 1)
        and rep_a2_ok["cand_window"].startswith(b"Module m\n"),
        f"A2 src 65535 control: {rep_a2_ok}",
    )

    # (h) Separately labeled real-stdin B reference checks (check -, preview - accept & V001 stale, fix -, fmt -, run - --stdin conflict)
    b_stdin = r.logged_run([str(r.compiler), "check", "-", "--json"], stdin_bytes=src1)
    require(b_stdin.exit_code == 0 and b_stdin.json_stdout()["ok"] is True, f"B check -: {b_stdin.stdout_text}")
    b_prev_ok = r.logged_run([str(r.compiler), "preview", "-", "--path", "[1]", "--before", "1", "--expr", "2", "--json"], stdin_bytes=src1)
    require(b_prev_ok.exit_code == 0 and b_prev_ok.json_stdout()["source"].encode("utf-8") == src2, f"B preview - ok: {b_prev_ok.stdout_text}")
    b_prev_stale = r.logged_run([str(r.compiler), "preview", "-", "--path", "[1]", "--before", "1", "--expr", "2", "--json"], stdin_bytes=src2)
    bpj = b_prev_stale.json_stdout()
    require(b_prev_stale.exit_code == 1 and bpj["code"] == "V001" and bpj["source_span"] == [29, 30], f"B preview - stale: {bpj}")
    b_conflict = r.logged_run([str(r.compiler), "run", "-", "--stdin", "--json"], stdin_bytes=src1)
    require(b_conflict.exit_code == 2 and b_conflict.json_stdout()["code"] == "usage", f"B conflict: {b_conflict.stdout_text}")
    b_fix_stdin = r.logged_run([str(r.compiler), "fix", "-", "--json"], stdin_bytes=b"fn main(n:u32)->u32!{}=add(m,1)")
    require(b_fix_stdin.exit_code == 0 and b_fix_stdin.json_stdout()["source"] == "fn main(n:u32)->u32!{}=add(n,1)", f"B fix -: {b_fix_stdin.stdout_text}")
    b_fmt_stdin = r.logged_run([str(r.compiler), "fmt", "-", "--json"], stdin_bytes=b"module m\r\nuse math\r\nfn main()->f32!{} =  abs_f32(0.0)\r\n")
    require(b_fmt_stdin.exit_code == 0 and b_fmt_stdin.json_stdout()["source"] == "module m\nuse math\nfn main()->f32!{}=abs_f32(0.0)\n", f"B fmt -: {b_fmt_stdin.stdout_text}")

    r.record(
        "T6.2_one_read_edit_recheck_and_stdin",
        "T6",
        "PASS",
        {
            "pepola_valid_edit_steps": res_e1["json"]["steps"],
            "pepola_src_slot_opens": 1,
            "pepola_stale_edit_status": rep_e2["status"],
            "pepola_reopen_denied_0_opens": True,
            "pepola_crlf_multibyte_loc": [2, 31],
            "pepola_open_fail_src_opens_0": True,
            "pepola_partial_read_orig_survived_false": True,
            "pepola_src_65536_overflow_loc": [3, 1],
            "b_real_stdin_preview_stale_code": bpj["code"],
            "b_real_stdin_preview_stale_span": bpj["source_span"],
        },
    )


# ---------------------------------------------------------------------------
# Suite T7: All 7 compiler input/output channels (Findings 05, 06, 07, 08)
# ---------------------------------------------------------------------------


def suite_t7_all_seven_channels(r: R2Runner) -> None:
    sdir = r.suite_dir("t7")

    # --- T7.1 Channel 1: Command arguments with lossless continuation beyond 64 B (Finding 05) ---
    r.set_test_id("T7.1_ch1_command_args")
    argv_packed = b"run\x00my file.pep\x00\x00--json\x00--\x00-3.45678\x00--json\x00"
    p_argv = sdir / "ch1_argv.bin"
    p_argv.write_bytes(argv_packed)
    rep_a1 = decode_argv_report(
        parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "5", "0"], read_files=[(0, p_argv)])["json"]["value"])
    )
    require(
        rep_a1["status"] == "ok"
        and rep_a1["arg_count"] == 7
        and rep_a1["empty_args"] == 1
        and rep_a1["dashdash_index"] == 4
        and rep_a1["after_dashdash"] == 2
        and rep_a1["selected_exists"] is True
        and rep_a1["selected_len"] == 8
        and rep_a1["selected_truncated"] is False
        and rep_a1["selected_window"] == b"-3.45678"
        and rep_a1["stream_digest"] == independent_digest2(argv_packed)
        and rep_a1["selected_digest"] == independent_digest2(b"-3.45678"),
        f"ch1 basic: {rep_a1}",
    )
    # Inspect arg 1 ("my file.pep"), arg 2 (""), and arg 6 (literal "--json" after "--")
    for q_idx, exp_arg in ((1, b"my file.pep"), (2, b""), (6, b"--json")):
        rep_q = decode_argv_report(
            parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", str(q_idx), "0"], read_files=[(0, p_argv)])["json"]["value"])
        )
        require(
            rep_q["selected_exists"] is True and rep_q["selected_len"] == len(exp_arg) and rep_q["selected_window"] == exp_arg,
            f"ch1 arg {q_idx}: {rep_q}",
        )

    # Codex Finding 05 counterexample: 65-byte argument differing ONLY at byte 64 ('a' vs 'b')!
    pref = b"run\x00my module.pep\x00--\x00"
    arg_65a = b"a" * 64 + b"a"
    arg_65b = b"a" * 64 + b"b"
    p_65a = sdir / "ch1_65a.bin"
    p_65b = sdir / "ch1_65b.bin"
    p_65a.write_bytes(pref + arg_65a + b"\x00")
    p_65b.write_bytes(pref + arg_65b + b"\x00")

    rep_65a_0 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "3", "0"], read_files=[(0, p_65a)])["json"]["value"]))
    rep_65b_0 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "3", "0"], read_files=[(0, p_65b)])["json"]["value"]))
    require(rep_65a_0["selected_len"] == 65 and rep_65a_0["selected_truncated"] is True, f"65a@0: {rep_65a_0}")
    require(rep_65b_0["selected_len"] == 65 and rep_65b_0["selected_truncated"] is True, f"65b@0: {rep_65b_0}")
    require(rep_65a_0["selected_digest"] != rep_65b_0["selected_digest"], "65a vs 65b selected_digest must differ at offset 0")
    require(rep_65a_0["stream_digest"] != rep_65b_0["stream_digest"], "65a vs 65b stream_digest must differ at offset 0")

    rep_65a_64 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "3", "64"], read_files=[(0, p_65a)])["json"]["value"]))
    rep_65b_64 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "3", "64"], read_files=[(0, p_65b)])["json"]["value"]))
    require(rep_65a_64["selected_window"] == b"a" and rep_65a_64["selected_truncated"] is False, f"65a@64: {rep_65a_64}")
    require(rep_65b_64["selected_window"] == b"b" and rep_65b_64["selected_truncated"] is False, f"65b@64: {rep_65b_64}")

    # 63 B / 64 B exact window + split UTF-8 '€' spanning bytes 63..65
    for blen, exp_trunc in ((63, False), (64, False)):
        pb = sdir / f"ch1_{blen}.bin"
        pb.write_bytes(pref + b"x" * blen + b"\x00")
        rb = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "11", "3", "0"], read_files=[(0, pb)])["json"]["value"]))
        require(rb["selected_len"] == blen and rb["selected_truncated"] is exp_trunc and rb["selected_window"] == b"x" * blen, f"ch1 len={blen}: {rb}")

    u8_arg = b"x" * 63 + "€".encode("utf-8")
    p_u8arg = sdir / "ch1_split_utf8_64.bin"
    p_u8arg.write_bytes(pref + u8_arg + b"\x00")
    ru8_0 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "5", "3", "0"], read_files=[(0, p_u8arg)])["json"]["value"]))
    ru8_64 = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "5", "3", "64"], read_files=[(0, p_u8arg)])["json"]["value"]))
    require(ru8_0["status"] == "ok" and ru8_0["selected_len"] == 66 and ru8_0["selected_window"] + ru8_64["selected_window"] == u8_arg, f"ch1 split utf8: {ru8_0}, {ru8_64}")

    # Error & boundary checks: bad UTF-8, 65535/65536, missing NUL, truncated UTF-8, empty
    p_argv_bad = sdir / "ch1_badutf8.bin"
    p_argv_65535 = sdir / "ch1_65535.bin"
    p_argv_65536 = sdir / "ch1_65536.bin"
    p_argv_nonul = sdir / "ch1_nonul.bin"
    p_argv_trunc = sdir / "ch1_truncu8.bin"
    p_argv_empty = sdir / "ch1_empty.bin"
    p_argv_bad.write_bytes(b"check\x00bad\xffarg\x00")
    p_argv_65535.write_bytes(b"a" * 65534 + b"\x00")
    p_argv_65536.write_bytes(b"a" * 65534 + b"\x00\xff")
    p_argv_nonul.write_bytes(b"run\x00my.pep\x00--\x00-3.45")
    p_argv_trunc.write_bytes(b"run\x00\xe2\x82")
    p_argv_empty.write_bytes(b"")

    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "3", "0", "0"], read_files=[(0, p_argv_bad)])["json"]["value"]))["status"] == "bad_utf8", "bad utf8")
    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "4096", "0", "0"], read_files=[(0, p_argv_65535)], fuel=30_000_000)["json"]["value"]))["status"] == "ok", "65535")
    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "4096", "0", "0"], read_files=[(0, p_argv_65536)], fuel=30_000_000)["json"]["value"]))["status"] == "limit_exceeded", "65536")
    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "0", "0", "0"], read_files=[(0, p_argv_nonul)])["json"]["value"]))["status"] == "bad_frame", "nonul")
    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "2", "0", "0"], read_files=[(0, p_argv_trunc)])["json"]["value"]))["status"] == "bad_utf8", "trunc")
    require(decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "4", "0", "0"], read_files=[(0, p_argv_empty)])["json"]["value"]))["arg_count"] == 0, "empty")
    # Overflow-safe win_offset=u32::MAX must not trap
    rep_a_max = decode_argv_report(parse_pepola_value(r.run_entry_routes("parse_argv_channel", ["0", "7", "0", "4294967295"], read_files=[(0, p_argv)])["json"]["value"]))
    require(rep_a_max["status"] == "ok" and rep_a_max["selected_window"] == b"" and rep_a_max["selected_truncated"] is False, f"argv u32::MAX: {rep_a_max}")

    # Live B Channel 1
    p_ch1_neg = sdir / "ch1_neg.pep"
    p_ch1_neg.write_text("module m\nfn main(x:f32,t:text)->text!{}=t\n", encoding="utf-8")
    b_neg = r.logged_run([str(r.compiler), "run", str(p_ch1_neg), "--json", "--", "-3.45678", '"--json"'], input_files=[p_ch1_neg])
    require(b_neg.exit_code == 0 and b_neg.json_stdout()["value"] == '"--json"', f"B neg: {b_neg.stdout_text}")
    b_nonutf8_exit: int | str = "posix_only"
    if os.name != "nt":
        b_bad_utf8_arg = r.logged_run([os.fsencode(str(r.compiler)), b"check", b"--json", b"\xff"])
        require(b_bad_utf8_arg.exit_code == 2 and b_bad_utf8_arg.json_stdout()["code"] == "usage", f"B non-utf8 argv: {b_bad_utf8_arg.stdout_text}")
        b_nonutf8_exit = b_bad_utf8_arg.exit_code
    r.record(
        "T7.1_ch1_command_args",
        "T7",
        "PASS",
        {"pepola_args": 7, "arg65_a_vs_b_distinguished": True, "split_utf8_at_64_reassembled": True, "b_nonutf8_exit": b_nonutf8_exit},
    )

    # --- T7.2 Channel 3: Typed values beyond 64-byte window + REAL 16 MiB streaming (Finding 05) ---
    r.set_test_id("T7.2_ch3_typed_values_16mib")
    p_u32 = sdir / "ch3_u32.pep"
    p_u32.write_text("module m\nfn main(n:u32)->u32!{}=n\n", encoding="utf-8")
    u32_bin = r.bin_dir / native_exe_name("t7_ch3_u32-O2", host_system=r.host_system)
    b_u32_build = r.logged_run(
        [str(r.compiler), "build", str(p_u32), "--target", "host", "--opt", "2", "-o", str(u32_bin), "--json"],
        route="build-O2",
        input_files=[p_u32],
    )
    require(b_u32_build.exit_code == 0, f"u32 build: {b_u32_build.stdout_text}")

    # Codex Finding 05 counterexample: b"7"+b" "*64+b"\n" vs b"7"+b" "*63+b"8\n"
    p_7sp = sdir / "ch3_7_64sp.txt"
    p_7sp8 = sdir / "ch3_7_63sp_8.txt"
    p_7sp.write_bytes(b"7" + b" " * 64 + b"\n")
    p_7sp8.write_bytes(b"7" + b" " * 63 + b"8\n")
    rep_7sp = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "128", "16", "0"], read_files=[(0, p_7sp)])["json"]["value"]))
    rep_7sp8_0 = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "128", "16", "0"], read_files=[(0, p_7sp8)])["json"]["value"]))
    rep_7sp8_64 = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "128", "16", "64"], read_files=[(0, p_7sp8)])["json"]["value"]))
    require(
        rep_7sp["status"] == "ok" and rep_7sp["sig_len"] == 1 and rep_7sp["preview_truncated"] is False and rep_7sp["u32_parsed"] == 7 and rep_7sp["payload"] == b"7",
        f"7+64sp: {rep_7sp}",
    )
    require(
        rep_7sp8_0["status"] == "ok"
        and rep_7sp8_0["sig_len"] == 65
        and rep_7sp8_0["preview_truncated"] is True
        and rep_7sp8_0["u32_parsed"] is None
        and rep_7sp8_0["line_digest"] != rep_7sp["line_digest"]
        and rep_7sp8_64["payload"] == b"8"
        and rep_7sp8_64["preview_truncated"] is False,
        f"7+63sp+8: {rep_7sp8_0}, {rep_7sp8_64}",
    )
    # Cross-check BOTH against live B and compiled native u32!
    for mode, cmd in (("host_b", [str(r.compiler), "run", str(p_u32), "--stdin", "--json"]), ("native_u32", [str(u32_bin), "--stdin", "--json"])):
        r1 = r.logged_run(cmd, route=mode, stdin_bytes=p_7sp.read_bytes())
        r2_res = r.logged_run(cmd, route=mode, stdin_bytes=p_7sp8.read_bytes())
        require(r1.exit_code == 0 and r1.json_stdout()["value"] == "7", f"{mode} 7+64sp: {r1.stdout_text}")
        require(r2_res.exit_code == 2 and r2_res.json_stdout()["code"] == "input", f"{mode} 7+63sp+8: {r2_res.stdout_text}")

    # Prepared u32 boundary checks + 63/64/65 B + split UTF-8 at byte 64 + 7+70sp+8
    for nm, data, exp_u32, exp_sig, exp_tr in (
        ("zero", b"0\n", 0, 1, False),
        ("lead_zero", b"00\n", None, 2, False),
        ("max_u32", b"4294967295\n", 4294967295, 10, False),
        ("over_u32", b"4294967296\n", None, 10, False),
        ("len_63", b'"' + b"a" * 61 + b'"\n', None, 63, False),
        ("len_64", b'"' + b"a" * 62 + b'"\n', None, 64, False),
        ("len_65", b'"' + b"a" * 63 + b'"\n', None, 65, True),
        ("sp70_8", b"7" + b" " * 70 + b"8\n", None, 72, True),
    ):
        pf = sdir / f"ch3_u32_{nm}.txt"
        pf.write_bytes(data)
        rp = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "256", "7", "0"], read_files=[(0, pf)])["json"]["value"]))
        require(rp["status"] == "ok" and rp["u32_parsed"] == exp_u32 and rp["sig_len"] == exp_sig and rp["preview_truncated"] is exp_tr, f"ch3 {nm}: {rp}")

    p_t_u8 = sdir / "ch3_split_utf8_64.txt"
    t_u8_pay = b'"' + b"a" * 62 + "€".encode("utf-8") + b'"'
    p_t_u8.write_bytes(t_u8_pay + b"\n")
    rtu_0 = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "256", "5", "0"], read_files=[(0, p_t_u8)])["json"]["value"]))
    rtu_64 = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "256", "5", "64"], read_files=[(0, p_t_u8)])["json"]["value"]))
    require(rtu_0["payload"] + rtu_64["payload"] == t_u8_pay, "typed line split UTF-8 at 64 reassembly failed")
    # Overflow-safe win_offset=u32::MAX must not trap
    rep_t_max = decode_typed_line_report(parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", "128", "16", "4294967295"], read_files=[(0, p_7sp)])["json"]["value"]))
    require(rep_t_max["status"] == "ok" and rep_t_max["u32_parsed"] == 7 and rep_t_max["payload"] == b"" and rep_t_max["preview_truncated"] is False, f"typed u32::MAX: {rep_t_max}")

    # Small split boundary cases
    small_cases = [
        ("exact_16_crlf", b" " * 15 + b"7\r\n", 16, "ok", 16, True, True, False, b"7", 7),
        ("exact_16_lf", b" " * 15 + b"7\n", 16, "ok", 16, True, False, False, b"7", 7),
        ("unterminated_eof", b"   42", 16, "ok", 5, False, False, False, b"42", 42),
        ("text_with_space", b'  "a b"  \r\n', 16, "ok", 9, True, True, False, b'"a b"', None),
        ("bare_cr_in_text", b'"a\rb"\n', 16, "ok", 5, True, False, False, b'"a\rb"', None),
        ("over_by_1", b" " * 16 + b"7\r\n", 16, "limit_exceeded", 17, False, False, False, b"", None),
        ("bare_cr_at_eof_over", b" " * 16 + b"\r", 16, "limit_exceeded", 17, False, False, False, b"", None),
        ("bare_cr_mid_over", b" " * 16 + b"\r7\n", 16, "limit_exceeded", 17, False, False, False, b"", None),
        ("bare_cr_then_nul_over", b" " * 16 + b"\r\x00\n", 16, "limit_exceeded", 17, False, False, False, b"", None),
        ("nul_byte", b"7\x00\n", 16, "bad_control", 1, False, False, False, b"7", None),
        ("bad_utf8", b'"\xe2\x82"\n', 16, "bad_utf8", 3, False, False, False, b'"\xe2\x82', None),
        ("extra_record", b"7\r\n8\n", 16, "bad_syntax", 1, True, True, True, b"7", None),
        ("empty_line", b"\n", 16, "bad_syntax", 0, True, False, False, b"", None),
    ]
    for name, data, lim, exp_st, exp_ln, exp_nl, exp_crlf, exp_ex, exp_pay, exp_u32 in small_cases:
        pf = sdir / f"ch3_{name}.txt"
        pf.write_bytes(data)
        for cs in (1, 3, 16):
            routes = ("interp", "O0", "O2") if cs in (1, 16) else ("O2",)
            rep = decode_typed_line_report(
                parse_pepola_value(r.run_entry_routes("read_typed_line", ["0", str(lim), str(cs), "0"], routes=routes, read_files=[(0, pf)])["json"]["value"])
            )
            require(rep["status"] == exp_st, f"{name} cs={cs}: {rep}")
            if exp_st == "ok":
                require(
                    rep["line_bytes"] == exp_ln
                    and rep["saw_nl"] is exp_nl
                    and rep["saw_crlf"] is exp_crlf
                    and rep["extra_after_nl"] is exp_ex
                    and rep["payload"] == exp_pay
                    and rep["u32_parsed"] == exp_u32,
                    f"{name} cs={cs}: {rep}",
                )
            elif exp_st == "limit_exceeded":
                require(rep["err_offset"] == lim, f"{name} cs={cs}: err_offset {rep['err_offset']} != {lim}")
            elif name == "extra_record":
                require(rep["extra_after_nl"] is True, f"{name}: extra_after_nl")

    # REAL 16,777,216 B + CRLF (last byte significant '7' after 16 MiB-1 spaces) AND +1 overflow under 64 KiB heap cap!
    p_16m_ok = sdir / "ch3_16m_ok.txt"
    p_16m_over = sdir / "ch3_16m_over.txt"
    p_16m_ok.write_bytes(b" " * (16_777_216 - 1) + b"7\r\n")
    p_16m_over.write_bytes(b" " * 16_777_216 + b"7\r\n")

    res_16m_ok = r.run_entry_routes(
        "read_typed_line",
        ["0", "16777216", "65536", "0"],
        read_files=[(0, p_16m_ok)],
        fuel=1_000_000_000,
        max_bytes=65536,
        timeout=LARGE_CMD_TIMEOUT_S,
    )
    rep_16m_ok = decode_typed_line_report(parse_pepola_value(res_16m_ok["json"]["value"]))
    require(
        rep_16m_ok["status"] == "ok"
        and rep_16m_ok["line_bytes"] == 16_777_216
        and rep_16m_ok["raw_bytes"] == 16_777_218
        and rep_16m_ok["sig_len"] == 1
        and rep_16m_ok["u32_parsed"] == 7
        and rep_16m_ok["saw_nl"] is True
        and rep_16m_ok["saw_crlf"] is True
        and rep_16m_ok["payload"] == b"7"
        and res_16m_ok["trace"]["peak_bytes"] == 65536,
        f"16m ok: {rep_16m_ok}",
    )

    res_16m_ov = r.run_entry_routes(
        "read_typed_line",
        ["0", "16777216", "65536", "0"],
        read_files=[(0, p_16m_over)],
        fuel=1_000_000_000,
        max_bytes=65536,
        timeout=LARGE_CMD_TIMEOUT_S,
    )
    rep_16m_ov = decode_typed_line_report(parse_pepola_value(res_16m_ov["json"]["value"]))
    require(
        rep_16m_ov["status"] == "limit_exceeded" and rep_16m_ov["err_offset"] == 16_777_216 and res_16m_ov["trace"]["peak_bytes"] == 65536,
        f"16m over: {rep_16m_ov}",
    )

    b16_raw = p_16m_ok.read_bytes()
    b16_over = p_16m_over.read_bytes()
    for mode, cmd in (("host_b", [str(r.compiler), "run", str(p_u32), "--stdin", "--json"]), ("native_u32", [str(u32_bin), "--stdin", "--json"])):
        ok16 = r.logged_run(cmd, route=mode, stdin_bytes=b16_raw)
        require(ok16.exit_code == 0 and ok16.json_stdout()["value"] == "7", f"{mode} 16m ok: {ok16.stdout_text}")
        ov16 = r.logged_run(cmd, route=mode, stdin_bytes=b16_over)
        require(ov16.exit_code == 2 and ov16.json_stdout()["code"] == "input", f"{mode} 16m over: {ov16.stdout_text}")
        for bad_in in (b"7\x00\n", b"\xff\n", b"7\n8\n", b""):
            br = r.logged_run(cmd, route=mode, stdin_bytes=bad_in)
            require(br.exit_code == 2 and br.json_stdout()["code"] == "input", f"{mode} bad {bad_in!r}: {br.stdout_text}")
        unterm = r.logged_run(cmd, route=mode, stdin_bytes=b"7")
        require(unterm.exit_code == 0 and unterm.json_stdout()["value"] == "7", f"{mode} unterm: {unterm.stdout_text}")

    p_k = sdir / "ch3_k.pep"
    p_k.write_text("fn main(n:u32)->u32!{}=n\n", encoding="utf-8")
    require(r.logged_run([str(r.compiler), "run", str(p_k), "--stdin", "--json"], stdin_bytes=b"7\n").exit_code == 2, "K stdin must fail")
    require(r.logged_run([str(r.compiler), "run", str(p_u32), "--stdin", "--json", "--", "7"], stdin_bytes=b"7\n").exit_code == 2, "stdin+pos must fail")

    r.record(
        "T7.2_ch3_typed_values_16mib",
        "T7",
        "PASS",
        {
            "beyond_64b_7_64sp_vs_7_63sp_8_distinguished": True,
            "pepola_16m_ok_steps": res_16m_ok["json"]["steps"],
            "pepola_16m_over_steps": res_16m_ov["json"]["steps"],
            "pepola_16m_peak_bytes": res_16m_ok["trace"]["peak_bytes"],
            "pepola_16m_interp_s": res_16m_ok["routes"]["interp"]["elapsed_s"],
            "pepola_16m_O0_s": res_16m_ok["routes"]["O0"]["elapsed_s"],
            "pepola_16m_O2_s": res_16m_ok["routes"]["O2"]["elapsed_s"],
            "b_interp_and_native_16m_verified": True,
        },
    )

    # --- T7.3 Channel 4: Session chunk-size independence, replies >64, I/O retention, length vs UTF-8 precedence, bare CR, flag parity, bounded interactive flush (§F.1-F.3 + §H4) ---
    r.set_test_id("T7.3_ch4_session_requests")
    # (a) Long multi-request session: (b"a"*50000 + b"\n")*3 + b"check\nquit\n" -> IDENTICAL across cs=1,7,64,4096,65536 and matches B!
    long_sess = (b"a" * 50000 + b"\n") * 3 + b"check\nquit\n"
    p_long = sdir / "ch4_long_3x50k.txt"
    p_long.write_bytes(long_sess)
    b_long = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=long_sess)
    require(b_long.exit_code == 0, f"B long session: {b_long.stdout_text}")
    b_long_exits = [json.loads(ln)["exit"] for ln in b_long.stdout_text.splitlines() if ln.strip()]
    require(b_long_exits == [2, 2, 2, 0], f"B long exits: {b_long_exits}")

    long_reports = []
    for cs in (1, 7, 64, 4096, 65536):
        routes = ("interp", "O0", "O2") if cs in (1, 4096) else ("O2",)
        res_l = r.run_entry_routes(
            "read_session_stream",
            ["0", "65535", "262144", str(cs), "0"],
            routes=routes,
            read_files=[(0, p_long)],
            fuel=200_000_000,
        )
        rep_l = decode_session_report(parse_pepola_value(res_l["json"]["value"]))
        require(
            rep_l["ok_replies"] == 1
            and rep_l["recoverable_errors"] == 3
            and rep_l["reply_exits"] == [2, 2, 2, 0] == b_long_exits
            and rep_l["replies_digest"] == independent_digest2(bytes(b_long_exits))
            and rep_l["quit_seen"] is True
            and rep_l["terminal_err"] is False,
            f"long sess cs={cs}: {rep_l}",
        )
        long_reports.append(rep_l)
    require(all(x == long_reports[0] for x in long_reports), "chunk-size dependence in long session!")

    # (a2) §F.1: Ordered session replies beyond 64 (67 replies, differing at positions 65 & 66) + 63/64/65 & u32::MAX offset & budget exhaustion!
    sess_67a = b"check\n" * 64 + b"bad\ncheck\ncheck\nquit\n"
    sess_67b = b"check\n" * 64 + b"check\nbad\ncheck\nquit\n"
    p_67a = sdir / "ch4_67a.txt"
    p_67b = sdir / "ch4_67b.txt"
    p_67a.write_bytes(sess_67a)
    p_67b.write_bytes(sess_67b)
    b_67a = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=sess_67a)
    b_67b = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=sess_67b)
    b_67a_exits = [json.loads(ln)["exit"] for ln in b_67a.stdout_text.splitlines() if ln.strip()]
    b_67b_exits = [json.loads(ln)["exit"] for ln in b_67b.stdout_text.splitlines() if ln.strip()]
    require(len(b_67a_exits) == 67 and b_67a_exits[64:] == [2, 0, 0], f"B 67a: {b_67a_exits[60:]}")
    require(len(b_67b_exits) == 67 and b_67b_exits[64:] == [0, 2, 0], f"B 67b: {b_67b_exits[60:]}")
    rep_67a_0 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, p_67a)])["json"]["value"]))
    rep_67b_0 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, p_67b)])["json"]["value"]))
    require(
        rep_67a_0["reply_count"] == 67
        and rep_67b_0["reply_count"] == 67
        and rep_67a_0["reply_window_len"] == 64
        and rep_67a_0["quit_seen"] is True
        and rep_67a_0["replies_digest"] == independent_digest2(bytes(b_67a_exits))
        and rep_67b_0["replies_digest"] == independent_digest2(bytes(b_67b_exits))
        and rep_67a_0["replies_digest"] != rep_67b_0["replies_digest"],
        f"F1 @0 mismatch: {rep_67a_0} vs {rep_67b_0}",
    )
    rep_67a_64 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, p_67a)])["json"]["value"]))
    rep_67b_64 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, p_67b)])["json"]["value"]))
    require(
        rep_67a_64["reply_window_len"] == 3
        and rep_67a_64["reply_exits"] == [2, 0, 0] == b_67a_exits[64:]
        and rep_67b_64["reply_window_len"] == 3
        and rep_67b_64["reply_exits"] == [0, 2, 0] == b_67b_exits[64:]
        and rep_67a_64["replies_digest"] == rep_67a_0["replies_digest"]
        and rep_67b_64["replies_digest"] == rep_67b_0["replies_digest"],
        f"F1 @64 mismatch: {rep_67a_64} vs {rep_67b_64}",
    )
    # Overflow-safe reply_offset=u32::MAX and boundary counts 63, 64, 65 + budget exhaustion beyond 64
    rep_67a_max = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "4294967295"], read_files=[(0, p_67a)])["json"]["value"]))
    require(rep_67a_max["reply_count"] == 67 and rep_67a_max["reply_window_len"] == 0 and rep_67a_max["reply_exits"] == [] and rep_67a_max["replies_digest"] == rep_67a_0["replies_digest"], f"F1 u32::MAX: {rep_67a_max}")
    for ncnt in (63, 64, 65):
        p_nc = sdir / f"ch4_cnt_{ncnt}.txt"
        p_nc.write_bytes(b"check\n" * (ncnt - 1) + b"bad\nquit\n")
        r_nc0 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "0"], read_files=[(0, p_nc)])["json"]["value"]))
        require(r_nc0["reply_count"] == ncnt and r_nc0["quit_seen"] is True and r_nc0["replies_digest"] == independent_digest2(bytes([0] * (ncnt - 1) + [2])), f"F1 cnt={ncnt}: {r_nc0}")
        if ncnt == 65:
            r_nc64 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "64", "64"], read_files=[(0, p_nc)])["json"]["value"]))
            require(r_nc64["reply_exits"] == [2] and r_nc64["reply_window_len"] == 1, f"F1 cnt=65 @64: {r_nc64}")

    # (a3) §F.2: Retain completed replies across later read/close failure (separately and together) at chunks 1, 4, 4096!
    f_f2_read = sdir / "ch4_f2_read_after6.fix"
    f_f2_read.write_text("slot=0\nbytes_hex=636865636b0a616263\nread_error=read_failed\nread_error_after=6\n", encoding="utf-8")
    f_f2_close = sdir / "ch4_f2_close_fail.fix"
    f_f2_close.write_text("slot=0\nbytes_hex=636865636b0a616263\nclose_error=close_failed\n", encoding="utf-8")
    f_f2_both = sdir / "ch4_f2_both_fail.fix"
    f_f2_both.write_text("slot=0\nbytes_hex=636865636b0a616263\nread_error=read_failed\nread_error_after=6\nclose_error=close_failed\n", encoding="utf-8")
    for cs in (1, 4, 4096):
        rep_f2r = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture=f_f2_read)["json"]["value"]))
        require(
            rep_f2r["ok_replies"] == 1
            and rep_f2r["reply_count"] == 1
            and rep_f2r["reply_exits"] == [0]
            and rep_f2r["last_exit"] == 0
            and rep_f2r["terminal_err"] is True
            and rep_f2r["terminal_status"] == "io_err"
            and rep_f2r["terminal_offset"] == 6
            and decode_enum(rep_f2r["io_fail"][1][0][1][0], "io_error") == "read_failed",
            f"F2 read_after_6 cs={cs}: {rep_f2r}",
        )
        rep_f2c = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture=f_f2_close)["json"]["value"]))
        require(
            rep_f2c["ok_replies"] == 1
            and rep_f2c["recoverable_errors"] == 1
            and rep_f2c["reply_count"] == 2
            and rep_f2c["reply_exits"] == [0, 2]
            and rep_f2c["last_exit"] == 2
            and rep_f2c["terminal_err"] is True
            and rep_f2c["terminal_status"] == "io_err"
            and rep_f2c["terminal_offset"] == 9
            and decode_enum(rep_f2c["io_fail"][1][0][1][0], "io_error") == "close_failed",
            f"F2 close_fail cs={cs}: {rep_f2c}",
        )
        rep_f2b = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", str(cs), "0"], io_fixture=f_f2_both)["json"]["value"]))
        b_prim, b_sec, _ = rep_f2b["io_fail"][1][0][1]
        require(
            rep_f2b["ok_replies"] == 1
            and rep_f2b["reply_count"] == 1
            and rep_f2b["reply_exits"] == [0]
            and rep_f2b["terminal_offset"] == 6
            and decode_enum(b_prim, "io_error") == "read_failed"
            and b_sec[0] == "some"
            and decode_enum(b_sec[1][0], "io_error") == "close_failed",
            f"F2 both_fail cs={cs}: {rep_f2b}",
        )

    # (a4) §F.3: Request-length vs UTF-8 precedence matching B + terminal reset verification!
    for f3_nm, f3_bytes, b_msg_sub, exp_st, exp_off in (
        ("ff_first_65536", b"\xff" + b"x" * 65535 + b"\n", "exceeds 65535 bytes", "limit_exceeded", 65535),
        ("ff_last_65536", b"x" * 65535 + b"\xff\n", "exceeds 65535 bytes", "limit_exceeded", 65535),
        ("u8_only_65535", b"x" * 65534 + b"\xff\n", "must be UTF-8", "bad_utf8", 65534),
        ("len_only_65536", b"x" * 65536 + b"\n", "exceeds 65535 bytes", "limit_exceeded", 65535),
        ("u8_crlf_65535", b"\xff" + b"x" * 65534 + b"\r\n", "must be UTF-8", "bad_utf8", 0),
        ("u8_bare_cr_eof_65536", b"\xff" + b"x" * 65534 + b"\r", "exceeds 65535 bytes", "limit_exceeded", 65535),
    ):
        p_f3 = sdir / f"ch4_f3_{f3_nm}.txt"
        p_f3.write_bytes(f3_bytes)
        b_f3 = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=b"check\n" + f3_bytes + b"check\n")
        b_f3_lines = [json.loads(l) for l in b_f3.stdout_text.splitlines() if l.strip()]
        require(
            b_f3.exit_code == 2
            and len(b_f3_lines) == 2
            and b_f3_lines[0]["exit"] == 0
            and b_f3_lines[1]["exit"] == 2
            and b_msg_sub in b_f3_lines[1]["message"]
            and b_f3_lines[1]["reused"] == {"parsed": 0, "checked": 0, "tests": 0, "binary": False}
            and "source_id" not in b_f3_lines[1],
            f"F3 B {f3_nm}: {b_f3_lines}",
        )
        for cs in (1, 4096):
            routes = ("interp", "O0", "O2") if cs == 4096 else ("O2",)
            rep_f3 = decode_session_report(
                parse_pepola_value(
                    r.run_entry_routes("read_session_stream", ["0", "65535", "200000", str(cs), "0"], routes=routes, read_files=[(0, p_f3)], fuel=80_000_000)["json"]["value"]
                )
            )
            require(
                rep_f3["terminal_err"] is True
                and rep_f3["terminal_status"] == exp_st
                and rep_f3["terminal_offset"] == exp_off
                and rep_f3["reply_count"] == 0,
                f"F3 P {f3_nm} cs={cs}: {rep_f3}",
            )

    # (b) Stream budget exhaustion vs oversized individual request: chunk-size-independent exact offset 4000 (and 666 completed replies > 64)!
    p_many = sdir / "ch4_many.txt"
    p_many.write_bytes(b"check\n" * 1000)
    many_reports = []
    for cs in (1, 7, 64, 4096):
        routes = ("interp", "O0", "O2") if cs in (1, 4096) else ("O2",)
        rep_m = decode_session_report(
            parse_pepola_value(
                r.run_entry_routes("read_session_stream", ["0", "65535", "4000", str(cs), "0"], routes=routes, read_files=[(0, p_many)], fuel=50_000_000)["json"]["value"]
            )
        )
        require(
            rep_m["terminal_err"] is True
            and rep_m["terminal_status"] == "stream_budget_exceeded"
            and rep_m["terminal_offset"] == 4000
            and rep_m["reply_count"] == 666,
            f"stream budget cs={cs}: {rep_m}",
        )
        many_reports.append(rep_m)
    require(all(x == many_reports[0] for x in many_reports), "chunk-size dependence on stream budget!")

    # (c) Pending bare CR boundary offsets (Finding 06!): aaaaa\rX\n & aaaaa\r at limit 5 -> offset 5; 65535 + \rX\n -> 65535; 65535 + \r\nquit\n -> ok!
    for nm, data, lim, exp_term, exp_off in (
        ("cr_mid_5", b"aaaaa\rX\n", 5, True, 5),
        ("cr_eof_5", b"aaaaa\r", 5, True, 5),
        ("crlf_ok_5", b"aaaaa\r\nquit\n", 5, False, 0),
        ("cr_mid_65535", b"a" * 65535 + b"\rX\n", 65535, True, 65535),
        ("crlf_ok_65535", b"a" * 65535 + b"\r\nquit\n", 65535, False, 0),
        ("over_65536", b"a" * 65536 + b"\r\n", 65535, True, 65535),
    ):
        pf = sdir / f"ch4_{nm}.txt"
        pf.write_bytes(data)
        cs_list = (1, 6, 4096) if lim == 5 else (4096,)
        for cs in cs_list:
            rep_cr = decode_session_report(
                parse_pepola_value(
                    r.run_entry_routes("read_session_stream", ["0", str(lim), "262144", str(cs), "0"], read_files=[(0, pf)], fuel=50_000_000)["json"]["value"]
                )
            )
            require(rep_cr["terminal_err"] is exp_term, f"{nm} cs={cs}: {rep_cr}")
            if exp_term:
                require(rep_cr["terminal_status"] == "limit_exceeded" and rep_cr["terminal_offset"] == exp_off, f"{nm} cs={cs}: {rep_cr}")
            else:
                require(rep_cr["quit_seen"] is True and rep_cr["recoverable_errors"] == 1, f"{nm} cs={cs}: {rep_cr}")

    # (d) Finding 07: Unknown option --resouXXXXXXXXX vs disallowed --resource-trace, PLUS actual run requests with disallowed flags, compared in order against B!
    p_unk = sdir / "ch4_unknown_vs_disallowed.txt"
    unk_stream = b"check\t--resouXXXXXXXXX\ncheck\t--resource-trace\nquit\n"
    p_unk.write_bytes(unk_stream)
    b_unk = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=unk_stream)
    b_unk_exits = [json.loads(ln)["exit"] for ln in b_unk.stdout_text.splitlines() if ln.strip()]
    require(b_unk.exit_code == 0 and b_unk_exits == [2, 2], f"B unk: {b_unk_exits}")
    rep_unk = decode_session_report(
        parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "256", "65535", "5", "0"], read_files=[(0, p_unk)])["json"]["value"])
    )
    require(
        rep_unk["ok_replies"] == 0
        and rep_unk["recoverable_errors"] == 2
        and rep_unk["unknown_flags"] == 1
        and rep_unk["disallowed_flags"] == 1
        and rep_unk["reply_exits"] == [2, 2] == b_unk_exits
        and rep_unk["quit_seen"] is True,
        f"P unk: {rep_unk}",
    )

    run_dis_stream = b"run\t--stdin\nrun\t--trace\t--\t7\nrun\t--resource-trace\t--\t7\ncheck\nquit\n"
    p_rdis = sdir / "ch4_run_disallowed.txt"
    p_rdis.write_bytes(run_dis_stream)
    b_rdis = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=run_dis_stream)
    b_rdis_exits = [json.loads(ln)["exit"] for ln in b_rdis.stdout_text.splitlines() if ln.strip()]
    require(b_rdis.exit_code == 0 and b_rdis_exits == [2, 2, 2, 0], f"B run disallowed: {b_rdis_exits}")
    rep_rdis = decode_session_report(
        parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "7", "0"], read_files=[(0, p_rdis)])["json"]["value"])
    )
    require(
        rep_rdis["reply_exits"] == [2, 2, 2, 0] == b_rdis_exits
        and rep_rdis["disallowed_flags"] == 3
        and rep_rdis["ok_replies"] == 1
        and rep_rdis["quit_seen"] is True,
        f"P run disallowed: {rep_rdis}",
    )

    # Per-command option allowlist, duplicate flag rejection, and required flags (check --entry requires --native, build requires -o)
    per_cmd_stream = (
        b"check\t--fuel\t10\n"
        b"check\t--path\t[0]\n"
        b"check\t--json\t--json\n"
        b"test\t--native\n"
        b"check\t--entry\tmain\n"
        b"build\n"
        b"run\t--\t7\n"
        b"check\t--native\t--entry\tmain\n"
        b"quit\n"
    )
    p_pcmd = sdir / "ch4_per_cmd_opts.txt"
    p_pcmd.write_bytes(per_cmd_stream)
    b_pcmd = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=per_cmd_stream)
    b_pcmd_exits = [json.loads(ln)["exit"] for ln in b_pcmd.stdout_text.splitlines() if ln.strip()]
    require(b_pcmd.exit_code == 0 and b_pcmd_exits == [2, 2, 2, 2, 2, 2, 0, 0], f"B per-cmd: {b_pcmd_exits}")
    rep_pcmd = decode_session_report(
        parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "7", "0"], read_files=[(0, p_pcmd)])["json"]["value"])
    )
    require(rep_pcmd["reply_exits"] == b_pcmd_exits and rep_pcmd["quit_seen"] is True, f"P per-cmd: {rep_pcmd}")

    # Mixed stream + unterminated EOF + terminal UTF-8 + B empty EOF + zero reuse + restart
    sess_mixed = b"check\r\nbad\ncheck\t--stdin\ncheck\t--trace\ncheck\t--resource-trace\ncheck\rfoo\ncheck\nquit\n"
    p_mix = sdir / "ch4_mixed.txt"
    p_mix.write_bytes(sess_mixed)
    b_mix = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=sess_mixed)
    b_mix_exits = [json.loads(ln)["exit"] for ln in b_mix.stdout_text.splitlines() if ln.strip()]
    require(b_mix.exit_code == 0 and b_mix_exits == [0, 2, 2, 2, 2, 2, 0], f"B mix: {b_mix_exits}")
    for cs in (1, 17, 4096):
        rep_mix = decode_session_report(
            parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", str(cs), "0"], read_files=[(0, p_mix)])["json"]["value"])
        )
        require(rep_mix["reply_exits"] == b_mix_exits and rep_mix["bare_cr_seen"] == 1 and rep_mix["quit_seen"] is True, f"P mix cs={cs}: {rep_mix}")

    p_seof = sdir / "ch4_unterm.txt"
    p_seof.write_bytes(b"check")
    rep_seof = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "2", "0"], read_files=[(0, p_seof)])["json"]["value"]))
    require(rep_seof["reply_exits"] == [0] and rep_seof["terminal_err"] is False, f"P unterm: {rep_seof}")

    p_su8 = sdir / "ch4_badutf8.txt"
    p_su8.write_bytes(b"check\n\xff\n")
    rep_su8 = decode_session_report(parse_pepola_value(r.run_entry_routes("read_session_stream", ["0", "65535", "65535", "3", "0"], read_files=[(0, p_su8)])["json"]["value"]))
    require(rep_su8["terminal_err"] is True and rep_su8["terminal_status"] == "bad_utf8" and rep_su8["terminal_offset"] == 6 and rep_su8["reply_exits"] == [0], f"P u8: {rep_su8}")

    b_s_over = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=b"check\n" + b"a" * 65536 + b"\n")
    so_lines = [json.loads(l) for l in b_s_over.stdout_text.splitlines() if l.strip()]
    require(b_s_over.exit_code == 2 and len(so_lines) == 2 and so_lines[1]["reused"] == {"parsed": 0, "checked": 0, "tests": 0, "binary": False} and "source_id" not in so_lines[1], f"B over: {so_lines}")

    b_s_u8 = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=b"check\n\xff\n")
    su_lines = [json.loads(l) for l in b_s_u8.stdout_text.splitlines() if l.strip()]
    require(b_s_u8.exit_code == 2 and len(su_lines) == 2 and su_lines[1]["exit"] == 2 and "source_id" not in su_lines[1], f"B u8: {su_lines}")
    b_s_empty = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=b"")
    require(b_s_empty.exit_code == 0 and b_s_empty.stdout == b"", "B empty EOF")
    b_s_restart = r.logged_run([str(r.compiler), "session", str(p_u32)], stdin_bytes=b"check\n")
    require(b_s_restart.exit_code == 0 and json.loads(b_s_restart.stdout_text)["ok"] is True, "B restart")

    # (e) Interactive B session timely-flushing proof (Finding 07 + §H4): bounded wall-clock deadline I/O, stderr drain, reaping & raw-log capture!
    interactive_exits: list[int] = []
    inter_cmd = [str(r.compiler), "session", str(p_u32)]
    inter_t0 = time.monotonic()
    inter_deadline = inter_t0 + 20.0
    inter_exchange: list[dict[str, Any]] = []
    inter_stdout_all = bytearray()
    inter_stderr_all = b""
    inter_stdin_all = bytearray()
    inter_timed_out = False
    inter_rc = -1
    inter_cause = "unknown"
    with subprocess.Popen(inter_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as sp:
        require(sp.stdin is not None and sp.stdout is not None and sp.stderr is not None, "pipes missing")
        carry = bytearray()
        try:
            for req_bytes, exp_exit in ((b"bad\n", 2), (b"check\n", 0)):
                sp.stdin.write(req_bytes)
                sp.stdin.flush()
                inter_stdin_all.extend(req_bytes)
                line, tout = read_line_with_deadline(sp.stdout.fileno(), min(inter_deadline, time.monotonic() + 10.0), carry)
                if tout:
                    inter_timed_out = True
                    break
                inter_stdout_all.extend(line)
                require(line.endswith(b"\n"), f"incomplete interactive reply: {line!r}")
                obj = json.loads(line.decode("utf-8"))
                require(obj["exit"] == exp_exit, f"interactive exit {obj['exit']} != {exp_exit}")
                interactive_exits.append(obj["exit"])
                inter_exchange.append({"req": req_bytes.decode("utf-8"), "reply_exit": obj["exit"], "reply_bytes": len(line)})
            if not inter_timed_out:
                extra_ready = has_data_within_deadline(sp.stdout.fileno(), 0.05, carry)
                require(not extra_ready and not carry, "unexpected buffered reply before quit")
                sp.stdin.write(b"quit\n")
                sp.stdin.flush()
                inter_stdin_all.extend(b"quit\n")
                sp.stdin.close()
                tail_b, tail_tout = drain_fd_with_deadline(sp.stdout.fileno(), inter_deadline)
                inter_stdout_all.extend(tail_b)
                if tail_tout:
                    inter_timed_out = True
                err_b, err_tout = drain_fd_with_deadline(sp.stderr.fileno(), inter_deadline)
                inter_stderr_all = err_b
                if err_tout:
                    inter_timed_out = True
        finally:
            try:
                sp.stdin.close()
            except OSError:
                pass
            inter_rc, inter_cause = terminate_and_reap(sp)
            if not inter_stderr_all:
                try:
                    inter_stderr_all, _ = drain_fd_with_deadline(sp.stderr.fileno(), time.monotonic() + 1.0)
                except OSError:
                    pass
            release_fd_reader(sp.stdout.fileno())
            release_fd_reader(sp.stderr.fileno())
            sp.stdout.close()
            sp.stderr.close()
    r.log_custom_run(
        inter_cmd,
        route="host_b",
        exit_code=inter_rc,
        stdout=bytes(inter_stdout_all),
        stderr=inter_stderr_all,
        elapsed_s=time.monotonic() - inter_t0,
        timed_out=inter_timed_out,
        stdin_bytes=bytes(inter_stdin_all),
        input_files=[p_u32],
        termination_cause=inter_cause,
        exchange=inter_exchange,
        extra={"interactive_session": True},
    )
    require(not inter_timed_out and inter_rc == 0 and interactive_exits == [2, 0], f"interactive session failed: tout={inter_timed_out}, rc={inter_rc}, exits={interactive_exits}")

    r.record(
        "T7.3_ch4_session_requests",
        "T7",
        "PASS",
        {
            "chunk_independent_3x50k_exits": b_long_exits,
            "over_64_replies_67a_tail": rep_67a_64["reply_exits"],
            "over_64_replies_67b_tail": rep_67b_64["reply_exits"],
            "io_interruption_retained_exits": [0],
            "len_vs_utf8_precedence_verified": True,
            "stream_budget_exact_offset": 4000,
            "bare_cr_offsets_verified": [5, 65535],
            "unknown_and_disallowed_exits": b_unk_exits,
            "run_disallowed_exits": b_rdis_exits,
            "interactive_flushed_exits": interactive_exits,
        },
    )

    # --- T7.4 Channel 5: I/O fixtures — whole-frame framing, CR whitespace, & semantic validation (Finding 08 + §G) ---
    r.set_test_id("T7.4_ch5_io_fixtures")
    fix_head = b"slot=0\nbytes_hex=4142\n"
    fix_65535 = fix_head + b"#" + b"a" * (65535 - len(fix_head) - 2) + b"\n"
    require(len(fix_65535) == 65535, "fix_65535 length")

    fx_cases: list[tuple[str, bytes, str, bool, bool, int | None, str | None]] = [
        ("65535_ok", fix_65535, "ok", True, True, 0, None),
        ("slot0_valid", b"slot=0\n", "ok", True, True, 0, None),
        ("slot0_trailing_cr_eof", b"slot=0\r", "ok", True, True, 0, None),
        # §G valid CR whitespace controls (matching both B and native C pp_trim!)
        ("lead_cr_valid", b"\rslot=0\n", "ok", True, True, 0, None),
        ("key_cr_valid", b"slot\r=0\n", "ok", True, True, 0, None),
        ("val_cr_space_valid", b"slot=0\r \n", "ok", True, True, 0, None),
        ("val_double_cr_valid", b"slot=0\r\r", "ok", True, True, 0, None),
        ("comment_cr_valid", b"# a\rb\n", "ok", True, True, 0, None),
        ("slot_comment_cr_valid", b"slot=0\n#abc\rdef\n", "ok", True, True, 0, None),
        ("hex_cr_spaces_valid", b"slot=0\nbytes_hex=44\r  \n", "ok", True, True, 0, None),
        ("65536_over", fix_65535 + b"\n", "limit_exceeded", False, False, 4, "L001"),
        ("nul", b"slot=0\nbytes_hex=41\x00\n", "bad_control", False, False, 2, "input"),
        ("bad_utf8", b"slot=0\n# \xff\n", "bad_utf8", False, False, 2, "input"),
        # §G whole-frame precedence (size > NUL > UTF-8 before line semantics!)
        ("prec_slot8_then_nul", b"slot=8\n#\x00\n", "bad_control", False, False, 2, "input"),
        ("prec_slot8_then_ff", b"slot=8\n#\xff\n", "bad_utf8", False, False, 2, "input"),
        ("prec_slot8_then_65536", b"slot=8\n" + b" " * 65529, "limit_exceeded", False, False, 4, "L001"),
        ("missing_eq", b"slot=0\nnot_a_kv_line\n", "bad_syntax", False, False, 2, "input"),
        ("bare_cr_mid_val", b"slot=0\rbytes_hex=41\n", "bad_semantics", True, False, 2, "input"),
        ("cr_comment_after_val", b"slot=0\r # a\n", "bad_semantics", True, False, 2, "input"),
        ("cr_eq_after_val", b"slot=0\r=\n", "bad_semantics", True, False, 2, "input"),
        # Finding 08 semantic rejections (framing_ok=True, semantic_ok=False, status=bad_semantics!)
        ("slot8_oob", b"slot=8\n", "bad_semantics", True, False, 2, "input"),
        ("bad_hex", b"slot=0\nbytes_hex=XX\n", "bad_semantics", True, False, 2, "input"),
        ("odd_hex", b"slot=0\nbytes_hex=414\n", "bad_semantics", True, False, 2, "input"),
        ("no_preceding_slot", b"bytes_hex=41\n", "bad_semantics", True, False, 2, "input"),
        ("unknown_key", b"unknown=42\n", "bad_semantics", True, False, 2, "input"),
        ("fail_alloc_zero", b"fail_alloc_at=0\n", "bad_semantics", True, False, 2, "input"),
        ("bogus_read_err", b"slot=0\nread_error=bogus\n", "bad_semantics", True, False, 2, "input"),
        ("bad_bool", b"slot=0\ncancel_on_read=maybe\n", "bad_semantics", True, False, 2, "input"),
    ]
    fx_summary: dict[str, Any] = {}
    for name, body, exp_st, exp_fok, exp_sok, b_exp_exit, b_exp_code in fx_cases:
        pf = sdir / f"ch5_{name}.fix"
        pf.write_bytes(body)
        rep_fx = decode_fixture_report(
            parse_pepola_value(
                r.run_entry_routes("validate_fixture_channel", ["0", "4096"], read_files=[(0, pf)], fuel=50_000_000)["json"]["value"]
            )
        )
        require(
            rep_fx["status"] == exp_st and rep_fx["framing_ok"] is exp_fok and rep_fx["semantic_ok"] is exp_sok,
            f"ch5 {name}: {rep_fx}",
        )
        if b_exp_exit is not None:
            for route, cmd in (
                ("host_b", [str(r.compiler), "run", str(r.pep_path), "--entry", "read_transport", "--json", "--io-fixture", str(pf), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"]),
                ("native_O2", [str(r.binaries[("read_transport", 2)]), "--json", "--io-fixture", str(pf), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"]),
            ):
                rr = r.logged_run(cmd, route=route, input_files=[pf])
                require(rr.exit_code == b_exp_exit, f"ch5 {name} [{route}]: {rr.exit_code} {rr.stdout_text}")
                if b_exp_code is not None:
                    require(rr.json_stdout()["code"] == b_exp_code, f"ch5 {name} [{route}]: {rr.stdout_text}")
        fx_summary[name] = {"status": exp_st, "framing_ok": exp_fok, "semantic_ok": exp_sok}

    # Explicit route-differentiated NBSP control (Rust str::trim accepts U+00A0; native C pp_trim & PePoLa is_ws trim ASCII whitespace only)
    p_nbsp = sdir / "ch5_nbsp_route_diff.fix"
    p_nbsp.write_bytes(b"slot=0\xc2\xa0\n")
    rep_nbsp = decode_fixture_report(parse_pepola_value(r.run_entry_routes("validate_fixture_channel", ["0", "4096"], read_files=[(0, p_nbsp)])["json"]["value"]))
    require(rep_nbsp["status"] == "bad_semantics" and rep_nbsp["framing_ok"] is True and rep_nbsp["semantic_ok"] is False, f"nbsp P: {rep_nbsp}")
    rr_nbsp_b = r.logged_run([str(r.compiler), "run", str(r.pep_path), "--entry", "read_transport", "--json", "--io-fixture", str(p_nbsp), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], route="host_b", input_files=[p_nbsp])
    rr_nbsp_n = r.logged_run([str(r.binaries[("read_transport", 2)]), "--json", "--io-fixture", str(p_nbsp), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], route="native_O2", input_files=[p_nbsp])
    require(rr_nbsp_b.exit_code == 0 and rr_nbsp_n.exit_code == 2, f"nbsp route diff: B={rr_nbsp_b.exit_code}, native={rr_nbsp_n.exit_code}")
    fx_summary["nbsp_route_diff"] = {"pepola": "bad_semantics", "host_b_exit": 0, "native_O2_exit": 2}

    # Override precedence + absent fixture H001
    p_real_other = sdir / "ch5_real.bin"
    p_real_other.write_bytes(b"ZZZZZ")
    rep_ov = decode_transport_report(
        parse_pepola_value(
            r.run_entry_routes(
                "read_transport",
                ["0", "501", "origin_kind(local)", "16", "4", "4", "0", "0"],
                read_files=[(0, p_real_other)],
                io_fixture=sdir / "ch5_65535_ok.fix",
            )["json"]["value"]
        )
    )
    require(rep_ov["window"] == b"AB", f"fixture override failed: {rep_ov}")
    absent_fx = sdir / "does_not_exist.fix"
    for route, cmd in (
        ("host_b", [str(r.compiler), "run", str(r.pep_path), "--entry", "read_transport", "--json", "--io-fixture", str(absent_fx), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"]),
        ("native_O2", [str(r.binaries[("read_transport", 2)]), "--json", "--io-fixture", str(absent_fx), "--", "0", "1", "origin_kind(local)", "5", "1", "1", "0", "0"]),
    ):
        rr = r.logged_run(cmd, route=route)
        require(rr.exit_code == 5 and rr.json_stdout()["code"] == "H001", f"absent fixture [{route}]: {rr.stdout_text}")
    r.record("T7.4_ch5_io_fixtures", "T7", "PASS", {"override_verified": True, "cases": fx_summary})

    # --- T7.5 Channel 6: Replies, plain fix, broken pipes (pre-launch, mid-stream, isolated flush), route error order (Finding 08 + §H4) ---
    r.set_test_id("T7.5_ch6_replies_broken_pipe_route_order")
    p_fix_ok = sdir / "ch6_fix_ok.pep"
    p_fix_ok.write_bytes(b"fn main()->u32!{}=add(1,2)")
    b_fix_ok = r.logged_run([str(r.compiler), "fix", str(p_fix_ok)], input_files=[p_fix_ok])
    require(b_fix_ok.exit_code == 0 and b_fix_ok.stdout == b"fn main()->u32!{}=add(1,2)", f"plain fix ok: {b_fix_ok.stdout!r}")
    p_fix_rep = sdir / "ch6_fix_rep.pep"
    p_fix_rep.write_bytes(b"fn main(n:u32)->u32!{}=add(m,1)")
    b_fix_rep = r.logged_run([str(r.compiler), "fix", str(p_fix_rep)], input_files=[p_fix_rep])
    require(b_fix_rep.exit_code == 0 and b_fix_rep.stdout == b"fn main(n:u32)->u32!{}=add(n,1)", f"plain fix rep: {b_fix_rep.stdout!r}")

    def run_to_proven_closed_stdout(
        cmd: list[str],
        *,
        route: str = "host_b",
        input_files: list[Path] | None = None,
        label: str = "closed_stdout",
    ) -> int:
        wr = closed_pipe_write_fd()
        t0 = time.monotonic()
        timed_out = False
        stderr_b = b""
        rc = -1
        cause = "exited"
        try:
            proc = subprocess.run(cmd, stdout=wr, stderr=subprocess.PIPE, timeout=30.0, check=False)
            rc = proc.returncode
            stderr_b = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            cause = "timed_out"
            stderr_b = exc.stderr if isinstance(exc.stderr, bytes) else (exc.stderr or "").encode("utf-8", errors="replace")
        finally:
            os.close(wr)
        r.log_custom_run(
            cmd,
            route=route,
            exit_code=rc,
            stdout=b"",
            stderr=stderr_b,
            elapsed_s=time.monotonic() - t0,
            timed_out=timed_out,
            input_files=input_files,
            termination_cause=cause,
            extra={"pipe_check": label},
        )
        require(not timed_out, f"closed stdout check {label} timed out")
        return rc

    # 1. Pre-launch closed pipe on newline-terminated JSON reply (hits write_all on Rust LineWriter)
    ex_broken_interp = run_to_proven_closed_stdout(
        [str(r.compiler), "run", str(ROOT / "examples" / "previous.pep"), "--json", "--", "1"],
        route="host_b",
        input_files=[ROOT / "examples" / "previous.pep"],
        label="prelaunch_closed_interp",
    )
    require(ex_broken_interp == 5, f"broken interp stdout exit {ex_broken_interp} != 5")

    # 2. Mid-reply broken pipe (>160 KiB emit-c exceeds OS pipe buffer; read 64 B under deadline first!)
    mid_cmd = [str(r.compiler), "emit-c", str(r.pep_path), "--entry", "analyze_source"]
    mid_t0 = time.monotonic()
    mid_deadline = mid_t0 + 30.0
    mid_first64 = b""
    mid_stderr = b""
    mid_timed_out = False
    mid_rc = -1
    mid_cause = "unknown"
    with subprocess.Popen(mid_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc_long:
        require(proc_long.stdout is not None and proc_long.stderr is not None, "emit-c pipes")
        try:
            mid_first64, tout64 = read_exact_with_deadline(proc_long.stdout.fileno(), 64, mid_deadline)
            if tout64:
                mid_timed_out = True
            release_fd_reader(proc_long.stdout.fileno())
            proc_long.stdout.close()
            mid_stderr, tout_err = drain_fd_with_deadline(proc_long.stderr.fileno(), mid_deadline)
            if tout_err:
                mid_timed_out = True
        finally:
            try:
                release_fd_reader(proc_long.stdout.fileno())
            except (OSError, ValueError):
                pass
            try:
                proc_long.stdout.close()
            except OSError:
                pass
            mid_rc, mid_cause = terminate_and_reap(proc_long, grace_s=10.0)
            try:
                release_fd_reader(proc_long.stderr.fileno())
            except (OSError, ValueError):
                pass
            proc_long.stderr.close()
    r.log_custom_run(
        mid_cmd,
        route="host_b",
        exit_code=mid_rc,
        stdout=mid_first64,
        stderr=mid_stderr,
        elapsed_s=time.monotonic() - mid_t0,
        timed_out=mid_timed_out,
        input_files=[r.pep_path],
        termination_cause=mid_cause,
        extra={"pipe_check": "mid_stream_emit_c", "initial_bytes_read": len(mid_first64)},
    )
    require(not mid_timed_out and len(mid_first64) == 64 and mid_rc == 5, f"mid-stream broken stdout: tout={mid_timed_out}, n={len(mid_first64)}, rc={mid_rc}")
    ex_broken_mid = mid_rc

    # 3. Isolated final-flush checks (honestly labeled — B has no kernel-level flush-injection hook):
    #    (a) 26 B newline-free `B fix` buffers inside Rust 1024 B LineWriter during write_all; EPIPE occurs on .flush() -> exit 5
    ex_flush_fix_b = run_to_proven_closed_stdout(
        [str(r.compiler), "fix", str(p_fix_ok)],
        route="host_b",
        input_files=[p_fix_ok],
        label="isolated_linewriter_fix",
    )
    require(ex_flush_fix_b == 5, f"newline-free fix flush exit {ex_flush_fix_b} != 5")
    #    (b) Short native JSON reply on pipe uses libc _IOFBF; EPIPE occurs on fflush(stdout) in native/arguments.c -> exit 5
    ex_flush_native = run_to_proven_closed_stdout(
        [str(u32_bin), "--json", "--", "7"],
        route="native_O2",
        label="isolated_native_iofbf",
    )
    require(ex_flush_native == 5, f"native _IOFBF flush exit {ex_flush_native} != 5")
    #    (c) Live B session: reply 1 flushes cleanly under deadline, then reader closes stdout, reply 2 fails -> exit 5
    sp2_cmd = [str(r.compiler), "session", str(p_u32)]
    sp2_t0 = time.monotonic()
    sp2_deadline = sp2_t0 + 20.0
    sp2_rep1 = b""
    sp2_stderr = b""
    sp2_timed_out = False
    sp2_rc = -1
    sp2_cause = "unknown"
    with subprocess.Popen(sp2_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as sp2:
        require(sp2.stdin is not None and sp2.stdout is not None and sp2.stderr is not None, "session pipes")
        carry2 = bytearray()
        try:
            sp2.stdin.write(b"check\n")
            sp2.stdin.flush()
            sp2_rep1, tout1 = read_line_with_deadline(sp2.stdout.fileno(), min(sp2_deadline, time.monotonic() + 10.0), carry2)
            if tout1:
                sp2_timed_out = True
            else:
                require(json.loads(sp2_rep1.decode("utf-8"))["exit"] == 0, f"session reply 1 failed: {sp2_rep1!r}")
                release_fd_reader(sp2.stdout.fileno())
                sp2.stdout.close()
                try:
                    sp2.stdin.write(b"check\n")
                    sp2.stdin.flush()
                    sp2.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
                sp2_stderr, tout_e2 = drain_fd_with_deadline(sp2.stderr.fileno(), sp2_deadline)
                if tout_e2:
                    sp2_timed_out = True
        finally:
            try:
                sp2.stdin.close()
            except OSError:
                pass
            try:
                release_fd_reader(sp2.stdout.fileno())
            except (OSError, ValueError):
                pass
            try:
                sp2.stdout.close()
            except OSError:
                pass
            sp2_rc, sp2_cause = terminate_and_reap(sp2, grace_s=5.0)
            try:
                release_fd_reader(sp2.stderr.fileno())
            except (OSError, ValueError):
                pass
            sp2.stderr.close()
    r.log_custom_run(
        sp2_cmd,
        route="host_b",
        exit_code=sp2_rc,
        stdout=sp2_rep1,
        stderr=sp2_stderr,
        elapsed_s=time.monotonic() - sp2_t0,
        timed_out=sp2_timed_out,
        stdin_bytes=b"check\ncheck\n",
        input_files=[p_u32],
        termination_cause=sp2_cause,
        extra={"pipe_check": "session_reply2_broken_pipe"},
    )
    require(not sp2_timed_out and sp2_rc == 5, f"session reply 2 broken pipe: tout={sp2_timed_out}, rc={sp2_rc}")
    ex_sess_reply2 = sp2_rc

    # 4. Route error order: invalid arg 'x' + absent fixture -> interpreter exit 2 ('input'), native exit 5 ('H001')
    absent_fx6 = sdir / "ch6_absent.fix"
    r_ord_i = r.logged_run([str(r.compiler), "run", str(r.pep_path), "--entry", "read_transport", "--json", "--io-fixture", str(absent_fx6), "--", "x", "1", "origin_kind(local)", "5", "1", "1", "0", "0"])
    r_ord_n = r.logged_run([str(r.binaries[("read_transport", 2)]), "--json", "--io-fixture", str(absent_fx6), "--", "x", "1", "origin_kind(local)", "5", "1", "1", "0", "0"], route="native_O2")
    require(r_ord_i.exit_code == 2 and r_ord_i.json_stdout()["code"] == "input", f"route order interp: {r_ord_i.stdout_text}")
    require(r_ord_n.exit_code == 5 and r_ord_n.json_stdout()["code"] == "H001", f"route order native: {r_ord_n.stdout_text}")
    r.record(
        "T7.5_ch6_replies_broken_pipe_route_order",
        "T7",
        "PASS",
        {
            "plain_fix_exact_no_newline": True,
            "broken_stdout_prelaunch_interp_exit": ex_broken_interp,
            "broken_stdout_mid_stream_exit": ex_broken_mid,
            "flush_isolated_linewriter_fix_exit": ex_flush_fix_b,
            "flush_isolated_native_iofbf_exit": ex_flush_native,
            "session_reply2_broken_pipe_exit": ex_sess_reply2,
            "route_order_interp": {"exit": r_ord_i.exit_code, "code": "input"},
            "route_order_native": {"exit": r_ord_n.exit_code, "code": "H001"},
            "host_only_observation_note": "Frozen B has no kernel-level flush-error injection hook; final flush is isolated via Rust 1024 B LineWriter newline-free buffering, C libc _IOFBF pipe buffering, and post-reply-1 session pipe closure.",
        },
    )

    # --- T7.6 Channel 7: Trace records, truncation order, routing, broken stderr H001 retaining L001 cause ---
    r.set_test_id("T7.6_ch7_trace_records_and_routing")
    p_600 = sdir / "ch7_alloc600.pep"
    p_600.write_text("module m\nfn main()->u32!{alloc}=fold(600,i,acc,0,res(buf_new(1),b,add(acc,1),e,acc))\n", encoding="utf-8")
    b_600 = r.logged_run([str(r.compiler), "run", str(p_600), "--trace", "--resource-trace", "--json"], input_files=[p_600])
    require(b_600.exit_code == 0 and b_600.json_stdout()["value"] == "600", f"ch7 600: {b_600.stdout_text}")
    err_objs = [json.loads(l) for l in b_600.stderr_text.splitlines() if l.strip()]
    exec_indices = [i for i, o in enumerate(err_objs) if o.get("event") not in RESOURCE_EVENTS and o.get("event") != "truncated"]
    trunc_indices = [i for i, o in enumerate(err_objs) if o.get("event") == "truncated"]
    res_indices = [i for i, o in enumerate(err_objs) if o.get("event") in RESOURCE_EVENTS]
    require(len(exec_indices) == 1024 and len(trunc_indices) == 1 and len(res_indices) == 1200, f"counts: {len(exec_indices)}, {len(trunc_indices)}, {len(res_indices)}")
    require(max(exec_indices) < trunc_indices[0] < min(res_indices), "trace section ordering violated")
    verify_resource_conservation(b_600.stderr_text)

    prev_pep = ROOT / "examples" / "previous.pep"
    tr_only = r.logged_run([str(r.compiler), "run", str(prev_pep), "--fuel", "7", "--trace", "--", "1"], input_files=[prev_pep])
    tr_json = r.logged_run([str(r.compiler), "run", str(prev_pep), "--fuel", "7", "--trace", "--json", "--", "1"], input_files=[prev_pep])
    rt_only = r.logged_run([str(r.compiler), "run", str(prev_pep), "--fuel", "7", "--resource-trace", "--", "1"], input_files=[prev_pep])
    require(tr_only.exit_code == 4 and tr_only.stdout == b"" and '"code":"L001"' in tr_only.stderr_text, "tr_only")
    require(tr_json.exit_code == 4 and tr_json.json_stdout()["code"] == "L001" and len(tr_json.stderr_text.splitlines()) >= 1, "tr_json")
    require(rt_only.exit_code == 4 and rt_only.stdout == b"" and "L001" in rt_only.stderr_text and not rt_only.stderr_text.lstrip().startswith("{"), "rt_only")

    tbe_cmd = [str(r.compiler), "run", str(prev_pep), "--fuel", "7", "--trace", "--json", "--", "1"]
    wr_e = closed_pipe_write_fd()
    tbe_t0 = time.monotonic()
    try:
        tr_broken_err = subprocess.run(tbe_cmd, stdout=subprocess.PIPE, stderr=wr_e, timeout=30.0, check=False)
    finally:
        os.close(wr_e)
    r.log_custom_run(
        tbe_cmd,
        route="host_b",
        exit_code=tr_broken_err.returncode,
        stdout=tr_broken_err.stdout,
        stderr=b"",
        elapsed_s=time.monotonic() - tbe_t0,
        input_files=[prev_pep],
        extra={"pipe_check": "broken_stderr_h001"},
    )
    require(tr_broken_err.returncode == 5, f"broken stderr rc={tr_broken_err.returncode}")
    tbe_j = json.loads(tr_broken_err.stdout.decode("utf-8"))
    require(tbe_j["code"] == "H001" and tbe_j["stage"] == "trace" and tbe_j["cause"]["code"] == "L001" and tbe_j["cause"]["steps"] == 7, f"broken stderr json: {tbe_j}")

    r.record(
        "T7.6_ch7_trace_records_and_routing",
        "T7",
        "PASS",
        {
            "exec_events": 1024,
            "truncation_markers": 1,
            "resource_events": 1200,
            "order_exec_trunc_res": True,
            "seven_step_routing_all_exit_4": True,
            "trace_write_fail_h001_retains_l001_cause": True,
        },
    )


# ---------------------------------------------------------------------------
# Suite T8: Documented Phase 5 B capability boundaries (L1 & L2)
# ---------------------------------------------------------------------------


def suite_t8_b_limitations(r: R2Runner) -> None:
    sdir = r.suite_dir("t8")
    r.set_test_id("T8.1_documented_b_limitations")

    p_slot8 = sdir / "lim_slot8.pep"
    p_slot8.write_text("module m\nfn main()->result(u32,io_failure)!{io}=using_file(8,f,ok(1))\n", encoding="utf-8")
    b_slot8_run = r.logged_run([str(r.compiler), "run", str(p_slot8), "--json"], input_files=[p_slot8])
    require(b_slot8_run.exit_code == 0 and "open_denied" in b_slot8_run.json_stdout()["value"], f"slot8 run: {b_slot8_run.stdout_text}")
    b_slot8_cli = r.logged_run([str(r.compiler), "run", str(p_slot8), "--read-file", f"8={p_slot8}", "--json"], input_files=[p_slot8])
    require(b_slot8_cli.exit_code == 2 and b_slot8_cli.json_stdout()["code"] == "usage", f"slot8 cli: {b_slot8_cli.stdout_text}")

    p_buf_arg = sdir / "lim_buf_arg.pep"
    p_buf_arg.write_text("module m\nfn main(b:byte_buf)->u32!{}=0\n", encoding="utf-8")
    b_ba = r.logged_run([str(r.compiler), "run", str(p_buf_arg), "--json", "--", "byte_buf(0)"], input_files=[p_buf_arg])
    require(b_ba.exit_code == 2 and b_ba.json_stdout()["code"] == "input", f"buf arg: {b_ba.stdout_text}")

    p_buf_ret = sdir / "lim_buf_ret.pep"
    p_buf_ret.write_text("module m\nfn main()->result(byte_buf,io_error)!{alloc}=buf_new(5)\n", encoding="utf-8")
    b_br = r.logged_run([str(r.compiler), "run", str(p_buf_ret), "--json"], input_files=[p_buf_ret])
    require(b_br.exit_code == 0 and "byte_buf(" in b_br.json_stdout()["value"], f"buf ret: {b_br.stdout_text}")

    r.record(
        "T8.1_documented_b_limitations",
        "T8",
        "PASS",
        {
            "L1_slot8_open_denied": b_slot8_run.json_stdout()["value"],
            "L1_cli_slot8_usage": b_slot8_cli.json_stdout()["message"],
            "L2_byte_buf_cli_arg_rejected": b_ba.json_stdout()["message"],
            "L2_byte_buf_return_opaque_handle": b_br.json_stdout()["value"],
        },
    )


# ---------------------------------------------------------------------------
# Suite T9 (Finding 09): 100% self-contained planted negative controls across ALL 3 routes!
# ---------------------------------------------------------------------------


def suite_t9_negative_controls(r: R2Runner) -> None:
    sdir = r.suite_dir("t9")
    r.set_test_id("T9.1_planted_negative_controls_and_restore")

    # T9 creates ALL of its own fixtures (ZERO dependencies on T1..T8!)
    ex2 = 'module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'.encode("utf-8")
    five = bytes.fromhex("41 00 E2 82 AC")
    six = five + b"!"
    valid_wire = pack_framed_wire([(1, 7, 42, 0, 3, five[:3]), (1, 7, 42, 3, 2, five[3:]), (2, 7, 42, 5, 5, b"")])
    stale_src = b"fn main(n:u32)->u32!{}=add(n,2)\n"

    p_ex2 = sdir / "nc_ex2.pep"
    p_six = sdir / "nc_six.bin"
    p_wire = sdir / "nc_valid.wire"
    p_stale = sdir / "nc_stale.pep"
    p_bef = sdir / "nc_bef1.txt"
    p_rep = sdir / "nc_rep2.txt"
    p_dep_main = sdir / "nc_dep_main.pep"
    p_ex2.write_bytes(ex2)
    p_six.write_bytes(six)
    p_wire.write_bytes(valid_wire)
    p_stale.write_bytes(stale_src)
    p_bef.write_bytes(b"1")
    p_rep.write_bytes(b"2")
    p_dep_main.write_bytes(b"module m\nfn main()->u32!{}=0\n")
    dep_files = [(0, p_dep_main)]
    for k in range(1, 8):
        dk = sdir / f"nc_dep{k}.pep"
        dk.write_bytes(f"module d{k}\nfn f{k}()->u32!{{}}=1\n".encode())
        dep_files.append((k, dk))

    orig_core = R2_CORE_PEP.read_text(encoding="utf-8")
    orig_chan = R2_CHANNELS_PEP.read_text(encoding="utf-8")
    orig_main = R2_PEP.read_text(encoding="utf-8")
    nc_summary: dict[str, Any] = {}

    def run_mutant_all_routes(
        mut_name: str,
        target_mod: str,
        old_substr: str,
        new_substr: str,
        entry: str,
        args: list[str],
        read_files: list[tuple[int, Path]],
        check_buggy: Any,
    ) -> dict[str, Any]:
        mdir = sdir / f"mutant_{mut_name}"
        if mdir.exists():
            shutil.rmtree(mdir)
        mdir.mkdir(parents=True)
        sources = {
            "r2_core.pep": orig_core,
            "r2_channels.pep": orig_chan,
            "r2_reader.pep": orig_main,
        }
        require(old_substr in sources[target_mod], f"mutant {mut_name}: target snippet not found in {target_mod}")
        sources[target_mod] = sources[target_mod].replace(old_substr, new_substr, 1)
        for fn, body in sources.items():
            (mdir / fn).write_text(body, encoding="utf-8")
        m_entry_pep = mdir / "r2_reader.pep"

        # Compile mutant at -O0 and -O2 — a broken build NEVER counts as catching a behavioral defect!
        bins: dict[str, Path] = {}
        for opt in (0, 2):
            mb = mdir / native_exe_name(f"{entry}-O{opt}", host_system=r.host_system)
            bres = r.logged_run(
                [str(r.compiler), "build", str(m_entry_pep), "--entry", entry, "--target", "host", "--opt", str(opt), "-o", str(mb), "--json"],
                route=f"mutant-{mut_name}-build-O{opt}",
                input_files=[m_entry_pep],
            )
            require(bres.exit_code == 0, f"mutant {mut_name} failed to build -O{opt}: {bres.stdout_text} {bres.stderr_text}")
            bins[f"O{opt}"] = mb

        flags = ["--json"]
        in_paths = [m_entry_pep]
        for sl, fp in read_files:
            flags += ["--read-file", f"{sl}={fp}"]
            in_paths.append(fp)

        observed: dict[str, Any] = {}
        first_val: str | None = None
        for route, cmd in (
            ("interp", [str(r.compiler), "run", str(m_entry_pep), "--entry", entry] + flags + ["--"] + args),
            ("O0", [str(bins["O0"])] + flags + ["--"] + args),
            ("O2", [str(bins["O2"])] + flags + ["--"] + args),
        ):
            rr = r.logged_run(cmd, route=f"mutant-{mut_name}-{route}", input_files=in_paths)
            require(rr.exit_code == 0, f"mutant {mut_name} [{route}] failed unexpectedly: {rr.stdout_text}")
            j = rr.json_stdout()
            val_str = j["value"]
            if first_val is None:
                first_val = val_str
            else:
                require(val_str == first_val, f"mutant {mut_name} route parity failed on {route}")
            parsed = parse_pepola_value(val_str)
            observed[route] = check_buggy(parsed)
        return {"caught_routes": ["interp", "O0", "O2"], "buggy_observation": observed["O2"]}

    # NC1: Character-counting column bug (UTF-8 continuation bytes fail to increment byte column)
    nc_summary["NC1_char_column_bug"] = run_mutant_all_routes(
        "nc1",
        "r2_core.pep",
        "if(count_pos,loc_state(field(st,line),add(field(st,col),1),false,field(st,breaks)),",
        "if(count_pos,loc_state(field(st,line),if(if(lt(w,128),true,lt(191,w)),add(field(st,col),1),field(st,col)),false,field(st,breaks)),",
        "analyze_source",
        ["0", "1", "origin_kind(local)", "1", "1", "40", "46"],
        [(0, p_ex2)],
        lambda v: (lambda rep: (require(rep["focus_loc"] == (2, 29) and rep["focus_loc"] != (2, 31), f"NC1: {rep}"), {"buggy_loc": list(rep["focus_loc"]), "expected_loc": [2, 31]})[1])(decode_source_report(v)),
    )

    # NC2: CRLF double-counting bug (skip_lf = false -> \r\n advances 2 lines)
    nc_summary["NC2_crlf_double_count_bug"] = run_mutant_all_routes(
        "nc2",
        "r2_core.pep",
        "let(skip_lf,if(is_lf,field(st,prev_cr),false),",
        "let(skip_lf,false,",
        "analyze_source",
        ["0", "1", "origin_kind(local)", "1", "1", "40", "46"],
        [(0, p_ex2)],
        lambda v: (lambda rep: (require(rep["focus_loc"] == (3, 31) and rep["line_breaks"] == 4, f"NC2: {rep}"), {"buggy_loc": list(rep["focus_loc"]), "buggy_breaks": rep["line_breaks"]})[1])(decode_source_report(v)),
    )

    # NC3: Skipped full-buffer overflow probe (silently reports ok/eof=true on 6 bytes with cap=5)
    nc_summary["NC3_missing_overflow_probe_bug"] = run_mutant_all_routes(
        "nc3",
        "r2_reader.pep",
        "if(eq(pn,0),ok(transport_report(status_kind(ok),file_id,origin,blen,true,add(field(rstate,chunks),1),field(lstate,breaks),cbreaks,0,none,none,tloc,win)),ok(transport_report(status_kind(limit_exceeded),file_id,origin,blen,false,add(field(rstate,chunks),1),field(lstate,breaks),cbreaks,blen,borrow(probe,pr,buf_at(pr,0)),none,tloc,win)))",
        "ok(transport_report(status_kind(ok),file_id,origin,blen,true,add(field(rstate,chunks),1),field(lstate,breaks),cbreaks,0,none,none,tloc,win))",
        "read_transport",
        ["0", "1", "origin_kind(local)", "5", "3", "2", "0", "0"],
        [(0, p_six)],
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["eof_proven"] is True, f"NC3: {rep}"), {"buggy_status": rep["status"], "expected_status": "limit_exceeded"})[1])(decode_transport_report(v)),
    )

    # NC4: Bypassed stale-edit check (accepts stale src2 even when before="1" disagrees!)
    nc_summary["NC4_stale_edit_bypass_bug"] = run_mutant_all_routes(
        "nc4",
        "r2_reader.pep",
        "let(matches,if(eq(sel_len,blen),borrow(raw,rr6,borrow(bef,rb6,fold(blen,mi,mok,true,if(mok,eq(opt(buf_at(rr6,add(edit_start,mi)),u8(0),x1,x1),opt(buf_at(rb6,mi),u8(0),x2,x2)),false)))),false),",
        "let(matches,true,",
        "recheck_edit",
        ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"],
        [(0, p_stale), (1, p_bef), (2, p_rep)],
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["recheck_ok"] is True, f"NC4: {rep}"), {"buggy_status": rep["status"], "expected_status": "stale_edit"})[1])(decode_edit_report(v)),
    )

    # NC5: Silently clamping dep_count=8 down to 7 (the exact old Finding 04 bug!)
    nc_summary["NC5_dep_count_clamp_bug"] = run_mutant_all_routes(
        "nc5",
        "r2_reader.pep",
        "if(lt(7,dep_count),package_report(status_kind(limit_exceeded),0,0,0,0,0,false,false,0,0,dep_count),opt(check_dep_bindings(entry_slot,dep_count,dep_slots,dep_ids,dep_origins),let(step,pos_step(chunk_size),let(entry,analyze_source(entry_slot,0,entry_origin,step,step,0,0),if(eq(field(entry,status),status_kind(ok)),var(st,status_kind(ok),var(imp_bytes,0,var(uniq,0,var(emb,0,var(fslot,0,seq(fold(dep_count,k,",
        "if(false,package_report(status_kind(limit_exceeded),0,0,0,0,0,false,false,0,0,dep_count),opt(check_dep_bindings(entry_slot,min_u32(dep_count,7),dep_slots,dep_ids,dep_origins),let(step,pos_step(chunk_size),let(entry,analyze_source(entry_slot,0,entry_origin,step,step,0,0),if(eq(field(entry,status),status_kind(ok)),var(st,status_kind(ok),var(imp_bytes,0,var(uniq,0,var(emb,0,var(fslot,0,seq(fold(min_u32(dep_count,7),k,",
        "check_package",
        [
            "0",
            "origin_kind(local)",
            "8",
            "list(1,2,3,4,5,6,7)",
            "list(1,2,3,4,5,6,7)",
            "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            "64",
        ],
        dep_files,
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["unique_deps"] == 7, f"NC5: {rep}"), {"buggy_status": rep["status"], "buggy_unique_deps": rep["unique_deps"]})[1])(decode_package_report(v)),
    )

    # NC6: Framed payload byte corruption (silently writes 0x00 instead of payload bytes)
    nc_summary["NC6_framed_byte_loss_bug"] = run_mutant_all_routes(
        "nc6",
        "r2_reader.pep",
        "let(pushed,buf_push(vp,opt(buf_at(rwf,add(add(pos,17),pj)),u8(0),pb,pb)),unit)",
        "let(pushed,buf_push(vp,u8(0)),unit)",
        "read_framed",
        ["0", "7", "42", "512", "16", "7", "0"],
        [(0, p_wire)],
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["window"] == b"\x00\x00\x00\x00\x00" and rep["window"] != five, f"NC6: {rep}"), {"buggy_hex": rep["window"].hex(), "expected_hex": five.hex()})[1])(decode_framed_report(v)),
    )

    # NC7 (§C1): Dropping canonical effect comma delimiter on {alloc,io} (reintroduces REVIEW.md §C bug!)
    p_nc7 = sdir / "nc_canon_eff.pep"
    p_nc7.write_bytes(b"module m\nfn main()->u32!{alloc,io}=0\n")
    nc_summary["NC7_canonical_effect_comma_drop_bug"] = run_mutant_all_routes(
        "nc7",
        "r2_reader.pep",
        "if(ecan,set(nmp5,update_fspan(nmp5,if(if(has_sp(field(ls,eff_a)),has_sp(field(ls,eff_c)),false),field(field(ls,eff_c2),start),field(field(ls,eff_c1),start)),buf_len(vf),raw_start,raw_end)),",
        "if(false,set(nmp5,update_fspan(nmp5,if(if(has_sp(field(ls,eff_a)),has_sp(field(ls,eff_c)),false),field(field(ls,eff_c2),start),field(field(ls,eff_c1),start)),buf_len(vf),raw_start,raw_end)),",
        "analyze_source",
        ["0", "1", "origin_kind(local)", "1", "1", "25", "31"],
        [(0, p_nc7)],
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["fmt_map"] == "exact" and rep["fmt_span"] == (25, 30) and rep["fmt_slice"] == b"alloc", f"NC7: {rep}"), {"buggy_fmt_span": list(rep["fmt_span"]), "expected_fmt_span": [25, 31]})[1])(decode_source_report(v)),
    )

    # NC8 (§B1): Bypassing stdin slot-alias check in check_dep_bindings (reintroduces REVIEW.md §B1 double-open bug!)
    p_nc8 = sdir / "nc_stdin_alias.pep"
    p_nc8.write_bytes(b"module main\nfn main()->u32!{}=1\n")
    nc_summary["NC8_stdin_slot_alias_bypass_bug"] = run_mutant_all_routes(
        "nc8",
        "r2_reader.pep",
        "if(if(eq(dk_slot,entry_slot),true,if(eq(dk_orig,origin_kind(stdin)),true,eq(dk_id,0))),some(dk_slot),",
        "if(false,some(dk_slot),",
        "check_package",
        [
            "0",
            "origin_kind(stdin)",
            "1",
            "list(0,2,3,4,5,6,7)",
            "list(1,2,3,4,5,6,7)",
            "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
            "64",
        ],
        [(0, p_nc8)],
        lambda v: (lambda rep: (require(rep["status"] == "ok" and rep["raw_total"] == 64 and rep["unique_deps"] == 1, f"NC8: {rep}"), {"buggy_status": rep["status"], "buggy_raw_total": rep["raw_total"]})[1])(decode_package_report(v)),
    )

    # Restored clean pass: Confirm untouched live modules pass ALL 8 independent checks cleanly across interp, -O0, and -O2!
    rest_ex2 = decode_source_report(parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "40", "46"], read_files=[(0, p_ex2)])["json"]["value"]))
    require(rest_ex2["focus_loc"] == (2, 31) and rest_ex2["line_breaks"] == 2, f"restored ex2: {rest_ex2}")
    rest_six = decode_transport_report(parse_pepola_value(r.run_entry_routes("read_transport", ["0", "1", "origin_kind(local)", "5", "3", "2", "0", "0"], read_files=[(0, p_six)])["json"]["value"]))
    require(rest_six["status"] == "limit_exceeded" and rest_six["excess_byte"] == ("some", [("u8", [33])]), f"restored six: {rest_six}")
    rest_stale = decode_edit_report(parse_pepola_value(r.run_entry_routes("recheck_edit", ["0", "1", "2", "701", "701", "origin_kind(stdin)", "3", "29", "30", "0"], read_files=[(0, p_stale), (1, p_bef), (2, p_rep)])["json"]["value"]))
    require(rest_stale["status"] == "stale_edit" and rest_stale["recheck_ok"] is False, f"restored stale: {rest_stale}")
    rest_d8 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(local)",
                    "8",
                    "list(1,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=dep_files,
                require_trace_events=False,
            )["json"]["value"]
        )
    )
    require(rest_d8["status"] == "limit_exceeded" and rest_d8["raw_ok"] is False, f"restored d8: {rest_d8}")
    rest_wire = decode_framed_report(parse_pepola_value(r.run_entry_routes("read_framed", ["0", "7", "42", "512", "16", "7", "0"], read_files=[(0, p_wire)])["json"]["value"]))
    require(rest_wire["status"] == "ok" and rest_wire["window"] == five, f"restored wire: {rest_wire}")
    rest_nc7 = decode_source_report(parse_pepola_value(r.run_entry_routes("analyze_source", ["0", "1", "origin_kind(local)", "1", "1", "25", "31"], read_files=[(0, p_nc7)])["json"]["value"]))
    require(rest_nc7["status"] == "ok" and rest_nc7["fmt_map"] == "exact" and rest_nc7["fmt_span"] == (25, 31) and rest_nc7["fmt_slice"] == b"alloc,", f"restored nc7: {rest_nc7}")
    rest_nc8 = decode_package_report(
        parse_pepola_value(
            r.run_entry_routes(
                "check_package",
                [
                    "0",
                    "origin_kind(stdin)",
                    "1",
                    "list(0,2,3,4,5,6,7)",
                    "list(1,2,3,4,5,6,7)",
                    "list(origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local),origin_kind(local))",
                    "64",
                ],
                read_files=[(0, p_nc8)],
                require_trace_events=False,
            )["json"]["value"]
        )
    )
    require(rest_nc8["status"] == "bad_identity" and rest_nc8["raw_ok"] is False, f"restored nc8: {rest_nc8}")

    nc_summary["restored_clean_pass"] = {
        "routes": ["interp", "O0", "O2"],
        "ex2_loc": list(rest_ex2["focus_loc"]),
        "six_status": rest_six["status"],
        "stale_status": rest_stale["status"],
        "deps8_status": rest_d8["status"],
        "wire_hex": rest_wire["window"].hex(),
        "nc7_canon_fmt_span": list(rest_nc7["fmt_span"]),
        "nc8_stdin_alias_status": rest_nc8["status"],
    }
    r.record("T9.1_planted_negative_controls_and_restore", "T9", "PASS", nc_summary)


# ---------------------------------------------------------------------------
# Bundle completeness validator & programmatic Markdown summary (Findings 10, 11 & §H2)
# ---------------------------------------------------------------------------


def _is_hex64(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(c in "0123456789abcdef" for c in val)


def _read_raw_stream_text(stream_obj: dict[str, Any], evidence_dir: Path) -> str:
    if "text" in stream_obj:
        txt = stream_obj["text"]
        require(isinstance(txt, str), f"invalid inline stream text: {stream_obj}")
        return txt
    rel = stream_obj.get("file")
    require(isinstance(rel, str) and rel, f"missing stream text/file: {stream_obj}")
    fp = evidence_dir / rel
    require(fp.is_file(), f"missing raw stream artifact on disk: {fp}")
    raw = fp.read_bytes()
    require(len(raw) == stream_obj.get("bytes"), f"artifact byte size mismatch for {fp}: {len(raw)} != {stream_obj.get('bytes')}")
    require(sha256_bytes(raw) == stream_obj.get("sha256"), f"artifact sha256 mismatch for {fp}")
    return raw.decode("utf-8", errors="replace")


def validate_evidence_bundle(
    summary: dict[str, Any],
    *,
    evidence_dir: Path | None = None,
    require_verified_b: bool = True,
    expected_compiler_sha256: str | None = None,
) -> None:
    """Validate that an evidence bundle is structurally complete AND matches planned runs, disk logs, & digests."""
    require(summary.get("schema") == "pepola-r2-evidence-v2", f"unexpected schema: {summary.get('schema')}")
    cid = summary.get("compiler_identity", {})
    require(isinstance(cid, dict), f"missing compiler_identity: {cid}")
    top_sha = summary.get("compiler_sha256")
    cid_sha = cid.get("compiler_sha256")
    require(_is_hex64(cid_sha), f"invalid compiler_identity.compiler_sha256: {cid_sha!r}")
    require(top_sha == cid_sha, f"contradictory compiler_sha256: top={top_sha!r} vs nested={cid_sha!r}")

    compiler_path = summary.get("compiler_path") or cid.get("compiler_path")
    require(isinstance(compiler_path, str) and bool(compiler_path), f"missing compiler_path: {compiler_path!r}")
    if "compiler_path" in summary and "compiler_path" in cid:
        require(summary["compiler_path"] == cid["compiler_path"], "contradictory compiler_path between top-level and compiler_identity")

    plat_raw = summary.get("platform")
    mach_raw = summary.get("machine")
    require(isinstance(plat_raw, str) and bool(plat_raw.strip()), f"missing platform: {plat_raw!r}")
    require(isinstance(mach_raw, str) and bool(mach_raw.strip()), f"missing machine: {mach_raw!r}")
    report_system = normalize_host_system(plat_raw)
    report_machine = normalize_machine(mach_raw)
    if "host_system" in summary:
        require(
            isinstance(summary["host_system"], str) and normalize_host_system(summary["host_system"]) == report_system,
            f"contradictory host_system={summary['host_system']!r} vs platform={plat_raw!r} (normalized {report_system!r})",
        )

    if require_verified_b:
        require(
            summary.get("mode") == "verify" and cid.get("mode") == "verify" and cid.get("verified_b") is True,
            f"evidence not produced by verified frozen B: {cid}",
        )
        pinned_for_report = expected_b_sha256_for_platform(report_system, report_machine)
        if pinned_for_report is not None:
            if expected_compiler_sha256 is not None:
                require(
                    expected_compiler_sha256 == pinned_for_report,
                    f"validate_evidence_bundle forbids overriding pinned B SHA-256 ({pinned_for_report}) with {expected_compiler_sha256}",
                )
            require(
                cid_sha == pinned_for_report and top_sha == pinned_for_report and cid.get("expected_sha256") == pinned_for_report,
                f"compiler_sha256 {cid_sha} (expected_sha256={cid.get('expected_sha256')}) does not match "
                f"pinned frozen B {pinned_for_report} for {(report_system, report_machine)}",
            )
        else:
            require(
                expected_compiler_sha256 is not None and _is_hex64(expected_compiler_sha256),
                f"require_verified_b=True on unpinned platform {(report_system, report_machine)} requires explicit expected_compiler_sha256",
            )
            require(
                cid_sha == expected_compiler_sha256
                and top_sha == expected_compiler_sha256
                and cid.get("expected_sha256") == expected_compiler_sha256,
                f"compiler_sha256 {cid_sha} (expected_sha256={cid.get('expected_sha256')}) does not match "
                f"explicit expected_compiler_sha256 {expected_compiler_sha256} for {(report_system, report_machine)}",
            )

    # Verify live harness SHA-256 against verification/r2_reader.py
    harness_sha = summary.get("r2_harness_sha256")
    live_harness_sha = sha256_file(Path(__file__).resolve())
    require(_is_hex64(harness_sha), f"missing or invalid r2_harness_sha256: {harness_sha!r}")
    require(
        harness_sha == live_harness_sha,
        f"r2_harness_sha256 mismatch: summary={harness_sha} vs live={live_harness_sha}",
    )

    bm = summary.get("build_matrix", {})
    require(set(bm.keys()) == set(R2_ENTRIES), f"build_matrix entries mismatch: {sorted(bm.keys())} vs {sorted(R2_ENTRIES)}")
    for entry, info in bm.items():
        require(
            isinstance(info, dict)
            and info.get("c_bytes", 0) > 0
            and info.get("O0_bytes", 0) > 0
            and info.get("O2_bytes", 0) > 0
            and _is_hex64(info.get("O0_sha256"))
            and _is_hex64(info.get("O2_sha256")),
            f"invalid or incomplete build info for {entry}: {info}",
        )

    mods = summary.get("r2_modules")
    expected_mod_paths = {p.relative_to(ROOT).as_posix() for p in R2_MODULES}
    require(isinstance(mods, list) and len(mods) == len(expected_mod_paths), f"invalid r2_modules: {mods!r}")
    seen_mod_paths: set[str] = set()
    for m in mods:
        require(isinstance(m, dict), f"invalid r2_modules entry: {m!r}")
        mpath = m.get("path")
        mbytes = m.get("bytes")
        msha = m.get("sha256")
        require(isinstance(mpath, str), f"invalid r2_modules path: {mpath!r}")
        mpath_norm = mpath.replace("\\", "/")
        require(mpath_norm in expected_mod_paths, f"unexpected r2_modules path: {mpath!r}")
        require(isinstance(mbytes, int) and mbytes > 0 and _is_hex64(msha), f"invalid r2_modules metadata: {m!r}")
        seen_mod_paths.add(mpath_norm)
        live_mod = ROOT / mpath_norm
        if live_mod.is_file():
            require(live_mod.stat().st_size == mbytes, f"r2_modules size mismatch for {mpath_norm}: summary={mbytes} vs live={live_mod.stat().st_size}")
            require(sha256_file(live_mod) == msha, f"r2_modules sha256 mismatch for {mpath_norm}: summary={msha} vs live={sha256_file(live_mod)}")
    require(seen_mod_paths == expected_mod_paths, f"r2_modules path set mismatch: {sorted(seen_mod_paths)}")

    if "r2_pep_sha256" in summary:
        require(summary["r2_pep_sha256"] == sha256_file(R2_PEP), f"r2_pep_sha256 mismatch: {summary['r2_pep_sha256']}")
    if "r2_pep_bytes" in summary:
        require(summary["r2_pep_bytes"] == R2_PEP.stat().st_size, f"r2_pep_bytes mismatch: {summary['r2_pep_bytes']}")

    raw_count = summary.get("raw_runs_count")
    require(isinstance(raw_count, int) and raw_count > 0, f"raw_runs_count must be > 0, got {raw_count!r}")
    require(isinstance(summary.get("raw_runs_file"), str) and summary["raw_runs_file"], "missing raw_runs_file")
    require(isinstance(summary.get("predictions_file"), str) and summary["predictions_file"], "missing predictions_file")
    require(_is_hex64(summary.get("predictions_sha256")), f"missing or invalid predictions_sha256: {summary.get('predictions_sha256')!r}")

    ev_recorded = summary.get("evidence_dir")
    require(isinstance(ev_recorded, str) and bool(ev_recorded.strip()), f"missing evidence_dir in summary: {ev_recorded!r}")
    pep_recorded = summary.get("r2_pep_path")
    require(isinstance(pep_recorded, str) and bool(pep_recorded.strip()), f"missing r2_pep_path in summary: {pep_recorded!r}")
    pep_norm = pep_recorded.replace("\\", "/")
    pep_suffix = "/verification/r2_reader.pep"
    require(pep_norm.endswith(pep_suffix), f"unexpected r2_pep_path format: {pep_recorded!r}")
    root_recorded = pep_norm[: -len(pep_suffix)]

    records = summary.get("records", [])
    seen: list[str] = []
    dups: set[str] = set()
    rec_by_id: dict[str, dict[str, Any]] = {}
    for rec in records:
        tid = rec.get("test_id")
        require(isinstance(tid, str), f"missing test_id in record: {rec}")
        if tid in seen:
            dups.add(tid)
        seen.append(tid)
        rec_by_id[tid] = rec
        require(rec.get("verdict") == "PASS", f"non-PASS record {tid}: {rec.get('verdict')}")
        routes_list = rec.get("routes_executed")
        require(isinstance(routes_list, list) and bool(routes_list), f"record {tid} has empty/invalid routes_executed")
        require(len(routes_list) == len(set(routes_list)), f"duplicate route in {tid}.routes_executed: {routes_list}")
        routes = set(routes_list)

        rcounts = rec.get("route_counts")
        require(isinstance(rcounts, dict) and set(rcounts.keys()) == routes, f"record {tid} route_counts mismatch: {rcounts} vs {routes_list}")
        for rname, cnt in rcounts.items():
            require(isinstance(cnt, int) and cnt > 0, f"invalid route_counts[{rname!r}]={cnt!r} in {tid}")

        if tid in REQUIRED_THREE_ROUTE_TEST_IDS:
            require({"interp", "O0", "O2"}.issubset(routes), f"record {tid} missing required interp/O0/O2 routes: got {sorted(routes)}")
        if tid in REQUIRED_HOST_B_TEST_IDS:
            require("host_b" in routes, f"record {tid} missing required host_b route: got {sorted(routes)}")
        if tid in REQUIRED_NATIVE_O2_TEST_IDS:
            require("native_O2" in routes, f"record {tid} missing required native_O2 route: got {sorted(routes)}")
        if tid == "T7.2_ch3_typed_values_16mib":
            require("native_u32" in routes, f"record {tid} missing required native_u32 route: got {sorted(routes)}")
        if tid == "T9.1_planted_negative_controls_and_restore":
            for mid in REQUIRED_MUTANT_IDS:
                for rt in ("interp", "O0", "O2"):
                    mroute = f"mutant-{mid}-{rt}"
                    require(mroute in routes, f"T9.1 missing required mutant route {mroute!r}: got {sorted(routes)}")

    require(not dups, f"duplicate test_ids in evidence bundle: {sorted(dups)}")
    seen_set = set(seen)
    exp_set = set(EXPECTED_TEST_IDS)
    missing = sorted(exp_set - seen_set)
    extra = sorted(seen_set - exp_set)
    require(not missing, f"missing expected test_ids in evidence bundle: {missing}")
    require(not extra, f"unexpected extra test_ids in evidence bundle: {extra}")
    require(summary.get("total_records") == len(EXPECTED_TEST_IDS), "total_records mismatch")
    require(summary.get("passed_records") == len(EXPECTED_TEST_IDS), "passed_records mismatch")

    if evidence_dir is not None:
        ev_dir = Path(evidence_dir).resolve()
        require(ev_dir.is_dir(), f"evidence_dir does not exist: {ev_dir}")

        pred_path = ev_dir / summary["predictions_file"]
        require(pred_path.is_file(), f"missing predictions file on disk: {pred_path}")
        actual_pred_sha = sha256_file(pred_path)
        require(
            actual_pred_sha == summary["predictions_sha256"],
            f"predictions.json sha256 mismatch: summary={summary['predictions_sha256']} vs disk={actual_pred_sha}",
        )
        pred_data = json.loads(pred_path.read_text(encoding="utf-8"))
        require(pred_data.get("generated_before_execution") is True, "predictions.json missing generated_before_execution=true")
        auth_manifest = build_predictions_manifest(host_system=report_system)
        require(
            pred_data == auth_manifest,
            f"predictions.json on disk does not match authoritative in-code R2 expected plan for {report_system}",
        )
        auth_by_config_key: dict[str, dict[str, Any]] = {
            item["config_key"]: item for item in auth_manifest["planned_runs"]
        }
        require(
            raw_count == auth_manifest["planned_runs_count"],
            f"raw_runs_count {raw_count} != authoritative planned_runs_count {auth_manifest['planned_runs_count']}",
        )

        for entry, info in bm.items():
            for opt in (0, 2):
                bpath = ev_dir / "bin" / native_exe_name(f"{entry}-O{opt}", host_system=report_system)
                require(bpath.is_file(), f"missing compiled binary on disk: {bpath}")
                require(bpath.stat().st_size == info[f"O{opt}_bytes"], f"binary size mismatch for {bpath}")
                require(sha256_file(bpath) == info[f"O{opt}_sha256"], f"binary sha256 mismatch for {bpath}")

        raw_path = ev_dir / summary["raw_runs_file"]
        require(raw_path.is_file(), f"missing raw_runs_file on disk: {raw_path}")
        raw_lines = [ln for ln in raw_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        require(len(raw_lines) == raw_count, f"raw-runs.jsonl line count {len(raw_lines)} != raw_runs_count {raw_count}")

        ev_rec_norm = ev_recorded.replace("\\", "/").rstrip("/")
        raw_route_counts: dict[str, dict[str, int]] = {}
        observed_plan_counts: dict[str, int] = {}
        route_parity_groups: dict[tuple[Any, ...], dict[str, tuple[dict[str, Any], dict[str, Any] | None]]] = {}
        t11_3_2_steps: dict[str, int] = {}
        t14_steps: dict[str, int] = {}
        t51_ok_steps: dict[str, int] = {}
        t51_fmtover_steps: dict[str, int] = {}
        t51_over_sp_steps: dict[str, int] = {}
        t51_over_z_steps: dict[str, int] = {}
        t62_valid_steps: dict[str, int] = {}
        t72_16m_ok_steps: dict[str, int] = {}
        t72_16m_over_steps: dict[str, int] = {}
        t72_16m_peak_bytes: dict[str, int] = {}

        for idx, ln in enumerate(raw_lines, 1):
            row = json.loads(ln)
            require(row.get("seq") == idx, f"non-sequential raw-runs seq {row.get('seq')} != {idx}")
            require(row.get("timed_out") is False, f"unexpected timed_out row at seq={idx} ({row.get('test_id')})")
            tid = row.get("test_id")
            route = row.get("route")
            cmd = row.get("cmd")
            require(isinstance(tid, str) and isinstance(route, str) and isinstance(cmd, list), f"invalid raw row at seq={idx}")

            # Recompute canonical command & config_key directly from raw cmd/stdin/pipe metadata (zero trust in row labels!)
            canonical_cmd = canonicalize_cmd_args(
                cmd,
                compiler_path=compiler_path,
                evidence_dir_recorded=ev_recorded,
                root_dir_recorded=root_recorded,
            )
            stdin_obj = row.get("stdin")
            if stdin_obj is not None:
                require(
                    isinstance(stdin_obj, dict)
                    and isinstance(stdin_obj.get("bytes"), int)
                    and _is_hex64(stdin_obj.get("sha256")),
                    f"invalid stdin metadata at seq={idx}: {stdin_obj!r}",
                )
                row_stdin_bytes: int | None = stdin_obj["bytes"]
                row_stdin_sha: str | None = stdin_obj["sha256"]
            else:
                row_stdin_bytes = None
                row_stdin_sha = None

            obs_cfg_key = compute_config_key(
                test_id=tid,
                route=route,
                canonical_cmd=canonical_cmd,
                stdin_bytes=row_stdin_bytes,
                stdin_sha256=row_stdin_sha,
                pipe_check=row.get("pipe_check"),
                interactive_session=bool(row.get("interactive_session", False)),
            )
            require(
                row.get("config_key") == obs_cfg_key,
                f"config_key mismatch at seq={idx} ({tid} [{route}]): logged={row.get('config_key')!r} vs recomputed={obs_cfg_key!r}",
            )
            planned = auth_by_config_key.get(obs_cfg_key)
            require(
                planned is not None,
                f"unexpected/unplanned raw run at seq={idx} ({tid} [{route}]): canonical_cmd={canonical_cmd}",
            )
            require(
                row.get("case_key") == planned["case_key"],
                f"case_key mismatch at seq={idx}: logged={row.get('case_key')!r} vs planned={planned['case_key']!r}",
            )
            require(
                row.get("expected_exit") == planned["expected_exit"],
                f"expected_exit mismatch at seq={idx} ({planned['case_key']}): logged={row.get('expected_exit')!r} vs planned={planned['expected_exit']!r}",
            )
            require(
                row.get("exit_code") == planned["expected_exit"],
                f"exit_code mismatch at seq={idx} ({planned['case_key']}): observed={row.get('exit_code')!r} != expected={planned['expected_exit']!r}",
            )
            observed_plan_counts[obs_cfg_key] = observed_plan_counts.get(obs_cfg_key, 0) + 1

            # Verify recorded input file hashes on disk whenever present
            for inp in row.get("inputs", []):
                require(isinstance(inp, dict) and isinstance(inp.get("path"), str), f"invalid input metadata at seq={idx}: {inp!r}")
                if inp.get("missing"):
                    continue
                ip_norm = inp["path"].replace("\\", "/")
                if ip_norm.startswith(ev_rec_norm + "/"):
                    disk_inp = ev_dir / ip_norm[len(ev_rec_norm) + 1 :]
                elif root_recorded and ip_norm.startswith(root_recorded + "/"):
                    disk_inp = ROOT / ip_norm[len(root_recorded) + 1 :]
                else:
                    disk_inp = Path(inp["path"])
                require(disk_inp.is_file(), f"missing recorded input file on disk at seq={idx}: {disk_inp}")
                require(disk_inp.stat().st_size == inp.get("bytes"), f"input file size mismatch at seq={idx}: {disk_inp}")
                require(sha256_file(disk_inp) == inp.get("sha256"), f"input file sha256 mismatch at seq={idx}: {disk_inp}")

            # Verify stream metadata: both offloaded artifacts AND valid-UTF-8 inline text hashes!
            stream_texts: dict[str, str] = {}
            for sfield in ("stdout", "stderr"):
                sobj = row.get(sfield)
                require(isinstance(sobj, dict) and _is_hex64(sobj.get("sha256")), f"missing {sfield} sha256 at seq={idx}")
                if "file" in sobj:
                    stream_texts[sfield] = _read_raw_stream_text(sobj, ev_dir)
                elif "text" in sobj:
                    txt = sobj["text"]
                    require(isinstance(txt, str), f"invalid inline {sfield} text at seq={idx}")
                    if "\ufffd" not in txt:
                        raw_inline = txt.encode("utf-8")
                        require(
                            len(raw_inline) == sobj.get("bytes"),
                            f"inline {sfield} byte size mismatch at seq={idx}: {len(raw_inline)} != {sobj.get('bytes')}",
                        )
                        require(
                            sha256_bytes(raw_inline) == sobj.get("sha256"),
                            f"inline {sfield} sha256 mismatch at seq={idx}",
                        )
                    stream_texts[sfield] = txt
                else:
                    raise VerificationError(f"missing {sfield} text/file at seq={idx}")

            stdout_text = stream_texts["stdout"]
            stderr_text = stream_texts["stderr"]

            # Enforce resource conservation on EVERY --resource-trace row (R2-GAP-2)
            row_trace_info: dict[str, Any] | None = None
            if "--resource-trace" in canonical_cmd:
                row_max_bytes: int | None = None
                if "--max-bytes" in canonical_cmd:
                    mb_idx = canonical_cmd.index("--max-bytes")
                    if mb_idx + 1 < len(canonical_cmd):
                        row_max_bytes = int(canonical_cmd[mb_idx + 1])
                if "--json" in canonical_cmd:
                    try:
                        row_trace_info = verify_resource_conservation(
                            stderr_text,
                            max_bytes=row_max_bytes,
                            require_events=False,
                        )
                    except (VerificationError, json.JSONDecodeError, KeyError, TypeError) as exc:
                        raise VerificationError(
                            f"resource conservation failed at seq={idx} ({planned['case_key']}): {exc}"
                        ) from exc
                else:
                    # Plain-text --resource-trace error route (e.g. T7.6::rt_only): validate any JSON trace lines
                    json_lines = "\n".join(ln_e for ln_e in stderr_text.splitlines() if ln_e.lstrip().startswith("{"))
                    if json_lines:
                        try:
                            row_trace_info = verify_resource_conservation(
                                json_lines,
                                max_bytes=row_max_bytes,
                                require_events=False,
                            )
                        except (VerificationError, json.JSONDecodeError, KeyError, TypeError) as exc:
                            raise VerificationError(
                                f"resource conservation failed at seq={idx} ({planned['case_key']}): {exc}"
                            ) from exc

            # Parse stdout JSON once when --json is present
            parsed_json: dict[str, Any] | None = None
            if "--json" in canonical_cmd and stdout_text.strip():
                try:
                    j_obj = json.loads(stdout_text)
                except json.JSONDecodeError as exc:
                    raise VerificationError(f"invalid JSON stdout at seq={idx} ({planned['case_key']}): {exc}") from exc
                require(isinstance(j_obj, dict), f"non-object JSON stdout at seq={idx} ({planned['case_key']})")
                parsed_json = j_obj

            # For passing --json invocations, require stdout JSON payload has ok == True
            if planned["expected_exit"] == 0 and "--json" in canonical_cmd:
                require(
                    parsed_json is not None and parsed_json.get("ok") is True,
                    f"passing --json run at seq={idx} ({planned['case_key']}) has ok != True: {parsed_json}",
                )

            # Collect multi-route PePoLa & mutant groups for strict cross-route value/steps/error/trace parity (R2-GAP-3)
            if route in ("interp", "O0", "O2") or (route.startswith("mutant-") and "-build-" not in route):
                require(parsed_json is not None, f"missing JSON stdout for PePoLa route at seq={idx} ({planned['case_key']})")
                require(
                    isinstance(parsed_json.get("ok"), bool) and isinstance(parsed_json.get("steps"), int) and parsed_json["steps"] >= 0,
                    f"invalid ok/steps payload at seq={idx} ({planned['case_key']}): {parsed_json}",
                )
                if planned["expected_exit"] == 0:
                    require("value" in parsed_json, f"missing value field at seq={idx} ({planned['case_key']})")
                else:
                    require("code" in parsed_json, f"missing error code field at seq={idx} ({planned['case_key']})")
                case_base = planned["case_key"].rsplit("::", 1)[0]
                if route in ("interp", "O0", "O2"):
                    gkey: tuple[Any, ...] = ("pepola", case_base)
                    rt_key = route
                else:
                    m_prefix, m_rt = route.rsplit("-", 1)
                    gkey = ("mutant", case_base, m_prefix)
                    rt_key = m_rt
                route_parity_groups.setdefault(gkey, {})[rt_key] = (parsed_json, row_trace_info)

            if not route.startswith("build") and "-build-" not in route:
                tc = raw_route_counts.setdefault(tid, {})
                tc[route] = tc.get(route, 0) + 1

            # Cross-check derived measurements directly from raw stdout JSON & resource traces!
            if tid == "T1.1_five_bytes_all_splits_file" and route in ("interp", "O0", "O2") and len(cmd) >= 8 and cmd[-8:] == ["0", "101", "origin_kind(local)", "16", "3", "2", "0", "0"]:
                require(parsed_json is not None, "missing T1.1 parsed JSON")
                t11_3_2_steps[route] = parsed_json["steps"]
            elif tid == "T1.4_empty_transport" and route in ("interp", "O0", "O2"):
                require(parsed_json is not None, "missing T1.4 parsed JSON")
                t14_steps[route] = parsed_json["steps"]
            elif tid == "T5.1_lexical_encoding_size_boundaries" and route in ("interp", "O0", "O2") and len(cmd) >= 7:
                tail7 = cmd[-7:]
                if tail7 == ["0", "406", "origin_kind(local)", "4096", "4096", "0", "0"]:
                    require(parsed_json is not None, "missing T5.1 406 JSON")
                    t51_ok_steps[route] = parsed_json["steps"]
                elif tail7 == ["0", "407", "origin_kind(local)", "4096", "4096", "0", "0"]:
                    require(parsed_json is not None, "missing T5.1 407 JSON")
                    t51_fmtover_steps[route] = parsed_json["steps"]
                elif tail7 == ["0", "408", "origin_kind(local)", "4096", "4096", "0", "0"]:
                    require(parsed_json is not None, "missing T5.1 408 JSON")
                    val_s = parsed_json.get("value", "")
                    if "byte_window(1,list(u8(32)," in val_s:
                        t51_over_sp_steps[route] = parsed_json["steps"]
                    elif "byte_window(1,list(u8(90)," in val_s:
                        t51_over_z_steps[route] = parsed_json["steps"]
            elif tid == "T6.2_one_read_edit_recheck_and_stdin" and route in ("interp", "O0", "O2") and "701" in cmd:
                require(parsed_json is not None, "missing T6.2 701 JSON")
                if parsed_json.get("value", "").startswith("edit_report(status_kind(ok),701,"):
                    t62_valid_steps[route] = parsed_json["steps"]
            elif tid == "T7.2_ch3_typed_values_16mib" and route in ("interp", "O0", "O2") and "16777216" in cmd:
                require(parsed_json is not None, "missing T7.2 16m JSON")
                val_s = parsed_json.get("value", "")
                if val_s.startswith("typed_line_report(status_kind(ok),"):
                    t72_16m_ok_steps[route] = parsed_json["steps"]
                    require(row_trace_info is not None and row_trace_info["event_count"] > 0, f"missing T7.2 16m trace events on {route}")
                    t72_16m_peak_bytes[route] = row_trace_info["peak_bytes"]
                elif val_s.startswith("typed_line_report(status_kind(limit_exceeded),"):
                    t72_16m_over_steps[route] = parsed_json["steps"]

        # Verify strict cross-route parity (interp == O0 == O2) for values, steps, errors, and resource traces (R2-GAP-3)
        for gkey, by_rt in route_parity_groups.items():
            if len(by_rt) <= 1:
                continue
            rt_order = list(by_rt.keys())
            ref_rt = rt_order[0]
            ref_json, ref_trace = by_rt[ref_rt]
            for rt in rt_order[1:]:
                curr_json, curr_trace = by_rt[rt]
                if curr_json.get("ok") is False and ref_json.get("ok") is False:
                    def _norm_abort(d: dict[str, Any]) -> dict[str, Any]:
                        return {k: v for k, v in d.items() if k not in ("file", "message", "line", "column")}

                    require(
                        _norm_abort(curr_json) == _norm_abort(ref_json),
                        f"3-route error parity mismatch on {gkey} ({rt} vs {ref_rt}): {curr_json} != {ref_json}",
                    )
                    if rt == "O2" and "O0" in by_rt:
                        require(
                            curr_json == by_rt["O0"][0],
                            f"O0 vs O2 error parity mismatch on {gkey}: {curr_json} != {by_rt['O0'][0]}",
                        )
                else:
                    require(
                        curr_json == ref_json,
                        f"3-route JSON parity mismatch on {gkey} ({rt} vs {ref_rt}): {curr_json} != {ref_json}",
                    )
                if ref_trace is not None or curr_trace is not None:
                    require(
                        curr_trace == ref_trace,
                        f"3-route resource trace parity mismatch on {gkey} ({rt} vs {ref_rt}): {curr_trace} != {ref_trace}",
                    )

        # Verify EXACT multiset coverage of EVERY planned individual run (catches duplicate replacement & missing cases!)
        for cfg_key, planned in auth_by_config_key.items():
            obs_n = observed_plan_counts.get(cfg_key, 0)
            exp_n = planned["expected_count"]
            require(
                obs_n == exp_n,
                f"planned run coverage mismatch for {planned['case_key']}: observed {obs_n} != expected {exp_n}",
            )

        for tid, rec in rec_by_id.items():
            obs = dict(sorted(raw_route_counts.get(tid, {}).items()))
            require(
                rec["route_counts"] == obs,
                f"route_counts mismatch against raw-runs.jsonl for {tid}: summary={rec['route_counts']} vs raw={obs}",
            )

        # Verify key derived step & peak-byte measurements match raw-runs.jsonl!
        d11 = rec_by_id["T1.1_five_bytes_all_splits_file"]["details"]
        require(set(t11_3_2_steps.keys()) == {"interp", "O0", "O2"}, f"missing T1.1 3+2 raw rows: {t11_3_2_steps}")
        for rt, stp in t11_3_2_steps.items():
            require(stp == d11.get("split_3_2_steps"), f"T1.1 split_3_2_steps mismatch vs raw [{rt}]: summary={d11.get('split_3_2_steps')} vs raw={stp}")

        d14 = rec_by_id["T1.4_empty_transport"]["details"]
        require(set(t14_steps.keys()) == {"interp", "O0", "O2"}, f"missing T1.4 raw rows: {t14_steps}")
        for rt, stp in t14_steps.items():
            require(stp == d14.get("steps"), f"T1.4 steps mismatch vs raw [{rt}]: summary={d14.get('steps')} vs raw={stp}")

        d51 = rec_by_id["T5.1_lexical_encoding_size_boundaries"]["details"].get("size_65535_vs_65536", {})
        for label, obs_map in (
            ("ok_steps", t51_ok_steps),
            ("fmt_over_steps", t51_fmtover_steps),
            ("raw_over_space_steps", t51_over_sp_steps),
            ("raw_over_Z_steps", t51_over_z_steps),
        ):
            require(set(obs_map.keys()) == {"interp", "O0", "O2"}, f"missing T5.1 {label} raw rows: {obs_map}")
            for rt, stp in obs_map.items():
                require(stp == d51.get(label), f"T5.1 {label} mismatch vs raw [{rt}]: summary={d51.get(label)} vs raw={stp}")

        d62 = rec_by_id["T6.2_one_read_edit_recheck_and_stdin"]["details"]
        require(set(t62_valid_steps.keys()) == {"interp", "O0", "O2"}, f"missing T6.2 valid edit raw rows: {t62_valid_steps}")
        for rt, stp in t62_valid_steps.items():
            require(stp == d62.get("pepola_valid_edit_steps"), f"T6.2 pepola_valid_edit_steps mismatch vs raw [{rt}]: summary={d62.get('pepola_valid_edit_steps')} vs raw={stp}")

        d72 = rec_by_id["T7.2_ch3_typed_values_16mib"]["details"]
        require(set(t72_16m_ok_steps.keys()) == {"interp", "O0", "O2"}, f"missing T7.2 16m ok raw rows: {t72_16m_ok_steps}")
        require(set(t72_16m_over_steps.keys()) == {"interp", "O0", "O2"}, f"missing T7.2 16m over raw rows: {t72_16m_over_steps}")
        require(set(t72_16m_peak_bytes.keys()) == {"interp", "O0", "O2"}, f"missing T7.2 16m peak_bytes raw traces: {t72_16m_peak_bytes}")
        for rt, stp in t72_16m_ok_steps.items():
            require(stp == d72.get("pepola_16m_ok_steps"), f"T7.2 pepola_16m_ok_steps mismatch vs raw [{rt}]: summary={d72.get('pepola_16m_ok_steps')} vs raw={stp}")
        for rt, stp in t72_16m_over_steps.items():
            require(stp == d72.get("pepola_16m_over_steps"), f"T7.2 pepola_16m_over_steps mismatch vs raw [{rt}]: summary={d72.get('pepola_16m_over_steps')} vs raw={stp}")
        for rt, pk in t72_16m_peak_bytes.items():
            require(pk == d72.get("pepola_16m_peak_bytes"), f"T7.2 pepola_16m_peak_bytes mismatch vs raw [{rt}]: summary={d72.get('pepola_16m_peak_bytes')} vs raw={pk}")


def format_evidence_summary(summary: dict[str, Any], *, disk_verified: bool = True) -> str:
    """Programmatically derive Markdown measurement tables from a verified r2-evidence.json (Finding 11 + DEF-07)."""
    lines: list[str] = []
    cid = summary["compiler_identity"]
    lines.append("## Programmatically Derived Measurements")
    lines.append("")
    if not disk_verified or not cid.get("verified_b"):
        lines.append("> **WARNING: UNVERIFIED** — either disk raw-evidence verification was skipped or compiler was not verified frozen B.")
        lines.append("")
    lines.append(f"- Mode: `{cid['mode']}` (verified frozen B: `{cid['verified_b']}`, disk-verified: `{disk_verified}`)")
    lines.append(f"- Compiler: `{cid['compiler_path']}`")
    lines.append(f"- Compiler SHA-256: `{cid['compiler_sha256']}`")
    lines.append(f"- Harness SHA-256 (`verification/r2_reader.py`): `{summary.get('r2_harness_sha256', 'unknown')}`")
    lines.append(f"- Predictions SHA-256 (`predictions.json`): `{summary.get('predictions_sha256', 'unknown')}`")
    lines.append(f"- Platform: `{summary['platform']}` (`{summary.get('host_system', normalize_host_system(str(summary['platform'])))}` / `{summary['machine']}`)")
    lines.append(f"- Records: `{summary['passed_records']}/{summary['total_records']}` PASS (`{summary['raw_runs_count']}` logged subprocesses)")
    lines.append("")
    lines.append("### PePoLa Source Modules")
    lines.append("")
    lines.append("| Module | Bytes | SHA-256 |")
    lines.append("|---|---:|---|")
    for m in summary["r2_modules"]:
        lines.append(f"| `{m['path']}` | {m['bytes']:,} | `{m['sha256']}` |")
    lines.append("")
    lines.append("### Compiled Entry Build Matrix")
    lines.append("")
    lines.append("| Entry | Generated C (B) | `-O0` binary (B) | `-O2` binary (B) | `-O2` SHA-256 |")
    lines.append("|---|---:|---:|---:|---|")
    for entry in R2_ENTRIES:
        info = summary["build_matrix"][entry]
        lines.append(
            f"| `{entry}` | {info['c_bytes']:,} | {info['O0_bytes']:,} | {info['O2_bytes']:,} | `{info['O2_sha256'][:16]}...` |"
        )
    lines.append("")
    lines.append("### Per-Test Route Execution Counts")
    lines.append("")
    lines.append("| Test ID | Verdict | Route Counts |")
    lines.append("|---|---|---|")
    for rec in summary["records"]:
        rc_str = ", ".join(f"`{k}`={v}" for k, v in rec["route_counts"].items())
        lines.append(f"| `{rec['test_id']}` | {rec['verdict']} | {rc_str} |")
    lines.append("")
    lines.append("### Key Measured Step Counts")
    lines.append("")
    rec_map = {rec["test_id"]: rec["details"] for rec in summary["records"]}
    lines.append(f"- `T1.1` 5-byte split `3+2` (file, {rec_map['T1.1_five_bytes_all_splits_file']['splits_tested']} splits): `{rec_map['T1.1_five_bytes_all_splits_file']['split_3_2_steps']:,}` steps")
    lines.append(f"- `T1.2` 5-byte split `3+2` (fixture, {rec_map['T1.2_five_bytes_splits_fixture']['fixture_splits_tested']} splits): `{rec_map['T1.2_five_bytes_splits_fixture']['split_3_2_steps']:,}` steps")
    lines.append(f"- `T1.3` exact cap=5 vs +1 overflow: `{rec_map['T1.3_exact_cap_vs_plus_one']['exact_steps']:,}` / `{rec_map['T1.3_exact_cap_vs_plus_one']['over_steps']:,}` steps")
    lines.append(f"- `T1.4` empty transport: `{rec_map['T1.4_empty_transport']['steps']:,}` steps")
    s5 = rec_map["T5.1_lexical_encoding_size_boundaries"]["size_65535_vs_65536"]
    lines.append(f"- `T5.1` 65,535 ok / 65,535 fmt-over / 65,536 raw-over (' ') / 65,536 raw-over ('Z'): `{s5['ok_steps']:,}` / `{s5['fmt_over_steps']:,}` / `{s5['raw_over_space_steps']:,}` / `{s5['raw_over_Z_steps']:,}` steps")
    lines.append(f"- `T6.2` one-read edit recheck (`recheck_edit` valid): `{rec_map['T6.2_one_read_edit_recheck_and_stdin']['pepola_valid_edit_steps']:,}` steps")
    s72 = rec_map["T7.2_ch3_typed_values_16mib"]
    lines.append(f"- `T7.2` 16 MiB + CRLF typed input: `{s72['pepola_16m_ok_steps']:,}` steps, peak `{s72['pepola_16m_peak_bytes']:,}` B (interp `{s72['pepola_16m_interp_s']}s`, `-O0` `{s72['pepola_16m_O0_s']}s`, `-O2` `{s72['pepola_16m_O2_s']}s`)")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def run_all_suites(
    compiler: Path,
    evidence_dir: Path,
    *,
    mode: str = "verify",
    expected_compiler_sha256: str | None = None,
    allow_existing_dir: bool = False,
) -> dict[str, Any]:
    runner = R2Runner(
        compiler=compiler,
        evidence_dir=evidence_dir,
        mode=mode,
        expected_compiler_sha256=expected_compiler_sha256,
        allow_existing_dir=allow_existing_dir,
    )
    build_meta = runner.build_all()

    suite_t1_raw_transport(runner)
    suite_t2_framed_transfer(runner)
    suite_t3_handoff_examples_and_splits(runner)
    suite_t4_line_endings(runner)
    suite_t5_boundaries_and_errors(runner)
    suite_t6_package_boundaries(runner)
    suite_t7_all_seven_channels(runner)
    suite_t8_b_limitations(runner)
    suite_t9_negative_controls(runner)

    mod_meta = [
        {
            "path": m.relative_to(ROOT).as_posix(),
            "bytes": m.stat().st_size,
            "sha256": sha256_file(m),
        }
        for m in R2_MODULES
    ]

    summary = {
        "schema": "pepola-r2-evidence-v2",
        "mode": mode,
        "python_optimize": sys.flags.optimize,
        "host_system": runner.host_system,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "evidence_dir": str(runner.evidence_dir),
        "compiler_identity": runner.compiler_identity,
        "compiler_path": str(runner.compiler),
        "compiler_sha256": runner.compiler_identity["compiler_sha256"],
        "r2_harness_sha256": sha256_file(Path(__file__).resolve()),
        "r2_pep_path": str(runner.pep_path),
        "r2_pep_sha256": sha256_file(runner.pep_path),
        "r2_pep_bytes": runner.pep_path.stat().st_size,
        "r2_modules": mod_meta,
        "build_matrix": build_meta,
        "raw_runs_file": runner.raw_log_path.relative_to(runner.evidence_dir).as_posix(),
        "raw_runs_count": runner._run_seq,
        "predictions_file": "predictions.json",
        "predictions_sha256": runner.predictions_sha256,
        "total_records": len(runner.records),
        "passed_records": sum(1 for rec in runner.records if rec["verdict"] == "PASS"),
        "records": runner.records,
    }
    validate_evidence_bundle(
        summary,
        evidence_dir=runner.evidence_dir,
        require_verified_b=(mode == "verify"),
        expected_compiler_sha256=expected_compiler_sha256,
    )

    ev_file = runner.evidence_dir / "r2-evidence.json"
    ev_file.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (runner.evidence_dir / "summary.md").write_text(format_evidence_summary(summary, disk_verified=True), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run PePoLa Stage 0 R2 verification matrix.")
    ap.add_argument("--mode", choices=("verify", "dev"), default="verify", help="Authoritative verify mode (default) requires pinned frozen B; dev mode permits local working compiler.")
    ap.add_argument("--compiler", type=Path, default=None, help="Path to frozen Phase 5 compiler B (required in verify mode).")
    ap.add_argument("--expected-compiler-sha256", type=str, default=None, help="Optional explicit expected SHA-256 of frozen B (for non-macOS hosts).")
    ap.add_argument("--evidence-dir", type=Path, default=None, help="Fresh non-existing directory to store compiled binaries, fixtures, raw logs, and JSON evidence.")
    ap.add_argument("--format-summary", type=Path, default=None, help="Render programmatic Markdown summary from an existing r2-evidence.json and exit (verifies adjacent evidence directory).")
    ns = ap.parse_args(argv)

    if ns.format_summary is not None:
        ev_path = ns.format_summary.resolve()
        data = json.loads(ev_path.read_text(encoding="utf-8"))
        ev_dir = ns.evidence_dir.resolve() if ns.evidence_dir is not None else ev_path.parent
        validate_evidence_bundle(
            data,
            evidence_dir=ev_dir,
            require_verified_b=(data.get("mode") == "verify"),
            expected_compiler_sha256=ns.expected_compiler_sha256,
        )
        print(format_evidence_summary(data, disk_verified=True))
        return 0

    if ns.evidence_dir is None:
        ap.error("--evidence-dir is required unless --format-summary is used")

    if ns.mode == "verify":
        if ns.compiler is None:
            ap.error("--compiler is required in authoritative --mode verify (no implicit fallback allowed)")
        compiler = ns.compiler
    else:
        compiler = ns.compiler if ns.compiler is not None else default_dev_compiler()

    summary = run_all_suites(
        compiler,
        ns.evidence_dir,
        mode=ns.mode,
        expected_compiler_sha256=ns.expected_compiler_sha256,
    )
    print(
        json.dumps(
            {
                "ok": summary["passed_records"] == summary["total_records"],
                "mode": summary["mode"],
                "verified_b": summary["compiler_identity"]["verified_b"],
                "compiler_sha256": summary["compiler_sha256"],
                "r2_pep_sha256": summary["r2_pep_sha256"],
                "passed": summary["passed_records"],
                "total": summary["total_records"],
                "raw_runs": summary["raw_runs_count"],
                "evidence_file": str((ns.evidence_dir / "r2-evidence.json").resolve()),
                "summary_file": str((ns.evidence_dir / "summary.md").resolve()),
            },
            indent=2,
        )
    )
    return 0 if summary["passed_records"] == summary["total_records"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
