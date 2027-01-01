"""R4/A7. Check nested PePoLa budgets against the frozen Phase 5 compiler.

Run with --compiler FILE --evidence-dir NEW_FOLDER. Replay the same expectations
without launching any binaries with --replay --evidence-dir EXISTING_FOLDER.
The replay requires the original evidence directory and unchanged test sources.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import time

if __package__:
    from . import reference as ref, r3_harness as r3
    from .evidence import same, strict_json
else:
    import reference as ref
    import r3_harness as r3
    from evidence import same, strict_json

require = r3.require
HERE = Path(__file__).resolve().parent
SOURCE = "r4_budget.pep"
HOST = "r4_budget_host.c"
MAX = 2**32 - 1
MIB = 2**20
WINDOW = 2**24
FOLD = 999_997
COMPILER_FILE = ("--read-file", "0=compiler.bin")
USER_FILE = ("--read-file", "0=user.bin")
ENTRIES = ("main", "entry_user", "entry_fold", "entry_candidates", "entry_recovery", "entry_resume")
FIXTURES = {
    "compiler.bin": b"CD",
    "user.bin": b"U",
    "empty.bin": b"",
    "alloc.fix": b"fail_alloc_at=1\n",
    "cancel.fix": b"slot=0\ncancel_on_read=1\n",
    "dual.fix": b"slot=0\nread_error=read_failed\nclose_error=close_failed\n",
    "uncertain.fix": b"slot=0\nclose_uncertain=1\nslot=1\nbytes_hex=61\nslot=2\nbytes_hex=62\n",
    "suite.pep": (
        b"module suite\n"
        b"fn attempt()->bool!{alloc}=res(buf_new(8),b,false,e,eq(e,io_error(alloc_failed)))\n"
        b"fn test_first()->bool!{alloc}=attempt()\n"
        b"fn test_second()->bool!{alloc}=attempt()\n"
    ),
    "selection.pep": (
        b"module m\nfn main()->u32!{}=0\nfn test_answer()->bool!{}=eq(main(),42)\n"
    ),
}


def compiler_pin(expected=None):
    """Only kit images that passed R1 may serve as B."""
    hosts = strict_json((HERE / "results/reference-r1.json").read_bytes())["native"]["hosts"]
    arch = platform.machine().lower()
    target = {
        ("Darwin", "arm64"): "mac-arm64",
        ("Linux", "arm64"): "linux-arm64",
        ("Linux", "aarch64"): "linux-arm64",
        ("Linux", "x86_64"): "linux-x86_64",
        ("Windows", "amd64"): "windows-a",
        ("Windows", "x86_64"): "windows-a",
    }.get((platform.system(), arch))
    require(target in hosts, f"unsupported host {platform.system()} {arch}")
    pin = hosts[target]["compilers"]["kit"]
    require(expected is None or expected.lower() == pin, "compiler digest disagrees with R1")
    return pin


def charge(n, fuel):
    """Independent oracle uses Python's full-width count, including n+3 > u32."""
    used = min(fuel, n + 3)
    windows = (max(0, used - 3) + WINDOW - 1) // WINDOW
    if n + 3 <= fuel:
        return f"charge(verdict(done),{used},none,some(0),{windows})"
    path = {0: "none", 1: "some(0)", 2: "some(3)"}.get(fuel, "some(4)")
    return f"charge(verdict(exhausted),{used},{path},none,{windows})"


def check_fields(reply, **fields):
    for key, expected in fields.items():
        require(key in reply and same(reply[key], expected), f"expected {key}={expected!r} in {reply!r}")


def resource_trace(text, source_id, capacity, events, abort=False, read_bytes=1):
    trace = [strict_json(line) for line in text.splitlines()]
    for event in trace:
        check_fields(event, v=1, source_id=source_id)
    require([e["event"] for e in trace] == events, f"expected {events}, got {trace}")
    report = r3.verify_resource_conservation(trace, expect_events=bool(events), expect_abort=abort)
    require(report["peak_bytes"] == capacity, f"wrong allocation {report}")
    for event in trace:
        if event["event"] == "file_read":
            check_fields(event, id=1, buf_id=2, bytes=read_bytes)
        elif event["event"] == "buf_alloc":
            check_fields(event, id=1 if events[0] == "buf_alloc" else 2, bytes=capacity, live_bytes=capacity)
    return trace


