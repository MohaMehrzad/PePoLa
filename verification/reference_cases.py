"""Stage 0 reference inputs and independent answers for the Phase 5 CLI.

Construct the entire inventory before launching a compiler. All input paths
are relative to one disposable directory per case. Structured expectations
specify required fields, exact list lengths and exact scalar types. The
runner also preserves both complete byte streams for repeat comparisons.
"""

import platform

if __package__:
    from .evidence import same, strict_json
else:
    from evidence import same, strict_json


VERSION = "0.2.3"
TARGETS = ("mac-arm64", "linux-arm64", "linux-x86_64", "windows-x86_64")
K = "fn main()->u32!{}=42\n"
MODULE = "module app\n"
NAMED = MODULE + K
PREVIOUS = "fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))\n"
TESTED = K + "fn test_answer()->bool!{}=eq(main(),42)\n"
BROKEN = TESTED.replace("=42", "=0")
FILE = MODULE + "fn main()->result(u32,io_failure)!{io}=using_file(0,f,ok(42))\n"
READ = (
    MODULE + "fn main(slot:u32)->result(u32,io_failure)!{alloc,io}="
    "using_file(slot,f,res(buf_new(1),b,res(edit(b,v,file_read(f,v,1)),n,"
    "ok(borrow(b,r,opt(buf_at(r,0),0,x,widen(x)))),e2,err(e2)),e1,err(e1)))\n"
)

# LANGUAGE.md, limits and typed input. The cell bound is in 32-bit words.
LIMITS = {
    "source_bytes": 65535,
    "depth": 64,
    "parameters": 64,
    "name_bytes": 64,
    "default_fuel": 1_000_000,
    "text_bytes": 255,
    "list_items": 256,
    "value_words": 4096,
    "module_type_depth": 32,
    "package_files": 32,
    "package_bytes": 256 * 1024,
    "input_line_bytes": 16 * 1024 * 1024,
    "native_call_depth": 128,
    "native_nodes": 4096,
    "module_native_cells": 4 * 1024 * 1024 // 4,
    "module_c_bytes": 8 * 1024 * 1024,
    "max_buf_bytes": 1024 * 1024,
}


def _label(source):
    """Raw label for K or one named file. Multi-file projects use separate checks."""
    data = source.encode()
    profile = "k"
    if source.startswith("module "):
        profile = "m"
        data = len(data).to_bytes(4, "little") + data
    value = 14695981039346656037
    for byte in data:
        value = ((value ^ byte) * 1099511628211) % (1 << 64)
    return f"{profile}-{len(data)}-{value:016x}"


def _case(name, command, src=None, *, status=0, files=None, stdin=b"", **expect):
    inputs = dict(files or {})
    if src is not None:
        inputs["main.pep"] = src.encode()
    args = command.split()
    if "raw" not in expect and "session" not in expect and "c_raw" not in expect:
        args.insert(1, "--json")
    return dict(id=name, args=args, files=inputs, stdin=stdin, exit=status, expect=expect)


def _error(name, command, source, status, code, stage, **kw):
    return _case(name, command, source, status=status, code=code, stage=stage, **kw)


