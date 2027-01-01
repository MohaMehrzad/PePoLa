"""Rehearse Phase 5 compiler selectors in private Apple silicon source and kit copies.

This is a route check, not a general process tracer. The unchanged callers choose
the command. The recorder starts short-lived binaries paused, checks the loaded
image and resumes it. For shell launchers it observes the live session or the
process waiting for its C driver. Only the two pinned builds may be substituted.
"""

import argparse
import ctypes
import hashlib
import json
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

SOURCE = "566ff143de1743fd2eaee075eedc04016c3a4d7b8b8d4bc41033ac3b26e565ae"
KIT = "642c3fb21b1c2575f2ab480d7480939bbb75323442a76d8807ff1f48edfef1ed"
HOST = "1642511e292ba72d3898b9e334ffea1c48d6f7300be533846ff362e8b61317e8"
DEFAULT = "ae898670772d9c3b6ac4e0d41da6aa917625549582ee549be7ad91a88cd35867"
CLANG = "47329d4bda4a5d8b231eafd906eb54d319e430157cd435bd89b7809cdbba70af"
LAUNCHER = "72d1555b45837b4b2ae88fac7ecf90d02dd94ccdf7520222801110034018ec88"
ZIG = "c65cd34917923f575448cc0603dd7c2326da0af0e5c323043d090662dcdf351c"
OBJECTS = {
    "cortex-m4": (40, "144f1504fc5947a932e97def7ffde820f354984e1f1f83896795d3ebfb1db596", CLANG),
    "rv32imac": (243, "ae49e84514f587f8f6f926a0951c6f5b275674c1d494ac0167c95a6c56ee2161", ZIG),
}
CARGO_CASES = {
    "commands": ("imported_inspection_identifies_the_original_file", 2),
    "native": ("imported_native_limits_point_to_the_dependency_on_disk", 2),
    "resources": ("phase5_ac16_agent_inspection_selection_and_session_zero_leak", 3),
}
SELECTORS = {
    **{f"cargo-{name}": DEFAULT for name in CARGO_CASES},
    **dict.fromkeys((
        "test-tool", "edit-default", "edit-override", "host-override",
        "iteration-direct", "chips-direct", "chips-copy", "kit-compiler",
        "incremental-session", "incremental-fresh", "launcher-cache",
        "object-cortex-m4", "object-rv32imac", "native-contract",
    ), HOST),
}
# Freeze invocation counts before any trial, including the deliberate substitutions.
COUNTS = {
    "native-contract": 24, "contract-program": 17, "contract-driver": 4,
    "version": 2, "launcher-cold": 1, "launcher-cache": 2, "launcher-rebuilt": 1,
    "kit-compiler": 2, "kit-generated": 2, "incremental-fresh": 2, "incremental-session": 2,
    "iteration-direct": 2, "host-override": 2, "chips-direct": 99, "chips-launcher": 22,
    "clang-child": 22, "decoder-clang": 2, "chips-copy": 28, "chips-generated": 78,
    "test-tool": 7, "edit-default": 12, "edit-override": 12,
    "test-tool-caller": 2, "edit-default-caller": 2, "edit-override-caller": 2,
    **{"cargo-" + key: n + 1 for key, (_, n) in CARGO_CASES.items()},
    **{f"cargo-{key}-caller": 2 for key in CARGO_CASES},
    **{f"object-{name}": 2 for name in OBJECTS},
    **{f"object-{name}-driver": 2 for name in OBJECTS},
    **{f"object-{name}-rejection": 1 for name in OBJECTS},
}
HERE = Path(__file__).resolve()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(path, pin, destination):
    raw = path.read_bytes()
    require(sha(raw) == pin, f"wrong archive: {path.name}")
    with ZipFile(BytesIO(raw)) as archive:
        for member in archive.infolist():
            file = Path(archive.extract(member, destination))
            if member.external_attr >> 16 & 0o111:
                file.chmod(0o700)
    return destination / path.stem


def editor(source, kit):
    name = "integrations/editor/pepola-file-icons.vsix"
    raw = (source / name).read_bytes()
    require(raw == (kit / name).read_bytes(), "kit editor extension differs")
    with ZipFile(BytesIO(raw)) as bundle:
        require(sorted(bundle.namelist()) == sorted([
            "[Content_Types].xml", "extension.vsixmanifest", "extension/package.json",
            "extension/LICENSE.txt", "extension/agent.png", "extension/pep-small.svg",
        ]), "unexpected editor payload")
        manifest = bundle.read("extension/package.json")
    require(manifest == (source / "integrations/editor/package.json").read_bytes(),
            "stale extension manifest")
    package = json.loads(manifest)
    require(not {"main", "browser", "activationEvents", "extensionDependencies"} & package.keys()
            and package["contributes"].keys() == {"languages"}, "new editor execution path")
    return {"sha256": sha(raw), "contributes": ["languages"], "executes": False}


