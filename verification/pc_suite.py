"""Package, run by SSH or check the same Intel suite against trusted Mac observations."""

import argparse
import json
from pathlib import Path
import tempfile
import zipfile

from evidence import member_bytes, regular

from chips import (
    ARM,
    HERE,
    INTEL,
    bundle,
    image,
    pc_execute,
    receiver,
    require,
    sha,
    verify,
    verify_receiver,
)
from package import DISTRIBUTION_FILES, HEADER, VERSION, catalog, copy_resources, write_zip


def plan(snapshot):
    """Keep the cases and answers under Mac control. A returned report supplies observations only."""
    mac, pc = snapshot[ARM], snapshot[INTEL]
    require(mac["executed"] is True and len(mac["runs"]) == 102, "need a full Mac run")
    require(
        all(row["index"] == i for i, row in enumerate(mac["runs"]))
        and len({(r["binary"], tuple(r["arguments"]), r.get("input")) for r in mac["runs"]}) == 102
        and sum(r["binary"] == "pepola" for r in mac["runs"]) == 26
        and all(t["planned_cases"] == 102 and t["compiler_cases"] == 26 for t in (mac, pc)),
        "incomplete or repeated suite",
    )
    require(
        "pepola.exe" in pc["files"] and len(pc["files"]) == 38, "missing Intel compiler or programs"
    )
    cases, answers = [], []
    for row in mac["runs"]:
        name = row["binary"] + ".exe"
        require(name in pc["files"], name)
        case = {k: row[k] for k in ("arguments", "exit", "input") if k in row}
        cases.append({"binary": name, **case})
        answers.append(None if name in ("decoder0.exe", "decoder2.exe") else row["result"])
    return cases, answers


def create(snapshot, built, output):
    cases, _ = plan(snapshot)
    pc = snapshot[INTEL]
    directory = built / INTEL
    for name, digest in pc["files"].items():
        require(Path(name).name == name and "\\" not in name, "invalid file name")
        path = directory / name
        require(path.is_file() and not path.is_symlink(), name)
        require(
            path.stat().st_size == pc["file_bytes"][name] and sha(path.read_bytes()) == digest, name
        )
        if name.endswith(".exe"):
            image(path, INTEL)
    payload = bundle(directory, cases, pc["files"])
    script = receiver(payload, disk=True)
    require(sha(payload) == pc["bundle_sha256"], "suite differs from the SSH test payload")
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"PePoLa-{VERSION}-intel-checks.zip"
    require(not destination.exists() and not destination.is_symlink(), "choose a fresh output path")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        (stage / "tests.zip").write_bytes(payload)
        (stage / "verify.ps1").write_bytes(script.encode("ascii"))
        copy_resources(stage, DISTRIBUTION_FILES)
        (stage / "START.md").write_text(
            f"""{HEADER}

# PePoLa {VERSION} Intel verification

[MIT License](LICENSE)

Extract the outer archive to a new writable folder on the intended Intel x64 Windows PC.
Keep `tests.zip` intact. Use 64-bit Windows PowerShell 5.1 or newer in that folder.
If local policy permits running the script, run `.\\verify.ps1`. No network, installer,
compiler toolchain or administrator access is needed.

The script checks CPU identity and hashes, runs {len(cases)} invocations, then removes its
scratch directory. It leaves a new `result.json` beside the script. That file includes
processor and OS versions, test outputs, hashes and memory observations. Keep it private.
The script refuses to overwrite an earlier result. Use a fresh folder for another run.

A result file alone does not establish a pass. Compare the returned file with the
trusted Mac source snapshot using `python3 -B verification/pc_suite.py check PATH_TO_RESULT`.
Review the processor name and the two decoder measurements. This check never modifies the
source or the published evidence. An interrupted run can leave a temporary directory.
""",
            encoding="utf-8",
        )
        names = ["tests.zip", "verify.ps1", "START.md", *DISTRIBUTION_FILES]
        (stage / "SHA256SUMS").write_bytes(catalog(stage, names))
        write_zip(stage, names + ["SHA256SUMS"], destination)


def read_payload(snapshot, archive):
    plan(snapshot)
    # Only the payload recorded by this trusted checkout may reach a PC.
    # Use the local receiver and ignore any script bundled in the outer ZIP.
    regular(archive, 20 * 1024 * 1024)
    member = f"PePoLa-{VERSION}-intel-checks/tests.zip"
    with zipfile.ZipFile(archive) as z:
        require(z.namelist().count(member) == 1, "missing or repeated PC payload")
        require(z.getinfo(member).file_size <= 16 * 1024 * 1024, "payload too large")
        payload = member_bytes(z, z.getinfo(member), 16 * 1024 * 1024)
    require(sha(payload) == snapshot[INTEL]["bundle_sha256"], "wrong PC payload")
    return payload


def compare(snapshot, report):
    cases, answers = plan(snapshot)
    pc = snapshot[INTEL]
    verify_receiver(report, pc["bundle_sha256"], pc["files"])
    require("Windows" in report["os"], "expected a Windows report")
    verify(report, cases, answers, INTEL)
    return {
        "tool_version": snapshot["tool_version"],
        "compiler_sha256": pc["files"]["pepola.exe"],
        "powershell": report["powershell"],
        "lf_records": report["lf_records"],
        "processor": report["processor"],
        "os": report["os"],
        "matched": len(cases),
        "archive": report["archive"],
        "cleaned": report["cleaned"],
        "decoders": [
            r["result"]
            for r, expected in zip(report["runs"], answers, strict=True)
            if expected is None
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("make", help="use the directory retained with chips.py --keep")
    make.add_argument("--built", required=True, type=Path)
    make.add_argument("--output", required=True, type=Path)
    connect = sub.add_parser(
        "connect", help="run a matching test archive on the intended PC by SSH"
    )
    connect.add_argument("--pc", required=True, help="trusted SSH alias")
    connect.add_argument("archive", type=Path, help="Intel check archive")
    connect.add_argument(
        "--report", type=Path, help="new file for the complete verified observations"
    )
    check = sub.add_parser(
        "check", help="compare a returned JSON file to the trusted local evidence"
    )
    check.add_argument("result", type=Path)
    args = parser.parse_args()
    snapshot = json.loads((HERE / "results/chips.json").read_bytes())
    if args.action == "make":
        create(snapshot, args.built, args.output)
    elif args.action == "connect":
        if args.report:
            require(
                args.report.parent.is_dir()
                and not args.report.exists()
                and not args.report.is_symlink(),
                "use an unused file in an existing directory for the report",
            )
        payload = read_payload(snapshot, args.archive)
        report = pc_execute(payload, snapshot[INTEL]["files"], args.pc)
        result = compare(snapshot, report)
        if args.report:
            with args.report.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
                stream.write("\n")
        print(json.dumps(result, indent=2))
    else:
        regular(args.result, 2 * 1024 * 1024)
        print(json.dumps(compare(snapshot, json.loads(args.result.read_bytes())), indent=2))


if __name__ == "__main__":
    main()