def _commands():
    for flag in ["--version", "-V"]:
        yield _case("version-" + flag.lstrip("-").lower(), flag, raw=f"pepola {VERSION} (K + modules)\n")
    for name, flag in [("default", ""), ("long", "--help"), ("short", "-h"), ("word", "help")]:
        yield _case("help-" + name, flag, raw="help")
    yield _error("unknown-command", "unknown", None, 2, "usage", "cli")
    yield _case("doc-index", "doc", language="PePoLa", limits=LIMITS)
    yield _case("doc-rule", "doc if", raw=(
        "if(condition,yes,no)  →  T\nBoolean condition. Both arms have one type. Only one executes.\n"
    ))
    yield _case("doc-error", "doc T001", diagnostics=[dict(code="T001", exit=1)], forms=[], standard=[])
    yield _case("doc-embedded", "doc math", standard=[dict(name="math")], forms=[], diagnostics=[])
    yield _error("doc-unknown", "doc nonexistent", None, 2, "input", "doc")

    yield _case("check-k", "check main.pep", K, functions=1, modules=[], bytes=len(K))
    yield _case("check-stdin", "check -", stdin=K.encode(), source_id=_label(K), functions=1)
    yield _error("check-bad-encoding", "check -", None, 1, "P001", "syntax", stdin=b"\xff")
    yield _error("check-entry", "check main.pep --entry main", K, 2, "usage", "cli")
    yield _error("check-missing", "check missing.pep", None, 5, "H001", "io")
    root = "module app\nuse dep\nfn main()->u32!{}=answer()\n"
    dep = b"module dep\nfn answer()->u32!{}=42\n"
    project = {"project/main.pep": root.encode(), "project/dep.pep": dep}
    yield _case("check-directory", "check project", files=project, functions=2, modules=[
        dict(module="app", embedded=False, imports=["dep"]),
        dict(module="dep", embedded=False, imports=[]),
    ])
    yield _case("run-dependency", "run project --entry dep::answer", files=project, value="42", steps=1)
    yield _case("run-embedded", "run main.pep", MODULE + "use math\nfn main()->u32!{}=min_u32(3,8)\n",
                files={"math.pep": b"not a module"}, value="3", steps=8)

    yield _case("fmt-clean", "fmt main.pep --check", NAMED)
    yield _case("fmt-coercion", "fmt main.pep", K.rstrip(), source=K)
    yield _case("fmt-plain", "fmt main.pep", K.rstrip(), raw=K)
    yield _error("fmt-dirty", "fmt main.pep --check", K.rstrip(), 1, "FMT001", "format")
    damaged = "fn main()->u32!{}=add(1,2"
    fixed = damaged + ")"
    yield _case("fix-raw", "fix main.pep", damaged, raw=fixed)
    yield _case("fix-unchanged", "fix main.pep", K, changed=False, source=K)
    yield _case("fix-rechecked", "fix main.pep", damaged, changed=True, source=fixed,
                source_id=_label(damaged), edit=dict(checked=True, source_span=[25, 25],
                                                    replacement=")", result_id=_label(fixed)))
    yield _error("fix-no-edit", "fix main.pep", "fn main()->u32!{}=true\n", 1, "T001", "types")


def _order():
    for profile, prefix in [("k", ""), ("named", MODULE)]:
        first = prefix + "fn main()->u32!{}=add(1)\n"
        header = first + "fn later(x:missing)->u32!{}=0\n"
        if prefix:
            code, stage, span = "T001", "types", [45, 46]
        else:
            code, stage, span = "P001", "syntax", [36, 43]
        yield _error(profile + "-header-first", "check main.pep", header, 1, code, stage,
                     file="main.pep", source_span=span)
        start = len(first) + len("fn later(")
        yield _error(profile + "-name-first", "check main.pep", first + "fn later(add:u32)->u32!{}=0\n",
                     1, "N001", "names", symbol="later", source_span=[start, start + 3])
        span = [len(prefix) + 18, len(prefix) + 24]
        yield _error(profile + "-body-first", "check main.pep", first + "fn later(x:u32)->u32!{}=0\n",
                     1, "S001", "forms", symbol="main", path=[], span=span, source_span=span)
        cycle = prefix + "fn main()->u32!{}=true\nfn later()->u32!{}=later()\n"
        span = [len(cycle) - 8, len(cycle) - 1]
        yield _error(profile + "-cycle-first", "check main.pep", cycle, 1, "N001", "names",
                     symbol="later", path=[], span=span, source_span=span)

    body = "fn main()->u32!{}=add(1)\n"
    yield _error("import-first", "check main.pep", MODULE + "use absent\n" + body,
                 1, "M001", "imports", file="main.pep", source_span=[15, 21])
    yield _error("import-cycle", "check main.pep", MODULE + "use other\n" + body,
                 1, "M001", "imports", file="other.pep", source_span=[17, 20],
                 files={"other.pep": b"module other\nuse app\nfn f()->u32!{}=true\n"})
    yield _error("layout-first", "check main.pep", MODULE + "struct node(next:node)\n" + body,
                 1, "T001", "types", source_span=[23, 27])
    body = "fn other()->u32!{}=true\n"
    moved = "fn main(b:byte_buf)->byte_buf!{}=let(a,move_out(b),move_out(b))\n"
    yield _error("ownership-first", "check main.pep", MODULE + moved + body, 1, "R001", "ownership",
                 symbol="main", path=[2], moved_at=[50, 61], source_span=[62, 73], span=[62, 73])
    effect = "fn main()->unit!{}=let(b,buf_new(1),unit)\n"
    yield _error("effect-first", "check main.pep", MODULE + effect + body, 1, "E001", "effects",
                 symbol="main", path=[1], source_span=[36, 46], span=[36, 46])
    yield _error("type-first", "check main.pep", MODULE + body + effect, 1, "T001", "types",
                 symbol="other", path=[], source_span=[30, 34], span=[30, 34])
    for end in ("\r", "\n", "\r\n"):
        src = "module app" + end + 'fn main()->u32!{}=let(t,"🌍",missing)\n'
        start = src.encode().index(b"missing")
        yield _error("location-" + end.encode().hex(), "check main.pep", src, 1, "N001", "names",
                     line=2, column=32, source_span=[start, start + 7])