def loaded(pid):
    # Only our own child, or the test compiler directly waiting for this C driver.
    buffer = ctypes.create_string_buffer(4096)
    length = ctypes.CDLL(None).proc_pidpath(pid, buffer, len(buffer))
    require(0 < length < len(buffer), "cannot identify the running test process")
    return Path(os.fsdecode(buffer.value)).resolve(strict=True)


def resume(child, expected):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        pid, status = os.waitpid(child.pid, os.WNOHANG | os.WUNTRACED)
        if pid:
            if not os.WIFSTOPPED(status):
                child.returncode = os.waitstatus_to_exitcode(status)
                raise ValueError(f"observer exited before {expected.name} loaded")
            actual = loaded(pid)
            require(expected.samefile(actual), f"unexpected image loaded: {actual}")
            signature = digest(actual)
            child.send_signal(signal.SIGCONT)
            return actual, signature
        time.sleep(0.002)
    raise ValueError(f"no start observation for {expected.name}")


def store(root, data):
    key = sha(data)
    file = root / "bytes" / key
    if file.exists():
        require(digest(file) == key, "changed evidence")
    else:
        file.write_bytes(data)
    return key


def event(root, **record):
    with (root / "events.jsonl").open("ab") as stream:
        stream.write(json.dumps(record, sort_keys=True).encode() + b"\n")


def events(root):
    return [json.loads(line) for line in (root / "events.jsonl").read_bytes().splitlines()]


def sources(root, args, cwd):
    files = {}
    for arg in args:
        path = cwd / arg
        if path.suffix == ".pep" or path.name == "scene":
            folder = path.parent if path.suffix == ".pep" else path
            if path.name == "sess.pep" and (folder / "d.bin").is_file():
                files[str(folder / "d.bin")] = store(root, (folder / "d.bin").read_bytes())
            for source in folder.glob("*.pep"):
                files[str(source)] = store(root, source.read_bytes())
        elif path.suffix == ".c" and path.is_file():
            files[str(path)] = store(root, path.read_bytes())
    return files


def observe(root, role, cmd, expected, *, cwd=None, data=b"", env=None, artifact=None, launcher=False, alternative=None):
    cwd = Path(cwd or Path.cwd()).resolve()
    image = (cwd / cmd[0]).resolve(strict=True)
    args = list(map(str, cmd[1:]))
    before = digest(image)
    inputs = sources(root, args, cwd)
    # Substitutions are confined to trusted alternative builds in the disposable tree.
    require(before == expected or {before, expected} == {HOST, DEFAULT}
            or (launcher and before == LAUNCHER) or before == alternative, "unknown input binary")
    command = [image, *args] if launcher else [root / "start", image, *args]
    started = time.time_ns()
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            if not launcher:
                path, actual = resume(child, image)
                require(actual == before, f"image changed during start: {role}")
            out, err = child.communicate(data, timeout=180)
        finally:
            if child.poll() is None:
                child.kill()
    if launcher:
        receipts = [row for row in events(root) if row.get("compiler_pid") == child.pid]
        require(len(receipts) == 1, "missing or extra C child")
        receipt = receipts[0]
        path, actual = Path(receipt["compiler"]), receipt["compiler_sha256"]
    require(digest(image) == before and digest(path) == actual, f"image changed: {role}")
    extra = {}
    if role == "clang-child" or role.endswith("-driver"):
        compiler = loaded(os.getppid())
        extra.update(compiler_pid=os.getppid(), compiler=str(compiler), compiler_sha256=digest(compiler))
    if artifact is not None and child.returncode == 0:
        extra["artifact"] = store(root, (cwd / artifact).read_bytes())
        if launcher:
            require(receipt["artifact"] == extra["artifact"], "published bytes differ from C output")
    event(root, role=role, pid=child.pid, parent=os.getpid(), caller=os.getppid(),
          started_ns=started, path=str(path), invoked=str(image), invoked_sha256=before,
          sha256=actual, expected=expected, cwd=str(cwd), args=args, files=inputs,
          stdin=store(root, data), stdout=store(root, out), stderr=store(root, err),
          exit=child.returncode, **extra)
    require(actual == expected, f"identity mismatch: {role}")
    return subprocess.CompletedProcess(cmd, child.returncode, out, err)


