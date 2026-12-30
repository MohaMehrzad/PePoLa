"""Build the PePoLa tool itself for Intel Windows using installed Rust and Zig."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib

from chips import ROOT, HERE, INTEL, image, zig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", type=Path, required=True)
    parser.add_argument("--sysroot", type=Path, help="Rust sysroot containing x86_64-pc-windows-gnullvm")
    args = parser.parse_args()
    target = "x86_64-pc-windows-gnullvm"
    cfg = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]
    env = dict(os.environ, ZIG=str(zig()), CARGO_PKG_VERSION=cfg["version"])
    with tempfile.TemporaryDirectory(prefix="pepola-windows-", dir=args.o.parent) as tmp:
        output = Path(tmp).absolute() / "pepola.exe"
        command = [
            "rustc",
            "--crate-name",
            cfg["name"],
            "--edition=" + cfg["edition"],
            "--target",
            target,
            "-C",
            "opt-level=3",
            "-C",
            "panic=abort",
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
        subprocess.run([*command, "src/main.rs", "-o", output], cwd=ROOT, check=True, env=env)
        image(output, INTEL)
        os.link(output, args.o)
    print(f"Built Windows x86-64 compiler at {args.o}")


if __name__ == "__main__":
    main()
