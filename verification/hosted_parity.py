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
import signal
import struct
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
from package import KIT_RESOURCES, MANIFEST, build_single_kit, catalog, quickstart, source_names  # noqa: E402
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
    "if(eq(mode,1),using_file(0,f1,res(buf_new(65536),b1,ok(div(1,0)),e3,err(e3))),"
    "if(eq(mode,2),if(cancelled(),err(io_failure(io_error(cancelled),none,0)),ok(99)),"
    "if(eq(mode,3),res(buf_new(65536),b2,let(w,edit(b2,v2,buf_push(v2,u8(7))),ok(borrow(b2,r2,buf_cap(r2)))),e4,err(io_failure(e4,none,0))),"
    "res(buf_new(1048576),b3,ok(1),e5,err(io_failure(e5,none,0)))))))\n"
)

RECOVERY_CAP_SOURCE = (
    "module rec_cap\n"
    "fn once()->result(u32,io_failure)!{io}=using_file(0,f,ok(1))\n"
    "fn main()->result(u32,io_failure)!{io}="
    "let(a1,once(),let(a2,once(),let(a3,once(),let(a4,once(),"
    "let(a5,once(),let(a6,once(),let(a7,once(),let(a8,once(),once()))))))))\n"
)

LINUX_HEAP_PROBE_C = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <malloc.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void *(*real_malloc)(size_t) = NULL;
static void *(*real_calloc)(size_t, size_t) = NULL;
static void *(*real_realloc)(void *, size_t) = NULL;
static void (*real_free)(void *) = NULL;
static int (*real_posix_memalign)(void **, size_t, size_t) = NULL;
static void *(*real_aligned_alloc)(size_t, size_t) = NULL;

static unsigned char boot_buf[65536];
static _Atomic size_t boot_off = 0;
static _Atomic int init_state = 0;

static _Atomic int64_t live_blocks = 0;
static _Atomic int64_t live_bytes = 0;
static _Atomic uint64_t total_allocs = 0;
static _Atomic uint64_t total_reallocs = 0;
static _Atomic uint64_t total_frees = 0;
static _Atomic uint64_t total_alloc_bytes = 0;
static char log_path[512];

static int in_boot(const void *p) {
    uintptr_t a = (uintptr_t)p;
    uintptr_t lo = (uintptr_t)boot_buf;
    return a >= lo && a < lo + sizeof(boot_buf);
}

static void write_i64(char *buf, size_t *pos, int64_t v) {
    char tmp[32];
    int neg = v < 0;
    uint64_t u = neg ? (uint64_t)(-v) : (uint64_t)v;
    int n = 0;
    do { tmp[n++] = (char)("0123456789"[u % 10]); u /= 10; } while (u);
    if (neg) buf[(*pos)++] = 45;
    while (n > 0) buf[(*pos)++] = tmp[--n];
}

static void append_str(char *buf, size_t *pos, const char *s) {
    while (*s) buf[(*pos)++] = *s++;
}