def forwarder(path, root, role, binary, pin):
    bridge = shlex.join([sys.executable, "-I", "-B", str(HERE), "_forward", str(root),
                         role, str(binary), pin])
    with path.open("x") as file:
        file.write('#!/bin/sh\nexec ' + bridge + ' "$@"\n')
    path.chmod(0o700)
    return digest(path)


def forward(root, role, binary, pin, *args):
    # Retain the test harness's inputs and output pipes while recording the
    # compiler it selected. This path is only used for finite noninteractive tests.
    if role == "path-driver":
        hooks, rest = os.environ["PATH"].split(os.pathsep, 1)
        require(Path(shutil.which(binary)) == Path(hooks) / binary, "wrong recording wrapper")
        chosen = Path(shutil.which(binary, path=rest)).resolve(strict=True)
        role = "contract-driver" if binary == "cc" else "clang-child"
        if any(Path(arg).name == "chip_driver.c" for arg in args):
            role = "decoder-clang"
        signature = digest(chosen)
        if signature != pin:
            with (Path(root) / "driver-guards.jsonl").open("ab") as record:
                record.write(json.dumps({
                    "role": role, "selector": binary, "expected": pin, "rejected": signature,
                    "path": str(chosen), "args": args, "parent": os.getppid(), "pid": os.getpid(),
                }, sort_keys=True).encode() + b"\n")
            raise ValueError(f"driver identity mismatch: {role}")
        binary = str(chosen)
    is_driver = role in ("clang-child", "decoder-clang") or role.endswith("-driver")
    artifact = args[args.index("-o") + 1] if is_driver else None
    result = observe(Path(root), role, [binary, *args], pin, data=sys.stdin.buffer.read(),
                     artifact=artifact)
    sys.stdout.buffer.write(result.stdout)
    sys.stderr.buffer.write(result.stderr)
    return result.returncode


def both(root, role, binary, substitute, action):
    """A bad result only counts if the same selector rejected the planted image."""
    original = binary.with_suffix(".saved")
    count = len(events(root))
    action()
    first = events(root)[count:]
    require(any(row["role"] == role for row in first), f"unexercised selector: {role}")
    binary.rename(original)
    try:
        shutil.copy2(substitute, binary)
        rejected = False
        try:
            action()
        except (ValueError, RuntimeError, subprocess.CalledProcessError):
            rejected = True
        controls = events(root)[count + len(first):]
        require(rejected and any(row["role"] == role and row["sha256"] != row["expected"]
                                 for row in controls), f"substitution escaped: {role}")
    finally:
        original.replace(binary)


def caller(root, source, target, replacement, role, cmd, count, *, cwd=None, test=False):
    # Use a forwarding executable at the path selected by the untouched driver.
    # The compiler itself lives alongside it. Never change a checkout or archive.
    tool = target.with_suffix(".real")
    target.rename(tool)
    try:
        bridge = forwarder(target, root, role, tool, SELECTORS[role])
        env = {**os.environ, "TMPDIR": str(source.parent)}
        if test:
            env["PEPOLA_TEST_TOOL"] = str(target)

        def trial():
            before = len(events(root))
            result = observe(root, role + "-caller", cmd, digest(Path(cmd[0]).resolve()),
                             cwd=cwd or source, env=env)
            result.check_returncode()
            children = events(root)[before:-1]
            require(len(children) >= 1 and (count is None or len(children) == count)
                    and all(row["role"] == role and row["caller"] == events(root)[-1]["pid"]
                            for row in children), f"wrong child set: {role}")
            require(digest(target) == bridge, "forwarder changed")

        both(root, role, tool, replacement, trial)
    finally:
        tool.replace(target)


def cargo_cases(root, source, host):
    args = ["cargo", "test", "--offline", "--locked", "--release", "--no-run",
            "--message-format=json", "--target-dir", "cargo-out"]
    for name in CARGO_CASES:
        args.extend(["--test", name])
    result = subprocess.run(args, cwd=source, capture_output=True, timeout=240, check=False)
    (root / "cargo.jsonl").write_bytes(result.stdout)
    (root / "cargo.log").write_bytes(result.stderr)
    result.check_returncode()
    drivers = {}
    for line in result.stdout.splitlines():
        item = json.loads(line)
        if item.get("executable") and item["target"]["kind"] == ["test"]:
            drivers[item["target"]["name"]] = Path(item["executable"])
    require(drivers.keys() == CARGO_CASES.keys(), "missing Cargo driver")
    compiler = source / "cargo-out/release/pepola"
    require(digest(compiler) == DEFAULT, "unrecognized Cargo compiler")
    for name, (case, count) in CARGO_CASES.items():
        caller(root, source, compiler, host, "cargo-" + name,
               [drivers[name], "--exact", case, "--test-threads=1"], count)


