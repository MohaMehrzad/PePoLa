"""Independent four-target rehearsal runner. The expected bytes stay here."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading

import r4_budget
import r4_sizing
import r5_channels
import r5_host as host
from r5_protocol import OUTPUT, PACKAGE, SOURCE, sha
import r6_program
from r6_wire import pack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXE = host.suffix()
ASSETS = (
    "native/arguments.c", "native/host.c", "native/module.c", "native/module_host.c",
    "native/pepola.h", "native/resources.c", "native/runtime.c",
    "stdlib/geometry.pep", "stdlib/math.pep", "stdlib/strings.pep",
    "src/guide.rs", "src/report.rs",
)
HOST = ("r5_host.py", "r5_images.py", "r5_protocol.py", "r6_wire.py", "r6_caller.c")
CHANNELS = ("check_package", "read_transport", "read_framed", "analyze_source", "read_typed_line",
            "read_session_stream", "parse_argv_channel", "validate_fixture_channel")
ENTRIES = {
    "budget": ("r4_budget.pep", "main"),
    "policy": ("r5_session.pep", "main"),
    "choose": ("r5_session.pep", "choose"),
    "divide": ("r5_session.pep", "divide"),
    "pages": ("r4_pages.pep", "walk_pages"),
    **{name: ("r2_reader.pep", name) for name in CHANNELS},
    "parse_argv_channel": ("r5_argv.pep", "parse_argv_channel"),
}
FAILURES = {"bad_record": "bad_record", "bad_snapshot": "bad_snapshot", "double": "read_failed",
            "drop": "framing", "duplicate": "framing", "replace": "integrity", "stop": "write_failed",
            "zero": "write_failed", "flush": "flush_failed", "missing_tool": "missing_tool",
            "cancel": "cancelled", "link": "link", "deny": "open_denied",
            "cancel_read": "cancelled"}
# Ordered (label, expected status) pairs, with the Windows filename suffix removed.
PLAN_SHA = "0b0ed111ce35cccfe1e0c382fe3d3eeef9572c723bd3f8a876f5ac301fe61887"
COLD = {"cold", "different-opt", "restored-opt", "status-flush", "baseline-dep",
        "changed-dep", "restored-dep", "fresh-after-restart", "dense-large-output",
        "after-oversize-package", "after-bad-frame"}
ZIG = ("cc", "-target", "x86_64-windows-gnu", "-g0", "-s",
       "-fsanitize-undefined-strip-path-components=-1")


def check(condition, message):
    if not condition:
        raise ValueError(str(message))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def inventory_inputs(root=ROOT):
    names = (*HOST, *r6_program.INPUTS, "r6_program.py", "r4_budget.pep", "r4_pages.pep",
             "r5_session.pep", "r5_argv.pep", "r2_reader.pep", "r2_channels.pep", "r2_core.pep",
             "r6_rehearsal.py", "r4_sizing.py", "r5_channels.py", "r2_reader.py",
             "r4_budget.py", "r3_harness.py", "results/reference-r1.json")
    paths = [*ASSETS, *("verification/" + name for name in names)]
    return {name: host.digest(root / name) for name in paths}


def install(root, compiler, pin, cc, evidence):
    root.mkdir()
    check(host.digest(compiler) == pin == r4_budget.compiler_pin(), "unreviewed seed")
    cc_pin = host.digest(cc)
    flags = ZIG if os.name == "nt" else ()
    build = r6_program.build(compiler, cc, root / ("rehearse" + EXE), cflags=flags)
    check(build["compiler_sha256"] == pin and build["cc_sha256"] == cc_pin, "changed build tool")
    events = []
    for name, (source, entry) in ENTRIES.items():
        target = root / (name + EXE)
        status, out, err = host.exec_pin([compiler, "emit-c", HERE / source, "--entry", entry],
                                         pin, HERE, events, "seed", 180)
        check(status == 0 and 0 < len(out) <= OUTPUT, (name, err[:512]))
        libs = ["-lshell32"] if os.name == "nt" else ["-lm"] if sys.platform == "linux" else []
        with tempfile.TemporaryDirectory(prefix="stage-", dir=root.parent) as tmp:
            unit = Path(tmp) / "module.c"
            unit.write_bytes(out)
            status, _, err = host.exec_pin([cc, *flags, "-std=c11", "-O2", "-ffp-contract=off",
                                            unit, *libs, "-o", target],
                                           cc_pin, Path(tmp), events, "driver", 180)
            check(status == 0 and host.digest(unit) == sha(out), (name, err[:512]))
            events[-1].update(c_bytes=sha(out), image=host.digest(target), installed=target.name)
        check(host.r5_images.matches(target.read_bytes(), host.target_name()), name)
    for name in ASSETS:
        path = root / name
        path.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / name, path)
    for name in HOST:
        shutil.copyfile(HERE / name, root / name)
    status, data, _ = host.exec_pin([compiler, "--version"], pin, HERE, events, "version", 15)
    version = data.decode().strip()
    check(not status and version == "pepola 0.2.3 (K + modules)", "seed version")
    bundle = {"version": version, "target": host.target_name(), "seed": pin, "driver": str(cc),
              "driver_sha256": cc_pin, "driver_args": flags, "files": host.inventory(root)}
    write_json(root / "bundle.json", bundle)
    write_json(evidence / "build.json", {"worker": build, "seed_calls": events, "bundle": bundle})
    return host.digest(root / "bundle.json")


def project_files():
    return [f"module m{i:02}\nfn shared()->u32!{{}}={i}\n".encode() for i in range(31)] + [
        (ROOT / "stdlib/math.pep").read_bytes()]


def child_env(tool_dir):
    """Explicit tool path. No source launcher, prior cache or Rust tools on PATH."""
    keep = ("SystemRoot", "SYSTEMROOT", "WINDIR", "TMPDIR", "TMP", "TEMP", "HOME", "USERPROFILE",
            "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATHEXT", "SystemDrive", "NUMBER_OF_PROCESSORS")
    env = {name: os.environ[name] for name in keep if name in os.environ}
    tool_dir.mkdir()
    if os.name != "nt":
        for name in ("ld", "as", "ld.bfd", "xcrun", "dsymutil"):
            if shutil.which(name):
                (tool_dir / name).symlink_to(shutil.which(name))
    env.update(PATH=str(tool_dir), LC_ALL="C", TMPDIR=str(tool_dir.parent),
               ZIG_GLOBAL_CACHE_DIR=str(tool_dir.parent / "zig-global"),
               ZIG_LOCAL_CACHE_DIR=str(tool_dir.parent / "zig-local"))
    for name in ("pepola", "cargo", "rustc"):
        check(not shutil.which(name, path=env["PATH"]), "unexpected compiler")
    return env


class Trial:
    def __init__(self, installed, work, pin, evidence):
        self.root, self.work, self.evidence = installed, work, evidence
        self.work.mkdir(exist_ok=True)
        self.pin = pin
        self.bundle = json.loads((installed / "bundle.json").read_bytes())
        self.env = child_env(work / "tools")
        self.seq = 0
        self.rows = []
        self.proc = None
        self.sources = project_files()
        self.project = self.work / "project"
        self.project.mkdir()
        for index, raw in enumerate(self.sources[:-1]):
            (self.project / f"m{index:02}.pep").write_bytes(raw)
        (self.project / "math.pep").write_bytes(b"wrong local contents")
        self.start()

    def start(self):
        check(host.digest(self.root / "bundle.json") == self.pin, "different bundle")
        check(host.inventory(self.root) == self.bundle["files"], "different worker")
        self.argv = [sys.executable, "-I", "-S", "-B", str(self.root / "r5_host.py"), self.pin]
        self.proc = subprocess.Popen(self.argv, cwd=self.work, env=self.env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def stop(self, status=0):
        self.proc.stdin.close()
        self.proc.stdin = None
        try:
            out, err = self.proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.communicate()
            raise
        check(self.proc.returncode == status and not out and not err,
              (self.proc.returncode, out[:200], err[:1024]))

    def read_reply(self):
        timer = threading.Timer(210, self.proc.kill)
        timer.start()
        try:
            data = self.proc.stdout.readline(OUTPUT + 1)
            check(len(data) <= OUTPUT and data.endswith(b"\n"), "missing or oversized host response")
            return json.loads(data)
        finally:
            timer.cancel()
            timer.join()

    def ask(self, label, expected="ok", **options):
        self.seq += 1
        check(not any(row["label"] == label for row in self.rows), "duplicate label " + label)
        request = {"id": self.seq, "version": 1, "command": "build", "mode": 2,
                   "values": [10, 20, 7], **options}
        planned = {"label": label, "request": request, "expected": expected}
        with (self.evidence / "plan.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps(planned), file=stream)
        self.proc.stdin.write(json.dumps(request).encode() + b"\n")
        self.proc.stdin.flush()
        result = self.read_reply()
        row = dict(planned, result=result, parent=self.proc.pid, host=self.argv)
        self.rows.append(row)
        with (self.evidence / "requests.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps(row), file=stream)
        check(result["status"] == expected and result["id"] == self.seq,
              (label, expected, str(result)[:2600]))
        for event in result["events"]:
            name = event["role"]
            if name == "driver":
                digest, path = self.bundle["driver_sha256"], Path(self.bundle["driver"])
            else:
                digest, path = self.bundle["files"][name + EXE], self.root / (name + EXE)
            check(event["parent"] == self.proc.pid and event["sha256"] == digest and
                  Path(event["argv"][0]) == path and event["pid"] > 0, (label, event))
        check(not list(self.work.glob(".r5-*")), (label, "staging leak"))
        if request["command"] == "build":
            published = (expected == "ok" or request.get("fault") == "report")
            check(result["published"] == published, (label, "unexpected publication"))
            if published:
                self.check_product(label, row)
            elif not request.get("destination"):
                check(not (self.work / f"result-{self.seq}{EXE}").exists(), "partial artifact")
        return result

    def check_product(self, label, row):
        req, result = row["request"], row["result"]
        values, pad, offset = req["values"], req.get("pad", 0), req.get("offset", 0)
        code = r6_program.expected_c(self.sources, values, req["mode"], pad, offset)
        output = (self.work / f"bytes-{self.seq}").read_bytes()
        check(output == code and result["output_sha256"] == sha(code), (label, "wrong C"))
        meta = result["worker"]
        check(meta["count"] == len(values) and meta["sum"] == sum(values)
              and meta["offset"] == offset + sum(len(str(v)) + 1 for v in values[:-1])
              and meta["width"] == len(str(values[-1])) and meta["files"] == 32
              and meta["shared"] == meta["rollbacks"] == meta["table"] == 1
              and meta["ninth"] == r6_program.source_probe(self.sources[8])
              and meta["peak"] <= 832 * 1024 and not meta["live"] and not meta["handles"], meta)
        product = self.work / result["output_path"]
        events = []
        status, out, err = host.exec_pin([product], result["image"], self.work, events, "product")
        check((status, out, err) == (0, f"{sum(values)}\n".encode(), b""), (label, status, out, err))
        with (self.evidence / "products.jsonl").open("a", encoding="utf-8") as stream:
            print(json.dumps({"id": self.seq, "events": events, "expected": sum(values),
                              "stdout": out.decode(), "image": result["image"],
                              "expected_c": sha(code)}), file=stream)


def reuse_and_failures(t):
    t.ask("bad-version", "version", version=0)
    version = t.ask("version", command="version")
    check(version["version"] == "pepola 0.2.3 (K + modules)", "metadata")
    t.ask("library-unknown", "missing", command="library", module="unknown")
    for name in ("geometry", "math", "strings"):
        filename = name + ".pep"
        (t.project / filename).write_bytes(b"wrong local contents")
        reply = t.ask("library-" + name, command="library", module=name)
        expected = (ROOT / "stdlib" / filename).read_bytes()
        check((t.work / f"bytes-{reply['id']}").read_bytes() == expected, name)
        check(reply["output_sha256"] == sha(expected), name)
    first = t.ask("cold")
    baseline = first["worker"]
    check(baseline["reuse"] == 0 and baseline["steps"] > 0, "cold cache")
    product = t.work / first["output_path"]
    if os.name != "nt":
        product.chmod(0o600)
    product.write_bytes(b"outside replacement")
    warm = t.ask("warm")
    check(warm["worker"]["reuse"] == 1 and warm["image"] == first["image"]
          and warm["permissions"] == first["permissions"] and len(warm["events"]) == 1, "bad hit")
    t.ask("occupied", "occupied", destination=first["id"])
    check(product.read_bytes() == b"outside replacement", "clobbered destination")
    changed_opt = t.ask("different-opt", opt=0)
    t.ask("wrong-target", "wrong_target", target="wrong")
    restored_opt = t.ask("restored-opt")
    for r in (changed_opt, restored_opt):
        check(not r["worker"]["reuse"] and r["events"][-1]["role"] == "driver", "false opt hit")
    previous = t.ask("before-faults")
    for fault, expected in FAILURES.items():
        bad = t.ask("fail-" + fault, expected, fault=fault, values=[1, 2, 55],
                    mode=1 if fault == "link" else 2)
        if fault == "double":
            check(bad["secondary"] == "close_failed", "lost cleanup cause")
        if fault == "link":
            check(bad["events"][-1]["role"] == "driver" and bad["events"][-1]["status"], "link")
            check("main" in bad["driver_error"].lower(), bad["driver_error"])
        check(bad["retained"] == previous["retained"] and bad["hits"] == previous["hits"], fault)
        good = t.ask("recover-" + fault)
        check(good["worker"] == previous["worker"] and good["hits"] == previous["hits"] + 1
              and good["image"] == previous["image"], "state survived failure incorrectly")
        previous = good

    for tag, expected, args in (
        ("fuel", "L001", {"fuel": 1}), ("quota", "quota_exceeded", {"quota": 1}),
        ("overflow", "L001", {"pad": OUTPUT}),
    ):
        bad = t.ask("reject-" + tag, expected, **args)
        check(bad["worker"]["live"] == bad["worker"]["handles"] == 0, tag)
        t.ask("recover-" + tag)
    published = t.ask("status-flush", "flush_failed", values=[17, 5], fault="report")
    check(published["receipt"] == [12, 1], "flush fault before successful write")
    t.ask("occupied-after-flush", "occupied", destination=published["id"])
    check(host.digest(t.work / published["output_path"]) == published["image"], "publication lost")
    check(t.ask("recover-report", values=[17, 5])["worker"]["reuse"] == 1, "retry")

    dep = t.project / "m08.pep"
    before = dep.stat()
    saved = dep.read_bytes()
    t.ask("baseline-dep")
    dep.write_bytes(saved.replace(b"=8", b"=4"))
    os.utime(dep, ns=(before.st_atime_ns, before.st_mtime_ns))
    t.sources[8] = dep.read_bytes()
    changed = t.ask("changed-dep")
    check(changed["worker"]["reuse"] == 0 and changed["worker"]["ninth"] != baseline["ninth"],
          "timestamp-only hit")
    dep.write_bytes(saved)
    os.utime(dep, ns=(before.st_atime_ns, before.st_mtime_ns))
    t.sources[8] = saved
    check(t.ask("restored-dep")["worker"] == baseline, "changed module identity")
    dep.unlink()
    t.ask("missing-import", "missing")
    dep.write_bytes(saved)
    t.ask("after-missing")
    dep.unlink()
    dep.symlink_to(t.project / "m09.pep")
    t.ask("symlink-import", "not_regular")
    dep.unlink()
    dep.write_bytes(saved)
    t.ask("after-symlink")
    dep.write_bytes(b"x" * (SOURCE + 1))
    t.ask("oversize-file", "L001")
    dep.write_bytes(saved)
    t.ask("after-oversize-file")
    (t.project / "math.pep").unlink()
    check(t.ask("embedded-wins")["worker"]["reuse"] == 1, "local sibling shadowed embedded math")

    for name in ("native/resources.c", "stdlib/math.pep", "budget" + EXE):
        asset = t.root / name
        origin = asset.read_bytes()
        permissions = asset.stat().st_mode
        asset.unlink()
        t.ask("missing-" + name, "asset")
        asset.write_bytes(origin)
        asset.chmod(permissions)
        t.ask("restore-" + name)
        asset.write_bytes(origin + b"\n")
        t.ask("different-" + name, "asset")
        asset.write_bytes(origin)
        asset.chmod(permissions)
        t.ask("restore-bytes-" + name)
    t.stop()
    t.start()
    reset = t.ask("fresh-after-restart")
    check(reset["worker"] == baseline and not reset["hits"], "surviving request state")


def storage_and_programs(t):
    for mode in (1, 2):
        t.ask(f"profile-{mode}-30", mode=mode, values=[10, 20])
        t.ask(f"profile-{mode}-37", mode=mode, values=[10, 20, 7])
        t.ask(f"profile-{mode}-wide", mode=mode, values=[10, 20, 251], offset=197)
        t.ask(f"profile-{mode}-fresh", mode=mode, values=[secrets.randbelow(10000) for _ in range(6)])
    saved = t.sources[:]
    remaining = PACKAGE - sum(map(len, saved))
    for i in range(31):
        extra = min(SOURCE - len(saved[i]), remaining)
        t.sources[i] += b" " * extra
        (t.project / f"m{i:02}.pep").write_bytes(t.sources[i])
        remaining -= extra
    check(not remaining, "missing capacity")
    large = t.ask("dense-large-output", values=list(range(64)), pad=1048577)
    check(large["worker"]["bytes"] > 1048576 and large["worker"]["chunks"] > 16, "chunking")
    with (t.project / "m30.pep").open("ab") as f:
        f.write(b" ")
    t.ask("oversize-package", "L001")
    for index, source in enumerate(saved[:-1]):
        (t.project / f"m{index:02}.pep").write_bytes(source)
    t.sources = saved
    t.ask("after-oversize-package")


def test_and_edit(t):
    before = t.ask("divide-before", command="divide", d=1)["division"]
    broken = t.ask("divide-zero", "trap", command="divide", d=0)["division"]
    after = t.ask("divide-after", command="divide", d=1)["division"]
    check(before == after and after["steps"] == 3 and after["value"] == "16"
          and broken["code"] == "trap.divide_zero" and broken["steps"] == 3, "trap reset")
    limited = t.ask("quota-first", command="test", user_quota=0)
    check("quota_exceeded" in limited["test"], "ignored quota")
    cold = t.ask("suite-cold", command="test")
    check("quota_exceeded" not in cold["test"] and len(cold["events"]) == 2, "cached failure")
    warm = t.ask("suite-warm", command="test")
    check(cold["test"] == warm["test"] and len(warm["events"]) == 1
          and warm["policy"] == "decision(true,false,1000000,true)", warm)
    short = t.ask("suite-short", command="test", user_fuel=999999)
    check("999999,some(4),none" in short["test"] and len(short["events"]) == 2, short)
    lowered = t.ask("quota-after-hit", command="test", user_quota=0)
    check(limited["test"] == lowered["test"] and len(lowered["events"]) == 2, "quota reuse")
    for option in ("custom", "io", "cancel"):
        reply = t.ask("suite-" + option, "cancelled" if option == "cancel" else "ok",
                      command="test", **{option: True})
        check(len(reply["events"]) == 2 and reply["policy"].startswith("decision(false,true,"), option)
    check(t.ask("suite-recover", command="test")["test"] == cold["test"], "budget corruption")
    original = t.sources[0]
    (t.work / "first").write_bytes(b"first proposed bytes")
    (t.work / "second").write_bytes(b"second proposed bytes")
    reviewed = [sha(pack(t.sources, [10, 20, 7])), host.digest(t.work / "first"),
                host.digest(t.work / "second")]
    dep = t.project / "m08.pep"
    for name, scores, wanted in (("win", [4, 2], b"second proposed bytes"), ("tie", [2, 2], b""),
                                 ("stale", [2, 3], b"")):
        if name == "stale":
            dep.write_bytes(t.sources[8] + b" ")
        result = t.ask("edit-" + name, command="edit", scores=scores, reviewed=reviewed)
        check((t.work / f"bytes-{result['id']}").read_bytes() == wanted, name)
    dep.write_bytes(t.sources[8])
    (t.work / "second").write_bytes(b"replaced candidate")
    stale = t.ask("candidate-changed", command="edit", scores=[4, 2], reviewed=reviewed)
    check(not stale["choice"] and not (t.work / f"bytes-{stale['id']}").read_bytes(), "stale winner")
    check((t.project / "m00.pep").read_bytes() == original, "edit changed source")


def terminal(t):
    t.proc.stdin.write(b"\xff\n")
    t.proc.stdin.flush()
    result = t.read_reply()
    check(result == {"status": "input", "hits": 0, "retained": 0}, result)
    t.stop(2)
    t.start()
    fresh = t.ask("after-bad-frame")
    check(not fresh["hits"] and not fresh["worker"]["reuse"], "session failed to reset")


def lost_reader(t):
    """Break the real reporting pipe before starting the isolated host."""
    work = t.work / "report-test"
    work.mkdir()
    shutil.copytree(t.project, work / "project")
    request = {"id": 1, "version": 1, "command": "build", "mode": 2, "values": [10, 20]}
    packet = json.dumps(request).encode() + b"\n"
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb") as output:
        proc = subprocess.run(t.argv, stdout=output, stderr=subprocess.PIPE, input=packet,
                              env=t.env, cwd=work, timeout=210)
    check(proc.returncode == 5, ("broken reader", proc.returncode, proc.stderr[:500]))
    detail = json.loads(proc.stderr)
    product = work / ("result-1" + EXE)
    digest = host.digest(product)
    check(detail == {"id": 1, "status": "ok", "published": True, "report_error": "H001",
                     "image": digest}, detail)
    replay = subprocess.run(t.argv, capture_output=True, input=packet, cwd=work, env=t.env,
                            timeout=60, check=True)
    check(json.loads(replay.stdout)["status"] == "occupied" and host.digest(product) == digest,
          "report retry replaced product")
    events = []
    status, value, error = host.exec_pin([product], digest, work, events, "product")
    check((status, value, error) == (0, b"30\n", b""), "broken report damaged program")
    write_json(t.evidence / "broken-reader.json", {"request": request, "exit": proc.returncode,
               "diagnostic": detail, "retry": json.loads(replay.stdout), "events": events,
               "stdout": value.decode()})



def pages(t):
    _, raw, rows = r4_sizing.dense_project()
    (t.work / "source.bin").write_bytes(raw)
    (t.work / "rows.bin").write_bytes(rows)
    for name, spec in r4_sizing.MODELS.items():
        full = name == "P8"
        candidate = b"7" if full else b""
        (t.work / "candidate.bin").write_bytes(candidate)
        args = {"command": "pages", "pass": spec["modes"][-1], "candidate": spec["candidate"],
                "session": spec["session"], "format": "r4-pages-v1", "limit": spec["live"],
                "hashes": list(map(sha, [raw, rows, candidate]))}
        t.ask(name + "-stale", "stale", **dict(args, format="r4-pages-v0"))
        bad = t.ask(name + "-tight", **dict(args, limit=spec["live"] - 1))
        check("quota_exceeded" in bad["page"]["value"], name)
        expected = r4_sizing.page_result("dense", args["pass"], raw, full)
        cold = t.ask(name + "-pages", **args)
        warm = t.ask(name + "-repeat", **args)
        check(cold["page"] == warm["page"] and cold["trace"] == warm["trace"], name)
        metrics = r4_sizing.verify_resource_conservation(cold["trace"], max_bytes=spec["live"])
        check(metrics["peak_bytes"] == spec["live"] and cold["page"]["value"] == expected, name)


def check_build_inputs(temp, pins):
    replica = temp / "changed"
    for name in pins:
        dest = replica / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    check(inventory_inputs(replica) == pins, "initial source inventory")
    for name in ("stdlib/math.pep", "verification/r6_program.pep"):
        path = replica / name
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        check(inventory_inputs(replica) != pins, "stale rehearsal accepted")
        path.write_bytes(original)
    check(inventory_inputs(replica) == pins, "restored source inventory")
    shutil.rmtree(replica)


def records(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def expected_children(row):
    req, label, status = row["request"], row["label"], row["expected"]
    command = req["command"]
    if status in {"version", "occupied", "asset", "not_regular", "missing", "wrong_target",
                  "stale"} or label in ("oversize-file", "oversize-package") or command == "version":
        return []
    if command == "library":
        return [("rehearse", 0)]
    if command == "channel":
        return [(req["entry"], 0)]
    if command == "divide":
        return [("divide", 3 if status == "trap" else 0)]
    if command in ("edit", "pages"):
        return [("choose" if command == "edit" else "pages", 0)]
    if command == "test":
        return [("policy", 0)] + ([] if label in ("suite-warm", "suite-recover") else [("budget", 0)])
    check(command in ("echo", "build"), command)
    if status == "link":
        return [("rehearse", 0), ("driver", 1)]
    if label in COLD or label.startswith("profile-"):
        return [("rehearse", 0), ("driver", 0)]
    if status in ("bad_record", "bad_snapshot"):
        return [("rehearse", 1)]
    if status in ("read_failed", "open_denied", "quota_exceeded") or label == "fail-cancel_read":
        return [("rehearse", 5)]
    return [("rehearse", 4 if status == "L001" else 0)]


def verify_records(evidence, pin, receipt=None):
    if receipt is not None:
        check(host.digest(evidence / "summary.json") == receipt, "wrong external receipt")
    summary = json.loads((evidence / "summary.json").read_bytes())
    freeze = json.loads((evidence / "freeze.json").read_bytes())
    check(freeze["attempt"] == summary["attempt"] and freeze["plan"] == PLAN_SHA
          and freeze["seed"] == pin, "record identity")
    files = {p.name: host.digest(p) for p in evidence.iterdir() if p.name != "summary.json"}
    check(summary["files"] == files and summary["seed"] == pin, "evidence identity")
    rows = records(evidence / "requests.jsonl")
    plan = records(evidence / "plan.jsonl")
    products = records(evidence / "products.jsonl")
    build = json.loads((evidence / "build.json").read_bytes())
    bundle = build["bundle"]
    check(bundle["seed"] == pin == build["worker"]["compiler_sha256"], "compiler identity")
    version = ".exe" if bundle["target"] == "windows-x86_64" else ""
    seed = build["seed_calls"]
    roles = [("seed", pin), ("driver", bundle["driver_sha256"])] * len(ENTRIES)
    check([(e["role"], e["sha256"]) for e in seed] == roles + [("version", pin)]
          and all(e["status"] == 0 for e in seed), "seed route")
    for i, name in enumerate(ENTRIES):
        emit, driver = seed[2*i:2*i + 2]
        check(emit["stdout"] == driver["c_bytes"] and driver["installed"] == name + version
              and driver["image"] == bundle["files"][name + version], "worker identity")
    check(bundle["files"]["rehearse" + version] == build["worker"]["sha256"], "bridge identity")
    pairs = [(p["label"].replace("budget.exe", "budget"), p["expected"]) for p in plan]
    check(sha(json.dumps(pairs, separators=(",", ":")).encode()) == PLAN_SHA, "changed trial plan")
    checks = json.loads((evidence / "channels.json").read_bytes())
    check(set(checks) == {p["label"] for p in plan if p["label"].startswith("a6-")}
          and len(checks) == summary["channels"], "channel coverage")
    check(sum(len(r["result"]["events"]) for r in rows) == summary["children"]
          and sum(p["expected"] != "ok" for p in plan) == summary["negative_controls"], "counts")
    broken = json.loads((evidence / "broken-reader.json").read_bytes())
    check(broken["exit"] == 5 and broken["diagnostic"]["published"]
          and broken["retry"]["status"] == "occupied" and broken["stdout"] == "30\n"
          and broken["events"][0]["sha256"] == broken["diagnostic"]["image"], "report failure")
    check(len(rows) == len(plan) == summary["requests"], "incomplete execution")
    check(len({row["label"] for row in plan}) == len(plan), "duplicated case")
    index = 0
    for i, (predicted, observed) in enumerate(zip(plan, rows), 1):
        check(all(predicted[k] == observed[k] for k in ("label", "request", "expected")), i)
        result = observed["result"]
        check(i == result["id"] == predicted["request"]["id"] and
              result["status"] == predicted["expected"], i)
        check([(e["role"], e["status"]) for e in result["events"]] ==
              expected_children(predicted), ("child route", predicted["label"]))
        published = predicted["request"]["command"] == "build" and (
            predicted["expected"] == "ok" or predicted["label"] == "status-flush")
        check(result["published"] is published, ("publication", i))
        if predicted["label"].startswith("library-"):
            name = predicted["label"].removeprefix("library-")
            check(predicted["request"].get("command") == "library" and
                  predicted["request"].get("module") == name, ("library identity", i))
            if predicted["expected"] == "ok":
                path = f"stdlib/{name}.pep"
                check(result.get("output_sha256") == bundle["files"][path] == freeze["files"][path],
                      ("library bytes", i))
        for child in result["events"]:
            role = child["role"]
            expected = bundle["driver_sha256"] if role == "driver" else bundle["files"][role + version]
            check(child["sha256"] == expected and child["parent"] == observed["parent"], i)
        if result["published"]:
            check(index < len(products), "missing product")
            p = products[index]
            index += 1
            check(p["id"] == i and p["image"] == result["image"] == p["events"][0]["sha256"]
                  and p["expected_c"] == result["output_sha256"] and p["events"][0]["status"] == 0
                  and p["stdout"] == str(sum(predicted["request"]["values"])) + "\n", i)
    check(index == len(products) == summary["programs"], "publication count")
    return summary


def run(compiler, output, expected=None):
    attempt = secrets.token_hex(16)
    ticket = output.parent / (output.name + ".ticket.json")
    check(not os.path.lexists(ticket), "use a new ticket path")
    pin = r4_budget.compiler_pin(expected)
    compiler = compiler.resolve(strict=True)
    check(host.digest(compiler) == pin, "incorrect seed")
    tool = shutil.which((os.getenv("ZIG") or "zig") if os.name == "nt" else "cc")
    check(tool, "missing C driver")
    cc = Path(tool).absolute()
    output.mkdir(parents=True)
    inputs = inventory_inputs()
    write_json(output / "freeze.json", {"attempt": attempt, "plan": PLAN_SHA,
               "files": inputs, "seed": pin, "python": sys.version,
               "python_sha256": host.digest(Path(sys.executable)), "target": host.target_name(),
               "driver_sha256": host.digest(cc), "faults": FAILURES, "models": r4_sizing.MODELS})
    with tempfile.TemporaryDirectory(prefix="r6 build ") as src, tempfile.TemporaryDirectory(
            prefix="r6 relocated ") as dest:
        temp, moved = Path(src).resolve(), Path(dest).resolve()
        check_build_inputs(temp, inputs)
        original = temp / "bundle"
        work = moved / "work"
        work.mkdir()
        write_json(output / "channel-reference.json", r5_channels.prepare(compiler, work))
        manifest = install(original, compiler, pin, cc, output)
        check(inventory_inputs() == inputs and host.digest(compiler) == pin, "changed build inputs")
        installed = moved / "bin"
        original.rename(installed)
        trial = Trial(installed, work, manifest, output)
        try:
            reuse_and_failures(trial)
            pages(trial)
            storage_and_programs(trial)
            test_and_edit(trial)
            channels = r5_channels.exercise(trial)
            write_json(output / "channels.json", channels)
            terminal(trial)
            lost_reader(trial)
        finally:
            if trial.proc.poll() is None:
                trial.stop()
        check(host.inventory(installed) == trial.bundle["files"], "asset not restored")
    reports = [r["result"] for r in trial.rows]
    metrics = {"ok": True, "seed": pin, "target": host.target_name(), "bundle": manifest,
               "attempt": attempt,
               "requests": len(reports), "programs": sum(r["published"] for r in reports),
               "negative_controls": sum(r["status"] != "ok" for r in reports),
               "host_peak_traced_bytes": max(r["host_peak"] for r in reports),
               "cache_replacement_bytes": max(r["peak_cache"] for r in reports),
               "channels": len(channels), "children": sum(len(r["events"]) for r in reports),
               "files": {p.name: host.digest(p) for p in output.iterdir()}}
    write_json(output / "summary.json", metrics)
    receipt = host.digest(output / "summary.json")
    validated = verify_records(output, pin, receipt)
    with ticket.open("x", encoding="utf-8") as f:
        print(json.dumps({"attempt": attempt, "sha256": receipt}), file=f)
    return dict(validated, receipt=receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--expected-compiler-sha256")
    parser.add_argument("--evidence-dir", type=Path, required=True)
    options = parser.parse_args()
    result = run(options.compiler, options.evidence_dir.resolve(), options.expected_compiler_sha256)
    print(json.dumps({k: v for k, v in result.items() if k != "files"}))


if __name__ == "__main__":
    main()
