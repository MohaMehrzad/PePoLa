"""Compare a live session to independent, cold requests after each controlled edit."""

from evidence import provenance

from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import select
import subprocess
import tempfile
import threading
import time

from chips import INTEL, LAUNCHER, ROOT, TOOL, host_target, image, require, run, sha
from iteration import graph, label, summary

ENTRY = """module app
use middle
fn main()->u32!{}=forward()
fn test_main()->bool!{}=eq(main(),42)
fn test_independent()->bool!{}=eq(21,21)
"""
MIDDLE = """module middle
use leaf
fn forward()->u32!{}=answer()
"""
LEAF = """module leaf
fn answer()->u32!{}=42
"""


def change(path, text):
    old = path.stat()
    path.write_bytes(text.encode() if isinstance(text, str) else text)
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    require(path.stat().st_mtime_ns == old.st_mtime_ns, "mtime changed")


@contextmanager
def session(path, tool=TOOL, prefix=()):
    proc = subprocess.Popen(
        [*prefix, tool, "session", path],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )

    if os.name == "nt":
        lines = queue.Queue()

        def reader():
            try:
                while True:
                    chunk = proc.stdout.readline()
                    lines.put(chunk)
                    if not chunk:
                        break
            except Exception as exc:
                lines.put(exc)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()

    def send(*args):
        line = "\t".join(map(str, args)).encode() + b"\n"
        require(proc.stdin.write(line) == len(line), "incomplete request")
        proc.stdin.flush()
        if os.name == "nt":
            try:
                reply = lines.get(timeout=30)
            except queue.Empty:
                raise ValueError("session did not reply") from None
            if isinstance(reply, Exception):
                raise reply
        else:
            require(select.select([proc.stdout], [], [], 30)[0], "session did not reply")
            reply = proc.stdout.readline()
        require(reply.endswith(b"\n"), ("session stopped", proc.poll()))
        return json.loads(reply)

    try:
        yield send
        if os.name == "nt":
            proc.stdin.write(b"quit\n")
            proc.stdin.flush()
            proc.stdin.close()
            proc.wait(timeout=5)
            err = proc.stderr.read()
            tail = lines.get(timeout=5)
            require(proc.returncode == 0 and not tail and not err, ("session exit", tail, err))
        else:
            out, err = proc.communicate(b"quit\n", timeout=5)
            require(proc.returncode == 0 and not out and not err, ("session exit", out, err))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def edits(folder):
    main, middle, leaf = (folder / f"{name}.pep" for name in ("main", "middle", "leaf"))
    for path, src in ((main, ENTRY), (middle, MIDDLE), (leaf, LEAF)):
        path.write_text(src, encoding="utf-8", newline="\n")
    steps = []
    with session(folder) as send:

        def compare(name, *args, exit=0, code=None, **hits):
            reply = send(*args)
            reused = reply.pop("reused")
            actual_exit = reply.pop("exit")
            fresh = json.loads(run(TOOL, args[0], folder, *args[1:], "--json", expected=exit))
            require(actual_exit == exit and reply == fresh, (name, reply, fresh))
            require(code == reply.get("code"), (name, code, reply))
            require(all(reused[k] == v for k, v in hits.items()), (name, reused, hits))
            steps.append({"case": name, "exit": exit, "code": code, "reused": reused})
            return reply

        first = compare("cold", "test", checked=0, parsed=0, tests=0)
        compare("warm", "test", checked=5, parsed=3, tests=2)
        compare(
            "one short", "test", "--fuel", str(first["steps"] - 1), exit=4, code="L001", tests=1
        )
        compare("exact fuel", "test", "--fuel", str(first["steps"]), tests=2)
        before = compare("inspect", "inspect", "--path", "[]")
        require(before["before"] == "forward()", before)
        change(leaf, LEAF.replace("42", "43"))
        changed = compare("same size and mtime", "check", checked=4, parsed=2)
        require(changed["source_id"] != first["source_id"], changed)
        require(compare("fresh result", "run")["value"] == "43", "stale value")
        failing = compare("check then test", "test", exit=1, tests=1)
        require(failing["failed"] == 1 and not failing["tests"][0]["ok"], failing)
        compare("failed tests rerun", "test", exit=1, tests=1)
        stale = run(
            TOOL,
            "preview",
            folder,
            "--path",
            "[]",
            "--before",
            "forward()",
            "--expr",
            "42",
            "--base",
            before["source_id"],
            "--json",
            expected=1,
        )
        require(json.loads(stale)["code"] == "V001", "old dependency revision accepted")
        change(leaf, LEAF.replace("42", "true"))
        broken = compare("leaf type error", "check", exit=1, code="T001")
        require(broken["file"] == str(leaf), broken)
        change(leaf, LEAF.replace("42", "add("))
        compare("parse error", "test", exit=1, code="P001")
        change(leaf, LEAF)
        restored = compare("restored after errors", "test", tests=1)
        require(restored == first, "restored result changed")
        change(main, ENTRY.replace("forward()", "answer()"))
        compare("no transitive visibility", "check", exit=1, code="N001")
        change(main, ENTRY)
        change(leaf, LEAF.replace("fn answer", "use app\nfn answer"))
        compare("cycle", "check", exit=1, code="M001")
        change(leaf, LEAF.replace("module leaf", "module other"))
        compare("module name", "check", exit=1, code="M001")
        leaf.unlink()
        compare("missing leaf", "check", exit=1, code="M001")
        target = folder / "other.pep"
        target.write_text(LEAF, encoding="utf-8", newline="\n")
        junction_used = False
        try:
            leaf.symlink_to(target)
        except OSError:
            if os.name != "nt":
                raise
            # Unprivileged Windows accounts without Developer Mode can still create an NTFS junction.
            jtarget = folder / "junction-target"
            jtarget.mkdir(exist_ok=True)
            subprocess.run(["cmd", "/C", "mklink", "/J", str(leaf), str(jtarget)], check=True, capture_output=True)
            junction_used = True
        compare("symlink", "check", exit=1, code="M001")
        if junction_used:
            leaf.rmdir()
        else:
            leaf.unlink()
        leaf.write_text(LEAF, encoding="utf-8", newline="\n")
        compare("valid dependency again", "test", tests=2)
        change(leaf, LEAF.replace("answer()", "answer(x:u32)").replace("=42", "=x"))
        change(middle, MIDDLE.replace("answer()", "answer(42)"))
        compare("signature change", "test", checked=0, tests=0)
        change(leaf, LEAF)
        change(middle, MIDDLE)
        change(main, ENTRY.replace("use middle", "use middle\nuse leaf"))
        compare("graph change", "test", checked=0, tests=0)
        change(main, ENTRY)
        compare("original graph", "test", checked=0, tests=0)
        change(leaf, LEAF.replace("42", "div(1,0)"))
        fault = compare("dependency trap", "run", exit=3, code="trap.divide_zero")
        require(fault["file"] == str(leaf) and fault["symbol"] == "answer", fault)
        compare("trap in suite", "test", exit=1, tests=1)
        change(leaf, LEAF)
        compare("restore after trap", "test", tests=1)
        for command in (["run", "--stdin"], ["run", "--trace"], ["unknown"]):
            refused = send(*command)
            require(refused["exit"] == 2 and refused["code"] == "usage", refused)
        compare("recovery after protocol errors", "test", tests=2)

        target = host_target()
        suffix = ".exe" if target == INTEL else ""

        def build(name, expected, hit=False, opt="2"):
            dest = folder / ("output " + name + suffix)
            reply = send("build", "--target", target, "--opt", opt, "-o", dest)
            require(reply["exit"] == 0 and reply["reused"]["binary"] == hit, reply)
            image(dest, target)
            got = json.loads(run(dest, "--json"))
            require(
                got == json.loads(run(TOOL, "run", folder, "--json")) and got["value"] == expected,
                got,
            )
            steps.append({"case": name, "exit": 0, "reused": reply["reused"]})
            return dest

        original = build("build", "42")
        mode = original.stat().st_mode & 0o777
        digest = sha(original.read_bytes())
        original.write_bytes(b"tampered")
        protected = send("build", "--target", target, "--opt", "2", "-o", original)
        require(
            protected["exit"] == 5
            and protected["code"] == "H001"
            and original.read_bytes() == b"tampered",
            protected,
        )
        cached = build("rebuild after tampering", "42", hit=True)
        require(cached.stat().st_mode & 0o777 == mode, "changed permission bits on reuse")
        steps[-1]["fresh_and_cached_mode"] = oct(mode)
        require(sha(cached.read_bytes()) == digest, "reused a published file")
        build("different optimization", "42", opt="0")
        change(leaf, LEAF.replace("42", "43"))
        build("changed dependency", "43", opt="0")
        build("same dependency", "43", hit=True, opt="0")
        change(leaf, LEAF)
        build("restored dependency", "42", opt="0")
        require(not list(folder.glob(".pepola-*")), "staging directory left behind")

    for raw in (b"x" * 65536 + b"\n", b"x" * 65535 + b"\r", b"\xff\n"):
        reply = json.loads(run(TOOL, "session", folder, data=raw, expected=2))
        require(
            reply["code"] == "usage"
            and reply["ok"] is False
            and reply["exit"] == 2
            and "source_id" not in reply
            and reply["reused"] == {"parsed": 0, "checked": 0, "tests": 0, "binary": False},
            reply,
        )
    return steps