def outer_trace(text, source_id):
    """The same numeric IDs may occur simultaneously in two independent states."""
    before, user = text.split("user-start\n")
    user, after = user.split("compiler-resume\n")
    require(before.startswith("compiler-start\n"), "missing compiler state")
    before = before.removeprefix("compiler-start\n")
    require(len(before.splitlines()) == 3, "scratch was released before the user ran")
    trace = resource_trace(before + after, source_id, 4096, [
        "file_open", "buf_alloc", "file_read", "file_read", "buf_free", "file_close"
    ])
    check_fields(trace[0], id=1, slot=0)
    return user


def tools(compiler, expected):
    cc = shutil.which((os.getenv("ZIG") or "zig") if os.name == "nt" else "cc")
    require(cc, "missing C tool")
    return {
        "B": ref.identity(compiler, compiler_pin(expected)),
        "cc": ref.identity(Path(cc), ref.file_digest(Path(cc))),
    }


class Runner:
    """The live and offline paths use the same fixed launch order and exact predictions."""

    def __init__(self, folder, compiler=None, expected=None):
        self.folder = folder.resolve()
        self.live = compiler is not None
        self.work = self.folder / "work"
        self.log = self.folder / "runs.jsonl"
        inputs = {**FIXTURES, SOURCE: (HERE / SOURCE).read_bytes(), HOST: (HERE / HOST).read_bytes()}
        self.source_id = r3.oracle_source_id_pkg([inputs[SOURCE]])[2]
        self.count = 0
        self.metrics = {}
        self.images = {}
        if self.live:
            self.selected = tools(compiler, expected)
            self.folder.mkdir(parents=True, exist_ok=False)
            self.work.mkdir()
            (self.folder / "bytes").mkdir()
            for path, data in inputs.items():
                (self.work / path).write_bytes(data)
            (self.folder / "tools.json").write_bytes(ref.encode(self.selected))
        else:
            self.selected = strict_json((self.folder / "tools.json").read_bytes())
            require(self.selected["B"]["sha256"] == compiler_pin(expected), "wrong B in receipt")
            self.rows = [strict_json(line) for line in self.log.read_bytes().splitlines()]
        self.inputs = {name: ref.digest(data) for name, data in inputs.items()}
        self.inputs["harness"] = ref.file_digest(Path(__file__))
        self.check_inputs()

    def check_inputs(self):
        for name, pin in self.inputs.items():
            path = Path(__file__) if name == "harness" else self.work / name
            require(ref.file_digest(path) == pin, f"input changed: {name}")

    def invoke(self, label, role, args, status=0):
        selected = self.selected[role]
        if self.live:
            start = time.perf_counter_ns()
            row = ref.invoke(role, selected, args, self.work, b"", self.folder)
            row.update(label=label, elapsed_ns=time.perf_counter_ns() - start)
            with self.log.open("ab") as log:
                log.write(json.dumps(row, sort_keys=True).encode() + b"\n")
        else:
            require(self.count < len(self.rows), f"missing execution: {label}")
            row = self.rows[self.count]
        self.count += 1
        stdout = ref.read(self.folder, row["stdout"])
        stderr = ref.read(self.folder, row["stderr"]).decode()
        check_fields(row, label=label, role=role, args=args, cwd=str(self.work), executable=selected,
                     stdin=ref.digest(b""), exit=status)
        return stdout, stderr

    def command(self, label, args, status=0):
        out, err = self.invoke(label, "B", args, status)
        require(not err, f"{label}: {err}")
        return strict_json(out)

    def compile(self, name, source, opt):
        exe = name + r3.exe_suffix()
        args = ["cc", "-target", "x86_64-windows-gnu", "-g0"] if os.name == "nt" else []
        args += ["-std=c11", "-ffp-contract=off", "-O" + opt, source]
        args += ["-lshell32"] if os.name == "nt" else ["-lm"]
        self.invoke(f"compile/{name}", "cc", [*args, "-o", exe])
        binary = self.work / exe
        require(binary.is_file() and not binary.is_symlink(), f"missing regular image {exe}")
        self.selected[name] = {"path": str(binary), "sha256": ref.file_digest(binary)}
        self.images[name] = {"bytes": binary.stat().st_size, "sha256": self.selected[name]["sha256"]}

    def build(self):
        version, err = self.invoke("version", "B", ["--version"])
        require(version.decode().strip() == r3.PINNED_B_VERSION and not err, "wrong B version")
        check_fields(self.command("format", ["fmt", SOURCE, "--check", "--json"]),
                     ok=True, source_id=self.source_id)
        for entry in ENTRIES:
            options = [SOURCE, "--entry", entry]
            pre = self.command(f"check/{entry}", ["check", *options, "--native", "--json"])
            check_fields(pre, ok=True, source_id=self.source_id)
            c, err = self.invoke(f"emit/{entry}", "B", ["emit-c", *options])
            require(not err and c, f"emission failed: {entry}")
            check_fields(pre["native"], c_bytes=len(c), symbol=entry)
            source = f"r4_budget_{entry.removeprefix('entry_')}.c"
            if self.live:
                (self.work / source).write_bytes(c)
            self.inputs[source] = ref.digest(c)
            self.check_inputs()
            for opt in ("0", "2"):
                self.compile(f"{entry}-O{opt}", source, opt)
        self.compile("nested", HOST, "2")

    def parity(self, label, entry, values, expected, *, options=(), fuel=1_000_000,
               events=(), capacity=0, steps=None, path=None, symbol=None, abort=False, read_bytes=1):
        flags = ["--json", "--fuel", str(fuel), *options]
        if entry != "entry_fold":
            flags.append("--resource-trace")
        if values:
            flags += ["--", *map(str, values)]
        routes = {"B": ["run", SOURCE, "--entry", entry], entry + "-O0": [], entry + "-O2": []}
        if entry == "entry_user":
            routes["nested"] = ["compiler.bin"]
        base = None
        for role, prefix in routes.items():
            out, err = self.invoke(label, role, [*prefix, *flags], 0 if path is None else 4)
            if role == "nested":
                err = outer_trace(err, self.source_id)
            trace = resource_trace(err, self.source_id, capacity, list(events), abort, read_bytes)
            reply = strict_json(out)
            check_fields(reply, v=1, ok=path is None, source_id=self.source_id, symbol=symbol or entry)
            if path is None:
                check_fields(reply, value=expected)
                require(0 < reply["steps"] <= fuel, f"unexpected outer steps: {reply}")
                if steps is not None:
                    check_fields(reply, steps=steps)
            else:
                check_fields(reply, code="L001", stage="eval", path=path, steps=fuel)
                require("value" not in reply, f"interrupted request produced a value: {reply}")
                if abort:
                    check_fields(reply, aborted=True, aborted_identities=[1, 2])
                reply = {k: v for k, v in reply.items() if k not in ("file", "line", "column", "message")}
            if base is None:
                base = (reply, trace)
            require(same(base, (reply, trace)), f"{label}: {role} diverged from B")
        require(label not in self.metrics, f"repeated trial {label}")
        self.metrics[label] = {"steps": reply["steps"], "peak_bytes": capacity, "routes": len(routes),
                               "expected": expected if path is None else {"path": path, "code": "L001"}}
        return reply, trace


