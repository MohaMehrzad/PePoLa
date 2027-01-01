"""Stress module identity at the file limit and compare seeded binary32 cases across host targets."""

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import tempfile

from chips import HERE, INTEL, LAUNCHER, ROOT, TOOL, host_target, image, require, run, sha
from evidence import provenance
from incremental import change, session
from numeric_oracle import rounded
from values import call

SEED = 0x50504C22
SOURCE = HERE / "boundaries.pep"


def compile_entry(folder, source, entry, level):
    target = host_target()
    suffix = ".exe" if target == INTEL else ""
    binary = folder / f"{entry}-O{level}{suffix}"
    run(
        TOOL,
        "build",
        source,
        "--target",
        target,
        "--entry",
        entry,
        "--opt",
        str(level),
        "-o",
        binary,
    )
    image(binary, target)
    return binary


def module_source(index, value):
    return (
        f"module m{index}\nstruct state(x:u32)\n"
        f"fn helper()->state!{{}}=state({value})\n"
        f"fn take{index}()->u32!{{}}=field(helper(),x)\n"
        f"fn test_ok()->bool!{{}}=eq(take{index}(),{value})\n"
    )


def root_source(order):
    imports = "".join(f"use m{i}\n" for i in order)
    body = "0"
    for index in order:
        body = f"add({body},take{index}())"
    return f"module app\n{imports}fn main()->u32!{{}}={body}\n"


def modules(folder):
    # Keep a 32nd sibling on disk. Only the reachable files count.
    for i in range(32):
        (folder / f"m{i}.pep").write_text(
            module_source(i, i + 10), encoding="utf-8", newline="\n"
        )
    root = folder / "main.pep"
    root.write_text(root_source(range(31)), encoding="utf-8", newline="\n")

    def cold(verb, *args, status=0):
        return json.loads(run(TOOL, verb, folder, "--json", *args, expected=status))

    checked = cold("check", "--native")
    require(len(checked["modules"]) == 32 and checked["native"]["symbol"] == "main", checked)
    tests = cold("test")
    require(tests["ok"] and tests["complete"] and len(tests["tests"]) == 31, tests)
    require(
        {test["symbol"] for test in tests["tests"] if test["ok"]}
        == {f"m{i}::test_ok" for i in range(31)},
        "tests merged across modules",
    )
    first = cold("run")
    require(first["value"] == "775" and first["steps"] == 187, first)
    for i in range(31):
        name = f"m{i}::helper"
        reply = cold("run", "--entry", name)
        require(
            reply["symbol"] == name
            and reply["type"] == f"m{i}::state"
            and reply["value"] == f"state({i + 10})",
            reply,
        )
    ambiguous = cold("run", "--entry", "helper", status=2)
    require(ambiguous["code"] == "usage" and "ambiguous" in ambiguous["message"], ambiguous)
    for level in (0, 2):
        binary = compile_entry(folder, root, "main", level)
        require(call([binary, "--json"]) == (0, first), ("native sum", level))

    identities = set()
    with session(folder) as send:

        def compare(value):
            warm = send("run")
            require(warm.pop("exit") == 0, warm)
            reused = warm.pop("reused")
            require(warm == cold("run") and warm["value"] == str(value), warm)
            require(warm["source_id"] not in identities, "stale package identity")
            identities.add(warm["source_id"])
            return reused

        compare(775)
        for i in range(31):
            change(folder / f"m{i}.pep", module_source(i, i + 11))
            reuse = compare(776 + i)
            require(reuse["parsed"] == 31, (i, reuse))
        change(root, root_source(range(32)))
        rejected = send("run")
        require(
            rejected["exit"] == 4 and rejected["code"] == "L001" and rejected["stage"] == "imports",
            rejected,
        )
        change(root, root_source(range(30, -1, -1)))
        compare(806)
    return {
        "loaded": len(checked["modules"]),
        "distinct_tests": len(tests["tests"]),
        "qualified_helpers": 31,
        "native_levels": [0, 2],
        "initial_sum": int(first["value"]),
        "timestamp_preserving_edits": 31,
        "distinct_cold_and_warm_matches": len(identities),
        "over_limit": rejected["code"],
        "recovered_sum": 806,
    }


def from_bits(bits):
    return struct.unpack(">f", struct.pack(">I", bits))[0]


def decimal(number):
    # Nine digits recover the binary32 input. PePoLa exponents omit + and padding.
    mantissa, exponent = format(number, ".8e").split("e")
    return mantissa + "e" + str(int(exponent))


