"""Extended native, CLI and JSON checks. Python standard library only."""

from evidence import provenance

import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import tomllib

from chips import zig
from frames import corpus

ROOT = Path(__file__).resolve().parent.parent
VERSION = tomllib.loads((ROOT / "Cargo.toml").read_text())["package"]["version"]
TOOL = (
    Path(sys.argv[1]).resolve()
    if len(sys.argv) > 1
    else ROOT / ("target/release/pepola.exe" if os.name == "nt" else "target/release/pepola")
)
MAX = 2**32 - 1
OPS = ["add", "sub", "mul", "div", "rem", "wrap_add", "lt", "eq"]
LOADED_DLLS = []


class Value(ct.Structure):
    _fields_ = [("tags", ct.c_uint64), ("data", ct.c_void_p), ("n", ct.c_uint32)]


class Result(ct.Structure):
    _fields_ = [
        ("value", Value),
        ("status", ct.c_uint32),
        ("steps", ct.c_uint32),
        ("site", ct.c_uint32),
    ]


def invoke(*args, src: bytes = b"", expected=0, **kw) -> subprocess.CompletedProcess:
    out = subprocess.run(args, input=src, stdout=subprocess.PIPE, timeout=90, **kw)
    assert out.returncode == expected, (args, out.returncode, out.stdout[-512:], out.stderr)
    return out


def compile_object(directory: Path, source: bytes, label: str, opt: int):
    generated = invoke(TOOL, "emit-c", "-", src=source).stdout
    assert b"stdio.h" not in generated and b"malloc(" not in generated
    if os.name == "nt":
        library = directory / f"{label}-{opt}.dll"
        invoke(
            zig(),
            "cc",
            "-target",
            "x86_64-windows-gnu",
            "-std=c11",
            f"-O{opt}",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-ffreestanding",
            "-fno-builtin",
            "-shared",
            "-Wl,--export-all-symbols",
            "-x",
            "c",
            "-",
            "-o",
            library,
            src=generated,
        )
    else:
        library = directory / f"{label}-{opt}.so"
        shared = "-dynamiclib" if sys.platform == "darwin" else "-shared"
        invoke(
            "cc",
            "-std=c11",
            f"-O{opt}",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-ffreestanding",
            "-fno-builtin",
            "-fPIC",
            shared,
            "-x",
            "c",
            "-",
            "-o",
            library,
            src=generated,
        )
    lib = ct.CDLL(str(library))
    if os.name == "nt":
        LOADED_DLLS.append(lib)
    call = lib.pepola_run
    call.argtypes = [ct.POINTER(Value), ct.c_uint32, ct.c_uint32, ct.POINTER(Result)]
    call.restype = ct.c_uint32
    return call


def unload_dlls():
    if os.name == "nt":
        kernel32 = ct.windll.kernel32
        kernel32.FreeLibrary.argtypes = [ct.c_void_p]
        kernel32.FreeLibrary.restype = ct.c_int
        while LOADED_DLLS:
            lib = LOADED_DLLS.pop()
            kernel32.FreeLibrary(ct.c_void_p(lib._handle))


def callee_site(directory: Path, opt: int) -> dict:
    """A trap's K site is a byte in the whole canonical source, including callees."""
    source = b"   fn main(n:u32)->u32!{}=  smaller(n)\n\nfn smaller(n:u32)->u32!{}=  sub(n,1)\n"
    call = compile_object(directory, source, "callee", opt)
    result = Result()
    assert call(ct.byref(Value(0, None, 0)), 1, 5, ct.byref(result)) == 2
    assert (result.status, result.site, result.steps) == (2, 60, 5)
    locations = []
    for name in ("main", "smaller"):
        info = invoke(TOOL, "inspect", "-", "--entry", name, "--json", src=source)
        for node in decode(info.stdout)["nodes"]:
            if node["span"][0] == result.site:
                locations.append((name, node["path"], node["span"], node["source_span"]))
    assert locations == [("smaller", [], [60, 68], [68, 76])]
    assert source[68:76] == b"sub(n,1)"
    return {
        "symbol": "smaller",
        "site": result.site,
        "source_span": [68, 76],
        "steps": result.steps,
    }


def verdict(op: str, x: int, y: int, mask: int) -> tuple[int, int]:
    if op in ("div", "rem") and y == 0:
        return 3, 0
    match op:
        case "add":
            n = x + y
        case "sub":
            n = x - y
        case "mul":
            n = x * y
        case "div":
            n = x // y
        case "rem":
            n = x % y
        case "wrap_add":
            n = (x + y) % (mask + 1)
        case "lt":
            n = int(x < y)
        case "eq":
            n = int(x == y)
        case _:
            raise ValueError(op)
    return (0, n) if 0 <= n <= mask else (2, 0)