def fallback(folder):
    """A formerly legal function name can shadow the new numeric operation."""
    main, middle, leaf = [folder / f"{stem}.pep" for stem in ("main", "middle", "leaf")]
    root = (
        "module app\nuse middle\nfn main()->f32!{}=hypot3(3.0,4.0,0.0)\n"
        "fn test_length()->bool!{}=eq(main(),5.0)\n"
    )
    helper = "fn hypot3(a:f32,b:f32,c:f32)->f32!{}=99.0\n"
    via = "module middle\nuse leaf\nfn ignored()->bool!{}=true\n"
    main.write_text(root, encoding="utf-8", newline="\n")
    middle.write_text(via, encoding="utf-8", newline="\n")
    leaf.write_text("module leaf\n" + helper, encoding="utf-8", newline="\n")
    results = []
    with session(folder) as send:

        def check(expected, calls, reused, status):
            suite = send("test")
            require(suite["exit"] == status and suite["reused"]["tests"] == reused, suite)
            graph = send("inspect")
            row = send("run")
            require(
                graph["functions"][0]["calls"] == calls and row["value"] == expected, (graph, row)
            )
            require(suite["source_id"] == row["source_id"] == graph["source_id"], row)
            require(json.loads(run(TOOL, "run", folder, "--json"))["value"] == expected, row)
            results.append(
                {"value": expected, "calls": calls, "reused": suite["reused"], "exit": status}
            )

        check("5.0", [], 0, 0)
        check("5.0", [], 1, 0)
        change(main, root.replace("use middle", "use middle\nuse leaf"))
        check("99.0", [3], 0, 1)
        change(leaf, "module leaf\n" + helper.replace("99.0", "5.0"))
        check("5.0", [3], 0, 0)
        check("5.0", [3], 1, 0)
        change(leaf, "module leaf\n" + helper.replace("99.0", "98.0"))
        check("98.0", [3], 0, 1)
        change(main, root)
        check("5.0", [], 0, 0)
        change(middle, "module middle\n" + helper)
        change(main, root.replace("use middle", "use middle\nuse leaf"))
        rejected = send("run")
        require(rejected["code"] == "N001" and rejected["exit"] == 1, rejected)
        change(middle, via)
        change(main, root)
        check("5.0", [], 1, 0)
    return results


