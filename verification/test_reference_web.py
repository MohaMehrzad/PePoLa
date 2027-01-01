"""Stage 0 controls for hosted and portable compiler identities."""

from base64 import b64encode
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from . import reference_browser as browser
    from . import reference_web as web
else:
    import reference_browser as browser
    import reference_web as web


class ReferenceWebTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = web.HERE.parent
        self.hosted = Path(temp.name) / "hosted"
        self.portable = Path(temp.name) / "portable"
        self.wasm = Path(temp.name) / "module.wasm"
        self.wasm.write_bytes(b"\0asm\1\0\0\0")
        self.compiler = self.wasm.read_bytes()
        self.pin = sha256(self.compiler).hexdigest()
        self.manifest = sha256((self.source / web.MANIFEST).read_bytes()).hexdigest()
        staged = {name: (self.source / name).read_bytes() for name in (*web.SCRIPTS, web.PAGE)}
        staged[web.PAGE] = web.staged_page(staged[web.PAGE])
        for root in (self.hosted, self.portable):
            (root / "web").mkdir(parents=True)
            if root == self.portable:
                web.bundle(staged, self.compiler)
            for name, data in staged.items():
                (root / name).write_bytes(data)
        (self.hosted / "web/pepola.wasm").write_bytes(self.compiler)

    def check(self):
        return web.verify(self.source, self.wasm, self.pin, self.hosted, self.portable, self.manifest)

    def test_distinct_inputs_and_pins(self):
        result = self.check()
        self.assertTrue(result["ok"])
        self.assertEqual(result["hosted"]["web/pepola.wasm"], self.pin)
        self.assertEqual(result["decoded_wasm_sha256"], self.pin)
        self.assertEqual(result["inputs_manifest_sha256"], self.manifest)
        with self.assertRaisesRegex(ValueError, "manifest"):
            web.verify(self.source, self.wasm, self.pin, self.hosted, self.portable, "0" * 64)
        self.wasm.write_bytes(self.compiler + b"\0")
        with self.assertRaisesRegex(ValueError, "reference WebAssembly"):
            self.check()

    def test_changed_staged_files_and_loaders(self):
        for stage in (self.hosted, self.portable):
            for name in (*web.SCRIPTS, web.PAGE, *(["web/pepola.wasm"] if stage == self.hosted else [])):
                with self.subTest(stage=stage.name, name=name):
                    path = stage / name
                    original = path.read_bytes()
                    if name == web.PAGE:
                        changed = original.replace(b'src="play.js"', b'src="old.js"')
                    else:
                        changed = original[:-1] + bytes([original[-1] ^ 1])
                    path.write_bytes(changed)
                    with self.assertRaises(ValueError):
                        self.check()
                    path.write_bytes(original)
        (self.portable / web.PAGE).write_bytes((self.hosted / web.PAGE).read_bytes())
        with self.assertRaisesRegex(ValueError, "portable playground scripts"):
            self.check()

    def test_inactive_loader(self):
        page = self.hosted / web.PAGE
        script = b'<script defer src="play.js"></script>'
        page.write_bytes(page.read_bytes().replace(script, b"<template>" + script + b"</template>"))
        with self.assertRaisesRegex(ValueError, "hosted playground"):
            self.check()

    def test_embedded_copies_checked_separately(self):
        path = self.portable / "web/portable.js"
        raw = path.read_bytes()
        data = json.loads(raw[len(web.PREFIX):])
        for key, value in (
            ("wasm", b64encode(self.compiler[:-1] + b"\1").decode("ascii")),
            ("worker", data["worker"][:-1] + "!"),
        ):
            with self.subTest(key=key):
                changed = web.PREFIX + json.dumps({**data, key: value}).encode() + b"\n"
                path.write_bytes(changed)
                with self.assertRaisesRegex(ValueError, "portable WebAssembly"):
                    self.check()
        for changed in (raw[:-1], raw.replace(web.PREFIX, b"globalThis.other = "), raw + b"//extra"):
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                self.check()

    def test_offline_reader_rejects_a_bad_pin_before_reading_any_reports(self):
        with self.assertRaisesRegex(ValueError, "WASM pin"):
            browser.validate_browser(self.hosted, "0" * 64, "0" * 64, self.manifest, wasm_path=self.wasm)

    def test_offline_reader_requires_order_and_distinct_checks(self):
        rows = [{"id": "node-clean"}, {"id": "node-desktop"}]
        expected = [row["id"] for row in rows]
        self.assertEqual(list(browser.inventory(rows, expected)), expected)
        for changed in (rows[1:], rows[::-1], rows * 2, [rows[0]] * 2):
            with self.assertRaises(ValueError):
                browser.inventory(changed, expected)

    def test_stale_worker_and_stale_module_have_different_footprints(self):
        files = {name: (self.portable / name).read_bytes()
                 for name in (*web.SCRIPTS, web.PAGE, "web/portable.js")}
        clean = browser.expected_loads(files, self.compiler, "portable", "clean")
        for role, expected in (
            ("bundle", {"page/portable.js", "worker-0/bundle", "worker-1/bundle"}),
            ("wasm", {"page/portable.js", "page/wasm", "worker-0/wasm", "worker-1/wasm"}),
        ):
            variant = browser.expected_loads(files, self.compiler, "portable", role)
            self.assertEqual({name for name in clean if clean[name] != variant[name]}, expected)

    def test_missing_compiler_is_a_specific_failure_not_a_fallback(self):
        files = {name: (self.portable / name).read_bytes()
                 for name in (*web.SCRIPTS, web.PAGE, "web/portable.js")}
        clean = browser.expected_loads(files, self.compiler, "hosted", "clean")
        missing = browser.expected_loads(files, self.compiler, "hosted", "missing")
        root = "http://127.0.0.1:8000/hosted-missing/web/"
        page = root + "play.html?example=previous"
        check = {"id": "hosted-missing", "loaded": {k: web.digest(v) for k, v in missing.items()},
                 "rejected": [k for k in clean if k not in missing], "actions": [""]}
        record = {"workers": [], "sessionId": "page1", "url": page, "loaded": [], "actions": [{
            "state": "Unavailable", "source": (self.source / "examples/previous.pep").read_text(),
            "input": "42", "detail": "The WebAssembly compiler did not load. Reload or use the CLI.",
            "value": "", "result": ""}]}
        for name, raw in missing.items():
            kind = name.split("/")[1]
            record["loaded"].append({"scope": "page", "kind": kind, "sessionId": "page1",
                                     "scriptId": kind, "url": page if kind == "play.html" else root + kind,
                                     "bytes": len(raw), "sha256": web.digest(raw)})
        browser.verify_page(record, check, "hosted", "missing", missing, clean)
        for field, value in (("workers", ["fallback"]), ("actions", []), ("loaded", record["loaded"] * 2)):
            changed = deepcopy(record)
            changed[field] = value
            with self.assertRaises(ValueError):
                browser.verify_page(changed, check, "hosted", "missing", missing, clean)
