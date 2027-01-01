#!/usr/bin/env python3
"""Stage 0 R3 verification harness and independent oracle for PePoLa working tables,
ownership/rollback (A3), using_file retries (A4), and exact numerics.

All R3 computations (3-row add(10,20) tables, multi-module name tables, explicit bounded
call/operand stacks, stale-ID generation guards, A3 live-update + rollback across both
separate-buffer and packed-buffer designs, computed u32<->u8 conversions, 4096-cell pages,
257+ child-span preservation, A4 using_file 15/16/fresh retries + rollback model + double
failure, 64-bit FNV-1a source labels, exact decimal-to-binary32 parse/print, and bounded
wider-intermediate exact vector length) execute inside real compiled PePoLa:
  - verification/r3_tables.pep
  - verification/r3_retries.pep
  - verification/r3_numerics.pep

Python strictly orchestrates frozen Phase 5 reference compiler B (interpreter + compiled
native -O0 and -O2), supplies independent inputs/fixtures, computes independent reference
answers, verifies per-identity resource conservation, runs planted negative controls in
disposable copies across all 3 routes, validates evidence bundle integrity, and writes
structured evidence under a fresh evidence directory.

Every check uses ``require()`` raising ``VerificationError`` so ``python3 -O`` cannot
disable verification.
"""

from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
VERIFICATION_DIR = Path(__file__).resolve().parent
if str(VERIFICATION_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFICATION_DIR))

import numeric_oracle as no

R3_TABLES_PEP = VERIFICATION_DIR / "r3_tables.pep"
R3_RETRIES_PEP = VERIFICATION_DIR / "r3_retries.pep"
R3_NUMERICS_PEP = VERIFICATION_DIR / "r3_numerics.pep"
R3_MODULES = (R3_TABLES_PEP, R3_RETRIES_PEP, R3_NUMERICS_PEP)

MODULE_ENTRIES: dict[str, tuple[str, ...]] = {
    "r3_tables": (
        "entry_byte_conv",
        "entry_page15_updated",
        "entry_page16_inplace",
        "entry_add_demo",
        "entry_names_demo",
        "entry_expr_stack_demo",
        "entry_a3_separate",
        "entry_a3_packed",
        "entry_wide257_preserve",
    ),
    "r3_retries": (
        "entry_retry_15",
        "entry_retry_16",
        "entry_retry_16_fresh",
        "entry_double_failure",
        "entry_nested_triple_failure",
        "entry_retry_model",
    ),
    "r3_numerics": (
        "entry_source_id_k",
        "entry_source_id_pkg",
        "entry_f32_bits_roundtrip",
        "entry_f32_boundaries",
        "entry_hypot3_exact",
        "entry_hypot3_builtin",
        "entry_hypot3_naive",
        "entry_parse_print_f32",
    ),
}

PINNED_B_COMMIT = "5ec213aad9e322932cee98390b799a825b1adc6a"
PINNED_B_VERSION = "pepola 0.2.3 (K + modules)"
PINNED_B_SHA256_BY_PLATFORM: dict[tuple[str, str], str] = {
    ("Darwin", "arm64"): "1642511e292ba72d3898b9e334ffea1c48d6f7300be533846ff362e8b61317e8",
}
DEFAULT_FROZEN_B = (
    ROOT
    / "pepola-out"
    / "0-Compiler"
    / "Gemini-xHigh"
    / "pepola-work-b0ptis9g"
    / "rust-target"
    / "aarch64-apple-darwin"
    / "release"
    / "pepola"
)

EXPECTED_TEST_IDS: tuple[str, ...] = (
    "T1_add_10_20",
    "T2_names_siblings_long_misses",
    "T3_expr_stack_deep_wide_bounds_stale",
    "T4_a3_live_update_rollback_comparison",
    "T5_computed_byte_conv_and_phase5_controls",
    "T6_cells_4096_vs_updated_4097",
    "T7_wide257_preservation_and_diag_ordering",
    "T8_a4_using_file_retries_and_double_failure",
    "T9_source_id_64bit_k_and_packages",
    "T10_decimal_binary32_boundaries_and_signed_zero",
    "T11_vector_length_exact_vs_naive",
    "T12_planted_negative_controls",
)

THREE_ROUTE_TEST_IDS = frozenset(EXPECTED_TEST_IDS)
DEFAULT_TIMEOUT_S = 120.0
INLINE_LIMIT = 16384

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

T3_EXPECTED_ERRS: dict[str, str] = {
    "T3a_deep20": "ok",
    "T3b_wide_nested": "ok",
    "T3c_stack_overflow": "stack_overflow",
    "T3d_stack_underflow": "stack_underflow",
    "T3e_node_full": "node_full",
    "T3f_child_full": "child_full",
    "T3g_stale_id_reuse": "ok",
    "T3h_whole_36B": "ok",
    "T3i_partial_35B": "truncated_op",
    "T3j_unclosed_24B": "unclosed_call",
    "T3k_trailer_37B": "truncated_op",
    "T3l_excess_close_48B": "stack_underflow",
    "T3m_nested_unfinished_48B": "unclosed_call",
    "T3n_partial_1B": "truncated_op",
    "T3o_partial_5B": "truncated_op",
    "T3p_partial_11B": "truncated_op",
    "T3q_partial_13B": "truncated_op",
    "T3r_valid_plus_unclosed_60B": "unclosed_call",
    "T3s_valid_reset_valid_84B": "ok",
    "T3t_unclosed_plus_reset_72B": "unclosed_call",
    "T3u_unknown_op_12B": "bad_op",
    "T3v_recovery_after_failures": "ok",
}

T4_VARIANT_NAMES: tuple[str, ...] = ("add_match", "sub_match", "diff_no_match", "empty")

T5_STATIC_CONTROL_NAMES: tuple[tuple[str, int], ...] = (
    ("u8_256_t001", 1),
    ("u8_var_s001", 1),
    ("borrowed_view_param_r001", 1),
    ("owned_struct_scalar_field_r001", 1),
)

T7_DIAG_CASE_EXITS: tuple[tuple[str, int], ...] = (
    ("list_expr_257", 1),
    ("list_type_257", 4),
    ("list_257_plus_unknown_param_type", 1),
    ("list_257_plus_bad_ret_type", 1),
    ("list_257_plus_param_conflict", 1),
    ("list_257_plus_later_fn_bad_sig", 1),
)

T8_B_NEG_NAMES: tuple[str, ...] = (
    "both_attempts_fail_retains_first",
    "non_t001_n001",
    "non_t001_s001",
    "non_t001_r001",
)

T10B_ROUNDTRIP_LITERALS: tuple[str, ...] = (
    "0.0",
    "1.40129846e-45",
    "-1.40129846e-45",
    "1.17549421e-38",
    "1.17549435e-38",
    "-3.45678",
    "3.40282347e38",
)

T10C_DECIMAL_CASES: tuple[str, ...] = (
    "0.0",
    "-0.0",
    "1.0e-45",
    "1.4e-45",
    "7.0064923e-46",
    "7.0064924e-46",
    "5.87747175e-39",
    "1.17549421e-38",
    "1.17549435e-38",
    "1.17549449e-38",
    "1.76324153e-38",
    "-2.29572569e-38",
    "2.35098856e-38",
    "2.3509887e-38",
    "3.52648305e-38",
    "0.75",
    "1.5",
    "3.0",
    "-3.45678",
    "16777216.0",
    "16777217.0",
    "16777218.0",
    "1.70141173e38",
    "2.5521176e38",
    "3.4028234e38",
    "3.4028235e38",
    "3.4028236e38",
    "01.0",
)

T12_MUTANT_TAGS: tuple[str, ...] = (
    "swap_add_children",
    "bypass_stale_gen",
    "naive_binary32_norm",
    "broken_a3_rollback",
    "broken_a3_buf_undo",
    "bypass_stack_alignment",
    "bypass_unclosed_check",
)