READ = ["file_open", "buf_alloc", "file_read"]
MANAGED = READ + ["buf_free", "file_close"]
ABORT = READ + ["abort_halt", "supervisor_reclaim", "supervisor_reclaim"]
QUOTA = "err(io_failure(io_error(quota_exceeded),none,0))"


def nested_programs(run):
    for fuel in (0, 1, 2, 3, 999999, 1000000, 1000001):
        path = None if fuel >= FOLD + 3 else {0: [], 1: [0], 2: [3]}.get(fuel, [4])
        run.parity(f"fold/{fuel}", "entry_fold", (), "0", fuel=fuel, steps=FOLD + 3, path=path)
    cases = [(FOLD, fuel, MIB) for fuel in (0, 1, 2, 3, 999999, 1000000, 1000001)]
    cases.extend((n, MAX, MIB) for n in (0, WINDOW - 1, WINDOW, WINDOW + 1, MAX - 3, MAX))
    cases.extend((FOLD, 1000000, limit) for limit in (MIB - 1, 0))
    for n, fuel, quota in cases:
        alloc = "done" if quota >= MIB else "quota_exceeded"
        value = f"ok(budget(67,4096,verdict({alloc}),{charge(n, fuel)}))"
        run.parity(f"account/{n}/{fuel}/{quota}", "main", (n, fuel, quota), value,
                   options=COMPILER_FILE, events=MANAGED, capacity=4096)
    run.parity("outer/exhausted", "main", (FOLD, 1000000, MIB), None, fuel=21,
               options=COMPILER_FILE, events=ABORT, capacity=4096, path=[2, 2, 2, 1, 1, 1],
               symbol="inspect_budget", abort=True)
    run.parity("outer/short", "main", (FOLD, 1000000, MIB), QUOTA, options=(
        *COMPILER_FILE, "--max-bytes", "4095"), events=["file_open", "buf_alloc_fail", "file_close"])
    for slow in (16, 15, 0):
        choice = "16,0,some(7)" if slow == 16 else "15,1,none"
        last = charge(MAX - 3 + int(slow == 15), MAX)
        run.parity(f"max-candidates/{slow}", "entry_candidates", (MAX - 3, MAX, 7, slow),
                   f"ok(comparisons({choice},{last}))", events=["buf_alloc", "buf_free"], capacity=4096)


