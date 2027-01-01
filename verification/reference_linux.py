"""Identify the loaded Linux launcher image in a disposable Phase 5 checkout."""

import argparse
import os
from pathlib import Path
import select
import subprocess
import tempfile

if __package__:
    from .reference_host import KITS, put, ref, run, verify_base
else:
    from reference_host import KITS, put, ref, run, verify_base


def observe(root, role, expected):
    args = ["./pepola", "session", "examples/previous.pep"]
    with subprocess.Popen(args, cwd=root, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            proc.stdin.write(b"run\t42\n")
            proc.stdin.flush()
            ref.require(select.select([proc.stdout], [], [], 90)[0], "launcher timeout")
            line = proc.stdout.readline()
            reply = ref.strict_json(line)
            ref.require(reply["ok"] is True and reply["value"] == "some(41)" and
                        ref.same(reply["steps"], 8), "unexpected session answer")
            image = Path(f"/proc/{proc.pid}/exe")
            loaded = image.resolve(strict=True)
            actual = ref.file_digest(image)
            ref.require(loaded == root / "target/.pepola-images" / actual,
                        "wrong launcher image path")
            rest, err = proc.communicate(b"quit\n", timeout=15)
            ref.require(proc.returncode == 0 and not rest and not err, "unclean session")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return {"role": role, "args": args, "cwd": str(root), "pid": proc.pid, "parent": os.getpid(),
            "source": ref.file_digest(root / args[2]), "stdin": "run\t42\nquit\n",
            "stdout": line.decode(), "stderr": err.decode(), "exit": proc.returncode,
            "image": str(loaded), "sha256": actual, "accepted": actual == expected}


def trial(root, out, request):
    target = ref.reference_cases.host_target()
    ref.require(target in ("linux-arm64", "linux-x86_64"), "expected a Linux host")
    verify_base(root)
    out.mkdir(parents=True)
    expected = KITS[target][1]
    triple = run(root, "rustc", "--print", "host-tuple")
    with tempfile.TemporaryDirectory(prefix="r1-launch-") as tmp:
        work = Path(tmp)
        # The second copy is where the launcher may create and replace its cache.
        for name in ("Cargo.lock", "Cargo.toml", "pepola", "examples/previous.pep"):
            copy_file(root / name, work / name)
        for pattern in ("src/*.rs", "native/*.h", "native/*.c", "stdlib/*.pep"):
            for path in root.glob(pattern):
                copy_file(path, work / path.relative_to(root))
        rows = [observe(work, role, expected) for role in ("cold", "warm")]
        for explicit in (False, True):
            args = ["cargo", "build", "--release", "--locked", "--offline",
                    "--target-dir", str(work / "build")]
            if explicit:
                args += ["--target", triple]
            subprocess.run(args, cwd=root, check=True, timeout=180)
        default = work / "build/release/pepola"
        explicit_build = work / "build" / triple / "release/pepola"
        pins = {key: ref.file_digest(tool) for key, tool in
                (("default", default), ("explicit", explicit_build))}
        put(out / "builds.json", pins)
        public = work / "target/release/pepola"
        stamp = work / "target/.pepola-build.sha256"
        ref.require(expected == pins["explicit"] == ref.file_digest(public),
                    "explicit build did not reproduce the kit")
        ref.require(expected != pins["default"] and
                    run(root, default, "--version") == run(root, public, "--version"),
                    "need a different same-version control")
        alternate = work / "target/.pepola-images" / pins["default"]
        copy_file(default, alternate)
        public.unlink()
        public.hardlink_to(alternate)
        stamp.write_bytes(stamp.read_bytes().replace(expected.encode(), alternate.name.encode(), 1))
        rows.append(observe(work, "substituted", expected))
        public.unlink()
        rows.append(observe(work, "recovered", expected))
        ref.require([row["sha256"] for row in rows] == [expected, expected, alternate.name, expected]
                    and len({row["stdout"] for row in rows}) == 1, "launcher control failed")
        put(out / "launcher.json", {"request": request, "target": target,
                                   "triple": triple, "observations": rows})


def copy_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as f:
        f.write(source.read_bytes())
    dest.chmod(source.stat().st_mode & 0o777)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--request", required=True)
    options = parser.parse_args()
    trial(options.source.resolve(), options.output.resolve(), options.request)