T12_MUTANT_SPECS: tuple[tuple[str, str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("swap_add_children", "<TMP>/mut1_swap_children.pep", "entry_add_demo", ("--read-file", "0=<TMP>/mut_add.src"), ("0",)),
    (
        "bypass_stale_gen",
        "<TMP>/mut2_bypass_stale.pep",
        "entry_expr_stack_demo",
        ("--read-file", "0=<TMP>/mut_stale.bin"),
        ("0", "4", "4", "4", "4"),
    ),
    (
        "naive_binary32_norm",
        "<REPO>/verification/r3_numerics.pep",
        "entry_hypot3_naive",
        (),
        ("12000003.0", "16000004.0", "0.0"),
    ),
    ("broken_a3_rollback", "<TMP>/mut4_broken_rollback.pep", "entry_a3_separate", ("--read-file", "0=<TMP>/mut_a3.src"), ("0",)),
    ("broken_a3_buf_undo", "<TMP>/mut5_broken_buf_undo.pep", "entry_a3_separate", ("--read-file", "0=<TMP>/mut_a3.src"), ("0",)),
    (
        "bypass_stack_alignment",
        "<TMP>/mut6_bypass_alignment.pep",
        "entry_expr_stack_demo",
        ("--read-file", "0=<TMP>/mut_trunc35.bin"),
        ("0", "8", "8", "4", "8"),
    ),
    (
        "bypass_unclosed_check",
        "<TMP>/mut7_bypass_unclosed.pep",
        "entry_expr_stack_demo",
        ("--read-file", "0=<TMP>/mut_unclosed24.bin"),
        ("0", "8", "8", "4", "8"),
    ),
)

KNOWN_REPO_REL_PATHS: tuple[str, ...] = (
    "verification/r3_tables.pep",
    "verification/r3_retries.pep",
    "verification/r3_numerics.pep",
    "examples/previous.pep",
    "examples/scene/main.pep",
    "stdlib/geometry.pep",
    "examples/scene/motion.pep",
    "stdlib/math.pep",
)

_RE_BUILT_BIN = re.compile(r"^(r3_tables|r3_retries|r3_numerics)__([a-z0-9_]+)__(O0|O2)$")
_RE_MUT_BIN = re.compile(r"^mut_([a-z0-9_]+)_(O0|O2)$")


def exe_suffix() -> str:
    return ".exe" if os.name == "nt" else ""


def _is_hex64(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(c in "0123456789abcdef" for c in val)


def _normalize_system_name(name: Any) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    low = name.strip().lower()
    if low.startswith(("darwin", "macos", "mac os", "osx")):
        return "Darwin"
    if low.startswith("linux"):
        return "Linux"
    if low.startswith(("windows", "win32", "cygwin", "msys")):
        return "Windows"
    return name.strip()


def _normalize_machine_name(mach: Any) -> str | None:
    if not isinstance(mach, str) or not mach.strip():
        return None
    low = mach.strip().lower()
    if low in ("amd64", "x86_64", "x64", "em64t"):
        return "x86_64"
    if low in ("arm64", "aarch64"):
        return "arm64"
    return mach.strip()


def expected_b_sha256_for_host() -> str | None:
    sys_norm = _normalize_system_name(platform.system())
    mach_norm = _normalize_machine_name(platform.machine())
    if sys_norm is None or mach_norm is None:
        return None
    return PINNED_B_SHA256_BY_PLATFORM.get((sys_norm, mach_norm))


class VerificationError(RuntimeError):
    """Assertion-safe verification failure (never stripped by python3 -O)."""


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
# Independent Python oracles (FNV-1a 64-bit, rolling hashes, value parser)
# ---------------------------------------------------------------------------


def oracle_fnv1a64(data: bytes) -> int:
    h = 14_695_981_039_346_656_037
    mask = (1 << 64) - 1
    for b in data:
        h = ((h ^ b) * 1_099_511_628_211) & mask
    return h


def oracle_source_id_k(data: bytes) -> str:
    return f"k-{len(data)}-{oracle_fnv1a64(data):016x}"


def oracle_source_id_pkg(units: list[bytes]) -> tuple[int, int, str]:
    buf = bytearray()
    for u in units:
        buf.extend(struct.pack("<I", len(u)))
        buf.extend(u)
    h = oracle_fnv1a64(bytes(buf))
    return len(buf), h, f"m-{len(buf)}-{h:016x}"


def oracle_hash_step(h: int, x: int) -> int:
    return ((((h % 65521) * 257 + x) & 0xFFFFFFFF) % 4294967291 + 1) & 0xFFFFFFFF


def oracle_f32_bits_from_float(x: float) -> int:
    return struct.unpack(">I", struct.pack(">f", x))[0]


def oracle_parse_pepola_decimal(text: str) -> dict[str, Any]:
    """Independent reference matching src/data.rs#L144 & numeric_oracle.py."""
    if len(text) == 0 or len(text) > 64:
        return {"status": "syntax_err"}
    neg = text.startswith("-")
    raw = text[1:] if neg else text
    if "e" in raw:
        mant, exp = raw.split("e", 1)
    else:
        mant, exp = raw, None
    if "." not in mant:
        return {"status": "syntax_err"}
    whole, frac = mant.split(".", 1)
    is_digits = lambda s: len(s) > 0 and all("0" <= c <= "9" for c in s)
    is_num = lambda s: is_digits(s) and (len(s) == 1 or not s.startswith("0"))
    if not is_num(whole) or not is_digits(frac):
        return {"status": "syntax_err"}
    if exp is not None:
        e_body = exp[1:] if exp.startswith("-") else exp
        if not is_num(e_body):
            return {"status": "syntax_err"}
    val = no.rounded(text)
    if val in (float("inf"), float("-inf")):
        return {"status": "nonfinite", "raw_neg": neg}
    if val == 0.0:
        raw_bits = 0x80000000 if neg else 0
        return {
            "status": "ok",
            "raw_neg": neg,
            "raw_bits": raw_bits,
            "norm_bits": 0,
            "printed": "0.0",
        }
    bits = oracle_f32_bits_from_float(val)
    return {
        "status": "ok",
        "raw_neg": neg,
        "raw_bits": bits,
        "norm_bits": bits,
        "printed": no.canonical(val),
    }


# ---------------------------------------------------------------------------
# Recursive-descent PePoLa value parser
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
        if ch == '"':
            self.i += 1
            out: list[str] = []
            while self.i < self.n:
                c = self.s[self.i]
                self.i += 1
                if c == '"':
                    return "".join(out)
                if c == "\\":
                    require(self.i < self.n, "unterminated escape in text value")
                    e = self.s[self.i]
                    self.i += 1
                    mapping = {'"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
                    require(e in mapping, f"bad escape \\{e}")
                    out.append(mapping[e])
                else:
                    out.append(c)
            raise VerificationError("unterminated string value")
        if ch.isdigit() or (ch == "-" and self.i + 1 < self.n and self.s[self.i + 1].isdigit()):
            j = self.i + (1 if ch == "-" else 0)
            while j < self.n and (self.s[j].isdigit() or self.s[j] in ".e-"):
                if self.s[j] == "-" and (j == self.i or self.s[j - 1] != "e"):
                    break
                j += 1
            tok = self.s[self.i : j]
            self.i = j
            return int(tok) if "." not in tok and "e" not in tok else tok
        if ch.isalpha() or ch == "_":
            j = self.i
            while j < self.n and (self.s[j].isalnum() or self.s[j] == "_"):
                j += 1
            ident = self.s[self.i : j]
            self.i = j
            self._ws()
            if self.i < self.n and self.s[self.i] == "(":
                self.i += 1
                args: list[Any] = []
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
    require(p.i == p.n, f"trailing text {text[p.i:]!r} in {text!r}")
    return val


def decode_enum(val: Any, name: str) -> str:
    require(
        isinstance(val, tuple) and val[0] == name and len(val[1]) == 1 and isinstance(val[1][0], str),
        f"expected {name}(variant), got {val!r}",
    )
    return val[1][0]


def decode_slice16(val: Any) -> bytes:
    require(
        isinstance(val, tuple) and val[0] == "byte_slice16" and len(val[1]) == 2,
        f"expected byte_slice16, got {val!r}",
    )
    cnt, lst = val[1]
    require(isinstance(cnt, int) and 0 <= cnt <= 16, f"bad slice16 count {cnt!r}")
    require(isinstance(lst, tuple) and lst[0] == "list" and len(lst[1]) == 16, f"bad list16 {lst!r}")
    raw = []
    for item in lst[1]:
        require(isinstance(item, tuple) and item[0] == "u8" and len(item[1]) == 1, f"bad u8 {item!r}")
        raw.append(item[1][0])
    require(all(b == 0 for b in raw[cnt:]), f"non-zero tail padding in byte_slice16: {raw[cnt:]!r}")
    return bytes(raw[:cnt])


# ---------------------------------------------------------------------------
# Compiler identity & per-identity resource conservation
# ---------------------------------------------------------------------------


def verify_compiler_identity(
    compiler: Path,
    *,
    mode: str = "verify",
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify frozen Phase 5 reference compiler B BEFORE executing it."""
    require(mode in ("verify", "dev"), f"invalid mode {mode!r}")
    resolved = compiler.resolve()
    require(resolved.is_file(), f"compiler not found: {resolved}")
    if os.name != "nt":
        require(os.access(resolved, os.X_OK), f"compiler not executable: {resolved}")

    # Compute digest BEFORE executing compiler so a malicious/wrong binary is never launched!
    actual_sha = sha256_file(resolved)
    sys_norm = _normalize_system_name(platform.system()) or platform.system()
    mach_norm = _normalize_machine_name(platform.machine()) or platform.machine()
    plat_key = (sys_norm, mach_norm)
    host_pin = PINNED_B_SHA256_BY_PLATFORM.get(plat_key)

    norm_expected: str | None = None
    if expected_sha256 is not None:
        norm_expected = expected_sha256.strip().lower()
        require(_is_hex64(norm_expected), f"invalid expected_sha256: {expected_sha256!r}")

    if host_pin is not None:
        if mode == "verify":
            require(
                norm_expected is None or norm_expected == host_pin,
                f"verify mode forbids overriding pinned host B SHA-256 ({host_pin}) with {norm_expected}",
            )
        pinned_sha: str | None = host_pin
    else:
        pinned_sha = norm_expected

    if mode == "verify":
        require(
            pinned_sha is not None,
            f"no pinned B SHA-256 recorded for platform {plat_key}; pass --expected-compiler-sha256 to run verify mode",
        )
        require(
            actual_sha == pinned_sha,
            f"same-version compiler rejected before execution: expected frozen B SHA-256 "
            f"{pinned_sha}, got {actual_sha} at {resolved}",
        )

    proc = subprocess.run(
        [str(resolved), "--version"],
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    require(proc.returncode == 0, f"compiler --version exited {proc.returncode}: {proc.stderr!r}")
    version = proc.stdout.strip()
    require(version == PINNED_B_VERSION, f"unexpected compiler version {version!r}")
    return {
        "mode": mode,
        "compiler_path": str(resolved),
        "compiler_sha256": actual_sha,
        "pinned_sha256": pinned_sha,
        "pinned_commit": PINNED_B_COMMIT,
        "version": version,
        "platform": {"system": sys_norm, "machine": mach_norm},
        "verified_b": (pinned_sha is not None and actual_sha == pinned_sha),
    }


def extract_resource_events(stderr_or_events: str | list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(stderr_or_events, list):
        events_out: list[dict[str, Any]] = []
        for idx, ev in enumerate(stderr_or_events):
            require(
                isinstance(ev, dict) and isinstance(ev.get("event"), str),
                f"malformed resource trace event at index {idx}: {ev!r}",
            )
            events_out.append(ev)
        return events_out
    require(isinstance(stderr_or_events, str), f"expected str or list[dict], got {type(stderr_or_events).__name__}")
    events: list[dict[str, Any]] = []
    for line in stderr_or_events.splitlines():
        line = line.strip()
        if not line:
            continue
        ev = json.loads(line)
        require(isinstance(ev, dict) and isinstance(ev.get("event"), str), f"malformed resource trace line: {line!r}")
        events.append(ev)
    return events


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def verify_resource_conservation(
    stderr_text: str | list[dict[str, Any]],
    *,
    expect_events: bool = True,
    max_bytes: int | None = None,
    expect_abort: bool = False,
) -> dict[str, Any]:
    events = extract_resource_events(stderr_text)
    if expect_events:
        require(len(events) > 0, "expected non-empty --resource-trace events")
    active_bufs: dict[int, int] = {}
    active_files: set[int] = set()
    uncertain_files: set[int] = set()
    seen_ids: set[int] = set()
    released_ids: set[int] = set()
    recovery_ids: set[int] = set()
    pending_reclaim: set[int] = set()
    live_bytes = 0
    peak_bytes = 0
    file_opens = 0
    file_closes = 0
    file_close_fails = 0
    file_reads = 0
    file_read_fails = 0
    file_cancels = 0
    buf_allocs = 0
    buf_frees = 0
    saw_abort = False

    for ev in events:
        kind = ev["event"]
        require(kind in RESOURCE_EVENTS, f"unknown resource event {kind!r}: {ev}")
        if saw_abort and kind != "supervisor_reclaim":
            raise VerificationError(f"unexpected resource event {kind!r} after abort_halt: {ev}")

        if kind == "buf_alloc":
            rid = ev.get("id")
            sz = ev.get("bytes")
            require(_is_strict_int(rid) and rid not in seen_ids, f"duplicate/invalid buf_alloc id {rid!r}: {ev}")
            require(_is_strict_int(sz) and sz >= 0, f"invalid buf_alloc bytes: {ev}")
            seen_ids.add(rid)
            active_bufs[rid] = sz
            live_bytes += sz
            peak_bytes = max(peak_bytes, live_bytes)
            if "live_bytes" in ev:
                require(ev["live_bytes"] == live_bytes, f"live_bytes mismatch on buf_alloc: {ev} vs {live_bytes}")
            if "peak_bytes" in ev:
                require(ev["peak_bytes"] == peak_bytes, f"peak_bytes mismatch on buf_alloc: {ev} vs {peak_bytes}")
            buf_allocs += 1
        elif kind == "buf_free":
            rid = ev.get("id")
            sz = ev.get("bytes")
            require(_is_strict_int(rid) and rid in active_bufs, f"buf_free without active buf id {rid!r}: {ev}")
            cap = active_bufs.pop(rid)
            require(_is_strict_int(sz) and sz == cap, f"buf_free bytes mismatch: {ev} vs {cap}")
            require(rid not in released_ids, f"double buf_free id {rid}")
            released_ids.add(rid)
            live_bytes -= cap
            if "live_bytes" in ev:
                require(ev["live_bytes"] == live_bytes, f"live_bytes mismatch on buf_free: {ev} vs {live_bytes}")
            if "peak_bytes" in ev:
                require(ev["peak_bytes"] == peak_bytes, f"peak_bytes mismatch on buf_free: {ev} vs {peak_bytes}")
            buf_frees += 1
        elif kind == "buf_alloc_fail":
            require(_is_strict_int(ev.get("bytes")) and ev["bytes"] >= 0, f"invalid buf_alloc_fail: {ev}")
            require(isinstance(ev.get("error"), str), f"missing error in buf_alloc_fail: {ev}")
        elif kind == "file_open":
            rid = ev.get("id")
            require(_is_strict_int(rid) and rid not in seen_ids, f"duplicate/invalid file_open id {rid!r}: {ev}")
            if "slot" in ev:
                slot = ev["slot"]
                require(_is_strict_int(slot) and 0 <= slot < 8, f"invalid file_open slot: {ev}")
            seen_ids.add(rid)
            active_files.add(rid)
            file_opens += 1
        elif kind == "file_open_fail":
            require(_is_strict_int(ev.get("slot")), f"invalid file_open_fail slot: {ev}")
            require(isinstance(ev.get("error"), str), f"missing error in file_open_fail: {ev}")
        elif kind == "file_read":
            rid = ev.get("id")
            bid = ev.get("buf_id")
            nbytes = ev.get("bytes")
            require(
                _is_strict_int(rid) and rid in active_files,
                f"file_read for inactive/unknown file id {rid!r}: {ev}",
            )
            require(
                _is_strict_int(bid) and bid in active_bufs,
                f"file_read for inactive/unknown buf_id {bid!r}: {ev}",
            )
            require(
                _is_strict_int(nbytes) and 0 <= nbytes <= active_bufs[bid],
                f"file_read bytes {nbytes!r} out of range for buf cap {active_bufs[bid]}: {ev}",
            )
            file_reads += 1
        elif kind == "file_read_fail":
            rid = ev.get("id")
            require(
                _is_strict_int(rid) and rid in active_files,
                f"file_read_fail for inactive/unknown file id {rid!r}: {ev}",
            )
            if "buf_id" in ev:
                bid = ev.get("buf_id")
                require(
                    _is_strict_int(bid) and bid in active_bufs,
                    f"file_read_fail for inactive/unknown buf_id {bid!r}: {ev}",
                )
            require(isinstance(ev.get("error"), str), f"missing error in file_read_fail: {ev}")
            file_read_fails += 1
        elif kind == "file_cancel":
            rid = ev.get("id")
            require(
                _is_strict_int(rid) and rid in active_files,
                f"file_cancel for inactive/unknown file id {rid!r}: {ev}",
            )
            file_cancels += 1
        elif kind in ("file_close", "file_close_fail"):
            rid = ev.get("id")
            require(_is_strict_int(rid) and rid in active_files, f"{kind} without active file id {rid!r}: {ev}")
            active_files.remove(rid)
            require(rid not in released_ids, f"double close id {rid}")
            released_ids.add(rid)
            if kind == "file_close":
                file_closes += 1
            else:
                file_close_fails += 1
        elif kind == "file_close_uncertain":
            rid = ev.get("id")
            require(_is_strict_int(rid) and rid in active_files, f"uncertain close without active file {rid!r}: {ev}")
            active_files.remove(rid)
            uncertain_files.add(rid)
        elif kind == "recovery_transfer":
            rid = ev.get("id")
            require(
                _is_strict_int(rid) and rid in uncertain_files,
                f"recovery_transfer without file_close_uncertain for id {rid!r}: {ev}",
            )
            uncertain_files.remove(rid)
            recovery_ids.add(rid)
            if "recovery_live" in ev:
                require(ev["recovery_live"] == len(recovery_ids), f"recovery_live mismatch: {ev}")
        elif kind == "abort_halt":
            require(not saw_abort, f"duplicate abort_halt event: {ev}")
            expected_ids = sorted(active_files | set(active_bufs.keys()))
            if "identities" in ev:
                require(
                    ev["identities"] == expected_ids,
                    f"abort_halt identities {ev['identities']} != active {expected_ids}",
                )
            saw_abort = True
            pending_reclaim = set(expected_ids)
        elif kind == "supervisor_reclaim":
            require(saw_abort, f"supervisor_reclaim without abort_halt: {ev}")
            rid = ev.get("id")
            require(
                _is_strict_int(rid) and rid in pending_reclaim,
                f"supervisor_reclaim for unexpected/duplicate id {rid!r}: {ev}",
            )
            pending_reclaim.remove(rid)
            rk = str(ev.get("kind"))
            if rk == "buf":
                require(rid in active_bufs, f"bad supervisor_reclaim buf id {rid}")
                cap = active_bufs.pop(rid)
                require(ev.get("bytes") == cap, f"supervisor_reclaim bytes mismatch: {ev} vs {cap}")
                live_bytes -= cap
            elif rk == "file":
                require(rid in active_files, f"bad supervisor_reclaim file id {rid}")
                active_files.remove(rid)
            else:
                raise VerificationError(f"unknown supervisor_reclaim kind: {ev}")
            released_ids.add(rid)

    require(saw_abort == expect_abort, f"abort mismatch: saw={saw_abort}, expect={expect_abort}")
    require(len(active_bufs) == 0, f"leaked active buffers at exit: {active_bufs}")
    require(len(active_files) == 0, f"leaked active files at exit: {active_files}")
    require(len(uncertain_files) == 0, f"untransferred uncertain files at exit: {uncertain_files}")
    require(len(pending_reclaim) == 0, f"unreclaimed abort_halt identities at exit: {sorted(pending_reclaim)}")
    require(live_bytes == 0, f"non-zero live_bytes at exit: {live_bytes}")
    for rid in seen_ids:
        cnt = int(rid in released_ids) + int(rid in recovery_ids)
        require(cnt == 1, f"resource id {rid} violated conservation (rel+rec={cnt})")
    if max_bytes is not None:
        require(peak_bytes <= max_bytes, f"peak_bytes {peak_bytes} exceeded budget {max_bytes}")
    return {
        "event_count": len(events),
        "buf_allocs": buf_allocs,
        "buf_frees": buf_frees,
        "file_opens": file_opens,
        "file_reads": file_reads,
        "file_read_fails": file_read_fails,
        "file_cancels": file_cancels,
        "file_closes": file_closes,
        "file_close_fails": file_close_fails,
        "peak_bytes": peak_bytes,
        "end_live_bytes": live_bytes,
    }


def strip_trace_identity_fields(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stripped = []
    for ev in events:
        copy = {k: v for k, v in ev.items() if k not in ("v", "tool_version", "source_id")}
        stripped.append(copy)
    return stripped


# ---------------------------------------------------------------------------
# Shared stdin source generators & canonical command normalization
# ---------------------------------------------------------------------------


def _t5_static_controls() -> list[tuple[str, str, int, str, str]]:
    return [
        ("u8_256_t001", "module m\nfn main()->u8!{}=u8(256)\n", 1, "T001", "types"),
        ("u8_var_s001", "module m\nfn main(x:u32)->u8!{}=u8(x)\n", 1, "S001", "forms"),
        (
            "borrowed_view_param_r001",
            "module m\nfn h(x:byte_buf)->u32!{}=0\nfn main()->u32!{alloc}=res(buf_new(4),b,borrow(b,v,h(v)),e,0)\n",
            1,
            "R001",
            "ownership",
        ),
        (
            "owned_struct_scalar_field_r001",
            "module m\nstruct boxb(b:byte_buf,n:u32)\nfn main()->u32!{alloc}=res(buf_new(4),b,field(boxb(move_out(b),7),n),e,0)\n",
            1,
            "R001",
            "ownership",
        ),
    ]


def _t6_src_4097() -> str:
    z256 = ",".join("0" for _ in range(256))
    return (
        f"module m\nfn z256()->list(u32,256)!{{}}=list({z256})\n"
        "fn main()->u32!{}=let(r,z256(),let(p,list(r,r,r,r,r,r,r,r,r,r,r,r,r,r,r,r),opt(updated(p,0,r),0,q,1)))\n"
    )


def _t7_diag_cases() -> list[tuple[str, str, int, str, str]]:
    args257 = ",".join("0" for _ in range(257))
    return [
        ("list_expr_257", f"module m\nfn main()->u32!{{}}=len(list({args257}))\n", 1, "S001", "forms"),
        ("list_type_257", "module m\nfn main(x:list(u32,257))->u32!{}=0\n", 4, "L001", "syntax"),
        (
            "list_257_plus_unknown_param_type",
            f"module m\nfn main(x:nope)->u32!{{}}=len(list({args257}))\n",
            1,
            "T001",
            "types",
        ),
        (
            "list_257_plus_bad_ret_type",
            f"module m\nfn main()->nope!{{}}=len(list({args257}))\n",
            1,
            "T001",
            "types",
        ),
        (
            "list_257_plus_param_conflict",
            f"module m\nfn main(main:u32)->u32!{{}}=len(list({args257}))\n",
            1,
            "N001",
            "names",
        ),
        (
            "list_257_plus_later_fn_bad_sig",
            f"module m\nfn a()->u32!{{}}=len(list({args257}))\nfn main(x:nope)->u32!{{}}=0\n",
            1,
            "T001",
            "types",
        ),
    ]


def _t8_src_17() -> str:
    stmts17 = ",".join(
        f'set(tot,add(tot,accept_retry(using_file(slot,f{i},let(e{i},io_failure(io_error(read_failed),none,0),'
        f'res(buf_new(4),b{i},let(s{i},"r17_{i:02d}",let(m{i},move_out(b{i}),if(eq(len(s{i}),6),err(e{i}),'
        f'ok(borrow(m{i},r{i},buf_cap(r{i})))))),eb{i},err(e{i})))))))'
        for i in range(17)
    )
    return (
        f"module r17\nfn accept_retry(r:result(u32,io_failure))->u32!{{}}=res(r,x,x,ef,1)\n"
        f"fn main(slot:u32)->u32!{{alloc,io}}=var(tot,0,seq({stmts17},tot))\n"
    )


def _t8_b_retry_neg_cases() -> list[tuple[str, str, str, str | None]]:
    return [
        (
            "both_attempts_fail_retains_first",
            "module m\nfn main(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,let(x,u8(1),err(x)))\n",
            "T001",
            "io_error",
        ),
        (
            "non_t001_n001",
            "module m\nfn main(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,let(e,io_failure(io_error(read_failed),none,0),seq(let(z,no_such_fn(1),unit),err(e))))\n",
            "N001",
            None,
        ),
        (
            "non_t001_s001",
            "module m\nfn main(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,let(e,io_failure(io_error(read_failed),none,0),seq(let(z,add(1),unit),err(e))))\n",
            "S001",
            None,
        ),
        (
            "non_t001_r001",
            "module m\nfn main(slot:u32)->result(u32,io_failure)!{alloc,io}=using_file(slot,f,let(e,io_failure(io_error(read_failed),none,0),res(buf_new(4),b,move(b,b2,let(k,borrow(b,v,buf_len(v)),err(e))),eb,err(e))))\n",
            "R001",
            None,
        ),
    ]


def _t10c_b_src(s: str) -> bytes:
    return f"module t\nfn main()->f32!{{}}={s}\n".encode("ascii")


def _norm_slashes(path_str: str) -> str:
    return path_str.replace("\\", "/")


def _canonicalize_file_arg(raw: str, *, allow_stdin_dash: bool = False) -> str:
    require(isinstance(raw, str) and len(raw) > 0, f"empty path arg in cmd: {raw!r}")
    if allow_stdin_dash and raw == "-":
        return "-"
    norm = _norm_slashes(raw)
    for rel in KNOWN_REPO_REL_PATHS:
        if norm == rel or norm.endswith("/" + rel):
            return f"<REPO>/{rel}"
    base = norm.rsplit("/", 1)[-1]
    require(bool(base) and base not in (".", ".."), f"invalid path basename in cmd: {raw!r}")
    return f"<TMP>/{base}"


def _canonicalize_bin_arg(raw: str, *, expected_opt: str | None = None, eff_sys: str | None = None) -> str:
    require(isinstance(raw, str) and len(raw) > 0, f"empty binary path in cmd: {raw!r}")
    norm = _norm_slashes(raw)
    parts = norm.split("/")
    base = parts[-1]
    if eff_sys == "Windows":
        require(base.lower().endswith(".exe"), f"Windows native binary must end with .exe: {raw!r}")
        stem = base[:-4]
    elif eff_sys in ("Darwin", "Linux"):
        require(not base.lower().endswith(".exe"), f"POSIX native binary must not end with .exe: {raw!r}")
        stem = base
    else:
        stem = base[:-4] if base.lower().endswith(".exe") else base

    m_built = _RE_BUILT_BIN.match(stem)
    if m_built is not None:
        require(len(parts) >= 2 and parts[-2] == "bins", f"compiled binary must reside under bins/: {raw!r}")
        mod_name, entry_name, opt = m_built.group(1), m_built.group(2), m_built.group(3)
        require(entry_name in MODULE_ENTRIES[mod_name], f"unknown module entry in binary path: {raw!r}")
        if expected_opt is not None:
            require(opt == expected_opt, f"binary opt {opt!r} != expected {expected_opt!r} in {raw!r}")
        return f"<BIN:{mod_name}::{entry_name}:{opt}>"

    m_mut = _RE_MUT_BIN.match(stem)
    if m_mut is not None:
        mtag, opt = m_mut.group(1), m_mut.group(2)
        if expected_opt is not None:
            require(opt == expected_opt, f"mutant binary opt {opt!r} != expected {expected_opt!r} in {raw!r}")
        return f"<TMP>/mut_{mtag}_{opt}"

    raise VerificationError(f"unrecognized native binary path in cmd: {raw!r}")


def canonicalize_r3_cmd(
    cmd: Any,
    *,
    route: str,
    compiler_path: str | None = None,
    eff_sys: str | None = None,
) -> list[str]:
    """Normalize host-dependent paths in a logged command while binding every flag, fixture, entry, and arg."""
    require(
        isinstance(cmd, list) and len(cmd) >= 1 and all(isinstance(tok, str) for tok in cmd),
        f"malformed cmd list: {cmd!r}",
    )
    out: list[str] = []
    if route in ("compiler", "interp", "build-O0", "build-O2"):
        if compiler_path is not None:
            require(
                _norm_slashes(cmd[0]) == _norm_slashes(compiler_path),
                f"cmd[0] compiler path mismatch: got {cmd[0]!r}, expected {compiler_path!r}",
            )
        out.append("<COMPILER>")
    elif route in ("O0", "O2"):
        out.append(_canonicalize_bin_arg(cmd[0], expected_opt=route, eff_sys=eff_sys))
    else:
        raise VerificationError(f"unrecognized route {route!r} for cmd canonicalization")

    i = 1
    n = len(cmd)
    while i < n:
        tok = cmd[i]
        if tok == "--":
            out.extend(cmd[i:])
            break
        if i == 1 and route in ("compiler", "interp", "build-O0", "build-O2") and tok in ("fmt", "check", "build", "run", "emit-c"):
            out.append(tok)
            if i + 1 < n:
                out.append(_canonicalize_file_arg(cmd[i + 1], allow_stdin_dash=True))
                i += 2
            else:
                i += 1
            continue
        if tok == "-o":
            require(i + 1 < n, f"missing -o argument in cmd: {cmd!r}")
            exp_opt = route.split("-", 1)[1] if route.startswith("build-") else None
            out.append("-o")
            out.append(_canonicalize_bin_arg(cmd[i + 1], expected_opt=exp_opt, eff_sys=eff_sys))
            i += 2
            continue
        if tok == "--read-file":
            require(i + 1 < n and "=" in cmd[i + 1], f"malformed --read-file argument in cmd: {cmd!r}")
            slot, fpath = cmd[i + 1].split("=", 1)
            out.append("--read-file")
            out.append(f"{slot}={_canonicalize_file_arg(fpath)}")
            i += 2
            continue
        if tok == "--io-fixture":
            require(i + 1 < n, f"missing --io-fixture argument in cmd: {cmd!r}")
            out.append("--io-fixture")
            out.append(_canonicalize_file_arg(cmd[i + 1]))
            i += 2
            continue
        out.append(tok)
        i += 1
    return out


# ---------------------------------------------------------------------------
# Authoritative pre-execution R3 plan (predictions.json)
# ---------------------------------------------------------------------------


def expected_r3_plan() -> list[dict[str, Any]]:
    """Deterministic exact manifest of every single planned run across all 12 R3 groups + build."""
    plan: list[dict[str, Any]] = []

    def add_one(
        group: str,
        tag: str,
        route: str,
        canonical_cmd: list[str],
        *,
        expected_exit: int = 0,
        expected_symbol: str | None = None,
        expect_resource_trace: bool = False,
        expected_stdin_sha256: str | None = None,
    ) -> None:
        plan.append(
            {
                "group": group,
                "tag": tag,
                "route": route,
                "expected_exit": expected_exit,
                "expected_count": 1,
                "canonical_cmd": canonical_cmd,
                "expected_symbol": expected_symbol,
                "expect_resource_trace": expect_resource_trace,
                "expected_stdin_sha256": expected_stdin_sha256,
            }
        )

    def add_parity(
        group: str,
        tag: str,
        mod_name: str,
        entry: str,
        *,
        extra_flags: list[str] | None = None,
        args: list[str] | None = None,
        expected_exit: int = 0,
        expect_resource_trace: bool = True,
        expected_symbol: str | None = None,
    ) -> None:
        sym = entry if expected_symbol is None else expected_symbol
        trace_flag = ["--resource-trace"] if expect_resource_trace else []
        flags = list(extra_flags or [])
        tail = ["--", *args] if args else []
        for route in ("interp", "O0", "O2"):
            if route == "interp":
                ccmd = [
                    "<COMPILER>",
                    "run",
                    f"<REPO>/verification/{mod_name}.pep",
                    "--entry",
                    entry,
                    "--json",
                    *trace_flag,
                    *flags,
                    *tail,
                ]
            else:
                ccmd = [f"<BIN:{mod_name}::{entry}:{route}>", "--json", *trace_flag, *flags, *tail]
            add_one(
                group,
                tag,
                route,
                ccmd,
                expected_exit=expected_exit,
                expected_symbol=sym,
                expect_resource_trace=expect_resource_trace,
            )

    # Build & preflight checks
    for mod_name in ("r3_tables", "r3_retries", "r3_numerics"):
        pep_rel = f"<REPO>/verification/{mod_name}.pep"
        add_one("build", f"fmt_check:{mod_name}", "compiler", ["<COMPILER>", "fmt", pep_rel, "--check", "--json"])
        add_one("build", f"check:{mod_name}", "compiler", ["<COMPILER>", "check", pep_rel, "--json"])
        for entry in MODULE_ENTRIES[mod_name]:
            key = f"{mod_name}::{entry}"
            add_one(
                "build",
                f"native_preflight:{key}",
                "compiler",
                ["<COMPILER>", "check", pep_rel, "--native", "--entry", entry, "--json"],
            )
            add_one(
                "build",
                f"build:{key}:O0",
                "build-O0",
                ["<COMPILER>", "build", pep_rel, "--entry", entry, "--target", "host", "--opt", "0", "--json", "-o", f"<BIN:{key}:O0>"],
                expected_symbol=entry,
            )
            add_one(
                "build",
                f"build:{key}:O2",
                "build-O2",
                ["<COMPILER>", "build", pep_rel, "--entry", entry, "--target", "host", "--opt", "2", "--json", "-o", f"<BIN:{key}:O2>"],
                expected_symbol=entry,
            )

    # T1
    add_parity(
        "T1_add_10_20",
        "T1_add_10_20",
        "r3_tables",
        "entry_add_demo",
        extra_flags=["--read-file", "0=<TMP>/add_10_20.src"],
        args=["0"],
    )
    add_parity(
        "T1_add_10_20",
        "T1_add_over65_reject",
        "r3_tables",
        "entry_add_demo",
        extra_flags=["--read-file", "0=<TMP>/add_over65.src"],
        args=["0"],
    )

    # T2
    t2_cases = [
        ("T2_names_1rep", "names_fixture.bin", ["0", "1054", "1060", "1060", "1124", "1124", "1188", "1"]),
        ("T2_names_8reps", "names_fixture.bin", ["0", "1054", "1060", "1060", "1124", "1124", "1188", "8"]),
        ("T2_names_103_reject", "names_103.bin", ["0", "0", "1", "0", "1", "0", "1", "1"]),
        ("T2_names_rev_query_span", "names_rev_q.bin", ["0", "5", "2", "0", "1", "0", "1", "1"]),
        ("T2_names_rev_decl_span", "names_rev_d.bin", ["0", "0", "1", "0", "1", "0", "1", "1"]),
    ]
    for tag, fname, pos_args in t2_cases:
        add_parity(
            "T2_names_siblings_long_misses",
            tag,
            "r3_tables",
            "entry_names_demo",
            extra_flags=["--read-file", f"0=<TMP>/{fname}"],
            args=pos_args,
        )

    # T3 (including all Issue A framing/unclosed/recovery cases)
    t3_named_inputs: dict[str, tuple[str, list[str]]] = {
        "T3a_deep20": ("ops_deep20.bin", ["0", "32", "32", "24", "32"]),
        "T3b_wide_nested": ("ops_wide.bin", ["0", "32", "32", "16", "32"]),
        "T3c_stack_overflow": ("ops_stack_ovf.bin", ["0", "8", "8", "4", "8"]),
        "T3d_stack_underflow": ("ops_stack_unf.bin", ["0", "8", "8", "4", "8"]),
        "T3e_node_full": ("ops_node_full.bin", ["0", "4", "8", "4", "8"]),
        "T3f_child_full": ("ops_child_full.bin", ["0", "8", "2", "4", "8"]),
        "T3g_stale_id_reuse": ("ops_stale_reuse.bin", ["0", "4", "4", "4", "4"]),
    }
    for tag in T3_EXPECTED_ERRS:
        fname, pos_args = t3_named_inputs.get(tag, (f"{tag}.bin", ["0", "8", "8", "4", "8"]))
        add_parity(
            "T3_expr_stack_deep_wide_bounds_stale",
            tag,
            "r3_tables",
            "entry_expr_stack_demo",
            extra_flags=["--read-file", f"0=<TMP>/{fname}"],
            args=pos_args,
        )

    # T4
    for vname in T4_VARIANT_NAMES:
        for entry_name, label in (("entry_a3_separate", "separate_4bufs"), ("entry_a3_packed", "packed_1buf_helper")):
            add_parity(
                "T4_a3_live_update_rollback_comparison",
                f"T4_a3_{label}_{vname}",
                "r3_tables",
                entry_name,
                extra_flags=["--read-file", f"0=<TMP>/a3_{vname}.src"],
                args=["0"],
            )

    # T5
    add_parity(
        "T5_computed_byte_conv_and_phase5_controls",
        "T5_computed_byte_conv",
        "r3_tables",
        "entry_byte_conv",
        expect_resource_trace=False,
    )
    for cname, src, exp_exit, _, _ in _t5_static_controls():
        add_one(
            "T5_computed_byte_conv_and_phase5_controls",
            f"T5_control:{cname}",
            "compiler",
            ["<COMPILER>", "check", "-", "--json"],
            expected_exit=exp_exit,
            expected_symbol="main",
            expected_stdin_sha256=sha256_bytes(src.encode("utf-8")),
        )

    # T6
    add_parity(
        "T6_cells_4096_vs_updated_4097",
        "T6_page15_updated",
        "r3_tables",
        "entry_page15_updated",
        args=["14", "255", "999"],
        expect_resource_trace=False,
    )
    add_parity(
        "T6_cells_4096_vs_updated_4097",
        "T6_page16_inplace",
        "r3_tables",
        "entry_page16_inplace",
        args=["15", "255", "777"],
        expect_resource_trace=False,
    )
    add_one(
        "T6_cells_4096_vs_updated_4097",
        "T6_page16_updated_4097_l001",
        "compiler",
        ["<COMPILER>", "check", "-", "--json"],
        expected_exit=4,
        expected_symbol="main",
        expected_stdin_sha256=sha256_bytes(_t6_src_4097().encode("utf-8")),
    )

    # T7
    add_parity(
        "T7_wide257_preservation_and_diag_ordering",
        "T7_preserve_257",
        "r3_tables",
        "entry_wide257_preserve",
        args=["257"],
    )
    for cname, src, exp_exit, _, _ in _t7_diag_cases():
        exp_sym = "main" if cname in ("list_expr_257", "list_257_plus_param_conflict") else None
        add_one(
            "T7_wide257_preservation_and_diag_ordering",
            f"T7_diag:{cname}",
            "compiler",
            ["<COMPILER>", "check", "-", "--json"],
            expected_exit=exp_exit,
            expected_symbol=exp_sym,
            expected_stdin_sha256=sha256_bytes(src.encode("utf-8")),
        )

    # T8
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_retry_15",
        "r3_retries",
        "entry_retry_15",
        extra_flags=["--read-file", "0=<TMP>/retry_slot0.bin"],
        args=["0"],
    )
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_retry_16",
        "r3_retries",
        "entry_retry_16",
        extra_flags=["--read-file", "0=<TMP>/retry_slot0.bin"],
        args=["0"],
    )
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_retry_16_fresh_fn",
        "r3_retries",
        "entry_retry_16_fresh",
        extra_flags=["--read-file", "0=<TMP>/retry_slot0.bin"],
        args=["0"],
    )
    add_one(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_emit_c_literal_dedup",
        "compiler",
        ["<COMPILER>", "emit-c", "<REPO>/verification/r3_retries.pep", "--entry", "entry_retry_16"],
    )
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_retry_model",
        "r3_retries",
        "entry_retry_model",
        expect_resource_trace=False,
    )
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_double_failure",
        "r3_retries",
        "entry_double_failure",
        extra_flags=["--io-fixture", "<TMP>/double_fail.fix"],
        args=["0"],
    )
    add_parity(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_nested_triple_failure",
        "r3_retries",
        "entry_nested_triple_failure",
        extra_flags=["--io-fixture", "<TMP>/triple_fail.fix"],
        args=["0", "1"],
    )
    add_one(
        "T8_a4_using_file_retries_and_double_failure",
        "T8_b_17th_retry_t001",
        "compiler",
        ["<COMPILER>", "check", "-", "--json"],
        expected_exit=1,
        expected_symbol="main",
        expected_stdin_sha256=sha256_bytes(_t8_src_17().encode("utf-8")),
    )
    for cname, src, _, _ in _t8_b_retry_neg_cases():
        add_one(
            "T8_a4_using_file_retries_and_double_failure",
            f"T8_b_neg:{cname}",
            "compiler",
            ["<COMPILER>", "check", "-", "--json"],
            expected_exit=1,
            expected_symbol="main",
            expected_stdin_sha256=sha256_bytes(src.encode("utf-8")),
        )

    # T9
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9a_k_previous",
        "r3_numerics",
        "entry_source_id_k",
        extra_flags=["--read-file", "0=<REPO>/examples/previous.pep"],
        args=["0"],
    )
    add_one(
        "T9_source_id_64bit_k_and_packages",
        "T9b_b_ws",
        "compiler",
        ["<COMPILER>", "check", "<TMP>/previous_ws.pep", "--json"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9b_k_ws_edit",
        "r3_numerics",
        "entry_source_id_k",
        extra_flags=["--read-file", "0=<TMP>/previous_ws.pep"],
        args=["0"],
    )
    add_one(
        "T9_source_id_64bit_k_and_packages",
        "T9c_b_m1",
        "compiler",
        ["<COMPILER>", "check", "<TMP>/single_mod.pep", "--json"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9c_named_single",
        "r3_numerics",
        "entry_source_id_pkg",
        extra_flags=["--read-file", "0=<TMP>/single_mod.pep"],
        args=["1"],
    )
    add_one(
        "T9_source_id_64bit_k_and_packages",
        "T9c_b_m1ws",
        "compiler",
        ["<COMPILER>", "check", "<TMP>/single_mod_ws.pep", "--json"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9c_named_ws",
        "r3_numerics",
        "entry_source_id_pkg",
        extra_flags=["--read-file", "0=<TMP>/single_mod_ws.pep"],
        args=["1"],
    )
    add_one(
        "T9_source_id_64bit_k_and_packages",
        "T9d_b_scene",
        "compiler",
        ["<COMPILER>", "check", "<REPO>/examples/scene/main.pep", "--json"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9d_scene_pkg",
        "r3_numerics",
        "entry_source_id_pkg",
        extra_flags=[
            "--read-file",
            "0=<REPO>/examples/scene/main.pep",
            "--read-file",
            "1=<REPO>/stdlib/geometry.pep",
            "--read-file",
            "2=<REPO>/examples/scene/motion.pep",
            "--read-file",
            "3=<REPO>/stdlib/math.pep",
        ],
        args=["4"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9d_scene_reordered",
        "r3_numerics",
        "entry_source_id_pkg",
        extra_flags=[
            "--read-file",
            "0=<REPO>/examples/scene/main.pep",
            "--read-file",
            "1=<REPO>/examples/scene/motion.pep",
            "--read-file",
            "2=<REPO>/stdlib/geometry.pep",
            "--read-file",
            "3=<REPO>/stdlib/math.pep",
        ],
        args=["4"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9e_over65536_reject",
        "r3_numerics",
        "entry_source_id_k",
        extra_flags=["--read-file", "0=<TMP>/max_plus1.bin"],
        args=["0"],
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9e_65535_default_fuel_l001",
        "r3_numerics",
        "entry_source_id_k",
        extra_flags=["--read-file", "0=<TMP>/max_exact.bin"],
        args=["0"],
        expected_exit=4,
        expected_symbol="xor8",
    )
    add_parity(
        "T9_source_id_64bit_k_and_packages",
        "T9e_65535_exact_hash",
        "r3_numerics",
        "entry_source_id_k",
        extra_flags=["--fuel", "25000000", "--read-file", "0=<TMP>/max_exact.bin"],
        args=["0"],
    )

    # T10
    add_parity(
        "T10_decimal_binary32_boundaries_and_signed_zero",
        "T10a_f32_boundaries",
        "r3_numerics",
        "entry_f32_boundaries",
        expect_resource_trace=False,
    )
    for lit in T10B_ROUNDTRIP_LITERALS:
        add_parity(
            "T10_decimal_binary32_boundaries_and_signed_zero",
            f"T10b_rt:{lit}",
            "r3_numerics",
            "entry_f32_bits_roundtrip",
            args=[lit],
            expect_resource_trace=False,
        )
    for idx, s in enumerate(T10C_DECIMAL_CASES):
        exp = oracle_parse_pepola_decimal(s)
        add_parity(
            "T10_decimal_binary32_boundaries_and_signed_zero",
            f"T10c_dec:{s}",
            "r3_numerics",
            "entry_parse_print_f32",
            extra_flags=["--read-file", f"0=<TMP>/dec_{idx}.txt"],
            args=["0"],
        )
        add_one(
            "T10_decimal_binary32_boundaries_and_signed_zero",
            f"T10c_b:{s}",
            "compiler",
            ["<COMPILER>", "run", "-", "--json"],
            expected_exit=0 if exp["status"] == "ok" else 1,
            expected_symbol="main" if exp["status"] == "ok" else None,
            expected_stdin_sha256=sha256_bytes(_t10c_b_src(s)),
        )

    # T11
    vecs = list(no.vectors(32))
    for idx, vec in enumerate(vecs):
        add_parity(
            "T11_vector_length_exact_vs_naive",
            f"T11_exact_{idx:02d}",
            "r3_numerics",
            "entry_hypot3_exact",
            args=list(vec),
            expect_resource_trace=False,
        )
        if idx < 16:
            is_ovf = no.magnitude(vec) == "trap.nonfinite"
            add_parity(
                "T11_vector_length_exact_vs_naive",
                f"T11_builtin_{idx:02d}",
                "r3_numerics",
                "entry_hypot3_builtin",
                args=list(vec),
                expected_exit=3 if is_ovf else 0,
                expect_resource_trace=False,
            )
            if idx in (2, 3, 10, 14):
                add_parity(
                    "T11_vector_length_exact_vs_naive",
                    f"T11_naive_neg_{idx:02d}",
                    "r3_numerics",
                    "entry_hypot3_naive",
                    args=list(vec),
                    expected_exit=3 if idx == 2 else 0,
                    expect_resource_trace=False,
                )

    # T12
    for mtag, mut_pep_canon, entry, extra_flags, pos_args in T12_MUTANT_SPECS:
        flags = list(extra_flags)
        tail = ["--", *pos_args] if pos_args else []
        add_one(
            "T12_planted_negative_controls",
            f"T12_run:{mtag}:interp",
            "interp",
            ["<COMPILER>", "run", mut_pep_canon, "--entry", entry, "--json", *flags, *tail],
            expected_symbol=entry,
            expect_resource_trace=False,
        )
        add_one(
            "T12_planted_negative_controls",
            f"T12_build:{mtag}:O0",
            "build-O0",
            ["<COMPILER>", "build", mut_pep_canon, "--entry", entry, "--target", "host", "--opt", "0", "--json", "-o", f"<TMP>/mut_{mtag}_O0"],
            expected_symbol=entry,
        )
        add_one(
            "T12_planted_negative_controls",
            f"T12_run:{mtag}:O0",
            "O0",
            [f"<TMP>/mut_{mtag}_O0", "--json", *flags, *tail],
            expected_symbol=entry,
            expect_resource_trace=False,
        )
        add_one(
            "T12_planted_negative_controls",
            f"T12_build:{mtag}:O2",
            "build-O2",
            ["<COMPILER>", "build", mut_pep_canon, "--entry", entry, "--target", "host", "--opt", "2", "--json", "-o", f"<TMP>/mut_{mtag}_O2"],
            expected_symbol=entry,
        )
        add_one(
            "T12_planted_negative_controls",
            f"T12_run:{mtag}:O2",
            "O2",
            [f"<TMP>/mut_{mtag}_O2", "--json", *flags, *tail],
            expected_symbol=entry,
            expect_resource_trace=False,
        )

    return plan


def build_predictions_manifest() -> dict[str, Any]:
    plan = expected_r3_plan()
    canonical_plan_bytes = json.dumps(plan, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "schema": "pepola-r3-predictions-v2",
        "expected_test_ids": list(EXPECTED_TEST_IDS),
        "expected_entries": sorted(f"{m}::{e}" for m, es in MODULE_ENTRIES.items() for e in es),
        "total_expected_runs": sum(c["expected_count"] for c in plan),
        "plan_sha256": sha256_bytes(canonical_plan_bytes),
        "cases": plan,
    }


# ---------------------------------------------------------------------------
# R3Runner: builds, runs, checks parity across interp / -O0 / -O2, logs all
# ---------------------------------------------------------------------------


class R3Runner:
    def __init__(
        self,
        *,
        compiler: Path,
        evidence_dir: Path,
        mode: str = "verify",
        expected_sha256: str | None = None,
        allow_existing_dir: bool = False,
    ) -> None:
        self.mode = mode
        self.expected_sha256 = expected_sha256.strip().lower() if isinstance(expected_sha256, str) else expected_sha256
        self.compiler_identity = verify_compiler_identity(compiler, mode=mode, expected_sha256=self.expected_sha256)
        self.compiler = Path(self.compiler_identity["compiler_path"])
        self.evidence_dir = evidence_dir.resolve()
        if self.evidence_dir.exists():
            require(
                allow_existing_dir and len(list(self.evidence_dir.iterdir())) == 0,
                f"evidence directory already exists (refusing to reuse): {self.evidence_dir}",
            )
        else:
            self.evidence_dir.mkdir(parents=True, exist_ok=False)
        self.bin_dir = self.evidence_dir / "bins"
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.blobs_dir = self.evidence_dir / "blobs"
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.raw_log_path = self.evidence_dir / "raw-runs.jsonl"
        self.predictions_path = self.evidence_dir / "predictions.json"
        self.work_log_lines: list[str] = []
        self.run_count = 0
        self._current_group = "build"
        self.built_bins: dict[tuple[str, str, str], Path] = {}
        self.build_matrix: dict[str, dict[str, Any]] = {}
        self.records: dict[str, dict[str, Any]] = {}
        self.measurements: dict[str, Any] = {}

    def _log(self, msg: str) -> None:
        self.work_log_lines.append(msg)

    def _exec(
        self,
        cmd: list[str],
        *,
        tag: str,
        route: str,
        group: str | None = None,
        stdin_bytes: bytes | None = None,
        timeout: float = DEFAULT_TIMEOUT_S,
    ) -> subprocess.CompletedProcess[bytes]:
        t0 = time.monotonic()
        proc = subprocess.run(
            cmd,
            input=stdin_bytes,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        dt_ms = round((time.monotonic() - t0) * 1000.0, 2)
        self.run_count += 1
        stdout_trunc = len(proc.stdout) > INLINE_LIMIT
        stderr_trunc = len(proc.stderr) > INLINE_LIMIT
        stdout_blob: str | None = None
        stderr_blob: str | None = None
        if stdout_trunc:
            stdout_blob = f"blobs/seq_{self.run_count:04d}.stdout.bin"
            (self.evidence_dir / stdout_blob).write_bytes(proc.stdout)
        if stderr_trunc:
            stderr_blob = f"blobs/seq_{self.run_count:04d}.stderr.bin"
            (self.evidence_dir / stderr_blob).write_bytes(proc.stderr)
        stdout_head = proc.stdout[:INLINE_LIMIT].decode("utf-8", errors="replace")
        stderr_head = proc.stderr[:INLINE_LIMIT].decode("utf-8", errors="replace")
        rec = {
            "seq": self.run_count,
            "group": group if group is not None else self._current_group,
            "tag": tag,
            "route": route,
            "cmd": cmd,
            "stdin_sha256": sha256_bytes(stdin_bytes) if stdin_bytes is not None else None,
            "exit": proc.returncode,
            "duration_ms": dt_ms,
            "stdout_bytes": len(proc.stdout),
            "stderr_bytes": len(proc.stderr),
            "stdout_truncated": stdout_trunc,
            "stderr_truncated": stderr_trunc,
            "stdout_utf8_exact": (not stdout_trunc and stdout_head.encode("utf-8") == proc.stdout),
            "stderr_utf8_exact": (not stderr_trunc and stderr_head.encode("utf-8") == proc.stderr),
            "stdout_blob": stdout_blob,
            "stderr_blob": stderr_blob,
            "stdout_sha256": sha256_bytes(proc.stdout),
            "stderr_sha256": sha256_bytes(proc.stderr),
            "stdout_head": stdout_head,
            "stderr_head": stderr_head,
        }
        with self.raw_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, separators=(",", ":")) + "\n")
        return proc

    def build_all_entries(self) -> None:
        """Verify fmt --check, check, check --native, and build -O0 & -O2 for all 23 entries."""
        self._current_group = "build"
        mod_map = {
            "r3_tables": R3_TABLES_PEP,
            "r3_retries": R3_RETRIES_PEP,
            "r3_numerics": R3_NUMERICS_PEP,
        }
        suffix = exe_suffix()
        for mod_name, pep_path in mod_map.items():
            raw_bytes = pep_path.read_bytes()
            p_fmt = self._exec(
                [str(self.compiler), "fmt", str(pep_path), "--check", "--json"],
                tag=f"fmt_check:{mod_name}",
                route="compiler",
            )
            require(p_fmt.returncode == 0, f"fmt --check failed on {pep_path}: {p_fmt.stdout.decode()}")
            p_chk = self._exec(
                [str(self.compiler), "check", str(pep_path), "--json"],
                tag=f"check:{mod_name}",
                route="compiler",
            )
            require(p_chk.returncode == 0, f"check failed on {pep_path}: {p_chk.stdout.decode()}")
            chk_json = json.loads(p_chk.stdout.decode())
            require(chk_json.get("ok") is True, f"check ok!=true on {pep_path}")
            self._log(
                f"Checked {mod_name}.pep ({len(raw_bytes)} B, source_id={chk_json['source_id']}, "
                f"functions={chk_json['functions']})"
            )

            for entry in MODULE_ENTRIES[mod_name]:
                key = f"{mod_name}::{entry}"
                p_nat = self._exec(
                    [str(self.compiler), "check", str(pep_path), "--native", "--entry", entry, "--json"],
                    tag=f"native_preflight:{key}",
                    route="compiler",
                )
                require(p_nat.returncode == 0, f"check --native failed on {key}: {p_nat.stdout.decode()}")
                nat_json = json.loads(p_nat.stdout.decode())
                c_bytes = int(nat_json["native"]["c_bytes"])

                entry_meta: dict[str, Any] = {
                    "module": mod_name,
                    "entry": entry,
                    "source_bytes": len(raw_bytes),
                    "source_sha256": sha256_bytes(raw_bytes),
                    "source_id": chk_json["source_id"],
                    "c_bytes": c_bytes,
                }
                for opt in ("0", "2"):
                    out_bin = self.bin_dir / f"{mod_name}__{entry}__O{opt}{suffix}"
                    p_bld = self._exec(
                        [
                            str(self.compiler),
                            "build",
                            str(pep_path),
                            "--entry",
                            entry,
                            "--target",
                            "host",
                            "--opt",
                            opt,
                            "--json",
                            "-o",
                            str(out_bin),
                        ],
                        tag=f"build:{key}:O{opt}",
                        route=f"build-O{opt}",
                    )
                    require(
                        p_bld.returncode == 0 and out_bin.is_file(),
                        f"build -O{opt} failed on {key}: {p_bld.stdout.decode()} {p_bld.stderr.decode()}",
                    )
                    self.built_bins[(mod_name, entry, f"O{opt}")] = out_bin
                    entry_meta[f"O{opt}_filename"] = out_bin.name
                    entry_meta[f"O{opt}_bytes"] = out_bin.stat().st_size
                    entry_meta[f"O{opt}_sha256"] = sha256_file(out_bin)
                self.build_matrix[key] = entry_meta

    def run_parity(
        self,
        mod_name: str,
        entry: str,
        *,
        tag: str,
        extra_flags: list[str] | None = None,
        args: list[str] | None = None,
        expect_exit: int = 0,
        expect_trace_events: bool = True,
        expect_abort: bool = False,
        max_bytes: int | None = None,
    ) -> dict[str, Any]:
        """Run one case across interp, -O0, and -O2 and assert exact semantic + resource parity."""
        pep_map = {
            "r3_tables": R3_TABLES_PEP,
            "r3_retries": R3_RETRIES_PEP,
            "r3_numerics": R3_NUMERICS_PEP,
        }
        pep_path = pep_map[mod_name]
        flags = list(extra_flags or [])
        pos_args = list(args or [])

        routes_out: dict[str, dict[str, Any]] = {}
        ref_core: dict[str, Any] | None = None
        ref_events: list[dict[str, Any]] | None = None
        ref_rinfo: dict[str, Any] | None = None

        for route in ("interp", "O0", "O2"):
            trace_flag = ["--resource-trace"] if expect_trace_events else []
            if route == "interp":
                cmd = [
                    str(self.compiler),
                    "run",
                    str(pep_path),
                    "--entry",
                    entry,
                    "--json",
                    *trace_flag,
                    *flags,
                ]
            else:
                bin_path = self.built_bins[(mod_name, entry, route)]
                cmd = [str(bin_path), "--json", *trace_flag, *flags]
            if pos_args:
                cmd.append("--")
                cmd.extend(pos_args)

            proc = self._exec(cmd, tag=tag, route=route)
            require(
                proc.returncode == expect_exit,
                f"[{tag}] route={route} exit={proc.returncode} expected={expect_exit} "
                f"stdout={proc.stdout.decode(errors='replace')!r} stderr={proc.stderr.decode(errors='replace')!r}",
            )
            payload = json.loads(proc.stdout.decode("utf-8"))
            stderr_text = proc.stderr.decode("utf-8")
            if not expect_trace_events:
                require(stderr_text == "", f"[{tag}] route={route} unexpected stderr on pure entry: {stderr_text!r}")
            rinfo = verify_resource_conservation(
                stderr_text,
                expect_events=expect_trace_events,
                max_bytes=max_bytes,
                expect_abort=expect_abort,
            )
            stripped_events = strip_trace_identity_fields(extract_resource_events(stderr_text))
            core = {
                "ok": payload.get("ok"),
                "symbol": payload.get("symbol"),
                "type": payload.get("type"),
                "value": payload.get("value"),
                "code": payload.get("code"),
                "steps": payload.get("steps"),
            }
            if ref_core is None:
                ref_core = core
                ref_events = stripped_events
                ref_rinfo = rinfo
            else:
                require(
                    core == ref_core,
                    f"[{tag}] parity mismatch on {route}: got {core!r}, interp had {ref_core!r}",
                )
                require(
                    stripped_events == ref_events,
                    f"[{tag}] resource-trace mismatch on {route}: got {stripped_events!r}, interp had {ref_events!r}",
                )
            routes_out[route] = {
                "exit": proc.returncode,
                "core": core,
                "resources": rinfo,
            }

        assert ref_core is not None and ref_rinfo is not None
        return {
            "tag": tag,
            "routes": ["interp", "O0", "O2"],
            "core": ref_core,
            "resources": ref_rinfo,
            "by_route": routes_out,
        }

    # -----------------------------------------------------------------------
    # Individual R3 test groups (T1 .. T12)
    # -----------------------------------------------------------------------

    def test_t1_add_10_20(self, scratch: Path) -> dict[str, Any]:
        src_path = scratch / "add_10_20.src"
        src_bytes = b"add(10,20)"
        src_path.write_bytes(src_bytes)
        res = self.run_parity(
            "r3_tables",
            "entry_add_demo",
            tag="T1_add_10_20",
            extra_flags=["--read-file", f"0={src_path}"],
            args=["0"],
            expect_trace_events=True,
        )
        val = parse_pepola_value(res["core"]["value"])
        require(isinstance(val, tuple) and val[0] == "ok", f"expected ok(...), got {val!r}")
        out = val[1][0]
        require(isinstance(out, tuple) and out[0] == "add_demo_out", f"unexpected struct {out!r}")
        fields = out[1]
        (
            src_len,
            origin,
            file_id,
            call_id,
            call_span,
            call_loc,
            call_text,
            child_count,
            c0_id,
            c0_span,
            c0_loc,
            c0_text,
            c1_id,
            c1_span,
            c1_loc,
            c1_text,
        ) = fields
        require(src_len == len(src_bytes) == 10, f"bad src_len {src_len}")
        require(decode_enum(origin, "origin_kind") == "local", f"bad origin {origin}")
        require(file_id == 0, f"bad file_id {file_id}")
        require(call_id == ("row_id", [2, 1]), f"bad call_id {call_id}")
        require(call_span == ("span", [0, 3]), f"bad call_span {call_span}")
        require(call_loc == ("loc", [1, 1]), f"bad call_loc {call_loc}")
        require(decode_slice16(call_text) == src_bytes[0:3] == b"add", f"bad call_text {call_text}")
        require(child_count == 2, f"bad child_count {child_count}")
        require(c0_id == ("row_id", [0, 1]), f"bad c0_id {c0_id}")
        require(c0_span == ("span", [4, 6]), f"bad c0_span {c0_span}")
        require(c0_loc == ("loc", [1, 5]), f"bad c0_loc {c0_loc}")
        require(decode_slice16(c0_text) == src_bytes[4:6] == b"10", f"bad c0_text {c0_text}")
        require(c1_id == ("row_id", [1, 1]), f"bad c1_id {c1_id}")
        require(c1_span == ("span", [7, 9]), f"bad c1_span {c1_span}")
        require(c1_loc == ("loc", [1, 8]), f"bad c1_loc {c1_loc}")
        require(decode_slice16(c1_text) == src_bytes[7:9] == b"20", f"bad c1_text {c1_text}")

        # BUG 4B regression: cap+1 (65 B) must reject with quota_exceeded, NEVER silently truncate!
        over65 = scratch / "add_over65.src"
        over65.write_bytes(b"a" * 65)
        r_over = self.run_parity(
            "r3_tables",
            "entry_add_demo",
            tag="T1_add_over65_reject",
            extra_flags=["--read-file", f"0={over65}"],
            args=["0"],
            expect_trace_events=True,
        )
        require(
            r_over["core"]["value"] == "err(io_failure(io_error(quota_exceeded),none,0))",
            f"expected quota_exceeded on 65B input, got {r_over['core']}",
        )
        return {
            "id": "T1_add_10_20",
            "status": "pass",
            "routes": res["routes"],
            "steps": res["core"]["steps"],
            "peak_bytes": res["resources"]["peak_bytes"],
            "reconstructed": {"call": "add", "children": ["10", "20"], "child_ids": [[0, 1], [1, 1]]},
            "over65_rejection": {"value": r_over["core"]["value"], "steps": r_over["core"]["steps"], "peak_bytes": r_over["resources"]["peak_bytes"]},
        }

    def test_t2_names_siblings_long_misses(self, scratch: Path) -> dict[str, Any]:
        # Build fixture:
        # 2 sibling modules declaring "helper", plus 16 declarations of 64-byte names differing only in last byte!
        decls: list[tuple[int, bytes, int]] = [
            (1, b"helper", 101),
            (2, b"helper", 202),
        ]
        prefix63 = b"a" * 63
        for idx in range(16):
            ch = bytes([ord("a") + idx])
            decls.append((3, prefix63 + ch, 300 + idx))

        src_blob = bytearray()
        records_hdr = bytearray()
        records_hdr.extend(struct.pack("<I", len(decls)))
        for mod_id, name_bytes, decl_id in decls:
            s = len(src_blob)
            src_blob.extend(name_bytes)
            e = len(src_blob)
            src_blob.append(ord("\n"))
            records_hdr.extend(struct.pack("<IIII", mod_id, s, e, decl_id))

        # Append query spellings at the end of src_blob
        q_short_s = len(src_blob)
        src_blob.extend(b"helper")
        q_short_e = len(src_blob)

        q_miss_s = len(src_blob)
        src_blob.extend(prefix63 + b"z")  # differs ONLY in byte 63!
        q_miss_e = len(src_blob)

        q_hit_s = len(src_blob)
        src_blob.extend(prefix63 + b"p")  # matches decl index 15 (300 + 15 = 315)
        q_hit_e = len(src_blob)

        fix_path = scratch / "names_fixture.bin"
        fix_path.write_bytes(bytes(records_hdr + src_blob))

        r1 = self.run_parity(
            "r3_tables",
            "entry_names_demo",
            tag="T2_names_1rep",
            extra_flags=["--read-file", f"0={fix_path}"],
            args=["0", str(q_short_s), str(q_short_e), str(q_miss_s), str(q_miss_e), str(q_hit_s), str(q_hit_e), "1"],
        )
        r8 = self.run_parity(
            "r3_tables",
            "entry_names_demo",
            tag="T2_names_8reps",
            extra_flags=["--read-file", f"0={fix_path}"],
            args=["0", str(q_short_s), str(q_short_e), str(q_miss_s), str(q_miss_e), str(q_hit_s), str(q_hit_e), "8"],
        )

        def decode_lookup(node: Any) -> dict[str, Any]:
            require(isinstance(node, tuple) and node[0] == "name_lookup_out", f"bad lookup {node!r}")
            st, matches, fid, d1, d2, cmps = node[1]
            return {
                "status": decode_enum(st, "lookup_status"),
                "matches": matches,
                "first_id": fid,
                "first_decl": d1,
                "second_decl": d2,
                "comparisons": cmps,
            }

        v1 = parse_pepola_value(r1["core"]["value"])[1][0][1]
        v8 = parse_pepola_value(r8["core"]["value"])[1][0][1]
        require(decode_enum(v1[0], "table_err") == "ok", f"expected ok err, got {v1[0]}")
        require(decode_enum(v8[0], "table_err") == "ok", f"expected ok err, got {v8[0]}")
        total_decls = v1[1]
        ambig = decode_lookup(v1[2])
        qm1 = decode_lookup(v1[3])
        qm2 = decode_lookup(v1[4])
        miss1 = decode_lookup(v1[5])
        hit1 = decode_lookup(v1[6])
        miss8 = decode_lookup(v8[5])

        require(total_decls == 18, f"expected 18 decls, got {total_decls}")
        require(
            ambig["status"] == "ambiguous"
            and ambig["matches"] == 2
            and ambig["first_decl"] == 101
            and ambig["second_decl"] == 202,
            f"bad ambig lookup: {ambig}",
        )
        require(
            qm1["status"] == "found" and qm1["matches"] == 1 and qm1["first_decl"] == 101,
            f"bad qualified mod1 lookup: {qm1}",
        )
        require(
            qm2["status"] == "found" and qm2["matches"] == 1 and qm2["first_decl"] == 202,
            f"bad qualified mod2 lookup: {qm2}",
        )
        # Expected comparisons for 1 miss pass: 2 length-mismatch decls (1 each) + 16 x 64 byte comps = 1026!
        require(
            miss1["status"] == "not_found" and miss1["comparisons"] == 2 + 16 * 64,
            f"bad 1x long-name miss: {miss1}",
        )
        require(
            miss8["status"] == "not_found" and miss8["comparisons"] == 8 * (2 + 16 * 64),
            f"bad 8x long-name miss: {miss8}",
        )
        require(
            hit1["status"] == "found" and hit1["first_decl"] == 315,
            f"bad 64-byte exact hit: {hit1}",
        )
        steps_delta = r8["core"]["steps"] - r1["core"]["steps"]
        require(steps_delta > 0, "8x miss reps must cost more steps than 1x")

        # BUG 4C regressions: >102 decls (name_full) and reversed query/decl spans (bad_span) must NOT trap!
        f103 = scratch / "names_103.bin"
        f103.write_bytes(
            struct.pack("<I", 103) + b"".join(struct.pack("<IIII", 1, 0, 1, i) for i in range(103)) + b"x"
        )
        r103 = self.run_parity(
            "r3_tables",
            "entry_names_demo",
            tag="T2_names_103_reject",
            extra_flags=["--read-file", f"0={f103}"],
            args=["0", "0", "1", "0", "1", "0", "1", "1"],
        )
        v103 = parse_pepola_value(r103["core"]["value"])[1][0][1]
        require(decode_enum(v103[0], "table_err") == "name_full" and v103[1] == 103, f"expected name_full on 103 decls: {v103}")

        frev_q = scratch / "names_rev_q.bin"
        frev_q.write_bytes(struct.pack("<I", 1) + struct.pack("<IIII", 1, 0, 3, 1) + b"abcdef")
        rrev_q = self.run_parity(
            "r3_tables",
            "entry_names_demo",
            tag="T2_names_rev_query_span",
            extra_flags=["--read-file", f"0={frev_q}"],
            args=["0", "5", "2", "0", "1", "0", "1", "1"],
        )
        vrev_q = parse_pepola_value(rrev_q["core"]["value"])[1][0][1]
        require(decode_enum(vrev_q[0], "table_err") == "bad_span", f"expected bad_span on reversed query span: {vrev_q}")

        frev_d = scratch / "names_rev_d.bin"
        frev_d.write_bytes(struct.pack("<I", 1) + struct.pack("<IIII", 1, 5, 2, 1) + b"abcdef")
        rrev_d = self.run_parity(
            "r3_tables",
            "entry_names_demo",
            tag="T2_names_rev_decl_span",
            extra_flags=["--read-file", f"0={frev_d}"],
            args=["0", "0", "1", "0", "1", "0", "1", "1"],
        )
        vrev_d = parse_pepola_value(rrev_d["core"]["value"])[1][0][1]
        require(decode_enum(vrev_d[0], "table_err") == "bad_span", f"expected bad_span on reversed decl span: {vrev_d}")

        return {
            "id": "T2_names_siblings_long_misses",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "total_decls": total_decls,
            "ambiguous": ambig,
            "qualified_mod1": qm1,
            "qualified_mod2": qm2,
            "long_miss_1x_comparisons": miss1["comparisons"],
            "long_miss_8x_comparisons": miss8["comparisons"],
            "steps_1x": r1["core"]["steps"],
            "steps_8x": r8["core"]["steps"],
            "steps_per_extra_miss_pass": round(steps_delta / 7.0, 1),
            "peak_bytes": r8["resources"]["peak_bytes"],
            "bounds_rejections": {
                "decls_103": {"err": "name_full", "steps": r103["core"]["steps"]},
                "reversed_query_span": {"err": "bad_span", "steps": rrev_q["core"]["steps"]},
                "reversed_decl_span": {"err": "bad_span", "steps": rrev_d["core"]["steps"]},
            },
        }

    def test_t3_expr_stack_deep_wide_bounds_stale(self, scratch: Path) -> dict[str, Any]:
        def pack_ops(ops: list[tuple[int, int, int]]) -> bytes:
            return b"".join(struct.pack("<III", op, a, b) for op, a, b in ops)

        def decode_stack_out(val_str: str) -> dict[str, Any]:
            top = parse_pepola_value(val_str)
            require(isinstance(top, tuple) and top[0] == "ok", f"expected ok, got {top!r}")
            f = top[1][0][1]
            return {
                "err": decode_enum(f[0], "table_err"),
                "node_count": f[1],
                "child_count": f[2],
                "max_depth": f[3],
                "root_id": f[4],
                "root_child_count": f[5],
                "walk_count": f[6],
                "walk_hash": f[7],
                "first_child_start": f[8],
                "last_child_start": f[9],
                "pre_err_nodes": f[10],
                "post_err_nodes": f[11],
                "stale_status": decode_enum(f[12], "row_status"),
                "fresh_status": decode_enum(f[13], "row_status"),
                "fresh_start": f[14],
                "oob_status": decode_enum(f[15], "row_status"),
            }

        def oracle_walk_hash(tree: tuple[Any, ...]) -> tuple[int, int]:
            """Independent preorder tree walk matching finish_stack_demo hash_step."""
            h = 1
            visited = 0
            stack = [tree]
            while stack:
                node = stack.pop()
                kind, s, e, children = node
                visited += 1
                h = oracle_hash_step(h, kind)
                h = oracle_hash_step(h, s)
                h = oracle_hash_step(h, e)
                h = oracle_hash_step(h, len(children))
                for ch in reversed(children):
                    stack.append(ch)
            return visited, h

        # 3a: Deeply nested call f(f(...(0)...)) depth 20
        depth = 20
        deep_ops: list[tuple[int, int, int]] = []
        for d in range(depth):
            deep_ops.append((2, d * 2, d * 2 + 1))  # OPEN_CALL
        deep_ops.append((1, 40, 41))  # PUSH_LIT leaf
        for _ in range(depth):
            deep_ops.append((3, 0, 0))  # CLOSE_CALL
        deep_tree: tuple[Any, ...] = (0, 40, 41, [])
        for d in range(depth - 1, -1, -1):
            deep_tree = (1, d * 2, d * 2 + 1, [deep_tree])
        exp_deep_vis, exp_deep_hash = oracle_walk_hash(deep_tree)

        deep_path = scratch / "ops_deep20.bin"
        deep_path.write_bytes(pack_ops(deep_ops))
        r_deep = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3a_deep20",
            extra_flags=["--read-file", f"0={deep_path}"],
            args=["0", "32", "32", "24", "32"],
        )
        o_deep = decode_stack_out(r_deep["core"]["value"])
        require(o_deep["err"] == "ok", f"deep20 failed: {o_deep}")
        require(o_deep["node_count"] == 21 and o_deep["child_count"] == 20, f"bad counts: {o_deep}")
        require(o_deep["max_depth"] == 20, f"bad max_depth: {o_deep}")
        require(
            o_deep["walk_count"] == exp_deep_vis and o_deep["walk_hash"] == exp_deep_hash,
            f"deep20 walk mismatch: got ({o_deep['walk_count']}, {o_deep['walk_hash']}) vs ({exp_deep_vis}, {exp_deep_hash})",
        )

        # 3b: Wide call with nested children: g(h(1,2), 3, k(4,5,6), m(7,n(8,9)), 10, 11, 12, 13)
        wide_ops = [
            (2, 0, 1),  # open g
            (2, 2, 3),  # open h
            (1, 4, 5),  # lit 1
            (1, 6, 7),  # lit 2
            (3, 0, 0),  # close h
            (1, 9, 10),  # lit 3
            (2, 12, 13),  # open k
            (1, 14, 15),  # lit 4
            (1, 16, 17),  # lit 5
            (1, 18, 19),  # lit 6
            (3, 0, 0),  # close k
            (2, 21, 22),  # open m
            (1, 23, 24),  # lit 7
            (2, 25, 26),  # open n
            (1, 27, 28),  # lit 8
            (1, 29, 30),  # lit 9
            (3, 0, 0),  # close n
            (3, 0, 0),  # close m
            (1, 32, 34),  # lit 10
            (1, 36, 38),  # lit 11
            (1, 40, 42),  # lit 12
            (1, 44, 46),  # lit 13
            (3, 0, 0),  # close g
        ]
        wide_tree = (
            1,
            0,
            1,
            [
                (1, 2, 3, [(0, 4, 5, []), (0, 6, 7, [])]),
                (0, 9, 10, []),
                (1, 12, 13, [(0, 14, 15, []), (0, 16, 17, []), (0, 18, 19, [])]),
                (1, 21, 22, [(0, 23, 24, []), (1, 25, 26, [(0, 27, 28, []), (0, 29, 30, [])])]),
                (0, 32, 34, []),
                (0, 36, 38, []),
                (0, 40, 42, []),
                (0, 44, 46, []),
            ],
        )
        exp_wide_vis, exp_wide_hash = oracle_walk_hash(wide_tree)
        wide_path = scratch / "ops_wide.bin"
        wide_path.write_bytes(pack_ops(wide_ops))
        r_wide = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3b_wide_nested",
            extra_flags=["--read-file", f"0={wide_path}"],
            args=["0", "32", "32", "16", "32"],
        )
        o_wide = decode_stack_out(r_wide["core"]["value"])
        require(o_wide["err"] == "ok", f"wide failed: {o_wide}")
        require(o_wide["root_child_count"] == 8, f"expected 8 direct children of g: {o_wide}")
        require(
            o_wide["first_child_start"] == 2 and o_wide["last_child_start"] == 44,
            f"bad first/last child starts: {o_wide}",
        )
        require(
            o_wide["walk_count"] == exp_wide_vis and o_wide["walk_hash"] == exp_wide_hash,
            f"wide walk mismatch: got ({o_wide['walk_count']}, {o_wide['walk_hash']}) vs ({exp_wide_vis}, {exp_wide_hash})",
        )

        # 3c: Stack overflow (stack_cap=4, push 5 opens after 1 prior literal -> prior row intact!)
        so_path = scratch / "ops_stack_ovf.bin"
        so_path.write_bytes(pack_ops([(1, 10, 12), (2, 0, 1), (2, 1, 2), (2, 2, 3), (2, 3, 4), (2, 4, 5)]))
        r_so = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3c_stack_overflow",
            extra_flags=["--read-file", f"0={so_path}"],
            args=["0", "8", "8", "4", "8"],
        )
        o_so = decode_stack_out(r_so["core"]["value"])
        require(
            o_so["err"] == "stack_overflow"
            and o_so["node_count"] == 1
            and o_so["pre_err_nodes"] == o_so["post_err_nodes"] == 1
            and o_so["fresh_start"] == 10,
            f"bad stack_overflow: {o_so}",
        )

        # 3d: Stack underflow (1 prior literal, then CLOSE_CALL with depth 0)
        su_path = scratch / "ops_stack_unf.bin"
        su_path.write_bytes(pack_ops([(1, 20, 22), (3, 0, 0)]))
        r_su = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3d_stack_underflow",
            extra_flags=["--read-file", f"0={su_path}"],
            args=["0", "8", "8", "4", "8"],
        )
        o_su = decode_stack_out(r_su["core"]["value"])
        require(
            o_su["err"] == "stack_underflow"
            and o_su["node_count"] == 1
            and o_su["fresh_start"] == 20,
            f"bad stack_underflow: {o_su}",
        )

        # 3e: Node table overflow (node_cap=4, fill 4 slots, attempt 5th -> rejected, 4 rows intact!)
        nf_path = scratch / "ops_node_full.bin"
        nf_path.write_bytes(pack_ops([(1, 1, 2), (1, 3, 4), (1, 5, 6), (1, 7, 8), (1, 9, 10)]))
        r_nf = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3e_node_full",
            extra_flags=["--read-file", f"0={nf_path}"],
            args=["0", "4", "8", "4", "8"],
        )
        o_nf = decode_stack_out(r_nf["core"]["value"])
        require(
            o_nf["err"] == "node_full"
            and o_nf["node_count"] == 4
            and o_nf["pre_err_nodes"] == 4
            and o_nf["fresh_start"] == 1,
            f"bad node_full: {o_nf}",
        )

        # 3f: Child table overflow (child_cap=2, call with 3 children rejected without modifying prior 3 lit rows!)
        cf_path = scratch / "ops_child_full.bin"
        cf_path.write_bytes(pack_ops([(2, 0, 1), (1, 2, 3), (1, 4, 5), (1, 6, 7), (3, 0, 0)]))
        r_cf = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3f_child_full",
            extra_flags=["--read-file", f"0={cf_path}"],
            args=["0", "8", "2", "4", "8"],
        )
        o_cf = decode_stack_out(r_cf["core"]["value"])
        require(
            o_cf["err"] == "child_full" and o_cf["node_count"] == 3 and o_cf["child_count"] == 0,
            f"bad child_full: {o_cf}",
        )

        # 3g: Stale ID & slot-0 reuse across generation advance (gen 1 -> gen 2)
        stale_path = scratch / "ops_stale_reuse.bin"
        stale_path.write_bytes(
            pack_ops(
                [
                    (1, 10, 12),  # slot 0 at gen 1
                    (1, 14, 16),  # slot 1 at gen 1
                    (4, 0, 0),  # RESET_NEXT_GEN -> gen = 2, node_len = 0
                    (1, 50, 60),  # reuse slot 0 at gen 2!
                ]
            )
        )
        r_st = self.run_parity(
            "r3_tables",
            "entry_expr_stack_demo",
            tag="T3g_stale_id_reuse",
            extra_flags=["--read-file", f"0={stale_path}"],
            args=["0", "4", "4", "4", "4"],
        )
        o_st = decode_stack_out(r_st["core"]["value"])
        require(
            o_st["err"] == "ok"
            and o_st["node_count"] == 1
            and o_st["stale_status"] == "stale"
            and o_st["fresh_status"] == "ok"
            and o_st["fresh_start"] == 50
            and o_st["oob_status"] == "out_of_bounds",
            f"bad stale_id_reuse: {o_st}",
        )

        # 3h..3v: Issue A — framing alignment (12-byte op records), unclosed calls, unknown ops, and recovery
        valid36_ops = [(2, 0, 3), (1, 4, 6), (3, 0, 0)]
        valid36_bytes = pack_ops(valid36_ops)
        exp_valid36_vis, exp_valid36_hash = oracle_walk_hash((1, 0, 3, [(0, 4, 6, [])]))
        nested_unfin_bytes = pack_ops([(2, 0, 3), (2, 1, 2), (1, 4, 6), (3, 0, 0)])
        valid_plus_unclosed_bytes = valid36_bytes + pack_ops([(2, 10, 12), (1, 14, 16)])
        valid_reset_valid_bytes = valid36_bytes + pack_ops([(4, 0, 0)]) + valid36_bytes
        unclosed_plus_reset_bytes = pack_ops([(2, 0, 3), (1, 4, 6), (4, 0, 0)]) + valid36_bytes
        unknown_op_bytes = pack_ops([(9, 0, 0)])

        def run_stack_case(tag: str, raw: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
            fp = scratch / f"{tag}.bin"
            fp.write_bytes(raw)
            res = self.run_parity(
                "r3_tables",
                "entry_expr_stack_demo",
                tag=tag,
                extra_flags=["--read-file", f"0={fp}"],
                args=["0", "8", "8", "4", "8"],
            )
            return res, decode_stack_out(res["core"]["value"])

        # 3h: valid 36B call (open, lit, close)
        r_36, o_36 = run_stack_case("T3h_whole_36B", valid36_bytes)
        require(
            o_36["err"] == "ok"
            and o_36["node_count"] == 2
            and o_36["child_count"] == 1
            and o_36["root_id"] == ("row_id", [1, 1])
            and o_36["walk_count"] == exp_valid36_vis == 2
            and o_36["walk_hash"] == exp_valid36_hash,
            f"bad T3h_whole_36B: {o_36}",
        )

        # 3i: 35B truncated close -> truncated_op, no published root
        r_35, o_35 = run_stack_case("T3i_partial_35B", valid36_bytes[:-1])
        require(
            o_35["err"] == "truncated_op"
            and o_35["node_count"] == 0
            and o_35["root_id"] == ("row_id", [0, 0])
            and o_35["walk_count"] == 0,
            f"bad T3i_partial_35B: {o_35}",
        )

        # 3j: 24B unclosed call (open, lit) -> unclosed_call, child lit NEVER published as root_id
        r_24, o_24 = run_stack_case("T3j_unclosed_24B", valid36_bytes[:-12])
        require(
            o_24["err"] == "unclosed_call"
            and o_24["node_count"] == 1
            and o_24["root_id"] == ("row_id", [0, 0])
            and o_24["walk_count"] == 0,
            f"bad T3j_unclosed_24B: {o_24}",
        )

        # 3k: 37B valid 36B + 1 trailing byte -> truncated_op, cannot publish completed result
        r_37, o_37 = run_stack_case("T3k_trailer_37B", valid36_bytes + b"X")
        require(
            o_37["err"] == "truncated_op"
            and o_37["node_count"] == 0
            and o_37["root_id"] == ("row_id", [0, 0])
            and o_37["walk_count"] == 0,
            f"bad T3k_trailer_37B: {o_37}",
        )

        # 3l: 48B excess close -> preserves stack_underflow AND prior valid rows/root
        r_48e, o_48e = run_stack_case("T3l_excess_close_48B", valid36_bytes + valid36_bytes[-12:])
        require(
            o_48e["err"] == "stack_underflow"
            and o_48e["node_count"] == 2
            and o_48e["pre_err_nodes"] == 2
            and o_48e["post_err_nodes"] == 2
            and o_48e["root_id"] == ("row_id", [1, 1])
            and o_48e["walk_count"] == 2,
            f"bad T3l_excess_close_48B: {o_48e}",
        )

        # 3m: nested unfinished (open, open, lit, close = 48B) -> unclosed_call, inner close NOT published as root
        r_48n, o_48n = run_stack_case("T3m_nested_unfinished_48B", nested_unfin_bytes)
        require(
            o_48n["err"] == "unclosed_call"
            and o_48n["node_count"] == 2
            and o_48n["child_count"] == 1
            and o_48n["root_id"] == ("row_id", [0, 0])
            and o_48n["walk_count"] == 0,
            f"bad T3m_nested_unfinished_48B: {o_48n}",
        )

        # 3n..3q: partial 1B, 5B, 11B, 13B -> truncated_op
        for ptag, plen in (
            ("T3n_partial_1B", 1),
            ("T3o_partial_5B", 5),
            ("T3p_partial_11B", 11),
            ("T3q_partial_13B", 13),
        ):
            _, opart = run_stack_case(ptag, valid36_bytes[:plen])
            require(
                opart["err"] == "truncated_op"
                and opart["node_count"] == 0
                and opart["root_id"] == ("row_id", [0, 0])
                and opart["walk_count"] == 0,
                f"bad {ptag}: {opart}",
            )

        # 3r: valid 36B + unclosed 24B (60B) -> unclosed_call preserving prior valid root & rows
        r_60, o_60 = run_stack_case("T3r_valid_plus_unclosed_60B", valid_plus_unclosed_bytes)
        require(
            o_60["err"] == "unclosed_call"
            and o_60["node_count"] == 3
            and o_60["pre_err_nodes"] == o_60["post_err_nodes"] == 3
            and o_60["root_id"] == ("row_id", [1, 1])
            and o_60["walk_count"] == 2,
            f"bad T3r_valid_plus_unclosed_60B: {o_60}",
        )

        # 3s: valid 36B + reset (op=4) + valid 36B (84B) -> ok at gen=2, gen=1 stale
        r_84, o_84 = run_stack_case("T3s_valid_reset_valid_84B", valid_reset_valid_bytes)
        require(
            o_84["err"] == "ok"
            and o_84["node_count"] == 2
            and o_84["root_id"] == ("row_id", [1, 2])
            and o_84["walk_count"] == 2
            and o_84["stale_status"] == "stale"
            and o_84["fresh_status"] == "ok",
            f"bad T3s_valid_reset_valid_84B: {o_84}",
        )

        # 3t: unclosed 24B + reset (op=4) + valid 36B (72B) -> rejects unclosed before reset
        r_72, o_72 = run_stack_case("T3t_unclosed_plus_reset_72B", unclosed_plus_reset_bytes)
        require(
            o_72["err"] == "unclosed_call"
            and o_72["node_count"] == 1
            and o_72["root_id"] == ("row_id", [0, 0])
            and o_72["walk_count"] == 0,
            f"bad T3t_unclosed_plus_reset_72B: {o_72}",
        )

        # 3u: unknown opcode (op=9) -> bad_op
        r_bad, o_bad = run_stack_case("T3u_unknown_op_12B", unknown_op_bytes)
        require(
            o_bad["err"] == "bad_op"
            and o_bad["node_count"] == 0
            and o_bad["root_id"] == ("row_id", [0, 0])
            and o_bad["walk_count"] == 0,
            f"bad T3u_unknown_op_12B: {o_bad}",
        )

        # 3v: clean recovery on fresh valid 36B request immediately following failed requests (0 leaks)
        r_rec, o_rec = run_stack_case("T3v_recovery_after_failures", valid36_bytes)
        require(
            o_rec["err"] == "ok"
            and o_rec["node_count"] == 2
            and o_rec["root_id"] == ("row_id", [1, 1])
            and o_rec["walk_count"] == 2
            and r_rec["resources"]["end_live_bytes"] == 0,
            f"bad T3v_recovery_after_failures: {o_rec}",
        )

        return {
            "id": "T3_expr_stack_deep_wide_bounds_stale",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "deep20": {
                "nodes": o_deep["node_count"],
                "max_depth": o_deep["max_depth"],
                "walk_hash": o_deep["walk_hash"],
                "steps": r_deep["core"]["steps"],
                "peak_bytes": r_deep["resources"]["peak_bytes"],
            },
            "wide_nested": {
                "nodes": o_wide["node_count"],
                "root_children": o_wide["root_child_count"],
                "walk_hash": o_wide["walk_hash"],
                "steps": r_wide["core"]["steps"],
            },
            "first_rejected": {
                "stack_overflow_at": "cap=4, push #5",
                "stack_underflow_at": "depth=0, close",
                "node_full_at": "cap=4, node #5",
                "child_full_at": "cap=2, arity 3",
                "truncated_op_35B": {"err": o_35["err"], "steps": r_35["core"]["steps"]},
                "trailer_37B": {"err": o_37["err"], "steps": r_37["core"]["steps"]},
                "unclosed_24B": {"err": o_24["err"], "steps": r_24["core"]["steps"]},
                "nested_unfinished_48B": {"err": o_48n["err"], "steps": r_48n["core"]["steps"]},
                "excess_close_48B": {"err": o_48e["err"], "walk_count": o_48e["walk_count"], "steps": r_48e["core"]["steps"]},
                "valid_plus_unclosed_60B": {"err": o_60["err"], "root_id": o_60["root_id"], "steps": r_60["core"]["steps"]},
                "unclosed_plus_reset_72B": {"err": o_72["err"], "steps": r_72["core"]["steps"]},
                "unknown_op_12B": {"err": o_bad["err"], "steps": r_bad["core"]["steps"]},
            },
            "stale_reuse": {
                "old_id_gen1": o_st["stale_status"],
                "new_id_gen2": o_st["fresh_status"],
                "slot0_reused_start": o_st["fresh_start"],
                "oob_lookup": o_st["oob_status"],
                "valid_reset_valid_gen2_root": o_84["root_id"],
                "recovery_valid_36B_steps": r_rec["core"]["steps"],
            },
        }

    def test_t4_a3_live_update_rollback(self, scratch: Path) -> dict[str, Any]:
        # Defect 1A: test distinct non-overlapping sibling spans [0,3) and [11,14) on matching
        # ("add(10,20);add", "sub(10,20);sub"), non-matching ("add(10,20);sub"), and empty ("").
        variants = [
            ("add_match", b"add(10,20);add", 4),
            ("sub_match", b"sub(10,20);sub", 4),
            ("diff_no_match", b"add(10,20);sub", 0),
            ("empty", b"", 0),
        ]
        out_by_design: dict[str, Any] = {}
        variant_checks: dict[str, Any] = {}

        for vname, payload, exp_ambig in variants:
            src_path = scratch / f"a3_{vname}.src"
            src_path.write_bytes(payload)
            vrec: dict[str, Any] = {}
            for entry_name, label in (("entry_a3_separate", "separate_4bufs"), ("entry_a3_packed", "packed_1buf_helper")):
                r = self.run_parity(
                    "r3_tables",
                    entry_name,
                    tag=f"T4_a3_{label}_{vname}",
                    extra_flags=["--read-file", f"0={src_path}"],
                    args=["0"],
                )
                top = parse_pepola_value(r["core"]["value"])
                require(isinstance(top, tuple) and top[0] == "ok", f"expected ok, got {top!r}")
                f = top[1][0][1]
                cur_f = f[0][1]
                (
                    name_cnt,
                    node_cnt,
                    child_cnt,
                    gen,
                    next_id,
                    rollbacks,
                    ambig_hits,
                    stale_rejs,
                    last_err,
                ) = cur_f
                require(name_cnt == 2 and node_cnt == 3 and child_cnt == 3, f"bad final counts {cur_f}")
                require(gen == 2 and next_id == 3 and rollbacks == 1, f"bad gen/rollbacks {cur_f}")
                # Real stored_gen from node buffer: step 0 has node_count==0 -> out_of_bounds; steps 1..3 -> 3 stale rejects!
                require(
                    ambig_hits == exp_ambig and stale_rejs == 3,
                    f"{label}/{vname} bad ambig/stale counts: got ({ambig_hits},{stale_rejs}) exp ({exp_ambig},3)",
                )
                require(decode_enum(last_err, "table_err") == "ok", f"bad last_err {last_err}")
                pre_rb_n, pre_rb_c, aft_rb_n, aft_rb_c, aft_rb_id, rb_zeroed = f[1], f[2], f[3], f[4], f[5], f[6]
                require(
                    (pre_rb_n, pre_rb_c) == (2, 2)
                    and (aft_rb_n, aft_rb_c, aft_rb_id) == (2, 2, 2)
                    and rb_zeroed is True,
                    f"rollback mismatch: pre=({pre_rb_n},{pre_rb_c}) after=({aft_rb_n},{aft_rb_c},{aft_rb_id}) zeroed={rb_zeroed}",
                )
                require(f[7] == ("row_id", [2, 2]), f"bad reinsert_id {f[7]}")
                require(f[8] == ("span", [0, 3]), f"bad reinsert_span {f[8]}")
                require(f[9] == ("span", [4, 6]), f"prior row 0 corrupted: {f[9]}")
                require(f[10] == ("span", [7, 9]), f"prior row 1 corrupted: {f[10]}")
                require(f[11] == len(payload), f"outer src owner length corrupted: {f[11]} != {len(payload)}")
                vrec[label] = {
                    "ambig_hits": ambig_hits,
                    "stale_rejects": stale_rejs,
                    "rb_bytes_zeroed": rb_zeroed,
                    "steps": r["core"]["steps"],
                }
                if vname == "add_match":
                    out_by_design[label] = {
                        "steps": r["core"]["steps"],
                        "peak_bytes": r["resources"]["peak_bytes"],
                        "buf_allocs": r["resources"]["buf_allocs"],
                        "c_bytes": self.build_matrix[f"r3_tables::{entry_name}"]["c_bytes"],
                        "rb_bytes_zeroed": rb_zeroed,
                        "live_sizes_at_exit": {"src": f[11], "names": f[12], "nodes": f[13], "children": f[14]},
                    }
            variant_checks[vname] = vrec
        return {
            "id": "T4_a3_live_update_rollback_comparison",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "designs": out_by_design,
            "input_variants": variant_checks,
        }

    def test_t5_computed_byte_conv_and_controls(self) -> dict[str, Any]:
        r = self.run_parity(
            "r3_tables",
            "entry_byte_conv",
            tag="T5_computed_byte_conv",
            expect_trace_events=False,
        )
        f = parse_pepola_value(r["core"]["value"])[1]
        require(f[0] == ("some", [("u8", [0])]), f"u32_to_u8(0)={f[0]}")
        require(f[1] == ("some", [("u8", [1])]), f"u32_to_u8(1)={f[1]}")
        require(f[2] == ("some", [("u8", [255])]), f"u32_to_u8(255)={f[2]}")
        require(f[3] == ("none", []), f"u32_to_u8(256)={f[3]}")
        require(f[4] == ("none", []), f"u32_to_u8(max)={f[4]}")
        require(
            f[5:12] == [0, 1, 255, 256, 65535, 16777215, 4294967295],
            f"u32_to_le4 roundtrip mismatch: {f[5:12]}",
        )
        require(
            f[12] == ("bytes4", [("u8", [0]), ("u8", [1]), ("u8", [0]), ("u8", [0])]),
            f"le4(256)={f[12]}",
        )
        require(
            f[13] == ("bytes4", [("u8", [255]), ("u8", [255]), ("u8", [255]), ("u8", [255])]),
            f"le4(max)={f[13]}",
        )

        # Direct frozen B static controls
        static_controls = _t5_static_controls()
        observed_controls = {}
        for cname, src, exp_exit, exp_code, exp_stage in static_controls:
            p = self._exec(
                [str(self.compiler), "check", "-", "--json"],
                tag=f"T5_control:{cname}",
                route="compiler",
                stdin_bytes=src.encode("utf-8"),
            )
            d = json.loads(p.stdout.decode("utf-8"))
            require(
                p.returncode == exp_exit and d.get("code") == exp_code and d.get("stage") == exp_stage,
                f"control {cname} mismatch: exit={p.returncode} d={d}",
            )
            observed_controls[cname] = {"exit": p.returncode, "code": d["code"], "stage": d["stage"], "message": d["message"]}

        return {
            "id": "T5_computed_byte_conv_and_phase5_controls",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "steps": r["core"]["steps"],
            "static_controls": observed_controls,
        }

    def test_t6_cells_4096_vs_4097(self) -> dict[str, Any]:
        r15 = self.run_parity(
            "r3_tables",
            "entry_page15_updated",
            tag="T6_page15_updated",
            args=["14", "255", "999"],
            expect_trace_events=False,
        )
        require(r15["core"]["value"] == "some(999)", f"page15 bad value {r15['core']}")

        r16 = self.run_parity(
            "r3_tables",
            "entry_page16_inplace",
            tag="T6_page16_inplace",
            args=["15", "255", "777"],
            expect_trace_events=False,
        )
        require(r16["core"]["value"] == "777", f"page16 bad value {r16['core']}")

        # Direct frozen B check: updated() over 16x256 = 4,097 cells -> L001 exit 4
        src_4097 = _t6_src_4097()
        p4097 = self._exec(
            [str(self.compiler), "check", "-", "--json"],
            tag="T6_page16_updated_4097_l001",
            route="compiler",
            stdin_bytes=src_4097.encode("utf-8"),
        )
        d4097 = json.loads(p4097.stdout.decode("utf-8"))
        require(
            p4097.returncode == 4 and d4097.get("code") == "L001" and d4097.get("stage") == "types",
            f"expected L001 on 4097 cells, got exit={p4097.returncode} d={d4097}",
        )
        return {
            "id": "T6_cells_4096_vs_updated_4097",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "page15_updated_cells": 3841,
            "page15_steps": r15["core"]["steps"],
            "page16_inplace_cells": 4096,
            "page16_steps": r16["core"]["steps"],
            "page16_updated_cells": 4097,
            "page16_updated_diag": {"exit": p4097.returncode, "code": d4097["code"], "message": d4097["message"]},
        }

    def test_t7_wide257_and_diag_ordering(self) -> dict[str, Any]:
        # Compiled PePoLa preserves 257 (and 300) child spans in packed byte_buf without truncating at 256!
        r257 = self.run_parity(
            "r3_tables",
            "entry_wide257_preserve",
            tag="T7_preserve_257",
            args=["257"],
            expect_trace_events=True,
        )
        f257 = parse_pepola_value(r257["core"]["value"])[1][0][1]
        exp_h257 = 1
        for k in range(257):
            exp_h257 = oracle_hash_step(oracle_hash_step(exp_h257, k), k * 3)
        require(
            decode_enum(f257[0], "table_err") == "ok"
            and f257[1] == 257
            and f257[2] == 0
            and f257[3] == 127 * 3
            and f257[4] == 255 * 3
            and f257[5] == 256 * 3
            and f257[6] == exp_h257,
            f"wide257 preservation mismatch: got {f257}, exp_hash={exp_h257}",
        )

        # Direct frozen B diagnostic ordering on 257-arg invalid inputs
        diag_cases = _t7_diag_cases()
        observed = {}
        for cname, src, exp_exit, exp_code, exp_stage in diag_cases:
            p = self._exec(
                [str(self.compiler), "check", "-", "--json"],
                tag=f"T7_diag:{cname}",
                route="compiler",
                stdin_bytes=src.encode("utf-8"),
            )
            d = json.loads(p.stdout.decode("utf-8"))
            require(
                p.returncode == exp_exit and d.get("code") == exp_code and d.get("stage") == exp_stage,
                f"diag {cname} mismatch: exit={p.returncode} d={d}",
            )
            observed[cname] = {"exit": p.returncode, "code": d["code"], "stage": d["stage"], "message": d["message"]}

        return {
            "id": "T7_wide257_preservation_and_diag_ordering",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "preserved_257": {
                "total_children": f257[1],
                "c256_start": f257[5],
                "order_hash": f257[6],
                "steps": r257["core"]["steps"],
                "peak_bytes": r257["resources"]["peak_bytes"],
            },
            "b_diagnostics": observed,
        }

    def test_t8_a4_using_file_retries_and_double_failure(self, scratch: Path) -> dict[str, Any]:
        dummy_file = scratch / "retry_slot0.bin"
        dummy_file.write_bytes(b"retry")

        r15 = self.run_parity(
            "r3_retries",
            "entry_retry_15",
            tag="T8_retry_15",
            extra_flags=["--read-file", f"0={dummy_file}"],
            args=["0"],
        )
        require(r15["core"]["value"] == "15", f"retry_15 expected 15, got {r15['core']}")
        require(r15["resources"]["file_opens"] == 15 and r15["resources"]["file_closes"] == 15, "retry_15 file count")

        r16 = self.run_parity(
            "r3_retries",
            "entry_retry_16",
            tag="T8_retry_16",
            extra_flags=["--read-file", f"0={dummy_file}"],
            args=["0"],
        )
        require(r16["core"]["value"] == "16", f"retry_16 expected 16, got {r16['core']}")
        require(r16["resources"]["file_opens"] == 16 and r16["resources"]["file_closes"] == 16, "retry_16 file count")

        rfresh = self.run_parity(
            "r3_retries",
            "entry_retry_16_fresh",
            tag="T8_retry_16_fresh_fn",
            extra_flags=["--read-file", f"0={dummy_file}"],
            args=["0"],
        )
        require(rfresh["core"]["value"] == "16", f"retry_16_fresh expected 16, got {rfresh['core']}")

        # Verify emitted C literal table for entry_retry_16 has EXACTLY 16 literals (not 32 duplicated!)
        p_emit = self._exec(
            [str(self.compiler), "emit-c", str(R3_RETRIES_PEP), "--entry", "entry_retry_16"],
            tag="T8_emit_c_literal_dedup",
            route="compiler",
        )
        require(p_emit.returncode == 0, "emit-c failed on entry_retry_16")
        lit_decls = re.findall(r"static const word literal\d+\[256\]=", p_emit.stdout.decode("utf-8"))
        require(
            len(lit_decls) == 16,
            f"expected exactly 16 text literals after retry truncation, found {len(lit_decls)}",
        )

        # Verify compiled PePoLa checker-state rollback model
        rmod = self.run_parity(
            "r3_retries",
            "entry_retry_model",
            tag="T8_retry_model",
            expect_trace_events=False,
        )
        mf = parse_pepola_value(rmod["core"]["value"])[1]
        # one_ok: moved, bindings=3, literals=1, retries=15, ok, ran_alt=true
        require(
            mf[0] == ("attempt_out", [("chk_snap", [("acc_state", ["moved"]), 3, 1, 15]), ("chk_err", ["ok"]), True]),
            f"bad one_ok model: {mf[0]}",
        )
        # both_fail: restored owner/1/0, retries=15, retains FIRST error t001_io_error, ran_alt=true
        require(
            mf[1] == ("attempt_out", [("chk_snap", [("acc_state", ["owner"]), 1, 0, 15]), ("chk_err", ["t001_io_error"]), True]),
            f"bad both_fail model: {mf[1]}",
        )
        # non-T001 (N001, S001): ran_alt=false, retries STILL 16!
        require(
            mf[2] == ("attempt_out", [("chk_snap", [("acc_state", ["moved"]), 3, 1, 16]), ("chk_err", ["n001_unknown"]), False]),
            f"bad n001 model: {mf[2]}",
        )
        require(
            mf[3] == ("attempt_out", [("chk_snap", [("acc_state", ["moved"]), 3, 1, 16]), ("chk_err", ["s001_arity"]), False]),
            f"bad s001 model: {mf[3]}",
        )
        # 15->ok/1, 16->ok/0, 17->t001_io_error/0, fresh->ok/0
        require(
            decode_enum(mf[4], "chk_err") == "ok" and mf[5] == 1
            and decode_enum(mf[6], "chk_err") == "ok" and mf[7] == 0
            and decode_enum(mf[8], "chk_err") == "t001_io_error" and mf[9] == 0
            and decode_enum(mf[10], "chk_err") == "ok" and mf[11] == 0,
            f"bad 15/16/17/fresh model: {mf[4:]}",
        )

        # Double failure (read_failed + close_failed) & nested triple failure (omitted=1)
        f_dbl = scratch / "double_fail.fix"
        f_dbl.write_bytes(b"slot=0\nbytes_hex=01020304\nread_error=read_failed\nclose_error=close_failed\n")
        rdbl = self.run_parity(
            "r3_retries",
            "entry_double_failure",
            tag="T8_double_failure",
            extra_flags=["--io-fixture", str(f_dbl)],
            args=["0"],
        )
        require(
            rdbl["core"]["value"] == "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))",
            f"bad double failure value: {rdbl['core']}",
        )
        require(rdbl["resources"]["file_close_fails"] == 1 and rdbl["resources"]["end_live_bytes"] == 0, "bad double failure resources")

        f_tri = scratch / "triple_fail.fix"
        f_tri.write_bytes(
            b"slot=0\nclose_error=close_failed\nslot=1\nbytes_hex=0102\nread_error=read_failed\nclose_error=close_failed\n"
        )
        rtri = self.run_parity(
            "r3_retries",
            "entry_nested_triple_failure",
            tag="T8_nested_triple_failure",
            extra_flags=["--io-fixture", str(f_tri)],
            args=["0", "1"],
        )
        require(
            rtri["core"]["value"] == "err(io_failure(io_error(read_failed),some(io_error(close_failed)),1))",
            f"bad triple failure value: {rtri['core']}",
        )

        # Direct frozen B negative retry checks: 17th retry -> T001; both fail -> retains first error; non-T001 -> no retry
        src17 = _t8_src_17()
        p17 = self._exec(
            [str(self.compiler), "check", "-", "--json"],
            tag="T8_b_17th_retry_t001",
            route="compiler",
            stdin_bytes=src17.encode("utf-8"),
        )
        d17 = json.loads(p17.stdout.decode("utf-8"))
        require(
            p17.returncode == 1
            and d17.get("code") == "T001"
            and d17.get("expected_type") == "io_error"
            and d17.get("actual_type") == "io_failure",
            f"17th retry expected T001 io_error vs io_failure, got {d17}",
        )

        b_retry_neg = _t8_b_retry_neg_cases()
        neg_obs = {}
        for cname, src, exp_code, exp_type in b_retry_neg:
            p = self._exec(
                [str(self.compiler), "check", "-", "--json"],
                tag=f"T8_b_neg:{cname}",
                route="compiler",
                stdin_bytes=src.encode("utf-8"),
            )
            d = json.loads(p.stdout.decode("utf-8"))
            require(p.returncode == 1 and d.get("code") == exp_code, f"{cname} failed: {d}")
            if exp_type is not None:
                require(d.get("expected_type") == exp_type, f"{cname} expected_type mismatch: {d}")
            neg_obs[cname] = {"code": d["code"], "expected_type": d.get("expected_type"), "message": d["message"]}

        return {
            "id": "T8_a4_using_file_retries_and_double_failure",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "retry_15_steps": r15["core"]["steps"],
            "retry_16_steps": r16["core"]["steps"],
            "retry_16_fresh_steps": rfresh["core"]["steps"],
            "retry_16_emitted_c_literals": len(lit_decls),
            "retry_17_diag": {"code": d17["code"], "expected_type": d17["expected_type"], "actual_type": d17["actual_type"]},
            "double_failure_value": rdbl["core"]["value"],
            "nested_triple_failure_value": rtri["core"]["value"],
            "b_negative_checks": neg_obs,
        }

    def test_t9_source_id_64bit(self, scratch: Path) -> dict[str, Any]:
        # 9a: K file examples/previous.pep -> k-67-b2b8715aa90b39ec
        prev_path = ROOT / "examples" / "previous.pep"
        prev_bytes = prev_path.read_bytes()
        exp_prev = oracle_source_id_k(prev_bytes)
        require(exp_prev == "k-67-b2b8715aa90b39ec", f"oracle mismatch on previous.pep: {exp_prev}")

        rk = self.run_parity(
            "r3_numerics",
            "entry_source_id_k",
            tag="T9a_k_previous",
            extra_flags=["--read-file", f"0={prev_path}"],
            args=["0"],
        )
        vk = parse_pepola_value(rk["core"]["value"])[1][0][1]
        require(vk[0] == 67 and vk[3] == exp_prev, f"k previous mismatch: {vk}")

        # 9b: Whitespace-only edit produces distinct K source_id matching B
        ws_path = scratch / "previous_ws.pep"
        ws_bytes = prev_bytes.replace(b"=", b" = ")
        ws_path.write_bytes(ws_bytes)
        p_b_ws = self._exec([str(self.compiler), "check", str(ws_path), "--json"], tag="T9b_b_ws", route="compiler")
        b_ws_id = json.loads(p_b_ws.stdout.decode())["source_id"]
        r_ws = self.run_parity(
            "r3_numerics",
            "entry_source_id_k",
            tag="T9b_k_ws_edit",
            extra_flags=["--read-file", f"0={ws_path}"],
            args=["0"],
        )
        v_ws = parse_pepola_value(r_ws["core"]["value"])[1][0][1]
        require(v_ws[3] == b_ws_id == oracle_source_id_k(ws_bytes) and v_ws[3] != exp_prev, f"ws edit mismatch: {v_ws} vs {b_ws_id}")

        # 9c: Single named module + whitespace-only edit (m-<len+4>-<hex16>)
        m1_path = scratch / "single_mod.pep"
        m1_bytes = b"module demo\nfn main()->u32!{}=1\n"
        m1_path.write_bytes(m1_bytes)
        p_b_m1 = self._exec([str(self.compiler), "check", str(m1_path), "--json"], tag="T9c_b_m1", route="compiler")
        b_m1_id = json.loads(p_b_m1.stdout.decode())["source_id"]
        r_m1 = self.run_parity(
            "r3_numerics",
            "entry_source_id_pkg",
            tag="T9c_named_single",
            extra_flags=["--read-file", f"0={m1_path}"],
            args=["1"],
        )
        v_m1 = parse_pepola_value(r_m1["core"]["value"])[1][0][1]
        _, _, exp_m1 = oracle_source_id_pkg([m1_bytes])
        require(v_m1[3] == b_m1_id == exp_m1, f"named single mismatch: {v_m1} vs {b_m1_id}")

        m1_ws_path = scratch / "single_mod_ws.pep"
        m1_ws_bytes = b"module demo\nfn main()->u32!{} = 1\n"
        m1_ws_path.write_bytes(m1_ws_bytes)
        p_b_m1ws = self._exec([str(self.compiler), "check", str(m1_ws_path), "--json"], tag="T9c_b_m1ws", route="compiler")
        b_m1ws_id = json.loads(p_b_m1ws.stdout.decode())["source_id"]
        r_m1ws = self.run_parity(
            "r3_numerics",
            "entry_source_id_pkg",
            tag="T9c_named_ws",
            extra_flags=["--read-file", f"0={m1_ws_path}"],
            args=["1"],
        )
        v_m1ws = parse_pepola_value(r_m1ws["core"]["value"])[1][0][1]
        require(v_m1ws[3] == b_m1ws_id and v_m1ws[3] != b_m1_id, f"named ws mismatch: {v_m1ws} vs {b_m1ws_id}")

        # 9d: Multi-module package examples/scene (4 units in B's exact order) AND reversed order sensitivity!
        scene_files = [
            ROOT / "examples" / "scene" / "main.pep",
            ROOT / "stdlib" / "geometry.pep",
            ROOT / "examples" / "scene" / "motion.pep",
            ROOT / "stdlib" / "math.pep",
        ]
        p_b_sc = self._exec([str(self.compiler), "check", str(scene_files[0]), "--json"], tag="T9d_b_scene", route="compiler")
        b_sc_id = json.loads(p_b_sc.stdout.decode())["source_id"]
        r_sc = self.run_parity(
            "r3_numerics",
            "entry_source_id_pkg",
            tag="T9d_scene_pkg",
            extra_flags=[
                "--read-file", f"0={scene_files[0]}",
                "--read-file", f"1={scene_files[1]}",
                "--read-file", f"2={scene_files[2]}",
                "--read-file", f"3={scene_files[3]}",
            ],
            args=["4"],
        )
        v_sc = parse_pepola_value(r_sc["core"]["value"])[1][0][1]
        _, _, exp_sc = oracle_source_id_pkg([p.read_bytes() for p in scene_files])
        require(v_sc[3] == b_sc_id == exp_sc, f"scene pkg mismatch: {v_sc} vs {b_sc_id}")

        # Reversed order (swap units 1 and 2) MUST produce distinct ID matching independent oracle!
        r_sc_rev = self.run_parity(
            "r3_numerics",
            "entry_source_id_pkg",
            tag="T9d_scene_reordered",
            extra_flags=[
                "--read-file", f"0={scene_files[0]}",
                "--read-file", f"1={scene_files[2]}",
                "--read-file", f"2={scene_files[1]}",
                "--read-file", f"3={scene_files[3]}",
            ],
            args=["4"],
        )
        v_sc_rev = parse_pepola_value(r_sc_rev["core"]["value"])[1][0][1]
        _, _, exp_sc_rev = oracle_source_id_pkg([scene_files[0].read_bytes(), scene_files[2].read_bytes(), scene_files[1].read_bytes(), scene_files[3].read_bytes()])
        require(v_sc_rev[3] == exp_sc_rev and v_sc_rev[3] != b_sc_id, f"reordered pkg mismatch: {v_sc_rev}")

        # 9e: BUG 4B regression — 65,536 B MUST reject (never truncate!), and 65,535 B fuel measurement
        f65536 = scratch / "max_plus1.bin"
        f65536.write_bytes(b"a" * 65536)
        r_over = self.run_parity(
            "r3_numerics",
            "entry_source_id_k",
            tag="T9e_over65536_reject",
            extra_flags=["--read-file", f"0={f65536}"],
            args=["0"],
        )
        require(
            r_over["core"]["value"] == "err(io_failure(io_error(quota_exceeded),none,0))",
            f"expected quota_exceeded on 65,536B file, got {r_over['core']}",
        )

        f65535 = scratch / "max_exact.bin"
        data65535 = b"a" * 65535
        f65535.write_bytes(data65535)
        exp_65535 = oracle_source_id_k(data65535)
        r_def_fuel = self.run_parity(
            "r3_numerics",
            "entry_source_id_k",
            tag="T9e_65535_default_fuel_l001",
            extra_flags=["--read-file", f"0={f65535}"],
            args=["0"],
            expect_exit=4,
            expect_abort=True,
        )
        require(r_def_fuel["core"]["code"] == "L001" and r_def_fuel["core"]["steps"] == 1000000, f"bad default fuel L001: {r_def_fuel['core']}")

        r_full_65535 = self.run_parity(
            "r3_numerics",
            "entry_source_id_k",
            tag="T9e_65535_exact_hash",
            extra_flags=["--fuel", "25000000", "--read-file", f"0={f65535}"],
            args=["0"],
        )
        v_65535 = parse_pepola_value(r_full_65535["core"]["value"])[1][0][1]
        require(v_65535[0] == 65535 and v_65535[3] == exp_65535, f"65535B hash mismatch: {v_65535} vs {exp_65535}")

        return {
            "id": "T9_source_id_64bit_k_and_packages",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "previous_k_id": vk[3],
            "previous_ws_id": v_ws[3],
            "named_single_id": v_m1[3],
            "named_ws_id": v_m1ws[3],
            "scene_4mod_id": v_sc[3],
            "scene_reordered_id": v_sc_rev[3],
            "scene_steps": r_sc["core"]["steps"],
            "size_65535_exact_id": v_65535[3],
            "size_65535_steps": r_full_65535["core"]["steps"],
            "size_65535_default_fuel_diag": {"code": r_def_fuel["core"]["code"], "steps": r_def_fuel["core"]["steps"]},
            "size_65536_rejection": {"value": r_over["core"]["value"], "steps": r_over["core"]["steps"], "peak_bytes": r_over["resources"]["peak_bytes"]},
        }

    def test_t10_decimal_binary32_boundaries(self, scratch: Path) -> dict[str, Any]:
        # 10a: Compiled f32 boundary operations & bit roundtrips
        rb = self.run_parity(
            "r3_numerics",
            "entry_f32_boundaries",
            tag="T10a_f32_boundaries",
            expect_trace_events=False,
        )
        bf = parse_pepola_value(rb["core"]["value"])[1]
        require(bf[0] == "1.40129846e-45" and bf[1] == "1.40129846e-45", f"bad subnormal: {bf[:2]}")
        require(bf[2] == "1.17549435e-38", f"bad min_norm: {bf[2]}")
        require(bf[3] == "0.0" and bf[4] == "0.0" and bf[5] is True and bf[6] == "0.0" and bf[7] == "0.0", f"bad signed zero: {bf[3:8]}")
        require(bf[8] == "3.40282347e38" and bf[9] == "3.40282347e38", f"bad max finite: {bf[8:10]}")
        require(bf[10] == "16777216.0" and bf[11] == "1.677722e7", f"bad ties-to-even: {bf[10:12]}")
        require(bf[12] == 1 and bf[13] == 0x00800000 and bf[14] == 0x7F7FFFFF, f"bad boundary bits: {bf[12:15]}")

        # 10b: Bit-exact unpack/repack roundtrip across subnormal, normal, negative, max
        for lit in T10B_ROUNDTRIP_LITERALS:
            rrt = self.run_parity(
                "r3_numerics",
                "entry_f32_bits_roundtrip",
                tag=f"T10b_rt:{lit}",
                args=[lit],
                expect_trace_events=False,
            )
            rtf = parse_pepola_value(rrt["core"]["value"])[1]
            exp_bits = oracle_f32_bits_from_float(no.rounded(lit))
            require(rtf[0] == exp_bits and rtf[2] is True, f"bits roundtrip mismatch for {lit}: {rtf} vs {exp_bits}")

        # 10c: Pure compiled PePoLa decimal parser & binary32 printer vs B & independent oracle
        # Includes BUG 4A exp==1 regression suite & multi-binade sweep across exp=0,1,2,126,127,128,253,254!
        dec_results = []
        for idx, s in enumerate(T10C_DECIMAL_CASES):
            exp = oracle_parse_pepola_decimal(s)
            df = scratch / f"dec_{idx}.txt"
            df.write_bytes(s.encode("ascii"))
            r = self.run_parity(
                "r3_numerics",
                "entry_parse_print_f32",
                tag=f"T10c_dec:{s}",
                extra_flags=["--read-file", f"0={df}"],
                args=["0"],
            )
            pf = parse_pepola_value(r["core"]["value"])[1][0][1]
            got_st = decode_enum(pf[0], "dec_status")
            got_neg, got_raw_bits, got_norm_bits, got_val, got_printed = pf[1], pf[2], pf[3], pf[4], pf[5]
            require(got_st == exp["status"], f"decimal {s}: status {got_st} != {exp['status']}")
            if exp["status"] == "ok":
                require(
                    got_neg == exp["raw_neg"]
                    and got_raw_bits == exp["raw_bits"]
                    and got_norm_bits == exp["norm_bits"]
                    and got_printed == exp["printed"]
                    and got_val == exp["printed"],
                    f"decimal {s} mismatch: got={pf} exp={exp}",
                )
            # Also cross-check against frozen B directly!
            b_src = _t10c_b_src(s)
            pb = self._exec([str(self.compiler), "run", "-", "--json"], tag=f"T10c_b:{s}", route="compiler", stdin_bytes=b_src)
            bd = json.loads(pb.stdout.decode("utf-8"))
            if exp["status"] == "ok":
                require(pb.returncode == 0 and bd["value"] == exp["printed"], f"B mismatch on {s}: {bd}")
            else:
                require(pb.returncode == 1, f"B expected reject on {s}, got exit={pb.returncode} {bd}")
            dec_results.append(
                {
                    "input": s,
                    "status": got_st,
                    "raw_neg": got_neg,
                    "raw_bits_hex": f"0x{got_raw_bits:08x}",
                    "norm_bits_hex": f"0x{got_norm_bits:08x}",
                    "printed": got_printed,
                    "steps": r["core"]["steps"],
                }
            )
        return {
            "id": "T10_decimal_binary32_boundaries_and_signed_zero",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "cases_verified": len(dec_results),
            "signed_zero_observed": [x for x in dec_results if x["input"] in ("0.0", "-0.0")],
            "exp1_regression_observed": [
                x for x in dec_results if x["input"] in ("1.17549449e-38", "2.35098856e-38", "-2.29572569e-38", "2.3509887e-38")
            ],
            "overflow_boundary_observed": [x for x in dec_results if x["input"] in ("3.4028234e38", "3.4028235e38", "3.4028236e38")],
            "subnormal_boundary_observed": [x for x in dec_results if x["input"] in ("7.0064923e-46", "7.0064924e-46", "1.0e-45", "1.17549435e-38")],
        }

    def test_t11_vector_length_exact_vs_naive(self) -> dict[str, Any]:
        # All 16 extreme halfway/subnormal/overflow vectors + 32 stratified random vectors from numeric_oracle.py
        vecs = list(no.vectors(32))
        require(len(vecs) == 48, f"expected 48 vectors, got {len(vecs)}")
        max_steps = 0
        finite_cnt = 0
        overflow_cnt = 0
        naive_failures = []

        for idx, vec in enumerate(vecs):
            truth = no.magnitude(vec)
            is_ovf = truth == "trap.nonfinite"
            exp_spell = "trap.nonfinite" if is_ovf else no.canonical(truth)
            exp_bits = 0 if is_ovf else oracle_f32_bits_from_float(truth)

            # 1. Pure compiled PePoLa bounded wider-intermediate implementation (NO built-in hypot3!)
            re_exact = self.run_parity(
                "r3_numerics",
                "entry_hypot3_exact",
                tag=f"T11_exact_{idx:02d}",
                args=list(vec),
                expect_trace_events=False,
            )
            ef = parse_pepola_value(re_exact["core"]["value"])[1]
            max_steps = max(max_steps, int(re_exact["core"]["steps"]))
            if is_ovf:
                overflow_cnt += 1
                require(ef[0] is False and ef[2] == 0, f"vec {idx} {vec}: expected nonfinite, got {ef}")
            else:
                finite_cnt += 1
                require(
                    ef[0] is True and ef[1] == exp_spell and ef[2] == exp_bits,
                    f"vec {idx} {vec}: exact mismatch got={ef} exp=({exp_spell}, {exp_bits})",
                )

            # 2. Cross-check built-in hypot3 on all 16 halfway cases across interp/-O0/-O2
            if idx < 16:
                re_bi = self.run_parity(
                    "r3_numerics",
                    "entry_hypot3_builtin",
                    tag=f"T11_builtin_{idx:02d}",
                    args=list(vec),
                    expect_exit=3 if is_ovf else 0,
                    expect_trace_events=False,
                )
                got_bi = re_bi["core"]["code"] if is_ovf else re_bi["core"]["value"]
                require(got_bi == exp_spell, f"builtin hypot3 mismatch on {vec}: {got_bi} != {exp_spell}")

                # 3. Run naive binary32 squaring on halfway cases to record concrete failures
                if idx in (2, 3, 10, 14):
                    rn = self.run_parity(
                        "r3_numerics",
                        "entry_hypot3_naive",
                        tag=f"T11_naive_neg_{idx:02d}",
                        args=list(vec),
                        expect_exit=3 if idx == 2 else 0,
                        expect_trace_events=False,
                    )
                    nv = rn["core"]["code"] if rn["core"]["ok"] is False else rn["core"]["value"]
                    require(nv != exp_spell, f"naive unexpectedly matched on {vec}: {nv}")
                    naive_failures.append({"vec": list(vec), "exact": exp_spell, "naive": nv})

        return {
            "id": "T11_vector_length_exact_vs_naive",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "vectors_verified": len(vecs),
            "halfway_vectors": 16,
            "stratified_random_vectors": 32,
            "finite_count": finite_cnt,
            "overflow_count": overflow_cnt,
            "max_steps_exact_pepola": max_steps,
            "naive_binary32_failures_proven": naive_failures,
        }

    def test_t12_planted_negative_controls(self, scratch: Path) -> dict[str, Any]:
        """Run 7 planted mutants in disposable copies across interp, -O0, -O2 and prove every one is caught."""
        controls: list[dict[str, Any]] = []
        suffix = exe_suffix()

        def run_mutant_all_routes(
            mut_pep: Path,
            entry: str,
            tag: str,
            extra_flags: list[str],
            args: list[str],
            validator,
        ) -> dict[str, Any]:
            caught_routes = []
            for route in ("interp", "O0", "O2"):
                if route == "interp":
                    cmd = [str(self.compiler), "run", str(mut_pep), "--entry", entry, "--json", *extra_flags]
                else:
                    opt = route[1:]
                    mbin = scratch / f"mut_{tag}_{route}{suffix}"
                    pb = self._exec(
                        [
                            str(self.compiler),
                            "build",
                            str(mut_pep),
                            "--entry",
                            entry,
                            "--target",
                            "host",
                            "--opt",
                            opt,
                            "--json",
                            "-o",
                            str(mbin),
                        ],
                        tag=f"T12_build:{tag}:{route}",
                        route=f"build-{route}",
                    )
                    require(pb.returncode == 0, f"mutant {tag} failed to build {route}: {pb.stdout.decode()}")
                    cmd = [str(mbin), "--json", *extra_flags]
                if args:
                    cmd.append("--")
                    cmd.extend(args)
                pr = self._exec(cmd, tag=f"T12_run:{tag}:{route}", route=route)
                payload = json.loads(pr.stdout.decode("utf-8"))
                caught = False
                err_msg = ""
                try:
                    validator(payload)
                except VerificationError as exc:
                    caught = True
                    err_msg = str(exc)
                require(caught, f"planted mutant {tag} was NOT caught on route {route}! payload={payload}")
                caught_routes.append({"route": route, "caught_reason": err_msg})
            return {"mutant": tag, "caught_all_routes": True, "routes": caught_routes}

        orig_tables = R3_TABLES_PEP.read_text(encoding="utf-8")

        # Mutant 1: swap add(10,20) children -> add(20,10)
        mut1_src = orig_tables.replace(
            "let(ch1,write_child_row(move_out(ch0),0,row_id(0,1)),let(ch2,write_child_row(move_out(ch1),1,row_id(1,1))",
            "let(ch1,write_child_row(move_out(ch0),0,row_id(1,1)),let(ch2,write_child_row(move_out(ch1),1,row_id(0,1))",
            1,
        )
        require(mut1_src != orig_tables, "mutant 1 replacement failed")
        mut1_pep = scratch / "mut1_swap_children.pep"
        mut1_pep.write_text(mut1_src, encoding="utf-8")
        add_src = scratch / "mut_add.src"
        add_src.write_bytes(b"add(10,20)")

        def check_add_order(payload: dict[str, Any]) -> None:
            f = parse_pepola_value(payload["value"])[1][0][1]
            c0 = decode_slice16(f[11])
            c1 = decode_slice16(f[15])
            require(c0 == b"10" and c1 == b"20", f"child order corrupted: got ({c0!r}, {c1!r}) expected (b'10', b'20')")

        controls.append(
            run_mutant_all_routes(mut1_pep, "entry_add_demo", "swap_add_children", ["--read-file", f"0={add_src}"], ["0"], check_add_order)
        )

        # Mutant 2: bypass stale-ID gen comparison in check_row_id
        mut2_src = orig_tables.replace(
            "if(eq(req_gen,stored_gen),row_status(ok),row_status(stale))",
            "row_status(ok)",
            1,
        )
        require(mut2_src != orig_tables, "mutant 2 replacement failed")
        mut2_pep = scratch / "mut2_bypass_stale.pep"
        mut2_pep.write_text(mut2_src, encoding="utf-8")
        stale_ops = b"".join(struct.pack("<III", op, a, b) for op, a, b in [(1, 10, 12), (4, 0, 0), (1, 50, 60)])
        stale_f = scratch / "mut_stale.bin"
        stale_f.write_bytes(stale_ops)

        def check_stale_rejected(payload: dict[str, Any]) -> None:
            f = parse_pepola_value(payload["value"])[1][0][1]
            st = decode_enum(f[12], "row_status")
            require(st == "stale", f"stale row_id(0,1) was accepted as {st!r} after slot reuse!")

        controls.append(
            run_mutant_all_routes(
                mut2_pep,
                "entry_expr_stack_demo",
                "bypass_stale_gen",
                ["--read-file", f"0={stale_f}"],
                ["0", "4", "4", "4", "4"],
                check_stale_rejected,
            )
        )

        # Mutant 3: naive binary32 norm on halfway vector (12000003.0, 16000004.0, 0.0)
        def check_halfway_norm(payload: dict[str, Any]) -> None:
            exp = no.canonical(no.magnitude(("12000003.0", "16000004.0", "0.0")))
            require(payload.get("value") == exp, f"naive norm returned {payload.get('value')!r}, expected exact {exp!r}")

        controls.append(
            run_mutant_all_routes(
                R3_NUMERICS_PEP,
                "entry_hypot3_naive",
                "naive_binary32_norm",
                [],
                ["12000003.0", "16000004.0", "0.0"],
                check_halfway_norm,
            )
        )

        # Mutant 4: broken A3 cursor rollback that leaves node_count/next_id incremented on child_full
        a3_src = scratch / "mut_a3.src"
        a3_src.write_bytes(b"add(10,20);add")
        mut4_src = orig_tables.replace(
            "a3_cursor(field(cur,name_count),nc,cc,field(cur,gen),nc,add(field(cur,rollbacks),1),ah,sr,table_err(child_full))",
            "a3_cursor(field(cur,name_count),add(nc,add_nodes),cc,field(cur,gen),add(nc,add_nodes),add(field(cur,rollbacks),1),ah,sr,table_err(child_full))",
            1,
        )
        require(mut4_src != orig_tables, "mutant 4 replacement failed")
        mut4_pep = scratch / "mut4_broken_rollback.pep"
        mut4_pep.write_text(mut4_src, encoding="utf-8")

        def check_a3_rollback(payload: dict[str, Any]) -> None:
            f = parse_pepola_value(payload["value"])[1][0][1]
            require((f[3], f[4], f[5]) == (2, 2, 2), f"rollback leaked partial row: after_rb=({f[3]},{f[4]},{f[5]})")
            require(f[6] is True, f"rollback failed to zero aborted buffer slot: rb_bytes_zeroed={f[6]}")

        controls.append(
            run_mutant_all_routes(
                mut4_pep,
                "entry_a3_separate",
                "broken_a3_rollback",
                ["--read-file", f"0={a3_src}"],
                ["0"],
                check_a3_rollback,
            )
        )

        # Mutant 5 (Defect 1A): delete ONLY the buffer-zeroing undo write while keeping cursor rollback intact!
        mut5_src = orig_tables.replace(
            "let(okrb,edit(nd_z,nv3,seq(let(r0,buf_set(nv3,64,u8(0)),unit),let(r1,buf_set(nv3,68,u8(0)),unit),buf_set(nv3,80,u8(0)))),unit)",
            "unit",
            1,
        )
        require(mut5_src != orig_tables, "mutant 5 replacement failed")
        mut5_pep = scratch / "mut5_broken_buf_undo.pep"
        mut5_pep.write_text(mut5_src, encoding="utf-8")
        controls.append(
            run_mutant_all_routes(
                mut5_pep,
                "entry_a3_separate",
                "broken_a3_buf_undo",
                ["--read-file", f"0={a3_src}"],
                ["0"],
                check_a3_rollback,
            )
        )

        # Mutant 6 (Issue A): bypass 12-byte op record alignment check
        mut6_src = orig_tables.replace("let(aligned,eq(rem(raw_len,12),0),", "let(aligned,true,", 1)
        require(mut6_src != orig_tables, "mutant 6 replacement failed")
        mut6_pep = scratch / "mut6_bypass_alignment.pep"
        mut6_pep.write_text(mut6_src, encoding="utf-8")
        trunc35 = b"".join(struct.pack("<III", op, a, b) for op, a, b in [(2, 0, 3), (1, 4, 6), (3, 0, 0)])[:-1]
        trunc35_f = scratch / "mut_trunc35.bin"
        trunc35_f.write_bytes(trunc35)

        def check_trunc_rejected(payload: dict[str, Any]) -> None:
            f = parse_pepola_value(payload["value"])[1][0][1]
            err_v = decode_enum(f[0], "table_err")
            require(err_v == "truncated_op" and f[1] == 0, f"truncated 35B returned err={err_v!r} nodes={f[1]}")

        controls.append(
            run_mutant_all_routes(
                mut6_pep,
                "entry_expr_stack_demo",
                "bypass_stack_alignment",
                ["--read-file", f"0={trunc35_f}"],
                ["0", "8", "8", "4", "8"],
                check_trunc_rejected,
            )
        )

        # Mutant 7 (Issue A): bypass post-fold unclosed-call check
        mut7_src = orig_tables.replace("lt(0,field(cur_raw,stack_depth))", "false", 1)
        require(mut7_src != orig_tables, "mutant 7 replacement failed")
        mut7_pep = scratch / "mut7_bypass_unclosed.pep"
        mut7_pep.write_text(mut7_src, encoding="utf-8")
        unclosed24 = b"".join(struct.pack("<III", op, a, b) for op, a, b in [(2, 0, 3), (1, 4, 6)])
        unclosed24_f = scratch / "mut_unclosed24.bin"
        unclosed24_f.write_bytes(unclosed24)

        def check_unclosed_rejected(payload: dict[str, Any]) -> None:
            f = parse_pepola_value(payload["value"])[1][0][1]
            err_v = decode_enum(f[0], "table_err")
            require(err_v == "unclosed_call", f"unclosed 24B returned err={err_v!r}")

        controls.append(
            run_mutant_all_routes(
                mut7_pep,
                "entry_expr_stack_demo",
                "bypass_unclosed_check",
                ["--read-file", f"0={unclosed24_f}"],
                ["0", "8", "8", "4", "8"],
                check_unclosed_rejected,
            )
        )

        return {
            "id": "T12_planted_negative_controls",
            "status": "pass",
            "routes": ["interp", "O0", "O2"],
            "controls_caught": len(controls),
            "controls": controls,
        }

    def run_all(self) -> dict[str, Any]:
        # Write complete pre-execution plan BEFORE running any compiler or test command!
        predictions = build_predictions_manifest()
        self.predictions_path.write_text(json.dumps(predictions, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        self._log(f"# Stage 0 R3 Work Log ({self.evidence_dir.name})")
        self._log(f"- Compiler: `{self.compiler}`")
        self._log(f"- SHA-256: `{self.compiler_identity['compiler_sha256']}` (verified_b={self.compiler_identity['verified_b']})")
        self._log(f"- Platform: `{platform.platform()}` (`{platform.system()} {platform.machine()}`)")
        self._log(f"- Planned runs: `{predictions['total_expected_runs']}` (plan_sha256=`{predictions['plan_sha256']}`)")
        self._log("")

        self.build_all_entries()

        with tempfile.TemporaryDirectory(prefix="pepola-r3-scratch-") as td:
            scratch = Path(td)
            tests: list[dict[str, Any]] = []
            group_calls = [
                ("T1_add_10_20", lambda: self.test_t1_add_10_20(scratch)),
                ("T2_names_siblings_long_misses", lambda: self.test_t2_names_siblings_long_misses(scratch)),
                ("T3_expr_stack_deep_wide_bounds_stale", lambda: self.test_t3_expr_stack_deep_wide_bounds_stale(scratch)),
                ("T4_a3_live_update_rollback_comparison", lambda: self.test_t4_a3_live_update_rollback(scratch)),
                ("T5_computed_byte_conv_and_phase5_controls", lambda: self.test_t5_computed_byte_conv_and_controls()),
                ("T6_cells_4096_vs_updated_4097", lambda: self.test_t6_cells_4096_vs_4097()),
                ("T7_wide257_preservation_and_diag_ordering", lambda: self.test_t7_wide257_and_diag_ordering()),
                ("T8_a4_using_file_retries_and_double_failure", lambda: self.test_t8_a4_using_file_retries_and_double_failure(scratch)),
                ("T9_source_id_64bit_k_and_packages", lambda: self.test_t9_source_id_64bit(scratch)),
                ("T10_decimal_binary32_boundaries_and_signed_zero", lambda: self.test_t10_decimal_binary32_boundaries(scratch)),
                ("T11_vector_length_exact_vs_naive", lambda: self.test_t11_vector_length_exact_vs_naive()),
                ("T12_planted_negative_controls", lambda: self.test_t12_planted_negative_controls(scratch)),
            ]
            for gid, fn in group_calls:
                self._current_group = gid
                tests.append(fn())

        for rec in tests:
            self.records[rec["id"]] = rec
            self._log(f"- PASS `{rec['id']}` (routes={rec['routes']})")

        summary = {
            "schema": "pepola-r3-evidence-v2",
            "mode": self.mode,
            "platform": platform.platform(),
            "host_system": platform.system(),
            "machine": platform.machine(),
            "compiler_sha256": self.compiler_identity["compiler_sha256"],
            "r3_harness_sha256": sha256_file(Path(__file__).resolve()),
            "predictions_file": "predictions.json",
            "compiler_identity": self.compiler_identity,
            "modules": {
                p.stem: {"path": str(p.relative_to(ROOT)), "bytes": p.stat().st_size, "sha256": sha256_file(p)}
                for p in R3_MODULES
            },
            "build_matrix": self.build_matrix,
            "total_logged_runs": self.run_count,
            "records": self.records,
            "verdict": "pass",
        }

        ev_json_path = self.evidence_dir / "r3-evidence.json"
        ev_json_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        self._write_summary_md(summary)
        (self.evidence_dir / "WORK-LOG.md").write_text("\n".join(self.work_log_lines) + "\n", encoding="utf-8")

        validate_evidence_bundle(
            self.evidence_dir,
            require_verified_b=(self.mode == "verify"),
            expected_compiler_sha256=self.expected_sha256,
        )
        return summary

    def _write_summary_md(self, summary: dict[str, Any]) -> None:
        (self.evidence_dir / "summary.md").write_text(format_summary_md(summary), encoding="utf-8")


def format_summary_md(summary: dict[str, Any]) -> str:
    lines = [
        "# Stage 0 R3 Verification Summary",
        "",
        f"- **Verdict:** `{summary['verdict']}` (`{len(summary['records'])}/{len(EXPECTED_TEST_IDS)}` cases passed)",
        f"- **Compiler:** `{summary['compiler_identity']['compiler_path']}`",
        f"- **SHA-256:** `{summary['compiler_identity']['compiler_sha256']}` (`verified_b={summary['compiler_identity']['verified_b']}`)",
        f"- **Harness SHA-256:** `{summary['r3_harness_sha256']}`",
        f"- **Total logged runs:** `{summary['total_logged_runs']}`",
        "",
        "## Compiled PePoLa Modules & Entries",
        "",
        "| Module | Entry | Source B | Emitted C B | -O0 B | -O2 B |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for key, meta in sorted(summary["build_matrix"].items()):
        lines.append(
            f"| `{meta['module']}` | `{meta['entry']}` | {meta['source_bytes']} | "
            f"{meta['c_bytes']} | {meta['O0_bytes']} | {meta['O2_bytes']} |"
        )
    lines.extend(
        [
            "",
            "## Verification Cases",
            "",
            "| Case ID | Status | Routes |",
            "|---|---|---|",
        ]
    )
    for tid in EXPECTED_TEST_IDS:
        rec = summary["records"][tid]
        lines.append(f"| `{tid}` | `{rec['status']}` | `{','.join(rec['routes'])}` |")
    return "\n".join(lines) + "\n"


def _load_verified_stream(row: dict[str, Any], stream: str, evidence_dir: Path) -> bytes:
    """Strictly verify inline or blob-offloaded stdout/stderr; never allow *_truncated to skip checks."""
    seq = row.get("seq")
    tag = row.get("tag")
    nbytes = row.get(f"{stream}_bytes")
    trunc = row.get(f"{stream}_truncated")
    utf8_exact = row.get(f"{stream}_utf8_exact")
    sha = row.get(f"{stream}_sha256")
    head = row.get(f"{stream}_head")
    blob_rel = row.get(f"{stream}_blob")

    require(_is_strict_int(nbytes) and nbytes >= 0, f"invalid {stream}_bytes at seq={seq} tag={tag}: {nbytes!r}")
    require(isinstance(trunc, bool), f"invalid {stream}_truncated at seq={seq} tag={tag}: {trunc!r}")
    require(isinstance(utf8_exact, bool), f"invalid {stream}_utf8_exact at seq={seq} tag={tag}: {utf8_exact!r}")
    require(_is_hex64(sha), f"invalid {stream}_sha256 at seq={seq} tag={tag}: {sha!r}")
    require(isinstance(head, str), f"invalid {stream}_head at seq={seq} tag={tag}")
    require(
        trunc == (nbytes > INLINE_LIMIT),
        f"raw-runs {stream}_truncated tamper at seq={seq} tag={tag}: "
        f"truncated={trunc} vs {stream}_bytes={nbytes} (INLINE_LIMIT={INLINE_LIMIT})",
    )

    if not trunc:
        require(blob_rel is None, f"unexpected {stream}_blob on non-truncated row at seq={seq} tag={tag}: {blob_rel!r}")
        require(utf8_exact is True, f"raw-runs non-UTF8 {stream} at seq={seq} tag={tag}")
        raw = head.encode("utf-8")
        require(
            len(raw) == nbytes and sha256_bytes(raw) == sha,
            f"raw-runs {stream}_sha256 tamper at seq={seq} tag={tag}",
        )
        return raw

    require(
        isinstance(blob_rel, str)
        and blob_rel.startswith("blobs/")
        and "/" not in blob_rel[6:]
        and "\\" not in blob_rel
        and ".." not in blob_rel,
        f"missing/invalid {stream}_blob for truncated stream at seq={seq} tag={tag}: {blob_rel!r}",
    )
    blobs_root = (evidence_dir / "blobs").resolve()
    blob_path = (evidence_dir / blob_rel).resolve()
    require(
        blob_path.parent == blobs_root and blob_path.is_file(),
        f"missing or escaped {stream}_blob file at seq={seq} tag={tag}: {blob_rel!r}",
    )
    raw = blob_path.read_bytes()
    require(
        len(raw) == nbytes,
        f"raw-runs {stream}_blob size mismatch at seq={seq} tag={tag}: disk={len(raw)} vs recorded={nbytes}",
    )
    require(sha256_bytes(raw) == sha, f"raw-runs {stream}_sha256 tamper on blob at seq={seq} tag={tag}")
    require(
        head == raw[:INLINE_LIMIT].decode("utf-8", errors="replace"),
        f"raw-runs {stream}_head mismatch against blob at seq={seq} tag={tag}",
    )
    require(utf8_exact is False, f"raw-runs {stream}_utf8_exact must be False when truncated at seq={seq} tag={tag}")
    return raw


def validate_evidence_bundle(
    evidence_dir: Path,
    *,
    require_verified_b: bool = True,
    verify_live_sources: bool = True,
    expected_compiler_sha256: str | None = None,
) -> None:
    """Independently validate an R3 evidence directory on disk (rejects tampering/omissions/duplicates/swaps)."""
    ev_path = evidence_dir / "r3-evidence.json"
    raw_path = evidence_dir / "raw-runs.jsonl"
    sum_path = evidence_dir / "summary.md"
    log_path = evidence_dir / "WORK-LOG.md"
    for req_file in (ev_path, raw_path, sum_path, log_path):
        require(req_file.is_file(), f"missing evidence artifact: {req_file}")

    summary = json.loads(ev_path.read_text(encoding="utf-8"))
    require(summary.get("schema") == "pepola-r3-evidence-v2", f"bad schema {summary.get('schema')!r}")
    require(summary.get("verdict") == "pass", f"non-pass verdict {summary.get('verdict')!r}")

    norm_expected_sha: str | None = None
    if expected_compiler_sha256 is not None:
        norm_expected_sha = expected_compiler_sha256.strip().lower()
        require(_is_hex64(norm_expected_sha), f"invalid expected_compiler_sha256: {expected_compiler_sha256!r}")

    # Verify harness digest against live script
    harness_sha = summary.get("r3_harness_sha256")
    require(_is_hex64(harness_sha), f"missing/invalid r3_harness_sha256: {harness_sha!r}")
    if verify_live_sources:
        live_harness_sha = sha256_file(Path(__file__).resolve())
        require(
            harness_sha == live_harness_sha,
            f"r3_harness_sha256 mismatch: recorded={harness_sha}, live={live_harness_sha}",
        )

    # Verify compiler identity with normalized host system & machine (macOS->Darwin, AMD64->x86_64, aarch64->arm64)
    ci = summary.get("compiler_identity", {})
    require(isinstance(ci, dict), f"missing compiler_identity: {ci!r}")
    top_sha = summary.get("compiler_sha256")
    cid_sha = ci.get("compiler_sha256")
    require(_is_hex64(top_sha) and _is_hex64(cid_sha), f"invalid compiler_sha256: top={top_sha!r}, ci={cid_sha!r}")
    require(top_sha == cid_sha, f"contradictory compiler_sha256: top={top_sha!r} vs ci={cid_sha!r}")

    plat_obj = ci.get("platform", {})
    require(isinstance(plat_obj, dict), f"invalid compiler_identity.platform: {plat_obj!r}")
    ci_sys = _normalize_system_name(plat_obj.get("system"))
    host_sys = _normalize_system_name(summary.get("host_system"))
    plat_str_sys = _normalize_system_name(summary.get("platform"))
    eff_sys = ci_sys or host_sys or plat_str_sys
    require(eff_sys is not None, f"unrecognized host system in evidence bundle: {plat_obj!r} / {summary.get('platform')!r}")
    if ci_sys is not None and host_sys is not None:
        require(ci_sys == host_sys, f"contradictory host systems: ci={ci_sys!r} vs host_system={host_sys!r}")
    if ci_sys is not None and plat_str_sys is not None:
        require(ci_sys == plat_str_sys, f"contradictory platform string: ci={ci_sys!r} vs platform={summary.get('platform')!r}")

    ci_mach = _normalize_machine_name(plat_obj.get("machine"))
    sum_mach = _normalize_machine_name(summary.get("machine"))
    eff_mach = ci_mach or sum_mach
    require(eff_mach is not None, f"unrecognized machine in evidence bundle: {plat_obj!r} / {summary.get('machine')!r}")
    if ci_mach is not None and sum_mach is not None:
        require(ci_mach == sum_mach, f"contradictory machine: ci={ci_mach!r} vs summary={sum_mach!r}")

    if require_verified_b or summary.get("mode") == "verify":
        require(summary.get("mode") == "verify" and ci.get("mode") == "verify", f"non-verify mode: {summary.get('mode')!r}")
        require(ci.get("verified_b") is True, "verify bundle must have verified_b=True")
        require(ci.get("pinned_commit") == PINNED_B_COMMIT, f"bad pinned_commit {ci.get('pinned_commit')!r}")
        require(ci.get("version") == PINNED_B_VERSION, f"bad compiler version {ci.get('version')!r}")
        plat_key = (eff_sys, eff_mach)
        pinned_sha = PINNED_B_SHA256_BY_PLATFORM.get(plat_key)
        if pinned_sha is not None:
            require(
                norm_expected_sha is None or norm_expected_sha == pinned_sha,
                f"verify validation forbids overriding pinned platform {plat_key} SHA-256 ({pinned_sha}) with {norm_expected_sha}",
            )
            trusted_sha = pinned_sha
        else:
            require(
                norm_expected_sha is not None,
                f"unpinned platform {plat_key!r} in evidence bundle requires explicit expected_compiler_sha256",
            )
            trusted_sha = norm_expected_sha
        require(
            cid_sha == trusted_sha and ci.get("pinned_sha256") == trusted_sha,
            f"compiler_sha256 mismatch: got {cid_sha!r} (recorded pin {ci.get('pinned_sha256')!r}), expected {trusted_sha!r}",
        )

    # Verify predictions.json matches authoritative expected_r3_plan()
    pred_rel = summary.get("predictions_file")
    require(isinstance(pred_rel, str) and bool(pred_rel), f"missing predictions_file in summary: {pred_rel!r}")
    pred_path = evidence_dir / pred_rel
    require(pred_path.is_file(), f"missing predictions manifest on disk: {pred_path}")
    pred_data = json.loads(pred_path.read_text(encoding="utf-8"))
    expected_manifest = build_predictions_manifest()
    require(pred_data.get("schema") == expected_manifest["schema"], f"bad predictions schema {pred_data.get('schema')!r}")
    require(
        pred_data.get("expected_test_ids") == expected_manifest["expected_test_ids"],
        "predictions.json expected_test_ids mismatch",
    )
    require(
        pred_data.get("expected_entries") == expected_manifest["expected_entries"],
        "predictions.json expected_entries mismatch",
    )
    require(
        pred_data.get("plan_sha256") == expected_manifest["plan_sha256"]
        and pred_data.get("cases") == expected_manifest["cases"]
        and pred_data.get("total_expected_runs") == expected_manifest["total_expected_runs"],
        "predictions.json does not match authoritative expected_r3_plan()",
    )

    # Verify all 3 .pep live source hashes
    mods = summary.get("modules", {})
    if verify_live_sources:
        for pep_path in R3_MODULES:
            mrec = mods.get(pep_path.stem)
            require(isinstance(mrec, dict), f"missing module metadata for {pep_path.stem}")
            require(
                mrec.get("bytes") == pep_path.stat().st_size and mrec.get("sha256") == sha256_file(pep_path),
                f"live source digest mismatch for {pep_path.name}",
            )

    # Verify compiled binaries
    expected_entries = {f"{m}::{e}" for m, es in MODULE_ENTRIES.items() for e in es}
    actual_entries = set(summary.get("build_matrix", {}).keys())
    require(actual_entries == expected_entries, f"build_matrix entries mismatch: diff={expected_entries ^ actual_entries}")
    bin_ext = ".exe" if eff_sys == "Windows" else ""
    for key, meta in summary["build_matrix"].items():
        require(meta["c_bytes"] > 0 and meta["O0_bytes"] > 0 and meta["O2_bytes"] > 0, f"bad build sizes for {key}")
        if verify_live_sources:
            mod_meta = mods.get(meta["module"], {})
            require(
                meta.get("source_sha256") == mod_meta.get("sha256"),
                f"build_matrix source_sha256 mismatch for {key}",
            )
        for opt in ("O0", "O2"):
            expected_fname = f"{meta['module']}__{meta['entry']}__{opt}{bin_ext}"
            fname = meta.get(f"{opt}_filename") or expected_fname
            require(
                fname == expected_fname,
                f"binary filename mismatch for {key} ({eff_sys}): got {fname!r}, expected {expected_fname!r}",
            )
            bpath = evidence_dir / "bins" / fname
            require(bpath.is_file(), f"binary missing: {bpath}")
            require(bpath.stat().st_size == meta[f"{opt}_bytes"], f"binary size mismatch: {bpath}")
            exp_bsha = meta.get(f"{opt}_sha256")
            require(_is_hex64(exp_bsha), f"missing {opt}_sha256 for {key}")
            actual_bsha = sha256_file(bpath)
            require(
                actual_bsha == exp_bsha,
                f"binary SHA-256 tamper detected on {bpath.name}: disk={actual_bsha}, recorded={exp_bsha}",
            )

    recs = summary.get("records", {})
    require(set(recs.keys()) == set(EXPECTED_TEST_IDS), f"record IDs mismatch: {set(recs.keys()) ^ set(EXPECTED_TEST_IDS)}")
    for tid in EXPECTED_TEST_IDS:
        rec = recs[tid]
        require(rec.get("status") == "pass", f"case {tid} did not pass")
        if tid in THREE_ROUTE_TEST_IDS:
            require(set(rec.get("routes", [])) == {"interp", "O0", "O2"}, f"case {tid} missing 3-route coverage")

    # Build authoritative per-case expectations from predictions.json / expected_r3_plan()
    expected_counts: Counter[tuple[str, str]] = Counter()
    expected_case_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for case in expected_manifest["cases"]:
        ckey = (case["tag"], case["route"])
        require(ckey not in expected_case_by_key, f"duplicate key in expected_r3_plan: {ckey}")
        expected_counts[ckey] += int(case["expected_count"])
        expected_case_by_key[ckey] = case

    raw_lines = [ln for ln in raw_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    require(
        len(raw_lines) == summary.get("total_logged_runs") == expected_manifest["total_expected_runs"],
        f"raw-runs.jsonl count {len(raw_lines)} != total_logged_runs {summary.get('total_logged_runs')} "
        f"or planned {expected_manifest['total_expected_runs']}",
    )
    rows: list[dict[str, Any]] = [json.loads(ln) for ln in raw_lines]
    seqs = [r.get("seq") for r in rows]
    require(seqs == list(range(1, len(rows) + 1)), "raw-runs.jsonl sequence numbers non-contiguous")

    compiler_path_recorded = ci.get("compiler_path") if isinstance(ci.get("compiler_path"), str) else None
    observed_counts: Counter[tuple[str, str]] = Counter()
    verified_stdout_by_key: dict[tuple[str, str], bytes] = {}
    verified_stderr_by_key: dict[tuple[str, str], bytes] = {}
    parity_cores: dict[str, dict[str, dict[str, Any]]] = {}
    parity_traces: dict[str, dict[str, list[dict[str, Any]]]] = {}

    for row in rows:
        seq = row.get("seq")
        tag = row.get("tag", "")
        route = row.get("route", "")
        ckey = (tag, route)
        require(
            ckey in expected_case_by_key,
            f"unexpected unplanned raw-runs entry seq={seq} tag={tag!r} route={route!r}",
        )
        case = expected_case_by_key[ckey]
        require(
            row.get("group") == case["group"],
            f"group mismatch at seq={seq} ({tag}, {route}): got {row.get('group')!r}, expected {case['group']!r}",
        )

        # Verify exact canonicalized command & stdin digest against plan (closes cross-entry/same-error/cmd/flag bypasses!)
        cmd = row.get("cmd")
        actual_ccmd = canonicalize_r3_cmd(cmd, route=route, compiler_path=compiler_path_recorded, eff_sys=eff_sys)
        require(
            actual_ccmd == case["canonical_cmd"],
            f"canonical_cmd mismatch at seq={seq} ({tag}, {route}): got {actual_ccmd!r}, expected {case['canonical_cmd']!r}",
        )
        require("stdin_sha256" in row, f"missing stdin_sha256 field at seq={seq} ({tag}, {route})")
        require("stdout_blob" in row and "stderr_blob" in row, f"missing blob metadata fields at seq={seq} ({tag}, {route})")
        require(
            row.get("stdin_sha256") == case["expected_stdin_sha256"],
            f"stdin_sha256 mismatch at seq={seq} ({tag}, {route}): got {row.get('stdin_sha256')!r}, expected {case['expected_stdin_sha256']!r}",
        )

        exp_exit = int(case["expected_exit"])
        require(
            row.get("exit") == exp_exit,
            f"unexpected exit={row.get('exit')} (expected {exp_exit}) on seq={seq} tag={tag} route={route}",
        )

        # Always verify FULL stdout & stderr bytes (inline or blob-offloaded) — NEVER skip on *_truncated!
        raw_out = _load_verified_stream(row, "stdout", evidence_dir)
        raw_err = _load_verified_stream(row, "stderr", evidence_dir)

        # Strictly enforce --resource-trace & resource conservation from the plan (never trusting forged cmd/truncated flags)
        expect_trace = bool(case["expect_resource_trace"])
        if expect_trace:
            require(
                "--resource-trace" in cmd,
                f"missing required --resource-trace flag at seq={seq} ({tag}, {route})",
            )
            err_text = raw_err.decode("utf-8")
            verify_resource_conservation(
                err_text,
                expect_events=True,
                expect_abort=(exp_exit == 4),
            )
            if route in ("interp", "O0", "O2") and not tag.startswith("T12_run:"):
                parity_traces.setdefault(tag, {})[route] = strip_trace_identity_fields(extract_resource_events(err_text))
        else:
            require(
                "--resource-trace" not in cmd,
                f"unexpected --resource-trace flag at seq={seq} ({tag}, {route})",
            )
            if route in ("interp", "O0", "O2"):
                require(
                    raw_err == b"",
                    f"unexpected non-empty stderr on non-traced run at seq={seq} ({tag}, {route}): {raw_err!r}",
                )

        # Parse & verify JSON stdout (ok, symbol, and 3-route parity) on EVERY --json run
        if "--json" in cmd:
            parsed_out = json.loads(raw_out.decode("utf-8"))
            require(
                parsed_out.get("ok") is (exp_exit == 0),
                f"JSON ok mismatch at seq={seq} ({tag}, {route}): ok={parsed_out.get('ok')!r}, expected {exp_exit == 0}",
            )
            exp_sym = case["expected_symbol"]
            require(
                parsed_out.get("symbol") == exp_sym,
                f"JSON symbol mismatch at seq={seq} ({tag}, {route}): got {parsed_out.get('symbol')!r}, expected {exp_sym!r}",
            )
            if route in ("interp", "O0", "O2") and not tag.startswith("T12_run:"):
                parity_cores.setdefault(tag, {})[route] = {
                    "ok": parsed_out.get("ok"),
                    "symbol": parsed_out.get("symbol"),
                    "type": parsed_out.get("type"),
                    "value": parsed_out.get("value"),
                    "code": parsed_out.get("code"),
                    "steps": parsed_out.get("steps"),
                }
        elif tag == "T8_emit_c_literal_dedup":
            lit_decls = re.findall(r"static const word literal\d+\[256\]=", raw_out.decode("utf-8"))
            require(
                len(lit_decls) == 16,
                f"T8_emit_c_literal_dedup expected 16 text literals in full blob, found {len(lit_decls)}",
            )

        observed_counts[ckey] += 1
        verified_stdout_by_key[ckey] = raw_out
        verified_stderr_by_key[ckey] = raw_err

    # Exact multiset comparison catches ANY duplicate substitution or missing case!
    if observed_counts != expected_counts:
        missing = dict(expected_counts - observed_counts)
        extra = dict(observed_counts - expected_counts)
        raise VerificationError(
            f"raw-runs.jsonl multiset mismatch against predictions.json: missing={missing}, duplicate_or_extra={extra}"
        )

    # Verify 3-route semantic AND resource-trace parity on ALL parity tags
    for tag, by_rt in parity_cores.items():
        require(set(by_rt.keys()) == {"interp", "O0", "O2"}, f"incomplete 3-route coverage on {tag}: {sorted(by_rt.keys())}")
        require(
            by_rt["interp"] == by_rt["O0"] == by_rt["O2"],
            f"3-route parity tamper on {tag}: {by_rt}",
        )
    for tag, by_rt in parity_traces.items():
        require(set(by_rt.keys()) == {"interp", "O0", "O2"}, f"incomplete 3-route trace coverage on {tag}: {sorted(by_rt.keys())}")
        require(
            by_rt["interp"] == by_rt["O0"] == by_rt["O2"],
            f"3-route resource-trace parity tamper on {tag}",
        )

    # Semantic payload verification directly from verified full stdout (catches tag-preserving output spoofing!)
    for s in T10C_DECIMAL_CASES:
        exp = oracle_parse_pepola_decimal(s)
        for route in ("interp", "O0", "O2"):
            payload = json.loads(verified_stdout_by_key[(f"T10c_dec:{s}", route)].decode("utf-8"))
            pf = parse_pepola_value(payload["value"])[1][0][1]
            got_st = decode_enum(pf[0], "dec_status")
            require(got_st == exp["status"], f"raw payload mismatch on T10c_dec:{s} [{route}]: status {got_st} != {exp['status']}")
            if exp["status"] == "ok":
                require(
                    pf[1] == exp["raw_neg"]
                    and pf[2] == exp["raw_bits"]
                    and pf[3] == exp["norm_bits"]
                    and pf[5] == exp["printed"],
                    f"raw payload spoof/mismatch on T10c_dec:{s} [{route}]: got={pf} exp={exp}",
                )

    vecs = list(no.vectors(32))
    for idx, vec in enumerate(vecs):
        truth = no.magnitude(vec)
        is_ovf = truth == "trap.nonfinite"
        exp_spell = "trap.nonfinite" if is_ovf else no.canonical(truth)
        exp_bits = 0 if is_ovf else oracle_f32_bits_from_float(truth)
        for route in ("interp", "O0", "O2"):
            payload = json.loads(verified_stdout_by_key[(f"T11_exact_{idx:02d}", route)].decode("utf-8"))
            ef = parse_pepola_value(payload["value"])[1]
            if is_ovf:
                require(ef[0] is False and ef[2] == 0, f"raw payload mismatch on T11_exact_{idx:02d} [{route}]: {ef}")
            else:
                require(
                    ef[0] is True and ef[1] == exp_spell and ef[2] == exp_bits,
                    f"raw payload mismatch on T11_exact_{idx:02d} [{route}]: got={ef} exp=({exp_spell}, {exp_bits})",
                )

    for t3_tag, exp_err in T3_EXPECTED_ERRS.items():
        for route in ("interp", "O0", "O2"):
            payload = json.loads(verified_stdout_by_key[(t3_tag, route)].decode("utf-8"))
            sf = parse_pepola_value(payload["value"])[1][0][1]
            got_err = decode_enum(sf[0], "table_err")
            require(
                got_err == exp_err,
                f"raw payload mismatch on {t3_tag} [{route}]: err={got_err!r} expected {exp_err!r}",
            )

    for retry_tag, exp_val in (
        ("T8_retry_15", "15"),
        ("T8_retry_16", "16"),
        ("T8_retry_16_fresh_fn", "16"),
        ("T8_double_failure", "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))"),
        ("T8_nested_triple_failure", "err(io_failure(io_error(read_failed),some(io_error(close_failed)),1))"),
    ):
        for route in ("interp", "O0", "O2"):
            payload = json.loads(verified_stdout_by_key[(retry_tag, route)].decode("utf-8"))
            require(
                payload.get("value") == exp_val,
                f"raw payload mismatch on {retry_tag} [{route}]: value={payload.get('value')!r} expected {exp_val!r}",
            )

    # Cross-check key recorded step counts & exits in r3-evidence.json directly against raw-runs.jsonl!
    step_crosschecks = [
        ("T1_add_10_20", recs["T1_add_10_20"]["steps"]),
        ("T4_a3_separate_4bufs_add_match", recs["T4_a3_live_update_rollback_comparison"]["designs"]["separate_4bufs"]["steps"]),
        ("T4_a3_packed_1buf_helper_add_match", recs["T4_a3_live_update_rollback_comparison"]["designs"]["packed_1buf_helper"]["steps"]),
        ("T7_preserve_257", recs["T7_wide257_preservation_and_diag_ordering"]["preserved_257"]["steps"]),
        ("T8_retry_16", recs["T8_a4_using_file_retries_and_double_failure"]["retry_16_steps"]),
        ("T9d_scene_pkg", recs["T9_source_id_64bit_k_and_packages"]["scene_steps"]),
        ("T9e_65535_exact_hash", recs["T9_source_id_64bit_k_and_packages"]["size_65535_steps"]),
    ]
    for tag, recorded_steps in step_crosschecks:
        for route in ("interp", "O0", "O2"):
            parsed = json.loads(verified_stdout_by_key[(tag, route)].decode("utf-8"))
            require(
                parsed.get("steps") == recorded_steps,
                f"steps tamper detected on ({tag}, {route}): raw={parsed.get('steps')} vs summary={recorded_steps}",
            )

    # Verify summary.md on disk matches regenerated summary verbatim!
    expected_summary_md = format_summary_md(summary)
    actual_summary_md = sum_path.read_text(encoding="utf-8")
    require(actual_summary_md == expected_summary_md, "summary.md on disk does not match regenerated summary from r3-evidence.json")


validate_r3_bundle = validate_evidence_bundle


# ---------------------------------------------------------------------------
# Reproducible extended numeric sweep (765-decimal binades + 211 vectors)
# ---------------------------------------------------------------------------


def run_extended_numerics(
    *,
    compiler: Path,
    output_path: Path,
    mode: str = "verify",
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Run reproducible 255-binade (765-value) decimal + 211-vector exact rational sweep across interp/-O0/-O2."""
    import norms as norms_mod

    ident = verify_compiler_identity(compiler, mode=mode, expected_sha256=expected_sha256)
    comp = Path(ident["compiler_path"])
    require(norms_mod.magnitude is no.magnitude and norms_mod.vectors is no.vectors, "norms.py oracle mismatch")

    p_fmt = subprocess.run([str(comp), "fmt", str(R3_NUMERICS_PEP), "--check", "--json"], capture_output=True, text=True, timeout=30.0, check=False)
    require(p_fmt.returncode == 0, f"fmt --check failed on r3_numerics.pep: {p_fmt.stdout}")
    p_chk = subprocess.run([str(comp), "check", str(R3_NUMERICS_PEP), "--json"], capture_output=True, text=True, timeout=30.0, check=False)
    require(p_chk.returncode == 0, f"check failed on r3_numerics.pep: {p_chk.stdout}")

    suffix = exe_suffix()
    t_start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="pepola-r3-extnum-") as td:
        tdp = Path(td)
        bins: dict[tuple[str, str], Path] = {}
        bin_shas: dict[str, str] = {}
        for entry in ("entry_parse_print_f32", "entry_hypot3_exact"):
            for opt in ("0", "2"):
                outb = tdp / f"r3_numerics__{entry}__O{opt}{suffix}"
                pb = subprocess.run(
                    [
                        str(comp),
                        "build",
                        str(R3_NUMERICS_PEP),
                        "--entry",
                        entry,
                        "--target",
                        "host",
                        "--opt",
                        opt,
                        "--json",
                        "-o",
                        str(outb),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120.0,
                    check=False,
                )
                require(pb.returncode == 0 and outb.is_file(), f"build -O{opt} failed for {entry}: {pb.stdout} {pb.stderr}")
                bins[(entry, f"O{opt}")] = outb
                bin_shas[f"{entry}::O{opt}"] = sha256_file(outb)

        # 1. Full 255-binade sweep (765 finite binary32 values: min/mid/max per exponent 0..254)
        #    verified against Python struct + exact Decimal/Fraction + numeric_oracle, PLUS edge controls!
        binade_inputs: list[tuple[int, int, str]] = []
        for e in range(255):
            m_choices = (1, 0x400000, 0x7FFFFF) if e == 0 else (0, 0x400000, 0x7FFFFF)
            for k, m in enumerate(m_choices):
                bits = ((1 if k == 1 else 0) << 31) | (e << 23) | m
                fval = struct.unpack(">f", struct.pack(">I", bits))[0]
                s = no.canonical(fval)
                dec_exact = Fraction(Decimal(s))
                f_from_dec = no.rounded(dec_exact)
                require(
                    struct.unpack(">I", struct.pack(">f", f_from_dec))[0] == bits,
                    f"Decimal/struct oracle mismatch for e={e} m={m:#x}: {s}",
                )
                binade_inputs.append((e, bits, s))

        edge_controls = [
            "0.0",
            "-0.0",
            "7.0064923e-46",
            "7.0064924e-46",
            "-3.4028235e38",
            "3.4028236e38",
            "-3.4028236e38",
            "01.0",
        ]

        dec_file = tdp / "dec.txt"
        dec_mismatches = 0
        dec_obs = 0
        dec_max_steps = 0
        dec_digest_rows: list[str] = []
        edge_summary: list[dict[str, Any]] = []

        def run_dec_case(s: str, exp: dict[str, Any]) -> dict[str, Any]:
            nonlocal dec_mismatches, dec_obs, dec_max_steps
            dec_file.write_bytes(s.encode("ascii"))
            ref_row: tuple[Any, ...] | None = None
            steps_val = 0
            for route in ("O2", "O0", "interp"):
                cmd = (
                    [str(comp), "run", str(R3_NUMERICS_PEP), "--entry", "entry_parse_print_f32"]
                    if route == "interp"
                    else [str(bins[("entry_parse_print_f32", route)])]
                ) + ["--json", "--read-file", f"0={dec_file}", "--", "0"]
                pr = subprocess.run(cmd, capture_output=True, text=True, timeout=30.0, check=False)
                require(pr.returncode == 0, f"decimal run failed [{route}] on {s}: {pr.stdout} {pr.stderr}")
                j = json.loads(pr.stdout)
                require(j.get("ok") is True, f"decimal ok!=true [{route}] on {s}: {j}")
                pf = parse_pepola_value(j["value"])[1][0][1]
                got_st = decode_enum(pf[0], "dec_status")
                row_tup = (got_st, pf[1], pf[2], pf[3], pf[4], pf[5], j["steps"])
                dec_obs += 1
                dec_max_steps = max(dec_max_steps, int(j["steps"]))
                if ref_row is None:
                    ref_row = row_tup
                    steps_val = int(j["steps"])
                else:
                    require(row_tup == ref_row, f"decimal 3-route mismatch on {s}: {route}={row_tup} vs {ref_row}")
                ok_match = got_st == exp["status"]
                if ok_match and exp["status"] == "ok":
                    ok_match = (
                        pf[1] == exp["raw_neg"]
                        and pf[2] == exp["raw_bits"]
                        and pf[3] == exp["norm_bits"]
                        and pf[4] == exp["printed"]
                        and pf[5] == exp["printed"]
                    )
                if not ok_match:
                    dec_mismatches += 1
                    raise VerificationError(f"decimal mismatch on {s} [{route}]: got={pf} exp={exp}")
            assert ref_row is not None
            dec_digest_rows.append(f"{s}|{ref_row[0]}|{ref_row[1]}|{ref_row[2]:08x}|{ref_row[3]:08x}|{ref_row[5]}|{steps_val}")
            return {
                "input": s,
                "status": ref_row[0],
                "raw_neg": ref_row[1],
                "raw_bits_hex": f"0x{ref_row[2]:08x}",
                "norm_bits_hex": f"0x{ref_row[3]:08x}",
                "printed": ref_row[5],
                "steps": steps_val,
            }

        for _, bits, s in binade_inputs:
            exp = {
                "status": "ok",
                "raw_neg": bool(bits >> 31),
                "raw_bits": bits,
                "norm_bits": bits,
                "printed": s,
            }
            run_dec_case(s, exp)

        for s in edge_controls:
            edge_summary.append(run_dec_case(s, oracle_parse_pepola_decimal(s)))

        # 2. Full 211-vector exact rational hypot3_exact sweep via norms.py / numeric_oracle.py
        vecs = list(norms_mod.vectors(195))
        require(len(vecs) == 211, f"expected 211 vectors, got {len(vecs)}")
        vec_mismatches = 0
        vec_obs = 0
        vec_finite = 0
        vec_overflow = 0
        vec_max_steps = 0
        vec_digest_rows: list[str] = []

        for idx, vec in enumerate(vecs):
            truth = norms_mod.magnitude(vec)
            is_ovf = truth == "trap.nonfinite"
            if is_ovf:
                vec_overflow += 1
                exp_spell = "trap.nonfinite"
                exp_bits = 0
            else:
                vec_finite += 1
                exp_spell = norms_mod.canonical(truth)
                exp_bits = oracle_f32_bits_from_float(truth)
            ref_v: tuple[Any, ...] | None = None
            for route in ("O2", "O0", "interp"):
                cmd = (
                    [str(comp), "run", str(R3_NUMERICS_PEP), "--entry", "entry_hypot3_exact"]
                    if route == "interp"
                    else [str(bins[("entry_hypot3_exact", route)])]
                ) + ["--json", "--", *vec]
                pr = subprocess.run(cmd, capture_output=True, text=True, timeout=30.0, check=False)
                require(pr.returncode == 0, f"vector run failed [{route}] on {idx} {vec}: {pr.stdout} {pr.stderr}")
                j = json.loads(pr.stdout)
                require(j.get("ok") is True, f"vector ok!=true [{route}] on {idx} {vec}: {j}")
                ef = parse_pepola_value(j["value"])[1]
                v_tup = (ef[0], ef[1], ef[2], j["steps"])
                vec_obs += 1
                vec_max_steps = max(vec_max_steps, int(j["steps"]))
                if ref_v is None:
                    ref_v = v_tup
                else:
                    require(v_tup == ref_v, f"vector 3-route mismatch on {idx} {vec}: {route}={v_tup} vs {ref_v}")
                ok_v = (ef[0] is False and ef[2] == 0) if is_ovf else (ef[0] is True and ef[1] == exp_spell and ef[2] == exp_bits)
                if not ok_v:
                    vec_mismatches += 1
                    raise VerificationError(f"vector mismatch on {idx} {vec} [{route}]: got={ef} exp=({not is_ovf}, {exp_spell}, {exp_bits})")
            assert ref_v is not None
            vec_digest_rows.append(f"{idx}|{','.join(vec)}|{ref_v[0]}|{ref_v[1]}|{ref_v[2]:08x}|{ref_v[3]}")

    elapsed_s = round(time.monotonic() - t_start, 2)
    report = {
        "schema": "pepola-r3-extended-numerics-v1",
        "mode": mode,
        "verdict": "pass",
        "elapsed_seconds": elapsed_s,
        "platform": platform.platform(),
        "host_system": platform.system(),
        "machine": platform.machine(),
        "compiler_identity": ident,
        "r3_numerics_sha256": sha256_file(R3_NUMERICS_PEP),
        "r3_harness_sha256": sha256_file(Path(__file__).resolve()),
        "norms_py_sha256": sha256_file(VERIFICATION_DIR / "norms.py"),
        "binary_sha256s": bin_shas,
        "decimals": {
            "binades_covered": 255,
            "binade_cases": len(binade_inputs),
            "edge_control_cases": len(edge_controls),
            "routes": ["interp", "O0", "O2"],
            "observations": dec_obs,
            "mismatches": dec_mismatches,
            "max_steps": dec_max_steps,
            "results_sha256": sha256_bytes("\n".join(dec_digest_rows).encode("utf-8")),
            "edge_controls": edge_summary,
        },
        "vectors": {
            "total_vectors": len(vecs),
            "halfway_vectors": 16,
            "stratified_random_vectors": 195,
            "finite_count": vec_finite,
            "overflow_count": vec_overflow,
            "routes": ["interp", "O0", "O2"],
            "observations": vec_obs,
            "mismatches": vec_mismatches,
            "max_steps": vec_max_steps,
            "results_sha256": sha256_bytes("\n".join(vec_digest_rows).encode("utf-8")),
        },
        "total_observations": dec_obs + vec_obs,
        "total_mismatches": dec_mismatches + vec_mismatches,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage 0 R3 verification harness")
    ap.add_argument("--mode", choices=("verify", "dev"), default="verify")
    ap.add_argument("--compiler", type=Path, default=None, help="Path to frozen Phase 5 reference compiler B")
    ap.add_argument("--expected-compiler-sha256", type=str, default=None, help="Optional explicit expected SHA-256 for unpinned hosts")
    ap.add_argument("--evidence-dir", type=Path, default=None, help="Fresh directory for R3 evidence")
    ap.add_argument("--allow-empty-existing", action="store_true", help="Allow an existing empty evidence dir")
    ap.add_argument(
        "--extended-numerics",
        action="store_true",
        help="Run reproducible 255-binade (765-decimal) + 211-vector exact numeric sweep across interp/-O0/-O2",
    )
    ap.add_argument("--output", type=Path, default=None, help="Output JSON path for --extended-numerics")
    args = ap.parse_args(argv)

    if args.mode == "verify" and args.compiler is None:
        print("ERROR: --compiler is required in --mode verify", file=sys.stderr)
        return 2
    compiler = args.compiler or DEFAULT_FROZEN_B

    if args.extended_numerics:
        out_path = args.output
        if out_path is None:
            if args.evidence_dir is not None:
                out_path = args.evidence_dir / "extended-numerics.json"
            else:
                print("ERROR: --output or --evidence-dir is required with --extended-numerics", file=sys.stderr)
                return 2
        rep = run_extended_numerics(
            compiler=compiler,
            output_path=out_path,
            mode=args.mode,
            expected_sha256=args.expected_compiler_sha256,
        )
        print(
            json.dumps(
                {
                    "ok": rep["total_mismatches"] == 0,
                    "verdict": rep["verdict"],
                    "binade_cases": rep["decimals"]["binade_cases"],
                    "edge_control_cases": rep["decimals"]["edge_control_cases"],
                    "vector_cases": rep["vectors"]["total_vectors"],
                    "total_observations": rep["total_observations"],
                    "total_mismatches": rep["total_mismatches"],
                    "elapsed_seconds": rep["elapsed_seconds"],
                    "output": str(out_path.resolve()),
                },
                indent=2,
            )
        )
        return 0

    if args.evidence_dir is None:
        print("ERROR: --evidence-dir is required unless --extended-numerics is used", file=sys.stderr)
        return 2

    runner = R3Runner(
        compiler=compiler,
        evidence_dir=args.evidence_dir,
        mode=args.mode,
        expected_sha256=args.expected_compiler_sha256,
        allow_existing_dir=args.allow_empty_existing,
    )
    summary = runner.run_all()
    print(
        json.dumps(
            {
                "ok": True,
                "verdict": summary["verdict"],
                "cases": len(summary["records"]),
                "entries_compiled": len(summary["build_matrix"]),
                "total_logged_runs": summary["total_logged_runs"],
                "evidence_dir": str(args.evidence_dir.resolve()),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
