"""Reproduce the 0.2.1 audit witnesses against the preserved Mac kit and this checkout."""

import argparse
import errno
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zipfile

from chips import HERE, ROOT, TOOL, require, run, sha
from evidence import member_bytes, provenance, regular
from package import VERSION

OLD = "0.2.1"
FROZEN = "9de36c3761e7123c68bcd0559c829d9fa86f956313939d33810cfc4813ba5c5f"
UNIT = "some(vec3(1.0,0.0,0.0))"
TRAP = "trap.nonfinite"


def compare(tool, version, folder):
    current = version == VERSION
    folder.mkdir()

    def request(command, path="-", *args, source="", expected=0):
        raw = run(
            tool,
            command,
            path,
            "--json",
            *args,
            data=source.encode(),
            cwd=folder,
            expected=expected,
        )
        reply = json.loads(raw)
        require(reply["tool_version"] == version and reply["ok"] is (expected == 0), reply)
        return reply

    numeric = []
    for name, inputs, old, new in (
        ("blend", "-2.0e38 2.0e38 0.0", TRAP, "-1.99999994e38"),
        ("blend", "-2.0e38 2.0e38 0.5", TRAP, "0.0"),
        ("blend", "-2.0e38 2.0e38 1.0", TRAP, "1.99999994e38"),
        ("blend", "33554432.0 1.0 1.0", "0.0", "1.0"),
        ("blend", "1.0 1.0e-8 1.0", "0.0", "9.99999994e-9"),
        ("blend", "-1.0 -1.0e-8 1.0", "0.0", "-9.99999994e-9"),
        ("magnitude", "vec3(1.0e20,0.0,0.0)", TRAP, "1.00000002e20"),
        ("norm", "vec3(1.0e20,0.0,0.0)", TRAP, UNIT),
        ("norm", "vec3(1.0e-23,0.0,0.0)", "none", UNIT),
        ("norm", "vec3(2.7e-23,0.0,0.0)", "some(vec3(7.21270978e-1,0.0,0.0))", UNIT),
        ("norm", "vec3(4.5e-23,0.0,0.0)", "some(vec3(1.20211816,0.0,0.0))", UNIT),
        ("norm", "vec3(41.0,0.0,0.0)", "some(vec3(9.9999994e-1,0.0,0.0))", UNIT),
        ("norm", "vec3(0.0,0.0,0.0)", "none", "none"),
        ("snapshot", "", "some(10)", "some(10)"),
    ):
        answer = new if current else old
        reply = request(
            "run",
            HERE / "boundaries.pep",
            "--entry",
            name,
            "--",
            *inputs.split(),
            expected=3 if answer == TRAP else 0,
        )
        actual = reply.get("value", reply.get("code"))
        require(actual == answer, (name, inputs, answer, reply))
        if name == "snapshot":
            require(reply["steps"] == 12, "changed read order or fuel")
        numeric.append({"entry": name, "input": inputs, "result": actual, "steps": reply["steps"]})

    for module, n in (("red", 7), ("blue", 12)):
        (folder / (module + ".pep")).write_text(
            f"module {module}\nstruct state(x:u32)\nfn helper()->state!{{}}=state({n})\n"
            f"fn {module}_value()->u32!{{}}=field(helper(),x)\n"
        )
    (folder / "main.pep").write_text(
        "module app\nuse red\nuse blue\nfn main()->u32!{}=add(red_value(),blue_value())\n"
    )
    sibling = request("run", "main.pep", expected=0 if current else 1)
    result = sibling.get("value", sibling.get("code"))
    require(result == ("19" if current else "N001"), sibling)
    (folder / "main.pep").write_text("module app\nuse math\nfn min_u32()->u32!{}=0\n")
    conflict = request("check", "main.pep", expected=1)
    require(
        conflict["code"] == "N001"
        and conflict["file"] == ("main.pep" if current else "std/math.pep"),
        conflict,
    )
    (folder / "std").mkdir()
    local = "std/math.pep"
    (folder / local).write_text("module app\nuse math\nfn main()->u32!{}=min_u32(9,10)\n")
    replies = run(tool, "session", local, cwd=folder, data=b"check\ncheck\nquit\n").splitlines()
    reused = [json.loads(row)["reused"]["parsed"] for row in replies]
    require(reused == [0, 2 if current else 0], reused)
    if current:
        flags = [
            request("inspect", local, "--entry", key)["embedded"]
            for key in ("main", "math::min_u32")
        ]
        require(flags == [False, True], flags)

    source = (
        "module m\nfn main(xs:list(list(u32,256),16))->u32!{}=own(buf,xs,borrow(buf,v,len(v)))\n"
    )
    mode = request("inspect", "-", "--path", "[2,2,0]", source=source)["mode"]
    generated = request("emit-c", source=source)["source"]
    cells = int(re.search(r"^#define PP_CELLS (\d+)$", generated, re.M).group(1))
    copies = len(re.findall(r"copy_words\(s->m\+\d+,s->m\+\d+,4096\);", generated))
    require(
        (mode, cells, copies) == (("view", 8195, 1) if current else ("synthesize", 12291, 2)),
        "list read",
    )
    descriptor = request(
        "inspect", "/dev/fd/0", source="fn main()->u32!{}=1\n", expected=0 if current else 1
    )
    require(descriptor.get("code") == (None if current else "V001"), descriptor)
    return {
        "compiler_sha256": sha(tool.read_bytes()),
        "outputs": numeric,
        "sibling_helpers": result,
        "conflict_file": conflict["file"],
        "cached_modules": reused,
        "view_mode": mode,
        "cells": cells,
        "full_width_copies": copies,
        "descriptor": descriptor.get("code", "ok"),
    }


