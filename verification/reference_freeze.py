"""Recheck the frozen Phase 5 baseline from its retained evidence, entirely offline.

Run from the verification checkout. The accepted record is separate from the
evidence directory. This checker never executes programs found in that directory.
"""

import argparse
from pathlib import Path
import struct
import sys
import zipfile

if __package__:
    from . import reference as ref, reference_host as host, reference_pe as pe
    from . import reference_routes as routes
    from .reference_platforms import verify_platforms
    from .reference_browser import validate_browser
else:
    import reference as ref
    import reference_host as host
    import reference_pe as pe
    import reference_routes as routes
    from reference_platforms import verify_platforms
    from reference_browser import validate_browser


LOCK = Path(__file__).resolve().parent / "results/reference-r1.json"
NATIVE, BROWSER, LAUNCH = 53134129320, 53134581672, 53134868786
LINUX = ("linux-arm64", "linux-x86_64")
WINDOWS = ("windows-a", "windows-b")
WASM = "f531a5d29008d08869a650d8665676016e6180701bbb3f87f2412df157422254"
HOSTED = {
    NATIVE: ("native", "48e1e35232f6f2f99b32cb93074c373f82821e5b", (*LINUX, *WINDOWS)),
    BROWSER: ("browser", "9a5535924a6c0279bb4ef8a82030443d7286bdcf", ("browser",)),
    LAUNCH: ("launcher", "6fe46a93ae6ab748302afec5fda321ee3e49e82f", LINUX),
}
require = ref.require


def load(path):
    return ref.strict_json(path.read_bytes())


def fingerprint(root):
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "symlink in evidence")
        if not path.is_dir() and path.name != ".DS_Store":
            require(path.is_file(), "unexpected file type")
            files[path.relative_to(root).as_posix()] = ref.file_digest(path)
    require(files, "missing evidence")
    return {"files": len(files), "sha256": ref.digest(ref.encode(files))}


def request(run):
    return f"{run}-1-{HOSTED[run][1]}"


def hosted(folder, run):
    workflow, commit, roles = HOSTED[run]
    meta = load(folder / "run.json")
    require(meta["id"] == run and meta["head_sha"] == commit and meta["run_attempt"] == 1
            and meta["event"] == "push" and meta["repository"]["full_name"] == "MohaMehrzad/PePoLa"
            and meta["path"] == f".github/workflows/r1-{workflow}.yml"
            and meta["conclusion"] == "success", f"wrong workflow {run}")
    jobs = load(folder / "jobs.json")
    artifacts = load(folder / "artifacts.json")
    require(len(jobs) == len(artifacts) == len(roles), "missing or duplicate job")
    result = {}
    for role in roles:
        name = f"R1 launcher {role}" if run == LAUNCH else f"R1 {role}"
        job, = (row for row in jobs if row["name"] == name)
        require(job["run_id"] == run and job["head_sha"] == commit and job["run_attempt"] == 1
                and job["conclusion"] == "success" and job["runner_id"] > 0, name)
        key = f"r1-{role}-{run}-1"
        artifact, = (a for a in artifacts if a["name"] == key)
        path = folder / (key + ".zip")
        digest = ref.file_digest(path)
        require(artifact["workflow_run"]["id"] == run and artifact["workflow_run"]["head_sha"] == commit
                and artifact["digest"] == "sha256:" + digest, "wrong job artifact")
        with zipfile.ZipFile(path) as archive:
            paths = {p.relative_to(folder / role).as_posix(): p for p in (folder / role).rglob("*")
                     if p.is_file() and p.name != ".DS_Store"}
            names = [i.filename for i in archive.infolist() if not i.is_dir()]
            require(len(paths) == len(names) and set(paths) == set(names), f"{name} inventory")
            for filename, extracted in paths.items():
                require(ref.digest(archive.read(filename)) == ref.file_digest(extracted), filename)
        result[role] = {"runner": job["runner_id"], "job": job["id"], "artifact_sha256": digest}
    for field in ("job", "runner", "artifact_sha256"):
        require(len({v[field] for v in result.values()}) == len(roles), f"repeated {field}")
    return {"commit": commit, "jobs": result}


def mach_fields(data):
    require(data[:8] == bytes.fromhex("cffaedfe0c000001"), "expected ARM64 Mach-O")
    count, length = struct.unpack_from("<II", data, 16)
    offset = 32
    spans = {}
    for _ in range(count):
        kind, size = struct.unpack_from("<II", data, offset)
        require(8 <= size <= 32 + length - offset, "invalid load command")
        if kind == 0x1B:
            require(size == 24 and "uuid" not in spans, "invalid UUID")
            spans["uuid"] = (offset + 8, offset + 24)
        if kind == 0x1D:
            start, length_sig = struct.unpack_from("<II", data, offset + 8)
            require(size == 16 and "signature" not in spans and start >= 32 + length
                    and start + length_sig == len(data), "invalid signature extent")
            spans["signature"] = (start, start + length_sig)
        offset += size
    require(offset == 32 + length and set(spans) == {"uuid", "signature"}, "missing Mach-O metadata")
    return spans


