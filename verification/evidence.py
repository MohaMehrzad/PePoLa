"""Small shared checks for detached verification receipts and local distribution archives."""

from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tomllib
import zipfile

VERSION = tomllib.loads((Path(__file__).resolve().parents[1] / "Cargo.toml").read_text())[
    "package"
]["version"]
CURRENT = Path(__file__).resolve().parent / "results" / f"v{VERSION}"


def strict_json(raw):
    """Never silently discard a conflicting field or accept nonfinite values."""

    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("repeated JSON key")
        return data

    data = json.loads(raw, object_pairs_hook=unique)
    json.dumps(data, allow_nan=False)
    return data


def same(left, right):
    """Strict identity for JSON observations, including numeric and boolean types."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def provenance(tool=None):
    root = Path(__file__).resolve().parents[1]
    if tool is None:
        tool = root / ("target/release/pepola.exe" if os.name == "nt" else "target/release/pepola")
    version = VERSION
    actual = subprocess.check_output([tool, "--version"], timeout=15).decode().strip()
    if actual != f"pepola {version} (K + modules)":
        raise ValueError(f"unexpected PePoLa version {actual}")
    return {"tool_version": version, "compiler_sha256": sha256(tool.read_bytes()).hexdigest()}


def regular(path, limit):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"expected regular input of at most {limit} bytes")


def read_regular(path, limit):
    """Use the same bounded bytes for validation, extraction and attribution."""
    regular(path, limit)
    before = path.lstat()
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_NOFOLLOW", 0)), "rb") as stream:
        current = os.fstat(stream.fileno())
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(before, current):
            raise ValueError("input changed during open")
        data = stream.read(limit + 1)
    if not 0 < len(data) == current.st_size <= limit:
        raise ValueError("unexpected input length")
    return data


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
