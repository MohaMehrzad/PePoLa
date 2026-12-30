"""Small shared checks for detached verification receipts and local distribution archives."""

from hashlib import sha256
from pathlib import Path
import subprocess
import tomllib
import zipfile


def provenance(tool=None):
    root = Path(__file__).resolve().parents[1]
    if tool is None:
        tool = root / "target/release/pepola"
    version = tomllib.loads((root / "Cargo.toml").read_text())["package"]["version"]
    actual = subprocess.check_output([tool, "--version"], timeout=15).decode().strip()
    if actual != f"pepola {version} (K + modules)":
        raise ValueError(f"unexpected PePoLa version {actual}")
    return {"tool_version": version, "compiler_sha256": sha256(tool.read_bytes()).hexdigest()}


def regular(path, limit):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"expected regular input of at most {limit} bytes")


def member_bytes(archive, info, limit):
    """Read only the expected content and check its actual length before use."""
    if (
        info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
        or info.is_dir()
        or info.file_size > limit
        or info.file_size < 0
    ):
        raise ValueError("invalid archive member format or size")
    with archive.open(info) as stream:
        value = stream.read(limit + 1)
    if len(value) != info.file_size or len(value) > limit:
        raise ValueError("archive member length mismatch")
    return value
