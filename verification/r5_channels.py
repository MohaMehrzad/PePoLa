"""Independent checks of seven transfer channels through the installed R5 host.

prepare() captures real reference streams before relocation. exercise() only
calls the installed adapter, never the seed. Commands use the R2 prepared
operation subset rather than a general source parser.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess

if __package__:
    from . import r2_reader as r2
else:
    import r2_reader as r2

SOURCE_MAX = 65535
PACKAGE_MAX = 262144
VALUE_MAX = 16 * 1024 * 1024
FIVE = b"A\0\xe2\x82\xac"
FIX = b"fn main()->u32!{}=add(1,2)"
ALLOC = b"module m\nfn main()->u32!{alloc}=fold(600,i,acc,0,res(buf_new(1),b,add(acc,1),e,acc))\n"
PREVIOUS = b"fn previous(n:u32)->option(u32)!{}=if(eq(n,0),none,some(sub(n,1)))\n"
DECODERS = {
    "parse_argv_channel": r2.decode_argv_report,
    "analyze_source": r2.decode_source_report,
    "check_package": r2.decode_package_report,
    "read_framed": r2.decode_framed_report,
    "read_transport": r2.decode_transport_report,
    "read_typed_line": r2.decode_typed_line_report,
    "read_session_stream": r2.decode_session_report,
    "validate_fixture_channel": r2.decode_fixture_report,
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def trace_order(stream):
    rows = [json.loads(line) for line in stream.splitlines()]
    if len(rows) != 2225 or rows[1024]["event"] != "truncated":
        raise ValueError("expected 1024 execution events, one marker and 1200 resource events")
    if any(row["event"] not in ("enter", "branch", "iteration") for row in rows[:1024]):
        raise ValueError("corrupted execution section")
    for index, row in enumerate(rows[1025:]):
        if (row["event"], row["id"], row["bytes"]) != (
            "buf_alloc" if index % 2 == 0 else "buf_free", index // 2 + 1, 1
        ):
            raise ValueError(f"out-of-order resource at {index}")
    r2.verify_resource_conservation(stream.decode("utf-8"))


def prepare(compiler: Path, work: Path) -> dict:
    """Capture golden transfer inputs. The caller already pinned this compiler."""
    compiler = Path(compiler).resolve(strict=True)
    pin = sha(compiler.read_bytes())
    records = []
    inputs = work / "channel-inputs"
    inputs.mkdir()

    def capture(label, source, args, exit_status):
        if sha(compiler.read_bytes()) != pin:
            raise ValueError("seed changed before reference capture")
        cmd = [str(compiler), *args]
        with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                stdout, stderr = child.communicate(source, timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
        if child.returncode != exit_status or sha(compiler.read_bytes()) != pin:
            raise ValueError(f"{label} reference failed")
        (inputs / (label + ".out")).write_bytes(stdout)
        (inputs / (label + ".err")).write_bytes(stderr)
        records.append(dict(label=label, argv=cmd, parent=os.getpid(), pid=child.pid,
                            cwd=str(work), stdin=sha(source), stdout=sha(stdout),
                            stderr=sha(stderr), exit=child.returncode))
        return stdout, stderr

    plain, errors = capture("fix", FIX, ["fix", "-"], 0)
    if (plain, errors) != (FIX, b""):
        raise ValueError("plain fix changed its bytes")
    reply, trace = capture("allocations", ALLOC, ["run", "-", "--trace", "--resource-trace", "--json"], 0)
    if json.loads(reply).get("value") != "600":
        raise ValueError("incorrect allocation result")
    trace_order(trace)
    for name, options in (
        ("trace", ["--trace"]),
        ("json", ["--trace", "--json"]),
        ("resources", ["--resource-trace"]),
    ):
        out, err = capture(name, PREVIOUS, ["run", "-", "--fuel", "7", *options, "--", "1"], 4)
        if name == "resources":
            if out or b"L001" not in err or err.lstrip().startswith(b"{"):
                raise ValueError("resource-only final error must be plain stderr")
        else:
            final = json.loads(out if name == "json" else err.splitlines()[-1])
            if (bool(out) != (name == "json") or not err
                    or final.get("code") != "L001" or final.get("path") != [2, 0, 1]):
                raise ValueError(f"{name} seven-step route mismatch")
    (inputs / "records.json").write_text(json.dumps(records), encoding="utf-8")
    return {"compiler_sha256": pin, "records": records}


def check_fields(label, actual, expected):
    for key, value in expected.items():
        if key not in actual or type(value) is not type(actual[key]) or value != actual[key]:
            raise ValueError(f"{label} {key}: expected {value!r}, got {actual.get(key)!r}")


def package(trim):
    main = (b"module main\nuse d1\nuse d2\nuse d3\nuse d4\n"
            b"fn main()->u32!{}=add(add(f1(),f2()),add(f3(),f4()))")
    base, remainder = divmod(PACKAGE_MAX - len(main), 4)
    deps = []
    for i in range(1, 5):
        size = base + (remainder - trim if i == 4 else 0)
        body = f"module d{i}\nfn f{i}()->u32!{{}}=1\n".encode("ascii")
        deps.append(body.ljust(size))
    return main, deps


def wire_cases():
    """R2 input records, distinct from the outer versioned R5 channel."""
    def packet(kind, start, data, request=7):
        size = len(data) if kind == 1 else start
        return struct.pack(">BIIII", kind, request, 42, start, size) + data

    head = packet(1, 0, FIVE[:3])
    tail = packet(1, 3, FIVE[3:])
    end = packet(2, 5, b"")
    yield "intact", head + tail + end, 0
    yield "missing", head + tail, 1
    yield "request", packet(1, 0, FIVE[:3], 8) + tail + end, 3
    yield "duplicate", head + head + tail + end, 5
    yield "reorder", tail + head + end, 6
    yield "excess", head + tail + end + b"x", 9


def exercise(trial) -> dict:
    """Check semantic reports and transfer bytes independently from process exit."""
    inputs = trial.work / "channel-inputs"
    evidence = {}

    def channel(label, entry, args, data, *, fixture=None, dependencies=(), **expected):
        label = "a6-" + label
        (trial.work / "input").write_bytes(data)
        if fixture is not None:
            (trial.work / "fixture").write_bytes(fixture)
        for i, dep in enumerate(dependencies, 1):
            (trial.work / f"dependency-{i}").write_bytes(dep)
        req = dict(command="channel", entry=entry, args=args, fixture=fixture is not None)
        if dependencies:
            req["dependencies"] = len(dependencies)
        result = trial.ask(label, **req)["channel"]
        check_fields(label, result, {"ok": True, "symbol": entry})
        observed = DECODERS[entry](r2.parse_pepola_value(result["value"]))
        check_fields(label, observed, expected)
        evidence[label] = dict(input=sha(data), dependencies=list(map(sha, dependencies)),
                               fixture=sha(fixture) if fixture is not None else None,
                               expected=repr(expected), steps=result["steps"])

    def echo(label, data):
        label = "a6-" + label
        (trial.work / "input").write_bytes(data)
        reply = trial.ask(label, command="echo")
        received = (trial.work / f"bytes-{reply['id']}").read_bytes()
        if data != received:
            raise ValueError(f"altered transport bytes at {label}")
        evidence[label] = dict(input=sha(data), bytes=len(data))

    # Arguments retain separators and empty fields, including literal flag text.
    args = [b"run", b"my file.pep", b"", b"--json", b"--", b"-3.45678", b"--json"]
    packed = b"\0".join(args) + b"\0"
    for index in (1, 2, 5, 6):
        channel(f"argv-{index}", "parse_argv_channel", [7, index, 0], packed,
                status="ok", arg_count=7, empty_args=1, dashdash_index=4, after_dashdash=2,
                selected_exists=True, selected_window=args[index],
                stream_digest=r2.independent_digest2(packed))
    channel("argv-encoding", "parse_argv_channel", [3, 0, 0], b"check\0bad\xffarg\0",
            status="bad_utf8")
    packed_long = b"a" * 65535 + b"\0\0--\0--json\0"
    channel("argv-paged", "parse_argv_channel", [4096, 3, 0], packed_long, status="ok",
            arg_count=4, empty_args=1, dashdash_index=2, after_dashdash=1,
            selected_window=b"--json", stream_digest=r2.independent_digest2(packed_long))

    # Split within a UTF-8 scalar, escape and CRLF. Keep original byte spans.
    source = b'module m\nfn main()->text!{}="a\xe2\x82\xac\\n"\r\n'
    for origin in ("local", "stdin"):
        channel("source-" + origin, "analyze_source",
                [5, f"origin_kind({origin})", 3, 1, 0, 6], source, status="ok",
                origin=origin, raw_len=len(source), raw_slice=b"module", line_breaks=2,
                eof_proven=True)
    for n in (SOURCE_MAX, SOURCE_MAX + 1):
        channel(f"source-{n}", "analyze_source", [5, "origin_kind(local)", 4096, 4096, 0, 2],
                b"fn main()->u32!{}=7".ljust(n), raw_len=SOURCE_MAX,
                status="ok" if n == SOURCE_MAX else "limit_exceeded", eof_proven=n == SOURCE_MAX)
    for trim in (0, 1):
        main, deps = package(trim)
        local = "origin_kind(local)"
        channel(f"package-{trim}", "check_package",
                [local, 4, "list(1,2,3,4,0,0,0)", "list(11,12,13,14,0,0,0)",
                 "list(" + ",".join([local] * 7) + ")", 8192],
                main, dependencies=deps, status="ok", raw_total=PACKAGE_MAX-trim,
                fmt_total=PACKAGE_MAX+1-trim, raw_ok=True, fmt_ok=bool(trim), unique_deps=4)
    for tag, wire, reason in wire_cases():
        result = dict(window=FIVE, chunks_accepted=2, byte_len=5) if not reason else {}
        channel("frame-" + tag, "read_framed", [7, 42, 512, 16, 7, 0], wire,
                status="bad_frame" if reason else "ok", err_reason=reason,
                eof_proven=not reason, **result)

    for tag, data, status in (
        ("lf", b"7\n", "ok"), ("final", b"7", "ok"), ("nul", b"7\0\n", "bad_control"),
        ("invalid", b"7\xff\n", "bad_utf8"), ("missing", b"", "bad_syntax"),
        ("extra", b"7\r\n8\n", "bad_syntax"),
    ):
        channel("value-" + tag, "read_typed_line", [VALUE_MAX, 1, 0], data,
                status=status, u32_parsed=7 if status == "ok" else None)
    channel("value-max", "read_typed_line", [VALUE_MAX, 65536, 0],
            b" " * (VALUE_MAX - 1) + b"7\r\n", status="ok", raw_bytes=VALUE_MAX+2,
            line_bytes=VALUE_MAX, u32_parsed=7, payload=b"7", saw_crlf=True)
    channel("value-over", "read_typed_line", [VALUE_MAX, 65536, 0],
            b" " * VALUE_MAX + b"7\r\n", status="limit_exceeded", err_offset=VALUE_MAX)

    def session(tag, data, exits, status="ok", **extra):
        channel("session-" + tag, "read_session_stream", [65535, 262144, 4096, 0],
                data, terminal_status=status, terminal_err=status != "ok",
                reply_exits=exits, reply_count=len(exits), **extra)
    session("flags", b"run\t--stdin\ncheck\t--trace\r\ncheck\nquit\n", [2, 2, 0],
            disallowed_flags=2, quit_seen=True)
    session("final", b"check", [0], quit_seen=False)
    session("max", b"a" * 65535 + b"\r\nquit\n", [2], quit_seen=True)
    session("overflow", b"a" * 65536 + b"\n", [], "limit_exceeded", terminal_offset=65535)
    session("cr", b"a" * 65535 + b"\rX\n", [], "limit_exceeded", terminal_offset=65535)
    session("terminal", b"check\n\xff\ncheck\n", [0], "bad_utf8", terminal_offset=6)
    session("recovered", b"check\nquit\n", [0], quit_seen=True)

    fixture = b"slot=0\nbytes_hex=4100E282AC\n"
    large = (fixture + b"#").ljust(65534, b"x") + b"\n"
    for tag, data, status in (
        ("max", large, "ok"), ("over", large + b"\n", "limit_exceeded"),
        ("slot", b"slot=8\n", "bad_semantics"), ("nul", b"slot=0\n#\0\n", "bad_control"),
    ):
        channel("fixture-" + tag, "validate_fixture_channel", [4096], data,
                status=status, semantic_ok=status == "ok")
    channel("fixture-precedence", "read_transport", [9, "origin_kind(local)", 64, 3, 2, 0, 0],
            b"wrong", fixture=fixture, status="ok", byte_len=5, window=FIVE, eof_proven=True)
    channel("fixture-denied", "read_transport", [9, "origin_kind(local)", 64, 3, 2, 0, 0],
            b"wrong", fixture=b"slot=0\nopen_error=open_denied\n", status="io_err",
            io_fail=("some", [("io_failure", [("io_error", ["open_denied"]), ("none", []), 0])]))

    # Transport real replies, execution traces, resource traces and final errors.
    echo("split-bytes", FIVE)
    echo("split-source", source)
    records = json.loads((inputs / "records.json").read_bytes())
    if [r["label"] for r in records] != ["fix", "allocations", "trace", "json", "resources"]:
        raise ValueError("missing or reordered reference captures")
    for row in records:
        for suffix, key in (("out", "stdout"), ("err", "stderr")):
            name = row["label"] + "." + suffix
            data = (inputs / name).read_bytes()
            if sha(data) != row[key]:
                raise ValueError("changed reference capture " + name)
            if name == "allocations.err":
                trace_order(data)
            echo(name, data)
    return evidence
