#!/usr/bin/env python3
"""Unit, trust, anti-tampering, and end-to-end regression tests for Stage 0 R3."""

from __future__ import annotations

import copy
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

VERIFICATION_DIR = Path(__file__).resolve().parent
if str(VERIFICATION_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFICATION_DIR))

import numeric_oracle as no
import r3_harness as r3
from r4_budget import compiler_pin


def _resolve_live_compiler() -> Path | None:
    """Resolve frozen B compiler from env vars or local pepola-out (None on clean CI checkouts)."""
    for env_name in ("PEPOLA_R3_COMPILER", "PEPOLA_R2_COMPILER"):
        val = os.environ.get(env_name)
        if val is not None:
            p = Path(val)
            if not p.is_file():
                raise FileNotFoundError(f"{env_name} points to a missing compiler")
            return p
    if os.environ.get("PEPOLA_R3_NO_DEFAULT_B") == "1":
        return None
    if r3.DEFAULT_FROZEN_B.is_file():
        return r3.DEFAULT_FROZEN_B
    return None


def _require_verified_b_or_skip(case: unittest.TestCase) -> Path:
    comp = _resolve_live_compiler()
    if comp is None:
        case.skipTest("frozen B not present (clean checkout / no PEPOLA_R3_COMPILER or PEPOLA_R2_COMPILER)")
    # Check the host-specific R1 kit before even the direct subprocess tests.
    r3.verify_compiler_identity(comp, mode="verify", expected_sha256=compiler_pin())
    return comp


