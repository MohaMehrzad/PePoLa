"""Alternate two Phase 4 revisions on the same inputs on macOS ARM64 or Linux (ARM64/x86-64)."""

import argparse
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import platform
import shutil
import tempfile
from time import perf_counter_ns
from zipfile import ZipFile

from chips import ARM, LINUX_TARGETS, ROOT, host_target, image, linux_os_label, require, run, sha
from evidence import read_regular
from incremental import change, session
from iteration import BASELINE, CONDITIONS, graph, label, summary, trial
from package import VERSION

FROZEN = {
    "1ae465e123d53747968ed944ef1a23365f172da2767fee28091a3618d95a2d36": "0.2.0",
    "c87753fe6117c470d7fe22386a340ecd4dee5ed1df8b87393dbb14afe88b08c6": "0.2.1",
    "475b9ad46d4dc79ef93798bb597022ff1b011ffaa9dfdda045c4877923d145d9": "0.2.2",
}
BATCHES = 20


def prepare(folder, archive):
    raw = read_regular(archive, 64 * 1024 * 1024)
    digest = sha(raw)
    require(digest in FROZEN, "expected an original, pinned Phase 4 source ZIP")
    baseline = FROZEN[digest]
    with ZipFile(BytesIO(raw)) as old:
        for name in old.namelist():
            relative = Path(name).relative_to(f"PePoLa-{baseline}-source")
            if relative.parts[0] in (
                "src",
                "stdlib",
                "native",
                "Cargo.toml",
                "Cargo.lock",
                "pepola",
            ):
                target = folder / baseline / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(old.read(name))
    (folder / baseline / "pepola").chmod(0o755)
    current = folder / VERSION
    current.mkdir()
    for name in ("src", "stdlib", "native"):
        shutil.copytree(ROOT / name, current / name)
    for name in ("Cargo.toml", "Cargo.lock", "pepola"):
        shutil.copy2(ROOT / name, current / name)

    target = host_target()
    tools = {}
    for version in (baseline, VERSION):
        root = folder / version
        launcher = root / "pepola"
        binary = root / "target/release/pepola"
        version_line = run(launcher, "--version").decode().strip()
        require(version_line == f"pepola {version} (K + modules)", version_line)
        image(binary, target)
        tools[version] = {"launcher": launcher, "direct_check": binary}
    return tools, digest


def batch(samples, number, measure, *, prepare_pair=None):
    versions = tuple(samples)
    for v in versions:
        samples[v].append([])
    for n in range(60):
        if prepare_pair is not None:
            prepare_pair(n)
        order = versions if (number + n) % 2 == 0 else versions[::-1]
        for version in order:
            value = measure(version, n)
            require(value is not None, f"failed {version} verdict at batch {number}, index {n}")
            if n >= 10:
                samples[version][-1].append(value)


def measure_cli(tools, readings):
    trials = {}
    for name in CONDITIONS:
        trials[name] = {}
        for version, paths in tools.items():
            tool = paths.get(name, paths["launcher"])
            trials[name][version] = [
                trial(name, seed, tool=tool, version=version) for seed in (10, 0)
            ]
    for i in range(BATCHES):
        start = i % len(CONDITIONS)
        for name in CONDITIONS[start:] + CONDITIONS[:start]:

            def measure(v, n, condition=name):
                return trials[condition][v][int(n >= 10)]()

            batch(readings[name], i, measure)


def measure_session(tools, folder, samples):
    path = folder / "graph.pep"
    variants = [graph(0)[:-3] + n + b")\n" for n in (b"1", b"2")]
    ids = list(map(label, variants))
    path.write_bytes(variants[0])
    with ExitStack() as stack:
        send = {}
        for version, paths in tools.items():
            send[version] = stack.enter_context(session(path, paths["direct_check"]))
            first = send[version]("check")
            require(first["functions"] == 256 and first["source_id"] == ids[0], "bad baseline")

        def measure(v, n):
            index = (n + 1) % 2
            start = perf_counter_ns()
            reply = send[v]("check")
            require(
                reply["exit"] == 0
                and reply["tool_version"] == v
                and reply["source_id"] == ids[index]
                and reply["functions"] == 256
                and reply["reused"]["checked"] == 255
                and reply["reused"]["parsed"] == 0,
                reply,
            )
            return perf_counter_ns() - start

        def edit(n):
            change(path, variants[(n + 1) % 2])

        for i in range(BATCHES):
            batch(samples, i, measure, prepare_pair=edit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="pinned 0.2.0, 0.2.1 or 0.2.2 source archive")
    args = parser.parse_args()
    host = host_target()
    if host == ARM:
        require(
            platform.system() == "Darwin"
            and platform.machine() == "arm64"
            and run("sysctl", "-n", "sysctl.proc_translated").strip() == b"0",
            "native Apple silicon required",
        )
        host_label = run("sysctl", "-n", "machdep.cpu.brand_string").decode().strip()
    else:
        require(host in LINUX_TARGETS, "macOS ARM64 or Linux ARM64/x86_64 required")
        host_label = f"{linux_os_label()} ({platform.machine()})"
    require(sha(graph(0)) == BASELINE, "fixture changed")
    with tempfile.TemporaryDirectory(prefix="pepola paired ") as tmp:
        folder = Path(tmp)
        tools, digest = prepare(folder, args.baseline)

        def identities():
            return {
                v: {k: sha(p.read_bytes()) for k, p in paths.items()} for v, paths in tools.items()
            }

        hashes = identities()
        readings = {c: {v: [] for v in tools} for c in (*CONDITIONS, "session")}
        measure_cli(tools, readings)
        measure_session(tools, folder, readings["session"])
        require(identities() == hashes, "compiler or launcher changed")
        results = {
            c: {v: summary(rows) for v, rows in pair.items()} for c, pair in readings.items()
        }
        require(
            all(
                d["runs"] == 1000 and d["failures"] == 0
                for r in results.values()
                for d in r.values()
            ),
            "incomplete pair",
        )
        print(
            json.dumps(
                {
                    "host": host_label,
                    "tool_version": VERSION,
                    "compiler_sha256": hashes[VERSION]["direct_check"],
                    "baseline_source_sha256": digest,
                    "graph_sha256": BASELINE,
                    "sha256": hashes,
                    "conditions": results,
                },
                separators=(",", ":"),
            )
        )


if __name__ == "__main__":
    main()