def _run():
    for n, answer, steps in [(42, "some(41)", 8), (0, "none", 5)]:
        yield _case(f"previous-{n}", f"run main.pep -- {n}", PREVIOUS, symbol="previous",
                    type="option(u32)", value=answer, steps=steps, source_id=_label(PREVIOUS))
    yield _case("run-plain", "run main.pep", K, raw="42\n")
    yield _case("run-negative", "run main.pep -- -7", MODULE + "fn main(n:i32)->i32!{}=n\n",
                value="i32(-7)", steps=1)
    yield _case("run-million", "run main.pep", "fn main()->u32!{}=fold(999997,i,a,0,a)\n",
                value="0", steps=1_000_000)
    yield _error("run-million-short", "run main.pep --fuel 999999", "fn main()->u32!{}=fold(999997,i,a,0,a)\n",
                 4, "L001", "eval", steps=999999, path=[4])
    yield _error("run-empty-budget", "run main.pep --fuel 0", K, 4, "L001", "eval", steps=0, path=[])
    yield _error("run-overflow", "run main.pep", "fn main()->u32!{}=sub(0,1)\n", 3, "trap.overflow", "eval", steps=3)
    div = "fn main()->u32!{}=    div(1,0)\n"
    yield _error("run-divide", "run main.pep --trace", div, 3, "trap.divide_zero", "eval",
                 steps=3, path=[], span=[18, 26], source_span=[22, 30],
                 events=[dict(event="enter", steps=i, path=path) for i, path in enumerate([[], [0], [1]], 1)])
    yield _error("run-fuel-first", "run main.pep --fuel 2", div, 4, "L001", "eval",
                 steps=2, path=[1], span=[24, 25], source_span=[28, 29])
    yield _error("run-wrong-stdin", "run main.pep --stdin", K, 2, "usage", "cli")
    value = MODULE + "fn main(n:u32)->u32!{}=n\n"
    yield _error("run-conflict", "run - --stdin", None, 2, "usage", "cli", stdin=value.encode())
    line = b"7".rjust(LIMITS["input_line_bytes"])
    for name, data in [("full", line + b"\r\n"), ("eof", b"7")]:
        yield _case("stdin-" + name, "run main.pep --stdin", value, stdin=data, value="7", steps=1)
    for name, data in [("over", b" " + line), ("extra", b"7\n8"), ("nul", b"7\0"), ("encoding", b"\xff")]:
        yield _error("stdin-" + name, "run main.pep --stdin", value, 2, "input", "arguments", stdin=data)


