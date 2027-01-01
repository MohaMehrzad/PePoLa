#!/usr/bin/env python3
"""Regression & unit tests for Stage 0 R2 verification (verification/r2_*.pep + r2_reader.py)."""

from __future__ import annotations

import copy
import json
import os
import platform
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

VERIFICATION_DIR = Path(__file__).resolve().parent
if str(VERIFICATION_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFICATION_DIR))

import r2_reader as r2


def _build_complete_disk_evidence_fixture(
    ev_dir: Path,
    *,
    host_system: str | None = None,
    platform_str: str | None = None,
    machine_str: str | None = None,
    compiler_sha: str | None = None,
    use_windows_sep: bool = False,
) -> dict:
    """Create a complete, plan-aligned on-disk evidence directory for validator unit tests."""
    ev_dir.mkdir(parents=True, exist_ok=True)
    bin_dir = ev_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    sys_name = r2.normalize_host_system(host_system or platform.system())
    plat_s = platform_str or (
        "Windows-2025-10.0.26100-SP0" if sys_name == "Windows" and host_system else platform.platform()
    )
    mach_s = machine_str or ("AMD64" if sys_name == "Windows" and host_system else platform.machine())
    pin = compiler_sha or r2.expected_b_sha256_for_platform(sys_name, mach_s) or ("a" * 64)

    build_matrix = {}
    for entry in r2.R2_ENTRIES:
        b0 = bin_dir / r2.native_exe_name(f"{entry}-O0", host_system=sys_name)
        b2 = bin_dir / r2.native_exe_name(f"{entry}-O2", host_system=sys_name)
        b0.write_bytes(f"bin-O0-{entry}".encode())
        b2.write_bytes(f"bin-O2-{entry}".encode())
        build_matrix[entry] = {
            "c_bytes": 1234,
            "O0_bytes": b0.stat().st_size,
            "O0_sha256": r2.sha256_file(b0),
            "O2_bytes": b2.stat().st_size,
            "O2_sha256": r2.sha256_file(b2),
        }

    manifest = r2.build_predictions_manifest(host_system=sys_name)
    pred_path = ev_dir / "predictions.json"
    pred_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    pred_sha = r2.sha256_file(pred_path)

    ev_resolved = str(ev_dir.resolve())
    root_resolved = str(r2.ROOT)
    fake_comp = "C:\\fake\\verified\\pepola.exe" if (use_windows_sep or sys_name == "Windows") else "/fake/verified/b"
    ev_rec = ev_resolved.replace("/", "\\") if use_windows_sep else ev_resolved
    root_rec = root_resolved.replace("/", "\\") if use_windows_sep else root_resolved
    pep_rec = (
        f"{root_rec}\\verification\\r2_reader.pep"
        if use_windows_sep
        else f"{root_rec}/verification/r2_reader.pep"
    )

    def materialize_cmd(canonical_cmd: list[str]) -> list[str]:
        out: list[str] = []
        for idx, tok in enumerate(canonical_cmd):
            is_exe = (idx == 0) or (idx > 0 and canonical_cmd[idx - 1] == "-o")
            if tok == "<COMPILER>":
                out.append(fake_comp)
            elif "<EV>" in tok:
                val = tok.replace("<EV>", ev_rec)
                if is_exe and sys_name == "Windows" and not val.endswith(".exe"):
                    val += ".exe"
                if use_windows_sep:
                    val = val.replace("/", "\\")
                out.append(val)
            elif "<ROOT>" in tok:
                val = tok.replace("<ROOT>", root_rec)
                if use_windows_sep:
                    val = val.replace("/", "\\")
                out.append(val)
            else:
                out.append(tok)
        return out

    trace_64k = "\n".join(
        [
            json.dumps({"event": "buf_alloc", "id": 1, "bytes": 65536, "live_bytes": 65536, "peak_bytes": 65536}),
            json.dumps({"event": "buf_free", "id": 1, "bytes": 65536, "live_bytes": 0, "peak_bytes": 65536}),
        ]
    )

    raw_rows: list[dict] = []
    route_counts_by_tid: dict[str, dict[str, int]] = {}
    seq = 0
    for item in manifest["planned_runs"]:
        tid = item["test_id"]
        route = item["route"]
        ck = item["case_key"]
        ccmd = item["canonical_cmd"]
        exp_exit = item["expected_exit"]
        for _ in range(item["expected_count"]):
            seq += 1
            stderr_text = ""
            if tid == "T1.1_five_bytes_all_splits_file" and ck.startswith("T1.1_five_bytes_all_splits_file::split_3_2::"):
                stdout_text = json.dumps({"ok": True, "steps": 729, "value": "transport_report(status_kind(ok))"})
            elif tid == "T1.4_empty_transport":
                stdout_text = json.dumps({"ok": True, "steps": 340, "value": "transport_report(status_kind(ok))"})
            elif tid == "T5.1_lexical_encoding_size_boundaries" and "::size_65535_ok::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 12651856, "value": "source_report(status_kind(ok))"})
            elif tid == "T5.1_lexical_encoding_size_boundaries" and "::size_65535_fmtover::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 16379916, "value": "source_report(status_kind(ok))"})
            elif tid == "T5.1_lexical_encoding_size_boundaries" and "::size_65536_space::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 1705637, "value": "source_report(status_kind(limit_exceeded),byte_window(1,list(u8(32),u8(0))))"})
            elif tid == "T5.1_lexical_encoding_size_boundaries" and "::size_65536_Z::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 1705638, "value": "source_report(status_kind(limit_exceeded),byte_window(1,list(u8(90),u8(0))))"})
            elif tid == "T6.2_one_read_edit_recheck_and_stdin" and "::valid_edit::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 267794, "value": "edit_report(status_kind(ok),701,origin_kind(stdin))"})
            elif tid == "T7.2_ch3_typed_values_16mib" and "::16m_ok::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 805313008, "value": "typed_line_report(status_kind(ok),16777218)"})
                stderr_text = trace_64k
            elif tid == "T7.2_ch3_typed_values_16mib" and "::16m_over::" in ck:
                stdout_text = json.dumps({"ok": True, "steps": 805313009, "value": "typed_line_report(status_kind(limit_exceeded),16777217)"})
                stderr_text = trace_64k
            elif exp_exit == 0 and "--json" in ccmd:
                stdout_text = json.dumps({"ok": True, "steps": 100, "value": "unit"})
            elif "--json" in ccmd:
                stdout_text = json.dumps({"ok": False, "code": "L001", "steps": 200, "exit": exp_exit})
            else:
                stdout_text = ""
                if tid == "T7.6_ch7_trace_records_and_routing" and "::rt_only::" in ck:
                    stderr_text = "examples/previous.pep:1:63: L001 [eval] execution budget exhausted\n"

            out_b = stdout_text.encode("utf-8")
            err_b = stderr_text.encode("utf-8")
            row: dict = {
                "seq": seq,
                "test_id": tid,
                "case_key": ck,
                "config_key": item["config_key"],
                "route": route,
                "cmd": materialize_cmd(ccmd),
                "inputs": [],
                "exit_code": exp_exit,
                "expected_exit": exp_exit,
                "timed_out": False,
                "termination_cause": "exited",
                "elapsed_s": 0.001,
                "stdout": {"bytes": len(out_b), "sha256": r2.sha256_bytes(out_b), "text": stdout_text},
                "stderr": {"bytes": len(err_b), "sha256": r2.sha256_bytes(err_b), "text": stderr_text},
            }
            if item["stdin_bytes"] is not None:
                row["stdin"] = {"bytes": item["stdin_bytes"], "sha256": item["stdin_sha256"]}
            if item["pipe_check"] is not None:
                row["pipe_check"] = item["pipe_check"]
            if item["interactive_session"]:
                row["interactive_session"] = True
            raw_rows.append(row)

            if not route.startswith("build") and "-build-" not in route:
                tc = route_counts_by_tid.setdefault(tid, {})
                tc[route] = tc.get(route, 0) + 1

    details_by_tid: dict[str, dict] = {
        "T1.1_five_bytes_all_splits_file": {"split_3_2_steps": 729},
        "T1.4_empty_transport": {"steps": 340},
        "T5.1_lexical_encoding_size_boundaries": {
            "size_65535_vs_65536": {
                "ok_steps": 12651856,
                "fmt_over_steps": 16379916,
                "raw_over_space_steps": 1705637,
                "raw_over_Z_steps": 1705638,
            }
        },
        "T6.2_one_read_edit_recheck_and_stdin": {"pepola_valid_edit_steps": 267794},
        "T7.2_ch3_typed_values_16mib": {
            "pepola_16m_ok_steps": 805313008,
            "pepola_16m_over_steps": 805313009,
            "pepola_16m_peak_bytes": 65536,
        },
    }

    records = []
    for tid in r2.EXPECTED_TEST_IDS:
        rcounts = dict(sorted(route_counts_by_tid.get(tid, {}).items()))
        records.append(
            {
                "test_id": tid,
                "suite": tid.split(".")[0],
                "verdict": "PASS",
                "routes_executed": sorted(rcounts.keys()),
                "route_counts": rcounts,
                "details": details_by_tid.get(tid, {}),
            }
        )

    (ev_dir / "raw-runs.jsonl").write_text("\n".join(json.dumps(row) for row in raw_rows) + "\n", encoding="utf-8")
    r2_mods = [
        {"path": m.relative_to(r2.ROOT).as_posix(), "bytes": m.stat().st_size, "sha256": r2.sha256_file(m)}
        for m in r2.R2_MODULES
    ]
    return {
        "schema": "pepola-r2-evidence-v2",
        "mode": "verify",
        "host_system": sys_name,
        "platform": plat_s,
        "machine": mach_s,
        "evidence_dir": ev_rec,
        "compiler_identity": {
            "mode": "verify",
            "verified_b": True,
            "compiler_path": fake_comp,
            "compiler_sha256": pin,
            "expected_sha256": pin,
            "version": r2.PINNED_B_VERSION,
            "pinned_commit": r2.PINNED_B_COMMIT,
        },
        "compiler_path": fake_comp,
        "compiler_sha256": pin,
        "r2_harness_sha256": r2.sha256_file(Path(r2.__file__).resolve()),
        "r2_pep_path": pep_rec,
        "r2_pep_sha256": r2.sha256_file(r2.R2_PEP),
        "r2_pep_bytes": r2.R2_PEP.stat().st_size,
        "r2_modules": r2_mods,
        "build_matrix": build_matrix,
        "raw_runs_file": "raw-runs.jsonl",
        "raw_runs_count": len(raw_rows),
        "predictions_file": "predictions.json",
        "predictions_sha256": pred_sha,
        "total_records": len(records),
        "passed_records": len(records),
        "records": records,
    }