def mac_images(left, right):
    require(len(left) == len(right), "changed Mach-O size")
    spans = mach_fields(left)
    require(spans == mach_fields(right), "different Mach-O layouts")
    different = {i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b}
    counts = {}
    for name, (start, end) in spans.items():
        matched = {i for i in different if start <= i < end}
        counts[name] = len(matched)
        different -= matched
    require(not different, "unexpected Mach-O differences")
    return counts


def check_host(folder, role, prefix):
    target = host.ROLES[role]
    receipt = load(folder / "host.json")
    kit_sha, compiler_sha = host.KITS[target]
    require(receipt["role"] == role and receipt["target"] == target and receipt["request"] == prefix
            and receipt["base"] == host.BASE and receipt["manifest"] == host.MANIFEST
            and receipt["kit"] == kit_sha and receipt["harness"] == host.tools(), f"wrong host {role}")
    requests = {name: f"{prefix}-{role}-{name}" for name in ("kit", "rebuilt")}
    require(load(folder / "request.json") == requests, "wrong requests")
    cases = ref.reference_cases.cases(target)
    require(len(cases) == 148 and (folder / "inventory.json").read_bytes() == ref.encode(ref.plan(cases)),
            "wrong host inventory")
    pins = {"kit": compiler_sha, "rebuilt": ref.file_digest(folder / "rebuilt.bin")}
    cc = receipt["cc"]["sha256"]
    records = {}
    for name, pin in pins.items():
        control = receipt["controls"][name]
        require(control["selected"] == pin and control["rejected"] != pin
                and control["version"] == "pepola 0.2.3 (K + modules)", "missing control")
        record = ref.from_ticket(folder / name, folder / (name + ".ticket"), requests[name],
                                 pin, cc, cases, target)
        require(record["compiler"] == receipt["compilers"][name] and record["cc"] == receipt["cc"],
                "unbound compiler or driver")
        records[name] = record
    outcome = ref.compare(records["kit"], records["rebuilt"])
    require(ref.same(outcome, load(folder / "comparison.json")), "comparison mismatch")
    changes = outcome["different_image_bytes"]
    if role in LINUX:
        require(not changes, "Linux generated image changed")
    elif role in WINDOWS:
        pe.compare(folder / "kit", records["kit"], folder / "rebuilt", records["rebuilt"])
    else:
        require(pins["kit"] == pins["rebuilt"] and set(changes) <= pe.UNOPTIMIZED,
                "unexplained Mac image change")
        for a, b in zip(records["kit"]["cases"], records["rebuilt"]["cases"], strict=True):
            if a["id"] in changes:
                mac_images(ref.read(folder / "kit", a["image"]), ref.read(folder / "rebuilt", b["image"]))
    summary = {"compilers": pins, "cc": cc, "driver": receipt["driver_version"].splitlines()[0],
               "rustc": receipt["rustc"].splitlines()[0], "python": receipt["python"],
               "inventory": records["kit"]["inventory_sha256"], "comparison": outcome,
               "records": {k: ref.file_digest(folder / k / "record.json") for k in records}}
    return records, summary


def expected_stdout(data, case, target):
    """Translate only the three reviewed OS messages and the native target/output spellings."""
    if case == "build-mac-arm64":
        data = data.replace(b'"target":"mac-arm64"', b'"target":"' + target.encode() + b'"', 1)
    if target == "windows-x86_64":
        if case in ("check-missing", "import-first", "fixture-missing"):
            data = data.replace(b"No such file or directory (os error 2)",
                                b"The system cannot find the file specified. (os error 2)", 1)
        if case in {"build-mac-arm64", "build-k-0", "build-k-2", "build-named-0",
                    "build-named-2", "native-fixture-first"}:
            data = data.replace(b'"output":"answer"', b'"output":"answer.exe"', 1)
    return data


def behavior(folder, mac, target, rows):
    result = {}
    for row, other in zip(mac, rows, strict=True):
        case = row["id"]
        name = "build-" + target if case == "build-mac-arm64" else case
        require(other["id"] == name and row.keys() == other.keys(), case)
        if "cc" in row:
            require(row["cc"]["source"] == other["cc"]["source"], f"{case} different generated C")
        for role in ("compiler", "program"):
            if role not in row:
                continue
            base = row[role]
            fields = {k: base[k] for k in ("stdin", "stdout", "stderr", "exit")}
            if role == "compiler":
                data = ref.read(folder, base["stdout"])
                fields["stdout"] = ref.digest(expected_stdout(data, case, target))
            require(ref.same(fields, {k: other[role][k] for k in fields}), f"{target} {case} {role}")
        # Stable comparison keys omit run IDs, clock values and host-specific executable paths.
        result[case] = ref.digest(ref.encode([
            *[other["compiler"][key] for key in ("stdin", "stdout", "stderr", "exit")],
            *([other["cc"]["source"], *[other["program"][key] for key in
               ("stdin", "stdout", "stderr", "exit")]] if "cc" in other else []),
        ]))
    return result