def _editing():
    test = dict(symbol="test_answer", ok=True, steps=4, failure=None)
    passed = dict(complete=True, failed=0, tests=[test], steps=4)
    yield _case("test-pass", "test main.pep", TESTED, **passed)
    failed = dict(test, ok=False, failure=dict(code="false"))
    yield _case("test-false", "test main.pep", BROKEN, status=1, failed=1, complete=True, steps=4, tests=[failed])
    yield _case("test-limited", "test main.pep --fuel 1", TESTED, status=4, complete=False, failed=0,
                code="L001", steps=1, interrupted="test_answer", unstarted=0, tests=[],
                failure=dict(code="L001", stage="eval", path=[0]))
    yield _error("test-none", "test main.pep", K, 2, "usage", "cli")
    yield _case("inspect-graph", "inspect main.pep", BROKEN, functions=[
        dict(symbol="main", unit=None, calls=[]), dict(symbol="test_answer", unit=None, calls=[0])
    ])
    yield _case("inspect-slot", "inspect main.pep --path []", BROKEN, before="0", type="u32",
                path=[], mode="check", span=[18, 19], source_span=[18, 19])
    yield _error("inspect-no-slot", "inspect main.pep --path [9]", K, 1, "V001", "slot")
    preview = "preview main.pep --path [] --before 0 --expr "
    yield _case("preview-replace", preview + "42 --base " + _label(BROKEN), BROKEN,
                submitted="42", base=_label(BROKEN), source=TESTED, source_id=_label(TESTED))
    yield _error("preview-stale", preview + "42 --base " + _label(TESTED), BROKEN, 1, "V001", "slot")
    yield _error("preview-invalid", preview + "true", BROKEN, 1, "T001", "types", submitted="true",
                 requested_symbol="main", requested_path=[], expected_type="u32", actual_type="bool")
    choose = "choose main.pep --path [] --before 0 --entry main --base " + _label(BROKEN)
    sixteen = choose + " --fuel 4" + "".join(f" --candidate {i}" for i in range(27, 43))
    yield _case("choose-sixteen", sixteen, BROKEN, choice=15, source=TESTED, result_id=_label(TESTED),
                expression="42", verdicts=["failed"] * 15 + ["pass"])
    yield _error("choose-seventeen", sixteen + " --candidate 43", BROKEN, 2, "usage", "cli")
    tie = choose + " --candidate 42 --candidate add(20,22)"
    yield _error("choose-tie", tie, BROKEN, 1, "V002", "choose", verdicts=["pass", "pass"])
    yield _error("choose-incomplete", tie + " --fuel 4", BROKEN, 4, "L001", "choose",
                 verdicts=["pass", "exhausted"])

    cold = dict(parsed=0, checked=0, tests=0, binary=False)
    warm = dict(parsed=1, checked=2, tests=0, binary=False)
    bad = dict(exit=2, ok=False, code="usage", stage="cli", reused=cold)
    first = dict(exit=0, ok=True, source_id=_label(TESTED), reused=cold, **passed)
    again = dict(first, reused=dict(warm, tests=1))
    last = dict(exit=0, ok=True, value="42", steps=1, reused=warm, source_id=_label(TESTED))
    yield _case("session-warm", "session main.pep", TESTED, stdin=b"test\r\ntest\nrun\t--stdin\nrun",
                session=[first, again, bad, last])
    yield _case("session-quit", "session main.pep", TESTED, stdin=b"quit\nrun\n", session=[])
    yield _case("session-encoding", "session main.pep", TESTED, status=2, stdin=b"test\n\xff\nrun\n",
                session=[first, bad])
    for n in (65535, 65536):
        yield _case(f"session-{n}", "session main.pep", TESTED, status=2 if n > 65535 else 0,
                    stdin=b"x" * n + b"\r\ntest\n", session=[bad] if n > 65535 else [bad, first])