def python_cases(root, source, alternate):
    check = source / "verification"
    target = source / "target/release/pepola"
    invoke = [Path(sys.executable).resolve(), "-B"]
    custom = source / "custom"
    shutil.copy2(target, custom)
    caller(root, source, custom, alternate, "test-tool",
           [*invoke, "-m", "unittest", "test_fill.FillTests.test_prompt_exposes_only_the_rule_and_slot"],
           None, cwd=check, test=True)
    proof = [*invoke, "verification/order.py", "verification/strict.pep", "--relation", "greater"]
    caller(root, source, target, alternate, "edit-default", proof, None)
    caller(root, source, custom, alternate, "edit-override", [*proof, "--tool", custom], None)


def session(root, module, tool, src, role):
    """Record the actual session while the driver is awaiting the next request."""
    children, lines, requests, errors = [], [], [], []

    def start(*args, **kwargs):
        proc = subprocess.Popen(*args, **kwargs)
        children.append(proc)
        readline = proc.stdout.readline
        write = proc.stdin.write
        communicate = proc.communicate

        def record_write(data):
            requests.append(data)
            return write(data)

        def save_line():
            lines.append(readline())
            return lines[-1]

        def finish(data, **kwargs):
            # POSIX communicate sends the final request via os.write, bypassing stdin.write.
            requests.append(data)
            tail, err = communicate(data, **kwargs)
            lines.append(tail)
            errors.append(err)
            return tail, err

        proc.stdin.write = record_write
        proc.stdout.readline = save_line
        proc.communicate = finish
        return proc

    started = time.time_ns()
    with patch.object(module, "subprocess", SimpleNamespace(PIPE=subprocess.PIPE, Popen=start)):
        options = {} if tool is None else {"tool": tool}
        with module.session(src, **options) as send:
            answer = send("run", "42")
            require(answer["value"] == "some(41)" and answer["steps"] == 8, "session answer")
            proc, = children
            path = loaded(proc.pid)
            actual = digest(path)
            require(send("run", "0")["value"] == "none", "session second answer")
            require(path == loaded(proc.pid), "session changed executable")
    require(digest(path) == actual, "session image changed")
    require(b"".join(requests) == b"run\t42\nrun\t0\nquit\n", "unexpected session input")
    event(root, role=role, pid=proc.pid, parent=os.getpid(), started_ns=started,
          path=str(path), invoked=str(proc.args[0]), invoked_sha256=digest(proc.args[0]),
          sha256=actual, expected=HOST, cwd=str(Path.cwd()), args=list(map(str, proc.args[1:])),
          files={str(src): store(root, src.read_bytes())},
          stdin=store(root, b"".join(requests)), stdout=store(root, b"".join(lines)),
          stderr=store(root, b"".join(errors)), exit=proc.returncode)
    require(actual == HOST, f"identity mismatch: {role}")


def launcher_cases(root, tool, src, alternate, incremental):
    launcher = tool.parents[2] / "pepola"
    cache = tool.parents[1] / ".pepola-images"
    stamp = tool.parents[1] / ".pepola-build.sha256"

    def trial(role):
        session(root, incremental, launcher, src, role)

    trial("launcher-cold")
    require(tool.samefile(cache / HOST), "cold publication")
    trial("launcher-cache")
    shutil.copy2(alternate, cache / DEFAULT)
    tool.unlink()
    tool.hardlink_to(cache / DEFAULT)
    stamp.write_bytes(stamp.read_bytes().replace(HOST.encode(), DEFAULT.encode(), 1))
    try:
        trial("launcher-cache")
    except ValueError as exc:
        require(str(exc) == "identity mismatch: launcher-cache", "wrong launcher rejection")
    else:
        raise ValueError("substituted cache escaped")
    tool.unlink()
    trial("launcher-rebuilt")
    require(tool.samefile(cache / HOST), "bad recovery")
    both(root, "incremental-session", tool, alternate,
         lambda: session(root, incremental, None, src, "incremental-session"))



