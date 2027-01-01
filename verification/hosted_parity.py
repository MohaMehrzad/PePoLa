"""Unified offline & hosted CI parity verifier for PePoLa Phases 1-5 across all four platforms.

Subcommands:
  verify-linux        Run Linux ARM64/x86-64 parity checks (GCC full or Clang comparison).
  verify-windows-a    Run hosted Windows x64 build, suites, Phase 5 live OS/handle checks,
                      102-case bundle + Run A challenge receipt, and kit/tamper checks.
  verify-windows-b    Clean-runner verification & independent replay of Windows A's bundle
                      without recompiling (M4 repeat independence).
  verify-site-browser Verify regular and portable playgrounds in headless Chromium via
                      web/check-ui.mjs plus Phase 5 !{alloc} and !{io} (E002) checks.
  verify-mac          Run local Apple silicon macOS parity summary at the exact commit SHA.
  compare-final       Audit all required job conclusions, M4 repeat independence (with live
                      negative self-tests), and cross-platform semantic equality.
"""

import argparse
import base64
from collections import Counter
import ctypes
from datetime import datetime, timezone
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from chips import (  # noqa: E402
    ARM,
    INTEL,
    LAUNCHER,
    LINUX_ARM64,
    LINUX_TARGETS,
    LINUX_X64,
    TOOL,
    host_target,
    image,
    linux_os_label,
    require,
    run,
    sha,
    verify,
    verify_decoder,
    zig,
)
from evidence import CURRENT, VERSION, member_bytes, provenance, read_regular, same, strict_json  # noqa: E402
from incremental import session  # noqa: E402
from kit_checks import build_results, extract_checked, linux_local_builds  # noqa: E402
from package import KIT_RESOURCES, MANIFEST, catalog, quickstart, source_names  # noqa: E402
from receipts import checked_receipts  # noqa: E402

SCENE_TESTS = ["test_position", "test_paused", "test_stop", "test_length", "test_zero"]

SUM4_SOURCE = (
    "module sum4\n"
    "fn main(slot:u32)->result(u32,io_failure)!{alloc,io}="
    "using_file(slot,f,res(buf_new(4),b,res(edit(b,v,file_read(f,v,4)),n,"
    "ok(borrow(b,r,add(add(opt(buf_at(r,0),0,x0,widen(x0)),opt(buf_at(r,1),0,x1,widen(x1))),"
    "add(opt(buf_at(r,2),0,x2,widen(x2)),opt(buf_at(r,3),0,x3,widen(x3)))))),e2,err(e2)),e1,err(e1)))\n"
)

SESSION_PHASE5_SOURCE = (
    "module sess_p5\n"
    "fn main(mode:u32)->result(u32,io_failure)!{alloc,cancel,io}="
    "if(eq(mode,0),using_file(0,f0,res(buf_new(4),b0,res(edit(b0,v0,file_read(f0,v0,4)),n0,"
    "ok(borrow(b0,r0,add(add(opt(buf_at(r0,0),0,x0,widen(x0)),opt(buf_at(r0,1),0,x1,widen(x1))),"
    "add(opt(buf_at(r0,2),0,x2,widen(x2)),opt(buf_at(r0,3),0,x3,widen(x3)))))),e2,err(e2)),e1,err(e1))),"
    "if(eq(mode,1),using_file(0,f1,res(buf_new(4),b1,ok(div(1,0)),e3,err(e3))),"
    "if(eq(mode,2),if(cancelled(),err(io_failure(io_error(cancelled),none,0)),ok(99)),"
    "res(buf_new(1048576),b2,ok(1),e4,err(io_failure(e4,none,0))))))\n"
)


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def checked_cmd(args, *, cwd=ROOT, env=None, data=None, expected=0, timeout=300):
    p = subprocess.run(
        [str(a) for a in args],
        cwd=cwd,
        env=env,
        input=data,
        capture_output=True,
        timeout=timeout,
    )
    require(
        p.returncode == expected,
        (
            f"command failed (exit {p.returncode}, expected {expected}): {args}\n"
            f"stdout={p.stdout[-800:]!r}\nstderr={p.stderr[-800:]!r}"
        ),
    )
    return p


def check_git_and_manifest():
    head = checked_cmd(["git", "rev-parse", "HEAD"]).stdout.decode("ascii").strip()
    gh_sha = os.environ.get("GITHUB_SHA", "").strip()
    if gh_sha:
        require(head == gh_sha, f"HEAD {head} != GITHUB_SHA {gh_sha}")
    manifest_bytes = MANIFEST.read_bytes()
    actual = catalog(ROOT, source_names())
    require(actual == manifest_bytes, "committed verification/results/inputs.sha256 does not match checkout")
    checked_cmd([sys.executable, "-B", HERE / "tracked.py"])
    return {
        "commit_sha": head,
        "inputs_manifest_sha256": sha(manifest_bytes),
        "inputs_manifest_entries": len(manifest_bytes.splitlines()),
        "branch": os.environ.get("GITHUB_REF_NAME")
        or checked_cmd(["git", "branch", "--show-current"]).stdout.decode("utf-8").strip(),
    }


def ci_metadata(*, include_rust=True):
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    rustc_ver = ""
    cargo_ver = ""
    if include_rust and shutil.which("rustc") and shutil.which("cargo"):
        rustc_ver = checked_cmd(["rustc", "-vV"]).stdout.decode("utf-8", errors="replace").strip()
        cargo_ver = checked_cmd(["cargo", "--version"]).stdout.decode("utf-8", errors="replace").strip()
    return {
        "timestamp_utc": now_utc(),
        "github_actions": os.environ.get("GITHUB_ACTIONS") == "true",
        "run_id": run_id,
        "run_attempt": attempt,
        "run_url": f"{server}/{repo}/actions/runs/{run_id}/attempts/{attempt}" if repo and run_id else "",
        "job_name": os.environ.get("GITHUB_JOB", ""),
        "runner_name": os.environ.get("RUNNER_NAME", ""),
        "runner_os": os.environ.get("RUNNER_OS", platform.system()),
        "runner_arch": os.environ.get("RUNNER_ARCH", platform.machine()),
        "image_os": os.environ.get("ImageOS", ""),
        "image_version": os.environ.get("ImageVersion", ""),
        "python": platform.python_version(),
        "rustc": rustc_ver,
        "cargo": cargo_ver,
    }


def check_scene_smoke(tool: Path, target: str, explicit_target: str):
    ver = checked_cmd([tool, "--version"]).stdout.decode("utf-8").strip()
    require(ver == f"pepola {VERSION} (K + modules)", f"unexpected version: {ver}")

    preflight = strict_json(checked_cmd([tool, "check", "examples/scene", "--native", "--json"]).stdout)
    require(preflight["ok"] is True and preflight["native"]["symbol"] == "main", preflight)

    suite = strict_json(checked_cmd([tool, "test", "examples/scene", "--json"]).stdout)
    require(
        suite["ok"] is True
        and suite["complete"] is True
        and suite["failed"] == 0
        and [t["symbol"] for t in suite["tests"]] == SCENE_TESTS
        and all(t["ok"] is True for t in suite["tests"]),
        suite,
    )

    interp = strict_json(checked_cmd([tool, "run", "examples/scene", "--json", "--", "4", "0.5"]).stdout)
    require(interp["ok"] is True and interp["value"] == "vec3(5.0,2.0,1.0)" and interp["steps"] == 245, interp)

    builds = []
    suffix = ".exe" if target == INTEL else ""
    with tempfile.TemporaryDirectory(prefix="pepola-scene-matrix-") as td:
        out = Path(td)
        for plat in ("host", explicit_target):
            for opt in ("0", "2"):
                exe = out / f"scene-{plat}-O{opt}{suffix}"
                b_raw = checked_cmd(
                    [tool, "build", "examples/scene", "--target", plat, "--opt", opt, "-o", exe, "--json"]
                ).stdout
                b = strict_json(b_raw)
                require(b["ok"] is True and b["target"] == plat and b["source_id"] == interp["source_id"], b)
                image(exe, target)
                readelf_summary = None
                if target in LINUX_TARGETS and shutil.which("readelf"):
                    re_out = checked_cmd(["readelf", "-h", "-l", exe]).stdout.decode("utf-8", errors="replace")
                    expected_mach = "AArch64" if target == LINUX_ARM64 else "Advanced Micro Devices X86-64"
                    require("ELF64" in re_out and expected_mach in re_out and "LOAD" in re_out, re_out[:400])
                    readelf_summary = f"ELF64 {expected_mach}"
                r_def = strict_json(checked_cmd([exe, "--json", "4", "0.5"]).stdout)
                r_245 = strict_json(checked_cmd([exe, "--json", "--fuel", "245", "4", "0.5"]).stdout)
                r_244_p = checked_cmd([exe, "--json", "--fuel", "244", "4", "0.5"], expected=4)
                r_244 = strict_json(r_244_p.stdout)
                require(same(r_def, interp) and same(r_245, interp), (plat, opt, r_def, r_245))
                require(
                    r_244["ok"] is False
                    and r_244["code"] == "L001"
                    and r_244["steps"] == 244
                    and r_244["source_id"] == interp["source_id"],
                    r_244,
                )
                builds.append(
                    {
                        "target_flag": plat,
                        "opt": int(opt),
                        "bytes": exe.stat().st_size,
                        "sha256": sha(exe.read_bytes()),
                        "readelf": readelf_summary,
                    }
                )
    return {"version": ver, "scene": interp, "matrix": builds}