def _limits():
    for extra in (0, 1):
        n = 64 + extra
        params = ",".join(f"p{i}:u32" for i in range(n))
        sources = [
            ("name", "syntax", f"fn {'a' * n}()->u32!{{}}=1\n"),
            ("parameters", "syntax", f"fn main({params})->u32!{{}}=1\n"),
            ("source", "syntax", K.ljust(65535 + extra)),
            ("depth", "forms", "fn main()->u32!{}=" + "add(0," * (n - 1) + "1" + ")" * (n - 1) + "\n"),
            ("words", "types", MODULE + f"fn main(x:array(u8,{4096 + extra}))->u32!{{}}=1\n"),
            ("items", "syntax", MODULE + f"fn main(x:list(u32,{256 + extra}))->u32!{{}}=1\n"),
            ("layout", "types", MODULE + "fn main(x:" + "option(" * (31 + extra)
             + "u32" + ")" * (31 + extra) + ")->u32!{}=1\n"),
        ]
        for name, stage, src in sources:
            if extra:
                yield _error(name + "-over", "check main.pep", src, 4, "L001", stage)
            else:
                yield _case(name + "-limit", "check main.pep", src, functions=1)
        src = MODULE + 'fn main()->text!{}="' + "x" * (255 + extra) + '"\n'
        if extra:
            yield _error("text-over", "check main.pep", src, 1, "T001", "types")
        else:
            yield _case("text-limit", "check main.pep", src, functions=1)

        modules = range(1, 32 + extra)
        imports = "".join(f"use m{i}\n" for i in modules)
        src = MODULE + imports + K
        files = {f"m{i}.pep": f"module m{i}\nfn f()->u32!{{}}=1\n".encode() for i in modules}
        if extra:
            yield _error("modules-over", "check main.pep", src, 4, "L001", "imports", files=files)
        else:
            yield _case("modules-limit", "check main.pep", src, files=files, functions=32)
    src = MODULE + "use aa\nuse bb\nuse cc\nuse dd\n" + K.rstrip()
    deps = {f"{d}.pep": f"module {d}\nfn f()->u32!{{}}=1\n".encode().ljust(65535)
            for d in ("aa", "bb", "cc", "dd")}
    deps["dd.pep"] = deps["dd.pep"][:262144 - 3 * 65535 - len(src)]
    yield _case("package-limit", "check main.pep", src, files=deps, functions=5)
    yield _error("package-over", "check main.pep", src + "\n", 4, "L001", "imports", files=deps)
    yield _error("package-format-growth", "fmt main.pep", src, 4, "L001", "format", files=deps)
    smaller = {**deps, "dd.pep": deps["dd.pep"][:-1]}
    yield _case("package-format-fits", "fmt main.pep", src, files=smaller, source=src + "\n")

    # Each inner seq contributes 1 + 64 nodes. The root adds the final node.
    block = "seq(" + ",".join(["unit"] * 64) + ")"
    nodes = MODULE + "fn main()->unit!{}=seq(" + ",".join([block] * 63)
    yield _case("nodes-limit", "check main.pep --native", nodes + ")\n", native=dict(symbol="main"))
    yield _error("nodes-over", "check main.pep --native", nodes + ",unit)\n", 4, "L001", "native")
    calls = "".join(f"fn f{i}()->u32!{{}}=f{i+1}()\n" for i in range(128))
    calls += "fn f128()->u32!{}=77\n"
    yield _case("calls-limit", "check main.pep --native --entry f1", calls, native=dict(symbol="f1"))
    yield _error("calls-over", "check main.pep --native --entry f0", calls, 4, "L001", "native")
    yield _case("calls-interpreted", "run main.pep --entry f0", calls, value="77", steps=129)

    # verification/storage.py uses 256 full pages, then adds one live word.
    page = "list(list(u32,256),16)"
    full = "module boundary\n" + f"fn main(x:{page},y:{page},z:{page})->{page}!{{}}=link1(x)\n"
    full += "".join(f"fn link{i}(x:{page})->{page}!{{}}=link{i+1}(x)\n" for i in range(1, 84))
    full += f"fn link84(x:{page})->{page}!{{}}=x\n"
    yield _case("cells-limit", "check main.pep --native", full, native=dict(symbol="main"))
    over = full.replace("main(", "main(extra:u32,")
    yield _error("cells-over", "check main.pep --native", over, 4, "L001", "native")


