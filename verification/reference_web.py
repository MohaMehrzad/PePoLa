"""Check the browser compiler and its loaders in two already staged websites."""

import argparse
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import sys

# Use the verifier's generator. Never import Python from a supplied source or stage.
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "web")]
try:
    from evidence import read_regular, strict_json
    from pages import MANIFEST, bundle
finally:
    del sys.path[:2]

SCRIPTS = ("web/play.js", "web/runner.mjs", "web/worker.mjs")
PAGE = "web/play.html"
PREFIX = b"globalThis.pepolaPortable = "


def digest(data):
    return sha256(data).hexdigest()


def asset(root, name, limit=4 * 1024 * 1024):
    path = root / name
    if path.resolve() != path:
        raise ValueError(f"indirect file in {root.name}: {name}")
    return read_regular(path, limit)


def staged_page(source):
    """Only the two Phase 5 publication edits may surround the verified loaders."""
    notices = ('<p class="play-notes"><a href="rust-library.html">Rust library notices</a> · '
               '<a href="wasi-notices.txt">WASI notices</a></p></main>')
    page = source.replace(b'href="../LICENSE"', b'href="../LICENSE.txt"')
    return page.replace(b"</main>", notices.encode())


def decode(raw):
    if not raw.startswith(PREFIX):
        raise ValueError("unexpected portable loader")
    data = strict_json(raw[len(PREFIX):].decode("utf-8"))
    if (not isinstance(data, dict) or set(data) != {"wasm", "worker"}
            or not all(isinstance(value, str) for value in data.values())):
        raise ValueError("unexpected portable payload")
    return b64decode(data["wasm"], validate=True), data["worker"].encode("utf-8")


def verify(source, wasm, expected_sha, hosted, portable, manifest_sha):
    source, hosted, portable = (p.resolve(strict=True) for p in (source, hosted, portable))
    compiler = read_regular(wasm, 64 * 1024 * 1024)
    if compiler[:8] != b"\0asm\1\0\0\0" or digest(compiler) != expected_sha:
        raise ValueError("wrong reference WebAssembly module")
    manifest = asset(source, MANIFEST)
    if digest(manifest) != manifest_sha:
        raise ValueError("wrong reference input manifest")
    catalog = {}
    for line in manifest.decode("ascii").splitlines():
        sha, name = line.split("  ", 1)
        if name in catalog:
            raise ValueError(f"duplicate manifest entry: {name}")
        catalog[name] = sha
    inputs = {name: asset(source, name) for name in (*SCRIPTS, PAGE, "web/pages.py")}
    for name, data in inputs.items():
        if digest(data) != catalog.get(name):
            raise ValueError(f"source differs from manifest: {name}")
    if inputs["web/pages.py"] != (HERE.parent / "web/pages.py").read_bytes():
        raise ValueError("different reference bundler")

    result = {"inputs_manifest_sha256": digest(manifest), "compiler_sha256": digest(compiler)}
    for label, root in (("hosted", hosted), ("portable", portable)):
        if label == "portable":
            bundle(inputs, compiler)
        observed = {}
        for name in SCRIPTS:
            data = asset(root, name)
            if data != inputs[name]:
                raise ValueError(f"{label} differs: {name}")
            observed[name] = digest(data)
        page = asset(root, PAGE)
        if page != staged_page(inputs[PAGE]):
            raise ValueError(f"{label} playground scripts differ")
        observed[PAGE] = digest(page)
        result[label] = observed
    binary = asset(hosted, "web/pepola.wasm", len(compiler))
    if binary != compiler:
        raise ValueError("hosted WebAssembly differs")
    result["hosted"]["web/pepola.wasm"] = digest(binary)
    expected = inputs["web/portable.js"]
    raw = asset(portable, "web/portable.js", len(expected))
    decoded, worker = decode(raw)
    if decoded != compiler or worker != decode(expected)[1] or raw != expected:
        raise ValueError("portable WebAssembly, worker or wrapper differs")
    result["portable"]["web/portable.js"] = digest(raw)
    result["decoded_wasm_sha256"] = digest(decoded)
    result["decoded_worker_sha256"] = digest(worker)
    return {"ok": True, **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "wasm", "hosted", "portable"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--sha256", required=True, help="Expected SHA-256 of --wasm")
    parser.add_argument("--manifest-sha256", required=True, help="Expected SHA-256 of the reference input manifest")
    args = parser.parse_args()
    try:
        report = verify(args.source, args.wasm, args.sha256, args.hosted, args.portable, args.manifest_sha256)
    except (ValueError, OSError, RecursionError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
