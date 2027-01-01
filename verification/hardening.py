"""Reproduce Phase 4 regressions on macOS ARM64 or Linux (ARM64/x86-64) with an optional trusted 0.2.0 Mac control."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile

from chips import (
    ARM,
    INTEL,
    LINUX_ARM64,
    LINUX_TARGETS,
    ROOT,
    TOOL,
    host_target,
    image,
    linux_os_label,
    require,
    run,
    sha,
    zig,
)
from incremental import session
from package import VERSION
from values import Programs

BASELINE_SHA = "269220ee7dabba6475477586510fa8a8f916fd1d1085aaffb7f8e73fbeb194e5"
STEPS = 33289
ARGUMENT = "list(" + ",".join(["0"] * 256) + ")"


def scopes(groups):
    row = "list(" + ",".join(["updated(x,0,1)"] * 15) + ")"
    helper = "fn g(x:list(u32,256))->list(option(list(u32,256)),15)!{}=" + row
    body = [
        "seq(" + ",".join(f"own(a{k},g(x),unit)" for k in range(i * 64, i * 64 + 64)) + ")"
        for i in range(groups)
    ]
    return f"module m\n{helper}\nfn main(x:list(u32,256))->unit!{{}}=seq({','.join(body)})\n"


def rows():
    row = "list(" + ",".join(["1"] * 256) + ")"
    return "".join(f"fn row{i}()->list(u32,256)!{{}}={row}\n" for i in range(88))


def choices():
    return "module app\nfn main()->u32!{}=0\nfn test_goal()->bool!{}=eq(main(),42)\n" + rows()


def time_prefix(measure):
    if platform.system() == "Linux":
        return ["/usr/bin/time", "-v", "-o", measure]
    return ["/usr/bin/time", "-l", "-o", measure]


def rss(measure):
    text = measure.read_text(encoding="utf-8", errors="replace")
    if platform.system() == "Linux":
        # GNU time -v reports maximum resident set size in KiB; normalize to bytes.
        reading = re.findall(r"Maximum resident set size \(kbytes\):\s*(\d+)\s*$", text, re.M)
        require(len(reading) == 1, "missing GNU time maximum resident set size")
        return int(reading[0]) * 1024
    reading = re.findall(r"^\s*(\d+)\s+maximum resident set size\s*$", text, re.M)
    require(len(reading) == 1, "missing macOS maximum resident set size")
    return int(reading[0])


def sample(tool, arguments, expected, measure):
    result = subprocess.run(
        [*time_prefix(measure), tool, *arguments],
        env=dict(os.environ, LC_ALL="C"),
        capture_output=True,
        timeout=60,
    )
    require(
        result.returncode == expected and not result.stderr,
        (tool.name, result.returncode, result.stderr[:200]),
    )
    record = json.loads(result.stdout)
    require(
        record.pop("tool_version") == ("0.2.0" if tool != TOOL else VERSION), "unexpected build"
    )
    return record, rss(measure)


def rotating_imports(folder, tools, samples):
    path = folder / "main.pep"
    measure = folder / "time.txt"
    bodies = rows()
    sequence = list(range(18)) + [17, 0, 0]
    peaks = {v: [] for v, _ in tools}
    for i in range(18):
        (folder / f"data{i}.pep").write_text(
            f"module data{i}\nfn selected()->u32!{{}}={i}\n" + bodies
        )
    ids = {}
    for sample_number in range(samples):
        for version, tool in tools[:: 1 if sample_number % 2 == 0 else -1]:
            with session(path, tool, time_prefix(measure)) as send:
                for index, i in enumerate(sequence):
                    path.write_text(f"module main\nuse data{i}\nfn main()->u32!{{}}=selected()\n")
                    row = send("run")
                    require(row["exit"] == 0 and row["value"] == str(i) and row["steps"] == 2, row)
                    require(
                        row["tool_version"] == version
                        and ids.setdefault(i, row["source_id"]) == row["source_id"],
                        row,
                    )
                    if index and sequence[index - 1] == i:
                        require(
                            row["reused"]["parsed"] == 2 and row["reused"]["checked"] == 90, row
                        )
                    elif version == VERSION:
                        require(row["reused"]["parsed"] == 0, row)
            peaks[version].append(rss(measure))
    medians = {k: statistics.median(v) for k, v in peaks.items()}
    if len(tools) > 1:
        require(medians[VERSION] < medians["0.2.0"], "session memory regression")
    return {
        "rows_sha256": sha(bodies.encode()),
        "distinct_dependencies": len(ids),
        "results": sequence,
        "peak_rss_bytes": peaks,
        "median_bytes": medians,
    }


def measurements(folder, tools, samples):
    path = folder / "main.pep"
    report = {}
    candidates = ["42", *(f"add({n},{42 - n})" for n in range(1, 16))]
    flags = [v for candidate in candidates for v in ("--candidate", candidate)]
    for label, source, cmd, status in [
        ("owners", scopes(8), ["run", path, "--json", "--", ARGUMENT], 0),
        (
            "choices",
            choices(),
            ["choose", path, "--path", "[]", "--before", "0", "--json", *flags],
            1,
        ),
    ]:
        path.write_text(source)
        peaks = {version: [] for version, _ in tools}
        reference = None
        for index in range(samples):
            for version, tool in tools[:: 1 if index % 2 == 0 else -1]:
                record, peak = sample(tool, cmd, status, folder / "time.txt")
                if label == "owners":
                    require(
                        record["value"] == "unit" and record["steps"] == STEPS and record["ok"],
                        record,
                    )
                else:
                    require(
                        record["code"] == "V002" and record["verdicts"] == ["pass"] * 16, record
                    )
                if reference is None:
                    reference = record
                require(record == reference, "observable result changed")
                peaks[version].append(peak)
        medians = {k: statistics.median(v) for k, v in peaks.items()}
        if len(tools) > 1:
            require(medians[VERSION] < medians["0.2.0"], f"{label} memory regression")
        report[label] = {
            "source_sha256": sha(path.read_bytes()),
            "bytes": path.stat().st_size,
            "observed": reference,
            "peak_rss_bytes": peaks,
            "median_bytes": medians,
        }
    report["rotating_imports"] = rotating_imports(folder, tools, samples)
    return report


def scope_codegen(folder, tools):
    work = Programs(folder)
    file = folder / "scopes.pep"
    outcomes = {}
    for count in (2, 8):
        file.write_text(scopes(count))
        for version, tool in tools:
            p = subprocess.run([tool, "emit-c", file, "--json"], timeout=30, capture_output=True)
            reply = json.loads(p.stdout)
            require(not p.stderr and reply["tool_version"] == version, version)
            if version == "0.2.0" and count == 8:
                require(
                    p.returncode == 4 and reply["code"] == "L001" and reply["stage"] == "native",
                    version,
                )
                cells = "L001"
            else:
                require(p.returncode == 0, (version, count, reply.get("message")))
                cells = int(re.search(r"^#define PP_CELLS (\d+)$", reply["source"], re.M).group(1))
            outcomes.setdefault(version, {})[count * 64] = cells
    require(
        outcomes[VERSION][128] == outcomes[VERSION][512] and outcomes[VERSION][512] < 16384,
        outcomes,
    )
    program = work.build("scopes", scopes(8))
    for budget in (0, 1, 65, 4096, STEPS - 1, STEPS, STEPS + 1):
        work.compare(program, [ARGUMENT], "L001" if budget < STEPS else "unit", fuel=budget)
    return {"value_cells": outcomes, "comparisons": work.counts, "outcomes": work.codes}


def path_changes(folder, tools):
    entry = folder / "package"
    source = "module app\nfn main()->u32!{}=42\n"
    results = {}
    for version, tool in tools:
        rows = []
        with session(entry, tool) as send:

            def compare(case, op):
                cold = subprocess.run([tool, op, entry, "--json"], timeout=10, capture_output=True)
                ref = json.loads(cold.stdout)
                live = send(op)
                live.pop("reused")
                status = live.pop("exit")
                same = live == ref and status == cold.returncode
                require(same or version == "0.2.0", (case, op, live, ref))
                rows.append(
                    {
                        "case": case,
                        "equal": same,
                        "live": live.get("code", live.get("value", "ok")),
                        "cold": ref.get("code", ref.get("value", "ok")),
                    }
                )

            compare("missing", "check")
            entry.mkdir()
            main = entry / "main.pep"
            main.write_text(source)
            compare("directory created", "run")
            main.unlink()
            compare("entry removed", "check")
            entry.rmdir()
            entry.write_text(source.replace("42", "43"))
            compare("file created", "run")
            entry.unlink()
            entry.mkdir()
            main.write_text(source.replace("42", "44"))
            compare("directory restored", "run")
            compare("inspect restored", "inspect")
            main.unlink()
            entry.rmdir()
        if version == "0.2.0":
            require(any(not row["equal"] for row in rows), "baseline unexpectedly matched")
        results[version] = rows
    return results


def diagnostics(folder, tools):
    root = folder / "main.pep"
    leaf = folder / "leaf.pep"
    leaf.write_text(
        "module leaf\n"
        + "".join(f"fn leaf{i}()->u32!{{}}=leaf{i + 1}()\n" for i in range(128))
        + "fn leaf128()->u32!{}=1\n"
    )
    (folder / "vectors.pep").write_text(
        "module vectors\nuse geometry\nfn make()->vec3!{}=vec3(1.0,2.0,3.0)\n"
    )
    (folder / "tags.pep").write_text("module tags\nenum flag(on,off)\n")
    (folder / "bridge.pep").write_text(
        "module bridge\nuse tags\nfn make_flag()->flag!{}=flag(on)\n"
    )
    cases = [
        (
            "malformed length",
            "module m\nfn main(x:list(u32,))->unit!{}=unit\n",
            "check",
            1,
            "P001",
            "syntax",
        ),
        (
            "fractional length",
            "module m\nfn main(x:array(u8,1.0))->unit!{}=unit\n",
            "check",
            1,
            "P001",
            "syntax",
        ),
        (
            "capacity",
            "module m\nfn main(x:list(u32,257))->unit!{}=unit\n",
            "check",
            4,
            "L001",
            "syntax",
        ),
        (
            "field",
            "module app\nuse vectors\nfn main()->f32!{}=field(make(),x)\n",
            "check",
            1,
            "N001",
            "imports",
        ),
        (
            "match",
            "module app\nuse bridge\nfn main()->u32!{}=match(make_flag(),on,1,off,0)\n",
            "check",
            1,
            "N001",
            "imports",
        ),
        (
            "depth 64",
            "module m\nfn main()->list(u32,1)!{}=own(buf,list(1),"
            + "seq(unit," * 62
            + "freeze(buf)"
            + ")" * 63
            + "\n",
            "check",
            0,
            None,
            None,
        ),
        (
            "depth 65",
            "module m\nfn main()->list(u32,1)!{}=own(buf,list(1),"
            + "seq(unit," * 63
            + "freeze(buf)"
            + ")" * 64
            + "\n",
            "check",
            4,
            "L001",
            "syntax",
        ),
        (
            "imported depth",
            "module app\nuse leaf\nfn main()->u32!{}=leaf0()\n",
            "emit-c",
            4,
            "L001",
            "native",
        ),
    ]
    results = {}
    for label, source, op, status, code, stage in cases:
        root.write_text(source)
        rows = {}
        for version, tool in tools:
            p = subprocess.run([tool, op, root, "--json"], timeout=15, capture_output=True)
            reply = json.loads(p.stdout)
            row = {
                "exit": p.returncode,
                "code": reply.get("code"),
                "stage": reply.get("stage"),
                "file": Path(reply["file"]).name if "file" in reply else None,
                "line": reply.get("line"),
            }
            require(not p.stderr and reply["tool_version"] == version, (label, version))
            if version == VERSION:
                require(
                    (p.returncode, row["code"], row["stage"]) == (status, code, stage), (label, row)
                )
                if label == "imported depth":
                    require(
                        row["file"] == leaf.name
                        and row["line"] == 2
                        and reply["symbol"] == "leaf0",
                        row,
                    )
                    a, b = reply["source_span"]
                    require(leaf.read_bytes()[a:b] == b"leaf1()", row)
                if stage == "imports":
                    name = "geometry" if label == "field" else "tags"
                    root.write_text(source.replace("module app\n", f"module app\nuse {name}\n"))
                    require(json.loads(run(tool, "check", root, "--json"))["ok"], label)
                    root.write_text(source)
            rows[version] = row
        results[label] = rows
    return results


def publication(folder, tools, *, include_windows=False):
    # A compiler reporting success is insufficient. Feed it truncated copies of
    # real artifacts. No test here executes any damaged or foreign file.
    host = host_target()
    source = folder / "main.pep"
    source.write_text("module smoke\nfn main()->u32!{}=42\n")
    payload = folder / "sample"
    shim = folder / "cc"
    shim.write_text(
        '#!/bin/sh\nset -eu\nfor arg do dest=$arg; done\ncp "$SAMPLE" "$dest"\nchmod 755 "$dest"\n'
    )
    shim.chmod(0o700)
    (folder / "clang").symlink_to(shim)
    env = dict(
        os.environ,
        PATH=str(folder) + os.pathsep + os.environ["PATH"],
        ZIG=str(shim),
        SAMPLE=str(payload),
    )
    if host in LINUX_TARGETS:
        real_path = folder / host
        run(ROOT / "pepola", "build", source, "--target", host, "-o", real_path)
        image(real_path, host)
        require(json.loads(run(real_path, "--json"))["value"] == "42", "valid ELF64 executable")
        elf = real_path.read_bytes()
        # Produce genuine shared library and relocatable object to prove ELF64 validator rejects them.
        stub_c = folder / "stub.c"
        stub_c.write_text("int f(void){return 42;}\n")
        shared_so = folder / "libstub.so"
        reloc_o = folder / "stub.o"
        run("cc", "-std=c11", "-shared", "-fPIC", stub_c, "-o", shared_so)
        run("cc", "-std=c11", "-c", stub_c, "-o", reloc_o)
        other_machine = (62 if host == LINUX_ARM64 else 183).to_bytes(2, "little")
        wrong_arch = elf[:18] + other_machine + elf[20:]
        bad_entry = elf[:24] + (0xFFFFFFFFFFFF0000).to_bytes(8, "little") + elf[32:]
        e_phoff = int.from_bytes(elf[32:40], "little")
        e_phnum = int.from_bytes(elf[56:58], "little")
        load_end = 0
        for idx in range(e_phnum):
            ph = e_phoff + idx * 56
            if int.from_bytes(elf[ph : ph + 4], "little") == 1:
                off = int.from_bytes(elf[ph + 8 : ph + 16], "little")
                fsz = int.from_bytes(elf[ph + 32 : ph + 40], "little")
                load_end = max(load_end, off + fsz)
        require(load_end > 64, "missing ELF64 PT_LOAD extent")
        cases = [
            ("host text", "host", b"truncated output\n"),
            ("ELF header", host, elf[:32]),
            ("ELF truncated section table", host, elf[:-1]),
            ("ELF truncated segment", host, elf[: load_end - 1]),
            ("ELF entry outside segment", host, bad_entry),
            ("ELF shared library", host, shared_so.read_bytes()),
            ("ELF relocatable object", host, reloc_o.read_bytes()),
            ("ELF wrong architecture", host, wrong_arch),
            ("ELF empty output", host, b""),
        ]
    else:
        images = {}
        targets = (ARM, INTEL) if include_windows else (ARM,)
        for target in targets:
            path = folder / target
            run(ROOT / "pepola", "build", source, "--target", target, "-o", path)
            image(path, target)
            images[target] = path.read_bytes()
        require(json.loads(run(folder / ARM, "--json"))["value"] == "42", "valid executable")
        mac = images[ARM]
        pos = 32
        entry = None
        for _ in range(int.from_bytes(mac[16:20], "little")):
            if int.from_bytes(mac[pos : pos + 4], "little") == 0x80000028:
                entry = pos + 8
            pos += int.from_bytes(mac[pos + 4 : pos + 8], "little")
        require(entry is not None, "Mac entry")
        cases = [
            ("host text", "host", b"truncated output\n"),
            ("Mac header", ARM, mac[:64]),
            ("Mac truncated segment", ARM, mac[:-1]),
            ("Mac no entry", ARM, mac[:entry] + bytes(8) + mac[entry + 8 :]),
        ]
        if include_windows:
            pc = images[INTEL]
            pe = int.from_bytes(pc[60:64], "little")
            cases += [
                ("Windows header", INTEL, pc[: pe + 44]),
                ("Windows truncated section", INTEL, pc[:-1]),
                (
                    "Windows entry in headers",
                    INTEL,
                    pc[: pe + 40] + (1).to_bytes(4, "little") + pc[pe + 44 :],
                ),
                ("Mac wrong architecture", ARM, pc),
                ("Windows wrong architecture", INTEL, mac),
            ]
    observations = {}
    for label, target, data in cases:
        payload.write_bytes(data)
        verdicts = {}
        for candidate in (data, data[:3]):
            payload.write_bytes(candidate)
            try:
                image(payload, host if target == "host" else target)
            except ValueError:
                pass
            else:
                raise ValueError(f"image check accepted {label}")
        payload.write_bytes(data)
        verdicts["image_checker"] = {"rejected": True, "short_rejected": True}
        for version, tool in tools:
            output = folder / "attempt"
            p = subprocess.run(
                [tool, "build", source, "-o", output, "--target", target, "--json"],
                env=env,
                capture_output=True,
                timeout=10,
            )
            reply = json.loads(p.stdout)
            published = output.exists()
            require(not p.stderr and not list(folder.glob(".pepola-*")), label)
            if version == VERSION:
                expected_msg = (
                    "compiler produced no regular output" if not data else "expected a complete"
                )
                require(
                    p.returncode == 5
                    and reply.get("code") == "H001"
                    and not published
                    and expected_msg in reply.get("message", ""),
                    (label, reply),
                )
            else:
                require(published == ("wrong architecture" not in label), (label, reply))
            verdicts[version] = {"published": published, "exit": p.returncode}
            if published:
                require(output.read_bytes() == data, "expected fixture")
                output.unlink()
        observations[label] = verdicts
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--baseline", type=Path, help="verified Mac 0.2.0 kit executable for comparison"
    )
    parser.add_argument("--samples", type=int, default=7, choices=range(1, 32, 2))
    parser.add_argument(
        "--windows", action="store_true", help="also test Windows PE32+ image tampering (macOS)"
    )
    args = parser.parse_args()
    host = host_target()
    if host == ARM:
        require(
            platform.system() == "Darwin"
            and platform.machine() == "arm64"
            and run("sysctl", "-n", "sysctl.proc_translated").strip() == b"0",
            "native Apple silicon required",
        )
        if args.windows:
            require(Path(zig()).is_file(), "Zig is required for the Windows image checks")
        host_label = run("sysctl", "-n", "machdep.cpu.brand_string").decode().strip()
        measure_label = "macOS /usr/bin/time -l, one fresh process per result, alternating order"
    else:
        require(host in LINUX_TARGETS and not args.windows and not args.baseline, "Linux host")
        host_label = f"{linux_os_label()} ({platform.machine()})"
        measure_label = (
            "Linux GNU /usr/bin/time -v (KiB normalized to bytes), one fresh process per result"
        )
    version = run(ROOT / "pepola", "--version").decode().strip()
    require(version == f"pepola {VERSION} (K + modules)", version)
    tools = [(VERSION, TOOL)]
    if args.baseline:
        baseline = args.baseline.resolve(strict=True)
        require(sha(baseline.read_bytes()) == BASELINE_SHA, "expected original 0.2.0 Mac kit")
        tools.insert(0, ("0.2.0", baseline))
    for _, path in tools:
        image(path, host)
    with tempfile.TemporaryDirectory(prefix="pepola-round-") as t:
        folder = Path(t)
        report = {
            "tool_version": VERSION,
            "target": host,
            "host": host_label,
            "compiler_sha256": {v: sha(p.read_bytes()) for v, p in tools},
            "samples_per_case": args.samples,
            "measurement": measure_label,
            "memory": measurements(folder, tools, args.samples),
            "session": path_changes(folder, tools),
            "diagnostics": diagnostics(folder, tools),
            "native": scope_codegen(folder, tools),
            "publication": publication(folder, tools, include_windows=args.windows),
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