def _resources():
    alloc = MODULE + "fn main(n:u32)->u32!{alloc}=res(buf_new(n),b,borrow(b,v,buf_cap(v)),e,0)\n"
    limit = LIMITS["max_buf_bytes"]
    yield _case("allocation-limit", f"run main.pep --resource-trace {limit}", alloc,
                steps=5, value=str(limit), events=[
                    dict(event="buf_alloc", id=1, bytes=limit, live_bytes=limit, peak_bytes=limit),
                    dict(event="buf_free", id=1, bytes=limit, live_bytes=0, peak_bytes=limit),
                ])
    for name, cap, n in [("over", limit + 1, limit + 1), ("short", limit - 1, limit), ("zero", 0, 1)]:
        yield _case("allocation-" + name, f"run main.pep --max-bytes {cap} --resource-trace {n}", alloc,
                    value="0", steps=4, events=[dict(event="buf_alloc_fail", bytes=n, error="quota_exceeded")])

    for n in [64, 65]:
        source = MODULE + "fn main()->u32!{alloc}=b0()\n"
        for i in range(n):
            success = f"b{i+1}()" if i < n - 1 else "100"
            source += f"fn b{i}()->u32!{{alloc}}=res(buf_new(1),b,{success},e,{i})\n"
        yield _case(f"live-buffers-{n}", "run main.pep", source, steps=4 * n + 1,
                    value="100" if n == 64 else "64")
    many = MODULE + "fn main()->u32!{alloc}=fold(600,i,a,0,res(buf_new(1),b,add(a,1),e,0))\n"
    yield _case("trace-truncation", "run main.pep --trace --resource-trace", many, steps=3603,
                value="600", trace_pairs=600)
    open_event = dict(event="file_open", id=1, slot=0)
    yield _case("file-managed", "run main.pep --resource-trace --read-file 0=data --fuel 4", FILE,
                files={"data": b"x"}, value="ok(42)", steps=4,
                events=[open_event, dict(event="file_close", id=1)])
    abort = FILE.replace("ok(42)", "ok(div(1,0))")
    yield _error("file-abort", "run main.pep --resource-trace --read-file 0=data", abort,
                 3, "trap.divide_zero", "eval", steps=6, files={"data": b"x"}, aborted=True,
                 aborted_identities=[1], events=[open_event, dict(event="abort_halt", identities=[1]),
                                                dict(event="supervisor_reclaim", kind="file", id=1)])
    yield _error("file-slot-over", "run main.pep --read-file 8=data", FILE, 2, "usage", "cli")
    fx = b"slot=0\nbytes_hex=41\n"
    yield _case("file-uncertain", "run main.pep --resource-trace --io-fixture fx", FILE,
                files={"fx": fx + b"close_uncertain=1\n"}, steps=4,
                value="err(io_failure(io_error(close_uncertain),none,0))",
                events=[open_event, dict(event="file_close_uncertain", id=1),
                        dict(event="recovery_transfer", id=1, recovery_live=1)])
    slots = (
        MODULE + "fn failed()->result(u32,io_failure)!{io}=using_file(0,h,ok(1))\n"
        "fn main(k:u32)->result(u32,io_failure)!{io}=let(done,fold(k,i,a,0,res(failed(),n,n,e,0)),"
        "using_file(1,f,using_file(1,g,ok(7))))\n"
    )
    files = {"fx": fx + b"close_uncertain=1\nslot=1\nbytes_hex=02\n"}
    for n, result, steps in [(6, "ok(7)", 52), (7, "err(io_failure(io_error(quota_exceeded),none,0))", 57)]:
        yield _case(f"recoveries-{n}", f"run main.pep --io-fixture fx {n}", slots, files=files,
                    value=result, steps=steps)
    exact = (fx + b"#").ljust(65535, b"x")
    yield _case("fixture-first", "run main.pep --io-fixture fx --read-file 0=data 0", READ,
                files={"data": b"Z", "fx": exact}, steps=16, value="ok(65)")
    yield _case("real-file", "run main.pep --read-file 7=data 7", READ,
                files={"data": b"Z"}, steps=16, value="ok(90)")
    yield _error("fixture-over", "run main.pep --io-fixture fx 0", READ, 4, "L001", "io",
                 files={"fx": exact + b"x"})
    yield _error("fixture-missing", "run main.pep --io-fixture absent 0", READ, 5, "H001", "io")
    yield _error("argument-before-fixture", "run main.pep --io-fixture absent x", READ,
                 2, "input", "arguments")


def host_target():
    host = platform.system(), platform.machine().lower()
    targets = {
        ("Darwin", "arm64"): "mac-arm64",
        ("Linux", "aarch64"): "linux-arm64",
        ("Linux", "arm64"): "linux-arm64",
        ("Linux", "x86_64"): "linux-x86_64",
        ("Windows", "amd64"): "windows-x86_64",
        ("Windows", "x86_64"): "windows-x86_64",
    }
    if host not in targets:
        raise ValueError(f"unsupported reference host {host}")
    return targets[host]


