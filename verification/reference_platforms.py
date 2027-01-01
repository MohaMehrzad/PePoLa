"""Verify the saved Phase 5 evidence for R1 without executing any archive member.

The reviewed inventory is specific to the reference run. To review a replacement,
use the selected revision's hosted_parity.py compare-final with and without the
Mac summary. Compare each result byte for byte to its saved counterpart, review
the underlying receipts and artifacts, then update the inventory pin separately.
"""

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import zipfile

if __package__:
    from .evidence import member_bytes, read_regular, same, strict_json
else:
    from evidence import member_bytes, read_regular, same, strict_json


# Canonical JSON of relative paths and SHA-256 digests. Includes the CI-only
# comparison and the separate Mac-inclusive result for 5ec213a, run 53122472505.
REVIEWED = "d5ffcb74ff8982e21856e69925ee57496f26d348a9f49089a2461515bf99c7e7"
MIB = 1024 * 1024
TARGETS = {
    "mac-arm64": "mac_arm64_zip_sha256",
    "linux-arm64": "linux_arm64_gcc_zip_sha256",
    "linux-x86_64": "linux_x86_64_gcc_zip_sha256",
    "windows-x86_64": "windows_x86_64_hosted_zip_sha256",
}


def digest(data):
    return sha256(data).hexdigest()