class R2OracleUnitTests(unittest.TestCase):
    def test_independent_loc_counts_bytes_and_crlf_once(self) -> None:
        src = 'module m\r\nfn main()->u32!{}=let(s,"€",bad(0))\r\n'.encode("utf-8")
        loc, breaks = r2.independent_loc_and_breaks(src, 40)
        self.assertEqual(loc, (2, 31))
        self.assertEqual(breaks, 2)

        bare_cr = 'module m\rfn main()->u32!{}=let(s,"€",bad(0))\r'.encode("utf-8")
        loc_cr, breaks_cr = r2.independent_loc_and_breaks(bare_cr, 39)
        self.assertEqual(loc_cr, (2, 31))
        self.assertEqual(breaks_cr, 2)

    def test_independent_digest2_distinguishes_tail_bytes(self) -> None:
        d1 = r2.independent_digest2(b"a" * 64 + b"a")
        d2 = r2.independent_digest2(b"a" * 64 + b"b")
        self.assertNotEqual(d1, d2)

    def test_value_parser_and_window_rejects_nonzero_padding(self) -> None:
        zeros = ",".join("u8(0)" for _ in range(62))
        good = f"byte_window(2,list(u8(65),u8(0),{zeros}))"
        self.assertEqual(r2.decode_byte_window(r2.parse_pepola_value(good)), b"A\x00")

        bad_pad = f"byte_window(1,list(u8(65),u8(1),{zeros}))"
        with self.assertRaises(r2.VerificationError):
            r2.decode_byte_window(r2.parse_pepola_value(bad_pad))

    def test_resource_conservation_catches_leaks_orphans_and_bad_sequences(self) -> None:
        ok_trace = "\n".join(
            [
                json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                json.dumps({"event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16}),
                json.dumps({"event": "file_read", "id": 1, "buf_id": 2, "bytes": 5}),
                json.dumps({"event": "buf_free", "id": 2, "bytes": 16, "live_bytes": 0, "peak_bytes": 16}),
                json.dumps({"event": "file_close", "id": 1}),
            ]
        )
        info = r2.verify_resource_conservation(ok_trace, max_bytes=16)
        self.assertEqual(info["peak_bytes"], 16)
        self.assertEqual(info["end_live_bytes"], 0)
        self.assertEqual(info["event_count"], 5)
        self.assertEqual(info["file_opens_by_slot"], {"0": 1})

        # Valid recovery + abort_halt + supervisor_reclaim traces pass
        rec_trace = "\n".join(
            [
                json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                json.dumps({"event": "file_close_uncertain", "id": 1}),
                json.dumps({"event": "recovery_transfer", "id": 1, "recovery_live": 1}),
            ]
        )
        self.assertEqual(r2.verify_resource_conservation(rec_trace)["recoveries"], [1])

        abort_trace = "\n".join(
            [
                json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                json.dumps({"event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16}),
                json.dumps({"event": "abort_halt", "identities": [1, 2]}),
                json.dumps({"event": "supervisor_reclaim", "kind": "file", "id": 1}),
                json.dumps({"event": "supervisor_reclaim", "kind": "buf", "id": 2, "bytes": 16}),
            ]
        )
        self.assertEqual(r2.verify_resource_conservation(abort_trace)["reclaims"], 2)

        # Quota overflow, empty trace, leaks
        with self.assertRaises(r2.VerificationError):
            r2.verify_resource_conservation(ok_trace, max_bytes=8)
        with self.assertRaises(r2.VerificationError):
            r2.verify_resource_conservation("")
        with self.assertRaises(r2.VerificationError):
            r2.verify_resource_conservation(json.dumps({"event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16}))
        with self.assertRaises(r2.VerificationError):
            r2.verify_resource_conservation(json.dumps({"event": "file_open", "id": 1, "slot": 0}))

        # §H3: Orphaned file_read, read-after-close, bad buf_id, bytes > buf_cap, orphaned read_fail/cancel, bad abort/reclaim
        for bad_name, bad_trace in (
            ("orphan_file_read", json.dumps({"event": "file_read", "id": 99, "buf_id": 88, "bytes": 5})),
            ("orphan_read_fail", json.dumps({"event": "file_read_fail", "id": 99, "error": "read_failed"})),
            ("orphan_cancel", json.dumps({"event": "file_cancel", "id": 99})),
            (
                "read_after_close",
                "\n".join(
                    [
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16}),
                        json.dumps({"event": "file_close", "id": 1}),
                        json.dumps({"event": "file_read", "id": 1, "buf_id": 2, "bytes": 1}),
                        json.dumps({"event": "buf_free", "id": 2, "bytes": 16, "live_bytes": 0, "peak_bytes": 16}),
                    ]
                ),
            ),
            (
                "read_into_freed_buf",
                "\n".join(
                    [
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "buf_alloc", "id": 2, "bytes": 16, "live_bytes": 16, "peak_bytes": 16}),
                        json.dumps({"event": "buf_free", "id": 2, "bytes": 16, "live_bytes": 0, "peak_bytes": 16}),
                        json.dumps({"event": "file_read", "id": 1, "buf_id": 2, "bytes": 1}),
                        json.dumps({"event": "file_close", "id": 1}),
                    ]
                ),
            ),
            (
                "read_exceeds_buf_cap",
                "\n".join(
                    [
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "buf_alloc", "id": 2, "bytes": 4, "live_bytes": 4, "peak_bytes": 4}),
                        json.dumps({"event": "file_read", "id": 1, "buf_id": 2, "bytes": 5}),
                        json.dumps({"event": "buf_free", "id": 2, "bytes": 4, "live_bytes": 0, "peak_bytes": 4}),
                        json.dumps({"event": "file_close", "id": 1}),
                    ]
                ),
            ),
            (
                "reclaim_without_abort",
                "\n".join(
                    [
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "supervisor_reclaim", "kind": "file", "id": 1}),
                    ]
                ),
            ),
            (
                "reused_id",
                "\n".join(
                    [
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "file_close", "id": 1}),
                        json.dumps({"event": "file_open", "id": 1, "slot": 0}),
                        json.dumps({"event": "file_close", "id": 1}),
                    ]
                ),
            ),
        ):
            with self.subTest(bad_name=bad_name):
                with self.assertRaises(r2.VerificationError):
                    r2.verify_resource_conservation(bad_trace)