def fixtures():
    rng = random.Random(SEED)
    tiny, normal, high = map(from_bits, (1, 0x800000, 0x7F7FFFFF))
    edges = [-high, -1.0, -normal, -tiny, -0.0, 0.0, tiny, normal, 1.0, high]
    fractions = [
        0.0,
        1.0,
        0.5,
        tiny,
        from_bits(0x3F7FFFFF),
        from_bits(0x3EFFFFFF),
        from_bits(0x3F000001),
    ]

    def finite():
        return rng.choice((-1.0, 1.0)) * from_bits(rng.randrange(0x7F800000))

    for a in edges:
        for b in edges:
            for t in fractions:
                yield "blend", (a, b, t)
    for i in range(1348):
        a, b = finite(), finite()
        t = rounded(rng.random()) if i % 3 else rng.choice(fractions)
        yield "blend", (a, b, t)
    for i in range(1024):
        if i < 8:
            vector = tuple(rng.choice([-0.0, 0.0]) for _ in range(3))
        elif i % 2:
            vector = (finite(), finite(), finite())
        else:
            shift = rng.randrange(-149, 129)
            vector = tuple(rounded(math.ldexp(rng.uniform(-1.0, 1.0), shift)) for _ in range(3))
        yield "norm", vector
        yield "magnitude", vector


def check_number(entry, inputs, result):
    tiny = from_bits(1)
    if entry == "blend":
        a, b, t = inputs
        value = rounded(result)
        require(min(a, b) <= value <= max(a, b), (inputs, value))
        if t in (0.0, 1.0):
            require(value == (a if t == 0.0 else b), ("endpoint", inputs, value))
        reference = (1.0 - t) * a + t * b
        tolerance = max(2 * tiny, 4e-7 * max(abs(a), abs(b)))
        require(abs(value - reference) <= tolerance, ("interpolation", inputs, value))
    else:
        length = math.hypot(*inputs)
        if entry == "magnitude":
            require(abs(rounded(result) - length) <= max(tiny, 3e-7 * length), (inputs, result))
        elif length == 0:
            require(result == "none", ("zero vector", result))
        else:
            require(result.startswith("some(vec3(") and result.endswith("))"), result)
            direction = [rounded(v) for v in result[10:-2].split(",")]
            require(
                all(abs(x / length - y) < 3e-7 for x, y in zip(inputs, direction, strict=True)),
                ("direction", inputs, direction),
            )
            error = abs(math.hypot(*direction) - 1.0)
            require(error < 3e-7, ("unit length", inputs, direction))
            return error
    return 0.0


def numbers(folder):
    names = ("blend", "norm", "magnitude")
    binaries = {entry: compile_entry(folder, SOURCE, entry, 2) for entry in names}
    samples = list(fixtures())
    lines = []
    arguments = []
    for entry, values in samples:
        raw = list(map(decimal, values))
        require(all(rounded(s) == x for s, x in zip(raw, values, strict=True)), raw)
        args = raw if entry == "blend" else ["vec3(" + ",".join(raw) + ")"]
        arguments.append(args)
        lines.append("\t".join(["run", "--entry", entry, "--", *args]) + "\n")
    data = ("".join(lines) + "quit\n").encode("ascii")
    replies = run(TOOL, "session", SOURCE, data=data).splitlines()
    counts = Counter()
    endpoints = zeros = 0
    worst = 0.0
    results_hash = hashlib.sha256()
    for idx, ((entry, values), args, raw) in enumerate(
        zip(samples, arguments, replies, strict=True)
    ):
        ref = json.loads(raw)
        require(ref.pop("exit") == 0 and ref["ok"] and ref["symbol"] == entry, (args, ref))
        del ref["reused"]
        worst = max(worst, check_number(entry, values, ref["value"]))
        status, native = call([binaries[entry], "--json", "--", *args])
        require(status == 0 and ref == native, (entry, args, ref, native))
        results_hash.update(
            json.dumps([idx, entry, args, ref], sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
            + b"\n"
        )
        counts[entry] += 1
        if entry == "blend" and values[-1] in (0.0, 1.0):
            endpoints += 1
        if entry == "norm" and not any(values):
            zeros += 1
    require(counts == {"blend": 2048, "norm": 1024, "magnitude": 1024}, counts)
    require(endpoints >= 200 and zeros >= 8, "missing edge cases")
    return {
        "seed": SEED,
        "session_input_sha256": sha(data),
        "results_sha256": results_hash.hexdigest(),
        "optimized_matches": counts.total(),
        "entries": dict(counts),
        "endpoints": endpoints,
        "zero_vectors": zeros,
        "max_unit_length_error": worst,
    }


def main():
    run(LAUNCHER, "--version")
    with tempfile.TemporaryDirectory(prefix="PePoLa stress ") as tmp:
        folder = Path(tmp)
        report = {
            **provenance(),
            "target": host_target(),
            "modules": modules(folder),
            "numbers": numbers(folder),
        }
        print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