class R3OracleUnitTests(unittest.TestCase):
    def test_fnv1a_matches_previous_and_package_prefixes(self) -> None:
        prev = (r3.ROOT / "examples" / "previous.pep").read_bytes()
        self.assertEqual(r3.oracle_source_id_k(prev), "k-67-b2b8715aa90b39ec")
        # Whitespace edit produces distinct ID
        self.assertNotEqual(r3.oracle_source_id_k(prev + b" "), "k-67-b2b8715aa90b39ec")

        u0 = b"module a\nfn main()->u32!{}=1\n"
        u1 = b"module b\nfn f()->u32!{}=2\n"
        len_ab, h_ab, id_ab = r3.oracle_source_id_pkg([u0, u1])
        len_ba, h_ba, id_ba = r3.oracle_source_id_pkg([u1, u0])
        self.assertEqual(len_ab, len(u0) + 4 + len(u1) + 4)
        self.assertEqual(len_ab, len_ba)
        self.assertNotEqual(h_ab, h_ba)
        self.assertNotEqual(id_ab, id_ba)

    def test_decimal_oracle_signed_zero_subnormal_and_overflow(self) -> None:
        z_neg = r3.oracle_parse_pepola_decimal("-0.0")
        self.assertEqual(z_neg["status"], "ok")
        self.assertTrue(z_neg["raw_neg"])
        self.assertEqual(z_neg["raw_bits"], 0x80000000)
        self.assertEqual(z_neg["norm_bits"], 0)
        self.assertEqual(z_neg["printed"], "0.0")

        self.assertEqual(r3.oracle_parse_pepola_decimal("7.0064923e-46")["norm_bits"], 0)
        self.assertEqual(r3.oracle_parse_pepola_decimal("7.0064924e-46")["norm_bits"], 1)
        self.assertEqual(r3.oracle_parse_pepola_decimal("3.4028235e38")["norm_bits"], 0x7F7FFFFF)
        self.assertEqual(r3.oracle_parse_pepola_decimal("3.4028236e38")["status"], "nonfinite")
        self.assertEqual(r3.oracle_parse_pepola_decimal("01.0")["status"], "syntax_err")

    def test_value_parser_and_slice16_padding_guard(self) -> None:
        zeros = ",".join("u8(0)" for _ in range(13))
        good = f"byte_slice16(3,list(u8(97),u8(100),u8(100),{zeros}))"
        self.assertEqual(r3.decode_slice16(r3.parse_pepola_value(good)), b"add")

        bad = f"byte_slice16(2,list(u8(97),u8(100),u8(100),{zeros}))"
        with self.assertRaises(r3.VerificationError):
            r3.decode_slice16(r3.parse_pepola_value(bad))

        self.assertEqual(r3.parse_pepola_value('ok("k-67-b2b8715aa90b39ec")'), ("ok", ["k-67-b2b8715aa90b39ec"]))

    def test_resource_conservation_rejects_leaks_double_free_and_quota(self) -> None:
        ok_trace = "\n".join(
            [
                json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                json.dumps({"event": "buf_alloc", "id": 2, "bytes": 32, "live_bytes": 32, "peak_bytes": 32}),
                json.dumps({"event": "buf_free", "id": 2, "bytes": 32, "live_bytes": 0, "peak_bytes": 32}),
                json.dumps({"event": "file_close", "id": 1}),
            ]
        )
        info = r3.verify_resource_conservation(ok_trace, max_bytes=32)
        self.assertEqual(info["peak_bytes"], 32)
        self.assertEqual(info["end_live_bytes"], 0)

        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(ok_trace, max_bytes=16)

        # Leaked buffer
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(json.dumps({"event": "buf_alloc", "id": 1, "bytes": 8}))

        # Double free
        dbl = "\n".join(
            [
                json.dumps({"event": "buf_alloc", "id": 1, "bytes": 8}),
                json.dumps({"event": "buf_free", "id": 1, "bytes": 8}),
                json.dumps({"event": "buf_free", "id": 1, "bytes": 8}),
            ]
        )
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(dbl)

        # Managed close after abort_halt forbidden
        bad_abort = "\n".join(
            [
                json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                json.dumps({"event": "abort_halt"}),
                json.dumps({"event": "file_close", "id": 1}),
            ]
        )
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(bad_abort, expect_abort=True)

        # Supervisor reclaim after abort_halt balances live_bytes cleanly to 0
        ok_abort = "\n".join(
            [
                json.dumps({"event": "buf_alloc", "id": 2, "bytes": 65535, "live_bytes": 65535, "peak_bytes": 65535}),
                json.dumps({"event": "abort_halt", "identities": [2]}),
                json.dumps({"event": "supervisor_reclaim", "kind": "buf", "id": 2, "bytes": 65535}),
            ]
        )
        ab_info = r3.verify_resource_conservation(ok_abort, expect_abort=True)
        self.assertEqual(ab_info["peak_bytes"], 65535)
        self.assertEqual(ab_info["end_live_bytes"], 0)

    def test_resource_conservation_strict_event_sequences(self) -> None:
        # Valid lifecycle with file_read, file_read_fail, and file_cancel on active handles
        valid_seq = [
            {"v": 1, "event": "file_open", "id": 1, "slot": 0},
            {"v": 1, "event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16},
            {"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 0},
            {"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 16},
            {"v": 1, "event": "file_read_fail", "id": 1, "error": "read_failed"},
            {"v": 1, "event": "file_read_fail", "id": 1, "buf_id": 2, "error": "read_failed"},
            {"v": 1, "event": "file_cancel", "id": 1},
            {"v": 1, "event": "buf_free", "id": 2, "bytes": 16, "live_bytes": 0, "peak_bytes": 16},
            {"v": 1, "event": "file_close", "id": 1},
        ]
        info = r3.verify_resource_conservation(valid_seq)
        self.assertEqual(info["file_reads"], 2)
        self.assertEqual(info["file_read_fails"], 2)
        self.assertEqual(info["file_cancels"], 1)

        # Codex orphan file_read (both as list[dict] and as NDJSON str) MUST be rejected!
        orphan = [{"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 1}]
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(orphan)
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(json.dumps(orphan[0]))

        # Active file but inactive/unknown buf_id
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(
                [
                    {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                    {"v": 1, "event": "file_read", "id": 1, "buf_id": 99, "bytes": 1},
                    {"v": 1, "event": "file_close", "id": 1},
                ]
            )

        # Out-of-cap file_read (bytes > buf cap) and negative bytes
        for bad_n in (17, -1):
            with self.assertRaises(r3.VerificationError):
                r3.verify_resource_conservation(
                    [
                        {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                        {"v": 1, "event": "buf_alloc", "id": 2, "bytes": 16},
                        {"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": bad_n},
                        {"v": 1, "event": "buf_free", "id": 2, "bytes": 16},
                        {"v": 1, "event": "file_close", "id": 1},
                    ]
                )

        # Isolated file_read_fail & file_read_fail with inactive buf_id
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation([{"v": 1, "event": "file_read_fail", "id": 1, "error": "read_failed"}])
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(
                [
                    {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                    {"v": 1, "event": "file_read_fail", "id": 1, "buf_id": 2, "error": "read_failed"},
                    {"v": 1, "event": "file_close", "id": 1},
                ]
            )

        # Isolated file_cancel & file_cancel after close
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation([{"v": 1, "event": "file_cancel", "id": 1}])
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(
                [
                    {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                    {"v": 1, "event": "file_close", "id": 1},
                    {"v": 1, "event": "file_cancel", "id": 1},
                ]
            )

        # file_read after abort_halt
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation(
                [
                    {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                    {"v": 1, "event": "buf_alloc", "id": 2, "bytes": 8},
                    {"v": 1, "event": "abort_halt", "identities": [1, 2]},
                    {"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 1},
                    {"v": 1, "event": "supervisor_reclaim", "kind": "file", "id": 1},
                    {"v": 1, "event": "supervisor_reclaim", "kind": "buf", "id": 2, "bytes": 8},
                ],
                expect_abort=True,
            )

        # Unknown event name rejected
        with self.assertRaises(r3.VerificationError):
            r3.verify_resource_conservation([{"v": 1, "event": "unknown_op", "id": 1}])


class R3HarnessTrustTests(unittest.TestCase):
    def test_verify_mode_cli_requires_explicit_compiler(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r3-cli-") as td:
            ev = Path(td) / "fresh"
            proc = subprocess.run(
                [sys.executable, "-B", str(VERIFICATION_DIR / "r3_harness.py"), "--mode", "verify", "--evidence-dir", str(ev)],
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--compiler is required", proc.stderr)

    def test_verify_mode_rejects_wrong_same_version_compiler_before_exec(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r3-fakeb-") as td:
            marker = Path(td) / "was_executed.flag"
            if os.name == "nt":
                fake = Path(td) / "fake_pepola.cmd"
                fake.write_text(
                    f"@echo off\r\necho ran > \"{marker}\"\r\necho pepola 0.2.3 (K + modules)\r\n",
                    encoding="utf-8",
                )
            else:
                fake = Path(td) / "fake_pepola"
                fake.write_text(
                    f"#!/bin/sh\ntouch '{marker}'\necho 'pepola 0.2.3 (K + modules)'\n",
                    encoding="utf-8",
                )
                fake.chmod(fake.stat().st_mode | stat.S_IXUSR)

            host_pin = r3.expected_b_sha256_for_host()
            exp_arg = None if host_pin is not None else "a" * 64
            with self.assertRaises(r3.VerificationError) as ctx:
                r3.verify_compiler_identity(fake, mode="verify", expected_sha256=exp_arg)
            self.assertIn("rejected before execution", str(ctx.exception))
            self.assertFalse(marker.exists(), "wrong compiler must NEVER be executed before digest check!")

            # On pinned hosts, overriding the pin with a fake expected_sha256 MUST also fail before exec
            if host_pin is not None:
                fake_sha = r3.sha256_file(fake)
                with self.assertRaises(r3.VerificationError) as ctx2:
                    r3.verify_compiler_identity(fake, mode="verify", expected_sha256=fake_sha)
                self.assertIn("forbids overriding pinned host B", str(ctx2.exception))
                self.assertFalse(marker.exists())

    def test_platform_normalization_prevents_macos_darwin_bypass(self) -> None:
        self.assertEqual(r3._normalize_system_name("Darwin"), "Darwin")
        self.assertEqual(r3._normalize_system_name("macOS-15.4-arm64-arm-64bit"), "Darwin")
        self.assertEqual(r3._normalize_system_name("macOS"), "Darwin")
        self.assertEqual(r3._normalize_system_name("Linux-6.8.0-x86_64"), "Linux")
        self.assertEqual(r3._normalize_system_name("Windows-2025-AMD64"), "Windows")
        self.assertEqual(r3._normalize_machine_name("AMD64"), "x86_64")
        self.assertEqual(r3._normalize_machine_name("amd64"), "x86_64")
        self.assertEqual(r3._normalize_machine_name("x86_64"), "x86_64")
        self.assertEqual(r3._normalize_machine_name("aarch64"), "arm64")
        self.assertEqual(r3._normalize_machine_name("arm64"), "arm64")

    def test_expected_r3_plan_is_complete_and_unique(self) -> None:
        manifest = r3.build_predictions_manifest()
        plan = manifest["cases"]
        self.assertEqual(manifest["schema"], "pepola-r3-predictions-v2")
        self.assertEqual(manifest["total_expected_runs"], len(plan))
        keys = [(c["tag"], c["route"]) for c in plan]
        self.assertEqual(len(keys), len(set(keys)), "expected_r3_plan must have unique (tag, route) keys")
        groups = {c["group"] for c in plan}
        self.assertEqual(groups, {"build", *r3.EXPECTED_TEST_IDS})
        by_key = {(c["tag"], c["route"]): c for c in plan}
        for c in plan:
            self.assertIsInstance(c["canonical_cmd"], list)
            self.assertGreater(len(c["canonical_cmd"]), 0)
            self.assertIsInstance(c["expect_resource_trace"], bool)
            self.assertTrue(c["expected_symbol"] is None or isinstance(c["expected_symbol"], str))
            self.assertTrue(c["expected_stdin_sha256"] is None or r3._is_hex64(c["expected_stdin_sha256"]))
        for tag in r3.T3_EXPECTED_ERRS:
            for rt in ("interp", "O0", "O2"):
                self.assertIn((tag, rt), by_key)
        self.assertIn(("T10c_dec:0.0", "interp"), by_key)
        self.assertIn(("T10c_dec:-0.0", "interp"), by_key)
        # Distinct canonical_cmd across previously-bypassable pairs
        for rt in ("interp", "O0", "O2"):
            self.assertNotEqual(by_key[("T8_retry_15", rt)]["canonical_cmd"], by_key[("T8_retry_16", rt)]["canonical_cmd"])
            self.assertNotEqual(by_key[("T8_retry_15", rt)]["expected_symbol"], by_key[("T8_retry_16", rt)]["expected_symbol"])
            self.assertNotEqual(by_key[("T3i_partial_35B", rt)]["canonical_cmd"], by_key[("T3k_trailer_37B", rt)]["canonical_cmd"])
            self.assertNotEqual(by_key[("T10c_dec:-0.0", rt)]["canonical_cmd"], by_key[("T10c_dec:0.0", rt)]["canonical_cmd"])
        self.assertNotEqual(
            by_key[("T10c_b:-0.0", "compiler")]["expected_stdin_sha256"],
            by_key[("T10c_b:0.0", "compiler")]["expected_stdin_sha256"],
        )

    def _materialize_cmd(
        self,
        canonical_cmd: list[str],
        *,
        ev: Path,
        compiler_path: str,
        bin_ext: str,
        sep: str,
    ) -> list[str]:
        tmp_dir = f"C:{sep}Temp{sep}r3-scratch" if sep == "\\" else "/tmp/r3-scratch"
        repo_dir = f"C:{sep}repo{sep}pepola" if sep == "\\" else str(r3.ROOT)
        bins_dir = f"C:{sep}ev{sep}bins" if sep == "\\" else str(ev / "bins")

        def subst_token(tok: str) -> str:
            if tok == "<COMPILER>":
                return compiler_path
            if tok.startswith("<BIN:") and tok.endswith(">"):
                inner = tok[5:-1]
                mod_entry, opt = inner.rsplit(":", 1)
                mod, entry = mod_entry.split("::", 1)
                return f"{bins_dir}{sep}{mod}__{entry}__{opt}{bin_ext}"
            if tok.startswith("<REPO>/"):
                rel = tok[len("<REPO>/"):].replace("/", sep)
                return f"{repo_dir}{sep}{rel}"
            if tok.startswith("<TMP>/"):
                base = tok[len("<TMP>/"):]
                if base.startswith("mut_") and base.endswith(("_O0", "_O2")):
                    base = f"{base}{bin_ext}"
                return f"{tmp_dir}{sep}{base}"
            if "=" in tok:
                left, right = tok.split("=", 1)
                if right.startswith(("<REPO>/", "<TMP>/")):
                    return f"{left}={subst_token(right)}"
            return tok

        return [subst_token(t) for t in canonical_cmd]

    def _synthetic_outputs_for_case(
        self,
        case: dict[str, Any],
        step_map: dict[str, int],
        vecs: list[tuple[str, str, str]],
    ) -> tuple[bytes, bytes]:
        """Generate schema-valid synthetic stdout/stderr bytes for one planned R3 case."""
        tag = case["tag"]
        exp_exit = int(case["expected_exit"])
        exp_sym = case["expected_symbol"]
        expect_trace = bool(case["expect_resource_trace"])
        steps = step_map.get(tag, 42)

        if expect_trace:
            if exp_exit == 4:
                events = [
                    {"v": 1, "event": "buf_alloc", "id": 1, "bytes": 65535, "live_bytes": 65535, "peak_bytes": 65535},
                    {"v": 1, "event": "abort_halt", "identities": [1]},
                    {"v": 1, "event": "supervisor_reclaim", "kind": "buf", "id": 1, "bytes": 65535},
                ]
            else:
                events = [
                    {"v": 1, "event": "file_open", "id": 1, "slot": 0},
                    {"v": 1, "event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16},
                    {"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 4},
                    {"v": 1, "event": "buf_free", "id": 2, "bytes": 16, "live_bytes": 0, "peak_bytes": 16},
                    {"v": 1, "event": "file_close", "id": 1},
                ]
            stderr_b = ("\n".join(json.dumps(e, separators=(",", ":")) for e in events) + "\n").encode("utf-8")
        else:
            stderr_b = b""

        if tag == "T8_emit_c_literal_dedup":
            lits = "".join(f"static const word literal{i}[256]={{0}};\n" for i in range(16))
            pad = "/* synthetic C padding */\n" * 800
            return (lits + pad).encode("utf-8"), stderr_b

        if tag in r3.T3_EXPECTED_ERRS:
            err_v = r3.T3_EXPECTED_ERRS[tag]
            val = (
                f"ok(stack_demo_out(table_err({err_v}),0,0,0,row_id(0,0),0,0,1,0,0,0,0,"
                "row_status(out_of_bounds),row_status(out_of_bounds),0,row_status(out_of_bounds)))"
            )
            out = {"ok": True, "symbol": exp_sym, "type": "result", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        if tag in ("T8_retry_15", "T8_retry_16", "T8_retry_16_fresh_fn"):
            val = "15" if tag == "T8_retry_15" else "16"
            out = {"ok": True, "symbol": exp_sym, "type": "u32", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        if tag == "T8_double_failure":
            val = "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))"
            out = {"ok": True, "symbol": exp_sym, "type": "result", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        if tag == "T8_nested_triple_failure":
            val = "err(io_failure(io_error(read_failed),some(io_error(close_failed)),1))"
            out = {"ok": True, "symbol": exp_sym, "type": "result", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        if tag.startswith("T10c_dec:"):
            s = tag.split(":", 1)[1]
            exp = r3.oracle_parse_pepola_decimal(s)
            if exp["status"] == "ok":
                neg_s = "true" if exp["raw_neg"] else "false"
                val = (
                    f'ok(parse_print_out(dec_status(ok),{neg_s},{exp["raw_bits"]},{exp["norm_bits"]},'
                    f'{exp["printed"]},"{exp["printed"]}"))'
                )
            else:
                neg_s = "true" if exp.get("raw_neg") else "false"
                val = f'ok(parse_print_out(dec_status({exp["status"]}),{neg_s},0,0,0.0,""))'
            out = {"ok": True, "symbol": exp_sym, "type": "result", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        if tag.startswith("T11_exact_"):
            idx = int(tag.split("_")[-1])
            truth = no.magnitude(vecs[idx])
            if truth == "trap.nonfinite":
                val = "hypot3_out(false,0.0,0)"
            else:
                sp = no.canonical(truth)
                bits = r3.oracle_f32_bits_from_float(truth)
                val = f"hypot3_out(true,{sp},{bits})"
            out = {"ok": True, "symbol": exp_sym, "type": "hypot3_out", "value": val, "code": None, "steps": steps}
            return json.dumps(out).encode("utf-8"), stderr_b

        out: dict[str, Any] = {"ok": (exp_exit == 0), "type": "u32", "value": "0", "code": None if exp_exit == 0 else "L001", "steps": steps}
        if exp_sym is not None:
            out["symbol"] = exp_sym
        return json.dumps(out).encode("utf-8"), stderr_b

    def _build_synthetic_bundle(
        self,
        ev: Path,
        *,
        host_system: str = "Darwin",
        machine: str = "arm64",
        platform_str: str = "macOS-15.4-arm64-arm-64bit",
        compiler_sha: str | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
        is_win = r3._normalize_system_name(host_system) == "Windows"
        bin_ext = ".exe" if is_win else ""
        sep = "\\" if is_win else "/"
        compiler_path = r"C:\tools\pepola.exe" if is_win else str(r3.DEFAULT_FROZEN_B)
        eff_sha = compiler_sha or r3.PINNED_B_SHA256_BY_PLATFORM[("Darwin", "arm64")]

        bins = ev / "bins"
        blobs = ev / "blobs"
        bins.mkdir(parents=True, exist_ok=True)
        blobs.mkdir(parents=True, exist_ok=True)

        modules = {
            p.stem: {
                "path": str(p.relative_to(r3.ROOT)),
                "bytes": p.stat().st_size,
                "sha256": r3.sha256_file(p),
            }
            for p in r3.R3_MODULES
        }
        build_matrix = {}
        for mod, entries in r3.MODULE_ENTRIES.items():
            for ent in entries:
                key = f"{mod}::{ent}"
                meta = {
                    "module": mod,
                    "entry": ent,
                    "source_bytes": modules[mod]["bytes"],
                    "source_sha256": modules[mod]["sha256"],
                    "c_bytes": 200,
                }
                for opt in ("O0", "O2"):
                    fname = f"{mod}__{ent}__{opt}{bin_ext}"
                    bp = bins / fname
                    payload = f"{mod}:{ent}:{opt}".encode("utf-8")
                    bp.write_bytes(payload)
                    meta[f"{opt}_filename"] = fname
                    meta[f"{opt}_bytes"] = len(payload)
                    meta[f"{opt}_sha256"] = r3.sha256_bytes(payload)
                build_matrix[key] = meta

        step_map = {
            "T1_add_10_20": 123,
            "T4_a3_separate_4bufs_add_match": 456,
            "T4_a3_packed_1buf_helper_add_match": 789,
            "T7_preserve_257": 321,
            "T8_retry_16": 654,
            "T9d_scene_pkg": 987,
            "T9e_65535_exact_hash": 18353599,
        }
        records: dict[str, Any] = {
            tid: {"id": tid, "status": "pass", "routes": ["interp", "O0", "O2"]} for tid in r3.EXPECTED_TEST_IDS
        }
        records["T1_add_10_20"]["steps"] = 123
        records["T4_a3_live_update_rollback_comparison"]["designs"] = {
            "separate_4bufs": {"steps": 456},
            "packed_1buf_helper": {"steps": 789},
        }
        records["T7_wide257_preservation_and_diag_ordering"]["preserved_257"] = {"steps": 321}
        records["T8_a4_using_file_retries_and_double_failure"]["retry_16_steps"] = 654
        records["T9_source_id_64bit_k_and_packages"]["scene_steps"] = 987
        records["T9_source_id_64bit_k_and_packages"]["size_65535_steps"] = 18353599

        predictions = r3.build_predictions_manifest()
        vecs = list(no.vectors(32))
        raw_rows: list[dict[str, Any]] = []
        for seq, case in enumerate(predictions["cases"], 1):
            stdout_b, stderr_b = self._synthetic_outputs_for_case(case, step_map, vecs)
            cmd = self._materialize_cmd(
                case["canonical_cmd"],
                ev=ev,
                compiler_path=compiler_path,
                bin_ext=bin_ext,
                sep=sep,
            )
            out_trunc = len(stdout_b) > r3.INLINE_LIMIT
            err_trunc = len(stderr_b) > r3.INLINE_LIMIT
            out_blob: str | None = None
            err_blob: str | None = None
            if out_trunc:
                out_blob = f"blobs/seq_{seq:04d}.stdout.bin"
                (ev / out_blob).write_bytes(stdout_b)
            if err_trunc:
                err_blob = f"blobs/seq_{seq:04d}.stderr.bin"
                (ev / err_blob).write_bytes(stderr_b)
            out_head = stdout_b[: r3.INLINE_LIMIT].decode("utf-8", errors="replace")
            err_head = stderr_b[: r3.INLINE_LIMIT].decode("utf-8", errors="replace")
            raw_rows.append(
                {
                    "seq": seq,
                    "group": case["group"],
                    "tag": case["tag"],
                    "route": case["route"],
                    "cmd": cmd,
                    "stdin_sha256": case["expected_stdin_sha256"],
                    "exit": case["expected_exit"],
                    "duration_ms": 1.0,
                    "stdout_bytes": len(stdout_b),
                    "stderr_bytes": len(stderr_b),
                    "stdout_truncated": out_trunc,
                    "stderr_truncated": err_trunc,
                    "stdout_utf8_exact": (not out_trunc and out_head.encode("utf-8") == stdout_b),
                    "stderr_utf8_exact": (not err_trunc and err_head.encode("utf-8") == stderr_b),
                    "stdout_blob": out_blob,
                    "stderr_blob": err_blob,
                    "stdout_sha256": r3.sha256_bytes(stdout_b),
                    "stderr_sha256": r3.sha256_bytes(stderr_b),
                    "stdout_head": out_head,
                    "stderr_head": err_head,
                }
            )

        summary = {
            "schema": "pepola-r3-evidence-v2",
            "mode": "verify",
            "platform": platform_str,
            "host_system": host_system,
            "machine": machine,
            "compiler_sha256": eff_sha,
            "r3_harness_sha256": r3.sha256_file(VERIFICATION_DIR / "r3_harness.py"),
            "predictions_file": "predictions.json",
            "compiler_identity": {
                "mode": "verify",
                "compiler_path": compiler_path,
                "compiler_sha256": eff_sha,
                "pinned_sha256": eff_sha,
                "pinned_commit": r3.PINNED_B_COMMIT,
                "version": r3.PINNED_B_VERSION,
                "platform": {"system": host_system, "machine": machine},
                "verified_b": True,
            },
            "modules": modules,
            "build_matrix": build_matrix,
            "total_logged_runs": len(raw_rows),
            "records": records,
            "verdict": "pass",
        }

        (ev / "predictions.json").write_text(json.dumps(predictions, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (ev / "r3-evidence.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (ev / "raw-runs.jsonl").write_text(
            "\n".join(json.dumps(r, separators=(",", ":")) for r in raw_rows) + "\n",
            encoding="utf-8",
        )
        (ev / "summary.md").write_text(r3.format_summary_md(summary), encoding="utf-8")
        (ev / "WORK-LOG.md").write_text("# log\n", encoding="utf-8")
        return summary, raw_rows, predictions

    def test_validate_evidence_bundle_catches_all_tampers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r3-val-") as td:
            ev = Path(td) / "ev"
            summary, raw_rows, predictions = self._build_synthetic_bundle(ev)

            def restore() -> None:
                (ev / "predictions.json").write_text(json.dumps(predictions, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                (ev / "r3-evidence.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                (ev / "raw-runs.jsonl").write_text(
                    "\n".join(json.dumps(r, separators=(",", ":")) for r in raw_rows) + "\n",
                    encoding="utf-8",
                )
                (ev / "summary.md").write_text(r3.format_summary_md(summary), encoding="utf-8")
                bp = ev / "bins" / "r3_tables__entry_add_demo__O0"
                bp.write_bytes(b"r3_tables:entry_add_demo:O0")

            # Clean bundle passes
            r3.validate_evidence_bundle(ev)

            # Tamper (a): altered T1_add_10_20.steps in r3-evidence.json (even with updated summary.md)
            bad_a = copy.deepcopy(summary)
            bad_a["records"]["T1_add_10_20"]["steps"] = 999999
            (ev / "r3-evidence.json").write_text(json.dumps(bad_a), encoding="utf-8")
            (ev / "summary.md").write_text(r3.format_summary_md(bad_a), encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx_a:
                r3.validate_evidence_bundle(ev)
            self.assertIn("steps tamper", str(ctx_a.exception))
            restore()

            # Tamper (b): same-length overwrite of a compiled binary on disk
            bp = ev / "bins" / "r3_tables__entry_add_demo__O0"
            orig_bytes = bp.read_bytes()
            altered = b"X" + orig_bytes[1:]
            self.assertEqual(len(altered), len(orig_bytes))
            bp.write_bytes(altered)
            with self.assertRaises(r3.VerificationError) as ctx_b:
                r3.validate_evidence_bundle(ev)
            self.assertIn("binary SHA-256 tamper", str(ctx_b.exception))
            restore()

            # Tamper (c): matching wrong compiler SHA-256s on macOS report (platform="macOS-...", host_system="macOS")
            bad_c = copy.deepcopy(summary)
            bad_c["platform"] = "macOS-15.4-arm64-arm-64bit"
            bad_c["host_system"] = "macOS"
            bad_c["compiler_identity"]["platform"]["system"] = "macOS"
            bad_c["compiler_sha256"] = "0" * 64
            bad_c["compiler_identity"]["compiler_sha256"] = "0" * 64
            bad_c["compiler_identity"]["pinned_sha256"] = "0" * 64
            bad_c["compiler_identity"]["verified_b"] = True
            (ev / "r3-evidence.json").write_text(json.dumps(bad_c), encoding="utf-8")
            (ev / "summary.md").write_text(r3.format_summary_md(bad_c), encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx_c:
                r3.validate_evidence_bundle(ev)
            self.assertIn("compiler_sha256 mismatch", str(ctx_c.exception))
            restore()

            # Tamper (d): wrong exit=99 on a raw row
            bad_rows = copy.deepcopy(raw_rows)
            idx_pos = [i for i, r in enumerate(bad_rows) if r["tag"] == "T10c_dec:0.0" and r["route"] == "interp"][0]
            bad_rows[idx_pos]["exit"] = 99
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_rows) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_d:
                r3.validate_evidence_bundle(ev)
            self.assertIn("unexpected exit=99", str(ctx_d.exception))
            restore()

            # Tamper (e): overwritten summary.md
            (ev / "summary.md").write_text("# forged summary\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx_e:
                r3.validate_evidence_bundle(ev)
            self.assertIn("summary.md on disk does not match", str(ctx_e.exception))
            restore()

            # Tamper (f): altered stdout_head violating stdout_sha256
            bad_rows_f = copy.deepcopy(raw_rows)
            bad_rows_f[0]["stdout_head"] = '{"ok":true,"steps":999}'
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_rows_f) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_f:
                r3.validate_evidence_bundle(ev)
            self.assertIn("stdout_sha256 tamper", str(ctx_f.exception))
            restore()

            # Tamper (g): missing route
            bad_g = copy.deepcopy(summary)
            bad_g["records"]["T1_add_10_20"]["routes"] = ["interp", "O0"]
            (ev / "r3-evidence.json").write_text(json.dumps(bad_g), encoding="utf-8")
            (ev / "summary.md").write_text(r3.format_summary_md(bad_g), encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                r3.validate_evidence_bundle(ev)
            restore()

            # Tamper (h): missing test record
            bad_h = copy.deepcopy(summary)
            del bad_h["records"]["T12_planted_negative_controls"]
            (ev / "r3-evidence.json").write_text(json.dumps(bad_h), encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                r3.validate_evidence_bundle(ev)
            restore()

            # Tamper (i): deleted raw row
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in raw_rows[:-1]) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError):
                r3.validate_evidence_bundle(ev)
            restore()

            # Tamper (j): Issue B Codex attack — replace T10c_dec:-0.0 with duplicate of T10c_dec:0.0
            # while keeping total line count and contiguous seq numbers!
            bad_dup = copy.deepcopy(raw_rows)
            idx_pos = [i for i, r in enumerate(bad_dup) if r["tag"] == "T10c_dec:0.0" and r["route"] == "interp"][0]
            idx_neg = [i for i, r in enumerate(bad_dup) if r["tag"] == "T10c_dec:-0.0" and r["route"] == "interp"][0]
            bad_dup[idx_neg] = dict(bad_dup[idx_pos], seq=bad_dup[idx_neg]["seq"])
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_dup) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_j:
                r3.validate_evidence_bundle(ev)
            self.assertIn("multiset mismatch", str(ctx_j.exception))
            self.assertIn("T10c_dec:-0.0", str(ctx_j.exception))
            restore()

            # Tamper (k): tag-preserving output spoof (keep tag="T10c_dec:-0.0" but copy 0.0 payload)
            bad_spoof = copy.deepcopy(raw_rows)
            for rt in ("interp", "O0", "O2"):
                i_p = [i for i, r in enumerate(bad_spoof) if r["tag"] == "T10c_dec:0.0" and r["route"] == rt][0]
                i_n = [i for i, r in enumerate(bad_spoof) if r["tag"] == "T10c_dec:-0.0" and r["route"] == rt][0]
                bad_spoof[i_n]["stdout_head"] = bad_spoof[i_p]["stdout_head"]
                bad_spoof[i_n]["stdout_bytes"] = bad_spoof[i_p]["stdout_bytes"]
                bad_spoof[i_n]["stdout_sha256"] = bad_spoof[i_p]["stdout_sha256"]
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_spoof) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_k:
                r3.validate_evidence_bundle(ev)
            self.assertIn("T10c_dec:-0.0", str(ctx_k.exception))
            restore()

            # Tamper (l): altered r3_harness_sha256
            bad_l = copy.deepcopy(summary)
            bad_l["r3_harness_sha256"] = "0" * 64
            (ev / "r3-evidence.json").write_text(json.dumps(bad_l), encoding="utf-8")
            (ev / "summary.md").write_text(r3.format_summary_md(bad_l), encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx_l:
                r3.validate_evidence_bundle(ev)
            self.assertIn("r3_harness_sha256 mismatch", str(ctx_l.exception))
            restore()

            # Tamper (m): altered predictions.json (deleting a planned case)
            bad_pred = copy.deepcopy(predictions)
            bad_pred["cases"].pop()
            (ev / "predictions.json").write_text(json.dumps(bad_pred), encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx_m:
                r3.validate_evidence_bundle(ev)
            self.assertIn("predictions.json", str(ctx_m.exception))
            restore()

            # Tamper (n): orphan file_read event injected into a --resource-trace raw row
            bad_res = copy.deepcopy(raw_rows)
            orphan_err = json.dumps({"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 1})
            bad_res[idx_pos]["stderr_head"] = orphan_err
            bad_res[idx_pos]["stderr_bytes"] = len(orphan_err.encode("utf-8"))
            bad_res[idx_pos]["stderr_sha256"] = r3.sha256_bytes(orphan_err.encode("utf-8"))
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_res) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_n:
                r3.validate_evidence_bundle(ev)
            self.assertIn("file_read for inactive/unknown file", str(ctx_n.exception))
            restore()

            # Tamper (o) — R3-BYPASS-1: tag-forged cross-entry swap (replace T8_retry_15 with T8_retry_16 across all 3 routes)
            bad_b1 = copy.deepcopy(raw_rows)
            for rt in ("interp", "O0", "O2"):
                i15 = [i for i, r in enumerate(bad_b1) if r["tag"] == "T8_retry_15" and r["route"] == rt][0]
                i16 = [i for i, r in enumerate(bad_b1) if r["tag"] == "T8_retry_16" and r["route"] == rt][0]
                bad_b1[i15] = dict(bad_b1[i16], seq=bad_b1[i15]["seq"], tag="T8_retry_15")
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b1) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b1:
                r3.validate_evidence_bundle(ev)
            self.assertIn("canonical_cmd mismatch", str(ctx_b1.exception))
            restore()

            # Tamper (o2) — R3-BYPASS-1 symbol check even if cmd is kept matching
            bad_b1s = copy.deepcopy(raw_rows)
            for rt in ("interp", "O0", "O2"):
                i15 = [i for i, r in enumerate(bad_b1s) if r["tag"] == "T8_retry_15" and r["route"] == rt][0]
                i16 = [i for i, r in enumerate(bad_b1s) if r["tag"] == "T8_retry_16" and r["route"] == rt][0]
                bad_b1s[i15]["stdout_head"] = bad_b1s[i16]["stdout_head"]
                bad_b1s[i15]["stdout_bytes"] = bad_b1s[i16]["stdout_bytes"]
                bad_b1s[i15]["stdout_sha256"] = bad_b1s[i16]["stdout_sha256"]
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b1s) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b1s:
                r3.validate_evidence_bundle(ev)
            self.assertIn("JSON symbol mismatch", str(ctx_b1s.exception))
            restore()

            # Tamper (p) — R3-BYPASS-2: tag-forged same-error swap (replace T3i_partial_35B with T3k_trailer_37B across all 3 routes)
            bad_b2 = copy.deepcopy(raw_rows)
            for rt in ("interp", "O0", "O2"):
                i35 = [i for i, r in enumerate(bad_b2) if r["tag"] == "T3i_partial_35B" and r["route"] == rt][0]
                i37 = [i for i, r in enumerate(bad_b2) if r["tag"] == "T3k_trailer_37B" and r["route"] == rt][0]
                bad_b2[i35] = dict(bad_b2[i37], seq=bad_b2[i35]["seq"], tag="T3i_partial_35B")
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b2) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b2:
                r3.validate_evidence_bundle(ev)
            self.assertIn("canonical_cmd mismatch", str(ctx_b2.exception))
            restore()

            # Tamper (q) — R3-BYPASS-3: arbitrary cmd tamper (replace T10c_dec:-0.0 cmd with T10c_dec:0.0 cmd, keeping stdout)
            bad_b3 = copy.deepcopy(raw_rows)
            i_pos = [i for i, r in enumerate(bad_b3) if r["tag"] == "T10c_dec:0.0" and r["route"] == "interp"][0]
            i_neg = [i for i, r in enumerate(bad_b3) if r["tag"] == "T10c_dec:-0.0" and r["route"] == "interp"][0]
            bad_b3[i_neg]["cmd"] = list(bad_b3[i_pos]["cmd"])
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b3) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b3:
                r3.validate_evidence_bundle(ev)
            self.assertIn("canonical_cmd mismatch", str(ctx_b3.exception))
            restore()

            # Tamper (r1) — R3-BYPASS-4a: strip --resource-trace from cmd and inject orphan file_read into stderr_head
            bad_b4a = copy.deepcopy(raw_rows)
            bad_b4a[idx_pos]["cmd"] = [tok for tok in bad_b4a[idx_pos]["cmd"] if tok != "--resource-trace"]
            bad_b4a[idx_pos]["stderr_head"] = orphan_err
            bad_b4a[idx_pos]["stderr_bytes"] = len(orphan_err.encode("utf-8"))
            bad_b4a[idx_pos]["stderr_sha256"] = r3.sha256_bytes(orphan_err.encode("utf-8"))
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4a) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b4a:
                r3.validate_evidence_bundle(ev)
            self.assertIn("canonical_cmd mismatch", str(ctx_b4a.exception))
            restore()

            # Tamper (r2) — R3-BYPASS-4b: flip stderr_truncated=True & inject orphan file_read into stderr_head
            bad_b4b = copy.deepcopy(raw_rows)
            bad_b4b[idx_pos]["stderr_truncated"] = True
            bad_b4b[idx_pos]["stderr_head"] = orphan_err
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4b) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b4b:
                r3.validate_evidence_bundle(ev)
            self.assertIn("stderr_truncated tamper", str(ctx_b4b.exception))
            restore()

            # Tamper (r3) — R3-BYPASS-4c: flip stdout_truncated=True on T8_retry_15 & inject {"ok":false,"code":"TAMPERED"}
            bad_b4c = copy.deepcopy(raw_rows)
            i15_int = [i for i, r in enumerate(bad_b4c) if r["tag"] == "T8_retry_15" and r["route"] == "interp"][0]
            bad_b4c[i15_int]["stdout_truncated"] = True
            bad_b4c[i15_int]["stdout_head"] = '{"ok":false,"code":"TAMPERED"}'
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4c) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b4c:
                r3.validate_evidence_bundle(ev)
            self.assertIn("stdout_truncated tamper", str(ctx_b4c.exception))
            restore()

            # Tamper (r4) — R3-BYPASS-4c padded-blob variant (>16KB blob with {"ok":false,"code":"TAMPERED"})
            bad_b4d = copy.deepcopy(raw_rows)
            padded_bad = ('{"ok":false,"symbol":"entry_retry_15","code":"TAMPERED"}' + " " * (r3.INLINE_LIMIT + 100)).encode("utf-8")
            fake_blob_rel = f"blobs/seq_{bad_b4d[i15_int]['seq']:04d}.stdout.bin"
            (ev / fake_blob_rel).write_bytes(padded_bad)
            bad_b4d[i15_int]["stdout_bytes"] = len(padded_bad)
            bad_b4d[i15_int]["stdout_truncated"] = True
            bad_b4d[i15_int]["stdout_utf8_exact"] = False
            bad_b4d[i15_int]["stdout_blob"] = fake_blob_rel
            bad_b4d[i15_int]["stdout_sha256"] = r3.sha256_bytes(padded_bad)
            bad_b4d[i15_int]["stdout_head"] = padded_bad[: r3.INLINE_LIMIT].decode("utf-8")
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4d) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_b4d:
                r3.validate_evidence_bundle(ev)
            self.assertIn("JSON ok mismatch", str(ctx_b4d.exception))
            (ev / fake_blob_rel).unlink()
            restore()

            # Tamper (s): swap stdin-based compiler checks T10c_b:-0.0 with T10c_b:0.0 (forging tag)
            bad_stdin = copy.deepcopy(raw_rows)
            ib_pos = [i for i, r in enumerate(bad_stdin) if r["tag"] == "T10c_b:0.0" and r["route"] == "compiler"][0]
            ib_neg = [i for i, r in enumerate(bad_stdin) if r["tag"] == "T10c_b:-0.0" and r["route"] == "compiler"][0]
            bad_stdin[ib_neg] = dict(bad_stdin[ib_pos], seq=bad_stdin[ib_neg]["seq"], tag="T10c_b:-0.0")
            (ev / "raw-runs.jsonl").write_text(
                "\n".join(json.dumps(r, separators=(",", ":")) for r in bad_stdin) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(r3.VerificationError) as ctx_st:
                r3.validate_evidence_bundle(ev)
            self.assertIn("stdin_sha256 mismatch", str(ctx_st.exception))
            restore()

            # Tamper (t): pinned Darwin arm64 bundle cannot override pinned SHA via expected_compiler_sha256
            with self.assertRaises(r3.VerificationError) as ctx_pin:
                r3.validate_evidence_bundle(ev, expected_compiler_sha256="b" * 64)
            self.assertIn("forbids overriding pinned platform", str(ctx_pin.exception))

            # Clean restore passes again
            r3.validate_evidence_bundle(ev)

    def test_unpinned_windows_amd64_verify_with_explicit_sha_and_spoof_rejection(self) -> None:
        win_sha = "b" * 64
        with tempfile.TemporaryDirectory(prefix="pepola-r3-win-") as td:
            ev = Path(td) / "ev_win"
            self._build_synthetic_bundle(
                ev,
                host_system="Windows",
                machine="AMD64",
                platform_str="Windows-2025-AMD64",
                compiler_sha=win_sha,
            )
            # 1. Explicit matching expected_compiler_sha256 -> ACCEPTED cleanly (AMD64 normalized to x86_64)
            r3.validate_evidence_bundle(ev, require_verified_b=True, expected_compiler_sha256=win_sha)
            # 2. Explicit uppercase hex also normalized -> ACCEPTED
            r3.validate_evidence_bundle(ev, require_verified_b=True, expected_compiler_sha256=win_sha.upper())
            # 3. Missing expected_compiler_sha256 (unpinned platform spoof attempt) -> REJECTED!
            with self.assertRaises(r3.VerificationError) as ctx_no_sha:
                r3.validate_evidence_bundle(ev, require_verified_b=True)
            self.assertIn("unpinned platform ('Windows', 'x86_64')", str(ctx_no_sha.exception))
            # 4. Wrong expected_compiler_sha256 -> REJECTED!
            with self.assertRaises(r3.VerificationError) as ctx_bad_sha:
                r3.validate_evidence_bundle(ev, require_verified_b=True, expected_compiler_sha256="c" * 64)
            self.assertIn("compiler_sha256 mismatch", str(ctx_bad_sha.exception))


class R3LiveFrozenBTests(unittest.TestCase):
    def test_all_three_modules_pass_fmt_and_check_under_frozen_b(self) -> None:
        comp = _require_verified_b_or_skip(self)
        for pep in r3.R3_MODULES:
            p_fmt = subprocess.run([str(comp), "fmt", str(pep), "--check", "--json"], capture_output=True, text=True, timeout=30.0)
            self.assertEqual(p_fmt.returncode, 0, f"fmt --check failed on {pep}: {p_fmt.stdout}")
            p_chk = subprocess.run([str(comp), "check", str(pep), "--json"], capture_output=True, text=True, timeout=30.0)
            self.assertEqual(p_chk.returncode, 0, f"check failed on {pep}: {p_chk.stdout}")

    def test_refuses_reused_nonempty_evidence_dir(self) -> None:
        comp = _require_verified_b_or_skip(self)
        with tempfile.TemporaryDirectory(prefix="pepola-r3-reuse-") as td:
            existing = Path(td) / "used"
            existing.mkdir()
            (existing / "prior.txt").write_text("old", encoding="utf-8")
            with self.assertRaises(r3.VerificationError) as ctx:
                r3.R3Runner(compiler=comp, evidence_dir=existing, mode="verify", expected_sha256=compiler_pin())
            self.assertIn("already exists", str(ctx.exception))

    def test_issue_a_stack_cases_and_recovery_across_all_three_routes(self) -> None:
        comp = _require_verified_b_or_skip(self)
        pack = lambda ops: b"".join(struct.pack("<III", op, a, b) for op, a, b in ops)
        valid36 = pack([(2, 0, 3), (1, 4, 6), (3, 0, 0)])
        nested_unfin = pack([(2, 0, 3), (2, 1, 2), (1, 4, 6), (3, 0, 0)])
        valid_plus_unclosed = valid36 + pack([(2, 10, 12), (1, 14, 16)])
        valid_reset_valid = valid36 + pack([(4, 0, 0)]) + valid36
        unclosed_plus_reset = pack([(2, 0, 3), (1, 4, 6), (4, 0, 0)]) + valid36
        unknown_op = pack([(9, 0, 0)])

        cases = [
            # (name, raw_bytes, exp_err, exp_nodes, exp_root, exp_walk, exp_stale, exp_fresh)
            ("valid_36B", valid36, "ok", 2, ("row_id", [1, 1]), 2, "ok", "ok"),
            ("partial_35B", valid36[:-1], "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("unclosed_24B", valid36[:-12], "unclosed_call", 1, ("row_id", [0, 0]), 0, "ok", "ok"),
            ("trailer_37B", valid36 + b"X", "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("excess_close_48B", valid36 + valid36[-12:], "stack_underflow", 2, ("row_id", [1, 1]), 2, "ok", "ok"),
            ("nested_unfinished_48B", nested_unfin, "unclosed_call", 2, ("row_id", [0, 0]), 0, "ok", "ok"),
            ("partial_1B", valid36[:1], "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("partial_5B", valid36[:5], "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("partial_11B", valid36[:11], "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("partial_13B", valid36[:13], "truncated_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            ("valid_plus_unclosed_60B", valid_plus_unclosed, "unclosed_call", 3, ("row_id", [1, 1]), 2, "ok", "ok"),
            ("valid_reset_valid_84B", valid_reset_valid, "ok", 2, ("row_id", [1, 2]), 2, "stale", "ok"),
            ("unclosed_plus_reset_72B", unclosed_plus_reset, "unclosed_call", 1, ("row_id", [0, 0]), 0, "ok", "ok"),
            ("unknown_op_12B", unknown_op, "bad_op", 0, ("row_id", [0, 0]), 0, "out_of_bounds", "out_of_bounds"),
            # Recovery run immediately following all failed requests
            ("recovery_valid_36B", valid36, "ok", 2, ("row_id", [1, 1]), 2, "ok", "ok"),
        ]

        suffix = r3.exe_suffix()
        with tempfile.TemporaryDirectory(prefix="pepola-r3-issuea-") as td:
            tdp = Path(td)
            bins = {}
            for opt in ("0", "2"):
                outb = tdp / f"stack_O{opt}{suffix}"
                pb = subprocess.run(
                    [str(comp), "build", str(r3.R3_TABLES_PEP), "--entry", "entry_expr_stack_demo", "--target", "host", "--opt", opt, "--json", "-o", str(outb)],
                    capture_output=True, text=True, timeout=120.0, check=False,
                )
                self.assertEqual(pb.returncode, 0, pb.stdout + pb.stderr)
                bins[f"O{opt}"] = outb

            for name, raw, exp_err, exp_nodes, exp_root, exp_walk, exp_stale, exp_fresh in cases:
                fp = tdp / f"{name}.bin"
                fp.write_bytes(raw)
                ref = None
                for route in ("interp", "O0", "O2"):
                    cmd = (
                        [str(comp), "run", str(r3.R3_TABLES_PEP), "--entry", "entry_expr_stack_demo"]
                        if route == "interp"
                        else [str(bins[route])]
                    ) + ["--json", "--resource-trace", "--read-file", f"0={fp}", "--", "0", "8", "8", "4", "8"]
                    pr = subprocess.run(cmd, capture_output=True, text=True, timeout=60.0, check=False)
                    self.assertEqual(pr.returncode, 0, f"{name}[{route}]: {pr.stdout} {pr.stderr}")
                    j = json.loads(pr.stdout)
                    self.assertTrue(j["ok"], f"{name}[{route}]: {j}")
                    rinfo = r3.verify_resource_conservation(pr.stderr, expect_events=True)
                    self.assertEqual(rinfo["end_live_bytes"], 0)
                    f = r3.parse_pepola_value(j["value"])[1][0][1]
                    obs = (
                        r3.decode_enum(f[0], "table_err"),
                        f[1],
                        f[4],
                        f[6],
                        r3.decode_enum(f[12], "row_status"),
                        r3.decode_enum(f[13], "row_status"),
                        j["steps"],
                    )
                    if ref is None:
                        ref = obs
                    else:
                        self.assertEqual(obs, ref, f"3-route mismatch on {name}: {route}={obs} vs {ref}")
                    self.assertEqual(obs[:6], (exp_err, exp_nodes, exp_root, exp_walk, exp_stale, exp_fresh), f"mismatch on {name}[{route}]: {obs}")

    def test_issue_a_planted_mutants_caught(self) -> None:
        comp = _require_verified_b_or_skip(self)
        orig = r3.R3_TABLES_PEP.read_text(encoding="utf-8")
        pack = lambda ops: b"".join(struct.pack("<III", op, a, b) for op, a, b in ops)
        valid36 = pack([(2, 0, 3), (1, 4, 6), (3, 0, 0)])

        with tempfile.TemporaryDirectory(prefix="pepola-r3-muta-") as td:
            tdp = Path(td)
            # Mutant A1: remove rem(raw_len, 12) == 0 guard -> 35B & 37B no longer return truncated_op!
            m1_src = orig.replace("let(aligned,eq(rem(raw_len,12),0),", "let(aligned,true,", 1)
            self.assertNotEqual(m1_src, orig)
            m1_pep = tdp / "mut_align.pep"
            m1_pep.write_text(m1_src, encoding="utf-8")
            f37 = tdp / "trailer37.bin"
            f37.write_bytes(valid36 + b"X")
            p1 = subprocess.run(
                [str(comp), "run", str(m1_pep), "--entry", "entry_expr_stack_demo", "--json", "--read-file", f"0={f37}", "--", "0", "8", "8", "4", "8"],
                capture_output=True, text=True, timeout=60.0, check=False,
            )
            self.assertEqual(p1.returncode, 0, p1.stdout)
            err1 = r3.decode_enum(r3.parse_pepola_value(json.loads(p1.stdout)["value"])[1][0][1][0], "table_err")
            self.assertNotEqual(err1, "truncated_op", "alignment mutant should fail to reject 37B trailer")

            # Mutant A2: remove post-fold stack_depth != 0 guard -> 24B unclosed no longer returns unclosed_call!
            m2_src = orig.replace("lt(0,field(cur_raw,stack_depth))", "false", 1)
            self.assertNotEqual(m2_src, orig)
            m2_pep = tdp / "mut_unclosed.pep"
            m2_pep.write_text(m2_src, encoding="utf-8")
            f24 = tdp / "unclosed24.bin"
            f24.write_bytes(valid36[:-12])
            p2 = subprocess.run(
                [str(comp), "run", str(m2_pep), "--entry", "entry_expr_stack_demo", "--json", "--read-file", f"0={f24}", "--", "0", "8", "8", "4", "8"],
                capture_output=True, text=True, timeout=60.0, check=False,
            )
            self.assertEqual(p2.returncode, 0, p2.stdout)
            err2 = r3.decode_enum(r3.parse_pepola_value(json.loads(p2.stdout)["value"])[1][0][1][0], "table_err")
            self.assertNotEqual(err2, "unclosed_call", "unclosed mutant should fail to reject 24B unclosed")

    def test_saved_attempt3_bundle_and_negative_controls_if_present(self) -> None:
        configured = os.environ.get("PEPOLA_R3_EVIDENCE")
        default = r3.ROOT / "pepola-out" / "0-Compiler" / "r3-attempt-3" / "matrix-v2"
        ev_src = Path(configured) if configured is not None else default
        if configured is None and not (ev_src / "r3-evidence.json").is_file():
            self.skipTest("no R3 evidence bundle configured or saved locally")
        pin = compiler_pin() if configured is not None else None

        def validate(path: Path) -> None:
            r3.validate_evidence_bundle(path, expected_compiler_sha256=pin)

        with tempfile.TemporaryDirectory(prefix="pepola-r3-a3neg-") as td:
            ev = Path(td) / "matrix-v2"
            shutil.copytree(ev_src, ev)
            raw_path = ev / "raw-runs.jsonl"
            ev_path = ev / "r3-evidence.json"
            sum_path = ev / "summary.md"
            orig_raw = raw_path.read_text(encoding="utf-8")
            orig_ev = ev_path.read_text(encoding="utf-8")
            orig_sum = sum_path.read_text(encoding="utf-8")

            def restore() -> None:
                raw_path.write_text(orig_raw, encoding="utf-8")
                ev_path.write_text(orig_ev, encoding="utf-8")
                sum_path.write_text(orig_sum, encoding="utf-8")

            # 1. Untouched real R3 bundle passes
            validate(ev)

            rows = [json.loads(ln) for ln in orig_raw.splitlines() if ln.strip()]
            idx_pos = [i for i, r in enumerate(rows) if r["tag"] == "T10c_dec:0.0" and r["route"] == "interp"][0]
            idx_neg = [i for i, r in enumerate(rows) if r["tag"] == "T10c_dec:-0.0" and r["route"] == "interp"][0]

            # 2. Replacing T10c_dec:-0.0 with duplicate of T10c_dec:0.0 -> REJECTED!
            bad_dup = copy.deepcopy(rows)
            bad_dup[idx_neg] = dict(bad_dup[idx_pos], seq=bad_dup[idx_neg]["seq"])
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_dup) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 3. R3-BYPASS-1: tag-forged cross-entry swap (T8_retry_15 <- T8_retry_16 across all 3 routes) -> REJECTED!
            bad_b1 = copy.deepcopy(rows)
            for rt in ("interp", "O0", "O2"):
                i15 = [i for i, r in enumerate(bad_b1) if r["tag"] == "T8_retry_15" and r["route"] == rt][0]
                i16 = [i for i, r in enumerate(bad_b1) if r["tag"] == "T8_retry_16" and r["route"] == rt][0]
                bad_b1[i15] = dict(bad_b1[i16], seq=bad_b1[i15]["seq"], tag="T8_retry_15")
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b1) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 4. R3-BYPASS-2: tag-forged same-error swap (T3i_partial_35B <- T3k_trailer_37B across all 3 routes) -> REJECTED!
            bad_b2 = copy.deepcopy(rows)
            for rt in ("interp", "O0", "O2"):
                i35 = [i for i, r in enumerate(bad_b2) if r["tag"] == "T3i_partial_35B" and r["route"] == rt][0]
                i37 = [i for i, r in enumerate(bad_b2) if r["tag"] == "T3k_trailer_37B" and r["route"] == rt][0]
                bad_b2[i35] = dict(bad_b2[i37], seq=bad_b2[i35]["seq"], tag="T3i_partial_35B")
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b2) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 5. R3-BYPASS-3: replace T10c_dec:-0.0 cmd with T10c_dec:0.0 cmd (keeping stdout) -> REJECTED!
            bad_b3 = copy.deepcopy(rows)
            bad_b3[idx_neg]["cmd"] = list(bad_b3[idx_pos]["cmd"])
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b3) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 6. R3-BYPASS-4: strip --resource-trace / flip stderr_truncated & stdout_truncated -> REJECTED!
            orphan_err = json.dumps({"v": 1, "event": "file_read", "id": 1, "buf_id": 2, "bytes": 1})
            bad_b4a = copy.deepcopy(rows)
            bad_b4a[idx_pos]["cmd"] = [t for t in bad_b4a[idx_pos]["cmd"] if t != "--resource-trace"]
            bad_b4a[idx_pos]["stderr_head"] = orphan_err
            bad_b4a[idx_pos]["stderr_bytes"] = len(orphan_err.encode("utf-8"))
            bad_b4a[idx_pos]["stderr_sha256"] = r3.sha256_bytes(orphan_err.encode("utf-8"))
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4a) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            bad_b4b = copy.deepcopy(rows)
            bad_b4b[idx_pos]["stderr_truncated"] = True
            bad_b4b[idx_pos]["stderr_head"] = orphan_err
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4b) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            bad_b4c = copy.deepcopy(rows)
            i15_int = [i for i, r in enumerate(bad_b4c) if r["tag"] == "T8_retry_15" and r["route"] == "interp"][0]
            bad_b4c[i15_int]["stdout_truncated"] = True
            bad_b4c[i15_int]["stdout_head"] = '{"ok":false,"code":"TAMPERED"}'
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_b4c) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 7. Wrong exit=99 on raw row -> REJECTED!
            bad_exit = copy.deepcopy(rows)
            bad_exit[idx_pos]["exit"] = 99
            raw_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in bad_exit) + "\n", encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 8. Tampered r3_harness_sha256 -> REJECTED!
            bad_h = json.loads(orig_ev)
            bad_h["r3_harness_sha256"] = "0" * 64
            ev_path.write_text(json.dumps(bad_h, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            sum_path.write_text(r3.format_summary_md(bad_h), encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 9. Two matching wrong compiler SHA-256s on macOS report -> REJECTED!
            bad_sha = json.loads(orig_ev)
            bad_sha["platform"] = "macOS-15.4-arm64-arm-64bit"
            bad_sha["host_system"] = "macOS"
            bad_sha["compiler_identity"]["platform"]["system"] = "macOS"
            bad_sha["compiler_sha256"] = "0" * 64
            bad_sha["compiler_identity"]["compiler_sha256"] = "0" * 64
            bad_sha["compiler_identity"]["pinned_sha256"] = "0" * 64
            ev_path.write_text(json.dumps(bad_sha, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            sum_path.write_text(r3.format_summary_md(bad_sha), encoding="utf-8")
            with self.assertRaises(r3.VerificationError):
                validate(ev)
            restore()

            # 10. Restored real R3 bundle passes again!
            validate(ev)


if __name__ == "__main__":
    unittest.main()