def legacy_target(root, folder, source, other, target, driver, version_flag):
    """Keep the K object path separate from host execution and device qualification."""
    machine, object_pin, driver_pin = OBJECTS[target]
    require(digest(driver) == driver_pin, "wrong object toolchain")
    folder.mkdir()
    compiler = folder / "pepola"
    shutil.copy2(source / "target/release/pepola", compiler)
    shutil.copy2(source / "examples/previous.pep", folder / "previous.pep")
    role = "object-" + target
    child = folder / ("clang" if target == "cortex-m4" else "zig")
    env = {**os.environ, "PATH": str(folder) + os.pathsep + os.environ["PATH"],
           "ZIG": str(child), "ZIG_LOCAL_CACHE_DIR": str(folder / "cache")}
    forwarder(child, root, role + "-driver", driver, driver_pin)
    obj = folder / "previous.o"
    args = [compiler, "build", "previous.pep", "--target", target, "-o", obj.name, "--json"]

    def build():
        try:
            result = observe(root, role, args, HOST, cwd=folder, env=env, artifact=obj)
            result.check_returncode()
            reply = json.loads(result.stdout)
            require(reply["ok"] is True and reply["target"] == target
                    and reply["symbol"] == "previous", "incorrect object reply")
            require(digest(obj) == object_pin, "changed legacy object")
            header = obj.read_bytes()[:20]
            require(header[:6] == b"\x7fELF\x01\x01" and header[16:18] == b"\x01\x00"
                    and int.from_bytes(header[18:], "little") == machine, "wrong ELF object")
        finally:
            obj.unlink(missing_ok=True)

    both(root, role, compiler, other, build)

    # A forwarding script reports the real version. Its identity must still fail
    # before it can turn an unobserved C invocation into a published object.
    substitute = folder / "alternate"
    substitute.write_text('#!/bin/sh\nexec ' + shlex.quote(str(driver)) + ' "$@"\n')
    substitute.chmod(0o700)
    answer = subprocess.check_output([driver, version_flag], timeout=20)
    require(answer and subprocess.check_output([substitute, version_flag], timeout=20) == answer,
            "different reported driver version")
    child.unlink()
    fake = digest(substitute)
    forwarder(child, root, role + "-driver", substitute, driver_pin)
    rejected = observe(root, role + "-rejection", args, HOST, cwd=folder, env=env)
    require(rejected.returncode == 5 and b"unknown input binary" in rejected.stdout
            and not obj.exists(), "changed object driver accepted or wrong rejection")
    return {"sha256": object_pin, "machine": machine, "driver": driver_pin,
            "rejected_driver": fake, "version": answer.decode().splitlines()[0]}



def instrumented_path(folder, root, cc):
    """Insert the recording wrappers once and preserve the search order after them."""
    hooks = folder / "hooks"
    swapped = folder / "substitute"
    hooks.mkdir()
    swapped.mkdir()
    for selector in ("clang", "cc"):
        forwarder(hooks / selector, root, "path-driver", selector, CLANG)
        other = swapped / selector
        other.write_text('#!/bin/sh\nexec ' + shlex.quote(str(cc)) + ' "$@"\n')
        other.chmod(0o700)
    original = os.pathsep.join([str(cc.parent), os.environ["PATH"]])
    replacement = os.pathsep.join([str(swapped), original])
    for selector in ("clang", "cc"):
        good = Path(shutil.which(selector, path=original)).resolve()
        bad = Path(shutil.which(selector, path=replacement)).resolve()
        require(good == cc and digest(bad) != CLANG, "driver search path changed")
        version = subprocess.check_output([good, "--version"], timeout=20)
        require(version and subprocess.check_output([bad, "--version"], timeout=20) == version,
                "different driver versions")
    return (str(hooks) + os.pathsep + original, str(hooks) + os.pathsep + replacement)


def native_contract(root, source, alternate, normal, swapped):
    """Exercise the real edits.Tool path and both generated contract executables."""
    import edits
    import order

    require(Path(order.__file__).parent == source / "verification", "wrong order driver")
    compiler = source / "target/release/pepola"
    name = source / "verification/strict.pep"
    builds = {}

    def run(args, **options):
        tool = Path(args[0])
        cwd = Path(options["cwd"])
        require(cwd.name.startswith("pepola-contract-"), "expected private contract directory")
        if tool == compiler:
            output = Path(args[args.index("-o") + 1]) if args[1] == "build" else None
            result = observe(root, "native-contract", args, HOST, cwd=cwd, artifact=output)
            if output is not None and result.returncode == 0:
                builds[output] = digest(output)
            return result
        require(tool in builds and tool.parent == cwd, "untracked contract executable")
        replacement = None
        if swap_program:
            other, = (path for path in builds if path != tool)
            replacement = builds[other]
            require(replacement != builds[tool], "equal contract binaries")
            tool.unlink()
            shutil.copy2(other, tool)
        return observe(root, "contract-program", args, builds[tool], cwd=cwd, alternative=replacement)

    def trial():
        builds.clear()
        result = order.verify(name, "greater", native=True)
        require(result["status"] == "proved_within_scope", result)
        require({path.name for path in builds} == {"contract-0", "contract-2"}, "wrong contract builds")
        (root / "contract.json").write_text(json.dumps(result, indent=2) + "\n")

    swap_program = False
    sub = SimpleNamespace(DEVNULL=subprocess.DEVNULL, run=run)
    with patch.object(edits, "subprocess", sub):
        with patch.dict(os.environ, {"PATH": normal}):
            both(root, "native-contract", compiler, alternate, trial)
            swap_program = True
            builds.clear()
            result = order.verify(name, "greater", native=True)
            require(result == {"status": "inconclusive", "reason": "identity mismatch: contract-program"},
                    "generated program replacement escaped")
        swap_program = False
        with patch.dict(os.environ, {"PATH": swapped}):
            builds.clear()
            result = order.verify(name, "greater", native=True)
            require(result["status"] == "inconclusive" and not builds,
                    "contract driver substitution escaped")


