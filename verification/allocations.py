"""Test every growth failure of the generated input adapter across host targets."""

from evidence import provenance

import json
import os
from pathlib import Path
import subprocess
import tempfile

from chips import ARM, HERE, INTEL, LAUNCHER, LINUX_TARGETS, TOOL, host_target, image, require, run, zig


def main():
    target = host_target()
    run(LAUNCHER, "--version")
    with tempfile.TemporaryDirectory(prefix="pepola allocations ") as tmp:
        path = Path(tmp)
        src = b"""module meter
fn main(s:text,i:u32)->u32!{}=own(xs,list(len(s),1),let(w,edit(xs,v,write(v,1,i)),let(buf,freeze(xs),opt(at(buf,1),0,value,div(42,value)))))
"""
        program = run(TOOL, "emit-c", "-", data=src)
        (path / "program.c").write_bytes(program)
        (path / "allocations.c").write_bytes((HERE / "allocations.c").read_bytes())
        exe = path / ("meter.exe" if target == INTEL else "meter")
        if target == INTEL:
            run(
                zig(),
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-std=c11",
                "-O1",
                "-g0",
                "-s",
                "-fsanitize-undefined-strip-path-components=-1",
                "-ffp-contract=off",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                "allocations.c",
                "-lshell32",
                "-o",
                exe.name,
                cwd=path,
            )
        else:
            arch_flags = ["-arch", "arm64"] if target == ARM else []
            libs = ["-lm"] if target in LINUX_TARGETS else []
            run(
                "clang",
                *arch_flags,
                "-std=c11",
                "-O1",
                "-g0",
                "-fsanitize-undefined-strip-path-components=-1",
                "-ffp-contract=off",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-function",
                "-fsanitize=address,undefined",
                "-fno-sanitize-recover=all",
                "allocations.c",
                *libs,
                "-o",
                exe.name,
                cwd=path,
            )
        image(exe, target)
        rows = []

        def probe(case, data, status, expected, fail=0, fuel=100):
            args = [exe, "--json", "--fuel", str(fuel)]
            args += ["--stdin"] if data is not None else ['"a"', "1"]
            result = subprocess.run(
                args,
                input=data or b"",
                capture_output=True,
                timeout=30,
                env=dict(os.environ, PEPOLA_FAIL_ALLOCATION=str(fail)),
            )
            require(result.returncode == status, (case, result.returncode, result.stderr[:300]))
            stats = json.loads(result.stderr)
            reply = json.loads(result.stdout)
            require(reply.get("value" if status == 0 else "code") == expected, reply)
            require(stats["live"] == 0, stats)
            require(stats["releases"] == int(fail != 1 and data is not None), stats)
            if fail:
                require(stats["attempts"] == fail and reply["stage"] == "io", stats)
            if data is None:
                require(stats["attempts"] == 0, stats)
            rows.append(
                {"case": case, "exit": status, "outcome": expected, "fail_at": fail, **stats}
            )
            return stats["attempts"]

        probe("argv owner", None, 0, "42")
        probe("stdin owner", b'"a"\n1\n', 0, "42")
        probe("bad value", b'"a"\n2!\n', 2, "input")
        probe("missing value", b'"a"\n', 2, "input")
        probe("extra value", b'"a"\n1\n2\n', 2, "input")
        probe("trap", b'"a"\n0\n', 3, "trap.divide_zero")
        probe("exhaustion", b'"a"\n1\n', 4, "L001", fuel=1)
        # Force every buffer size. Padding is legal, and CRLF is outside the byte budget.
        maximum = b" " * (16 * 1024 * 1024 - 3) + b'"x"\r\n1\n'
        count = probe("maximum legal line", maximum, 0, "42")
        require(count > 1, "no resize exercised")
        probe("oversize", b" " + maximum, 2, "input")
        for i in range(1, count + 1):
            probe("allocation failure", maximum, 5, "H001", fail=i)
        print(
            json.dumps(
                {
                    **provenance(),
                    "instrumentation": "generated C calls only",
                    "growth_points": count,
                    "programs": rows,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
