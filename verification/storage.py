"""Exercise large live values, both branch arms and the exact native storage limit."""

from evidence import provenance

import json
import os
from pathlib import Path
import platform
import tempfile

from chips import ARM, INTEL, ROOT, TOOL, image, require, run, sha, zig
from values import MODES, Programs

TYPE = "list(list(u32,256),16)"
WORDS = 16 * 256
LIMIT = 4 * 1024 * 1024 // 4


def matrix(base):
    rows = [
        "list(" + ",".join(str(base + i + j) for j in range(256)) + ")"
        for i in range(0, WORDS, 256)
    ]
    return "list(" + ",".join(rows) + ")"


def chain():
    # 84 callers need three blocks each. The leaf needs two and the entry
    # has two additional parameters. Each block is one 4,096-word value.
    lines = ["module boundary", f"fn main(x:{TYPE},y:{TYPE},z:{TYPE})->{TYPE}!{{}}=link1(x)"]
    lines += [f"fn link{i}(x:{TYPE})->{TYPE}!{{}}=link{i + 1}(x)" for i in range(1, 84)]
    lines.append(f"fn link84(x:{TYPE})->{TYPE}!{{}}=x")
    return "\n".join(lines) + "\n"


def build(suite, label, source, words):
    program = suite.build(label, source)
    generated = program.with_suffix(".c").read_bytes()
    require(f"#define PP_CELLS {words}\n".encode() in generated, f"{label} storage")
    pe = program.with_suffix(".exe")
    run(TOOL, "build", program, "--target", INTEL, "--opt", "2", "-o", pe)
    image(pe, INTEL)
    return program, {
        "source_sha256": sha(program.read_bytes()),
        "words": words,
        "pe_bytes": pe.stat().st_size,
    }


def verify(folder, observe=None):
    suite = Programs(folder, observe)
    a, b, c = [matrix(i * WORDS) for i in range(3)]
    branch_source = f"module arms\nfn main(x:{TYPE},y:{TYPE},flag:bool)->{TYPE}!{{}}=if(flag,x,y)\n"
    # Parameters, result and a single arm are live together, plus two booleans.
    branch, arms = build(suite, "arms", branch_source, 4 * WORDS + 2)
    for flag, value in (("true", a), ("false", b)):
        record = suite.compare(branch, [a, b, flag], value, all_budgets=True)
        require(record["steps"] == 3, "if must evaluate just one arm")

    source = chain()
    full, exact = build(suite, "boundary", source, LIMIT)
    steps = 84 * 2 + 1
    data = ("\n".join((a, b, c)) + "\n").encode()
    for budget in range(steps + 2):
        result = suite.compare(full, [], "L001" if budget < steps else a, stdin=data, fuel=budget)
        require(result["steps"] == min(budget, steps), ("chain fuel", budget))
        if budget < steps:
            function = "main" if budget < 2 else f"link{budget // 2}"
            require(
                result["symbol"] == function and result["path"] == ([0] if budget % 2 else []),
                ("chain interruption", budget, function),
            )

    over = folder / "over.pep"
    over.write_text(source.replace("main(", "main(extra:u32,", 1))
    run(TOOL, "check", over)
    rejected = {}
    for target in (ARM, INTEL):
        dest = folder / ("over.exe" if target == INTEL else "over")
        error = json.loads(
            run(TOOL, "build", over, "--target", target, "-o", dest, "--json", expected=4)
        )
        require(
            (error["code"], error["stage"], error["symbol"]) == ("L001", "native", "main"), error
        )
        require(not dest.exists() and not dest.is_symlink(), "oversized image published")
        rejected[target] = error["code"]
    require(all(suite.counts[mode] == 183 for mode in MODES), suite.counts)
    return {
        "branch": arms,
        "exact": {**exact, "steps": steps, "budgets": steps + 2},
        "extra_word_rejected": rejected,
        "mac_comparisons": suite.counts,
        "reference_verdicts": suite.codes,
        "windows_executed": False,
    }


def main():
    require(
        platform.system() == "Darwin"
        and platform.machine() == "arm64"
        and run("sysctl", "-n", "sysctl.proc_translated").strip() == b"0",
        "native Apple silicon required",
    )
    os.environ["ZIG"] = str(Path(zig()).resolve(strict=True))
    run(ROOT / "pepola", "--version")
    with tempfile.TemporaryDirectory(prefix="pepola storage ") as directory:
        print(json.dumps({**provenance(), **verify(Path(directory))}, indent=2))


if __name__ == "__main__":
    main()