def arithmetic(directory: Path, bits: int, opt: int) -> int:
    ty = f"u{bits}"
    one, zero = ("u8(1)", "u8(0)") if bits == 8 else ("1", "0")
    expr = f"if(eq(x,y),{one},{zero})"
    for i in reversed(range(7)):
        lhs = f"{OPS[i]}(x,y)"
        if i == 6:
            lhs = f"if({lhs},{one},{zero})"
        expr = f"if(eq(op,{i}),{lhs},{expr})"
    source = f"fn main(op:u32,x:{ty},y:{ty})->{ty}!{{}}={expr}\n".encode()
    call = compile_object(directory, source, ty, opt)
    args = (Value * 3)()
    result = Result()
    count = 0
    samples = [0, 1, 2, 3, 254, 255, 256, 65535, 65536, 65537, MAX // 2, MAX // 2 + 1, MAX - 1, MAX]
    rng = random.Random(193)
    words = [(x, y) for x in samples for y in samples]
    words.extend((rng.getrandbits(32), rng.getrandbits(32)) for _ in range(2048))
    for i, op in enumerate(OPS):
        args[0].n = i
        site = source.index(f"{op}(x,y)".encode())
        cost = 4 * min(i + 1, 7) + (3 if i < 6 else 5)
        pairs = ((x, y) for x in range(256) for y in range(256)) if bits == 8 else words
        for x, y in pairs:
            args[1].n, args[2].n = x, y
            status, n = verdict(op, x, y, 2**bits - 1)
            returned = call(args, 3, cost, ct.byref(result))
            got = (returned, result.status, result.value.n, result.steps, result.site)
            wanted = (status, status, n, cost, site if status else MAX)
            assert got == wanted, (bits, opt, op, x, y, wanted, got)
            assert not result.value.tags and not result.value.data
            count += 1
    return count


def frames(directory: Path, opt: int) -> dict:
    src = (ROOT / "examples/frame.pep").read_bytes()
    call = compile_object(directory, src, "frame", opt)
    buffer = (ct.c_uint8 * 34)()
    args = (Value * 2)(Value(0, ct.addressof(buffer), 34), Value())
    result = Result()
    cases = corpus()
    answers = bytearray()
    for row in cases:
        buffer[:] = row.data
        args[1].n = row.original_length
        for fuel, expected in [(row.steps, 0), (row.steps - 1, 4)]:
            assert call(args, 2, fuel, ct.byref(result)) == expected
            assert result.status == expected and result.steps == fuel
            assert not result.value.data and not result.value.tags
            if expected == 0:
                assert result.value.n == row.expected and result.site == MAX
                answers.append(result.value.n)
            else:
                # The unpaid leaf is known independently from the five
                # terminal values in the canonical example.
                site = (
                    53
                    if row.original_length < 2
                    else 67
                    if row.original_length > 34
                    else 248
                    if row.expected == 2
                    else 243
                    if row.expected == 1
                    else 241
                )
                assert result.value.n == 0 and result.site == site
                assert src[site : site + 1] == str(row.expected).encode()
    counts = [0, 0, 0]
    for _ in range(10000):
        for row in cases[:6]:
            buffer[:] = row.data
            args[1].n = row.original_length
            assert call(args, 2, MAX, ct.byref(result)) == 0
            assert result.steps == row.steps and result.value.n == row.expected
            counts[result.value.n] += 1
    assert counts == [20000, 10000, 30000]
    return {
        "rows": len(cases),
        "one_short": len(cases),
        "exact_unpaid_sites": [53, 67, 241, 243, 248],
        "repeat": counts,
        "sha256": hashlib.sha256(answers).hexdigest(),
    }


def unique(pairs):
    obj = dict(pairs)
    assert len(obj) == len(pairs)
    return obj


def decode(data: bytes) -> dict:
    assert data.count(b"\n") == 1 or b"\n" not in data
    obj = json.loads(data, object_pairs_hook=unique)
    assert obj["v"] == 1 and obj["tool_version"] == VERSION
    return obj


def hosted(directory: Path, opt: int) -> int:
    good = (ROOT / "examples/previous.pep").read_bytes()
    wrong = good.replace(b"eq(n,0)", b"eq(n,1)")
    depths = "option(" * 63 + "u32" + ")" * 63
    deepest = "some(" * 63 + "4294967295" + ")" * 63
    tagged = "result(option(array(u8,2)),result(u8,bool))"
    examples = [
        (wrong, [("0",), ("1",), ("8",), (str(MAX),), ("--fuel", "7", "0")]),
        (f"fn main(x:{depths})->{depths}!{{}}=x\n".encode(), [(deepest,), ("some(none)",)]),
        (
            f"fn main(x:{tagged})->{tagged}!{{}}=x\n".encode(),
            [
                ("ok(some([0,255]))",),
                (" ok( none ) ",),
                ("err(err(true))",),
                ("err(ok(14))",),
                ("err(ok(u8(255)))",),
                ("err(ok(u8( 0 )))",),
                ("ok(some([ 1, 2 ]))",),
                ("ok(some([0,256]))",),
                ("ok(some([255]))",),
                ("err(1)",),
                ("err(ok(01))",),
                (),
                ("err(ok(+1))",),
                ("ok(some([1,]))",),
                ("--fuel", "00", "ok(none)"),
                ("ok(none)", "1"),
            ],
        ),
        (
            b"fn main(v:unit,b:bool,data:array(u8,0))->unit!{}=if(b,v,unit)\n",
            [
                ("unit", "true", "[]"),
                ("unit", "false", "[ ]"),
                ("unit", "0", "[]"),
                ("()", "true", "[]"),
            ],
        ),
        (
            b"fn at_index(d:array(u8,1),i:u32)->option(u8)!{}=at(d,i)\r\n",
            [("[7]", "0"), ("[7]", "65536"), ("[7]", str(MAX)), ("[7]", "0", "--fuel", "2")],
        ),
        (
            b"fn main(n:u32)->u32!{}=fold(n,i,a,0,div(a,sub(1,i)))\n",
            [("0",), ("1",), ("2",), ("2", "--fuel", "12"), (str(MAX), "--fuel", "13")],
        ),
        (
            b"fn main()->u32!{}= let(x, sub( 0,1 ), div(1,0))\n",
            [(), ("--fuel", "0"), ("--fuel", "3"), ("--fuel", "4")],
        ),
        (
            (ROOT / "examples/ticks.pep").read_bytes(),
            [("5", "2", "8", "100"), ("5", "2", "8", "40"), ("2", str(MAX - 1), "20", str(MAX))],
        ),
        (
            (ROOT / "examples/transfer.pep").read_bytes(),
            [("100", "40", "30"), ("1", str(MAX), "2"), ("10", str(MAX), "2"), ("100", "40", "0")],
        ),
    ]
    count = 0
    for i, (src, cases) in enumerate(examples):
        suffix = ".exe" if os.name == "nt" else ""
        binary = directory / f"test program {opt} {i}{suffix}"
        build = decode(
            invoke(TOOL, "build", "-", "--json", "--opt", str(opt), "-o", binary, src=src).stdout
        )
        for args in cases:
            ref = subprocess.run(
                [TOOL, "run", "-", "--json", *args], input=src, capture_output=True, timeout=10
            )
            native = invoke(
                binary, "--json", *args, expected=ref.returncode, stderr=subprocess.PIPE
            )
            assert native.stderr == ref.stderr == b""
            a, b = decode(ref.stdout), decode(native.stdout)
            assert b["source_id"] == build["source_id"]
            if a.get("stage") == "cli":
                # A bad flag is rejected before the interpreter opens a file.
                assert "source_id" not in a and a["code"] == "usage"
            else:
                assert a["source_id"] == b["source_id"]
            assert a["ok"] == b["ok"]
            if a["ok"]:
                assert a == b, (a, b)
            else:
                for key in ("code", "stage", "symbol", "path", "span", "source_span", "steps"):
                    assert a.get(key) == b.get(key), (args, a, b)
            count += 1
    return count


def traces():
    src = b"fn main()->u32!{}=fold(2,i,a,0,div(a,sub(1,i)))"
    for fuel, code, status in [(0, "L001", 4), (12, "L001", 4), (13, "trap.divide_zero", 3)]:
        result = invoke(
            TOOL,
            "run",
            "-",
            "--trace",
            "--fuel",
            str(fuel),
            src=src,
            expected=status,
            stderr=subprocess.PIPE,
        )
        lines = [decode(row) for row in result.stderr.splitlines()]
        assert lines[-1]["code"] == code and lines[-1]["steps"] == fuel
        assert not result.stdout and len({e["source_id"] for e in lines}) == 1
        if fuel:
            assert [e["index"] for e in lines[:-1] if e["event"] == "iteration"] == [0, 1]
    if os.name == "posix":
        read, write = os.pipe()
        os.close(read)
        try:
            closed = invoke(
                TOOL, "run", "-", "--json", "--trace", src=src, expected=5, stderr=write
            )
        finally:
            os.close(write)
        data = decode(closed.stdout)
        assert data["code"] == "H001" and data["cause"]["code"] == "trap.divide_zero"


def main():
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled")
    if len(sys.argv) == 1:
        invoke(TOOL if os.name == "nt" else ROOT / "pepola", "--version")
    identity = provenance(TOOL)
    traces()
    with tempfile.TemporaryDirectory(prefix="pepola-host-") as temp:
        directory = Path(temp)
        results = {}
        try:
            for opt in (0, 2):
                results[opt] = {
                    "byte_cases": arithmetic(directory, 8, opt),
                    "word_cases": arithmetic(directory, 32, opt),
                    "frame": frames(directory, opt),
                    "callee": callee_site(directory, opt),
                    "hosted_comparisons": hosted(directory, opt),
                }
            assert results[0] == results[2]
        finally:
            unload_dlls()
    print(json.dumps({**identity, **results}, indent=2))


if __name__ == "__main__":
    main()
