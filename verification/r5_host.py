"""Installed Stage 0 rehearsal adapter. Run with python -I -B -S.

This private test protocol consumes prepared operations, never general source
syntax. The peer owns a disposable workspace and may request controlled faults.
Only the seed-built PePoLa workers see program inputs. The C driver runs only
after the worker and every output channel have completed successfully.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile
import time
import tracemalloc

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))

import r5_images
from r5_protocol import (
    C, CHUNK, DIAGNOSTIC, OUTPUT, PACKAGE, REPLY, SOURCE, TRANSPORT,
    Failure, Sink, require, sha, transfer,
)
from r6_wire import pack


def target_name():
    key = platform.system(), platform.machine().lower()
    return {("Darwin", "arm64"): "mac-arm64", ("Linux", "aarch64"): "linux-arm64",
            ("Linux", "x86_64"): "linux-x86_64", ("Windows", "amd64"): "windows-x86_64"}[key]


def suffix():
    return ".exe" if os.name == "nt" else ""


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_regular(path, limit):
    try:
        before = path.lstat()
        require(stat.S_ISREG(before.st_mode), "not_regular")
        with path.open("rb") as f:
            require(os.path.samestat(before, os.fstat(f.fileno())), "changed")
            data = f.read(limit + 1)
            after = os.fstat(f.fileno())
        require(len(data) <= limit, "L001")
        require(before.st_mtime_ns == after.st_mtime_ns and before.st_size == len(data), "changed")
        return data
    except FileNotFoundError as exc:
        raise Failure("missing") from exc
    except PermissionError as exc:
        raise Failure("denied") from exc


def snapshot(project, installed):
    """The R6 prepared import plan requests 31 local IDs and embedded math."""
    require(project.is_dir() and not project.is_symlink(), "not_regular")
    sources = []
    remaining = PACKAGE
    for i in range(32):
        path = project / f"m{i:02}.pep" if i != 31 else installed / "stdlib/math.pep"
        raw = read_regular(path, min(SOURCE, remaining))
        remaining -= len(raw)
        sources.append(raw)
    return sources


def inventory(root):
    result = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "identity")
        if path.is_file() and path != root / "bundle.json":
            result[path.relative_to(root).as_posix()] = digest(path)
    return result


def exec_pin(argv, expected, cwd, events, role, timeout=90):
    tool = Path(argv[0])
    require(tool.is_absolute() and tool.is_file(), "missing_tool")
    require(digest(tool) == expected, "identity")
    args = list(map(str, argv))
    event = {"role": role, "argv": args, "sha256": expected, "parent": os.getpid(),
             "cwd": str(cwd), "status": None}
    events.append(event)
    started = time.monotonic_ns()
    try:
        with subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            event["pid"] = proc.pid
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                proc.kill()
                proc.communicate()
                raise Failure("timeout") from exc
    finally:
        event["elapsed_ns"] = time.monotonic_ns() - started
    event.update(status=proc.returncode, stdout=sha(stdout), stderr=sha(stderr),
                 out_bytes=len(stdout), err_bytes=len(stderr))
    require(digest(tool) == expected, "identity")
    return proc.returncode, stdout, stderr


class Session:
    def __init__(self, root, work, manifest_pin):
        self.root = root
        self.work = work
        self.manifest_pin = manifest_pin
        self.previous = 0
        self.cache = None
        self.costs = None
        self.peak = 0
        self.published = False
        self.hits = 0
        self.events = []
        self.check_install()

    def check_install(self):
        meta = read_regular(self.root / "bundle.json", CHUNK)
        require(sha(meta) == self.manifest_pin, "identity")
        self.bundle = json.loads(meta)
        require(self.bundle["target"] == target_name(), "wrong_target")
        require(inventory(self.root) == self.bundle["files"], "asset")

    def worker(self, name, args, stage):
        entry = name + suffix()
        return exec_pin([self.root / entry, *args], self.bundle["files"][entry],
                        stage, self.events, name)

    def compile(self, stage, code, kind, opt, fault):
        cc = Path(self.bundle["driver"])
        if fault == "missing_tool":
            cc = stage / "absent"
        cfile = stage / "program.c"
        exe = stage / ("product" + suffix())
        with cfile.open("xb") as f:
            f.write(code)
        argv = [cc, *self.bundle["driver_args"], "-std=c11", f"-O{opt}",
                "-I", self.root / "native", cfile]
        if kind == 1 and fault != "link":
            argv.append(self.root / "r6_caller.c")
        argv.extend(["-o", exe, "-ffp-contract=off"])
        if platform.system() == "Linux":
            argv.append("-lm")
        if os.name == "nt":
            argv.append("-lshell32")
        status, _, err = exec_pin(argv, self.bundle["driver_sha256"], stage, self.events, "driver")
        if status:
            self.detail["driver_error"] = err[:2048].decode("utf-8", errors="replace")
            raise Failure("link")
        return exe

    def emit(self, req, stage, raw, reuse):
        src = stage / "snapshot"
        src.write_bytes(raw)
        args = [src, req["mode"], req.get("pad", 0), reuse, req.get("fuel", 1000000000),
                req.get("quota", 1048576)]
        fault = req.get("fault")
        if fault in ("double", "deny", "cancel_read"):
            fixture = stage / "failure.txt"
            failure = {"double": b"read_error=read_failed\nread_error_after=3\nclose_error=close_failed",
                       "deny": b"open_error=open_denied", "cancel_read": b"cancel_on_read=1"}
            fixture.write_bytes(b"slot=0\nbytes_hex=4100E282AC\n" + failure[fault] + b"\n")
            args.append(fixture)
        status, payload, diagnostic = self.worker("rehearse", args, stage)
        diagnostic = transfer(diagnostic, req["id"], DIAGNOSTIC, CHUNK)
        try:
            meta = json.loads(diagnostic)
        except ValueError as exc:
            raise Failure("terminal") from exc
        self.detail["worker"] = meta
        if status:
            require(not meta["ok"], "terminal")
            raise Failure(meta["code"], meta.get("secondary") or None)
        require(meta["ok"] and meta["bytes"] == len(payload)
                and not meta["live"] and not meta["handles"] and not meta["recoveries"], "terminal")
        stream = C if req["mode"] else TRANSPORT
        damaged = fault if fault in ("drop", "duplicate", "replace", "stop", "zero", "flush") else ""
        output = transfer(payload, req["id"], stream, OUTPUT, first=3, fault=damaged)
        self.detail["output_sha256"] = sha(output)
        return output, meta

    def build(self, req, stage, project):
        fault = req.get("fault")
        mode = req["mode"]
        require(mode in (1, 2), "mode")
        opt = req.get("opt", 2)
        require(opt in (0, 2), "opt")
        target = req.get("target", self.bundle["target"])
        require(target == self.bundle["target"], "wrong_target")
        dest = self.work / ("result-" + str(req["id"]) + suffix())
        if "destination" in req:
            number = req["destination"]
            require(type(number) is int and 0 < number <= req["id"], "destination")
            dest = self.work / ("result-" + str(number) + suffix())
        require(not os.path.lexists(dest), "occupied")
        sources = snapshot(project, self.root)
        raw = pack(sources, req["values"], offset=req.get("offset", 0))
        if fault == "bad_record":
            raw = raw[:-1] + b"?"
        if fault == "bad_snapshot":
            raw = raw[:12] + b"\x08" + raw[13:]
        self.detail["input"] = sha(raw)
        options = (mode, opt, target, req.get("pad", 0))
        reuse = 8 if not req.get("bypass") else 0
        if self.cache:
            old, previous, _, _, _ = self.cache
            reuse |= 4 | int(raw == old) | (2 if options == previous else 0)
        code, meta = self.emit(req, stage, raw, reuse)
        if fault == "cancel":
            raise Failure("cancelled")
        if meta["reuse"]:
            require(self.cache is not None and reuse == 15 and self.cache[2] == code, "stale")
            _, _, _, image, permissions = self.cache
            exe = stage / ("product" + suffix())
            exe.write_bytes(image)
            exe.chmod(permissions)
        else:
            exe = self.compile(stage, code, mode, opt, fault)
        image = read_regular(exe, r5_images.LIMIT)
        permissions = stat.S_IMODE(exe.stat().st_mode)
        require(r5_images.matches(image, target) and os.access(exe, os.X_OK), "image")
        self.check_install()
        require(snapshot(project, self.root) == sources, "changed")
        size = len(raw) + len(code) + len(image)
        self.peak = max(self.peak, self.retained() + size)
        try:
            os.link(exe, dest)
        except FileExistsError as exc:
            raise Failure("occupied") from exc
        self.published = True
        self.hits += meta["reuse"]
        self.cache = (raw, options, code, image, permissions)
        self.detail.update(image=sha(image), image_bytes=len(image), permissions=permissions,
                           output_path=dest.name, cached_bytes=size)
        return code

    def retained(self):
        return sum(len(self.cache[i]) for i in (0, 2, 3)) if self.cache else 0

    def named(self, stage, name, args, *, flags=(), status=0):
        code, out, err = self.worker(name, ["--json", *flags, "--", *args], stage)
        try:
            reply = json.loads(out)
        except ValueError as exc:
            raise Failure("terminal") from exc
        require(code == status and reply["ok"] == (status == 0), "child")
        return reply, err

    def tests(self, req, stage, project):
        sources = snapshot(project, self.root)
        key = sha(pack(sources, req["values"]))
        budget = req.get("user_fuel", 1000000)
        saved = self.costs
        flags = [bool(saved and saved[0] == key), bool(saved), req.get("io", False),
                 req.get("custom", False) or "user_quota" in req, req.get("cancel", False)]
        decision, _ = self.named(stage, "policy", [saved[1] if saved else 1000000,
                                 budget, *(str(b).lower() for b in flags)])
        result = decision["value"]
        self.detail["policy"] = result
        if result.startswith("decision(true,false,"):
            require(saved is not None and saved[0] == key and saved[1] <= budget, "stale")
            require(snapshot(project, self.root) == sources, "changed")
            self.detail["test"] = saved[2]
            return
        compiler_slot = stage / "compiler"
        compiler_slot.write_bytes(b"CD")
        test, _ = self.named(stage, "budget", [999997, budget, req.get("user_quota", 1048576)],
                             flags=["--fuel", 1000000, "--read-file", f"0={compiler_slot}"])
        self.detail["test"] = test["value"]
        if flags[-1]:
            raise Failure("cancelled")
        require(snapshot(project, self.root) == sources, "changed")
        if (not any(flags[2:]) and result.endswith(",true)")
                and test["value"].startswith("ok(budget(67,4096,verdict(done),charge(verdict(done),")):
            self.costs = key, 1000000, test["value"]

    def edit(self, req, stage, project):
        original = snapshot(project, self.root)
        options = [read_regular(self.work / name, SOURCE) for name in ("first", "second")]
        same = [sha(pack(original, req["values"])), *map(sha, options)] == req["reviewed"]
        choice, _ = self.named(stage, "choose", [*req["scores"], str(same).lower()])
        winner = int(choice["value"])
        require(snapshot(project, self.root) == original, "changed")
        require(options == [read_regular(self.work / name, SOURCE)
                            for name in ("first", "second")], "changed")
        self.detail["choice"] = winner
        return options[winner - 1] if winner else b""

    def execute(self, req):
        self.events = []
        self.published = False
        self.detail = {"events": self.events}
        status, secondary = "ok", None
        rid = req.get("id")
        tracemalloc.reset_peak()
        started = time.monotonic_ns()
        try:
            require(type(rid) is int and self.previous < rid <= 0xffffffff, "request")
            self.previous = rid
            require(type(req.get("version")) is int and req["version"] == 1, "version")
            self.check_install()
            project = self.work / "project"
            data = None
            with tempfile.TemporaryDirectory(prefix=".r5-", dir=self.work) as tmp:
                stage = Path(tmp)
                command = req.get("command")
                if command == "build":
                    data = self.build(req, stage, project)
                elif command in ("library", "echo"):
                    if command == "library":
                        name = req["module"]
                        require(name in ("geometry", "math", "strings"), "missing")
                        asset = f"stdlib/{name}.pep"
                        raw = read_regular(self.root / asset, SOURCE)
                        require(sha(raw) == self.bundle["files"][asset], "asset")
                    else:
                        raw = read_regular(self.work / "input", 524288)
                    data, _ = self.emit(dict(req, mode=0), stage, raw, 0)
                    require(data == raw, "integrity")
                elif command == "test":
                    self.tests(req, stage, project)
                elif command == "divide":
                    status_code, stdout, _ = self.worker("divide", ["--json", "--", req["d"]], stage)
                    self.detail["division"] = json.loads(stdout)
                    if status_code:
                        require(status_code == 3, "child")
                        raise Failure("trap")
                elif command == "pages":
                    paths = [self.work / name for name in ("source.bin", "rows.bin", "candidate.bin")]
                    inputs = [read_regular(p, cap) for p, cap in zip(paths, (PACKAGE, 1644816, 1))]
                    require(req["format"] == "r4-pages-v1" and req["hashes"] == list(map(sha, inputs))
                            and len(inputs[1]) == 1644816, "stale")
                    flags = ["--fuel", 100000000, "--max-bytes", req["limit"], "--resource-trace"]
                    for i, data_in in enumerate(inputs):
                        local = stage / paths[i].name
                        local.write_bytes(data_in)
                        flags.extend(["--read-file", f"{i}={local}"])
                    args = [req["pass"], 102801, req["candidate"], req["session"]]
                    reply, trace = self.named(stage, "pages", args, flags=flags)
                    self.detail.update(page=reply, trace=trace.decode("utf-8"))
                elif command == "edit":
                    data = self.edit(req, stage, project)
                elif command == "channel":
                    self.channel(req, stage)
                elif command == "version":
                    self.detail["version"] = self.bundle["version"]
                else:
                    raise Failure("command")
                if data is not None:
                    private = stage / "payload"
                    with private.open("xb") as stream:
                        require(stream.write(data) == len(data), "write_failed")
                    os.link(private, self.work / f"bytes-{rid}")
                reply = Sink("flush" if req.get("fault") == "report" else "")
                try:
                    transfer(b'{"ok":true}\n', rid, REPLY, CHUNK, sink=reply)
                finally:
                    self.detail["receipt"] = [reply.accepted, reply.flushes]
        except Failure as exc:
            status, secondary = exc.code, exc.secondary
        except OSError as exc:
            status = "H001"
            self.detail["errno"] = exc.errno
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            status = "input"
            self.detail["reason"] = str(exc)[:256]
        self.detail.update(id=rid, status=status, secondary=secondary, published=self.published,
                           hits=self.hits, retained=self.retained(), peak_cache=self.peak,
                           elapsed_ns=time.monotonic_ns() - started,
                           host_peak=tracemalloc.get_traced_memory()[1])
        return self.detail

    def channel(self, req, stage):
        name = req["entry"]
        require(name in ("check_package", "parse_argv_channel", "read_transport", "read_typed_line", "read_session_stream",
                         "validate_fixture_channel", "analyze_source", "read_framed"), "command")
        flags = ["--fuel", 4294967295, "--read-file", f"0={self.work / 'input'}"]
        if req.get("dependencies") == 4:
            for i in range(1, 5):
                flags.extend(["--read-file", f"{i}={self.work / f'dependency-{i}'}"])
        if req.get("fixture"):
            flags.extend(["--io-fixture", self.work / "fixture"])
        result, _ = self.named(stage, name, [0, *req["args"]], flags=flags)
        self.detail["channel"] = result

    def close(self):
        self.cache = self.costs = None


def deliver(result):
    """Keep publication status observable even if the reply reader left."""
    try:
        packet = json.dumps(result).encode("ascii") + b"\n"
        if sys.stdout.buffer.write(packet) != len(packet):
            raise OSError("incomplete response")
        sys.stdout.buffer.flush()
        return True
    except OSError:
        # Prevent the interpreter from retrying a broken stream during exit.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        report = {key: result.get(key) for key in ("id", "status", "published", "image")}
        report["report_error"] = "H001"
        try:
            print(json.dumps(report), file=sys.stderr, flush=True)
        except OSError:
            pass  # Both output channels are gone. The process exit still reports failure.
        return False


def serve(pin):
    tracemalloc.start()
    session = Session(HERE, Path.cwd(), pin)
    try:
        while True:
            raw = sys.stdin.buffer.readline(SOURCE + 3)
            if not raw:
                break
            if raw.endswith(b"\n"):
                raw = raw[:-1].removesuffix(b"\r")
            try:
                require(len(raw) <= SOURCE, "L001")
                obj = json.loads(raw.decode("utf-8"))
                require(isinstance(obj, dict), "input")
                result = session.execute(obj)
            except (ValueError, Failure) as exc:
                session.close()
                result = {"status": getattr(exc, "code", "input"), "hits": 0, "retained": 0}
                return 2 if deliver(result) else 5
            if not deliver(result):
                return 5
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(serve(sys.argv[1]))