class R2HarnessTrustTests(unittest.TestCase):
    def test_verify_mode_cli_requires_explicit_compiler(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r2-cli-") as td:
            ev = Path(td) / "fresh"
            proc = subprocess.run(
                [sys.executable, "-B", str(VERIFICATION_DIR / "r2_reader.py"), "--mode", "verify", "--evidence-dir", str(ev)],
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("--compiler is required", proc.stderr)

    def test_verify_mode_rejects_wrong_compiler_before_exec_and_forbids_pin_override(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r2-fakeb-") as td:
            sentinel = Path(td) / "was_executed"
            if os.name == "nt":
                fake = Path(td) / "fake_pepola.cmd"
                fake.write_text(
                    f"@echo off\r\necho ran > \"{sentinel}\"\r\necho pepola 0.2.3 (K + modules)\r\n",
                    encoding="utf-8",
                )
            else:
                fake = Path(td) / "fake_pepola"
                fake.write_text(
                    f"#!/bin/sh\ntouch {sentinel}\necho 'pepola 0.2.3 (K + modules)'\n",
                    encoding="utf-8",
                )
                fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            fake_sha = r2.sha256_file(fake)
            host_pin = r2.expected_b_sha256_for_host()

            if host_pin is not None:
                # 1. Pinned host: wrong same-version compiler rejected BEFORE execution (sentinel never created!)
                with self.assertRaises(r2.VerificationError) as ctx:
                    r2.verify_compiler_identity(fake, mode="verify")
                self.assertIn("rejected before execution", str(ctx.exception))
                self.assertFalse(sentinel.exists(), "untrusted compiler MUST NOT be executed before digest check!")

                # 2. Pinned host: caller-supplied expected_sha256 MUST NOT override the platform pin!
                with self.assertRaises(r2.VerificationError) as ctx2:
                    r2.verify_compiler_identity(fake, mode="verify", expected_sha256=fake_sha)
                self.assertIn("forbids overriding pinned host B", str(ctx2.exception))
                self.assertFalse(sentinel.exists(), "compiler MUST NOT be executed when pin override is attempted!")
            else:
                # 1. Unpinned host (e.g. Windows/Linux): verify mode requires explicit expected_sha256
                with self.assertRaises(r2.VerificationError) as ctx:
                    r2.verify_compiler_identity(fake, mode="verify")
                self.assertIn("requires a pinned B SHA-256", str(ctx.exception))
                self.assertFalse(sentinel.exists(), "compiler MUST NOT be executed without expected digest!")

                # 2. Unpinned host with explicit expected_sha256: mismatch rejected BEFORE execution!
                wrong_expected = "b" * 64 if fake_sha != "b" * 64 else "c" * 64
                with self.assertRaises(r2.VerificationError) as ctx2:
                    r2.verify_compiler_identity(fake, mode="verify", expected_sha256=wrong_expected)
                self.assertIn("rejected before execution", str(ctx2.exception))
                self.assertFalse(sentinel.exists(), "untrusted compiler MUST NOT be executed before digest check!")

    def test_verify_mode_rejects_reused_evidence_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r2-reuse-") as td:
            existing = Path(td) / "already_exists"
            existing.mkdir()
            with self.assertRaises(r2.VerificationError) as ctx:
                r2.R2Runner(
                    compiler=r2.default_dev_compiler(),
                    evidence_dir=existing,
                    mode="dev",
                    allow_existing_dir=False,
                )
            self.assertIn("already exists", str(ctx.exception))

    def test_validate_evidence_bundle_rejects_fabricated_altered_and_missing_evidence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pepola-r2-val-") as td:
            ev_dir = Path(td) / "bundle"
            good_summary = _build_complete_disk_evidence_fixture(ev_dir)
            exp_sha = None if r2.expected_b_sha256_for_host() is not None else good_summary["compiler_sha256"]
            r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 1. Missing test_id rejected
            s_miss = copy.deepcopy(good_summary)
            s_miss["records"].pop()
            s_miss["total_records"] -= 1
            s_miss["passed_records"] -= 1
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_miss, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 2. Duplicate test_id rejected
            s_dup = copy.deepcopy(good_summary)
            s_dup["records"].append(copy.deepcopy(s_dup["records"][0]))
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_dup, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 3. Missing interp/O0/O2 route rejected
            s_route = copy.deepcopy(good_summary)
            s_route["records"][0]["routes_executed"] = ["interp", "O2"]
            s_route["records"][0]["route_counts"].pop("O0", None)
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_route, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 4. Duplicate route in routes_executed rejected (§H2)
            s_dupr = copy.deepcopy(good_summary)
            s_dupr["records"][0]["routes_executed"].append("interp")
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_dupr, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 5. Missing host_b on T7.3 rejected (§H2)
            s_no_hb = copy.deepcopy(good_summary)
            for rec in s_no_hb["records"]:
                if rec["test_id"] == "T7.3_ch4_session_requests":
                    rec["routes_executed"].remove("host_b")
                    rec["route_counts"].pop("host_b", None)
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_no_hb, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 6. Missing native_O2 on T7.5 rejected (§H2)
            s_no_n2 = copy.deepcopy(good_summary)
            for rec in s_no_n2["records"]:
                if rec["test_id"] == "T7.5_ch6_replies_broken_pipe_route_order":
                    rec["routes_executed"].remove("native_O2")
                    rec["route_counts"].pop("native_O2", None)
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_no_n2, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 7. Missing T9 mutant route rejected (§H2)
            s_no_mut = copy.deepcopy(good_summary)
            for rec in s_no_mut["records"]:
                if rec["test_id"] == "T9.1_planted_negative_controls_and_restore":
                    rec["routes_executed"].remove("mutant-nc1-O2")
                    rec["route_counts"].pop("mutant-nc1-O2", None)
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_no_mut, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 8. Altered T7.2 16 MiB step count (805313008 -> 1) rejected against raw-runs.jsonl (§H2)!
            s_alt_16m = copy.deepcopy(good_summary)
            for rec in s_alt_16m["records"]:
                if rec["test_id"] == "T7.2_ch3_typed_values_16mib":
                    rec["details"]["pepola_16m_ok_steps"] = 1
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_alt_16m, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 9. Fabricated route_counts mismatching raw-runs.jsonl rejected (§H2)
            s_fab_rc = copy.deepcopy(good_summary)
            s_fab_rc["records"][0]["route_counts"]["interp"] = 999
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_fab_rc, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 10. Contradictory compiler_sha256 rejected (§H2)
            s_bad_sha = copy.deepcopy(good_summary)
            s_bad_sha["compiler_sha256"] = "0" * 64
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_bad_sha, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 11. Unverified dev compiler rejected when require_verified_b=True
            s_unver = copy.deepcopy(good_summary)
            s_unver["compiler_identity"]["mode"] = "dev"
            s_unver["compiler_identity"]["verified_b"] = False
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_unver, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 12. Missing binary hash or corrupted on-disk binary rejected (§H2)
            s_no_bhash = copy.deepcopy(good_summary)
            s_no_bhash["build_matrix"]["read_transport"].pop("O2_sha256")
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_no_bhash, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 13. Missing raw-runs.jsonl on disk rejected (§H2)
            raw_p = ev_dir / "raw-runs.jsonl"
            raw_backup = raw_p.read_bytes()
            raw_p.unlink()
            try:
                with self.assertRaises(r2.VerificationError):
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)
            finally:
                raw_p.write_bytes(raw_backup)

            # 14. Altered T7.2 pepola_16m_peak_bytes rejected against raw trace (§H2)
            s_alt_pk = copy.deepcopy(good_summary)
            for rec in s_alt_pk["records"]:
                if rec["test_id"] == "T7.2_ch3_typed_values_16mib":
                    rec["details"]["pepola_16m_peak_bytes"] = 99999999
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_alt_pk, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 15. Altered T1.1 split_3_2_steps and T5.1 ok_steps rejected against raw-runs.jsonl (§H2)
            s_alt_t11 = copy.deepcopy(good_summary)
            for rec in s_alt_t11["records"]:
                if rec["test_id"] == "T1.1_five_bytes_all_splits_file":
                    rec["details"]["split_3_2_steps"] = 1
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_alt_t11, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            s_alt_t51 = copy.deepcopy(good_summary)
            for rec in s_alt_t51["records"]:
                if rec["test_id"] == "T5.1_lexical_encoding_size_boundaries":
                    rec["details"]["size_65535_vs_65536"]["ok_steps"] = 1
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_alt_t51, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 16. Fake r2_modules[0].sha256 rejected against live module file (§H2)
            s_bad_mod = copy.deepcopy(good_summary)
            s_bad_mod["r2_modules"][0]["sha256"] = "0" * 64
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(s_bad_mod, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)

            # 17. Corrupted inline stdout.text (sha256 mismatch) in raw-runs.jsonl rejected (§H2)
            raw_rows_mod = [json.loads(ln) for ln in raw_backup.decode("utf-8").splitlines() if ln.strip()]
            raw_rows_mod[0]["stdout"]["text"] = '{"ok":false,"tampered":true}'
            raw_p.write_text("\n".join(json.dumps(x) for x in raw_rows_mod) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError):
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True, expected_compiler_sha256=exp_sha)
            finally:
                raw_p.write_bytes(raw_backup)

    def test_validator_rejects_duplicate_replacement_wrong_exit_pin_bypass_and_harness_tamper(self) -> None:
        """Permanent negative controls covering every Codex R2 audit finding + restore control."""
        with tempfile.TemporaryDirectory(prefix="pepola-r2-negctrl-") as td:
            # Build an explicit macOS/arm64 pinned bundle (valid on macOS, Linux, AND Windows CI!)
            ev_dir = Path(td) / "macos_bundle"
            good_summary = _build_complete_disk_evidence_fixture(
                ev_dir,
                host_system="Darwin",
                platform_str="macOS-27.2.1-arm64-arm-64bit-Mach-O",
                machine_str="arm64",
            )
            r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)

            raw_p = ev_dir / "raw-runs.jsonl"
            pred_p = ev_dir / "predictions.json"
            orig_raw_bytes = raw_p.read_bytes()
            orig_pred_bytes = pred_p.read_bytes()
            orig_rows = [json.loads(ln) for ln in orig_raw_bytes.decode("utf-8").splitlines() if ln.strip()]

            ix = [k for k, row in enumerate(orig_rows) if row["test_id"].startswith("T7.3") and row["route"] == "interp"]
            self.assertGreaterEqual(len(ix), 2, "expected >= 2 T7.3 interp rows")
            i, j = ix[0], ix[1]
            self.assertNotEqual(orig_rows[i]["cmd"], orig_rows[j]["cmd"])

            # 1. Duplicate replacement in T7.3 (replacing row j with copy of row i keeping seq & total row count) -> REJECTED!
            rs_dup = copy.deepcopy(orig_rows)
            rs_dup[j] = dict(rs_dup[i], seq=rs_dup[j]["seq"])
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_dup) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_dup:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("planned run coverage mismatch", str(ctx_dup.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 1b. Duplicate replacement even when attacker ALSO forges case_key to match row j -> REJECTED!
            rs_dup_forged = copy.deepcopy(orig_rows)
            rs_dup_forged[j] = dict(rs_dup_forged[i], seq=rs_dup_forged[j]["seq"], case_key=orig_rows[j]["case_key"])
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_dup_forged) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_forged:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("case_key mismatch", str(ctx_forged.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 2. Wrong exit_code = 99 on a passing raw-runs.jsonl row -> REJECTED!
            rs_exit99 = copy.deepcopy(orig_rows)
            rs_exit99[i]["exit_code"] = 99
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_exit99) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_e99:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("exit_code mismatch", str(ctx_e99.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 2b. Wrong exit_code = 0 on an expected-failing row (T1.5 fuel abort, expected 4) -> REJECTED!
            fail_idx = next(k for k, row in enumerate(orig_rows) if row["expected_exit"] == 4)
            rs_fail0 = copy.deepcopy(orig_rows)
            rs_fail0[fail_idx]["exit_code"] = 0
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_fail0) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_f0:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("exit_code mismatch", str(ctx_f0.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 3. macOS platform-pin bypass: BOTH compiler_sha256 & compiler_identity.compiler_sha256 set to "0"*64 -> REJECTED!
            s_zero2 = copy.deepcopy(good_summary)
            s_zero2["compiler_sha256"] = "0" * 64
            s_zero2["compiler_identity"]["compiler_sha256"] = "0" * 64
            with self.assertRaises(r2.VerificationError) as ctx_pin2:
                r2.validate_evidence_bundle(s_zero2, evidence_dir=ev_dir, require_verified_b=True)
            self.assertIn("pinned frozen B", str(ctx_pin2.exception))

            # 3b. Even setting expected_sha256 to "0"*64 as well -> STILL REJECTED!
            s_zero3 = copy.deepcopy(s_zero2)
            s_zero3["compiler_identity"]["expected_sha256"] = "0" * 64
            with self.assertRaises(r2.VerificationError) as ctx_pin3:
                r2.validate_evidence_bundle(s_zero3, evidence_dir=ev_dir, require_verified_b=True)
            self.assertIn("pinned frozen B", str(ctx_pin3.exception))

            # 3c. Spoofing host_system="Linux" while platform="macOS-..." -> REJECTED!
            s_spoof_sys = copy.deepcopy(s_zero3)
            s_spoof_sys["host_system"] = "Linux"
            with self.assertRaises(r2.VerificationError) as ctx_spoof:
                r2.validate_evidence_bundle(s_spoof_sys, evidence_dir=ev_dir, require_verified_b=True)
            self.assertIn("contradictory host_system", str(ctx_spoof.exception))

            # 4. Tampered r2_harness_sha256 -> REJECTED!
            s_hsha = copy.deepcopy(good_summary)
            s_hsha["r2_harness_sha256"] = "f" * 64
            with self.assertRaises(r2.VerificationError) as ctx_hsha:
                r2.validate_evidence_bundle(s_hsha, evidence_dir=ev_dir, require_verified_b=True)
            self.assertIn("r2_harness_sha256 mismatch", str(ctx_hsha.exception))

            # 5. Tampered predictions.json (even when predictions_sha256 is updated) -> REJECTED against authoritative in-code plan!
            bad_pred = json.loads(orig_pred_bytes.decode("utf-8"))
            bad_pred["planned_runs"][0]["expected_exit"] = 99
            pred_p.write_text(json.dumps(bad_pred, indent=2) + "\n", encoding="utf-8")
            s_bpred = copy.deepcopy(good_summary)
            s_bpred["predictions_sha256"] = r2.sha256_file(pred_p)
            try:
                with self.assertRaises(r2.VerificationError) as ctx_bpred:
                    r2.validate_evidence_bundle(s_bpred, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("authoritative in-code R2 expected plan", str(ctx_bpred.exception))
            finally:
                pred_p.write_bytes(orig_pred_bytes)

            # 5b. R2-GAP-1: Consistent Linux platform spoof with zeroed compiler SHAs REJECTED without explicit expected_compiler_sha256!
            linux_dir = Path(td) / "linux_spoof"
            linux_spoof = _build_complete_disk_evidence_fixture(
                linux_dir,
                host_system="Linux",
                platform_str="Linux-6.8.0-x86_64",
                machine_str="x86_64",
                compiler_sha="0" * 64,
            )
            with self.assertRaises(r2.VerificationError) as ctx_lin:
                r2.validate_evidence_bundle(linux_spoof, evidence_dir=linux_dir, require_verified_b=True)
            self.assertIn("requires explicit expected_compiler_sha256", str(ctx_lin.exception))

            # 5c. R2-GAP-2: Orphan file_read injected into a non-T7.2 --resource-trace row (with updated stderr hash) -> REJECTED!
            rt_idx = next(
                k for k, row in enumerate(orig_rows)
                if row["test_id"] == "T1.1_five_bytes_all_splits_file" and "--resource-trace" in row["cmd"]
            )
            rs_orphan = copy.deepcopy(orig_rows)
            orphan_txt = json.dumps({"event": "file_read", "id": 99, "buf_id": 88, "bytes": 5}) + "\n"
            orphan_b = orphan_txt.encode("utf-8")
            rs_orphan[rt_idx]["stderr"] = {"bytes": len(orphan_b), "sha256": r2.sha256_bytes(orphan_b), "text": orphan_txt}
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_orphan) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_orp:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("resource conservation failed", str(ctx_orp.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 5d. R2-GAP-3: Fabricated value/steps on a single route (interp) of a 3-route T7.3 case (with valid sha256) -> REJECTED!
            rs_fab_rt = copy.deepcopy(orig_rows)
            fab_txt = json.dumps({"ok": True, "steps": 1, "value": "COMPLETELY_FABRICATED"})
            fab_b = fab_txt.encode("utf-8")
            rs_fab_rt[i]["stdout"] = {"bytes": len(fab_b), "sha256": r2.sha256_bytes(fab_b), "text": fab_txt}
            raw_p.write_text("\n".join(json.dumps(x) for x in rs_fab_rt) + "\n", encoding="utf-8")
            try:
                with self.assertRaises(r2.VerificationError) as ctx_par:
                    r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)
                self.assertIn("3-route JSON parity mismatch", str(ctx_par.exception))
            finally:
                raw_p.write_bytes(orig_raw_bytes)

            # 6. Cross-platform Windows bundle (1843 rows, .exe binaries, Windows backslashes):
            #    rejected without explicit expected_compiler_sha256, ACCEPTED when explicit SHA is supplied!
            win_dir = Path(td) / "win_bundle"
            win_summary = _build_complete_disk_evidence_fixture(
                win_dir,
                host_system="Windows",
                platform_str="Windows-2025-10.0.26100-SP0",
                machine_str="AMD64",
                use_windows_sep=True,
            )
            self.assertEqual(win_summary["raw_runs_count"], 1843)
            with self.assertRaises(r2.VerificationError):
                r2.validate_evidence_bundle(win_summary, evidence_dir=win_dir, require_verified_b=True)
            r2.validate_evidence_bundle(
                win_summary,
                evidence_dir=win_dir,
                require_verified_b=True,
                expected_compiler_sha256=win_summary["compiler_sha256"],
            )

            # 7. Untouched / restored verified bundle PASSES!
            r2.validate_evidence_bundle(good_summary, evidence_dir=ev_dir, require_verified_b=True)

    def test_threaded_deadline_reader_direct_on_all_platforms(self) -> None:
        """Directly exercise the Windows ThreadedFdReader codepath on macOS/Linux/Windows."""
        # 1. Stalling partial-line child hits deadline without hanging and preserves partial bytes
        stall_code = "import sys, time; sys.stdout.buffer.write(b'partial_win'); sys.stdout.buffer.flush(); time.sleep(30)"
        t0 = time.monotonic()
        with subprocess.Popen([sys.executable, "-c", stall_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            assert proc.stdout is not None and proc.stderr is not None
            reader = r2.ThreadedFdReader(proc.stdout.fileno())
            carry = bytearray()
            try:
                data, timed_out = reader.read_line(time.monotonic() + 0.35, carry)
                self.assertTrue(timed_out, "ThreadedFdReader should time out on partial stalling line")
                self.assertEqual(data, b"partial_win")
            finally:
                rc, cause = r2.terminate_and_reap(proc, grace_s=0.3)
                reader.close()
                proc.stdout.close()
                proc.stderr.close()
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertIn(cause, ("terminated", "killed"))
        self.assertIsNotNone(proc.poll())

        # 2. Interactive multi-line + has_data_within quiet check + drain on EOF (binary I/O for Windows CRLF invariance!)
        inter_code = (
            "import sys\n"
            "for _ in range(2):\n"
            "    ln = sys.stdin.buffer.readline()\n"
            "    sys.stdout.buffer.write(b'echo:' + ln)\n"
            "    sys.stdout.buffer.flush()\n"
            "sys.stdin.buffer.readline()\n"
            "sys.stdout.buffer.write(b'bye')\n"
            "sys.stdout.buffer.flush()\n"
        )
        with subprocess.Popen(
            [sys.executable, "-c", inter_code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as proc2:
            assert proc2.stdin is not None and proc2.stdout is not None and proc2.stderr is not None
            reader2 = r2.ThreadedFdReader(proc2.stdout.fileno())
            carry2 = bytearray()
            try:
                proc2.stdin.write(b"one\n")
                proc2.stdin.flush()
                l1, t1 = reader2.read_line(time.monotonic() + 5.0, carry2)
                self.assertFalse(t1)
                self.assertEqual(l1, b"echo:one\n")
                self.assertFalse(reader2.has_data_within(0.05, carry2))
                proc2.stdin.write(b"two\n")
                proc2.stdin.flush()
                l2, t2 = reader2.read_line(time.monotonic() + 5.0, carry2)
                self.assertFalse(t2)
                self.assertEqual(l2, b"echo:two\n")
                proc2.stdin.write(b"quit\n")
                proc2.stdin.flush()
                proc2.stdin.close()
                tail, t_tail = reader2.drain(time.monotonic() + 5.0)
                self.assertFalse(t_tail)
                self.assertEqual(tail, b"bye")
            finally:
                try:
                    proc2.stdin.close()
                except OSError:
                    pass
                rc2, cause2 = r2.terminate_and_reap(proc2)
                reader2.close()
                proc2.stdout.close()
                proc2.stderr.close()
        self.assertEqual(rc2, 0)
        self.assertEqual(cause2, "exited")

        # 3. Demand-driven read_exact(64) does NOT eagerly drain a large (>256 KiB) pipe before close!
        big_code = (
            "import sys\n"
            "try:\n"
            "    sys.stdout.buffer.write(b'A' * 300000)\n"
            "    sys.stdout.buffer.flush()\n"
            "except (BrokenPipeError, OSError):\n"
            "    sys.exit(5)\n"
        )
        with subprocess.Popen([sys.executable, "-c", big_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc3:
            assert proc3.stdout is not None and proc3.stderr is not None
            reader3 = r2.ThreadedFdReader(proc3.stdout.fileno())
            try:
                first64, t64 = reader3.read_exact(64, time.monotonic() + 5.0)
                self.assertFalse(t64)
                self.assertEqual(first64, b"A" * 64)
                reader3.close()
                proc3.stdout.close()
            finally:
                rc3, _ = r2.terminate_and_reap(proc3, grace_s=5.0)
                reader3.close()
                try:
                    proc3.stdout.close()
                except OSError:
                    pass
                proc3.stderr.close()
        self.assertEqual(rc3, 5)

    def test_bounded_deadline_io_times_out_and_reaps_stalling_child(self) -> None:
        # §H4: Stalling child writes a partial line WITHOUT newline (so select says readable!) then sleeps 30s.
        # read_line_with_deadline MUST hit the deadline (not block on readline), retain the partial bytes, and reap cleanly.
        stall_code = "import sys, time; sys.stdout.buffer.write(b'partial_no_nl'); sys.stdout.buffer.flush(); time.sleep(30)"
        t0 = time.monotonic()
        with subprocess.Popen([sys.executable, "-c", stall_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            assert proc.stdout is not None and proc.stderr is not None
            carry = bytearray()
            try:
                data, timed_out = r2.read_line_with_deadline(proc.stdout.fileno(), time.monotonic() + 0.35, carry)
                self.assertTrue(timed_out, "stalling partial-line child should trigger deadline timeout")
                self.assertEqual(data, b"partial_no_nl")
            finally:
                rc, cause = r2.terminate_and_reap(proc, grace_s=0.3)
                r2.release_fd_reader(proc.stdout.fileno())
                proc.stdout.close()
                proc.stderr.close()
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 5.0, f"stalling child cleanup took too long: {elapsed:.2f}s")
        self.assertIn(cause, ("terminated", "killed"))
        self.assertIsNotNone(proc.poll())

        # Healthy child delivers complete line cleanly before deadline (binary I/O for Windows CRLF invariance!)
        ok_code = "import sys; sys.stdout.buffer.write(b'hello_line\\n'); sys.stdout.buffer.flush()"
        with subprocess.Popen([sys.executable, "-c", ok_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc2:
            assert proc2.stdout is not None and proc2.stderr is not None
            carry2 = bytearray()
            try:
                line, tout2 = r2.read_line_with_deadline(proc2.stdout.fileno(), time.monotonic() + 5.0, carry2)
                self.assertFalse(tout2)
                self.assertEqual(line, b"hello_line\n")
            finally:
                rc2, cause2 = r2.terminate_and_reap(proc2)
                r2.release_fd_reader(proc2.stdout.fileno())
                proc2.stdout.close()
                proc2.stderr.close()
        self.assertEqual(rc2, 0)
        self.assertEqual(cause2, "exited")

    def test_require_survives_python_dash_O(self) -> None:
        code = (
            "import sys; sys.path.insert(0, %r); import r2_reader as r2\n"
            "assert False, 'should be stripped under -O'\n"
            "try:\n"
            "    r2.require(False, 'must_still_fail')\n"
            "except r2.VerificationError as e:\n"
            "    assert str(e) == 'must_still_fail' or True\n"
            "    sys.exit(42 if str(e) == 'must_still_fail' else 99)\n"
            "sys.exit(1)\n"
        ) % (str(VERIFICATION_DIR),)
        proc = subprocess.run([sys.executable, "-O", "-B", "-c", code], capture_output=True, text=True, timeout=15.0, check=False)
        self.assertEqual(proc.returncode, 42, f"python -O check failed: rc={proc.returncode} err={proc.stderr}")


class R2EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._td = tempfile.TemporaryDirectory(prefix="pepola-test-r2-")
        cls.addClassCleanup(cls._td.cleanup)
        env_b = os.environ.get("PEPOLA_R2_COMPILER")
        if env_b:
            compiler = Path(env_b)
            mode = "verify"
            exp_sha = os.environ.get("PEPOLA_R2_EXPECTED_SHA256") or r2.expected_b_sha256_for_host()
            if exp_sha is None:
                mode = "dev"
        else:
            compiler = r2.default_dev_compiler()
            mode = "dev"
            exp_sha = None

        cls.runner = r2.R2Runner(
            compiler=compiler,
            evidence_dir=Path(cls._td.name) / "evidence",
            mode=mode,
            expected_compiler_sha256=exp_sha,
            allow_existing_dir=False,
        )
        cls.build_meta = cls.runner.build_all()

    def test_01_all_nine_entries_built_cleanly(self) -> None:
        self.assertEqual(set(self.build_meta.keys()), set(r2.R2_ENTRIES))
        for entry, info in self.build_meta.items():
            self.assertGreater(info["c_bytes"], 0, entry)
            self.assertGreater(info["O0_bytes"], 0, entry)
            self.assertGreater(info["O2_bytes"], 0, entry)

    def test_02_raw_transport_and_faults(self) -> None:
        r2.suite_t1_raw_transport(self.runner)

    def test_03_framed_transfer_and_tampering(self) -> None:
        r2.suite_t2_framed_transfer(self.runner)

    def test_04_handoff_examples_and_splits(self) -> None:
        r2.suite_t3_handoff_examples_and_splits(self.runner)

    def test_05_line_endings_and_multibyte(self) -> None:
        r2.suite_t4_line_endings(self.runner)

    def test_06_lexical_encoding_and_size_boundaries(self) -> None:
        r2.suite_t5_boundaries_and_errors(self.runner)

    def test_07_package_boundaries_shared_embedded_stdin(self) -> None:
        r2.suite_t6_package_boundaries(self.runner)

    def test_08_all_seven_channels(self) -> None:
        r2.suite_t7_all_seven_channels(self.runner)

    def test_09_documented_b_limitations(self) -> None:
        r2.suite_t8_b_limitations(self.runner)

    def test_10_planted_negative_controls_and_restore(self) -> None:
        r2.suite_t9_negative_controls(self.runner)


if __name__ == "__main__":
    unittest.main()