def driver_cases(root, source, kit, alternate, cc, chips, incremental):
    from importlib import import_module

    import iteration

    class Calls:
        """Pass callers' real command lines through the observer without rewriting their selectors."""
        def __init__(self, role):
            self.role = role

        def __getattr__(self, name):
            return getattr(subprocess, name)

        def run(self, args, **options):
            tool = Path(args[0])
            if tool in (Path("sysctl"), Path("clang")):
                return subprocess.run(args, check=False, **options)
            params = {"data": options.get("input", b""), "cwd": options.get("cwd")}
            if tool == chips.LAUNCHER:
                return observe(root, "chips-launcher", args, HOST, launcher=True,
                               artifact=args[args.index("-o") + 1], **params)
            if tool.parent == suite:
                if tool.name == "pepola":
                    return observe(root, "chips-copy", args, HOST, **params)
                return observe(root, "chips-generated", args, files[tool.name],
                               alternative=files["previous0"], **params)
            require(tool in (chips.TOOL, override), "unexpected driver selection")
            return observe(root, self.role, args, HOST, **params)

    suite = source.parent / "suite"
    suite.mkdir()
    src = source / "examples/previous.pep"
    override = source / "custom"
    with patch.object(sys, "argv", ["host.py", str(override)]):
        host = import_module("host")
    require(Path(host.__file__).parent == source / "verification", "incorrect host.py")
    with patch.object(host, "subprocess", Calls("host-override")):
        both(root, "host-override", override, alternate,
             lambda: host.invoke(host.TOOL, "run", src, "--json", "42"))
    with patch.object(iteration, "subprocess", Calls("iteration-direct")):
        both(root, "iteration-direct", chips.TOOL, alternate,
             lambda: require(iteration.trial("direct_check", 0)() is not None, "iteration failed"))
    with patch.object(chips, "subprocess", Calls("incremental-fresh")):
        both(root, "incremental-fresh", chips.TOOL, alternate,
             lambda: incremental.run(incremental.TOOL, "run", src, "--json", "42"))

    normal, swapped = instrumented_path(source.parent, root, cc)
    native_contract(root, source, alternate, normal, swapped)
    with patch.object(chips, "subprocess", Calls("chips-direct")):
        both(root, "chips-direct", chips.TOOL, alternate,
             lambda: chips.run(chips.TOOL, "run", src, "--json", "42"))
        with patch.dict(os.environ, {"PATH": normal}):
            files, cases, expected = chips.make_suite(suite, chips.ARM)
        (root / "chips-plan.json").write_text(json.dumps({
            "files": files, "cases": cases, "expected": expected,
        }))
        report = chips.mac_execute(suite, cases, files)
        validated = chips.verify(report, cases, expected, chips.ARM)
        (root / "chips-results.json").write_text(json.dumps(validated, indent=2) + "\n")
        both(root, "chips-copy", suite / "pepola", alternate,
             lambda: chips.run(suite / "pepola", "run", src, "--json", "42"))
        both(root, "chips-generated", suite / "previous2", suite / "previous0",
             lambda: chips.run(suite / "previous2", "--json", "42"))
    with patch.dict(os.environ, {"PATH": swapped}):
        decoder = next(row for row in events(root) if row["role"] == "decoder-clang")
        args = decoder["args"].copy()
        failed = suite / "rejected"
        args[args.index("-o") + 1] = str(failed)
        chips.run("clang", *args, expected=1)
        require(not failed.exists(), "decoder driver substitution published a binary")
        chips.run(chips.LAUNCHER, "build", src, "-o", failed, "--target", chips.ARM, expected=5)
        require(not failed.exists(), "launcher driver substitution published a binary")
    for role, path, other, args in (
        ("kit-compiler", kit / "pepola", alternate, ["run", "examples/previous.pep", "--json", "42"]),
        ("kit-generated", kit / "bin/previous", suite / "previous0", ["--json", "42"]),
    ):
        pin = digest(path)
        def run_kit(role=role, path=path, args=args, pin=pin):
            observe(root, role, [path, *args], pin, cwd=kit,
                    alternative=files["previous0"]).check_returncode()

        both(root, role, path, other, run_kit)