static void dump_snapshot(int sig) {
    (void)sig;
    int saved = errno;
    if (log_path[0]) {
        int fd = open(log_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
        if (fd >= 0) {
            char line[320];
            size_t pos = 0;
            append_str(line, &pos, "{\"live_blocks\":");
            write_i64(line, &pos, atomic_load_explicit(&live_blocks, memory_order_relaxed));
            append_str(line, &pos, ",\"live_bytes\":");
            write_i64(line, &pos, atomic_load_explicit(&live_bytes, memory_order_relaxed));
            append_str(line, &pos, ",\"total_allocs\":");
            write_i64(line, &pos, (int64_t)atomic_load_explicit(&total_allocs, memory_order_relaxed));
            append_str(line, &pos, ",\"total_reallocs\":");
            write_i64(line, &pos, (int64_t)atomic_load_explicit(&total_reallocs, memory_order_relaxed));
            append_str(line, &pos, ",\"total_frees\":");
            write_i64(line, &pos, (int64_t)atomic_load_explicit(&total_frees, memory_order_relaxed));
            append_str(line, &pos, ",\"total_alloc_bytes\":");
            write_i64(line, &pos, (int64_t)atomic_load_explicit(&total_alloc_bytes, memory_order_relaxed));
            append_str(line, &pos, "}\n");
            ssize_t unused = write(fd, line, pos);
            (void)unused;
            close(fd);
        }
    }
    errno = saved;
}

static void ensure_init(void) {
    int st = atomic_load_explicit(&init_state, memory_order_acquire);
    if (st == 2) return;
    int expected = 0;
    if (atomic_compare_exchange_strong(&init_state, &expected, 1)) {
        real_malloc = dlsym(RTLD_NEXT, "malloc");
        real_calloc = dlsym(RTLD_NEXT, "calloc");
        real_realloc = dlsym(RTLD_NEXT, "realloc");
        real_free = dlsym(RTLD_NEXT, "free");
        real_posix_memalign = dlsym(RTLD_NEXT, "posix_memalign");
        real_aligned_alloc = dlsym(RTLD_NEXT, "aligned_alloc");
        const char *path = getenv("PEPOLA_HEAP_LOG");
        if (path && path[0] && strlen(path) < sizeof(log_path)) {
            strcpy(log_path, path);
        }
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = dump_snapshot;
        sa.sa_flags = SA_RESTART;
        sigaction(SIGUSR1, &sa, NULL);
        atomic_store_explicit(&init_state, 2, memory_order_release);
    } else {
        while (atomic_load_explicit(&init_state, memory_order_acquire) != 2) {}
    }
}

__attribute__((constructor))
static void probe_ctor(void) { ensure_init(); }

void *malloc(size_t sz) {
    ensure_init();
    void *p = real_malloc(sz);
    if (p) {
        size_t u = malloc_usable_size(p);
        atomic_fetch_add_explicit(&live_blocks, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&live_bytes, (int64_t)u, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_allocs, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_alloc_bytes, (uint64_t)u, memory_order_relaxed);
    }
    return p;
}

void *calloc(size_t n, size_t sz) {
    if (atomic_load_explicit(&init_state, memory_order_acquire) != 2) {
        size_t total = n * sz;
        size_t aligned = (total + 15) & ~(size_t)15;
        size_t off = atomic_fetch_add(&boot_off, aligned);
        if (off + aligned <= sizeof(boot_buf)) return boot_buf + off;
        return NULL;
    }
    void *p = real_calloc(n, sz);
    if (p) {
        size_t u = malloc_usable_size(p);
        atomic_fetch_add_explicit(&live_blocks, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&live_bytes, (int64_t)u, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_allocs, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_alloc_bytes, (uint64_t)u, memory_order_relaxed);
    }
    return p;
}

void *realloc(void *ptr, size_t sz) {
    ensure_init();
    if (in_boot(ptr)) return NULL;
    size_t old_u = ptr ? malloc_usable_size(ptr) : 0;
    void *p = real_realloc(ptr, sz);
    if (p) {
        size_t new_u = malloc_usable_size(p);
        if (ptr) {
            atomic_fetch_add_explicit(&live_bytes, (int64_t)new_u - (int64_t)old_u, memory_order_relaxed);
            atomic_fetch_add_explicit(&total_reallocs, 1, memory_order_relaxed);
        } else {
            atomic_fetch_add_explicit(&live_blocks, 1, memory_order_relaxed);
            atomic_fetch_add_explicit(&live_bytes, (int64_t)new_u, memory_order_relaxed);
            atomic_fetch_add_explicit(&total_allocs, 1, memory_order_relaxed);
        }
        atomic_fetch_add_explicit(&total_alloc_bytes, (uint64_t)new_u, memory_order_relaxed);
    } else if (ptr && sz == 0) {
        atomic_fetch_sub_explicit(&live_blocks, 1, memory_order_relaxed);
        atomic_fetch_sub_explicit(&live_bytes, (int64_t)old_u, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_frees, 1, memory_order_relaxed);
    }
    return p;
}

int posix_memalign(void **memptr, size_t align, size_t sz) {
    ensure_init();
    int rc = real_posix_memalign(memptr, align, sz);
    if (rc == 0 && *memptr) {
        size_t u = malloc_usable_size(*memptr);
        atomic_fetch_add_explicit(&live_blocks, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&live_bytes, (int64_t)u, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_allocs, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_alloc_bytes, (uint64_t)u, memory_order_relaxed);
    }
    return rc;
}

void *aligned_alloc(size_t align, size_t sz) {
    ensure_init();
    void *p = real_aligned_alloc(align, sz);
    if (p) {
        size_t u = malloc_usable_size(p);
        atomic_fetch_add_explicit(&live_blocks, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&live_bytes, (int64_t)u, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_allocs, 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&total_alloc_bytes, (uint64_t)u, memory_order_relaxed);
    }
    return p;
}

void free(void *ptr) {
    if (!ptr || in_boot(ptr)) return;
    ensure_init();
    size_t old_u = malloc_usable_size(ptr);
    real_free(ptr);
    atomic_fetch_sub_explicit(&live_blocks, 1, memory_order_relaxed);
    atomic_fetch_sub_explicit(&live_bytes, (int64_t)old_u, memory_order_relaxed);
    atomic_fetch_add_explicit(&total_frees, 1, memory_order_relaxed);
}
"""

WIN_HEAP_PROBE_C = r"""
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <tlhelp32.h>
#include <psapi.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: win_heap_probe <pid>\n");
        return 2;
    }
    unsigned long pid_ul = strtoul(argv[1], NULL, 10);
    if (pid_ul == 0) {
        fprintf(stderr, "invalid pid\n");
        return 2;
    }
    DWORD pid = (DWORD)pid_ul;
    HANDLE hProc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, FALSE, pid);
    uint64_t private_bytes = 0;
    uint64_t working_set = 0;
    if (hProc) {
        PROCESS_MEMORY_COUNTERS_EX pmc;
        pmc.cb = sizeof(pmc);
        if (GetProcessMemoryInfo(hProc, (PROCESS_MEMORY_COUNTERS *)&pmc, sizeof(pmc))) {
            private_bytes = (uint64_t)pmc.PrivateUsage;
            working_set = (uint64_t)pmc.WorkingSetSize;
        }
        CloseHandle(hProc);
    }

    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPHEAPLIST, pid);
    if (snap == INVALID_HANDLE_VALUE) {
        fprintf(stderr, "CreateToolhelp32Snapshot failed: %lu\n", (unsigned long)GetLastError());
        return 1;
    }

    uint64_t heaps = 0;
    uint64_t live_blocks = 0;
    uint64_t live_bytes = 0;
    uint64_t free_blocks = 0;
    uint64_t free_bytes = 0;

    HEAPLIST32 hl;
    hl.dwSize = sizeof(hl);
    if (!Heap32ListFirst(snap, &hl)) {
        DWORD err = GetLastError();
        CloseHandle(snap);
        fprintf(stderr, "Heap32ListFirst failed: %lu\n", (unsigned long)err);
        return 1;
    }
    do {
        heaps += 1;
        HEAPENTRY32 he;
        he.dwSize = sizeof(he);
        if (Heap32First(&he, pid, hl.th32HeapID)) {
            do {
                if (he.dwFlags & LF32_FREE) {
                    free_blocks += 1;
                    free_bytes += (uint64_t)he.dwBlockSize;
                } else {
                    live_blocks += 1;
                    live_bytes += (uint64_t)he.dwBlockSize;
                }
            } while (Heap32Next(&he));
        }
    } while (Heap32ListNext(snap, &hl));
    CloseHandle(snap);

    printf(
        "{\"heaps\":%llu,\"live_blocks\":%llu,\"live_bytes\":%llu,"
        "\"free_blocks\":%llu,\"free_bytes\":%llu,"
        "\"private_bytes\":%llu,\"working_set_bytes\":%llu}\n",
        (unsigned long long)heaps,
        (unsigned long long)live_blocks,
        (unsigned long long)live_bytes,
        (unsigned long long)free_blocks,
        (unsigned long long)free_bytes,
        (unsigned long long)private_bytes,
        (unsigned long long)working_set
    );
    return 0;
}
"""

FAKE_ZIG_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    const char *sample = getenv("SAMPLE");
    const char *dest = NULL;
    for (int i = 1; i + 1 < argc; i++) {
        if (strcmp(argv[i], "-o") == 0) {
            dest = argv[i + 1];
        }
    }
    if (!sample || !dest) {
        fprintf(stderr, "fake_zig: missing SAMPLE or -o\n");
        return 1;
    }
    FILE *in = fopen(sample, "rb");
    if (!in) {
        fprintf(stderr, "fake_zig: cannot open SAMPLE\n");
        return 1;
    }
    FILE *out = fopen(dest, "wb");
    if (!out) {
        fclose(in);
        fprintf(stderr, "fake_zig: cannot open dest\n");
        return 1;
    }
    unsigned char buf[65536];
    size_t n;
    while ((n = fread(buf, 1, sizeof(buf), in)) > 0) {
        if (fwrite(buf, 1, n, out) != n) {
            fclose(in);
            fclose(out);
            return 1;
        }
    }
    fclose(in);
    if (fclose(out) != 0) {
        return 1;
    }
    return 0;
}
"""