def _native(host):
    for grammar, src in [("k", K), ("named", NAMED)]:
        yield _case("preflight-" + grammar, "check main.pep --native --entry main", src,
                    source_id=_label(src), native=dict(symbol="main"))
        yield _case("emit-" + grammar, "emit-c main.pep --entry main", src,
                    source_id=_label(src), c_profile=grammar)
        yield _case("emit-raw-" + grammar, "emit-c main.pep", src, c_raw=grammar)
    yield _error("emit-missing", "emit-c main.pep --entry absent", K, 2, "usage", "cli")
    yield _error("build-occupied", "build main.pep -o taken --target host", K, 5, "H001", "build",
                 files={"taken": b"preserve"})
    yield _error("build-opt", "build main.pep -o result --opt 1", K, 2, "usage", "cli")
    for target in ("cortex-m4", "rv32imac"):
        command = f"build main.pep -o result --target {target}"
        yield _error("unsupported-" + target, command, NAMED, 2, "usage", "cli")
        yield _error("io-" + target, command, FILE, 1, "E002", "target")
    artifact = "answer.exe" if host == "windows-x86_64" else "answer"
    row = _case("build-" + host, f"build main.pep --target {host} -o {artifact}", K,
                symbol="main", output=artifact, target=host)
    yield dict(row, artifact=artifact, run=["--json"], program_expect=dict(
        value="42", steps=1, ok=True, source_id=_label(K)))
    for opt in [0, 2]:
        for grammar, src, args, expect in [
            ("k", PREVIOUS, ["--json", "--", "42"], dict(value="some(41)", steps=8)),
            ("named", READ, ["--json", "--read-file", "0=data", "--", "0"], dict(value="ok(90)", steps=16)),
        ]:
            symbol = "previous" if grammar == "k" else "main"
            row = _case(f"build-{grammar}-{opt}", f"build main.pep --entry {symbol} --target host "
                        f"--opt {opt} -o {artifact}", src, symbol=symbol, target="host", output=artifact,
                        files={"data": b"Z"} if grammar == "named" else {})
            yield dict(row, artifact=artifact, run=args, program_expect=dict(
                expect, symbol=symbol, source_id=_label(src), ok=True))
    row = _case("native-fixture-first", f"build main.pep --target host -o {artifact}", READ,
                symbol="main", output=artifact, target="host")
    yield dict(row, artifact=artifact, run=["--json", "--io-fixture", "absent", "x"],
               program_expect=dict(ok=False, code="H001", stage="io"), program_exit=5)


def cases(target=None):
    """Return fresh fixtures, including expected failures, in stable order."""
    if target is None:
        target = host_target()
    if target not in TARGETS:
        raise ValueError(f"unsupported reference target {target}")
    return [*_run(), *_commands(), *_order(), *_editing(), *_limits(), *_resources(), *_native(target)]


def _match(got, expected, where):
    if isinstance(expected, dict):
        if not isinstance(got, dict) or not got.keys() >= expected.keys():
            raise ValueError(f"{where}: missing required fields {list(expected)}")
        for key, value in expected.items():
            _match(got[key], value, f"{where}.{key}")
    elif isinstance(expected, list):
        if not isinstance(got, list) or len(got) != len(expected):
            raise ValueError(f"{where}: expected exactly {len(expected)} rows")
        for i, (actual, wanted) in enumerate(zip(got, expected, strict=True)):
            _match(actual, wanted, f"{where}[{i}]")
    elif not same(got, expected):
        raise ValueError(f"{where}: expected {expected!r}, observed {got!r}")


def _records(data, where):
    if data and not data.endswith(b"\n"):
        raise ValueError(f"{where}: incomplete record")
    rows = []
    for line in data.split(b"\n")[:-1]:
        row = strict_json(line.decode("utf-8"))
        _match(row, dict(v=1, tool_version=VERSION), where)
        rows.append(row)
    return rows


def _single(data):
    rows = _records(data, "stdout")
    if len(rows) != 1:
        raise ValueError("expected one result")
    return rows[0]


def _translation_unit(source, grammar):
    if grammar == "k":
        parts = ("/* PePoLa K ", _label(K), "uint32_t pepola_run(", "return ctx.status;")
    else:
        parts = ("/* PePoLa module,", _label(NAMED), "#define PP_CELLS 1\n",
                 "#define PP_ENTRY fn0", "int main(", "return status;")
    if (not isinstance(source, str) or not source.startswith(parts[0])
            or not source.endswith("}\n") or not all(s in source for s in parts)):
        raise ValueError(f"wrong or incomplete {grammar} translation unit")


