"""Build the Rust test harnesses for a disposable Intel Windows test from the Mac."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from evidence import CURRENT, strict_json
from chips import HERE, ROOT, INTEL, image, require, sha, zig
from package import VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sysroot", type=Path, help="Rust sysroot containing x86_64-pc-windows-gnullvm"
    )
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("-o", required=True, type=Path)
    args = parser.parse_args()
    snapshot = strict_json((CURRENT / "chips.json").read_bytes())
    image(args.compiler, INTEL)
    compiler = args.compiler.read_bytes()
    require(
        snapshot["tool_version"] == VERSION
        and sha(compiler) == snapshot[INTEL]["files"]["pepola.exe"],
        "use the compiler retained with the current chip run",
    )
    env = dict(
        os.environ,
        ZIG=str(zig()),
        CARGO_PKG_VERSION=VERSION,
        CARGO_BIN_EXE_pepola="pepola.exe",
        CARGO_MANIFEST_DIR=".",
    )
    command = [
        "rustc",
        "--test",
        "--edition=2024",
        "--target",
        "x86_64-pc-windows-gnullvm",
        "-C",
        "opt-level=2",
        "-C",
        "overflow-checks=on",
        "-C",
        "strip=symbols",
        "-C",
        "linker-flavor=gcc",
        "-C",
        "linker=" + str(HERE / "windows-cc"),
        "-Funsafe-code",
        "-Dwarnings",
        "--remap-path-prefix=" + str(Path.home()) + "=/toolchain",
    ]
    if args.sysroot:
        command += ["--sysroot", args.sysroot.resolve()]
    with tempfile.TemporaryDirectory(dir=args.o.parent) as tmp:
        directory = Path(tmp).absolute()
        output = directory / "test-harnesses.zip"
        with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
            archive.writestr("pepola.exe", compiler)
            for name in (
                "native/pepola.h",
                "tests/abi.c",
                "examples/scene/main.pep",
                "examples/scene/motion.pep",
                "examples/previous.pep",
            ):
                archive.write(ROOT / name, name)
            archive.write(HERE / "windows_tests.ps1", "verify-rust.ps1")
            for src in ("src/main.rs", "tests/commands.rs", "tests/native.rs"):
                dest = directory / (Path(src).stem + ".exe")
                subprocess.run(
                    [*command, src, "-o", dest], cwd=ROOT, env=env, timeout=180, check=True
                )
                image(dest, INTEL)
                archive.write(dest, dest.name)
        with ZipFile(output) as archive:
            require(archive.testzip() is None, "bad test harness archive")
        os.link(output, args.o)
    print(f"{sha(args.o.read_bytes())}  {args.o.name}")


if __name__ == "__main__":
    main()