def check_phase5_live_and_session(tool: Path, target: str):
    """Run Phase 5 real-file/fixture parity plus live open-session OS descriptor/handle leak check."""
    suffix = ".exe" if target == INTEL else ""
    with tempfile.TemporaryDirectory(prefix="pepola-p5-live ") as td:
        work = Path(td)
        spaced = work / "dir with spaces"
        spaced.mkdir()
        src = work / "sum4.pep"
        src.write_text(SUM4_SOURCE, encoding="utf-8")
        data_file = spaced / "café-测试.bin"
        data_file.write_bytes(bytes([1, 2, 3, 4, 5]))
        empty_file = spaced / "empty.bin"
        empty_file.write_bytes(b"")
        dbl_fix = work / "double.fix"
        dbl_fix.write_text(
            "slot=0\nbytes_hex=01020304\nread_error=read_failed\nclose_error=close_failed\n",
            encoding="utf-8",
        )
        uncertain_fix = work / "uncertain.fix"
        uncertain_fix.write_text("slot=0\nbytes_hex=01020304\nclose_uncertain=1\n", encoding="utf-8")
        cancel_fix = work / "cancel.fix"
        cancel_fix.write_text("cancel=1\nslot=0\nbytes_hex=01020304\n", encoding="utf-8")
        ok_fix = work / "ok.fix"
        ok_fix.write_text("slot=0\nbytes_hex=0102030405\n", encoding="utf-8")

        exes = {}
        for opt in ("0", "2"):
            exe = work / f"sum4-O{opt}{suffix}"
            checked_cmd([tool, "build", src, "--opt", opt, "-o", exe, "--json"])
            image(exe, target)
            exes[opt] = exe

        # Build reparse/symlink fixture
        reparse_mode = "symlink"
        reparse_path = work / "link.bin"
        try:
            reparse_path.symlink_to(data_file)
        except OSError:
            if os.name != "nt":
                raise
            reparse_mode = "ntfs_junction"
            checked_cmd(["cmd", "/C", "mklink", "/J", reparse_path, spaced])

        cases = [
            ("unicode_real_file", ["--read-file", f"0={data_file}", "0"], 0, "ok(10)"),
            ("empty_real_file", ["--read-file", f"0={empty_file}", "0"], 0, "ok(0)"),
            ("missing_file", ["--read-file", f"0={work / 'missing.bin'}", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"),
            ("directory_rejected", ["--read-file", f"0={spaced}", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"),
            (f"reparse_{reparse_mode}", ["--read-file", f"0={reparse_path}", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"),
            ("double_failure_fixture", ["--io-fixture", str(dbl_fix), "0"], 0, "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))"),
            ("uncertain_close_fixture", ["--io-fixture", str(uncertain_fix), "0"], 0, "err(io_failure(io_error(close_uncertain),none,0))"),
            ("abort_fuel_10", ["--fuel", "10", "--io-fixture", str(ok_fix), "0"], 4, "L001"),
        ]
        if os.name == "nt":
            cases.append(("windows_nul_device", ["--read-file", "0=NUL", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"))

        for label, extra, code, expected in cases:
            i_p = checked_cmd([tool, "run", src, "--json", "--resource-trace", *extra], expected=code)
            i_j = strict_json(i_p.stdout)
            key = "value" if code == 0 else "code"
            require(i_j[key] == expected, (label, i_j))
            for opt, exe in exes.items():
                n_p = checked_cmd([exe, "--json", "--resource-trace", *extra], expected=code)
                n_j = strict_json(n_p.stdout)
                require(n_j[key] == expected and n_j["steps"] == i_j["steps"], (label, opt, i_j, n_j))
                require(i_p.stderr == n_p.stderr, (label, opt, "trace mismatch"))

        # Test immediate delete + recreate after release
        data_file.unlink()
        data_file.write_bytes(bytes([2, 3, 4, 5, 6]))
        reopen = strict_json(checked_cmd([exes["2"], "--json", "--read-file", f"0={data_file}", "0"]).stdout)
        require(reopen["value"] == "ok(14)", reopen)
        if reparse_mode == "ntfs_junction":
            reparse_path.rmdir()
        else:
            reparse_path.unlink()

        # Live open-session resource reclamation + OS descriptor / Windows handle count check
        sess_src = work / "sess.pep"
        sess_src.write_text(SESSION_PHASE5_SOURCE, encoding="utf-8")
        proc = subprocess.Popen(
            [str(tool), "session", str(sess_src)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )

        import queue

        q = queue.Queue()

        def reader():
            while True:
                line = proc.stdout.readline()
                q.put(line)
                if not line:
                    break

        t = threading.Thread(target=reader, daemon=True)
        t.start()

        def ask(*args):
            payload = ("\t".join(map(str, args)) + "\n").encode("utf-8")
            proc.stdin.write(payload)
            proc.stdin.flush()
            raw = q.get(timeout=30)
            require(raw.endswith(b"\n"), "session closed early")
            return strict_json(raw)

        def measure_handles():
            if os.name == "nt":
                kernel32 = ctypes.windll.kernel32
                kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
                kernel32.OpenProcess.restype = ctypes.c_void_p
                kernel32.GetProcessHandleCount.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
                kernel32.GetProcessHandleCount.restype = ctypes.c_int
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_int
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, proc.pid)
                require(bool(h), "OpenProcess failed")
                try:
                    count = ctypes.c_uint32(0)
                    ok = kernel32.GetProcessHandleCount(h, ctypes.byref(count))
                    require(bool(ok), "GetProcessHandleCount failed")
                    return int(count.value)
                finally:
                    kernel32.CloseHandle(h)
            if platform.system() == "Linux":
                return len(list(Path(f"/proc/{proc.pid}/fd").iterdir()))
            return None

        try:
            # Verify --trace and --resource-trace are rejected in session
            for flag in ("--trace", "--resource-trace"):
                bad = ask("run", flag, "0")
                require(bad["exit"] == 2 and bad["code"] == "usage", bad)

            # Warm-up
            for _ in range(3):
                w = ask("run", "--read-file", f"0={data_file}", "0")
                require(w["exit"] == 0 and w["value"] == "ok(14)", w)
            before_handles = measure_handles()

            # 25 mixed requests: success, error, double failure, cancel, quota, trap, L001, recovery
            mix = [
                (["run", "--read-file", f"0={data_file}", "0"], 0, "ok(14)"),
                (["run", "--read-file", f"0={empty_file}", "0"], 0, "ok(0)"),
                (["run", "--read-file", f"0={work / 'missing.bin'}", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"),
                (["run", "--io-fixture", str(dbl_fix), "0"], 0, "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))"),
                (["run", "--io-fixture", str(cancel_fix), "2"], 0, "err(io_failure(io_error(cancelled),none,0))"),
                (["run", "--max-bytes", "64", "3"], 0, "err(io_failure(io_error(quota_exceeded),none,0))"),
                (["run", "--read-file", f"0={data_file}", "1"], 3, "trap.divide_zero"),
                (["run", "--fuel", "12", "--read-file", f"0={data_file}", "0"], 4, "L001"),
            ]
            executed = 0
            for idx in range(25):
                args, exp_exit, exp_out = mix[idx % len(mix)]
                rep = ask(*args)
                key = "value" if exp_exit == 0 else "code"
                require(rep["exit"] == exp_exit and rep[key] == exp_out, (idx, rep))
                if exp_exit in (3, 4):
                    require(rep.get("aborted") is True and len(rep.get("aborted_identities", [])) >= 1, rep)
                executed += 1
            final_ok = ask("run", "--read-file", f"0={data_file}", "0")
            require(final_ok["exit"] == 0 and final_ok["value"] == "ok(14)", final_ok)
            after_handles = measure_handles()
            if before_handles is not None and after_handles is not None:
                require(
                    after_handles <= before_handles,
                    f"session leaked OS handles/FDs: before={before_handles}, after={after_handles}",
                )
            proc.stdin.write(b"quit\n")
            proc.stdin.flush()
            proc.stdin.close()
            proc.wait(timeout=10)
            require(proc.returncode == 0, f"session quit rc={proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

        return {
            "cases_checked": len(cases),
            "reparse_mode": reparse_mode,
            "delete_and_reopen_ok": True,
            "session_mixed_requests": executed + 1,
            "handle_metric": "GetProcessHandleCount" if os.name == "nt" else "/proc/pid/fd" if platform.system() == "Linux" else "unsupported",
            "handles_before": before_handles,
            "handles_after": after_handles,
        }


def run_json_script(script: str, extra=(), *, env=None, timeout=600):
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONUTF8"] = "1"
    p = checked_cmd([sys.executable, "-B", HERE / script, *extra], env=child_env, timeout=timeout)
    return strict_json(p.stdout)


def extract_non_decoder_runs(chips_report: dict, target: str):
    runs = chips_report[target]["runs"]
    return [
        {
            "index": r["index"],
            "binary": r["binary"].removesuffix(".exe"),
            "exit": r["exit"],
            "result": r["result"],
        }
        for r in runs
        if not r["binary"].startswith("decoder")
    ]


def collect_test_counts(tool: Path):
    """Run Python unittest suite and capture exact test count & sorted test inventory hash."""
    p = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-v", "-s", str(HERE), "-p", "test_*.py"],
        cwd=ROOT,
        capture_output=True,
        timeout=300,
    )
    out = p.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n")
    require(p.returncode == 0, f"python tests failed:\n{out[-1200:]}")
    names = sorted(re.findall(r"^(test_\w+) \((test_\w+)\.[^\n]+\) \.\.\. ok$", out, re.M))
    require(len(names) == len(set(names)) and len(names) >= 161, f"unexpected python test count: {len(names)}")
    return {
        "passed": len(names),
        "inventory_sha256": sha("\n".join(f"{mod}.{fn}" for fn, mod in names).encode("utf-8")),
    }


def collect_rust_test_inventory():
    """Run cargo test (debug and release) and parse exact harness names and test inventories."""
    out = {}
    for profile, flags in (("debug", []), ("release", ["--release"])):
        p = checked_cmd(["cargo", "test", "--locked", "--offline", *flags], timeout=600)
        text = p.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
        # Parse each test binary output
        names = sorted(re.findall(r"^test (\S+) \.\.\. ok$", text, re.M))
        totals = [int(m) for m in re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored;", text, re.M)]
        require(sum(totals) == len(names) and len(names) > 0, (profile, totals, len(names)))
        out[profile] = {
            "passed": len(names),
            "harnesses": totals,
            "tests": names,
            "inventory_sha256": sha("\n".join(names).encode("utf-8")),
        }
    require(out["debug"]["tests"] == out["release"]["tests"], "debug and release Rust test inventories differ")
    return out


def verify_linux_cmd(args):
    target = host_target()
    require(target in LINUX_TARGETS, f"verify-linux requires Linux ARM64/x86_64, got {target}")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    git_info = check_git_and_manifest()
    meta = ci_metadata()

    # Check actual cc --version to prove whether GCC or Clang is driving cc
    cc_ver = checked_cmd(["cc", "--version"]).stdout.decode("utf-8", errors="replace").splitlines()[0].strip()
    clang_ver = checked_cmd(["clang", "--version"]).stdout.decode("utf-8", errors="replace").splitlines()[0].strip()
    glibc = checked_cmd(["getconf", "GNU_LIBC_VERSION"]).stdout.decode("utf-8", errors="replace").strip()
    if args.compiler_label == "clang":
        require("clang" in cc_ver.lower(), f"expected clang on PATH as cc, got: {cc_ver}")
    elif args.compiler_label == "gcc":
        require("gcc" in cc_ver.lower() or "free software foundation" in cc_ver.lower() or "ubuntu" in cc_ver.lower(), f"expected gcc on PATH as cc, got: {cc_ver}")

    scene = check_scene_smoke(TOOL, target, target)
    p5 = check_phase5_live_and_session(TOOL, target)

    chips_keep = out_dir / f"chips-{args.compiler_label}"
    chips_report = run_json_script("chips.py", ["--keep", str(chips_keep)], timeout=600)
    write_json(out_dir / f"chips-{args.compiler_label}.json", chips_report)

    norms_report = run_json_script("norms.py", timeout=600)
    alloc_report = run_json_script("allocations.py", timeout=300)
    host_report = run_json_script("host.py", timeout=600)

    extra_suites = {}
    kit_info = None
    historical_receipts = checked_receipts(CURRENT)
    if args.compiler_label == "gcc":
        rust_inv = collect_rust_test_inventory()
        py_inv = collect_test_counts(TOOL)
        extra_suites["rust_tests"] = rust_inv
        extra_suites["python_tests"] = py_inv
        extra_suites["launcher"] = run_json_script("launcher.py", timeout=300)
        extra_suites["values"] = run_json_script("values.py", timeout=600)
        extra_suites["storage"] = run_json_script("storage.py", timeout=600)
        extra_suites["stress"] = run_json_script("stress.py", timeout=600)
        extra_suites["incremental"] = run_json_script("incremental.py", timeout=600)
        extra_suites["iteration"] = run_json_script("iteration.py", timeout=600)
        extra_suites["hardening"] = run_json_script("hardening.py", ["--samples", "3"], timeout=600)
        extra_suites["agents"] = run_json_script("agents.py", timeout=300)
        for study in ("routes", "expressions", "replies", "decisions"):
            extra_suites[study] = run_json_script(f"{study}.py", ["--json"], timeout=120)

        if not args.skip_kit:
            kit_dir = out_dir / "kit"
            checked_cmd(
                [
                    sys.executable,
                    "-B",
                    HERE / "package.py",
                    "linux-kit",
                    "--target",
                    target,
                    "--built",
                    chips_keep,
                    "--report",
                    out_dir / f"chips-{args.compiler_label}.json",
                    "--output",
                    kit_dir,
                ],
                timeout=300,
            )
            kit_zip = kit_dir / f"PePoLa-{VERSION}-{target}.zip"
            # Verify unpacked kit with NO Rust/Cargo/GCC/Clang on PATH!
            with tempfile.TemporaryDirectory(prefix="pepola-clean-path-") as td:
                clean_bin = Path(td) / "bin"
                clean_bin.mkdir()
                for util in ("sh", "uname", "sed", "awk", "sort", "wc", "find", "sha256sum", "python3", "cat", "rm", "mktemp", "dirname"):
                    found = shutil.which(util)
                    if found:
                        (clean_bin / util).symlink_to(found)
                extract_dir = Path(td) / "unpacked"
                extract_dir.mkdir()
                checked_cmd(["unzip", "-q", kit_zip, "-d", extract_dir], timeout=120)
                unpacked_kit = extract_dir / f"PePoLa-{VERSION}-{target}"
                require(
                    os.access(unpacked_kit / "verify.sh", os.X_OK)
                    and os.access(unpacked_kit / "pepola", os.X_OK)
                    and os.access(unpacked_kit / "bin/scene", os.X_OK),
                    "Unix executable bits missing after unzip extraction",
                )
                clean_env = {"PATH": str(clean_bin), "HOME": td, "LC_ALL": "C"}
                no_cc = checked_cmd(["./verify.sh"], cwd=unpacked_kit, env=clean_env, timeout=180)
                require(f"Verified the {target} kit".encode() in no_cc.stdout, no_cc.stdout)
            kc = run_json_script(
                "kit_checks.py",
                [str(kit_dir), "--target", target, "--report", str(out_dir / f"chips-{args.compiler_label}.json"), "--build"],
                timeout=600,
            )
            write_json(out_dir / "kit-checks.json", kc)
            kit_info = {
                "zip_name": kit_zip.name,
                "zip_sha256": sha(kit_zip.read_bytes()),
                "zip_bytes": kit_zip.stat().st_size,
                "clean_no_toolchain_verified": True,
                "local_builds": kc["linux_native_build"]["local_build"]["builds"],
                "tamper_controls": kc["linux_verifiers"],
            }
    else:
        # Clang compiler pass: also verify verify.sh --build on the Clang-compiled kit
        if not args.skip_kit:
            kit_dir = out_dir / f"kit-{args.compiler_label}"
            checked_cmd(
                [
                    sys.executable,
                    "-B",
                    HERE / "package.py",
                    "linux-kit",
                    "--target",
                    target,
                    "--built",
                    chips_keep,
                    "--report",
                    out_dir / f"chips-{args.compiler_label}.json",
                    "--output",
                    kit_dir,
                ],
                timeout=300,
            )
            kc = run_json_script(
                "kit_checks.py",
                [str(kit_dir), "--target", target, "--report", str(out_dir / f"chips-{args.compiler_label}.json"), "--build"],
                timeout=600,
            )
            kit_info = {
                "zip_name": f"PePoLa-{VERSION}-{target}.zip",
                "zip_sha256": sha((kit_dir / f"PePoLa-{VERSION}-{target}.zip").read_bytes()),
                "driver": kc["linux_native_build"]["local_build"]["driver"],
                "local_builds": kc["linux_native_build"]["local_build"]["builds"],
            }

    summary = {
        "ok": True,
        "kind": "linux",
        "target": target,
        "compiler_label": args.compiler_label,
        "cc_version": cc_ver,
        "clang_version": clang_ver,
        "os": linux_os_label(),
        "glibc": glibc,
        "arch": platform.machine(),
        **git_info,
        **meta,
        **provenance(TOOL),
        "historical_receipts_verified": historical_receipts,
        "scene_smoke": scene,
        "phase5_live": p5,
        "norms": {k: norms_report[k] for k in ("cases", "steps", "counts", "input_sha256", "results_sha256", "source_id", "native")},
        "allocations": {
            "growth_points": alloc_report["growth_points"],
            "rows": [(r["case"], r["exit"], r["outcome"], r["fail_at"], r["live"]) for r in alloc_report["programs"]],
        },
        "host": {
            "O0": host_report["0"],
            "O2": host_report["2"],
        },
        "chips": {
            "planned_cases": chips_report[target]["planned_cases"],
            "compiler_cases": chips_report[target]["compiler_cases"],
            "lf_records": chips_report[target]["lf_records"],
            "decoders": [r["result"] for r in chips_report[target]["runs"] if r["binary"].startswith("decoder")],
            "non_decoder_sha256": sha(
                json.dumps(extract_non_decoder_runs(chips_report, target), sort_keys=True, separators=(",", ":")).encode()
            ),
            "scene_bytes": chips_report[target]["file_bytes"]["scene_main2"],
            "compiler_bytes": chips_report[target]["file_bytes"]["pepola"],
        },
        "kit": kit_info,
    }
    if "values" in extra_suites:
        v = extra_suites["values"]
        st = extra_suites["storage"]
        summary["values_and_storage"] = {
            "value_cases": sum(v["reference_cases"].values()),
            "storage_cases": 183,
            "value_verdicts": v["reference_verdicts"],
            "storage_verdicts": st["reference_verdicts"],
            "value_modes": v["native_comparisons"],
            "storage_modes": st["host_comparisons"],
            "exact_words": st["exact"]["words"],
            "extra_word_rejected": st["extra_word_rejected"],
            "leak_checks": v["leak_checks"],
        }
        summary["stress"] = {
            "modules_loaded": extra_suites["stress"]["modules"]["loaded"],
            "recovered_sum": extra_suites["stress"]["modules"]["recovered_sum"],
            "optimized_matches": extra_suites["stress"]["numbers"]["optimized_matches"],
            "max_unit_length_error": extra_suites["stress"]["numbers"]["max_unit_length_error"],
        }
        summary["rust_tests"] = extra_suites["rust_tests"]
        summary["python_tests"] = extra_suites["python_tests"]
        summary["incremental_p50_ns"] = extra_suites["incremental"]["alternating_leaf_checks"]["p50_ns"]
        summary["incremental_p95_ns"] = extra_suites["incremental"]["alternating_leaf_checks"]["p95_ns"]
        summary["iteration_direct_p50_ns"] = extra_suites["iteration"]["conditions"]["direct_check"]["p50_ns"]
        summary["hardening_publication_count"] = len(extra_suites["hardening"]["publication"])
        summary["studies"] = {s: True for s in ("routes", "expressions", "replies", "decisions", "agents")}

    write_json(out_dir / f"summary-linux-{target}-{args.compiler_label}.json", summary)
    print(json.dumps({"ok": True, "target": target, "compiler": args.compiler_label, "summary": str(out_dir / f"summary-linux-{target}-{args.compiler_label}.json")}))


def execute_windows_bundle_locally(bundle_path: Path, expected_sha: str, label: str):
    """Verify bundle digest & members BEFORE extraction, then replay all 102 cases without recompiling."""
    raw = read_regular(bundle_path, 20 * 1024 * 1024)
    actual_sha = sha(raw)
    require(actual_sha == expected_sha, f"bundle SHA-256 mismatch: expected {expected_sha}, got {actual_sha}")

    challenge = secrets.token_hex(32)
    started_utc = now_utc()
    with tempfile.TemporaryDirectory(prefix=f"pepola-{label}-") as td:
        work = Path(td)
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            names = zf.namelist()
            require("plan.json" in names and len(names) == 39, f"unexpected bundle members: {len(names)}")
            for n in names:
                require(Path(n).name == n and "/" not in n and "\\" not in n, f"unsafe member {n}")
            plan = strict_json(member_bytes(zf, zf.getinfo("plan.json"), 2 * 1024 * 1024))
            file_map = {item["name"]: item["sha256"] for item in plan["files"]}
            require(set(file_map) == set(names) - {"plan.json"} and len(file_map) == 38, "plan file list mismatch")
            for name, digest in sorted(file_map.items()):
                data = member_bytes(zf, zf.getinfo(name), 16 * 1024 * 1024)
                require(sha(data) == digest, f"member hash mismatch: {name}")
                dest = work / name
                dest.write_bytes(data)
                if name.endswith(".exe"):
                    image(dest, INTEL)

        runs = []
        child_pids = []
        for case in plan["cases"]:
            data = base64.b64decode(case["input"]) if "input" in case else b""
            proc = subprocess.Popen(
                [str(work / case["binary"]), *case["arguments"]],
                cwd=work,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            child_pids.append(proc.pid)
            stdout, stderr = proc.communicate(input=data, timeout=60)
            require(proc.returncode == case["exit"] and not stderr, (case["index"], case["binary"], proc.returncode, stderr[:300]))
            require(
                stdout.startswith(b"{")
                and stdout.endswith(b"\n")
                and stdout.count(b"\n") == 1
                and b"\r" not in stdout,
                f"non-LF JSON framing at case {case['index']}",
            )
            parsed = strict_json(stdout)
            if case["binary"].startswith("decoder"):
                verify_decoder(parsed, INTEL, hosted=True)
            runs.append(
                {
                    "index": case["index"],
                    "binary": case["binary"],
                    "exit": case["exit"],
                    "result": parsed,
                }
            )
    require(not work.exists(), "replay scratch directory not cleaned")
    meta = ci_metadata(include_rust=(label != "windows-b"))
    pwsh_ver = checked_cmd(["pwsh", "-NoLogo", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"]).stdout.decode().strip()
    cpu_json = strict_json(
        checked_cmd(
            [
                "pwsh",
                "-NoLogo",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Processor | Select-Object -First 1 Name,Manufacturer,Architecture,AddressWidth | ConvertTo-Json -Compress",
            ]
        ).stdout
    )
    require(cpu_json["Architecture"] == 9 and cpu_json["AddressWidth"] == 64, cpu_json)
    binding_input = json.dumps(
        {
            "label": label,
            "challenge_nonce": challenge,
            "bundle_sha256": actual_sha,
            "run_id": meta["run_id"],
            "run_attempt": meta["run_attempt"],
            "job_name": meta["job_name"],
            "runner_name": meta["runner_name"],
            "parent_pid": os.getpid(),
            "child_pids_sha256": sha(json.dumps(child_pids).encode()),
            "runs_sha256": sha(json.dumps(runs, sort_keys=True, separators=(",", ":")).encode()),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "ok": True,
        "hosted": True,
        "label": label,
        "started_utc": started_utc,
        "finished_utc": now_utc(),
        "challenge_nonce": challenge,
        "challenge_binding_sha256": sha(binding_input),
        "parent_pid": os.getpid(),
        "child_pids_count": len(child_pids),
        "child_pids_sample": child_pids[:6],
        "child_pids_sha256": sha(json.dumps(child_pids).encode()),
        "processor": cpu_json["Name"].strip(),
        "cpu_vendor": cpu_json["Manufacturer"].strip(),
        "os": f"Windows {platform.version()}",
        "powershell": pwsh_ver,
        "bundle_sha256": actual_sha,
        "plan_sha256": sha(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()),
        "files": file_map,
        "lf_records": len(runs),
        "cleaned": True,
        "runs": runs,
        **meta,
    }


def verify_windows_kit_tampering(kit_zip: Path, chips_report: dict, zig_ver: str):
    """Test unpacked hosted Windows kit: no-toolchain run, -Build + repeat, and 9 negative tamper controls."""
    pwsh = shutil.which("pwsh") or "powershell.exe"
    with tempfile.TemporaryDirectory(prefix="pepola-win-kit-test ") as td:
        root = Path(td)
        base = root / "kit1"
        with zipfile.ZipFile(kit_zip) as zf:
            zf.extractall(base)
        kit = base / f"PePoLa-{VERSION}-{INTEL}-hosted"
        require(kit.is_dir(), f"missing extracted kit dir {kit}")

        # 1. Run verify.ps1 -Hosted with NO Rust/Cargo/Zig on PATH and ZIG unset!
        win_sys = os.environ.get("SystemRoot", r"C:\Windows")
        pwsh_dir = str(Path(pwsh).resolve().parent)
        stripped_env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in ("ZIG", "CARGO_HOME", "RUSTUP_HOME")
        }
        stripped_env["PATH"] = os.pathsep.join(
            [pwsh_dir, f"{win_sys}\\System32", win_sys, f"{win_sys}\\System32\\Wbem", f"{win_sys}\\System32\\WindowsPowerShell\\v1.0"]
        )
        no_tool = checked_cmd(
            [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", kit / "verify.ps1", "-Hosted"],
            cwd=kit,
            env=stripped_env,
            timeout=180,
        )
        no_tool_data = strict_json(no_tool.stdout)
        require(
            no_tool_data["hosted"] is True
            and no_tool_data["tests"] == 31
            and no_tool_data["binaries"] == 10
            and no_tool_data["scene"]["steps"] == 245,
            no_tool_data,
        )

        # 2. Run verify.ps1 -Hosted -Build twice in separate fresh extractions
        builds = []
        for idx in (1, 2):
            fresh = root / f"fresh-{idx}"
            with zipfile.ZipFile(kit_zip) as zf:
                zf.extractall(fresh)
            fkit = fresh / f"PePoLa-{VERSION}-{INTEL}-hosted"
            b = strict_json(
                checked_cmd(
                    [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", fkit / "verify.ps1", "-Hosted", "-Build"],
                    cwd=fkit,
                    timeout=480,
                ).stdout
            )
            lb = b["local_build"]
            require(
                b["hosted"] is True
                and lb["driver"] == "Zig " + zig_ver
                and lb["invalidPathsRejected"] == 2
                and lb["extraValues"] == 24
                and lb["byteComparisons"] == 16
                and lb["explicitTargetChecked"] is True
                and lb["spacedPath"] is True
                and lb["lfStdoutAndStderr"] is True
                and lb["cleaned"] is True
                and len(lb["builds"]) == 16,
                b,
            )
            builds.append(b)
        sem = lambda b: {(r["program"], r["optimization"]): (r["source_id"], r["value"], r["steps"]) for r in b["local_build"]["builds"]}
        require(sem(builds[0]) == sem(builds[1]), "Windows kit -Build repeat mismatch")

        # 3. Run negative tamper controls on extracted kit
        manifest = kit / "SHA256SUMS"
        original = manifest.read_bytes()
        lines = original.splitlines(keepends=True)
        idx = next(i for i, ln in enumerate(lines) if ln.endswith(b"  bin/ticks.exe\n"))
        binary = kit / "bin/ticks.exe"
        intact = binary.read_bytes()
        artwork = kit / "brand/PePoLa/Editor/pep.svg"
        art = artwork.read_bytes()
        inventory = kit / "checks/suites.jsonl"
        suites = inventory.read_bytes()
        wrong_suite = suites.replace(b'"test_cap"', b'"test_wrap"', 1)
        relabeled = original.replace(sha(suites).encode(), sha(wrong_suite).encode())
        art_line = next(ln for ln in lines if ln.endswith(b"  brand/PePoLa/Editor/pep.svg\n"))
        extra_file = kit / "unexpected-extra.txt"
        elf_fake = b"\x7fELF" + b"\x00" * 128

        tamper_results = {}
        for case, contents, prog, icon in [
            ("intact", original, intact, art),
            ("missing_file_and_line", b"".join(lines[:idx] + lines[idx + 1 :]), None, art),
            ("repeated_member", original + lines[idx], intact, art),
            ("reordered_members", b"".join(lines[::-1]), intact, art),
            ("damaged_file", original, intact[:-1], art),
            ("wrong_binary_format", original, elf_fake, art),
            ("missing_art_and_line", original.replace(art_line, b""), intact, None),
            ("damaged_art", original, intact, art[:-1]),
            ("wrong_test_same_total", relabeled, intact, art),
            ("extra_unlisted_file", original, intact, art),
            ("restored", original, intact, art),
        ]:
            manifest.write_bytes(contents)
            inventory.write_bytes(wrong_suite if case == "wrong_test_same_total" else suites)
            if case == "extra_unlisted_file":
                extra_file.write_bytes(b"extra\n")
            elif extra_file.exists():
                extra_file.unlink()
            if prog is not None:
                binary.write_bytes(prog)
            elif binary.exists():
                binary.unlink()
            if icon is not None:
                artwork.write_bytes(icon)
            elif artwork.exists():
                artwork.unlink()
            p = subprocess.run(
                [pwsh, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", kit / "verify.ps1", "-Hosted"],
                cwd=kit,
                capture_output=True,
                timeout=120,
            )
            ok = case in ("intact", "restored")
            require((p.returncode == 0) == ok, (case, p.returncode, p.stderr[:300]))
            tamper_results[case] = p.returncode

        return {
            "zip_name": kit_zip.name,
            "zip_sha256": sha(kit_zip.read_bytes()),
            "zip_bytes": kit_zip.stat().st_size,
            "clean_no_toolchain_verified": True,
            "local_builds": builds[0]["local_build"]["builds"],
            "repeat_matched": True,
            "tamper_controls": tamper_results,
        }


def verify_windows_a_cmd(args):
    require(os.name == "nt" and host_target() == INTEL, "verify-windows-a requires 64-bit Windows x64")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    git_info = check_git_and_manifest()
    meta = ci_metadata()
    zig_path = Path(zig()).resolve(strict=True)
    zig_ver = checked_cmd([zig_path, "version"]).stdout.decode("utf-8").strip()
    require(zig_ver == "0.15.2", f"expected Zig 0.15.2, got {zig_ver}")

    # 1. Rust debug + release inventories, Python companion tests & historical 0.2.3 receipts
    historical_receipts = checked_receipts(CURRENT)
    rust_inv = collect_rust_test_inventory()
    py_inv = collect_test_counts(TOOL)

    # 2. Scene smoke + 4-binary host/windows-x86_64 matrix + edge cases
    scene = check_scene_smoke(TOOL, INTEL, INTEL)

    # Windows launcher/CLI edge checks: spaced exe path, alternate cwd, occupied dest, \., missing ZIG, Ctrl-Z stdin, tests/abi.c
    with tempfile.TemporaryDirectory(prefix="pepola-win-edges ") as td:
        work = Path(td)
        spaced_dir = work / "dir with spaces"
        spaced_dir.mkdir()
        alt_cwd = work / "other cwd"
        alt_cwd.mkdir()
        copied_tool = spaced_dir / "pepola.exe"
        shutil.copy2(TOOL, copied_tool)
        sp_run = strict_json(
            checked_cmd([copied_tool, "run", ROOT / "examples/scene", "--json", "--", "4", "0.5"], cwd=alt_cwd).stdout
        )
        require(sp_run["value"] == "vec3(5.0,2.0,1.0)" and sp_run["steps"] == 245, sp_run)

        # Occupied destination keeps original bytes intact
        occ = spaced_dir / "occupied.exe"
        occ.write_bytes(b"keep-original")
        occ_res = checked_cmd([TOOL, "build", "examples/core.pep", "-o", occ, "--json"], expected=5)
        require(strict_json(occ_res.stdout)["code"] == "H001" and occ.read_bytes() == b"keep-original", occ_res.stdout)

        # Trailing \. and /. rejected with exit 2 usage
        for bad in (str(spaced_dir / "no-file") + r"\.", str(spaced_dir / "no-file") + "/."):
            b_res = checked_cmd([TOOL, "build", "examples/core.pep", "-o", bad, "--json"], expected=2)
            require(strict_json(b_res.stdout)["code"] == "usage", b_res.stdout)

        # Missing toolchain rejected cleanly without publishing output
        no_zig_out = spaced_dir / "no-zig.exe"
        no_zig_env = dict(os.environ, ZIG=str(work / "nonexistent-zig.exe"))
        nz = checked_cmd([TOOL, "build", "examples/core.pep", "-o", no_zig_out, "--json"], env=no_zig_env, expected=5)
        require(strict_json(nz.stdout)["code"] == "H001" and not no_zig_out.exists(), nz.stdout)

        # Real Windows Ctrl-Z + trailing data on stdin rejected with exit 2 input
        msg_exe = spaced_dir / "msg.exe"
        checked_cmd([TOOL, "build", "examples/message.pep", "-o", msg_exe, "--json"])
        ctrlz = checked_cmd([msg_exe, "--json", "--stdin"], data=b'"ok"\n\x1aextra', expected=2)
        require(strict_json(ctrlz.stdout)["code"] == "input", ctrlz.stdout)

        # Direct C ABI check using tests/abi.c at -O0 and -O2
        abi_src = work / "abi_id.pep"
        abi_src.write_text("fn main(x:result(option(array(u8,3)),result(u8,bool)))->result(option(array(u8,3)),result(u8,bool))!{}=x\n", encoding="utf-8")
        abi_c = work / "abi_gen.c"
        abi_c.write_bytes(checked_cmd([TOOL, "emit-c", abi_src]).stdout)
        for opt in ("0", "2"):
            abi_exe = work / f"abi-O{opt}.exe"
            checked_cmd([zig_path, "cc", "-target", "x86_64-windows-gnu", "-std=c11", f"-O{opt}", "-I", ROOT / "native", abi_c, ROOT / "tests/abi.c", "-o", abi_exe])
            image(abi_exe, INTEL)
            checked_cmd([abi_exe])

    # 3. Phase 5 live OS + GetProcessHandleCount zero-leak open session
    p5 = check_phase5_live_and_session(TOOL, INTEL)

    # 4. Extended Windows harnesses
    norms_report = run_json_script("norms.py", timeout=600)
    host_report = run_json_script("host.py", timeout=600)
    alloc_report = run_json_script("allocations.py", timeout=300)
    values_report = run_json_script("values.py", timeout=900)
    storage_report = run_json_script("storage.py", timeout=900)
    require(storage_report["large_argv_sent_via_stdin"] == 12 and storage_report["windows_executed"] is True, storage_report)
    stress_report = run_json_script("stress.py", timeout=900)
    inc_report = run_json_script("incremental.py", timeout=600)
    for study in ("routes", "expressions", "replies", "decisions"):
        run_json_script(f"{study}.py", ["--json"], timeout=120)

    # 5. Build deterministic 102-case bundle + execute Run A receipt
    chips_keep = out_dir / "chips-keep"
    chips_report = run_json_script("chips.py", ["--hosted-windows", "--keep", str(chips_keep)], timeout=600)
    write_json(out_dir / "chips-windows-a.json", chips_report)

    bundle_src = chips_keep / "bundle.zip"
    bundle_sha = (chips_keep / "bundle.sha256").read_text(encoding="ascii").strip()
    require(bundle_sha == chips_report[INTEL]["bundle_sha256"] == sha(bundle_src.read_bytes()), "bundle sha mismatch")

    bundle_dir = out_dir / "bundle"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bundle_src, bundle_dir / "bundle.zip")
    (bundle_dir / "bundle.sha256").write_text(bundle_sha + "\n", encoding="ascii", newline="\n")

    run_a_receipt = execute_windows_bundle_locally(bundle_dir / "bundle.zip", bundle_sha, "windows-a")
    write_json(out_dir / "run-a-receipt.json", run_a_receipt)

    # 6. Build and verify hosted Windows kit (clean PATH, -Build + repeat, 9 tamper controls)
    kit_dir = out_dir / "kit"
    checked_cmd(
        [
            sys.executable,
            "-B",
            HERE / "package.py",
            "windows-hosted-kit",
            "--built",
            chips_keep,
            "--report",
            out_dir / "chips-windows-a.json",
            "--output",
            kit_dir,
        ],
        timeout=300,
    )
    kit_zip = kit_dir / f"PePoLa-{VERSION}-{INTEL}-hosted.zip"
    kit_info = verify_windows_kit_tampering(kit_zip, chips_report, zig_ver)

    summary = {
        "ok": True,
        "kind": "windows-a",
        "hosted": True,
        "target": INTEL,
        "zig": zig_ver,
        "processor": run_a_receipt["processor"],
        "cpu_vendor": run_a_receipt["cpu_vendor"],
        "os": run_a_receipt["os"],
        "powershell": run_a_receipt["powershell"],
        **git_info,
        **meta,
        **provenance(TOOL),
        "rust_tests": rust_inv,
        "python_tests": py_inv,
        "historical_receipts_verified": historical_receipts,
        "scene_smoke": scene,
        "windows_edges": {
            "spaced_exe_alt_cwd": True,
            "occupied_dest_preserved": True,
            "trailing_dot_rejected": True,
            "missing_zig_rejected": True,
            "ctrl_z_stdin_rejected": True,
            "abi_c_O0_O2_passed": True,
        },
        "phase5_live": p5,
        "norms": {k: norms_report[k] for k in ("cases", "steps", "counts", "input_sha256", "results_sha256", "source_id", "native")},
        "allocations": {
            "growth_points": alloc_report["growth_points"],
            "rows": [(r["case"], r["exit"], r["outcome"], r["fail_at"], r["live"]) for r in alloc_report["programs"]],
        },
        "host": {"O0": host_report["0"], "O2": host_report["2"]},
        "values_and_storage": {
            "value_cases": sum(values_report["reference_cases"].values()),
            "storage_cases": 183,
            "large_argv_sent_via_stdin": storage_report["large_argv_sent_via_stdin"],
            "value_verdicts": values_report["reference_verdicts"],
            "storage_verdicts": storage_report["reference_verdicts"],
            "value_modes": values_report["native_comparisons"],
            "storage_modes": storage_report["host_comparisons"],
            "exact_words": storage_report["exact"]["words"],
            "extra_word_rejected": storage_report["extra_word_rejected"],
            "leak_checks": values_report["leak_checks"],
        },
        "stress": {
            "modules_loaded": stress_report["modules"]["loaded"],
            "recovered_sum": stress_report["modules"]["recovered_sum"],
            "optimized_matches": stress_report["numbers"]["optimized_matches"],
            "max_unit_length_error": stress_report["numbers"]["max_unit_length_error"],
        },
        "incremental_p50_ns": inc_report["alternating_leaf_checks"]["p50_ns"],
        "incremental_p95_ns": inc_report["alternating_leaf_checks"]["p95_ns"],
        "chips": {
            "bundle_sha256": bundle_sha,
            "planned_cases": chips_report[INTEL]["planned_cases"],
            "compiler_cases": chips_report[INTEL]["compiler_cases"],
            "lf_records": chips_report[INTEL]["lf_records"],
            "decoders": [r["result"] for r in chips_report[INTEL]["runs"] if r["binary"].startswith("decoder")],
            "non_decoder_sha256": sha(
                json.dumps(extract_non_decoder_runs(chips_report, INTEL), sort_keys=True, separators=(",", ":")).encode()
            ),
            "scene_bytes": chips_report[INTEL]["file_bytes"]["scene_main2.exe"],
            "compiler_bytes": chips_report[INTEL]["file_bytes"]["pepola.exe"],
        },
        "kit": kit_info,
    }
    write_json(out_dir / "summary-windows-a.json", summary)

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write(f"bundle_sha256={bundle_sha}\n")
    print(json.dumps({"ok": True, "bundle_sha256": bundle_sha, "summary": str(out_dir / "summary-windows-a.json")}))


def verify_windows_b_cmd(args):
    require(os.name == "nt" and host_target() == INTEL, "verify-windows-b requires 64-bit Windows x64")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    git_info = check_git_and_manifest()
    receipt = execute_windows_bundle_locally(args.bundle.resolve(), args.expected_sha.strip().lower(), "windows-b")
    write_json(out_dir / "run-b-receipt.json", receipt)
    summary = {
        "ok": True,
        "kind": "windows-b",
        "hosted": True,
        "target": INTEL,
        **git_info,
        "bundle_sha256": receipt["bundle_sha256"],
        "plan_sha256": receipt["plan_sha256"],
        "processor": receipt["processor"],
        "cpu_vendor": receipt["cpu_vendor"],
        "os": receipt["os"],
        "powershell": receipt["powershell"],
        "lf_records": receipt["lf_records"],
        "cleaned": receipt["cleaned"],
        "decoders": [r["result"] for r in receipt["runs"] if r["binary"].startswith("decoder")],
        "non_decoder_sha256": sha(
            json.dumps(
                [
                    {
                        "index": r["index"],
                        "binary": r["binary"].removesuffix(".exe"),
                        "exit": r["exit"],
                        "result": r["result"],
                    }
                    for r in receipt["runs"]
                    if not r["binary"].startswith("decoder")
                ],
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ),
        "challenge_nonce": receipt["challenge_nonce"],
        "challenge_binding_sha256": receipt["challenge_binding_sha256"],
        "run_id": receipt["run_id"],
        "run_attempt": receipt["run_attempt"],
        "job_name": receipt["job_name"],
        "runner_name": receipt["runner_name"],
    }
    write_json(out_dir / "summary-windows-b.json", summary)
    print(json.dumps({"ok": True, "bundle_sha256": receipt["bundle_sha256"], "summary": str(out_dir / "summary-windows-b.json")}))


def verify_site_browser_cmd(args):
    """Run web/check-ui.mjs + Phase 5 !{alloc}/!{io} checks on regular & portable sites via Playwright."""
    site_dir = args.site_dir.resolve()
    portable_dir = args.portable_dir.resolve()
    pw_module = args.playwright_dir.resolve()
    require((site_dir / "web/play.html").is_file(), "missing staged regular play.html")
    require((portable_dir / "web/play.html").is_file(), "missing staged portable play.html")

    class QuietHandler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(site_dir.parent), **kw)

        def log_message(self, format, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        regular_url = f"http://127.0.0.1:{port}/{site_dir.name}/web/play.html"
        portable_url = (portable_dir / "web/play.html").as_uri()
        runner_js = r"""
import {readFileSync} from "node:fs"
import {createRequire} from "node:module"
const require = createRequire(process.argv[1] + "/package.json")
const {chromium} = require("playwright")
const regularUrl = process.argv[2]
const portableUrl = process.argv[3]
const checkUiPath = process.argv[4]
const checkUiFn = eval("(" + readFileSync(checkUiPath, "utf8") + ")")

const allocSrc = "module demo\nfn main()->u32!{alloc}=res(buf_new(4),b,let(ok1,edit(b,v,buf_push(v,u8(42))),borrow(b,r,opt(buf_at(r,0),0,x,widen(x)))),e,0)\n"
const ioSrc = "module demo\nfn main()->result(u32,io_failure)!{io}=using_file(0,f,ok(1))\n"

async function checkPhase5(page, label) {
  const source = page.getByRole("textbox", {name: "PePoLa source", exact: true})
  const inputs = page.getByRole("textbox", {name: "Inputs", exact: true})
  const runBtn = page.getByRole("button", {name: "Run", exact: true})
  const checkBtn = page.getByRole("button", {name: "Check", exact: true})
  const status = page.getByRole("status")

  await source.waitFor()
  await page.waitForFunction(() => !document.querySelector('[data-action="run"]')?.disabled, {timeout: 15000})
  await source.fill(allocSrc)
  await inputs.fill("")
  await runBtn.click()
  await status.getByText("42", {exact: true}).waitFor({timeout: 15000})

  await source.fill(ioSrc)
  await inputs.fill("")
  await checkBtn.click()
  await status.getByText("E002", {exact: true}).waitFor({timeout: 15000})
  await runBtn.click()
  await status.getByText("E002", {exact: true}).waitFor({timeout: 15000})
  return {label, alloc_result: "42", io_rejected: "E002"}
}

const browser = await chromium.launch({headless: true})
try {
  const ctx = await browser.newContext()
  const page = await ctx.newPage()
  const errors = []
  page.on("pageerror", e => errors.push(e.message))
  await page.goto(regularUrl, {waitUntil: "load"})
  const uiMsg = await checkUiFn(page)
  const regP5 = await checkPhase5(page, "regular")
  await ctx.close()

  const pCtx = await browser.newContext()
  const pPage = await pCtx.newPage()
  const pErrors = []
  pPage.on("pageerror", e => pErrors.push(e.message))
  await pPage.goto(portableUrl, {waitUntil: "load"})
  const portP5 = await checkPhase5(pPage, "portable")
  await pCtx.close()

  if (errors.length || pErrors.length) {
    throw new Error("Page errors: " + JSON.stringify({errors, pErrors}))
  }
  console.log(JSON.stringify({ok: true, check_ui: uiMsg, regular_phase5: regP5, portable_phase5: portP5}))
} finally {
  await browser.close()
}
"""
        p = checked_cmd(
            ["node", "--input-type=module", "--eval", runner_js, pw_module, regular_url, portable_url, ROOT / "web/check-ui.mjs"],
            timeout=180,
        )
        res = strict_json(p.stdout)
        require(res["ok"] is True, res)
    finally:
        server.shutdown()

    git_info = check_git_and_manifest()
    meta = ci_metadata()
    report = {"kind": "site", **git_info, **meta, **res}
    write_json(args.out.resolve(), report)
    print(json.dumps({"ok": True, "out": str(args.out.resolve())}))


def verify_mac_cmd(args):
    require(host_target() == ARM, "verify-mac requires Apple silicon macOS")
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    git_info = check_git_and_manifest()
    meta = ci_metadata()
    historical_receipts = checked_receipts(CURRENT)
    rust_inv = collect_rust_test_inventory()
    py_inv = collect_test_counts(TOOL)
    scene = check_scene_smoke(TOOL, ARM, ARM)
    p5 = check_phase5_live_and_session(TOOL, ARM)
    norms_report = run_json_script("norms.py", timeout=600)
    host_report = run_json_script("host.py", timeout=600)
    alloc_report = run_json_script("allocations.py", timeout=300)
    values_report = run_json_script("values.py", timeout=600)
    storage_report = run_json_script("storage.py", timeout=600)
    stress_report = run_json_script("stress.py", timeout=600)
    inc_report = run_json_script("incremental.py", timeout=600)
    iter_report = run_json_script("iteration.py", timeout=600)
    launcher_report = run_json_script("launcher.py", timeout=300)
    hard_report = run_json_script("hardening.py", ["--samples", "3"], timeout=600)
    agents_report = run_json_script("agents.py", timeout=300)
    for study in ("routes", "expressions", "replies", "decisions"):
        run_json_script(f"{study}.py", ["--json"], timeout=120)
    chips_keep = out_dir / "chips-mac"
    chips_report = run_json_script("chips.py", ["--keep", str(chips_keep)], timeout=600)
    write_json(out_dir / "chips-mac.json", chips_report)

    summary = {
        "ok": True,
        "kind": "mac",
        "target": ARM,
        "processor": chips_report[ARM]["processor"],
        "os": chips_report[ARM]["os"],
        **git_info,
        **meta,
        **provenance(TOOL),
        "rust_tests": rust_inv,
        "python_tests": py_inv,
        "historical_receipts_verified": historical_receipts,
        "scene_smoke": scene,
        "phase5_live": p5,
        "norms": {k: norms_report[k] for k in ("cases", "steps", "counts", "input_sha256", "results_sha256", "source_id", "native")},
        "allocations": {
            "growth_points": alloc_report["growth_points"],
            "rows": [(r["case"], r["exit"], r["outcome"], r["fail_at"], r["live"]) for r in alloc_report["programs"]],
        },
        "host": {"O0": host_report["0"], "O2": host_report["2"]},
        "values_and_storage": {
            "value_cases": sum(values_report["reference_cases"].values()),
            "storage_cases": 183,
            "value_verdicts": values_report["reference_verdicts"],
            "storage_verdicts": storage_report["reference_verdicts"],
            "value_modes": values_report["native_comparisons"],
            "storage_modes": storage_report["mac_comparisons"],
            "exact_words": storage_report["exact"]["words"],
            "extra_word_rejected": storage_report["extra_word_rejected"],
            "leak_checks": values_report["leak_checks"],
        },
        "stress": {
            "modules_loaded": stress_report["modules"]["loaded"],
            "recovered_sum": stress_report["modules"]["recovered_sum"],
            "optimized_matches": stress_report["numbers"]["optimized_matches"],
            "max_unit_length_error": stress_report["numbers"]["max_unit_length_error"],
        },
        "launcher_recovered": launcher_report["recovered"],
        "incremental_p50_ns": inc_report["alternating_leaf_checks"]["p50_ns"],
        "incremental_p95_ns": inc_report["alternating_leaf_checks"]["p95_ns"],
        "iteration_direct_p50_ns": iter_report["conditions"]["direct_check"]["p50_ns"],
        "hardening_publication_count": len(hard_report["publication"]),
        "agents_order_checks": len(agents_report["test_guided_order_checks"]),
        "chips": {
            "planned_cases": chips_report[ARM]["planned_cases"],
            "compiler_cases": chips_report[ARM]["compiler_cases"],
            "lf_records": chips_report[ARM]["lf_records"],
            "decoders": [r["result"] for r in chips_report[ARM]["runs"] if r["binary"].startswith("decoder")],
            "non_decoder_sha256": sha(
                json.dumps(extract_non_decoder_runs(chips_report, ARM), sort_keys=True, separators=(",", ":")).encode()
            ),
            "scene_bytes": chips_report[ARM]["file_bytes"]["scene_main2"],
            "compiler_bytes": chips_report[ARM]["file_bytes"]["pepola"],
        },
    }
    write_json(out_dir / "summary-mac-arm64.json", summary)
    print(json.dumps({"ok": True, "summary": str(out_dir / "summary-mac-arm64.json")}))


def verify_m4_repeat_pair(receipt_a: dict, receipt_b: dict):
    """Strict Phase 4 audit item M4 check for hosted Windows A vs Windows B independent replay."""
    for label, rec in (("A", receipt_a), ("B", receipt_b)):
        require(rec.get("ok") is True and rec.get("hosted") is True and rec.get("cleaned") is True, f"invalid receipt {label}")
        require(rec.get("lf_records") == 102 and len(rec.get("runs", [])) == 102, f"incomplete runs {label}")
        binding_input = json.dumps(
            {
                "label": rec["label"],
                "challenge_nonce": rec["challenge_nonce"],
                "bundle_sha256": rec["bundle_sha256"],
                "run_id": rec["run_id"],
                "run_attempt": rec["run_attempt"],
                "job_name": rec["job_name"],
                "runner_name": rec["runner_name"],
                "parent_pid": rec["parent_pid"],
                "child_pids_sha256": rec["child_pids_sha256"],
                "runs_sha256": sha(json.dumps(rec["runs"], sort_keys=True, separators=(",", ":")).encode()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        require(sha(binding_input) == rec["challenge_binding_sha256"], f"challenge binding tampered in {label}")

    require(receipt_a["bundle_sha256"] == receipt_b["bundle_sha256"], "bundle_sha256 differs between A and B")
    require(receipt_a["plan_sha256"] == receipt_b["plan_sha256"], "plan_sha256 differs between A and B")
    require(same(receipt_a["files"], receipt_b["files"]), "38-file hashes differ between A and B")
    require(receipt_a["label"] == "windows-a" and receipt_b["label"] == "windows-b", "wrong A/B labels")
    require(receipt_a["job_name"] != receipt_b["job_name"] or not receipt_a["github_actions"], "A and B must be distinct jobs")
    require(receipt_a["challenge_nonce"] != receipt_b["challenge_nonce"], "reused challenge nonce")
    require(receipt_a["challenge_binding_sha256"] != receipt_b["challenge_binding_sha256"], "copied challenge binding")
    require(receipt_a["child_pids_sha256"] != receipt_b["child_pids_sha256"], "identical child process PIDs (copied receipt)")

    # Deterministic answers must match on all 100 non-decoder runs; live observations must differ!
    dec_a, dec_b = [], []
    for ra, rb in zip(receipt_a["runs"], receipt_b["runs"], strict=True):
        require(ra["index"] == rb["index"] and ra["binary"] == rb["binary"] and ra["exit"] == rb["exit"], "case identity mismatch")
        if ra["binary"].startswith("decoder"):
            verify_decoder(ra["result"], INTEL, hosted=True)
            verify_decoder(rb["result"], INTEL, hosted=True)
            dec_a.append(ra["result"])
            dec_b.append(rb["result"])
        else:
            require(same(ra["result"], rb["result"]), ("deterministic mismatch", ra["index"], ra, rb))
    require(len(dec_a) == 2 and not same(dec_a, dec_b), "identical decoder observations (suspected copied receipt)")


def run_m4_negative_self_tests(receipt_a: dict, receipt_b: dict):
    """Prove M4 verifier rejects copied, whitespace/timestamp-tweaked, and relabeled receipts."""
    # 1. Exact copy of A as B
    copy_exact = json.loads(json.dumps(receipt_a))
    # 2. Whitespace/timestamp tweak only
    copy_ts = json.loads(json.dumps(receipt_a))
    copy_ts["started_utc"] = "2099-01-01T00:00:00Z"
    copy_ts["finished_utc"] = "2099-01-01T00:00:01Z"
    # 3. Relabeled A pretending to be B with fresh nonce & job_name but copied runs/PIDs
    copy_relabeled = json.loads(json.dumps(receipt_a))
    copy_relabeled["label"] = "windows-b"
    copy_relabeled["job_name"] = "windows-b"
    copy_relabeled["challenge_nonce"] = secrets.token_hex(32)
    # Recompute binding hash as an attacker might try, still keeping copied runs & PIDs
    copy_relabeled["challenge_binding_sha256"] = sha(
        json.dumps(
            {
                "label": copy_relabeled["label"],
                "challenge_nonce": copy_relabeled["challenge_nonce"],
                "bundle_sha256": copy_relabeled["bundle_sha256"],
                "run_id": copy_relabeled["run_id"],
                "run_attempt": copy_relabeled["run_attempt"],
                "job_name": copy_relabeled["job_name"],
                "runner_name": copy_relabeled["runner_name"],
                "parent_pid": copy_relabeled["parent_pid"],
                "child_pids_sha256": copy_relabeled["child_pids_sha256"],
                "runs_sha256": sha(json.dumps(copy_relabeled["runs"], sort_keys=True, separators=(",", ":")).encode()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    rejected = {}
    for name, fake in (
        ("copied_exact", copy_exact),
        ("timestamp_only_change", copy_ts),
        ("relabeled_copied_observations", copy_relabeled),
    ):
        try:
            verify_m4_repeat_pair(receipt_a, fake)
        except ValueError as exc:
            rejected[name] = str(exc)
        else:
            raise ValueError(f"M4 verifier failed to reject {name}")
    # Also verify genuine pair succeeds
    verify_m4_repeat_pair(receipt_a, receipt_b)
    return rejected


def find_single(root: Path, filename: str) -> Path:
    matches = sorted(root.rglob(filename))
    require(len(matches) == 1, f"expected exactly 1 {filename} under {root}, found {len(matches)}: {matches}")
    return matches[0]


def compare_final_cmd(args):
    conclusions = strict_json(args.conclusions.encode("utf-8"))
    required_jobs = ("linux", "windows_a", "windows_b", "site")
    for job in required_jobs:
        require(conclusions.get(job) == "success", f"required job {job} did not succeed: {conclusions}")

    art = args.artifacts.resolve()
    arm_gcc = strict_json(find_single(art, "summary-linux-linux-arm64-gcc.json").read_bytes())
    arm_clang = strict_json(find_single(art, "summary-linux-linux-arm64-clang.json").read_bytes())
    x64_gcc = strict_json(find_single(art, "summary-linux-linux-x86_64-gcc.json").read_bytes())
    x64_clang = strict_json(find_single(art, "summary-linux-linux-x86_64-clang.json").read_bytes())
    win_a = strict_json(find_single(art, "summary-windows-a.json").read_bytes())
    win_b = strict_json(find_single(art, "summary-windows-b.json").read_bytes())
    rec_a = strict_json(find_single(art, "run-a-receipt.json").read_bytes())
    rec_b = strict_json(find_single(art, "run-b-receipt.json").read_bytes())
    site = strict_json(find_single(art, "site-browser-report.json").read_bytes())

    all_reports = [arm_gcc, arm_clang, x64_gcc, x64_clang, win_a, win_b, site]
    if args.mac_summary:
        mac = strict_json(args.mac_summary.resolve().read_bytes())
        all_reports.append(mac)
    else:
        mac = None

    commits = {r["commit_sha"] for r in all_reports}
    manifests = {r["inputs_manifest_sha256"] for r in all_reports}
    require(len(commits) == 1 and len(manifests) == 1, ("mixed commits or manifests", commits, manifests))
    require(all(r.get("ok") is True for r in all_reports), "non-ok report")

    # M4 independent Windows repeat check + live negative self-tests
    m4_negatives = run_m4_negative_self_tests(rec_a, rec_b)

    # Cross-platform semantic parity checks
    full_hosts = [arm_gcc, x64_gcc, win_a] + ([mac] if mac else [])
    all_chips = [arm_gcc, arm_clang, x64_gcc, x64_clang, win_a, win_b] + ([mac] if mac else [])

    # 1. Exact vector lengths (32,768 cases) across all compiler passes
    norm_hosts = [arm_gcc, arm_clang, x64_gcc, x64_clang, win_a] + ([mac] if mac else [])
    for key in ("cases", "steps", "counts", "input_sha256", "results_sha256", "source_id"):
        vals = {json.dumps(r["norms"][key], sort_keys=True) for r in norm_hosts}
        require(len(vals) == 1, (f"norms.{key} diverged", vals))
    require(arm_gcc["norms"]["cases"] == 32768 and arm_gcc["norms"]["counts"] == {"finite": 28707, "overflow": 4061}, "norms totals")

    # 2. 102-case chips deterministic outputs (all 100 non-decoder runs) across ALL hosts + compilers + Windows B
    chip_hashes = {r["chips"]["non_decoder_sha256"] if "chips" in r else r["non_decoder_sha256"] for r in all_chips}
    require(len(chip_hashes) == 1, ("102-case non-decoder outputs diverged", chip_hashes))

    # 3. Values (1,586) + storage (183) + allocations (25) + host + stress + kit (16 builds)
    for key in ("value_cases", "storage_cases", "value_verdicts", "storage_verdicts", "exact_words"):
        vals = {json.dumps(r["values_and_storage"][key], sort_keys=True) for r in full_hosts}
        require(len(vals) == 1, (f"values_and_storage.{key} diverged", vals))
    alloc_rows = {json.dumps(r["allocations"], sort_keys=True) for r in norm_hosts}
    require(len(alloc_rows) == 1 and arm_gcc["allocations"]["growth_points"] == 16, "allocations diverged")
    host_vals = {json.dumps(r["host"], sort_keys=True) for r in norm_hosts}
    require(len(host_vals) == 1, "host.py diverged")
    py_invs = {r["python_tests"]["inventory_sha256"] for r in full_hosts}
    require(len(py_invs) == 1, ("Python companion test inventory diverged", py_invs))

    # Reconcile Rust test inventory: Mac & Linux identical; Windows omits exact 4 Unix-only tests
    unix_only = {
        "descriptor_edits_use_stream_bytes_and_keep_checked_identities",
        "malformed_command_line_encoding_precedes_typed_input_validation",
        "broken_stdout_is_a_host_error_in_both_execution_paths",
        "closed_diagnostic_pipes_return_host_errors",
    }
    linux_rust = set(arm_gcc["rust_tests"]["release"]["tests"])
    require(linux_rust == set(x64_gcc["rust_tests"]["release"]["tests"]), "Linux ARM64 vs x86_64 Rust tests differ")
    if mac:
        require(linux_rust == set(mac["rust_tests"]["release"]["tests"]), "Mac vs Linux Rust tests differ")
    win_rust = set(win_a["rust_tests"]["release"]["tests"])
    require(win_rust == linux_rust - unix_only and unix_only <= linux_rust, ("Windows Rust test reconciliation failed", linux_rust ^ win_rust))

    # Reconcile 16 kit local builds across Linux ARM64 (GCC+Clang), Linux x86-64 (GCC+Clang), Windows A
    kit_sem = lambda builds: {(b["program"], b["optimization"]): (b["source_id"], b["value"], b["steps"]) for b in builds}
    kit_sets = [
        kit_sem(r["kit"]["local_builds"])
        for r in (arm_gcc, arm_clang, x64_gcc, x64_clang, win_a)
    ]
    for ks in kit_sets[1:]:
        require(ks == kit_sets[0] and len(ks) == 16, "kit 16-build semantic mismatch across targets")

    # Verify site browser checks
    require(
        site["regular_phase5"]["alloc_result"] == "42"
        and site["regular_phase5"]["io_rejected"] == "E002"
        and site["portable_phase5"]["alloc_result"] == "42"
        and site["portable_phase5"]["io_rejected"] == "E002",
        site,
    )

    out = {
        "ok": True,
        "commit_sha": next(iter(commits)),
        "inputs_manifest_sha256": next(iter(manifests)),
        "conclusions": conclusions,
        "mac_included": mac is not None,
        "m4_repeat_verified": True,
        "m4_negative_self_tests": m4_negatives,
        "norms_results_sha256": arm_gcc["norms"]["results_sha256"],
        "chips_non_decoder_sha256": next(iter(chip_hashes)),
        "rust_tests": {
            "linux_arm64": arm_gcc["rust_tests"]["release"]["passed"],
            "linux_x86_64": x64_gcc["rust_tests"]["release"]["passed"],
            "windows_x86_64": win_a["rust_tests"]["release"]["passed"],
            "mac_arm64": mac["rust_tests"]["release"]["passed"] if mac else None,
            "windows_unix_only_omitted": sorted(unix_only),
        },
        "python_tests": arm_gcc["python_tests"]["passed"],
        "kits": {
            "linux_arm64_gcc_zip_sha256": arm_gcc["kit"]["zip_sha256"],
            "linux_x86_64_gcc_zip_sha256": x64_gcc["kit"]["zip_sha256"],
            "windows_x86_64_hosted_zip_sha256": win_a["kit"]["zip_sha256"],
        },
        "windows_bundle_sha256": win_a["chips"]["bundle_sha256"],
        "windows_a_cpu": f"{win_a['processor']} ({win_a['cpu_vendor']})",
        "windows_b_cpu": f"{win_b['processor']} ({win_b['cpu_vendor']})",
    }
    write_json(args.out.resolve(), out)
    print(json.dumps(out, indent=2, sort_keys=True))


def main():
    if not __debug__:
        raise SystemExit("Run hosted_parity.py with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lin = sub.add_parser("verify-linux")
    p_lin.add_argument("--out", type=Path, required=True)
    p_lin.add_argument("--compiler-label", choices=("gcc", "clang"), default="gcc")
    p_lin.add_argument("--skip-kit", action="store_true")

    p_wa = sub.add_parser("verify-windows-a")
    p_wa.add_argument("--out", type=Path, required=True)

    p_wb = sub.add_parser("verify-windows-b")
    p_wb.add_argument("--bundle", type=Path, required=True)
    p_wb.add_argument("--expected-sha", required=True)
    p_wb.add_argument("--out", type=Path, required=True)

    p_site = sub.add_parser("verify-site-browser")
    p_site.add_argument("--site-dir", type=Path, required=True)
    p_site.add_argument("--portable-dir", type=Path, required=True)
    p_site.add_argument("--playwright-dir", type=Path, required=True)
    p_site.add_argument("--out", type=Path, required=True)

    p_mac = sub.add_parser("verify-mac")
    p_mac.add_argument("--out", type=Path, required=True)

    p_cmp = sub.add_parser("compare-final")
    p_cmp.add_argument("--artifacts", type=Path, required=True)
    p_cmp.add_argument("--conclusions", required=True)
    p_cmp.add_argument("--out", type=Path, required=True)
    p_cmp.add_argument("--mac-summary", type=Path)

    args = parser.parse_args()
    if args.cmd == "verify-linux":
        verify_linux_cmd(args)
    elif args.cmd == "verify-windows-a":
        verify_windows_a_cmd(args)
    elif args.cmd == "verify-windows-b":
        verify_windows_b_cmd(args)
    elif args.cmd == "verify-site-browser":
        verify_site_browser_cmd(args)
    elif args.cmd == "verify-mac":
        verify_mac_cmd(args)
    elif args.cmd == "compare-final":
        compare_final_cmd(args)


if __name__ == "__main__":
    main()
