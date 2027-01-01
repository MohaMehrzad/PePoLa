"""Check a deterministic binary32 length corpus against exact rational arithmetic."""

from collections import Counter
from pathlib import Path
import json
import os
import platform
import subprocess
import tempfile

from chips import TOOL, require, run, sha, zig
from evidence import provenance, same, strict_json
from numeric_oracle import canonical, magnitude, vectors

SOURCE = b"module demo\nuse geometry\nfn main(v:vec3)->f32!{}=length(v)\n"
COUNT = 32768
# Batch the emitted entry with a fresh state per row. The ordinary executable,
# argument parser and process exit statuses are covered separately by values.py.
DRIVER = r"""
#undef main
int main(void) {
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) == -1 ||
        _setmode(_fileno(stdout), _O_BINARY) == -1) return 5;
#endif
    char line[256];
    while (fgets(line, sizeof line, stdin)) {
        state s = {0};
        s.fuel = PP_FUEL;
        const char *p = line;
        if (!read_value(&p,inputs[0],s.m+locations[0]) || strcmp(p,"\n")) return 2;
        PP_ENTRY(&s);
        int code = report_result(1,&s);
        if (code != 0 && code != 3) return code;
    }
    return ferror(stdin) || fflush(stdout) || ferror(stdout);
}
"""


def exercise(tool=None):
    windows = os.name == "nt"
    linux = platform.system() == "Linux"
    if tool is None:
        tool = TOOL.with_suffix(".exe") if windows else TOOL
    configurations = ("O0", "O2") if windows else ("O0", "O2", "asan_ubsan")
    fingerprint = provenance(tool)
    sample = list(vectors(COUNT - 16))
    require(len(sample) == COUNT, "unexpected sample size")
    data = ["vec3(" + ",".join(vector) + ")\n" for vector in sample]
    raw = "".join(data).encode()
    commands = "".join("run\t--\t" + row for row in data).encode()
    counts = Counter()
    records = []
    with tempfile.TemporaryDirectory(prefix="PePoLa lengths ") as directory:
        folder = Path(directory)
        source = folder / "length.pep"
        source.write_bytes(SOURCE)
        graph = strict_json(run(tool, "check", source, "--json"))
        session = run(tool, "session", source, data=commands)
        require(session.endswith(b"\n") and b"\r" not in session, "session record endings")
        for vector, line in zip(sample, session.splitlines(), strict=True):
            row = strict_json(line)
            truth = magnitude(vector)
            overflow = truth == "trap.nonfinite"
            expected = truth if overflow else canonical(truth)
            require(
                row["ok"] is not overflow
                and row["exit"] == (3 if overflow else 0)
                and row["steps"] == 9
                and same(row["v"], 1)
                and row["source_id"] == graph["source_id"]
                and row["tool_version"] == fingerprint["tool_version"]
                and row["symbol"] == ("length" if overflow else "main")
                and row["code" if overflow else "value"] == expected
                and (row["path"] == [] if overflow else row["type"] == "f32"),
                (vector, expected, row),
            )
            counts["overflow" if overflow else "finite"] += 1
            for key in ("reused", "exit", "file", "message", "line", "column"):
                row.pop(key, None)
            records.append(row)
        emitted = run(tool, "emit-c", source)
        (folder / "batch.c").write_bytes(
            b"#define main original_main\n" + emitted + DRIVER.encode()
        )
        modes = {}
        for mode in configurations:
            binary = folder / (mode + ".exe" if windows else mode)
            compiler = (
                [zig(), "cc", "-target", "x86_64-windows-gnu", "-g0", "-s"]
                if windows
                else ["clang"]
                if (mode == "asan_ubsan" or not linux)
                else ["cc"]
            )
            flags = (
                ["-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"]
                if mode == "asan_ubsan"
                else ["-" + mode]
            )
            libs = ["-lshell32"] if windows else (["-lm"] if linux else [])
            run(
                *compiler,
                "-std=c11",
                "-ffp-contract=off",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                *flags,
                "batch.c",
                *libs,
                "-o",
                binary,
                cwd=folder,
            )
            process = subprocess.run([binary], input=raw, capture_output=True, timeout=120)
            require(not process.returncode and not process.stderr, (mode, process.stderr[:300]))
            require(process.stdout.endswith(b"\n") and b"\r" not in process.stdout, mode)
            for i, (row, line) in enumerate(zip(records, process.stdout.splitlines(), strict=True)):
                native = strict_json(line)
                require(same(native, row), (mode, sample[i], row, native))
            modes[mode] = len(records)
    require(fingerprint == provenance(tool), "compiler changed")
    return {
        **fingerprint,
        "input_sha256": sha(raw),
        "results_sha256": sha(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode("ascii")
        ),
        "source_id": graph["source_id"],
        "counts": counts,
        "native": modes,
        "steps": 9,
        "cases": len(records),
    }


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2, sort_keys=True))
