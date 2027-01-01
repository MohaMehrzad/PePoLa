"""Validate the R1 browser capture offline without trusting its summary counts.

Section hashes describe the two independent Mac replays of 5ec213a. They bind
the exact arguments, streams, reply order and displayed results. The binary
and portable wrapper are recomputed for the supplied platform's pinned WASM.
"""

from base64 import b64encode
import json
from pathlib import Path
import re
from uuid import UUID

if __package__:
    from . import reference_web as web
    from .evidence import read_regular, same, strict_json
else:
    import reference_web as web
    from evidence import read_regular, same, strict_json


CALLS = "a96500cbe954da08c512daf48255d7cebd2198a3a502001628e13569c37d1414"
PICKER = "66bf3f28b019b81bea2497450df66c1008930054cdbb0c6bf18159174ab33104"
PROBE = "d1ed22ddf8d121529e890a27445d2e163b43d2ad4670ea08781c9c1374b0bd32"
RESULTS = "84f02fc3c009efb0bd7b66ebf1b71e2d3c7a5cf5f5c04936c106adcf4da7c5c3"
MISSING = "f547609f2cc6c8bb09686df44cc246738d95b992966762571849f24c8b839598"
NODE = ("clean", "desktop", "wasm", "runner", "driver")
SITES = {
    "hosted": ("clean", "play.js", "wasm", "worker.mjs", "runner.mjs", "missing"),
    "portable": ("clean", "play.js", "wasm", "portable.js", "bundle"),
}
DRIVER = "web/runner.test.mjs"
RUNNER = "web/runner.mjs"
EXTRA = b"\n// R1 identity control\n"
CUSTOM = b"\0\x03\x02B8"


def require(condition, label):
    if not condition:
        raise ValueError(f"invalid R1 browser evidence: {label}")


def digest(value):
    return web.digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def data(root, name):
    return strict_json(read_regular(root / (name + ".json"), 4 << 20).decode("utf-8"))


def positive(value):
    return type(value) is int and value > 0


def inventory(rows, names):
    require([row["id"] for row in rows] == names, "missing, duplicated or reordered check")
    return {row["id"]: row for row in rows}


def process_records(root, check, parent):
    name = check["id"]
    command = data(root, name)
    require(command["parent"] == parent and positive(command["pid"]) and same(command["status"], 0), name)
    raw = read_regular(root / (name + ".jsonl"), 4 << 20)
    require(web.digest(raw) == check["record_sha256"], name + " log")
    return command, [strict_json(line) for line in raw.decode("utf-8").splitlines()]


def event(row, keys=("args", "stdin", "stdout", "stderr", "exit")):
    require(positive(row["pid"]), "child PID")
    return [row[key] for key in keys]


def verify_node(command, rows, control, source, wasm, desktop):
    require(len(rows) == 117 and command["cwd"].endswith("/node-" + control), "Node inventory")
    driver, runner, module, picker, *calls = rows
    require([r["role"] for r in rows[:4]] == ["module", "module", "wasm", "picker"], "Node roles")
    require(command["args"][0] == "--import" and command["args"][1].endswith("/reference_browser_node.mjs")
            and command["args"][2:] == ["--test", "--test-isolation=none", "--test-reporter=tap", DRIVER]
            and "# pass 23\n# fail 0\n" in command["stdout"], "Node suite")
    cwd = command["cwd"]
    require(all(r["parent"] == command["pid"] and r["cwd"] == cwd for r in rows), "Node parent")
    for role, row, name in (("driver", driver, DRIVER), ("runner", runner, RUNNER)):
        expected = source[name] + (EXTRA if control == role else b"")
        require(row["path"] == cwd + "/" + name and row["sha256"] == web.digest(expected), role)
    require(module["sha256"] == web.digest(wasm + (CUSTOM if control == "wasm" else b"")), "Node WASM")
    require(digest(event(picker)) == PICKER, "picker")
    image = calls[0]["sha256"]
    require(bool(re.fullmatch("[0-9a-f]{64}", image)) and (image != desktop) == (control == "desktop"),
            "wrong comparison executable")
    require(all(r["role"] == "desktop" and r["sha256"] == image and
                r["path"] == cwd + "/target/release/pepola" for r in calls), "desktop child")
    require(len({row["pid"] for row in calls}) == len(calls), "repeated desktop child")
    values = [event(row) for row in calls]
    require(digest(values) == CALLS, "desktop arguments or results")
    return values