def measure(folder):
    path = folder / "graph.pep"
    path.write_bytes(graph(0))
    variants = [graph(0)[:-3] + suffix + b")\n" for suffix in (b"1", b"2")]
    labels = [label(v) for v in variants]
    with session(path) as send:
        require(send("check")["functions"] == 256, "invalid baseline")
        groups = []
        for _ in range(20):
            batch = []
            for i in range(60):
                n = (i + 1) % 2
                change(path, variants[n])
                start = time.perf_counter_ns()
                reply = send("check")
                require(
                    reply["exit"] == 0
                    and reply["source_id"] == labels[n]
                    and reply["functions"] == 256
                    and reply["reused"]["checked"] == 255
                    and reply["reused"]["parsed"] == 0,
                    reply,
                )
                elapsed = time.perf_counter_ns() - start
                if i >= 10:
                    batch.append(elapsed)
            groups.append(batch)
        for n in (0, 1):
            change(path, variants[n])
            reply = send("run", "--entry", "f255", "0")
            require(reply["value"] == str(8 + n) and reply["steps"] == 33, reply)
    return summary(groups)


def main():
    version = run(LAUNCHER, "--version").decode().strip()
    with tempfile.TemporaryDirectory(prefix="pepola session ") as tmp:
        directory = Path(tmp)
        print(
            json.dumps(
                {
                    **provenance(),
                    "compiler": version,
                    "session": edits(directory),
                    "fallback": fallback(directory),
                    "alternating_leaf_checks": measure(directory),
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