def fifo(folder):
    """A single writer closes the pipe. A second read of the entry would stall."""
    path = folder / "pipe.pep"
    os.mkfifo(path)
    (folder / "dep.pep").write_text("module dep\nfn answer()->u32!{}=42\n")
    source = b"module app\nuse dep\nfn main()->u8!{}=1\n"
    with subprocess.Popen(
        [TOOL, "fix", path, "--json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as p:
        deadline = time.monotonic() + 5
        try:
            while True:
                try:
                    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                    break
                except OSError as exc:
                    if (
                        exc.errno != errno.ENXIO
                        or time.monotonic() >= deadline
                        or p.poll() is not None
                    ):
                        raise
                    time.sleep(0.01)
            with os.fdopen(fd, "wb") as stream:
                stream.write(source)
            out, err = p.communicate(timeout=5)
            require(p.returncode == 0 and not err, (out, err))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    reply = json.loads(out)
    fixed = folder / "fixed.pep"
    fixed.write_text(reply["source"])
    candidate = json.loads(run(TOOL, "check", fixed, "--json"))
    require(
        reply["changed"]
        and reply["source_id"].startswith("k-")
        and reply["edit"]["result_id"] == candidate["source_id"]
        and len(candidate["modules"]) == 2,
        "FIFO repair",
    )
    return {"input_id": reply["source_id"], "checked_package": candidate["source_id"], "modules": 2}


def capacity():
    def inspect(source, *options, status=0):
        return json.loads(
            run(TOOL, "check", "-", "--json", *options, data=source.encode(), expected=status)
        )

    for n in (63, 64):
        source = (
            "module m\nfn main()->u32!{}="
            + "".join(f"var(a{i},0," for i in range(n))
            + "0"
            + ")" * n
        )
        check = inspect(source, status=0 if n == 63 else 4)
        require(check.get("code") == (None if n == 63 else "L001"), check)
    group = "seq(" + ",".join(["set(x,add(x,1))"] * 25) + ")"
    source = "module m\nfn main()->u32!{}=var(x,0,seq(" + ",".join([group] * 44) + ",x))\n"
    require(inspect(source)["ok"], "source language check")
    result = json.loads(run(TOOL, "run", "-", "--json", data=source.encode()))
    rejected = inspect(source, "--native", status=4)
    require(
        result["value"] == "1100"
        and result["steps"] == 4448
        and rejected["stage"] == "native"
        and rejected["code"] == "L001"
        and "4096" in rejected["message"],
        (result, rejected),
    )
    return {
        "nested_bindings": {"63": "ok", "64": "L001"},
        "run": result["value"],
        "steps": result["steps"],
        "preflight": rejected["message"],
    }


def archive_checks(folder):
    path = folder / "boundary.zip"
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("exact", b"a" * 64)
        z.writestr("above", b"a" * 65)
        z.writestr("folder/", b"")
    regular(path, path.stat().st_size)
    alias = folder / "copy.zip"
    alias.symlink_to(path)
    rejected = []

    def refuse(name, fn):
        try:
            fn()
        except ValueError:
            rejected.append(name)
            return
        raise ValueError("unexpected acceptance: " + name)

    refuse("outer_size", lambda: regular(path, path.stat().st_size - 1))
    refuse("outer_link", lambda: regular(alias, 4096))
    with zipfile.ZipFile(path) as z:
        require(member_bytes(z, z.getinfo("exact"), 64) == b"a" * 64, "exact size")
        refuse("member_size", lambda: member_bytes(z, z.getinfo("above"), 64))
        refuse("directory", lambda: member_bytes(z, z.getinfo("folder/"), 64))
    return {"exact_boundary": True, "rejected": rejected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="verified 0.2.1 Mac kit executable")
    args = parser.parse_args()
    regular(args.baseline, 8 * 1024 * 1024)
    require(sha(args.baseline.read_bytes()) == FROZEN, "expected the verified 0.2.1 Mac compiler")
    run(ROOT / "pepola", "--version")
    incomplete = subprocess.run(
        [sys.executable, "-B", HERE / "chips.py", "--cross"],
        cwd=ROOT,
        capture_output=True,
        timeout=10,
    )
    require(
        incomplete.returncode == 2 and b"--windows-compiler" in incomplete.stderr, "partial plan"
    )
    with tempfile.TemporaryDirectory(prefix="PePoLa corrections ") as tmp:
        folder = Path(tmp)
        report = {
            **provenance(),
            "versions": {
                v: compare(t, v, folder / v)
                for t, v in ((args.baseline.resolve(), OLD), (TOOL, VERSION))
            },
            "fifo": fifo(folder),
            "limits": capacity(),
            "archives": archive_checks(folder),
            "missing_cross_compiler_exit": incomplete.returncode,
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
