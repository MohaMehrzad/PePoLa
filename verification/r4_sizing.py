"""R4 capacity experiments. Run with a pinned Phase 5 compiler and a fresh output directory.

A package containing earlier trials approximates the build footprint. The execution
model visits prepared records for every node in a dense project, in bounded pages.
It is neither a lexer nor a forecast of the exact size of a future compiler.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import time

from chips import HERE, INTEL, ROOT, host_target, image, require, sha
from hardening import rss, time_prefix
from r3_harness import verify_compiler_identity, verify_resource_conservation
from r4_budget import compiler_pin
import storage


KIB = 1024
MIB = 1024 * KIB
C_LIMIT = 8 * MIB
DENSE_NODES = 400 * 257 + 1
PAGE_ROWS = 12288
WORD = struct.Struct("<IIII")
LIMITS = {
    "modules": 32, "raw": 256 * KIB, "canonical": 256 * KIB, "max_file": 65535,
    "cells": 1048576, "nodes": 4096, "depth": 128, "c": C_LIMIT, "image": 8 * MIB,
    "live": MIB, "steps": 100000000,
}
# These are sizing assumptions declared before building. An overrun fails the trial.
MODELS = {
    "P5": dict(source_budget=160 * KIB, live=640 * KIB, modes=[0], candidate=0, session=0),
    "P8": dict(source_budget=208 * KIB, live=832 * KIB, modes=[0, 1, 2],
               candidate=128 * KIB, session=64 * KIB),
}
PLAN = {
    "limits": LIMITS, "models": MODELS, "dense_nodes": DENSE_NODES,
    "page_rows": PAGE_ROWS, "row_bytes": WORD.size, "minimum_headroom_percent": 10,
    "source": "P5 includes the R2 reader, R3 tables and embedded math. P8 adds retries, "
              "numeric work, geometry and strings. All declarations are checked.",
    "runtime": "The page walker processes a complete prepared project. R2 analysis and "
               "R3 stack construction also have independent native entries. No parser yet.",
    "minimum_independent_stage_nodes_free": 256,
    "counterexample": "Single-entry reachability includes both unselected arms. "
                      "Run the bounded passes without raising a user limit.",
}


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def save_project(folder, files):
    folder.mkdir()
    for name, contents in files.items():
        (folder / name).write_bytes(contents if isinstance(contents, bytes) else contents.encode())
    return folder / "main.pep"


def windows_sample(args, *, cwd, data, timeout, env):
    """Read PeakWorkingSetSize while the process object is still held by Popen."""
    import ctypes
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        # psapi.h PROCESS_MEMORY_COUNTERS, including the seven trailing SIZE_Ts.
        _fields_ = [
            ("cb", wintypes.DWORD), ("page_faults", wintypes.DWORD),
            ("peak_working_set", ctypes.c_size_t), ("remaining", ctypes.c_size_t * 7),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.K32GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD,
    )
    kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    query_limited_information = 0x1000
    with subprocess.Popen(args, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as proc:
        handle = kernel.OpenProcess(query_limited_information, False, proc.pid)
        try:
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            out, err = proc.communicate(data, timeout=timeout)
            counters = ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            if not kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                raise ctypes.WinError(ctypes.get_last_error())
            require(counters.peak_working_set > 0, "missing peak working set")
            return subprocess.CompletedProcess(args, proc.returncode, out, err), counters.peak_working_set
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
            raise
        finally:
            if handle and not kernel.CloseHandle(handle):
                raise ctypes.WinError(ctypes.get_last_error())


class Trial:
    """Record actual commands and raw replies even when a later expectation fails."""

    def __init__(self, compiler, output, expected=None):
        self.compiler = compiler.resolve(strict=True)
        self.identity = verify_compiler_identity(self.compiler, expected_sha256=compiler_pin(expected))
        self.host = host_target()
        self.root = output.resolve()
        self.root.mkdir(parents=True, exist_ok=False)
        self.commands = self.root / "commands"
        self.commands.mkdir()
        self.observations = {}
        self.names = []
        self.pins = {self.compiler: self.identity["compiler_sha256"]}
        write_json(self.root / "plan.json", {
            **PLAN, "compiler": self.identity,
            "scripts": {name: sha((HERE / name).read_bytes()) for name in (
                "r4_sizing.py", "r4_pages.pep", "storage.py", "chips.py",
                "hardening.py", "r3_harness.py", "r4_budget.py",
            )},
        })

    def invoke(self, label, *argv, tool=None, stdin=b"", status=0, trace=False):
        require(label not in self.names, f"duplicate trial {label}")
        self.names.append(label)
        tool = tool or self.compiler
        executable_hash = sha(tool.read_bytes())
        require(self.pins.get(tool) == executable_hash, f"image changed before {label}")
        dest = self.commands / label
        dest.mkdir()
        if stdin:
            (dest / "stdin").write_bytes(stdin)
        peak = dest / "rss"
        args = [*(time_prefix(peak) if os.name != "nt" else []), tool, *argv]
        declaration = {
            "command": list(map(str, args)), "cwd": str(self.root), "image": executable_hash,
            "stdin": sha(stdin), "expected_exit": status,
        }
        write_json(dest / "request.json", declaration)
        start = time.perf_counter_ns()
        env = dict(os.environ, LC_ALL="C")
        if os.name == "nt":
            p, peak_bytes = windows_sample(args, cwd=self.root, data=stdin, timeout=300, env=env)
        else:
            p = subprocess.run(args, input=stdin, capture_output=True, timeout=300,
                               cwd=self.root, env=env)
            peak_bytes = rss(peak)
        elapsed = time.perf_counter_ns() - start
        (dest / "stdout").write_bytes(p.stdout)
        (dest / "stderr").write_bytes(p.stderr)
        record = {
            "name": label, **declaration, "exit": p.returncode,
            "stdout": sha(p.stdout), "stderr": sha(p.stderr), "elapsed_ns": elapsed,
            "peak_rss_bytes": peak_bytes,
        }
        with (self.root / "runs.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(record) + "\n")
        require(p.returncode == status and (trace or not p.stderr),
                (label, status, p.returncode, p.stdout[:500], p.stderr[:300]))
        return p

    def request(self, label, *argv, error=None, **options):
        status = {None: 0, "T001": 1, "S001": 1, "L001": 4}[error]
        p = self.invoke(label, *argv, "--json", status=status, **options)
        reply = json.loads(p.stdout)
        require(reply.get("ok") is (error is None) and reply.get("code") == error,
                (label, reply.get("code"), reply.get("message")))
        return reply

    def source(self, label, src, *flags, error=None):
        return self.request(label, "check", "-", *flags, stdin=src.encode(), error=error)

    def build(self, label, path, *flags, error=None, opt=0):
        exe = self.root / (label + (".exe" if self.host == INTEL else ""))
        reply = self.request(label, "build", path, *flags, "--target", "host", "--opt",
                             str(opt), "-o", exe, error=error)
        if error:
            require(not (exe.exists() or exe.is_symlink()) and reply["stage"] == "native", label)
            return None
        image(exe, self.host)
        self.pins[exe] = sha(exe.read_bytes())
        return exe

    def run(self, label, path, args=(), *, tool=None, value=None, steps=None, error=None,
            trace=False, stdin=b""):
        argv = (["run", path] if tool is None else []) + (["--resource-trace"] if trace else [])
        # Keep options before the positional argument separator.
        flags = [*argv, "--json", *args]
        p = self.invoke(label, *flags, tool=tool, trace=trace, status=4 if error else 0,
                        stdin=stdin)
        reply = json.loads(p.stdout)
        require(reply["ok"] is (error is None) and reply.get("code") == error, (label, reply))
        if value is not None:
            require(reply.get("value") == value, (label, value[:150], str(reply)[:500]))
        if steps is not None:
            require(reply["steps"] == steps, (label, reply.get("steps"), steps))
        if trace:
            events = [json.loads(line) for line in p.stderr.splitlines()]
            reply["resources"] = verify_resource_conservation(
                events, expect_events=True, max_bytes=MIB, expect_abort=reply.get("aborted", False)
            )
        return reply


def dense_project(last="0"):
    """A single reachable literal and 400 independently checked, unused list bodies."""
    modules = ("main", "red", "green", "blue")
    files = {}
    raw = bytearray()
    rows = bytearray()
    for index, name in enumerate(modules):
        head = f"module {name}\n"
        if not index:
            head += "use red\nuse green\nuse blue\nfn main()->u32!{}=0\n"
            rows.extend(WORD.pack(len(head) - 2, len(head) - 1, 2, 0))
        base = len(raw)
        raw.extend(head.encode())
        for i in range(index * 100, index * 100 + 100):
            raw.extend(f"fn decl_{i:03}()->list(u32,256)!{{}}=".encode())
            items = ["0"] * 255 + [last if i == 399 else "0"]
            line = "list(" + ",".join(items) + ")"
            rows.extend(WORD.pack(len(raw), len(raw) + len(line), 1, 256))
            offset = len(raw) + 5
            for k, item in enumerate(items):
                rows.extend(WORD.pack(offset, offset + len(item), 2, k))
                offset += len(item) + 1
            raw.extend((line + "\n").encode())
        files[name + ".pep"] = bytes(raw[base:])
    require(len(rows) == DENSE_NODES * WORD.size, "incorrect record construction")
    return files, bytes(raw), bytes(rows)


def operation_id(raw, rows):
    return {"format": "r4-pages-v1", "rows": DENSE_NODES, "row_bytes": WORD.size,
            "source_sha256": sha(raw), "rows_sha256": sha(rows)}


def verify_pages(folder, expected):
    raw = (folder / "source.bin").read_bytes()
    rows = (folder / "rows.bin").read_bytes()
    meta = json.loads((folder / "identity.json").read_bytes())
    require(len(raw) <= LIMITS["raw"] and len(rows) == DENSE_NODES * WORD.size and
            operation_id(raw, rows) == expected == meta, "stale or incompatible R4 tables")


def project_inputs(trial, label, last):
    start = time.perf_counter_ns()
    files, raw, rows = dense_project(last)
    output = trial.root / label
    path = save_project(output, files)
    (output / "source.bin").write_bytes(raw)
    (output / "rows.bin").write_bytes(rows)
    (output / "candidate.bin").write_bytes(b"7")
    meta = operation_id(raw, rows)
    write_json(output / "identity.json", meta)
    trial.observations[label] = dict(meta, raw_bytes=len(raw), table_bytes=len(rows),
                                     construction_ns=time.perf_counter_ns() - start)
    return path, meta


def model_package(full):
    names = ["r2_core", "r2_reader", "r2_channels", "r3_tables", "r4_pages"]
    if full:
        names += ["r3_retries", "r3_numerics"]
    files = {n + ".pep": (HERE / (n + ".pep")).read_bytes() for n in names}
    files["source_pass.pep"] = (
        "module source_pass\nuse r2_core\nuse r2_reader\n"
        "fn analyze(slot:u32)->u32!{alloc,io}="
        "field(analyze_source(slot,1,origin_kind(local),32,64,0,0),raw_len)\n"
    )
    files["stack_pass.pep"] = (
        "module stack_pass\nuse r3_tables\n"
        "fn stack(slot:u32)->u32!{alloc,io}="
        "res(entry_expr_stack_demo(slot,8,8,4,8),r,field(r,node_count),e,0)\n"
    )
    core = (
        "module sizing\nuse r4_pages\nuse source_pass\nuse stack_pass\nuse math\n"
        "fn single_entry(parse:bool)->u32!{alloc,io}=if(parse,analyze(0),stack(1))\n"
        "fn read_stage(slot:u32)->u32!{alloc,io}=analyze(slot)\n"
        "fn table_stage(slot:u32)->u32!{alloc,io}=stack(slot)\n"
    )
    if full:
        core = core.replace("use math\n", "use math\nuse r3_numerics\nuse r3_retries\n"
                            "use geometry\nuse strings\n")
        core += (
            "fn choose_mode(mode:u32)->u32!{}="
            "if(eq(mode,0),0,if(eq(mode,1),if(field(entry_f32_bits_roundtrip(1.0),same),1,0),"
            "add(2,field(entry_retry_model(),after_16_left))))\n"
            "fn dispatch(mode:u32)->result(page_result,io_failure)!{alloc,io}="
            f"walk_pages(choose_mode(mode),{DENSE_NODES},131072,65536)\n"
        )
    else:
        core += ("fn dispatch(mode:u32)->result(page_result,io_failure)!{alloc,io}="
                 f"walk_pages(min_u32(mode,0),{DENSE_NODES},0,0)\n")
    files["main.pep"] = core
    return files


def reachable(functions, symbol):
    entries = [i for i, row in enumerate(functions) if row["symbol"] == symbol and row["unit"] == 0]
    require(len(entries) == 1, f"unknown or ambiguous entry {symbol}")
    depths = {}

    def depth(i):
        if i not in depths:
            depths[i] = 1 + max((depth(j) for j in functions[i]["calls"]), default=0)
        return depths[i]
    longest = depth(entries[0])
    return len(depths), longest


def measure_entry(trial, label, path, symbol, functions, opt=0):
    flags = ("--entry", symbol)
    reply = trial.request(label + "-native", "check", path, "--native", *flags)
    c = trial.invoke(label + "-emit", "emit-c", path, *flags).stdout
    require(reply["native"]["c_bytes"] == len(c), "wrong C preflight")
    cells = int(re.search(rb"^#define PP_CELLS (\d+)$", c, re.M).group(1))
    nodes = len(re.findall(rb"PPM_CHARGE\(\d+\);", c))
    count, depth = reachable(functions, symbol)
    require(count == c.count(b"static void fn") and nodes > 0, "unexpected native helpers")
    exe = trial.build(label + "-build", path, *flags, opt=opt)
    info = dict(nodes=nodes, cells=cells, c=len(c), c_sha256=sha(c), depth=depth, helpers=count - 1,
                image=exe.stat().st_size, image_sha256=trial.pins[exe], opt=opt)
    trial.observations[label] = info
    return exe, info


def margins(measured):
    free = {key: ceiling - measured[key] for key, ceiling in LIMITS.items()}
    for key, available in free.items():
        require(available * 100 >= LIMITS[key] * PLAN["minimum_headroom_percent"],
                f"dispatch budget exhausted for {key}: {available} remaining")
    return free


def dense_cases(trial):
    datasets = {}
    for label, last in (("dense", "0"), ("dense-bad", "true"), ("dense-change", "8")):
        path, meta = project_inputs(trial, label, last)
        datasets[label] = path.parent, meta
        result = trial.request(label, "check", path, error="T001" if last == "true" else None)
        if last == "true":
            require(result["symbol"] == "decl_399" and result["path"] == [255] and
                    result["actual_type"] == "bool", result)
            trial.observations[label]["first_error"] = result
        else:
            require(result["functions"] == 401 and len(result["modules"]) == 4, label)
            trial.run(label + "-run", path, value="0", steps=1)
    return datasets


def page_result(label, mode, raw, full):
    # The 1-based offset of the first faulty literal is a sentinel-safe diagnostic.
    bad = raw.index(b"true") + 1 if label == "dense-bad" else 0
    total = 8 if label == "dense-change" else 0
    candidate = 55 if full else 0
    output = (DENSE_NODES, total, total + candidate)[mode] % 256
    pages = (DENSE_NODES + PAGE_ROWS - 1) // PAGE_ROWS
    return (f"ok(page_result(walk_totals({DENSE_NODES},400,102401,{total},{bad},0),"
            f"{output},{int(bool(bad))},{pages if full else 0},{candidate},{mode}))")


def models(trial, datasets):
    for stage, spec in MODELS.items():
        full = stage == "P8"
        start = time.perf_counter_ns()
        path = save_project(trial.root / stage, model_package(full))
        (path.parent / "empty").write_bytes(b"")
        construction = time.perf_counter_ns() - start
        result = trial.request(stage + "-check", "check", path)
        modules = result["modules"]
        files = {}
        for item in modules:
            filename = "main.pep" if item["module"] == "sizing" else item["module"] + ".pep"
            actual = (ROOT / "stdlib" if item["embedded"] else path.parent) / filename
            raw = actual.read_bytes()
            require(item["bytes"] == len(raw), f"wrong {filename} size")
            formatted = trial.request(stage + "-fmt-" + item["module"], "fmt", actual)
            files[filename] = {**item, "canonical": len(formatted["source"].encode()),
                               "sha256": sha(raw)}
        shape = {
            "construction_ns": construction, "modules": len(files), "functions": result["functions"],
            "files": files, "raw": sum(i["bytes"] for i in files.values()),
            "canonical": sum(i["canonical"] for i in files.values()),
            "max_file": max(max(i["bytes"], i["canonical"]) for i in files.values()),
            "imports": sum(len(i["imports"]) for i in files.values()),
        }
        require(max(shape["raw"], shape["canonical"]) <= spec["source_budget"], stage)
        functions = trial.request(stage + "-inspect", "inspect", path)["functions"]
        failure = trial.request(stage + "-single", "check", path, "--native",
                                "--entry", "single_entry", error="L001")
        require("reachable nodes" in failure["message"], failure)
        shape["single_entry"] = failure["message"]
        trial.build(stage + "-single-build", path, "--entry", "single_entry", error="L001")
        # Measure and execute both real passes separately with the same package.
        stack = path.parent / "ops"
        stack.write_bytes(b"".join(struct.pack("<III", *r) for r in
                                   [(2, 0, 3), (1, 4, 6), (3, 0, 0)]))
        for symbol, source, value in (("read_stage", path, str(path.stat().st_size)),
                                      ("table_stage", stack, "2")):
            tag = stage + "-" + symbol
            exe, info = measure_entry(trial, tag, path, symbol, functions)
            args = ["--read-file", "0=" + str(source), "--fuel", str(LIMITS["steps"]), "--", "0"]
            result = trial.run(tag + "-interp", path, ["--entry", symbol, *args], trace=True,
                               value=value)
            actual = trial.run(tag + "-native-run", path, args, tool=exe, trace=True, value=value,
                               steps=result["steps"])
            require(actual["resources"] == result["resources"], tag)
            info.update(steps=result["steps"], live=result["resources"]["peak_bytes"])
            info["node_margin"] = LIMITS["nodes"] - info["nodes"]
            require(info["node_margin"] >= PLAN["minimum_independent_stage_nodes_free"], tag)

        exe, info = measure_entry(trial, stage + "-dispatch", path, "dispatch", functions, opt=2)
        shape.update(info)
        shape["results"] = {}
        shape["steps"] = 0
        for name, (folder, meta) in datasets.items():
            verify_pages(folder, meta)
            candidate = folder / "candidate.bin" if full else path.parent / "empty"
            sources = [folder / "source.bin", folder / "rows.bin", candidate]
            inputs = [a for i, src in enumerate(sources) for a in ("--read-file", f"{i}={src}")]
            for mode in (spec["modes"] if name == "dense" else [spec["modes"][-1]]):
                tag = f"{stage}-{name}-{mode}"
                args = [*inputs, "--fuel", str(LIMITS["steps"]), "--", str(mode)]
                expected = page_result(name, mode, sources[0].read_bytes(), full)
                result = trial.run(tag + "-cold", path, args, tool=exe, trace=True, value=expected)
                run = trial.run(tag + "-repeat", path, args, tool=exe, trace=True,
                                steps=result["steps"], value=expected)
                require(result == run, tag)
                if mode == spec["modes"][-1] and name == "dense":
                    interp = trial.run(tag + "-interp", path, ["--entry", "dispatch", *args],
                                       trace=True, steps=result["steps"], value=expected)
                    require(interp["resources"] == result["resources"], tag)
                    failed = trial.run(tag + "-quota", path, ["--max-bytes", str(spec["live"] - 1),
                                       *args], tool=exe, trace=True)
                    require("quota_exceeded" in failed["value"], failed)
                    trial.run(tag + "-short", path, [*inputs, "--fuel", str(run["steps"] - 1),
                              "--", str(mode)], tool=exe, trace=True, error="L001", steps=run["steps"] - 1)
                shape["steps"] = max(shape["steps"], result["steps"])
                shape["live"] = result["resources"]["peak_bytes"]
                require(shape["live"] == spec["live"], (tag, shape["live"], spec["live"]))
                shape["results"][tag] = result
        shape["remaining"] = margins(shape)
        trial.observations[stage] = shape


def canonical(n):
    """Exactly n formatted bytes, one less on disk by omitting the final newline."""
    start = "module core\n"
    for i in range(255):
        start += f'fn padded{i}()->text!{{}}="' + "a" * 230 + '"\n'
    end = 'fn main()->text!{}=""\n'
    pad = n - len(start) - len(end)
    require(0 <= pad <= 255, "invalid formatted size")
    return start + end[:-2] + "a" * pad + '"'


def nested_c(extra_digits):
    """Freeze all position widths above four digits before varying the slot constants.

    907 file operations under 54 scopes stress generated *text*, not live file
    counts. These are preflight cases only. No I/O happens during emission.
    """
    prefix = "module m\n" + "".join(
        f'fn pad{i}()->text!{{}}="' + "a" * 240 + '"\n' for i in range(40)
    )
    prefix += "fn j()->result(unit,io_error)!{}=ok(unit)\nfn main()->result(unit,io_failure)!{io}="
    prefix += "".join(f"using_file(0,handle{i}," for i in range(54))
    blocks = []
    for j in range(0, 907, 256):
        group = []
        for k in range(min(907 - j, 256)):
            slot = 10 ** min(9, max(0, extra_digits - (j + k) * 9))
            group.append(f"using_file({slot},h{j}_{k},j())")
        blocks.append(f"let(y{j},list(" + ",".join(group) + "),unit)")
    return prefix + "seq(" + ",".join([*blocks, "j()"]) + ")" * 55 + "\n"


def shape_cases():
    for delta in (-1, 0, 1):
        n = 64 + delta
        names = ",".join(f"x{i}:u32" for i in range(n))
        labels = ",".join(f"x{i}" for i in range(n))
        ty = "option(" * (n - 1) + "u32" + ")" * (n - 1)
        root = "module m\n"
        yield "name", n, "fn " + "x" * n + "()->unit!{}=unit\n"
        yield "parameters", n, f"fn f({names})->u32!{{}}=x0\n"
        yield "fields", n, root + f"struct row({names})\nfn f()->unit!{{}}=unit\n"
        yield "labels", n, root + f"enum kind({labels})\nfn f()->unit!{{}}=unit\n"
        yield "k-type", n, f"fn f(x:{ty})->unit!{{}}=unit\n"
        inferred = "option(" * (n - 2) + "u32" + ")" * (n - 2)
        yield "inferred", n, f"fn f(x:{inferred})->unit!{{}}=let(y,some(x),unit)\n"
        named_ty = "option(" * (31 + delta) + "u32" + ")" * (31 + delta)
        yield "named-layout", 32 + delta, root + f"fn f(x:{named_ty})->unit!{{}}=unit\n"
        yield "sequence", n, root + "fn f()->unit!{}=seq(" + ",".join(["unit"] * n) + ")\n"
        yield "expression", n, "fn f()->u32!{}=" + "add(1," * (n - 1) + "1" + ")" * (n - 1)
        yield "binders", n, (root + "fn f()->u32!{}=" +
                             "".join(f"var(x{i},0," for i in range(n - 1)) + "0" + ")" * (n - 1))
        yield "delimiters", n, root + "fn f()->u8!{}=" + "if(true,u8(2)," * (n - 1) + "u8(1)" + ")" * (n - 1)
        yield "list", 256 + delta, root + f"fn f(x:list(u32,{256+delta}))->unit!{{}}=unit\n"
        yield "named-cells", 4096 + delta, root + f"fn f(x:array(u8,{4096+delta}))->unit!{{}}=unit\n"
        yield "k-array", 65535 + delta, f"fn f(x:array(u8,{65535+delta}))->u32!{{}}=len(x)\n"
        yield "raw", 65535 + delta, "fn f()->unit!{}=unit\n".ljust(65535 + delta)
        yield "canonical", 65535 + delta, canonical(65535 + delta)


def packed_sources(count, size=None):
    """Count includes embedded math and one shared dependency reached from every sibling."""
    require(4 <= count <= 33, count)
    modules = [f"part{i}" for i in range(count - 3)]
    files = {"main.pep": "module root\nuse math\n" + "".join(f"use {m}\n" for m in modules)
             + "fn main()->u32!{}=min_u32(part0_value(),7)\n",
             "shared.pep": "module shared\nfn shared_value()->u32!{}=9\n"}
    for name in modules:
        files[name + ".pep"] = f"module {name}\nuse shared\nfn {name}_value()->u32!{{}}=shared_value()\n"
    if size is not None:
        remain = size - sum(map(len, files.values())) - (ROOT / "stdlib/math.pep").stat().st_size
        for filename, src in files.items():
            extra = min(remain, 65535 - len(src))
            files[filename] += " " * extra
            remain -= extra
        require(remain == 0, "package size infeasible")
    return files


def boundaries(trial):
    start = time.perf_counter_ns()
    inputs = list(shape_cases())
    trial.observations["shape_generation_ns"] = time.perf_counter_ns() - start
    boundary = {}
    for i, (name, n, src) in enumerate(inputs):
        error = ("S001" if name == "sequence" else "L001") if i >= 2 * len(inputs) // 3 else None
        result = trial.source(f"{name}-{n}", src, error=error)
        if error:
            boundary[name] = dict(limit=n - 1, failure=result["message"], stage=result["stage"])
        elif name == "canonical":
            require(result["bytes"] == n, "formatted byte count")
    trial.observations["shapes"] = boundary
    for delta in (-1, 0, 1):
        error = "L001" if delta > 0 else None
        for tag, count, size in (("modules", 32 + delta, None), ("package", 10, 262144 + delta)):
            label = f"{tag}-{size or count}"
            path = save_project(trial.root / label, packed_sources(count, size))
            result = trial.request(label, "check", path, error=error)
            if error:
                require(result["stage"] == "imports", result)
            else:
                units = result["modules"]
                require(len(units) == count and sum(u["embedded"] for u in units) == 1 and
                        sum(u["module"] == "shared" for u in units) == 1, label)
                if size:
                    require(sum(u["bytes"] for u in units) == size, label)
        target = C_LIMIT + delta
        src = nested_c(2136 + delta)
        generated = trial.source(f"c-{target}", src, "--native", error=error)
        if error:
            require("8 MiB" in generated["message"], generated)
        else:
            emitted = trial.invoke(f"c-{target}-emit", "emit-c", "-", stdin=src.encode())
            require(generated["native"]["c_bytes"] == len(emitted.stdout) == target, target)
        bound = 4096 + delta
        groups = ["seq(" + ",".join(["unit"] * 64) + ")"] * 62
        groups.append("seq(" + ",".join(["unit"] * (63 + delta)) + ")")
        source = "module m\nfn main()->unit!{}=seq(" + ",".join(groups + ["unit"]) + ")\n"
        trial.source(f"nodes-{bound}", source, "--native", error=error)
        trial.run(f"nodes-{bound}-run", "-", stdin=source.encode(), value="unit", steps=bound)
        if not error:
            program = trial.invoke(f"nodes-{bound}-emit", "emit-c", "-", stdin=source.encode())
            require(len(re.findall(rb"PPM_CHARGE\(\d+\);", program.stdout)) == bound, bound)

    trial.source("named-wide", "module m\nfn f(x:array(u8,65535))->u32!{}=len(x)", error="L001")
    for depth in (127, 128, 129, 2001):
        source = "".join(f"fn f{i}()->u32!{{}}=f{i+1}()\n" for i in range(depth - 1))
        source += f"fn f{depth-1}()->u32!{{}}=77\n"
        trial.run(f"chain-{depth}-run", "-", ("--entry", "f0"), stdin=source.encode(),
                  value="77", steps=depth)
        result = trial.source(f"chain-{depth}", source, "--native", "--entry", "f0",
                              error="L001" if depth > 128 else None)
        if depth > 128:
            require("call depth 129" in result["message"], result)


def control_cases(trial):
    for n in (61, 62, 63):
        source = ("module m\nfn main()->list(u32,1)!{}=own(buf,list(1)," +
                  "seq(unit," * n + "freeze(buf)" + ")" * (n + 1) + "\n")
        trial.source(f"freeze-{n}", source, error="L001" if n == 63 else None)
        if n == 62:
            for fuel in (127, 128, 129):
                trial.run(f"freeze-fuel-{fuel}", "-", ("--fuel", str(fuel)), stdin=source.encode(),
                          value="list(1)" if fuel >= 128 else None, steps=min(fuel, 128),
                          error="L001" if fuel < 128 else None)
    trial.run("k-freeze", "-", ("--entry", "main"), value="3", steps=3,
              stdin=b"fn freeze(x:u32)->u32!{}=x\nfn main()->u32!{}=freeze(3)\n")
    source = "module layouts\nenum t0(a,b)\n"
    for i in range(1, 4):
        ty = f"t{i-1}"
        for _ in range(3):
            ty = f"result({ty},{ty})"
        source += f"struct t{i}(f:{ty})\n"
    source += "fn main(v:t3)->t3!{}=v\n"
    output = trial.invoke("type-sharing", "emit-c", "-", stdin=source.encode()).stdout
    require(output.count(b"{PPM_VARIANT,") == 1 and len(output) < 32768, "unshared descriptors")
    trial.observations["shared_layout_c_bytes"] = len(output)
    files = {
        f"{name}.pep": f"module {name}\nstruct state(x:u32)\nfn helper()->state!{{}}=state({n})\n"
                       f"fn {name}_value()->u32!{{}}=field(helper(),x)\n"
        for name, n in (("red", 7), ("blue", 12))
    }
    files["main.pep"] = "module root\nuse red\nuse blue\nfn main()->u32!{}=add(red_value(),blue_value())\n"
    path = save_project(trial.root / "sibling", files)
    trial.run("sibling", path, value="19")
    exe = trial.build("sibling-build", path)
    trial.run("sibling-native", path, tool=exe, value="19")

    group = "seq(" + ",".join(["set(x,add(x,1))"] * 25) + ")"
    source = "module m\nfn main()->u32!{}=var(x,0,seq(" + ",".join([group] * 44) + ",x))\n"
    path = save_project(trial.root / "corrective", {"main.pep": source})
    trial.run("corrective-run", path, value="1100", steps=4448)
    result = trial.request("corrective-preflight", "check", path, "--native", error="L001")
    require("4096" in result["message"] and result["stage"] == "native", result)
    trial.build("corrective-build", path, error="L001")

    row = "list(" + ",".join(["0"] * 256) + ")"
    body = "list(" + ",".join([row] * 8) + ")"
    out = "list(list(u32,256),8)"
    src = ("module lists\n" + "".join(f"fn {name}()->{out}!{{}}={body}\n" for name in ("left", "right"))
           + f"fn main()->{out}!{{}}=if(true,left(),right())\n")
    path = save_project(trial.root / "arms", {"main.pep": src})
    for name in ("left", "right"):
        trial.request("arm-" + name, "check", path, "--native", "--entry", name)
        exe = trial.build("arm-build-" + name, path, "--entry", name)
        trial.run("arm-run-" + name, path, tool=exe, value=body, steps=2057)
    rejected = trial.request("both-arms", "check", path, "--native", error="L001")
    require("4096" in rejected["message"], rejected)
    trial.build("both-arms-build", path, error="L001")


def static_limits(trial):
    source = storage.chain()
    values = [storage.matrix(i * storage.WORDS) for i in range(3)]
    for delta in (-1, 0, 1):
        words = storage.LIMIT + delta
        variant = source
        if delta == -1:
            variant = source.replace("z:" + storage.TYPE, "z:array(u8,4095)")
        if delta == 1:
            variant = source.replace("main(", "main(extra:u32,")
        tag = f"static-{words}"
        path = save_project(trial.root / tag, {"main.pep": variant})
        trial.request(tag + "-check", "check", path)
        error = "L001" if delta == 1 else None
        reply = trial.request(tag + "-preflight", "check", path, "--native", error=error)
        exe = trial.build(tag + "-build", path, error=error)
        if error:
            require("4 MiB" in reply["message"], reply)
        else:
            emitted = trial.invoke(tag + "-emit", "emit-c", path).stdout
            require(f"#define PP_CELLS {words}\n".encode() in emitted, tag)
            if delta == 0:
                data = ("\n".join(values) + "\n").encode()
                for route, tool in (("native", exe), ("interp", None)):
                    trial.run(tag + "-" + route, path, ["--stdin"], tool=tool,
                              value=values[0], steps=169, stdin=data)


def resource_limits(trial):
    results = {}
    for n in (63, 64, 65):
        source = "module m\n"
        for i in range(n):
            successor = f"hold{i+1}()" if i + 1 < n else "ok(1)"
            source += (f"fn hold{i}()->result(u32,io_error)!{{alloc}}="
                       f"res(buf_new(1),b,{successor},e,err(e))\n")
        path = save_project(trial.root / f"buffers-{n}", {"main.pep": source})
        result = trial.run(f"buffers-{n}", path, ("--entry", "hold0"), trace=True,
                           value="ok(1)" if n <= 64 else "err(io_error(quota_exceeded))")
        require(result["resources"]["buf_allocs"] == min(n, 64), n)
        results[f"buffers-{n}"] = result["resources"]
    for n in (7, 8, 9):
        source = ("module m\nfn main()->result(u32,io_failure)!{io}=" +
                  "".join(f"using_file(0,h{i}," for i in range(n)) + "ok(1)" + ")" * n + "\n")
        result = trial.run(f"files-{n}", "-", ["--read-file", "0=" + str(HERE / "r4_pages.pep")],
                           stdin=source.encode(), trace=True,
                           value="ok(1)" if n <= 8 else "err(io_failure(io_error(quota_exceeded),none,0))")
        require(result["resources"]["file_opens"] == min(n, 8), n)
        results[f"files-{n}"] = result["resources"]
    path = save_project(trial.root / "quotas", {"main.pep": (
        "module capacity\nfn main(a:u32,b:u32)->result(u32,io_error)!{alloc}="
        "res(buf_new(a),x,res(buf_new(b),y,"
        "ok(add(borrow(x,xv,buf_cap(xv)),borrow(y,yv,buf_cap(yv)))),ey,err(ey)),ex,err(ex))\n"
    )})
    exe = trial.build("quota-build", path)
    for size in (MIB - 1, MIB, MIB + 1, DENSE_NODES * WORD.size):
        for start in (0, 65536):
            tag = f"bytes-{size}-{start}"
            value = f"ok({size})" if size <= MIB else "err(io_error(quota_exceeded))"
            flags = ["--max-bytes", str(2 * MIB), "--", str(start), str(size-start)]
            inter = trial.run(tag, path, flags, value=value, trace=True)
            native = trial.run(tag + "-native", path, flags, value=value, trace=True, tool=exe,
                               steps=inter["steps"])
            require(native["resources"] == inter["resources"], tag)
            results[tag] = inter["resources"]
    for slot in (1, 2, 3):
        fixture = trial.root / f"fault-{slot}.fix"
        fixture.write_bytes(f"fail_alloc_at={slot}\n".encode())
        observed = trial.run(f"fault-{slot}", path, ["--io-fixture", fixture, "--", "1", "2"],
                             trace=True, value="ok(3)" if slot == 3 else "err(io_error(alloc_failed))")
        require(observed["resources"]["buf_allocs"] == slot - 1, slot)
        results[f"fault-{slot}"] = observed["resources"]
    trial.observations["resource_trials"] = results


def suite_cache(trial):
    path = save_project(trial.root / "suite", {"main.pep": (
        "module suite\nfn main()->u32!{}=0\nfn test_a()->bool!{}=eq(main(),0)\n"
        "fn test_b()->bool!{}=true\n"
    )})
    for fuel in (4, 5, 6):
        reply = trial.request(f"suite-{fuel}", "test", path, "--fuel", str(fuel),
                              error="L001" if fuel < 5 else None)
        require(reply["steps"] == min(fuel, 5) and reply["complete"] == (fuel >= 5)
                and [x["steps"] for x in reply["tests"]] == ([4] if fuel < 5 else [4, 1]), reply)
    build = "build\t--target\thost\t--opt\t2\t-o\t"
    cmds = "test\ntest\n" + build + "cold.exe\n" + build + "warm.exe\nquit\n"
    rows = [json.loads(row) for row in
            trial.invoke("cache", "session", path, stdin=cmds.encode()).stdout.splitlines()]
    require(len(rows) == 4 and all(r["ok"] and r["exit"] == 0 for r in rows), rows)
    require([r["reused"]["tests"] for r in rows[:2]] == [0, 2] and
            [r["reused"]["binary"] for r in rows[2:]] == [False, True], rows)
    cold, warm = trial.root / "cold.exe", trial.root / "warm.exe"
    for exe in (cold, warm):
        image(exe, trial.host)
    blob = cold.read_bytes()
    require(blob == warm.read_bytes(), "different cached binary")
    c = trial.invoke("cache-emit", "emit-c", path).stdout
    trial.observations["cache"] = {"c_bytes": len(c), "image_bytes": len(blob),
                                   "cached_payload_bytes": len(c) + len(blob), "session": rows}
    # Image inspection only. Never execute a padded image.
    for size in (C_LIMIT - 1, C_LIMIT, C_LIMIT + 1):
        padded = trial.root / f"size-{size}"
        padded.write_bytes(blob + bytes(size - len(blob)))
        try:
            image(padded, trial.host)
        except ValueError as exc:
            require(size == C_LIMIT + 1 and "8 MiB" in str(exc), str(exc))
        else:
            require(size <= C_LIMIT, "accepted oversized image")
        finally:
            padded.unlink()


def validate_record(root, names):
    """Bind raw streams to requests, expected exits, order and observed executable IDs."""
    rows = [json.loads(line) for line in (root / "runs.jsonl").read_bytes().splitlines()]
    require([row["name"] for row in rows] == names and len(set(names)) == len(names),
            "missing, repeated or out-of-order execution")
    for row in rows:
        folder = root / "commands" / row["name"]
        expected = json.loads((folder / "request.json").read_bytes())
        require(all(row.get(key) == value for key, value in expected.items()), "request changed")
        require(row["exit"] == expected["expected_exit"], "unexpected exit")
        for stream in ("stdout", "stderr", "stdin"):
            saved = folder / stream
            raw = saved.read_bytes() if stream != "stdin" or saved.exists() else b""
            require(sha(raw) == row[stream], f"altered {row['name']} {stream}")
    return rows


def verify(output, compiler, expected=None):
    trial = Trial(compiler, output, expected)
    try:
        boundaries(trial)
        control_cases(trial)
        static_limits(trial)
        resource_limits(trial)
        suite_cache(trial)
        datasets = dense_cases(trial)
        models(trial, datasets)
        for folder, meta in datasets.values():
            verify_pages(folder, meta)
        for exe, digest in trial.pins.items():
            require(sha(exe.read_bytes()) == digest, f"changed executable {exe}")
        rows = validate_record(trial.root, trial.names)
        result = {
            "ok": True, "target": trial.host, "compiler": trial.identity,
            "commands": len(rows), "plan_sha256": sha((trial.root / "plan.json").read_bytes()),
            "runs_sha256": sha((trial.root / "runs.jsonl").read_bytes()),
            "executable_hashes": {str(path): digest for path, digest in trial.pins.items()},
            "peak_rss_bytes": max((r["peak_rss_bytes"] for r in rows if r["peak_rss_bytes"]),
                                  default=None),
            "cases": trial.observations,
        }
        write_json(trial.root / "r4-sizing.json", result)
        return result
    except Exception as exc:
        write_json(trial.root / "first-failure.json", {
            "last_command": trial.names[-1] if trial.names else None,
            "error": str(exc), "partial_results": trial.observations,
        })
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--expected-compiler-sha256", help="Optional cross-check against the R1 kit digest")
    parser.add_argument("--evidence-dir", type=Path, required=True, help="A new directory")
    options = parser.parse_args()
    result = verify(options.evidence_dir, options.compiler, options.expected_compiler_sha256)
    print(json.dumps({key: result[key] for key in ("ok", "commands", "target", "peak_rss_bytes")}))


if __name__ == "__main__":
    main()
