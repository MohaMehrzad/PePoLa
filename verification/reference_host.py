"""Exercise an archived Phase 5 kit and a clean build on one native R1 host."""

import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

if __package__:
    from . import reference as ref
    from .evidence import member_bytes
else:
    import reference as ref
    from evidence import member_bytes


BASE = "5ec213aad9e322932cee98390b799a825b1adc6a"
MANIFEST = "5bbd490d40983ec1d8eec02777f0d772b18b17403a4b4f00007845a6276a8bd0"
# Independently reviewed kit and compiler pins from Phase 5 run 53122472505 and the Mac.
KITS = {
    "mac-arm64": (
        "642c3fb21b1c2575f2ab480d7480939bbb75323442a76d8807ff1f48edfef1ed",
        "1642511e292ba72d3898b9e334ffea1c48d6f7300be533846ff362e8b61317e8",
    ),
    "linux-arm64": (
        "24279358de82d46e23e85f929383edc56bbc3b26c9cdee6d8e4fcb4a6eac200f",
        "eef5e18a909895ffaa528cb53cb645b55efcd6e68db8c311058e41c84ec3c9be",
    ),
    "linux-x86_64": (
        "eb430b297cb125d5da4eb9eeef86ec425bd9230b5a4fc60e5ecdb18f213bf793",
        "1c190f6e8942bc45b427cc03c24596677ad8d8132395f5541ae794a718c28224",
    ),
    "windows-x86_64": (
        "cdcf53a0bfc7f4b821e34a8fdce649a7beed880bb73afacffda6b97661908887",
        "4ea1ba62c5e3853f566f2ff8418ada1e18d55d37c7eae2aea1ba587260ade56d",
    ),
}
ROLES = {"mac-arm64": "mac-arm64", "linux-arm64": "linux-arm64",
         "linux-x86_64": "linux-x86_64", "windows-a": "windows-x86_64",
         "windows-b": "windows-x86_64"}


def run(root, *argv):
    return subprocess.check_output(argv, cwd=root, timeout=120).decode().strip()


def verify_base(root):
    ref.require(run(root, "git", "rev-parse", "HEAD") == BASE, "unexpected source revision")
    ref.require(not run(root, "git", "status", "--porcelain"), "source has changes")
    path = root / "verification/results/inputs.sha256"
    ref.require(ref.file_digest(path) == MANIFEST, "unexpected source inventory")
    for line in path.read_text(encoding="utf-8").splitlines():
        pin, name = line.split("  ", 1)
        ref.require(ref.file_digest(root / name) == pin, f"changed input: {name}")


def extract(kit, target, dest):
    expected_zip, expected_tool = KITS[target]
    ref.require(ref.file_digest(kit) == expected_zip, "wrong Phase 5 kit")
    suffix = "-hosted" if target == "windows-x86_64" else ""
    with zipfile.ZipFile(kit) as archive:
        data = member_bytes(archive, archive.getinfo(
            f"PePoLa-0.2.3-{target}{suffix}/{dest.name}"), 16 * 1024 * 1024)
    ref.require(ref.digest(data) == expected_tool, "wrong kit compiler")
    with dest.open("xb") as out:
        out.write(data)
    dest.chmod(0o755)
    return ref.identity(dest, expected_tool)


def put(path, obj):
    with path.open("xb") as f:
        f.write(ref.encode(obj))


def build(root, output, target):
    mac = target == "mac-arm64"
    triple = "aarch64-apple-darwin"
    flags = "" if mac else f"--remap-path-prefix={Path.home()}=/toolchain"
    build_dir = root / "target"
    ref.require(not build_dir.exists(), "use a clean checkout without build products")
    env = {**os.environ, "RUSTFLAGS": flags, "CARGO_TARGET_DIR": str(build_dir)}
    ref.require("CARGO_ENCODED_RUSTFLAGS" not in env, "unexpected Cargo flags")
    args = ["cargo", "build", "--locked", "--offline"]
    for name, options in (("release", ["--release", *(["--target", triple] if mac else [])]),
                          ("debug", [])):
        with (output / f"{name}.log").open("xb") as log:
            subprocess.run([*args, *options], cwd=root, env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=True, timeout=360)
    tool = "pepola.exe" if os.name == "nt" else "pepola"
    release = (build_dir / triple if mac else build_dir) / "release" / tool
    return release, build_dir / "debug" / tool, flags