def json_digest(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def expect(actual, expected, label):
    if not same(actual, expected):
        raise ValueError(f"mismatched {label}")


def snapshot(root):
    """Use a single bounded read for both the inventory and the later checks."""
    paths = [root / "final-4platform-comparison.json"]
    for pattern in ("ci/*/*", "mac/*.json", "mac/kit/*.zip"):
        paths.extend(p for p in root.glob(pattern) if p.suffix in {".json", ".txt", ".zip", ".sha256"})
    expect(len(paths), 33, "Phase 5 artifact count")
    raw = {
        path.relative_to(root).as_posix(): read_regular(path, (20 if path.suffix == ".zip" else 1) * MIB)
        for path in paths
    }
    identities = {name: digest(data) for name, data in raw.items()}
    expect(json_digest(identities), REVIEWED, "reviewed Phase 5 evidence inventory")
    return {Path(name): data for name, data in raw.items()}, identities


def members(data):
    with zipfile.ZipFile(BytesIO(data)) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("duplicate ZIP member")
        return {item.filename: member_bytes(archive, item, 8 * MIB) for item in archive.infolist()}


def check_kit(data, summary, comparison):
    target = summary["target"]
    kit = summary["kit"]
    key = TARGETS[target]
    expect(digest(data), comparison["kits"][key], f"{target} kit archive")
    expect(kit["zip_sha256"], comparison["kits"][key], f"{target} kit identity")
    expect(len(data), kit["zip_bytes"], f"{target} kit size")
    prefix = Path(kit["zip_name"]).stem + "/"
    files = members(data)
    catalog = files.pop(prefix + "SHA256SUMS")
    actual = "".join(f"{digest(raw)}  {name.removeprefix(prefix)}\n" for name, raw in sorted(files.items()))
    if catalog != actual.encode():
        raise ValueError(f"{target} kit catalog differs from members")
    compiler = files[prefix + ("pepola.exe" if target == "windows-x86_64" else "pepola")]
    expect(digest(compiler), summary["compiler_sha256"], f"{target} executable")
    expect(len(compiler), summary["chips"]["compiler_bytes"], f"{target} executable size")
    return {"kit_sha256": digest(data), "compiler_sha256": digest(compiler), "members_checked": len(files)}


def check_runs(runs, cases, expected, *, replay=False):
    """Bind the observations to the ordered plan, including failed cases."""
    expect([len(cases), len(runs)], [102, 102], "case counts")
    deterministic = []
    for index, (case, row) in enumerate(zip(cases, runs, strict=True)):
        expect([case["index"], row["index"]], [index, index], f"case {index} order")
        binary = row["binary"].removesuffix(".exe")
        expect(binary, case["binary"].removesuffix(".exe"), f"case {index} binary")
        expect(row["exit"], case["exit"], f"case {index} exit")
        if not replay:
            expect(row["arguments"], case["arguments"], f"case {index} arguments")
        if not binary.startswith("decoder"):
            deterministic.append(dict(index=index, binary=binary, exit=row["exit"], result=row["result"]))
    expect(len(deterministic), 100, "deterministic cases")
    expect(json_digest(deterministic), expected, "deterministic results")


def check_bundle(raw, reports, result):
    folder = next(p.parent for p in raw if p.name == "bundle.zip")
    data = raw[folder / "bundle.zip"]
    expect(digest(data), result["windows_bundle_sha256"], "Windows bundle")
    expect(raw[folder / "bundle.sha256"].decode().strip(), digest(data), "bundle checksum")
    files = members(data)
    plan_bytes = files.pop("plan.json")
    plan = strict_json(plan_bytes)
    hashes = {key: digest(value) for key, value in files.items()}
    expect(len(hashes), 38, "Windows replay files")
    expect(plan["files"], [{"name": k, "sha256": v} for k, v in sorted(hashes.items())], "bundle members")
    receipts = [reports[f"run-{label}-receipt.json"] for label in ("a", "b")]
    for label, receipt in zip(("a", "b"), receipts, strict=True):
        expect(receipt["label"], f"windows-{label}", "replay job")
        expect(receipt["files"], hashes, "replay file hashes")
        expect(receipt["plan_sha256"], digest(plan_bytes), "replay plan")
        expect(receipt["bundle_sha256"], digest(data), "replay bundle")
        check_runs(receipt["runs"], plan["cases"], result["chips_non_decoder_sha256"], replay=True)
    for field in ("runner_name", "challenge_nonce", "child_pids_sha256"):
        if receipts[0][field] == receipts[1][field]:
            raise ValueError(f"repeated Windows {field}")
    return plan["cases"], hashes


def verify_platforms(directory: Path, commit: str, manifest: Path) -> dict:
    """Check existing four-host receipts. Never infer acceptance of the baseline."""
    raw, identities = snapshot(directory)
    records = {p: strict_json(data) for p, data in raw.items() if p.suffix == ".json"}
    reports = {p.name: record for p, record in records.items()}
    result = reports["final-4platform-comparison.json"]
    manifest_sha = digest(read_regular(manifest, MIB))
    for name, record in reports.items():
        if name.startswith(("summary-", "final-", "site-browser-")):
            expect(record["ok"], True, name)
            expect(record["commit_sha"], commit, f"{name} revision")
            expect(record["inputs_manifest_sha256"], manifest_sha, f"{name} input manifest")
    expect(result["mac_included"], True, "Mac evidence")
    expect(reports["replay.json"]["manifest_sha256"], manifest_sha, "archive replay")
    cases, bundle = check_bundle(raw, reports, result)
    hosts = {}
    for path, summary in records.items():
        if not path.name.startswith("summary-") or summary["kind"] == "windows-b":
            continue
        target = summary["target"]
        label = summary.get("compiler_label", summary["kind"])
        chips = records[path.with_name(f"chips-{label}.json")]
        runs = chips[target]
        for source in (chips, runs):
            expect(source["compiler_sha256"], summary["compiler_sha256"], f"{target} compiler")
        expect(runs["executed"], True, f"{target} execution")
        expect(summary["chips"]["non_decoder_sha256"], result["chips_non_decoder_sha256"], target)
        check_runs(runs["runs"], cases, result["chips_non_decoder_sha256"])
        if target == "windows-x86_64":
            expect(runs["files"], bundle, "Windows replay inputs")
        if label == "clang":
            # Linux only retained the GCC kit. Do not credit it as the Clang archive.
            continue
        base = path.parent / "kit" if target == "mac-arm64" else path.parent
        kit = check_kit(raw[base / summary["kit"]["zip_name"]], summary, result)
        release = summary["rust_tests"]["release"]
        expect(len(set(release["tests"])), release["passed"], f"{target} Rust test inventory")
        expect(release["passed"], result["rust_tests"][target.replace("-", "_")], target)
        hosts[target] = dict(
            **kit, rustc=summary["rustc"], cargo=summary["cargo"], toolchain=chips["toolchain"],
            rust_release_tests=release["passed"], python_tests=summary["python_tests"]["passed"],
            summary=path.as_posix(),
        )
    expect(sorted(hosts), sorted(TARGETS), "target inventory")
    expect(reports["replay.json"]["compiler_sha256"], hosts["mac-arm64"]["compiler_sha256"], "Mac replay")
    return {
        "ok": True,
        "scope": "Saved Phase 5 evidence only. No new target executions or baseline acceptance.",
        "commit_sha": commit,
        "inputs_manifest_sha256": manifest_sha,
        "inventory_sha256": REVIEWED,
        "files": identities,
        "targets": hosts,
        "ordered_cases_per_run": len(cases),
        "windows_bundle_sha256": result["windows_bundle_sha256"],
        "windows_replays": 2,
        "comparison": result["per_case_digests"],
        "limitations": [
            "Linux Clang kit binaries were not retained. The summaries and case results are available.",
            "The site receipt contains results only. Browser module and worker bytes remain unverified.",
            "Existing reports do not trace every loaded child executable.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--manifest", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = verify_platforms(args.directory, args.commit, args.manifest)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