def controls(rows, program, alternate):
    expected_images = {
        **SELECTORS,
        "chips-generated": program,
        "kit-generated": "2f5cb6169c651299b578761ded94f6b491049ab99f0f1bebbec0d76c83587f1b",
    }
    rejected = {}
    for role, expected in expected_images.items():
        selected = [row for row in rows if row["role"] == role and row["expected"] == expected]
        good = [row for row in selected if row["sha256"] == expected]
        bad = [row for row in selected if row["sha256"] != expected]
        other = alternate if role.endswith("generated") else (DEFAULT if expected == HOST else HOST)
        require(good and len(bad) == 1 and bad[0]["sha256"] == other, f"incomplete control: {role}")
        rejected[role] = {"expected": expected, "rejected": other, "pid": bad[0]["pid"],
                          "same_stdout": any(x["stdout"] == bad[0]["stdout"] for x in good)}
    return rejected



def check_contract(rows):
    runs = [row for row in rows if row["role"] == "contract-program"]
    builds = {
        (row["cwd"], Path(row["args"][-1]).name): row["artifact"]
        for row in rows if row["role"] == "native-contract" and "artifact" in row
    }
    require(len(runs) == 17 and len(builds) == 4, "missing native contract cases")
    for row in runs:
        require(builds[(row["cwd"], Path(row["path"]).name)] == row["expected"],
                "contract program detached from build")
    bad = runs[-1]
    require(Path(bad["path"]).name == "contract-0" and bad["sha256"] != bad["expected"]
            and builds[(bad["cwd"], "contract-2")] == bad["sha256"], "wrong contract control")
    require(bad["stdout"] == runs[0]["stdout"], "unexpected contract output")
    return {"expected": bad["expected"], "rejected": bad["sha256"],
            "pid": bad["pid"], "same_stdout": True}


def check_drivers(root):
    rejected = [json.loads(line) for line in (root / "driver-guards.jsonl").read_bytes().splitlines()]
    require([row["role"] for row in rejected] == ["contract-driver", "decoder-clang", "clang-child"],
            "missing driver control")
    for row in rejected:
        selector = "cc" if row["role"] == "contract-driver" else "clang"
        require(row["selector"] == selector and row["expected"] == CLANG != row["rejected"]
                and Path(row["path"]).name == selector and "-o" in row["args"],
                "incorrect driver substitution")
    return rejected


def check_children(rows):
    builds = {"chips-launcher": ("clang-child", CLANG)}
    for name, (_, _, driver) in OBJECTS.items():
        builds["object-" + name] = ("object-" + name + "-driver", driver)
    for row in rows:
        if row["role"] == "native-contract" and "artifact" in row:
            role, pin = "contract-driver", CLANG
        elif row["role"] in builds:
            role, pin = builds[row["role"]]
        else:
            continue
        children = [c for c in rows if c.get("compiler_pid") == row["pid"]]
        require(len(children) == 1, "missing or duplicate C child")
        child, = children
        require(child["role"] == role and child["sha256"] == pin and child["exit"] == 0
                and child["compiler_sha256"] == row["sha256"]
                and child["artifact"] == row["artifact"]
                and any(name.endswith("module.c") for name in child["files"]), "wrong child")
        if row["role"].startswith("object-"):
            require(row["artifact"] == OBJECTS[row["role"][7:]][1], "wrong object")