def physical_resources(run):
    for quota in (MIB, MIB - 1, 0):
        ok = quota == MIB
        _, events = run.parity(
            f"user/{quota}", "entry_user", (), "ok(user_read(1048576,1,85))" if ok else QUOTA,
            options=(*USER_FILE, "--max-bytes", str(quota)), steps=19 if ok else 7,
            events=MANAGED if ok else ["file_open", "buf_alloc_fail", "file_close"],
            capacity=MIB if ok else 0)
        if not ok:
            check_fields(events[1], error="quota_exceeded", bytes=MIB)
    for label, error, trace in [
        ("alloc", "io_error(alloc_failed),none", ["file_open", "buf_alloc_fail", "file_close"]),
        ("cancel", "io_error(cancelled),none", ["file_open", "buf_alloc", "file_cancel", "buf_free", "file_close"]),
        ("dual", "io_error(read_failed),some(io_error(close_failed))",
         ["file_open", "buf_alloc", "file_read_fail", "buf_free", "file_close_fail"]),
    ]:
        run.parity("user/" + label, "entry_user", (), f"err(io_failure({error},0))",
                   options=(*USER_FILE, "--io-fixture", label + ".fix"),
                   events=trace, capacity=0 if label == "alloc" else MIB)
    run.parity("user/abort", "entry_user", (), None, options=USER_FILE, fuel=12,
               path=[2, 2, 2, 2, 0, 0], capacity=MIB, events=ABORT, abort=True)
    for pending in (6, 7, 0):
        tail = (["file_open", "file_open_fail", "file_close"] if pending == 7
                else ["file_open", "file_open", "file_close", "file_close"])
        prefix = ["file_open", "file_close_uncertain", "recovery_transfer"] * pending
        expected = f"recoveries({pending},{QUOTA if pending == 7 else 'ok(2)'})"
        _, events = run.parity(f"pending/{pending}", "entry_recovery", (pending,), expected,
                               options=("--io-fixture", "uncertain.fix"), events=prefix + tail)
        for index in range(pending):
            check_fields(events[index * 3 + 2], id=index + 1, recovery_live=index + 1)
        check_fields(events[len(prefix)], slot=1, id=pending + 1)
        if pending == 7:
            check_fields(events[-2], slot=2, error="quota_exceeded")
        else:
            check_fields(events[-3], slot=2, id=pending + 2)