def check_linux(folder, role, rebuilt):
    info = load(folder / "launcher.json")
    pinned = host.KITS[role][1]
    require(info["request"] == request(LAUNCH) and info["target"] == role and pinned != rebuilt
            and load(folder / "builds.json") == {"default": rebuilt, "explicit": pinned},
            "unreproduced Linux compiler")
    for phase, row in zip(("cold", "warm", "substituted", "recovered"), info["observations"], strict=True):
        image = rebuilt if phase == "substituted" else pinned
        require(row["role"] == phase and row["sha256"] == image
                and row["image"] == row["cwd"] + "/target/.pepola-images/" + image
                and row["accepted"] is (phase != "substituted"), "incorrect cached image")
        reply = ref.strict_json(row["stdout"])
        require(row["pid"] > 0 and row["parent"] > 0 and row["exit"] == 0 and not row["stderr"]
                and reply["value"] == "some(41)" and ref.same(reply["steps"], 8), "launcher reply")


def check_windows(archive, root, records):
    kit, = (archive / "platforms/ci").glob("parity-windows-a-*/*.zip")
    require(ref.file_digest(kit) == host.KITS["windows-x86_64"][0], "wrong Windows kit")
    with zipfile.ZipFile(kit) as z:
        original = z.read(kit.stem + "/pepola.exe")
    details = {}
    for role in WINDOWS:
        fields = pe.differences(original, (root / role / "rebuilt.bin").read_bytes())
        require(fields["checksum_verified"] and fields["changed_fields"] == ["TimeDateStamp", "CheckSum"],
                "unexplained Windows compiler change")
        details[role] = fields["changed_fields"]
    for name in ("kit", "rebuilt"):
        first, second = (records[k][name] for k in WINDOWS)
        ref.compare(first, second)
        pe.compare(root / "windows-a" / name, first, root / "windows-b" / name, second)
    return details


def native(root):
    archive = root / "archive"
    old = verify_platforms(archive / "platforms", host.BASE, archive / "inputs.sha256")
    require(ref.same(old, load(root / "earlier/platforms.json")), "changed Phase 5 parity")
    source = archive / "PePoLa-0.2.3-source.zip"
    require(ref.file_digest(source) == routes.SOURCE and
            ref.file_digest(archive / "inputs.sha256") == host.MANIFEST, "wrong Phase 5 archive")
    for i in ("first", "second"):
        for suffix, digest in (("-explicit", routes.HOST), ("-pepola", routes.DEFAULT), (".wasm", WASM)):
            require(ref.file_digest(archive / (i + suffix)) == digest, f"archive {i}{suffix}")
    controls = load(root / "earlier/controls.json")
    require(len({item["control"] for item in controls}) == len(controls) == 13
            and all(item["rejected"] is True for item in controls), "runner controls")
    mac = root / "native/mac-arm64"
    hosted_root = root / "runs" / str(NATIVE)
    records, hosts, behaviors = {}, {}, {}
    for role, target in host.ROLES.items():
        local = role == "mac-arm64"
        folder = mac if local else hosted_root / role
        prefix = (root / "native/request.txt").read_text().strip() if local else request(NATIVE)
        records[role], hosts[role] = check_host(folder, role, prefix)
        current = records[role]["kit"]["cases"]
        baseline = records["mac-arm64"]["kit"]["cases"]
        result = behavior(mac / "kit", baseline, target, current)
        require(behaviors.setdefault(target, result) == result, "divergent target replay")
        if role in LINUX:
            check_linux(root / "runs" / str(LAUNCH) / role, role, hosts[role]["compilers"]["rebuilt"])
    require(hosts["windows-a"]["cc"] == hosts["windows-b"]["cc"], "different Zig drivers")
    windows = check_windows(archive, hosted_root, records)
    # One full table plus explicit per-target deltas. Raw channels stay in the evidence.
    base = behaviors.pop("mac-arm64")
    differences = {k: {key: v for key, v in values.items() if base[key] != v}
                   for k, values in behaviors.items()}
    return {"hosts": hosts, "windows_compiler_changes": windows, "case_sha256": base,
            "target_deltas": differences, "phase5_inventory": old["inventory_sha256"]}