RECOVERY_OWNERSHIP_EXPLANATION = (
    "Within one execution, close_uncertain consumes the file slot without retrying close and "
    "transfers its ID into a pre-reserved recovery vector counted against MAX_RECOVERY=8 so "
    "concurrent open-file capacity cannot exceed 8. Across session requests, each run executes "
    "with a fresh stack-owned ResourceRuntime dropped at request exit (and traps or L001 run "
    "supervisor_reclaim_after_abort after diagnostic finalization), so neither OS handles nor "
    "heap allocations accumulate across requests."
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


def summarize_iteration(iter_report: dict):
    require(
        iter_report.get("baseline_sha256")
        == "1d843e6cb31568047407b7fffa22af749347acdabcd6e826bb7978dfdbef6467",
        "unexpected iteration.py baseline_sha256",
    )
    conditions = {}
    for cond in ("check", "reject", "run", "direct_check"):
        row = iter_report["conditions"][cond]
        require(
            row["runs"] == 1000
            and row["failures"] == 0
            and isinstance(row["p50_ns"], int)
            and row["p50_ns"] > 0
            and isinstance(row["p95_ns"], int)
            and row["p95_ns"] > 0,
            (cond, row),
        )
        conditions[cond] = {
            k: row[k] for k in ("runs", "failures", "p50_ns", "p95_ns", "p99_ns", "max_ns")
        }
    return {
        "baseline_sha256": iter_report["baseline_sha256"],
        "conditions": conditions,
    }


def normalize_incremental(inc_report: dict):
    sess = []
    for row in inc_report["session"]:
        clean = {k: v for k, v in row.items() if k != "fresh_and_cached_mode"}
        sess.append(clean)
    payload = {"session": sess, "fallback": inc_report["fallback"]}
    return {
        "session_cases": len(sess),
        "fallback_cases": len(inc_report["fallback"]),
        "cases_sha256": sha(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")),
        "p50_ns": inc_report["alternating_leaf_checks"]["p50_ns"],
        "p95_ns": inc_report["alternating_leaf_checks"]["p95_ns"],
    }


def check_phase5_live_and_session(tool: Path, target: str):
    """Run Phase 5 real-file/fixture parity, recovery-cap proof, and live session FD/handle + heap checks."""
    suffix = ".exe" if target == INTEL else ""
    with tempfile.TemporaryDirectory(prefix="pepola-p5-live ") as td:
        work = Path(td)
        spaced = work / "dir with spaces"
        spaced.mkdir()
        src = work / "sum4.pep"
        src.write_text(SUM4_SOURCE, encoding="utf-8", newline="\n")
        data_file = spaced / "café-测试.bin"
        data_file.write_bytes(bytes([1, 2, 3, 4, 5]))
        empty_file = spaced / "empty.bin"
        empty_file.write_bytes(b"")
        dbl_fix = work / "double.fix"
        dbl_fix.write_text(
            "slot=0\nbytes_hex=01020304\nread_error=read_failed\nclose_error=close_failed\n",
            encoding="utf-8",
            newline="\n",
        )
        uncertain_fix = work / "uncertain.fix"
        uncertain_fix.write_text(
            "slot=0\nbytes_hex=01020304\nclose_uncertain=1\n", encoding="utf-8", newline="\n"
        )
        cancel_fix = work / "cancel.fix"
        cancel_fix.write_text(
            "cancel=1\nslot=0\nbytes_hex=01020304\n", encoding="utf-8", newline="\n"
        )
        ok_fix = work / "ok.fix"
        ok_fix.write_text("slot=0\nbytes_hex=0102030405\n", encoding="utf-8", newline="\n")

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

        # Verify standalone retained recovery ownership up to MAX_RECOVERY=8 in interpreter & native O0/O2
        rec_src = work / "recovery_cap.pep"
        rec_src.write_text(RECOVERY_CAP_SOURCE, encoding="utf-8", newline="\n")
        rec_i = checked_cmd(
            [tool, "run", rec_src, "--json", "--resource-trace", "--io-fixture", str(uncertain_fix)]
        )
        rec_j = strict_json(rec_i.stdout)
        require(rec_j["value"] == "err(io_failure(io_error(quota_exceeded),none,0))", rec_j)
        rec_events = [strict_json(ln) for ln in rec_i.stderr.splitlines()]
        transfers = [e["recovery_live"] for e in rec_events if e.get("event") == "recovery_transfer"]
        require(
            transfers == [1, 2, 3, 4, 5, 6, 7, 8]
            and any(
                e.get("event") == "file_open_fail" and e.get("error") == "quota_exceeded"
                for e in rec_events
            ),
            rec_events,
        )
        for opt in ("0", "2"):
            rec_exe = work / f"rec_cap-O{opt}{suffix}"
            checked_cmd([tool, "build", rec_src, "--opt", opt, "-o", rec_exe, "--json"])
            image(rec_exe, target)
            rec_n = checked_cmd([rec_exe, "--json", "--resource-trace", "--io-fixture", str(uncertain_fix)])
            rec_nj = strict_json(rec_n.stdout)
            require(rec_nj["value"] == rec_j["value"] and rec_nj["steps"] == rec_j["steps"], (opt, rec_nj))
            require(rec_n.stderr == rec_i.stderr, (opt, "recovery_cap trace mismatch"))

        # Test immediate delete + recreate after release
        data_file.unlink()
        data_file.write_bytes(bytes([2, 3, 4, 5, 6]))
        reopen = strict_json(checked_cmd([exes["2"], "--json", "--read-file", f"0={data_file}", "0"]).stdout)
        require(reopen["value"] == "ok(14)", reopen)
        if reparse_mode == "ntfs_junction":
            reparse_path.rmdir()
        else:
            reparse_path.unlink()

        # Prepare OS-specific live heap measurement instrumentation
        # Note: glibc ld.so splits LD_PRELOAD on spaces/colons, so keep probe files in a no-space dir.
        probe_td = tempfile.TemporaryDirectory(prefix="pepola-heap-probe-")
        probe_dir = Path(probe_td.name)
        sess_env = dict(os.environ)
        heap_log = probe_dir / "linux_heap.jsonl"
        win_probe = probe_dir / "win_heap_probe.exe"
        if target in LINUX_TARGETS:
            probe_c = probe_dir / "heap_probe.c"
            probe_so = probe_dir / "libheap_probe.so"
            probe_c.write_text(LINUX_HEAP_PROBE_C, encoding="utf-8", newline="\n")
            checked_cmd(
                ["cc", "-std=c11", "-O2", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", probe_c, "-o", probe_so, "-ldl"]
            )
            sess_env["LD_PRELOAD"] = str(probe_so.resolve())
            sess_env["PEPOLA_HEAP_LOG"] = str(heap_log.resolve())
        elif target == INTEL:
            probe_c = probe_dir / "win_heap_probe.c"
            probe_c.write_text(WIN_HEAP_PROBE_C, encoding="utf-8", newline="\n")
            zig_path = Path(zig()).resolve(strict=True)
            checked_cmd(
                [
                    zig_path,
                    "cc",
                    "-target",
                    "x86_64-windows-gnu",
                    "-std=c11",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    probe_c,
                    "-lpsapi",
                    "-o",
                    win_probe,
                ]
            )
            image(win_probe, INTEL)

        # Live open-session resource reclamation + OS descriptor/handle AND live heap measurement
        sess_src = work / "sess.pep"
        sess_src.write_text(SESSION_PHASE5_SOURCE, encoding="utf-8", newline="\n")
        proc = subprocess.Popen(
            [str(tool), "session", str(sess_src)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=sess_env,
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

        linux_snap_index = 0

        def measure_live_snapshot():
            nonlocal linux_snap_index
            if target == INTEL:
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
                    handles = int(count.value)
                finally:
                    kernel32.CloseHandle(h)
                hp = strict_json(checked_cmd([win_probe, str(proc.pid)], timeout=30).stdout)
                require(hp["heaps"] >= 1 and hp["live_blocks"] > 0 and hp["live_bytes"] > 0, hp)
                return {"handles": handles, **hp}
            if target in LINUX_TARGETS:
                fds = len(list(Path(f"/proc/{proc.pid}/fd").iterdir()))
                linux_snap_index += 1
                os.kill(proc.pid, signal.SIGUSR1)
                snap = None
                for _ in range(300):
                    if heap_log.exists():
                        lines = heap_log.read_text(encoding="utf-8").splitlines()
                        if len(lines) >= linux_snap_index:
                            snap = strict_json(lines[linux_snap_index - 1].encode("utf-8"))
                            break
                    time.sleep(0.005)
                require(snap is not None, "timed out waiting for Linux LD_PRELOAD heap snapshot")
                require(
                    snap["live_blocks"] > 0
                    and snap["live_bytes"] > 0
                    and snap["total_allocs"] - snap["total_frees"] == snap["live_blocks"],
                    snap,
                )
                return {"handles": fds, **snap}
            if target == ARM:
                lsof = checked_cmd(["/usr/sbin/lsof", "-n", "-P", "-a", "-p", str(proc.pid), "-F", "f"], timeout=30)
                fds = len(
                    [ln for ln in lsof.stdout.decode("utf-8", errors="replace").splitlines() if re.fullmatch(r"f\d+", ln)]
                )
                require(fds >= 3, f"unexpected macOS lsof FD count: {fds}")
                heap_out = checked_cmd(["/usr/bin/heap", "-s", str(proc.pid)], timeout=30).stdout.decode(
                    "utf-8", errors="replace"
                )
                m = re.search(r"^All zones:\s+(\d+)\s+nodes\s+\((\d+)\s+bytes\)", heap_out, re.M)
                require(m is not None, f"could not parse macOS /usr/bin/heap output: {heap_out[:400]}")
                live_blocks = int(m.group(1))
                live_bytes = int(m.group(2))
                require(live_blocks > 0 and live_bytes > 0, (live_blocks, live_bytes))
                return {"handles": fds, "live_blocks": live_blocks, "live_bytes": live_bytes}
            raise ValueError(f"unsupported target for live snapshot: {target}")

        mac_leaks_verified = None
        try:
            # Verify --trace and --resource-trace are rejected in session
            for flag in ("--trace", "--resource-trace"):
                bad = ask("run", flag, "0")
                require(bad["exit"] == 2 and bad["code"] == "usage", bad)

            # 10 mixed request kinds including 64 KiB owned buffers, real files, errors, close_uncertain, cancel, quota, trap abort, L001 abort
            mix = [
                (["run", "--read-file", f"0={data_file}", "0"], 0, "ok(14)"),
                (["run", "--read-file", f"0={empty_file}", "0"], 0, "ok(0)"),
                (["run", "--read-file", f"0={work / 'missing.bin'}", "0"], 0, "err(io_failure(io_error(open_failed),none,0))"),
                (["run", "--io-fixture", str(dbl_fix), "0"], 0, "err(io_failure(io_error(read_failed),some(io_error(close_failed)),0))"),
                (["run", "--io-fixture", str(uncertain_fix), "0"], 0, "err(io_failure(io_error(close_uncertain),none,0))"),
                (["run", "--io-fixture", str(cancel_fix), "2"], 0, "err(io_failure(io_error(cancelled),none,0))"),
                (["run", "--max-bytes", "64", "4"], 0, "err(io_failure(io_error(quota_exceeded),none,0))"),
                (["run", "3"], 0, "ok(65536)"),
                (["run", "--read-file", f"0={data_file}", "1"], 3, "trap.divide_zero"),
                (["run", "--fuel", "12", "--read-file", f"0={data_file}", "0"], 4, "L001"),
            ]

            def run_cycles(cycles):
                count = 0
                for _ in range(cycles):
                    for req_args, exp_exit, exp_out in mix:
                        rep = ask(*req_args)
                        key = "value" if exp_exit == 0 else "code"
                        require(rep["exit"] == exp_exit and rep[key] == exp_out, (count, rep))
                        if exp_exit in (3, 4):
                            require(rep.get("aborted") is True and len(rep.get("aborted_identities", [])) >= 1, rep)
                        count += 1
                return count

            # Warm-up (3 full cycles = 30 requests covering all 10 shapes, warming OS allocator / Win32 LFH)
            warmup_reqs = run_cycles(3)
            snap_warmup = measure_live_snapshot()

            # Wave 1 (3 full cycles = 30 requests, 6 x 64 KiB = 393,216 B of Phase 5 buffers)
            wave1_reqs = run_cycles(3)
            snap_wave1 = measure_live_snapshot()

            # Wave 2 (3 full cycles = 30 more requests, another 393,216 B -> 786,432 B cumulative)
            wave2_reqs = run_cycles(3)
            final_ok = ask("run", "--read-file", f"0={data_file}", "0")
            require(final_ok["exit"] == 0 and final_ok["value"] == "ok(14)", final_ok)
            snap_wave2 = measure_live_snapshot()

            # Verify zero FD/handle leaks across both waves
            require(
                snap_wave1["handles"] <= snap_warmup["handles"]
                and snap_wave2["handles"] <= snap_warmup["handles"],
                f"session leaked OS handles/FDs: warmup={snap_warmup}, wave1={snap_wave1}, wave2={snap_wave2}",
            )

            # Verify live heap allocations stay flat/bounded across >786 KiB of Phase 5 buffer churn
            max_byte_drift = 16384 if target == INTEL else 4096
            max_block_drift = 32 if target == INTEL else 16
            require(
                snap_wave1["live_bytes"] <= snap_warmup["live_bytes"] + max_byte_drift
                and snap_wave2["live_bytes"] <= snap_warmup["live_bytes"] + max_byte_drift
                and snap_wave2["live_bytes"] <= snap_wave1["live_bytes"] + max_byte_drift
                and snap_wave1["live_blocks"] <= snap_warmup["live_blocks"] + max_block_drift
                and snap_wave2["live_blocks"] <= snap_warmup["live_blocks"] + max_block_drift
                and snap_wave2["live_blocks"] <= snap_wave1["live_blocks"] + max_block_drift,
                f"session leaked live heap allocations: warmup={snap_warmup}, wave1={snap_wave1}, wave2={snap_wave2}",
            )
            if target in LINUX_TARGETS:
                allocated_delta = snap_wave2["total_alloc_bytes"] - snap_warmup["total_alloc_bytes"]
                require(
                    allocated_delta >= 1_000_000,
                    f"expected >1 MB cumulative Linux heap allocations across waves, got {allocated_delta}",
                )
            if target == ARM:
                leaks_p = checked_cmd(["/usr/bin/leaks", "-q", str(proc.pid)], timeout=30)
                leaks_txt = leaks_p.stdout.decode("utf-8", errors="replace")
                require(": 0 leaks for 0 total leaked bytes." in leaks_txt, leaks_txt)
                mac_leaks_verified = True

            proc.stdin.write(b"quit\n")
            proc.stdin.flush()
            proc.stdin.close()
            proc.wait(timeout=10)
            require(proc.returncode == 0, f"session quit rc={proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            probe_td.cleanup()

        handle_metric = (
            "GetProcessHandleCount"
            if target == INTEL
            else "/proc/pid/fd"
            if target in LINUX_TARGETS
            else "/usr/sbin/lsof"
        )
        heap_metric = (
            "Win32 Toolhelp32 Heap32 walk + GetProcessMemoryInfo"
            if target == INTEL
            else "LD_PRELOAD glibc malloc_usable_size interposer"
            if target in LINUX_TARGETS
            else "/usr/bin/heap -s + /usr/bin/leaks -q"
        )
        return {
            "cases_checked": len(cases),
            "reparse_mode": reparse_mode,
            "delete_and_reopen_ok": True,
            "session_warmup_requests": warmup_reqs,
            "session_mixed_requests": wave1_reqs + wave2_reqs + 1,
            "phase5_64k_buffer_bytes_after_warmup": 12 * 65536,
            "handle_metric": handle_metric,
            "handles_before": snap_warmup["handles"],
            "handles_after": snap_wave2["handles"],
            "heap_metric": heap_metric,
            "live_blocks_before": snap_warmup["live_blocks"],
            "live_blocks_after": snap_wave2["live_blocks"],
            "live_bytes_before": snap_warmup["live_bytes"],
            "live_bytes_after": snap_wave2["live_bytes"],
            "mac_live_leaks_zero": mac_leaks_verified,
            "snapshots": {
                "after_warmup": snap_warmup,
                "after_wave1": snap_wave1,
                "after_wave2": snap_wave2,
            },
            "recovery_ownership": {
                "max_recovery_slots": 8,
                "standalone_capacity_exhaustion_verified": True,
                "close_uncertain_session_requests": 6,
                "explanation": RECOVERY_OWNERSHIP_EXPLANATION,
            },
        }


def check_windows_executable_rejection(tool: Path, zig_path: Path):
    """Directly test Windows PE32+ executable rejection: wrong arch, truncated PE, DLL, ELF, text, empty."""
    with tempfile.TemporaryDirectory(prefix="pepola-win-pub-reject ") as td:
        work = Path(td)
        src = work / "smoke.pep"
        src.write_text("module smoke\nfn main()->u32!{}=42\n", encoding="utf-8", newline="\n")

        # 1. Control: genuine valid PE32+ executable passes image() and runs
        valid_exe = work / "valid.exe"
        checked_cmd([tool, "build", src, "--target", INTEL, "-o", valid_exe, "--json"])
        image(valid_exe, INTEL)
        require(strict_json(checked_cmd([valid_exe, "--json"]).stdout)["value"] == "42", "valid PE control")
        pe = valid_exe.read_bytes()
        pe_off = struct.unpack_from("<I", pe, 60)[0]

        # 2. Build fake-zig.exe shim and genuine wrong-arch / DLL / ELF fixtures with Zig 0.15.2
        fake_zig_c = work / "fake_zig.c"
        fake_zig_c.write_text(FAKE_ZIG_C, encoding="utf-8", newline="\n")
        fake_zig = work / "fake_zig.exe"
        checked_cmd(
            [
                zig_path,
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                fake_zig_c,
                "-o",
                fake_zig,
            ]
        )
        image(fake_zig, INTEL)

        stub_c = work / "stub.c"
        stub_c.write_text("int pepola_stub(void) { return 42; }\n", encoding="utf-8", newline="\n")
        main_stub_c = work / "main_stub.c"
        main_stub_c.write_text("int main(void) { return 0; }\n", encoding="utf-8", newline="\n")

        dll_path = work / "stub.dll"
        i386_path = work / "i386.exe"
        arm64_path = work / "arm64.exe"
        elf_path = work / "linux_elf"
        checked_cmd(
            [zig_path, "cc", "-target", "x86_64-windows-gnu", "-std=c11", "-g0", "-shared", stub_c, "-o", dll_path]
        )
        checked_cmd(
            [zig_path, "cc", "-target", "x86-windows-gnu", "-std=c11", "-g0", main_stub_c, "-o", i386_path]
        )
        checked_cmd(
            [zig_path, "cc", "-target", "aarch64-windows-gnu", "-std=c11", "-g0", main_stub_c, "-o", arm64_path]
        )
        checked_cmd(
            [zig_path, "cc", "-target", "x86_64-linux-gnu", "-std=c11", "-g0", main_stub_c, "-o", elf_path]
        )

        cases = [
            ("host_text", "host", b"truncated output\n"),
            ("pe_wrong_arch_i386", INTEL, i386_path.read_bytes()),
            ("pe_wrong_arch_arm64", INTEL, arm64_path.read_bytes()),
            ("pe_wrong_format_elf64", "host", elf_path.read_bytes()),
            ("pe_dll_shared_library", INTEL, dll_path.read_bytes()),
            ("pe_truncated_header", INTEL, pe[: pe_off + 44]),
            ("pe_truncated_section", INTEL, pe[:-1]),
            (
                "pe_entry_in_headers",
                INTEL,
                pe[: pe_off + 40] + (1).to_bytes(4, "little") + pe[pe_off + 44 :],
            ),
            ("pe_empty_output", INTEL, b""),
        ]

        sample = work / "sample.bin"
        env = dict(os.environ, ZIG=str(fake_zig), SAMPLE=str(sample))
        observations = {}
        for label, target_flag, data in cases:
            # Verify Python PE32+ image checker rejects both full payload and 3-byte prefix for format reason
            for candidate in (data, data[:3]):
                sample.write_bytes(candidate)
                try:
                    image(sample, INTEL)
                except ValueError as exc:
                    require("local build path" not in str(exc), (label, str(exc)))
                else:
                    raise ValueError(f"chips.image accepted invalid Windows artifact: {label}")
            sample.write_bytes(data)

            # Verify pepola.exe build rejects publication with exit 5, H001, no output, no leftover staging dir
            out_exe = work / f"attempt-{label}.exe"
            p = subprocess.run(
                [str(tool), "build", str(src), "-o", str(out_exe), "--target", target_flag, "--json"],
                env=env,
                capture_output=True,
                timeout=30,
            )
            reply = strict_json(p.stdout)
            published = out_exe.exists()
            expected_msg = (
                "compiler produced no regular output" if not data else "expected a complete"
            )
            require(
                p.returncode == 5
                and not p.stderr
                and reply.get("code") == "H001"
                and not published
                and not list(work.glob(".pepola-*"))
                and expected_msg in reply.get("message", ""),
                (label, p.returncode, reply, p.stderr[:200]),
            )
            observations[label] = {
                "target_flag": target_flag,
                "bytes": len(data),
                "image_checker_rejected": True,
                "pepola_build_exit": p.returncode,
                "pepola_build_code": reply["code"],
                "published": published,
            }
        return observations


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
        iter_summary = summarize_iteration(extra_suites["iteration"])
        inc_summary = normalize_incremental(extra_suites["incremental"])
        summary["values_and_storage"] = {
            "value_cases": sum(v["reference_cases"].values()),
            "value_cases_hashed": v["cases_hashed"],
            "value_cases_sha256": v["cases_sha256"],
            "storage_cases": 183,
            "storage_cases_hashed": st["cases_hashed"],
            "storage_cases_sha256": st["cases_sha256"],
            "value_verdicts": v["reference_verdicts"],
            "storage_verdicts": st["reference_verdicts"],
            "value_modes": v["native_comparisons"],
            "storage_modes": st["host_comparisons"],
            "exact_words": st["exact"]["words"],
            "extra_word_rejected": st["extra_word_rejected"],
            "leak_checks": v["leak_checks"],
        }
        summary["stress"] = {
            "modules": extra_suites["stress"]["modules"],
            "modules_loaded": extra_suites["stress"]["modules"]["loaded"],
            "recovered_sum": extra_suites["stress"]["modules"]["recovered_sum"],
            "seed": extra_suites["stress"]["numbers"]["seed"],
            "session_input_sha256": extra_suites["stress"]["numbers"]["session_input_sha256"],
            "results_sha256": extra_suites["stress"]["numbers"]["results_sha256"],
            "optimized_matches": extra_suites["stress"]["numbers"]["optimized_matches"],
            "entries": extra_suites["stress"]["numbers"]["entries"],
            "endpoints": extra_suites["stress"]["numbers"]["endpoints"],
            "zero_vectors": extra_suites["stress"]["numbers"]["zero_vectors"],
            "max_unit_length_error": extra_suites["stress"]["numbers"]["max_unit_length_error"],
        }
        summary["rust_tests"] = extra_suites["rust_tests"]
        summary["python_tests"] = extra_suites["python_tests"]
        summary["incremental"] = inc_summary
        summary["incremental_p50_ns"] = inc_summary["p50_ns"]
        summary["incremental_p95_ns"] = inc_summary["p95_ns"]
        summary["iteration"] = iter_summary
        summary["iteration_direct_p50_ns"] = iter_summary["conditions"]["direct_check"]["p50_ns"]
        summary["iteration_direct_p95_ns"] = iter_summary["conditions"]["direct_check"]["p95_ns"]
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

    # 2b. Direct Windows executable rejection tests (wrong arch, truncated PE, DLL, ELF, text, empty)
    win_pub_reject = check_windows_executable_rejection(TOOL, zig_path)

    # 3. Phase 5 live OS + GetProcessHandleCount + Toolhelp32 live heap zero-leak open session
    p5 = check_phase5_live_and_session(TOOL, INTEL)

    # 4. Extended Windows harnesses (including cold-start iteration timing)
    norms_report = run_json_script("norms.py", timeout=600)
    host_report = run_json_script("host.py", timeout=600)
    alloc_report = run_json_script("allocations.py", timeout=300)
    values_report = run_json_script("values.py", timeout=900)
    storage_report = run_json_script("storage.py", timeout=900)
    require(storage_report["large_argv_sent_via_stdin"] == 12 and storage_report["windows_executed"] is True, storage_report)
    stress_report = run_json_script("stress.py", timeout=900)
    inc_report = run_json_script("incremental.py", timeout=600)
    iter_report = run_json_script("iteration.py", timeout=900)
    iter_summary = summarize_iteration(iter_report)
    inc_summary = normalize_incremental(inc_report)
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
        "windows_publication_rejection": win_pub_reject,
        "phase5_live": p5,
        "norms": {k: norms_report[k] for k in ("cases", "steps", "counts", "input_sha256", "results_sha256", "source_id", "native")},
        "allocations": {
            "growth_points": alloc_report["growth_points"],
            "rows": [(r["case"], r["exit"], r["outcome"], r["fail_at"], r["live"]) for r in alloc_report["programs"]],
        },
        "host": {"O0": host_report["0"], "O2": host_report["2"]},
        "values_and_storage": {
            "value_cases": sum(values_report["reference_cases"].values()),
            "value_cases_hashed": values_report["cases_hashed"],
            "value_cases_sha256": values_report["cases_sha256"],
            "storage_cases": 183,
            "storage_cases_hashed": storage_report["cases_hashed"],
            "storage_cases_sha256": storage_report["cases_sha256"],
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
            "modules": stress_report["modules"],
            "modules_loaded": stress_report["modules"]["loaded"],
            "recovered_sum": stress_report["modules"]["recovered_sum"],
            "seed": stress_report["numbers"]["seed"],
            "session_input_sha256": stress_report["numbers"]["session_input_sha256"],
            "results_sha256": stress_report["numbers"]["results_sha256"],
            "optimized_matches": stress_report["numbers"]["optimized_matches"],
            "entries": stress_report["numbers"]["entries"],
            "endpoints": stress_report["numbers"]["endpoints"],
            "zero_vectors": stress_report["numbers"]["zero_vectors"],
            "max_unit_length_error": stress_report["numbers"]["max_unit_length_error"],
        },
        "incremental": inc_summary,
        "incremental_p50_ns": inc_summary["p50_ns"],
        "incremental_p95_ns": inc_summary["p95_ns"],
        "iteration": iter_summary,
        "iteration_direct_p50_ns": iter_summary["conditions"]["direct_check"]["p50_ns"],
        "iteration_direct_p95_ns": iter_summary["conditions"]["direct_check"]["p95_ns"],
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

    iter_summary = summarize_iteration(iter_report)
    inc_summary = normalize_incremental(inc_report)

    # Build and verify the Mac kit (clean no-toolchain verify.sh + optional pwsh verify.ps1 -Build)
    kit_dir = out_dir / "kit"
    kit_dir.mkdir(parents=True, exist_ok=True)
    build_single_kit(kit_dir, chips_keep, ARM, chips_report)
    kit_zip = kit_dir / f"PePoLa-{VERSION}-{ARM}.zip"
    with tempfile.TemporaryDirectory(prefix="pepola-mac-clean-path-") as td:
        clean_bin = Path(td) / "bin"
        clean_bin.mkdir()
        for util in ("sh", "uname", "sysctl", "sed", "awk", "sort", "wc", "find", "shasum", "python3", "cat", "rm", "mktemp", "dirname"):
            found = shutil.which(util)
            if found:
                (clean_bin / util).symlink_to(found)
        extract_dir = Path(td) / "unpacked"
        extract_dir.mkdir()
        checked_cmd(["unzip", "-q", kit_zip, "-d", extract_dir], timeout=120)
        unpacked_kit = extract_dir / f"PePoLa-{VERSION}-{ARM}"
        clean_env = {"PATH": str(clean_bin), "HOME": td, "LC_ALL": "C"}
        no_cc = checked_cmd(["./verify.sh"], cwd=unpacked_kit, env=clean_env, timeout=180)
        require(b"Verified the Apple silicon kit" in no_cc.stdout, no_cc.stdout)
    pwsh_path = args.pwsh
    if pwsh_path is None:
        found_pwsh = shutil.which("pwsh")
        if found_pwsh:
            pwsh_path = Path(found_pwsh)
        else:
            cached_pwsh = Path.home() / "Library/Caches/PePoLa/phase4-20261230.kWpXKesB/pwsh/pwsh"
            if cached_pwsh.is_file():
                pwsh_path = cached_pwsh
    mac_local_builds = None
    if pwsh_path is not None:
        with tempfile.TemporaryDirectory(prefix="pepola-mac-pwsh-kit-") as td:
            checked_cmd(["unzip", "-q", kit_zip, "-d", td], timeout=120)
            unpacked_kit = Path(td) / f"PePoLa-{VERSION}-{ARM}"
            ps_out = strict_json(
                checked_cmd(
                    [pwsh_path, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", unpacked_kit / "verify.ps1", "-Build"],
                    cwd=unpacked_kit,
                    timeout=480,
                ).stdout
            )
            require(len(ps_out["local_build"]["builds"]) == 16, ps_out)
            mac_local_builds = ps_out["local_build"]["builds"]
    kit_info = {
        "zip_name": kit_zip.name,
        "zip_sha256": sha(kit_zip.read_bytes()),
        "zip_bytes": kit_zip.stat().st_size,
        "clean_no_toolchain_verified": True,
        "local_builds": mac_local_builds,
    }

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
            "value_cases_hashed": values_report["cases_hashed"],
            "value_cases_sha256": values_report["cases_sha256"],
            "storage_cases": 183,
            "storage_cases_hashed": storage_report["cases_hashed"],
            "storage_cases_sha256": storage_report["cases_sha256"],
            "value_verdicts": values_report["reference_verdicts"],
            "storage_verdicts": storage_report["reference_verdicts"],
            "value_modes": values_report["native_comparisons"],
            "storage_modes": storage_report["mac_comparisons"],
            "exact_words": storage_report["exact"]["words"],
            "extra_word_rejected": storage_report["extra_word_rejected"],
            "leak_checks": values_report["leak_checks"],
        },
        "stress": {
            "modules": stress_report["modules"],
            "modules_loaded": stress_report["modules"]["loaded"],
            "recovered_sum": stress_report["modules"]["recovered_sum"],
            "seed": stress_report["numbers"]["seed"],
            "session_input_sha256": stress_report["numbers"]["session_input_sha256"],
            "results_sha256": stress_report["numbers"]["results_sha256"],
            "optimized_matches": stress_report["numbers"]["optimized_matches"],
            "entries": stress_report["numbers"]["entries"],
            "endpoints": stress_report["numbers"]["endpoints"],
            "zero_vectors": stress_report["numbers"]["zero_vectors"],
            "max_unit_length_error": stress_report["numbers"]["max_unit_length_error"],
        },
        "launcher_recovered": launcher_report["recovered"],
        "incremental": inc_summary,
        "incremental_p50_ns": inc_summary["p50_ns"],
        "incremental_p95_ns": inc_summary["p95_ns"],
        "iteration": iter_summary,
        "iteration_direct_p50_ns": iter_summary["conditions"]["direct_check"]["p50_ns"],
        "iteration_direct_p95_ns": iter_summary["conditions"]["direct_check"]["p95_ns"],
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
        "kit": kit_info,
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

    # 3. Per-case equality for ALL 1,586 values, ALL 183 storage, ALL 4,096 stress numbers + 32 modules,
    #    ALL incremental edit/fallback checks, ALL 25 allocation rows, ALL host.py metrics, and ALL 16 kit builds
    for key in (
        "value_cases",
        "value_cases_hashed",
        "value_cases_sha256",
        "storage_cases",
        "storage_cases_hashed",
        "storage_cases_sha256",
        "value_verdicts",
        "storage_verdicts",
        "exact_words",
    ):
        vals = {json.dumps(r["values_and_storage"][key], sort_keys=True) for r in full_hosts}
        require(len(vals) == 1, (f"values_and_storage.{key} diverged", vals))
    require(
        arm_gcc["values_and_storage"]["value_cases_hashed"] == 1586
        and arm_gcc["values_and_storage"]["storage_cases_hashed"] == 183,
        "unexpected per-case hashed count for values or storage",
    )

    for key in ("modules", "seed", "session_input_sha256", "results_sha256", "optimized_matches", "entries", "endpoints", "zero_vectors"):
        vals = {json.dumps(r["stress"][key], sort_keys=True) for r in full_hosts}
        require(len(vals) == 1, (f"stress.{key} diverged", vals))
    require(arm_gcc["stress"]["optimized_matches"] == 4096, "stress numeric total")

    inc_hashes = {r["incremental"]["cases_sha256"] for r in full_hosts}
    require(len(inc_hashes) == 1, ("incremental per-case results diverged", inc_hashes))

    alloc_rows = {json.dumps(r["allocations"], sort_keys=True) for r in norm_hosts}
    require(len(alloc_rows) == 1 and arm_gcc["allocations"]["growth_points"] == 16, "allocations diverged")
    host_vals = {json.dumps(r["host"], sort_keys=True) for r in norm_hosts}
    require(len(host_vals) == 1, "host.py diverged")
    py_invs = {r["python_tests"]["inventory_sha256"] for r in full_hosts}
    require(len(py_invs) == 1, ("Python companion test inventory diverged", py_invs))

    # 4. Live session FD/handle AND live heap measurements + retained recovery ownership on EVERY platform
    for r in norm_hosts:
        p5 = r["phase5_live"]
        require(
            p5["handle_metric"] != "unsupported"
            and p5["handles_before"] is not None
            and p5["handles_after"] is not None
            and p5["handles_after"] <= p5["handles_before"],
            (r["target"], "missing or leaked handles", p5),
        )
        require(
            bool(p5.get("heap_metric"))
            and p5["live_blocks_before"] > 0
            and p5["live_bytes_before"] > 0
            and p5["phase5_64k_buffer_bytes_after_warmup"] == 12 * 65536
            and p5["recovery_ownership"]["max_recovery_slots"] == 8
            and p5["recovery_ownership"]["standalone_capacity_exhaustion_verified"] is True,
            (r["target"], "incomplete live heap or recovery ownership evidence", p5),
        )
        if r["target"] == ARM:
            require(p5.get("mac_live_leaks_zero") is True, "macOS live leaks check missing")

    # 5. Windows direct executable publication rejection (wrong arch, truncated PE, DLL, ELF, text, empty)
    win_pub = win_a["windows_publication_rejection"]
    required_win_rejects = {
        "host_text",
        "pe_wrong_arch_i386",
        "pe_wrong_arch_arm64",
        "pe_wrong_format_elf64",
        "pe_dll_shared_library",
        "pe_truncated_header",
        "pe_truncated_section",
        "pe_entry_in_headers",
        "pe_empty_output",
    }
    require(set(win_pub) == required_win_rejects, ("incomplete Windows rejection cases", set(win_pub)))
    for label, row in win_pub.items():
        require(
            row["image_checker_rejected"] is True
            and row["pepola_build_exit"] == 5
            and row["pepola_build_code"] == "H001"
            and row["published"] is False,
            (label, row),
        )

    # 6. Cold-start iteration.py verified across ALL full hosts (including Windows)
    for r in full_hosts:
        it = r["iteration"]
        require(
            it["baseline_sha256"] == "1d843e6cb31568047407b7fffa22af749347acdabcd6e826bb7978dfdbef6467"
            and all(
                it["conditions"][c]["runs"] == 1000 and it["conditions"][c]["failures"] == 0
                for c in ("check", "reject", "run", "direct_check")
            ),
            (r["target"], "incomplete iteration.py results", it),
        )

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

    # Reconcile 16 kit local builds across Linux ARM64 (GCC+Clang), Linux x86-64 (GCC+Clang), Windows A (and Mac if pwsh builds present)
    kit_sem = lambda builds: {(b["program"], b["optimization"]): (b["source_id"], b["value"], b["steps"]) for b in builds}
    kit_sources = [arm_gcc, arm_clang, x64_gcc, x64_clang, win_a]
    if mac and mac.get("kit", {}).get("local_builds"):
        kit_sources.append(mac)
    kit_sets = [kit_sem(r["kit"]["local_builds"]) for r in kit_sources]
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
        "per_case_digests": {
            "norms_32768_sha256": arm_gcc["norms"]["results_sha256"],
            "chips_100_non_decoder_sha256": next(iter(chip_hashes)),
            "values_1586_sha256": arm_gcc["values_and_storage"]["value_cases_sha256"],
            "storage_183_sha256": arm_gcc["values_and_storage"]["storage_cases_sha256"],
            "stress_4096_sha256": arm_gcc["stress"]["results_sha256"],
            "incremental_cases_sha256": next(iter(inc_hashes)),
            "allocations_25_rows_equal": True,
            "host_O0_O2_equal": True,
            "kit_16_builds_equal_count": len(kit_sets),
        },
        "live_session_metrics": {
            r["target"] + (f"-{r['compiler_label']}" if "compiler_label" in r else ""): {
                "handle_metric": r["phase5_live"]["handle_metric"],
                "handles": [r["phase5_live"]["handles_before"], r["phase5_live"]["handles_after"]],
                "heap_metric": r["phase5_live"]["heap_metric"],
                "live_blocks": [r["phase5_live"]["live_blocks_before"], r["phase5_live"]["live_blocks_after"]],
                "live_bytes": [r["phase5_live"]["live_bytes_before"], r["phase5_live"]["live_bytes_after"]],
            }
            for r in norm_hosts
        },
        "windows_publication_rejections_verified": len(win_pub),
        "cold_start_iteration_p50_ns": {
            r["target"]: r["iteration"]["conditions"]["direct_check"]["p50_ns"] for r in full_hosts
        },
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
            "mac_arm64_zip_sha256": mac["kit"]["zip_sha256"] if mac and mac.get("kit") else None,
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
    p_mac.add_argument("--pwsh", type=Path)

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