def verify_staging(command, rows, control, source, wasm, node):
    require([r["role"] for r in rows] == ["module", "wasm", "probe"], "staging roles")
    runner, module, probe = rows
    require(probe["parent"] == command["pid"] and module["parent"] == runner["parent"] == probe["pid"]
            and probe["sha256"] == node and all(row["cwd"] == command["cwd"] for row in rows),
            "staging parent")
    expected = source[RUNNER] + (b"\n// R1 staging control\n" if control == "runner" else b"")
    require(runner["sha256"] == web.digest(expected) and runner["path"] == command["cwd"] + "/" + RUNNER,
            "staging runner")
    require(module["sha256"] == web.digest(wasm + (CUSTOM if control == "wasm" else b"")), "staging WASM")
    require(digest(event(probe, ("args", "stdout", "stderr", "exit"))) == PROBE, "staging probe")


def expected_loads(source, wasm, stage, control):
    """Recreate the challenge bytes independently of the browser report."""
    worker = web.decode(source["web/portable.js"])[1]
    module = wasm + (CUSTOM if control == "wasm" else b"")
    inline = source[web.PAGE].split(b"<script>")[1].split(b"</script>")[0]
    page = {"page/play.html": inline, "page/play.js": source["web/play.js"]}
    if control != "missing":
        page["page/wasm"] = module
        if stage == "portable":
            loader = source["web/portable.js"]
            if control in ("wasm", "bundle"):
                if control == "bundle":
                    worker += EXTRA
                body = {"wasm": b64encode(module).decode("ascii"), "worker": worker.decode("utf-8")}
                loader = web.PREFIX + json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
            page["page/portable.js"] = loader
        for prefix in ("worker-0/", "worker-1/"):
            page[prefix + "wasm"] = module
            if stage == "portable":
                page[prefix + "bundle"] = worker
            else:
                page[prefix + "worker.mjs"] = source["web/worker.mjs"]
                page[prefix + "runner.mjs"] = source[RUNNER]
    return {key: value + (EXTRA if key.endswith("/" + control) and control.endswith((".js", ".mjs")) else b"")
            for key, value in page.items()}


def verify_page(record, check, stage, control, expected, clean):
    missing = control == "missing"
    require(len(record["workers"]) == (0 if missing else 2), "worker count")
    sessions = {"page": record["sessionId"], **{f"worker-{i}": sid for i, sid in enumerate(record["workers"])}}
    require(len(set(sessions.values())) == len(sessions), "worker identity")
    require(record["url"].startswith("file:" if stage == "portable" else "http://127.0.0.1:")
            and record["url"].endswith("/" + check["id"] + "/web/play.html?example=previous"), "stage URL")
    found, scripts = {}, set()
    for row in record["loaded"]:
        key = row["scope"] + "/" + row["kind"]
        require(key in expected and key not in found and row["sessionId"] == sessions[row["scope"]], key)
        script = (row["sessionId"], row["scriptId"])
        require(script not in scripts and bool(row["scriptId"]), "replayed script")
        scripts.add(script)
        if row["kind"] == "wasm":
            require(row["url"].startswith("wasm://wasm/"), "loaded WASM URL")
        elif row["kind"] == "bundle":
            require(row["url"].startswith("blob:null/"), "embedded worker URL")
        else:
            path = record["url"].rsplit("/", 1)[0] + "/" + row["kind"]
            require(row["url"] == (record["url"] if row["kind"] == "play.html" else path), "script URL")
        require(row["bytes"] == len(expected[key]) and row["sha256"] == web.digest(expected[key]), key)
        found[key] = row["sha256"]
    require(found.keys() == expected.keys() and found == check["loaded"], "loaded inventory")
    changed = [name for name in clean if expected.get(name) != clean[name]]
    require(check["rejected"] == changed, "incorrect browser rejection")
    require(digest(record["actions"]) == (MISSING if missing else RESULTS), "browser answers")
    require(check["actions"] == [r["value"] for r in record["actions"]], "displayed answer")