def reject_substitution(root, selected, alternate):
    version = run(root, selected["path"], "--version")
    ref.require(run(root, alternate, "--version") == version, "control version differs")
    try:
        ref.identity(alternate, selected["sha256"])
    except ValueError as exc:
        ref.require(str(exc).startswith("wrong executable:"), "control did not reach identity check")
        return {"version": version, "selected": selected["sha256"],
                "rejected": ref.file_digest(alternate)}
    raise ValueError("same-version substitution accepted")


def tools():
    here = Path(__file__).resolve().parent
    return {name: ref.file_digest(here / name) for name in
            ("reference.py", "reference_cases.py", "reference_host.py")}


def exercise(root, kit_dir, output, role, request, cc):
    target = ROLES[role]
    actual = {
        ("Darwin", "arm64"): "mac-arm64", ("Linux", "aarch64"): "linux-arm64",
        ("Linux", "x86_64"): "linux-x86_64", ("Windows", "amd64"): "windows-x86_64",
    }.get((platform.system(), platform.machine().lower()))
    ref.require(target == actual, "host does not match target")
    ref.require(re.fullmatch(r"[A-Za-z0-9._-]+", request), "invalid run ID")
    verify_base(root)
    output.mkdir(parents=True)
    driver = ref.identity(cc, ref.file_digest(cc))
    cases = ref.reference_cases.cases()
    ref.require(len(cases) == 148, "unexpected R1 plan size")
    requests = {k: f"{request}-{role}-{k}" for k in ("kit", "rebuilt")}
    put(output / "request.json", requests)
    put(output / "inventory.json", ref.plan(cases))
    release, alternate, flags = build(root, output, target)
    rebuilt = ref.identity(release, ref.file_digest(release))
    shutil.copyfile(release, output / "rebuilt.bin")
    kit, = kit_dir.glob("PePoLa-0.2.3-*.zip")
    with tempfile.TemporaryDirectory(prefix="r1-kit-") as tmp:
        pinned = extract(kit, target, Path(tmp) / release.name)
        compilers = {"kit": pinned, "rebuilt": rebuilt}
        summary = {
            "base": BASE, "manifest": MANIFEST, "role": role, "target": target,
            "request": request, "harness": tools(), "machine": ref.digest(platform.node().encode()),
            "kit": ref.file_digest(kit), "cc": driver, "compilers": compilers,
            "python": platform.python_version(), "rustc": run(root, "rustc", "-vV"),
            "cargo": run(root, "cargo", "--version"), "rustflags": flags,
            "driver_version": run(root, cc, "version" if os.name == "nt" else "--version"),
            "controls": {k: reject_substitution(root, v, alternate) for k, v in compilers.items()},
        }
        put(output / "host.json", summary)
        records = []
        for k, selected in compilers.items():
            folder, ticket = output / k, output / (k + ".ticket")
            ref.capture(folder, requests[k], selected, driver, cases)
            put(ticket, {"attempt": requests[k], "cases": len(cases),
                         "record_sha256": ref.file_digest(folder / "record.json")})
            records.append(ref.from_ticket(folder, ticket, requests[k], selected["sha256"],
                                           driver["sha256"], cases))
        result = ref.compare(*records)
    verify_base(root)
    put(output / "comparison.json", result)
    print(role, result, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--kit-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--role", required=True, choices=ROLES)
    parser.add_argument("--request", required=True, help="unique ID assigned before launch")
    parser.add_argument("--cc", required=True, type=Path)
    args = parser.parse_args()
    try:
        exercise(args.source.resolve(), args.kit_dir.resolve(), args.output.resolve(), args.role,
                 args.request, args.cc.resolve(strict=True))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"R1 host check failed: {error}")