def browsers(root, linux_desktop):
    folder = root / "runs" / str(BROWSER) / "browser"
    require((folder / "request.txt").read_text().strip() == request(BROWSER)
            and ref.file_digest(folder / "desktop.bin") == linux_desktop, "browser comparator")
    records = [validate_browser(folder / "browser", linux_desktop, WASM, host.MANIFEST)]
    for label in ("staging", "repeat"):
        records.append(validate_browser(root / "browser" / label, routes.DEFAULT, WASM, host.MANIFEST,
                                        wasm_path=root / "archive/first.wasm"))
    require(len({r["attempt"] for r in records}) == 3 and
            len({r["responses_sha256"] for r in records}) == 1, "missing or different browser replay")
    return records


def route_answers(folder):
    cases = load(folder / "chips-results.json")
    require(len(cases) == 102, "wrong native case count")
    for index, case in enumerate(cases):
        require(case["index"] == index, "wrong native case order")
        if case["binary"] in {"decoder0", "decoder2"}:
            for field in ("elapsed_ms", "peak_before_bytes", "peak_after_bytes"):
                value = case["result"].pop(field)
                require(type(value) in (float, int) and value >= 0, "invalid decoder measurement")
    contract = load(folder / "contract.json")
    samples = contract.pop("native_samples")
    require(contract["status"] == "proved_within_scope" and contract["inputs_executed"] == 8
            and contract["compiler_sha256"] == routes.HOST and set(samples) == {"0", "2"},
            "missing ordering result")
    # The cc recorder contains the temporary output path. Check the actual
    # selected driver and its products independently of that wrapper's bytes.
    wrapper = contract["backend"].pop("sha256")
    require(len(wrapper) == 64, "missing backend identity")
    drivers = [e for e in routes.events(folder) if e["role"] == "contract-driver"]
    for opt, child in zip(("0", "2"), drivers[:2], strict=True):
        require("-O" + opt in child["args"] and child["sha256"] == routes.CLANG
                and child["artifact"] == samples[opt], "unbound contract product")
    plan = load(folder / "chips-plan.json")
    images = plan.pop("files")
    images.update({"contract-" + k: v for k, v in samples.items()})
    return ref.digest(ref.encode([cases, contract, plan])), images


def selectors(root):
    results = []
    products = []
    for key in ("final", "repeat"):
        folder = root / "routes" / key
        attempt = folder.with_suffix(".request").read_text().strip()
        ticket = load(folder.with_suffix(".ticket"))
        report = routes.verify(folder, attempt, ticket)
        require(report["editor"]["executes"] is False and report["chips_cases"] == 102,
                "unexpected editor or native comparison scope")
        answers, images = route_answers(folder)
        products.append(images)
        results.append({"record_sha256": ticket["record_sha256"], "counts": report["counts"],
                        "answers_sha256": answers,
                        "driver_controls": [row["role"] for row in report["driver_controls"]],
                        "selectors": sorted(report["controls"]), "objects": report["objects"],
                        "attempt": attempt})
    require(results[0]["attempt"] != results[1]["attempt"]
            and all(ref.same(results[0][name], results[1][name]) for name in
                    ("counts", "answers_sha256", "driver_controls", "selectors", "objects")),
            "different route replay")
    first, second = products
    require(first.keys() == second.keys(), "different native products")
    for name, sha in first.items():
        if sha != second[name]:
            require(name.endswith("0"), f"unexpected product change: {name}")
            mac_images(ref.read(root / "routes/final", sha),
                       ref.read(root / "routes/repeat", second[name]))
    return results


def evaluate(root):
    runs = {str(run): hosted(root / "runs" / str(run), run) for run in HOSTED}
    summary = native(root)
    web = browsers(root, summary["hosts"]["linux-x86_64"]["compilers"]["rebuilt"])
    return {"stage": "R1", "base": host.BASE, "manifest": host.MANIFEST, "source": routes.SOURCE,
            "runs": runs, "native": summary, "browser": web, "routes": selectors(root),
            "evidence": fingerprint(root)}


def verify(root):
    expected = load(LOCK)
    require(ref.same(fingerprint(root), expected["evidence"]), "evidence inventory changed")
    result = evaluate(root)
    require(ref.same(result, expected), "R1 result differs from the reviewed baseline")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="extracted R1 evidence directory")
    parser.add_argument("--review", action="store_true", help="print a comparison without accepting it")
    args = parser.parse_args()
    root = args.directory.resolve(strict=True)
    if args.review:
        sys.stdout.buffer.write(ref.encode(evaluate(root)))
    else:
        result = verify(root)
        print(f"Verified R1 at {result['base']}, 148 cases, four targets, two Windows jobs.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, zipfile.BadZipFile) as exc:
        sys.exit(f"R1 verification failed: {exc}")