def summarize(root, attempt, editor_info):
    rows = events(root)
    plan = json.loads((root / "chips-plan.json").read_bytes())
    program = plan["files"]["previous2"]
    alternate = plan["files"]["previous0"]
    require(program != alternate, "generated program substitution needs distinct images")
    rejected = controls(rows, program, alternate)
    rejected["contract-program"] = check_contract(rows)
    check_children(rows)
    counts = {}
    for row in rows:
        role = row["role"]
        counts[role] = counts.get(role, 0) + 1
        if row["sha256"] != row["expected"]:
            require(rejected.get(role, {}).get("pid") == row["pid"], f"unexplained substitution: {role}")
        for key in [row["stdin"], row["stdout"], row["stderr"], *row["files"].values(),
                    *([row["artifact"]] if "artifact" in row else [])]:
            require(len(key) == 64 and set(key) <= set("0123456789abcdef"), "invalid byte reference")
            require(digest(root / "bytes" / key) == key, "changed retained bytes")
    require(counts == COUNTS, "incomplete route inventory")
    require(len(json.loads((root / "chips-results.json").read_bytes())) == 102, "incomplete cases")
    require(json.loads((root / "request.json").read_bytes()) ==
            {"attempt": attempt, "source": SOURCE, "kit": KIT}, "different request")
    return {
        "attempt": attempt, "source": SOURCE, "kit": KIT, "editor": editor_info,
        "counts": counts, "controls": rejected, "chips_cases": 102,
        "objects": json.loads((root / "objects.json").read_bytes()),
        "driver_controls": check_drivers(root),
        "files": {file.name: digest(file) for file in root.iterdir()
                  if file.is_file() and file.name != "record.json"},
        "recorder": digest(HERE), "observer": digest(HERE.with_suffix(".c")),
    }


def verify(root, attempt, ticket):
    data = (root / "record.json").read_bytes()
    require(ticket == {"attempt": attempt, "record_sha256": sha(data)}, "replayed or changed ticket")
    record = json.loads(data)
    require(record == summarize(root, attempt, record["editor"]), "changed route evidence")
    return record


def capture(archive, root, attempt):
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "Apple silicon required")
    require(attempt.strip(), "missing attempt ID")
    root.mkdir(parents=True)
    (root / "bytes").mkdir()
    (root / "events.jsonl").touch(exist_ok=False)
    (root / "request.json").write_text(json.dumps({"attempt": attempt, "source": SOURCE, "kit": KIT}))
    cc = Path(subprocess.check_output(["xcrun", "--find", "clang"], text=True).strip()).resolve()
    require(digest(cc) == CLANG, "review C driver before changing its pin")
    os.environ["SDKROOT"] = subprocess.check_output(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"], text=True).strip()
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", HERE.with_suffix(".c"),
                    "-o", root / "start"], check=True, timeout=30)
    with tempfile.TemporaryDirectory(prefix="pepola-routes-") as tmp:
        wd = Path(tmp).resolve()
        source = unpack(archive / "PePoLa-0.2.3-source.zip", SOURCE, wd)
        kit = unpack(archive / "platforms/mac/kit/PePoLa-0.2.3-mac-arm64.zip", KIT, wd)
        require(digest(kit / "pepola") == HOST, "incorrect kit")
        editor_info = editor(source, kit)
        alternate = wd / "alternate"
        shutil.copy2(archive / "first-pepola", alternate)
        require(digest(alternate) == DEFAULT, "incorrect alternate")
        for tool, pin in [(kit / "pepola", HOST), (alternate, DEFAULT)]:
            version = observe(root, "version", [tool, "--version"], pin)
            require(version.returncode == 0 and version.stdout == b"pepola 0.2.3 (K + modules)\n",
                    "version control failed")
        cargo_cases(root, source, kit / "pepola")
        sys.path.insert(0, str(source / "verification"))
        import chips
        import incremental
        require(chips.ROOT == source and incremental.TOOL == chips.TOOL, "wrong verification sources")
        src = source / "examples/previous.pep"
        launcher_cases(root, chips.TOOL, src, alternate, incremental)
        zig = Path(os.environ.get("ZIG") or Path.home() / "Library/Caches/PePoLa/tools-0.1.0/ziglang/zig")
        objects = {
            name: legacy_target(root, wd / name, source, alternate, name, driver, flag)
            for name, driver, flag in (("cortex-m4", cc, "--version"), ("rv32imac", zig.resolve(), "version"))
        }
        (root / "objects.json").write_text(json.dumps(objects, indent=2) + "\n")
        python_cases(root, source, alternate)
        driver_cases(root, source, kit, alternate, cc, chips, incremental)
        return summarize(root, attempt, editor_info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--archive", type=Path)
    mode.add_argument("--verify-ticket", type=Path)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.verify_ticket:
        ticket = json.loads(args.verify_ticket.read_bytes())
        result = verify(args.output.resolve(), args.attempt, ticket)
        print(json.dumps({"observations": sum(result["counts"].values()),
                          "selectors": len(result["controls"]), "objects": len(result["objects"])}))
        return
    result = capture(args.archive.resolve(), args.output.resolve(), args.attempt)
    path = args.output / "record.json"
    path.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    ticket = {"attempt": args.attempt, "record_sha256": digest(path)}
    verify(args.output.resolve(), args.attempt, ticket)
    print(json.dumps(ticket))


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["_forward"]:
            sys.exit(forward(*sys.argv[2:]))
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"reference routes failed: {error}")