def _doc_index(reply):
    if not same(reply.get("limits"), LIMITS):
        raise ValueError("advertised limits differ from the Phase 5 inventory")
    profiles = {
        "core": (
            "fn true false unit u8 u32 bool array option result add sub mul div rem wrap_add "
            "lt eq widen let if some none opt ok err res len at fold"
        ),
        "module": (
            "module use struct field enum match i32 f32 sqrt hypot3 to_f32 text concat chars "
            "list updated var set seq own move borrow edit write freeze byte_buf file io_error "
            "io_failure move_out buf_new buf_len buf_cap buf_at buf_push buf_set using_file "
            "file_read cancelled"
        ),
    }
    exits = {
        1: "P001 S001 N001 M001 T001 E001 E002 R001 FMT001 V001 V002",
        2: "usage input",
        3: "trap.overflow trap.divide_zero trap.domain trap.nonfinite trap.capacity",
        4: "L001",
        5: "H001",
    }
    _match(reply, {
        "forms": [dict(profile=p, name=n) for p, names in profiles.items() for n in names.split()],
        "diagnostics": [dict(code=c, exit=x) for x, codes in exits.items() for c in codes.split()],
        "standard": [dict(name=k) for k in ("math", "geometry", "strings")],
    }, "doc")


def _trace(events, pairs):
    if len(events) != 1025 + pairs * 2:
        raise ValueError("missing or extra trace events")
    # Three setup entries then eight events per fold iteration. Truncation
    # occurs at the 128th branch, before its result expression.
    expected = ["enter"] * 3 + (["iteration"] + ["enter"] * 3 + ["branch"] + ["enter"] * 3) * 128
    if [event.get("event") for event in events[:1024]] != expected[:1024]:
        raise ValueError("wrong execution trace before truncation")
    _match(events[1024], dict(event="truncated"), "trace")
    for i in range(pairs):
        _match(events[1025 + i * 2], dict(event="buf_alloc", id=i + 1, bytes=1, live_bytes=1), "trace")
        _match(events[1026 + i * 2], dict(event="buf_free", id=i + 1, bytes=1, live_bytes=0), "trace")


def validate(case, stdout, stderr):
    """Verify independent observations, including negative cases and both streams."""
    expected = dict(case["expect"])
    events = _records(stderr, "stderr")
    if "trace_pairs" in expected:
        _trace(events, expected.pop("trace_pairs"))
    else:
        _match(events, expected.pop("events", []), "stderr")
    if "raw" in expected:
        text = expected["raw"]
        if text == "help":
            commands = "doc check fix fmt inspect preview choose run test build emit-c session".split()
            entries = [line.split()[1:2] for line in stdout.decode().splitlines()
                       if line.startswith("  pepola ")]
            if entries != [[cmd] for cmd in commands]:
                raise ValueError("missing help entry")
        elif stdout != text.encode():
            raise ValueError("incorrect plain output")
        return
    if "c_raw" in expected:
        _translation_unit(stdout.decode(), expected["c_raw"])
        return
    if "session" in expected:
        replies = _records(stdout, "session")
        _match(replies, expected["session"], "session")
        for reply in replies:
            if reply["exit"] == 2 and "source_id" in reply:
                raise ValueError("inherited session source after malformed request")
        return
    reply = _single(stdout)
    if "c_profile" in expected:
        _translation_unit(reply.get("source"), expected.pop("c_profile"))
    if case["id"] == "doc-index":
        _doc_index(reply)
    if events and any(event.get("source_id") != reply.get("source_id") for event in events):
        raise ValueError("trace source differs from the reported result")
    if (events or not case["exit"]) and "main.pep" in case["files"]:
        src = case["files"]["main.pep"].decode()
        if "\nuse " not in src:
            expected.setdefault("source_id", _label(src))
    _match(reply, dict(expected, ok=case["exit"] == 0), "stdout")
    if "native" in expected:
        size = reply["native"].get("c_bytes")
        if type(size) is not int or not 0 < size <= LIMITS["module_c_bytes"]:
            raise ValueError("invalid native C byte count")
    if case["exit"] and "value" in reply:
        raise ValueError("failed request reported a value")


def validate_program(case, exit_code, stdout, stderr):
    if stderr or not same(exit_code, case.get("program_exit", 0)):
        raise ValueError("unexpected native exit or error stream")
    _match(_single(stdout), case["program_expect"], "native")
