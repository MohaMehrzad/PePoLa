"""Compare the Git index with the exact contents of a PePoLa source archive."""

import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "verification/results/inputs.sha256"
EXECUTABLE = {"pepola", "verification/verify.sh", "verification/windows-cc"}


def git(*args, data=None):
    return subprocess.run(
        ["git", *args], input=data, cwd=ROOT, stdout=subprocess.PIPE, check=True
    ).stdout


def main():
    manifest = (ROOT / MANIFEST).read_bytes()
    expected = {name: digest for digest, name in
                (row.split("  ", 1) for row in manifest.decode("ascii").splitlines())}
    expected[MANIFEST] = hashlib.sha256(manifest).hexdigest()
    index = {}
    for row in git("ls-files", "--stage", "-z").split(b"\0"):
        if not row:
            continue
        metadata, path = row.split(b"\t", 1)
        mode, oid, stage = metadata.split()
        name = path.decode("utf-8")
        if stage != b"0" or mode != (b"100755" if name in EXECUTABLE else b"100644"):
            raise SystemExit(f"Unexpected Git mode or merge stage for {name}")
        index[name] = oid
    if index.keys() != expected.keys():
        raise SystemExit(f"Source and tracked file lists differ: {sorted(index.keys() ^ expected.keys())}")
    # Read staged bytes directly. A working-tree check would miss newline conversion.
    blobs = git("cat-file", "--batch", data=b"".join(oid + b"\n" for oid in index.values()))
    offset = 0
    for name, oid in index.items():
        end = blobs.index(b"\n", offset)
        actual, kind, size = blobs[offset:end].split()
        start = end + 1
        offset = start + int(size) + 1
        content = blobs[start:offset - 1]
        if actual != oid or kind != b"blob" or hashlib.sha256(content).hexdigest() != expected[name]:
            raise SystemExit(f"Staged bytes disagree with source archive: {name}")
    print(f"Verified {len(index)} tracked files and their modes against the source inventory.")


if __name__ == "__main__":
    main()