def checkpoints(run):
    """Commit the returned state only on success. Subsequent steps lack file access."""
    current = f"cursor(phase(reading),{MAX},0,0,0)"
    for invalid in (f"cursor(phase(charging),{MAX},1,67,{MIB})", "cursor(phase(releasing),1,2,67,0)"):
        run.parity("invalid/" + invalid, "entry_resume", (invalid, 1),
                   "err(io_failure(io_error(read_failed),none,0))")
    run.parity("resume/short-read", "entry_resume", (current, 1),
               "err(io_failure(io_error(read_failed),none,0))", options=("--read-file", "0=empty.bin"),
               events=MANAGED, capacity=4096, read_bytes=0)
    for phase, width, remaining, charged, held in (
        ("read", 1, MAX, 0, MIB),
        ("pause", 0, MAX, 0, MIB),
        ("first", 1, MAX - 1, 1, MIB),
        ("bulk", MAX - 2, 1, MAX - 1, MIB),
        ("last", 1, 0, MAX, MIB),
        ("release", 1, 0, MAX, 0),
        ("finished", 1, 0, MAX, 0),
    ):
        if phase in ("first", "release"):
            path = [1, 0, 0] if phase == "first" else [1, 2, 6, 0, 0]
            symbol = "charge_checkpoint" if phase == "first" else "entry_resume"
            run.parity("pause-before/" + phase, "entry_resume", (current, width), None,
                       path=path, symbol=symbol, fuel=32)
        stage = "charging" if remaining else "releasing" if held else "complete"
        wanted = f"ok(cursor(phase({stage}),{remaining},{charged},67,{held}))"
        read = phase == "read"
        reply, _ = run.parity("resume/" + phase, "entry_resume", (current, width), wanted,
                              options=COMPILER_FILE if read else (), events=MANAGED if read else [],
                              capacity=4096 if read else 0, fuel=64)
        current = reply["value"][3:-1]


def suite_and_choices(run):
    for fuel, fault, status in ((14, True, 0), (13, True, 4), (14, False, 1)):
        flags = ["test", "suite.pep", "--json", "--fuel", str(fuel)]
        if fault:
            flags += ["--io-fixture", "alloc.fix"]
        reply = run.command(f"suite/{fuel}/{fault}", flags, status)
        check_fields(reply, ok=status == 0, complete=status != 4, failed=0 if fault else 2,
                     steps=fuel if fault else 10)
        expected = [{"symbol": name, "ok": fault, "steps": 7 if fault else 5,
                     "failure": None if fault else {"code": "false"}}
                    for name in ("test_first", "test_second")]
        check_fields(reply, tests=expected[:1] if status == 4 else expected)
        if status == 4:
            check_fields(reply, code="L001", interrupted="test_second", unstarted=0)
            check_fields(reply["failure"], code="L001", steps=6, path=[4, 1])
    for winner, secondary, status in ((0, "41", 0), (7, "41", 0), (15, "41", 0),
                                      (7, "42", 1), (7, "add(41,1)", 4)):
        choices = ["41"] * 16
        choices[15] = secondary
        choices[winner] = "42"
        flags = ["choose", "selection.pep", "--json", "--path", "[]", "--before", "0", "--fuel", "4"]
        for expr in choices:
            flags.extend(["--candidate", expr])
        reply = run.command(f"choose/{winner}/{status}", flags, status)
        verdicts = {"41": "failed", "42": "pass", "add(41,1)": "exhausted"}
        check_fields(reply, ok=status == 0, verdicts=[verdicts[expr] for expr in choices])
        if status == 0:
            check_fields(reply, choice=winner, expression="42")
        else:
            check_fields(reply, code="L001" if status == 4 else "V002", stage="choose")
            require("choice" not in reply and "source" not in reply, "incomplete choice escaped")


def verify(folder, compiler=None, expected=None):
    run = Runner(folder, compiler, expected)
    run.build()
    nested_programs(run)
    physical_resources(run)
    checkpoints(run)
    suite_and_choices(run)
    run.check_inputs()
    summary = {"ok": True, "source_id": run.source_id, "inputs": run.inputs,
               "executables": run.images, "compiler": run.selected["B"],
               "launches": run.count, "parity_cases": len(run.metrics), "trials": run.metrics}
    output = run.folder / "r4-budget.json"
    if run.live:
        output.write_bytes(ref.encode(summary))
    else:
        require(run.count == len(run.rows), "unexpected additional execution")
        require(same(strict_json(output.read_bytes()), summary), "changed summary or image")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compiler", type=Path)
    mode.add_argument("--replay", action="store_true")
    parser.add_argument("--expected-compiler-sha256")
    parser.add_argument("--evidence-dir", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.evidence_dir, args.compiler, args.expected_compiler_sha256)
    if args.compiler:
        verify(args.evidence_dir, expected=args.expected_compiler_sha256)
    print(json.dumps({key: result[key] for key in ("ok", "launches", "parity_cases", "source_id")}))


if __name__ == "__main__":
    main()