def _validate(root, desktop, wasm, manifest):
    report = data(root, "report")
    require(report["ok"] is True and report["rejected"] == 13 and report["staging_rejected"] == 4,
            "control count")
    require(UUID(report["attempt"]).version == 4, "attempt")
    require(report["node"].startswith("v24.") and all(re.fullmatch("[0-9a-f]{64}", key)
            for key in (manifest, desktop, report["node_sha256"], report["chrome_sha256"])), "tool hashes")
    require(report["manifest_sha256"] == manifest and report["desktop_sha256"] == desktop
            and report["wasm_sha256"] == web.digest(wasm), "compiler or source pin")
    chrome = data(root, "chrome")
    parent = chrome["parent"]
    require(positive(parent) and positive(chrome["pid"]) and "--remote-debugging-pipe" in chrome["args"],
            "Chrome process")
    source = {name: web.asset(web.HERE.parent, name) for name in (*web.SCRIPTS, web.PAGE, DRIVER)}
    source[web.PAGE] = web.staged_page(source[web.PAGE])
    hosted = {name: web.digest(source[name]) for name in (*web.SCRIPTS, web.PAGE)}
    hosted["web/pepola.wasm"] = web.digest(wasm)
    web.bundle(source, wasm)
    portable = {name: web.digest(source[name]) for name in (*web.SCRIPTS, web.PAGE, "web/portable.js")}
    require(same(data(root, "stages"), {"ok": True, "inputs_manifest_sha256": manifest,
            "compiler_sha256": web.digest(wasm), "hosted": hosted, "portable": portable,
            "decoded_worker_sha256": web.digest(web.decode(source["web/portable.js"])[1]),
            "decoded_wasm_sha256": web.digest(wasm)}), "staged inputs")
    names = ["node-" + control for control in NODE]
    names += [stage + "-" + control for stage in SITES for control in SITES[stage]]
    checks = inventory(report["checks"], names)
    probes = inventory(report["staging"], ["stage-" + stage + "-" + control for stage in SITES
                                          for control in ("clean", "runner", "wasm")])
    node_paths, picker_paths = set(), set()
    for name, check in probes.items():
        control = name.split("-")[-1]
        require(check["rejected"] == ([] if control == "clean" else [control]), name)
        command, rows = process_records(root, check, parent)
        require(command["args"][:3] == ["-B", "web/pages.py", "--output"] and
                command["args"][3].endswith("/" + name) and
                ("--portable" in command["args"]) == name.startswith("stage-portable-"), name)
        node_paths.add(rows[-1]["path"])
        picker_paths.add(command["tool"])
        verify_staging(command, rows, control, source, wasm, report["node_sha256"])
    for control in NODE:
        check = checks["node-" + control]
        require(check["tests"] == 23 and check["desktop_calls"] == 113 and
                check["version"] == "pepola 0.2.3 (K + modules)" and
                check["rejected"] == ([] if control == "clean" else [control]), "Node summary")
        command, rows = process_records(root, check, parent)
        values = verify_node(command, rows, control, source, wasm, desktop)
        node_paths.add(command["tool"])
        picker_paths.add(rows[3]["path"])
        if control == "clean":
            calls = values
    require(len(node_paths) == len(picker_paths) == 1, "inconsistent Node or Python tool")
    identities = set()
    for stage, controls in SITES.items():
        clean = expected_loads(source, wasm, stage, "clean")
        for control in controls:
            name = stage + "-" + control
            record = data(root, name)
            expected = expected_loads(source, wasm, stage, control)
            verify_page(record, checks[name], stage, control, expected, clean)
            if name == "hosted-clean":
                actions = record["actions"]
            for identity in [record["targetId"], record["sessionId"], *record["workers"]]:
                require(bool(identity) and identity not in identities, "replayed browser session")
                identities.add(identity)
    return {"ok": True, "attempt": report["attempt"], "tests": 23, "desktop_calls": 113,
            "rejected": 17, "browser_sha256": report["chrome_sha256"], "desktop_sha256": desktop,
            "wasm_sha256": web.digest(wasm), "responses_sha256": digest([calls, actions])}


def validate_browser(directory, desktop_sha, wasm_sha, manifest_sha, *, wasm_path=None):
    """Validate local or downloaded browser records against independently supplied pins."""
    root = Path(directory)
    path = Path(wasm_path) if wasm_path is not None else root.parent / "pepola.wasm"
    wasm = read_regular(path, 64 << 20)
    require(wasm.startswith(b"\0asm\1\0\0\0") and web.digest(wasm) == wasm_sha, "WASM pin")
    try:
        return _validate(root, desktop_sha, wasm, manifest_sha)
    except (AttributeError, KeyError, IndexError, TypeError, RecursionError) as exc:
        raise ValueError("malformed R1 browser evidence") from exc
