"""Differential testing of the v0.2 module evaluator and emitted C across host targets."""

from collections import Counter
import hashlib
from pathlib import Path
import json
import math
import itertools
import os
import random
import subprocess
import tempfile

from chips import ARM, HERE, INTEL, LAUNCHER, LINUX_TARGETS, ROOT, TOOL, host_target, image, require, run
from evidence import provenance
from numeric_oracle import canonical, grid, magnitude as exact_length, rounded, vectors

MIN, MAX = -(2**31), 2**31 - 1
MODES = ("O0", "O2") if os.name == "nt" else ("O0", "O2", "asan_ubsan")
EXE_SUFFIX = ".exe" if os.name == "nt" else ""


def call(args, data=b""):
    result = subprocess.run(args, cwd=ROOT, input=data, capture_output=True, timeout=12)
    require(
        result.returncode in range(5) and not result.stderr and result.stdout.count(b"\n") == 1,
        (str(args[0]), result.returncode, result.stderr[:400], result.stdout[:160]),
    )
    return result.returncode, json.loads(result.stdout)


class Programs:
    def __init__(self, root, observe=None):
        self.root = root
        self.observe = observe
        self.counts = Counter()
        self.codes = Counter()
        self.binaries = 0
        self.entries = {}
        self.programs = Counter()
        self.leak_runs = []
        self._case_hash = hashlib.sha256()
        self.cases_hashed = 0

    def cases_sha256(self):
        return self._case_hash.hexdigest()

    def build(self, label, source, entry="main"):
        path = self.root / f"{label}.pep"
        path.write_text(source, encoding="utf-8", newline="\n")
        self.entries[path] = ["--entry", entry]
        generated = run(TOOL, "emit-c", path, *self.entries[path])
        (self.root / f"{label}.c").write_bytes(generated)
        target = host_target()
        for mode in MODES:
            dest = self.root / f"{label}-{mode}{EXE_SUFFIX}"
            if mode == "asan_ubsan":
                arch_flags = ["-arch", "arm64"] if target == ARM else []
                libs = ["-lm"] if target in LINUX_TARGETS else []
                run(
                    "clang",
                    "-std=c11",
                    *arch_flags,
                    "-O1",
                    "-g0",
                    "-fsanitize-undefined-strip-path-components=-1",
                    "-ffp-contract=off",
                    "-fno-sanitize-recover=all",
                    "-fsanitize=address,undefined",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-Wno-unused-function",
                    f"{label}.c",
                    *libs,
                    "-o",
                    dest.name,
                    cwd=self.root,
                )
            else:
                run(
                    TOOL,
                    "build",
                    path,
                    "--target",
                    target,
                    "--opt",
                    mode[-1],
                    "-o",
                    dest,
                    *self.entries[path],
                )
            image(dest, target)
            self.binaries += 1
        return path

    def compare(self, path, arguments, expected, *, stdin=None, fuel=None, all_budgets=False):
        options = ["--json"]
        if fuel is not None:
            options += ["--fuel", str(fuel)]
        if stdin is not None:
            options.append("--stdin")
        elif arguments:
            options += ["--", *arguments]
        data = stdin if stdin is not None else b""
        code, ref = call([TOOL, "run", path, *self.entries[path], *options], data)
        want = (
            2
            if expected == "input"
            else 4
            if expected == "L001"
            else 3
            if isinstance(expected, str) and expected.startswith("trap.")
            else 0
        )
        details = (path.name, arguments, expected, code, ref)
        require(code == want and ref.get("ok") is (want == 0), details)
        if isinstance(expected, float):
            require(ref["value"] == canonical(expected), details)
        elif callable(expected):
            require(expected(ref["value"]), details)
        elif want:
            require(ref.get("code") == expected, details)
        else:
            require(expected == ref["value"], details)
        self.programs[path.stem] += 1
        self.codes[ref.get("code", "success")] += 1
        for mode in MODES:
            binary = self.root / f"{path.stem}-{mode}{EXE_SUFFIX}"
            status, native = call([binary, *options], data)
            require(status == code, (path.name, mode, arguments, ref, native))
            if status == 0:
                require(ref == native, (path.name, mode, arguments, ref, native))
            elif status == 2:
                require(
                    {k: v for k, v in ref.items() if k != "file"} == native,
                    (path.name, mode, arguments, ref, native),
                )
            else:
                fields = (
                    "code",
                    "stage",
                    "symbol",
                    "path",
                    "source_span",
                    "span",
                    "steps",
                    "source_id",
                    "tool_version",
                )
                require(
                    all(ref.get(k) == native.get(k) for k in fields),
                    (path.name, mode, arguments, ref, native),
                )
            self.counts[mode] += 1
        logical_input = (
            stdin
            if stdin is not None
            else (("\n".join(arguments) + "\n").encode("utf-8") if arguments else b"")
        )
        if code == 0:
            norm_ref = ref
        elif code == 2:
            norm_ref = {k: v for k, v in ref.items() if k != "file"}
        else:
            norm_ref = {
                k: ref.get(k)
                for k in (
                    "code",
                    "stage",
                    "symbol",
                    "path",
                    "source_span",
                    "span",
                    "steps",
                    "source_id",
                    "tool_version",
                )
            }
        case_record = json.dumps(
            [
                self.cases_hashed,
                path.stem,
                self.entries[path],
                fuel,
                hashlib.sha256(logical_input).hexdigest(),
                code,
                norm_ref,
            ],
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        self._case_hash.update(case_record + b"\n")
        self.cases_hashed += 1
        if self.observe is not None:
            self.observe(path, self.entries[path], options, data, code, native)
        if all_budgets:
            for n in range(ref["steps"] + 2):
                self.compare(
                    path, arguments, "L001" if n < ref["steps"] else expected, stdin=stdin, fuel=n
                )
        return ref

    def leaks(self, path, stdin, expected_status=0):
        # Keep the complete local tool output private. Record only status and visibility limits.
        status, ref = call([TOOL, "run", path, "--json", "--stdin"], stdin)
        if host_target() == INTEL:
            binary = self.root / f"{path.stem}-O2{EXE_SUFFIX}"
            result = subprocess.run(
                [binary, "--json", "--stdin"],
                input=stdin,
                capture_output=True,
                timeout=40,
            )
            require(
                status == expected_status
                and result.returncode == expected_status
                and not result.stderr,
                (path.name, status, result.returncode, result.stderr[:300]),
            )
            row = json.loads(result.stdout)
            require(
                all(
                    ref.get(k) == row.get(k)
                    for k in ("source_id", "ok", "code", "stage", "value", "steps")
                ),
                "wrong program under Windows leak-parity run",
            )
            self.leak_runs.append(
                {
                    "program": path.stem,
                    "expected_program_exit": expected_status,
                    "tool": "windows-no-sanitizer",
                    "observed_leaks": None,
                    "restricted": True,
                }
            )
            return
        if host_target() in LINUX_TARGETS:
            binary = self.root / f"{path.stem}-asan_ubsan"
            result = subprocess.run(
                [binary, "--json", "--stdin"],
                input=stdin,
                capture_output=True,
                timeout=40,
            )
            require(
                status == expected_status
                and result.returncode == expected_status
                and not result.stderr,
                (path.name, status, result.returncode, result.stderr[:300]),
            )
            row = json.loads(result.stdout)
            require(
                all(
                    ref.get(k) == row.get(k)
                    for k in ("source_id", "ok", "code", "stage", "value", "steps")
                ),
                "wrong program under asan_ubsan leak check",
            )
            self.leak_runs.append(
                {
                    "program": path.stem,
                    "expected_program_exit": expected_status,
                    "tool": "clang-asan-ubsan",
                    "observed_leaks": 0,
                    "restricted": False,
                }
            )
            return
        binary = self.root / f"{path.stem}-O2"
        result = subprocess.run(
            ["leaks", "-quiet", "-atExit", "--", binary, "--json", "--stdin"],
            input=stdin,
            capture_output=True,
            timeout=40,
        )
        output = result.stderr + result.stdout
        require(
            status == expected_status and result.returncode == 0,
            (path.name, status, result.returncode),
        )
        rows = [json.loads(line) for line in output.splitlines() if line.startswith(b'{"v":')]
        require(
            len(rows) == 1
            and all(
                ref.get(k) == rows[0].get(k)
                for k in ("source_id", "ok", "code", "stage", "value", "steps")
            ),
            "wrong program under leaks",
        )
        require(b": 0 leaks for 0 total leaked bytes." in output, (path.name, output[-250:]))
        self.leak_runs.append(
            {
                "program": path.stem,
                "expected_program_exit": expected_status,
                "observed_leaks": 0,
                "restricted": b"not debuggable" in output,
            }
        )


def numeric(suite):
    def function(kind, ops):
        expr = ops[-1]
        for n in reversed(range(len(ops) - 1)):
            expr = f"if(eq(op,{n}),{ops[n]},{expr})"
        return f"module numbers\nfn main(op:u32,x:{kind},y:{kind})->{kind}!{{}}={expr}\n"

    basic = [f"{op}(x,y)" for op in ("add", "sub", "mul", "div")]
    integers = suite.build(
        "integers", function("i32", basic + ["rem(x,y)", "if(lt(x,y),i32(1),i32(0))"])
    )
    rng = random.Random(40017)
    limits = [MIN, MIN + 1, -65536, -1, 0, 1, 65536, MAX - 1, MAX]
    pairs = list(itertools.product(limits, repeat=2))
    pairs.extend((rng.randint(MIN, MAX), rng.randint(MIN, MAX)) for _ in range(16))
    for a, b in pairs:
        quotient = abs(a) // abs(b) * (-1 if (a < 0) != (b < 0) else 1) if b else 0
        for op, n in enumerate((a + b, a - b, a * b, quotient, a - b * quotient, int(a < b))):
            expected = f"i32({n})"
            if op in (3, 4) and b == 0:
                expected = "trap.divide_zero"
            elif not MIN <= n <= MAX or op == 4 and a == MIN and b == -1:
                expected = "trap.overflow"
            suite.compare(integers, [str(op), str(a), str(b)], expected)
    floats = suite.build("floats", function("f32", basic + ["sqrt(x)", "if(lt(x,y),1.0,0.0)"]))
    cases = list(grid())
    require(
        len(cases) == 294
        and canonical(rounded("-0.0")) == "0.0"
        and canonical(rounded("1.001953125")) == "1.00195312",
        "oracle controls",
    )
    for args, expected in cases:
        suite.compare(floats, args, expected)
    long_decimal = "1.000000059604644775390625000000001"
    suite.compare(floats, ["0", long_decimal, "0.0"], rounded(long_decimal))
    suite.compare(floats, ["0", "1.0e999", "0.0"], "input")
    suite.compare(floats, ["0", "1.0e+1", "0.0"], "input")


def structured(suite):
    text = suite.build(
        "utf8",
        """module utf8
struct info(name:text,bytes:u32,count:u32,scalar:option(u32))
fn main(a:text,b:text,i:u32)->info!{}=let(s,concat(a,b),info(s,len(s),chars(s),at(s,i)))
""",
    )
    for a, b in [
        ("", ""),
        ("é", "e\u0301"),
        ("a", "🌍世界"),
        ('\\"()', "\r\t\n"),
        ("世" * 85, ""),
        ("世" * 85, "x"),
    ]:

        def quote(s):
            return json.dumps(s, ensure_ascii=False)

        for i in (0, 1, len(a + b), 2**32 - 1):
            data = a + b
            size = len(data.encode())
            cp = f"some({ord(data[i])})" if i < len(data) else "none"
            expected = (
                f"info({quote(data)},{size},{len(data)},{cp})" if size <= 255 else "trap.capacity"
            )
            args = [quote(a), quote(b), str(i)]
            suite.compare(text, args, expected)
            suite.compare(text, [], expected, stdin=("\r\n".join(args) + "\r\n").encode())
    for bad in (
        b"",
        b"\r",
        b'"\xc0\x80"',
        b'"\xff"',
        b'"\xed\xa0\x80"',
        b'"\xf4\x90\x80\x80"',
        b'"\0"',
        b'"\\x"',
        b'"unterminated',
        b'"' + b"x" * 256 + b'"',
    ):
        suite.compare(text, [], "input", stdin=bad + b'\n""\n0\n')
    suite.compare(text, [], "input", stdin=b'"ok"\n"!"\n1\n\x1a')
    suite.compare(text, [], "input", stdin=b"")
    suite.compare(text, [], 'info("a",1,1,some(97))', stdin=b'"a"\n""\n0')
    suite.leaks(text, b'"ok"\n"!"\n1\n')
    suite.leaks(text, b'"\\x"\n""\n0\n', 2)
    suite.leaks(text, b'"' + b"a" * 255 + b'"\n"x"\n0\n', 3)

    nested = suite.build(
        "nested",
        """module values
enum color(red,redder,blue)
struct pair(key:color,part:result(list(i32,2),text))
fn main(x:pair)->pair!{}=x
""",
    )
    for x in [
        "pair(color(red),ok(list(i32(-1),i32(2))))",
        'pair(color(redder),err("a,b"))',
        'pair(color(blue),err("🌍"))',
    ]:
        suite.compare(nested, [x], x)
    for bad in [
        "pair(blue,err(1))",
        "pair(color(red),err())",
        "pair(color(red),ok(list(i32(-1))))",
        'pair(color(red),err("a"))extra',
    ]:
        suite.compare(nested, [bad], "input")
    huge = suite.build(
        "huge", "module large\nfn main(xs:list(list(i32,64),64))->list(list(i32,64),64)!{}=xs\n"
    )
    row = "list(" + ",".join(["i32(-2147483648)"] * 64) + ")"
    large = "list(" + ",".join([row] * 64) + ")"
    require(len(large) == 70021, "large case")
    suite.compare(huge, [], large, stdin=large.encode() + b"\n")
    suite.compare(huge, [], "input", stdin=large.encode() + b"\nextra\n")
    full = b" " * (16 * 1024 * 1024 - len(large)) + large.encode()
    suite.compare(huge, [], large, stdin=full + b"\r\n")
    suite.compare(huge, [], "input", stdin=b" " + full + b"\n")
    suite.leaks(huge, large.encode() + b"\n")


def control_flow(suite):
    control = suite.build(
        "control",
        """module loop
enum state(wait,play,die)
fn sum(a:u32,b:u32)->u32!{}=add(a,b)
fn main(active:state)->u32!{}=var(x,1,match(active,wait,x,play,fold(3,i,a,0,sum(a,sum(x,seq(set(x,add(x,1)),x)))),die,sum(div(1,0),sub(0,1))))
""",
    )
    for state, answer in [("wait", "1"), ("play", "15"), ("die", "trap.divide_zero")]:
        suite.compare(control, [f"state({state})"], answer, all_budgets=True)
    buf = suite.build(
        "owners",
        """module loans
fn main(i:u32)->list(u32,2)!{}=own(b,list(1,2),let(changed,edit(b,v,write(v,i,add(40,len(v)))),move(b,c,freeze(c))))
""",
    )
    for i, answer in [(0, "list(42,2)"), (1, "list(1,42)"), (2, "list(1,2)")]:
        suite.compare(buf, [str(i)], answer, all_budgets=True)
    tags = suite.build(
        "tags",
        """module tags
fn main()->bool!{}=fold(3,i,a,true,let(xs,list(0,1),if(lt(i,2),a,eq(updated(xs,i,2),none))))
""",
    )
    suite.compare(tags, [], "true", all_budgets=True)


def scoped_values(suite):
    # Values and steps are derived from the source, independently of code generation.
    controls = [
        (
            "index_side_effect",
            "fn main()->option(u32)!{}=own(buf,list(1),edit(buf,v,at(v,let(done,write(v,0,2),0))))",
            "some(1)",
            11,
        ),
        (
            "present_then_absent",
            "fn main()->list(u32,1)!{}=fold(2,i,a,list(0),opt(updated(a,i,7),a,v,v))",
            "list(7)",
            16,
        ),
        (
            "argument_snapshot",
            "fn pair(a:list(u32,1),b:list(u32,1))->list(list(u32,1),2)!{}=list(a,b)\n"
            "fn main()->list(list(u32,1),2)!{}=var(x,list(1),pair(x,seq(set(x,list(2)),x)))",
            "list(list(1),list(2))",
            13,
        ),
    ]
    for label, body, expected, steps in controls:
        src = suite.build(label, "module scopes\n" + body + "\n")
        ref = suite.compare(src, [], expected, all_budgets=True)
        require(ref["steps"] == steps, (label, ref))
    complex_case = suite.build("nested_scopes", (HERE / "scopes.pep").read_text(encoding="utf-8"))
    for n in (0, 1, 3, 7):
        for index in (0, 1, 2, 2**32 - 1):
            values = [1, 2]
            if n and index < 2:
                values[index] = 39 + n
            label = "edited" if n else "seed"
            expected = f'snapshot(list(1,2),list({values[0]},{values[1]}),"{label}")'
            ref = suite.compare(
                complex_case,
                [str(n), str(index)],
                expected,
                all_budgets=(n, index) in ((0, 0), (3, 1)),
            )
            require(ref["steps"] == (36 if n == 0 else 28 + 18 * n), (n, index, ref))


def boundaries(suite):
    source = (HERE / "boundaries.pep").read_text(encoding="utf-8")
    packet = suite.build("packet", source)
    for b, selected, i, n, f in [
        (255, 9, -1, 2**32 - 1, "-0.0"),
        (0, None, MIN, 2**24 + 1, "1.0"),
        (127, 255, MAX, 2**24 + 3, "1.0e-45"),
        (1, 0, -16777219, 0, "0.0"),
    ]:
        tag = "none" if selected is None else f"some (u8 ( {selected} ))"
        args = [f"u8 ( {b} )", "[2,3,4]", tag, "unit", f"i32 ( {i} )", str(n), f]
        bools = ",".join(str(t).lower() for t in (rounded(f) == 0, i == -1))
        floats = ",".join(canonical(rounded(x)) for x in (b, i, n))
        expected = (
            f"packet(u8({(b + 1) % 256}),[2,3,4],some(u8(3)),{selected or 0},"
            f"{(n + 1) % 2**32},{floats},{bools},unit)"
        )
        suite.compare(packet, args, expected)
        suite.compare(packet, [], expected, stdin=("\r\n".join(args) + "\r\n").encode())
    for index, bad in [
        (0, "256"),
        (0, "u8 5"),
        (1, "[1,2]"),
        (1, "[1,256,3]"),
        (2, "some(256)"),
        (3, "true"),
        (4, "i32(- 3)"),
    ]:
        changed = args.copy()
        changed[index] = bad
        suite.compare(packet, changed, "input")
    snapshot = suite.build("snapshot", source, "snapshot")
    suite.compare(snapshot, [], "some(10)", all_budgets=True)
    blend = suite.build("blend", source, "blend")
    for a, b in [
        ("-2.0e38", "2.0e38"),
        ("3.4028235e38", "-3.4028235e38"),
        ("1.0", "1.0e-8"),
        ("33554432.0", "1.0"),
        ("-1.0", "-1.0e-8"),
        ("1.0e-45", "3.4028235e38"),
        ("3.4028235e38", "3.4028235e38"),
    ]:
        for t in ["0.0", "1.0"]:
            suite.compare(blend, [a, b, t], rounded(a if t == "0.0" else b))
        if rounded(a) == -rounded(b):
            suite.compare(blend, [a, b, "0.5"], 0.0)
        for t in ["0.125", "0.25", "0.75", "0.99999994"]:
            x, y, ratio = map(rounded, (a, b, t))
            truth = (1 - ratio) * x + ratio * y

            def interpolated(text, lower=min(x, y), upper=max(x, y), goal=truth):
                v = rounded(text)
                return (
                    text == canonical(v)
                    and lower <= v <= upper
                    and abs(v - goal) <= max(2**-149, abs(goal) * 5e-7)
                )

            suite.compare(blend, [a, b, t], interpolated)
    suite.compare(blend, ["1.0", "3.0", "2.0"], 5.0)
    suite.compare(blend, ["0.0", "3.4028235e38", "2.0"], "trap.nonfinite")
    norm = suite.build("norm", source, "norm")
    length = suite.build("magnitude", source, "magnitude")
    suite.compare(norm, ["vec3(0.0,0.0,0.0)"], "none")
    suite.compare(length, ["vec3(0.0,0.0,0.0)"], 0.0)
    for x in [
        "1.0e-45",
        "1.0e-23",
        "2.7e-23",
        "4.5e-23",
        "1.0e-19",
        "41.0",
        "1.0e20",
        "3.4028235e38",
    ]:
        for sign in ["", "-"]:
            arg = f"vec3(0.0,{sign}{x},0.0)"
            suite.compare(norm, [arg], f"some(vec3(0.0,{sign}1.0,0.0))")
            suite.compare(length, [arg], rounded(x))
    worst = 0
    sample = list(vectors(64))
    require(len(sample) == 80, "incorrect vector sample size")
    for vector in [
        ("4.57e-23", "2.6e-23", "2.6e-23"),
        ("1.0e-45", "-1.0e-45", "1.0e-45"),
        ("3.4028235e38", "3.4028235e38", "0.0"),
        ("1.0e20", "-2.0e20", "2.0e20"),
        ("3.0", "4.0", "0.0"),
        ("1.0e-19", "2.0e-21", "-1.0e-19"),
        *sample,
    ]:
        arg = "vec3(" + ",".join(vector) + ")"
        values = list(map(rounded, vector))
        magnitude = math.hypot(*values)

        def unit(text, values=values, scale=magnitude):
            if not text.startswith("some(vec3(") or not text.endswith("))"):
                return False
            components = [rounded(v) for v in text[10:-2].split(",")]
            return len(components) == 3 and all(
                abs(x / scale - y) < 2e-7 for x, y in zip(values, components, strict=True)
            )

        result = suite.compare(norm, [arg], unit)
        actual = math.hypot(*(rounded(v) for v in result["value"][10:-2].split(",")))
        worst = max(worst, abs(actual - 1.0))
        require(abs(actual - 1.0) < 2e-7, (arg, actual))
        suite.compare(length, [arg], exact_length(vector))
    return {
        "multiaxis_max_unit_error": worst,
        "exact_length_cases": suite.programs["magnitude"],
        "axis_directions": 16,
        "float_grid": 294,
        "zero_spelling": canonical(rounded("-0.0")),
        "tie_spelling": canonical(rounded("1.001953125")),
    }


def exercise(suite):
    controls = boundaries(suite)
    structured(suite)
    control_flow(suite)
    scoped_values(suite)
    numeric(suite)
    return controls


def main():
    run(LAUNCHER, "--version")
    with tempfile.TemporaryDirectory(prefix="pepola-values-") as temp:
        suite = Programs(Path(temp))
        results = exercise(suite)
        print(
            json.dumps(
                {
                    **provenance(),
                    "numeric_checks": results,
                    "reference_cases": suite.programs,
                    "cases_hashed": suite.cases_hashed,
                    "cases_sha256": suite.cases_sha256(),
                    "executables": suite.binaries,
                    "native_comparisons": suite.counts,
                    "reference_verdicts": suite.codes,
                    "leak_checks": suite.leak_runs,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
