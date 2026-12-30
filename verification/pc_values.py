"""Compare the Mac value and storage fixtures with freshly built programs on an Intel PC."""

import argparse
import base64
from collections import Counter
import json
from pathlib import Path
import tempfile

from chips import HERE, INTEL, ROOT, TOOL, bundle, image, pc_execute, require, run, sha, verify, zig
from evidence import provenance
import storage
import values


class Observations:
    """Keep expected records on the Mac. Only fixed programs and inputs travel to the PC."""

    def __init__(self, folder):
        self.folder = folder
        self.sources = {}
        self.inputs = {}
        self.cases = []
        self.answers = []
        self.stdin_conversions = 0

    def observe(self, path, entry, options, data, status, result):
        self.sources[path.stem] = (path, entry)
        if sum(map(len, options)) > 30000:
            # Large matrices exceed the Windows command line. Compare the same
            # streamed invocation on the Mac before sending it to the PC.
            first = options.index("--")
            data = ("\n".join(options[first + 1 :]) + "\n").encode()
            options = [*options[:first], "--stdin"]
            require(
                values.call([path.with_name(path.stem + "-O2"), *options], data)
                == (status, result),
                "stream conversion changed the result",
            )
            self.stdin_conversions += 1
        case = {"binary": path.stem + ".exe", "arguments": options, "exit": status}
        if len(data) > 8192:
            tail = data.lstrip(b" ")
            name = "input-" + sha(tail) + ".bin"
            if name not in self.inputs:
                (self.folder / name).write_bytes(tail)
                self.inputs[name] = sha(tail)
            case.update(shared=name, spaces=len(data) - len(tail), input_sha256=sha(data))
        elif data:
            case["input"] = base64.b64encode(data).decode()
        self.cases.append(case)
        self.answers.append(result)

    def compare(self, opt, pc, keep):
        files = self.inputs.copy()
        for label, (path, entry) in self.sources.items():
            dest = self.folder / (label + ".exe")
            run(TOOL, "build", path, *entry, "--target", INTEL, "--opt", opt, "-o", dest)
            image(dest, INTEL)
            files[dest.name] = sha(dest.read_bytes())
        payload = bundle(self.folder, self.cases, files)
        report = pc_execute(payload, files, pc)
        verify(report, self.cases, self.answers, INTEL)
        for row, case in zip(report["runs"], self.cases, strict=True):
            if "shared" in case:
                row["input_sha256"] = case["input_sha256"]
        raw = (json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n").encode()
        if keep:
            with (keep / f"windows-values-O{opt}.json").open("xb") as stream:
                stream.write(raw)
        for key in files.keys() - self.inputs.keys():
            (self.folder / key).unlink()
        return {
            **{
                k: report[k]
                for k in (
                    "processor",
                    "os",
                    "powershell",
                    "archive",
                    "lf_records",
                    "cleaned",
                    "files",
                )
            },
            "report_sha256": sha(raw),
            "matched": len(report["runs"]),
            "exits": dict(Counter(row["exit"] for row in report["runs"])),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pc", required=True, help="trusted Intel Windows SSH alias")
    parser.add_argument("--keep", type=Path, help="fresh directory for the per-case observations")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(mode=0o700)
    run(ROOT / "pepola", "--version")
    metadata = provenance()
    snapshot = json.loads((HERE / "results/chips.json").read_bytes())
    require(all(metadata[k] == snapshot[k] for k in metadata), "use the chip run compiler")
    with tempfile.TemporaryDirectory(prefix="PePoLa PC values ") as tmp:
        folder = Path(tmp)
        binaries = folder / "intel"
        binaries.mkdir()
        observations = Observations(binaries)
        suite = values.Programs(folder, observations.observe)
        numeric = values.exercise(suite)
        reference = json.loads((HERE / "results/values.json").read_bytes())
        require(
            suite.programs == reference["reference_cases"]
            and numeric == reference["numeric_checks"]
            and len(observations.cases) == 1426,
            "value suite changed",
        )
        capacity = storage.verify(folder, observations.observe)
        require(
            capacity["exact"]["words"] == 1048576
            and len(observations.cases) == 1609
            and len(observations.sources) == 19
            and observations.stdin_conversions == 12,
            "storage suite changed",
        )
        report = {
            **metadata,
            "zig": run(zig(), "version").decode().strip(),
            "value_cases": suite.programs,
            "storage_cases": 183,
            "large_argv_sent_via_stdin": observations.stdin_conversions,
            "programs_per_mode": len(observations.sources),
        }
        for opt in ("0", "2"):
            record = observations.compare(opt, args.pc, args.keep)
            require(record["processor"] == snapshot[INTEL]["processor"], "different PC")
            report["O" + opt] = record
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
