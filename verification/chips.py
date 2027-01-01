"""Build and test the same PePoLa programs on Apple silicon and an Intel Windows PC.

Default operation is entirely local. The optional --pc winpc verifies the saved
SSH host key and sends only a temporary test bundle, never the project checkout.
"""

import argparse
import base64
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import tempfile
import sys
import zipfile

from frames import corpus
from evidence import provenance, same, strict_json

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / ("target/release/pepola.exe" if os.name == "nt" else "target/release/pepola")
LAUNCHER = TOOL if os.name == "nt" else ROOT / "pepola"
HERE = ROOT / "verification"
ARM = "mac-arm64"
LINUX_ARM64 = "linux-arm64"
LINUX_X64 = "linux-x86_64"
LINUX_TARGETS = (LINUX_ARM64, LINUX_X64)
INTEL = "windows-x86_64"


def host_target():
    sys_name = platform.system()
    mach = platform.machine().lower()
    if sys_name == "Darwin" and mach == "arm64":
        return ARM
    if sys_name == "Linux" and mach in ("aarch64", "arm64"):
        return LINUX_ARM64
    if sys_name == "Linux" and mach in ("x86_64", "amd64"):
        return LINUX_X64
    if sys_name == "Windows" and mach in ("amd64", "x86_64"):
        return INTEL
    raise ValueError(f"unsupported host platform {sys_name} {mach}")
FRAME = "[" + ",".join(map(str, [2, 255, 2, 1] + [0] * 30)) + "]"
EXAMPLES = (
    "core",
    "frame",
    "previous",
    "ticks",
    "transfer",
    "scene/main",
    "scene/motion",
    "counter",
    "buffer",
    "message",
    "real",
)
CASES = [
    ("core", [], "42"),
    ("frame", [FRAME, "4"], "0"),
    ("frame", [FRAME, "4294967295"], "2"),
    ("previous", ["0"], "none"),
    ("previous", ["42"], "some(41)"),
    ("previous", ["4294967295"], "some(4294967294)"),
    ("ticks", ["5", "2", "8", "100"], "42"),
    ("ticks", ["2", "4294967294", "20", "4294967295"], "4294967295"),
    ("ticks", ["--fuel", "1", "2", "3", "4", "5"], "L001"),
    ("transfer", ["12", "10", "5"], "ok(7)"),
    ("transfer", ["1", "4294967295", "2"], "err(u8(2))"),
    ("transfer", ["5", "4294967295", "1"], "err(u8(3))"),
    ("scene/main", ["4", "0.5"], "vec3(5.0,2.0,1.0)"),
    ("scene/main", ["0", "1.0"], "vec3(1.0,2.0,3.0)"),
    ("scene/main", ["--fuel", "244", "4", "0.5"], "L001"),
    ("counter", ["i32(42)", "i32(-1)"], "i32(42)"),
    ("counter", ["i32(2147483647)", "i32(1)"], "trap.overflow"),
    ("buffer", ["1", "38"], "42"),
    ("buffer", ["3", "38"], "6"),
    ("message", ['"世界🌍"'], 'greeting("Hi, 世界🌍",14,7)'),
    ("message", [r'"A\"\\Ω"'], r'greeting("Hi, A\"\\Ω",9,8)'),
    ("real", ["1.001953125"], "1.00195312"),
    ("real", ["1.0e-45"], "1.40129846e-45"),
    ("real", ["1.000000059604644775390625000000001"], "1.00000012"),
    ("real", ["--", "-3.45678"], "-3.45677996"),
    ("scopes", ["0", "0"], 'snapshot(list(1,2),list(1,2),"seed")'),
    ("scopes", ["1", "0"], 'snapshot(list(1,2),list(40,2),"edited")'),
    ("scopes", ["3", "1"], 'snapshot(list(1,2),list(1,42),"edited")'),
    ("scopes", ["7", "2"], 'snapshot(list(1,2),list(1,2),"edited")'),
    ("scopes", ["--fuel", "81", "3", "1"], "L001"),
    ("scopes", ["--fuel", "82", "3", "1"], 'snapshot(list(1,2),list(1,42),"edited")'),
]


def case_source(name):
    return (HERE if name == "scopes" else ROOT / "examples") / (name + ".pep")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(*args, cwd=ROOT, data=b"", expected=0):
    try:
        p = subprocess.run(args, cwd=cwd, input=data, capture_output=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError):
        if args[0] in ("ssh", "sftp"):
            raise RuntimeError(
                "SSH transport interrupted. Check remote cleanup. No Intel result."
            ) from None
        raise
    if p.returncode != expected:
        # Keep SSH login details and local connection addresses out of the report.
        if args[0] in ("ssh", "sftp"):
            stage = (
                "before login"
                if b"kex_exchange_identification" in p.stderr
                else "during transfer or execution"
            )
            context = re.search(
                rb"PePoLa case [0-9]+ [a-zA-Z0-9_.-]+ expected [0-9]+ got [A-Za-z0-9-]+", p.stderr
            )
            reason = context.group().decode() if context else ""
            if b"Expected the same SFTP and SSH home" in p.stderr:
                reason = "This connection needs a shared SFTP and SSH home."
            if b"PSSecurityException" in p.stderr:
                reason = "Local PowerShell policy did not allow the verifier."
            raise RuntimeError(
                f"PC verification failed {stage} ({args[0]} exit {p.returncode}). {reason} No Intel result."
            )
        raise RuntimeError((args[0], p.returncode, p.stderr[:600], p.stdout[:240]))
    return p.stdout


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zig():
    path = os.environ.get("ZIG") or shutil.which("zig")
    return path or Path.home() / "Library/Caches/PePoLa/tools-0.1.0/ziglang/zig"


def image(path, target):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 8 * 1024 * 1024,
        "expected a regular executable of at most 8 MiB",
    )
    data = path.read_bytes()
    roots = [str(Path.home()), "/Users/", "/var/folders/", "/tmp/pepola-"]
    for root in roots:
        if len(root) > 1:
            require(
                root.encode() not in data and root.encode("utf-16-le") not in data,
                "native image contains a local build path",
            )
    if target == ARM:
        require(len(data) >= 32, "short Mach-O header")
        magic, cpu, _, kind, count, extent = struct.unpack_from("<6I", data)
        require((magic, cpu, kind) == (0xFEEDFACF, 0x0100000C, 2), "expected arm64 Mach-O")
        pos = 32
        end = pos + extent
        require(end <= len(data) and count * 8 <= extent, "invalid Mach-O commands")
        text = entry = None
        for _ in range(count):
            require(pos + 8 <= end, "short Mach-O command")
            cmd, size = struct.unpack_from("<II", data, pos)
            require(size >= 8 and size % 8 == 0 and pos + size <= end, "Mach-O command size")
            if cmd == 0x19:
                require(size >= 72, "short Mach-O segment")
                offset, nbytes = struct.unpack_from("<QQ", data, pos + 40)
                prot, nsects = struct.unpack_from("<II", data, pos + 60)
                require(
                    size == 72 + nsects * 80 and offset + nbytes <= len(data),
                    "Mach-O segment extent",
                )
                if data[pos + 8 : pos + 15] == b"__TEXT\0" and prot & 4:
                    require(text is None and offset == 0, "Mach-O text position")
                    text = nbytes
            elif cmd == 0x80000028:
                require(size == 24 and entry is None, "Mach-O main command")
                entry = struct.unpack_from("<Q", data, pos + 8)[0]
            pos += size
        require(
            pos == end and entry is not None and text is not None and end <= entry < text,
            "missing executable Mach-O entry",
        )
    elif target == INTEL:
        require(len(data) >= 64 and data[:2] == b"MZ", "short or invalid DOS header")
        pe = struct.unpack_from("<I", data, 60)[0]
        require(pe >= 64 and pe + 136 <= len(data), "invalid PE header offset")
        sig, cpu, count = struct.unpack_from("<4sHH", data, pe)
        optional, flags, magic = struct.unpack_from("<HHH", data, pe + 20)
        require(
            sig == b"PE\0\0"
            and cpu == 0x8664
            and 1 <= count <= 96
            and flags & 0x2002 == 2
            and magic == 0x20B,
            "expected x86-64 PE32+ executable",
        )
        entry = struct.unpack_from("<I", data, pe + 40)[0]
        size, headers = struct.unpack_from("<II", data, pe + 80)
        directories = struct.unpack_from("<I", data, pe + 132)[0]
        sections = pe + 24 + optional
        require(
            optional >= 112 + directories * 8
            and sections + 40 * count <= headers <= len(data)
            and headers <= entry < size,
            "invalid PE header or entry extent",
        )
        found = False
        for pos in range(sections, sections + 40 * count, 40):
            virtual, addr, nbytes, offset = struct.unpack_from("<4I", data, pos + 8)
            traits = struct.unpack_from("<I", data, pos + 36)[0]
            require(
                nbytes == 0 or (headers <= offset and offset + nbytes <= len(data)),
                "PE section extent",
            )
            if traits & 0x20000000 and addr <= entry < addr + min(virtual, nbytes):
                found = True
        require(found, "missing executable PE entry")
    elif target in LINUX_TARGETS:
        expected_machine = 183 if target == LINUX_ARM64 else 62
        require(len(data) >= 64, "short ELF64 header")
        require(
            data[:4] == b"\x7fELF"
            and data[4] == 2
            and data[5] == 1
            and data[6] == 1
            and data[7] in (0, 3)
            and data[8] == 0
            and data[9:16] == b"\x00" * 7,
            "expected ELF64 little-endian binary",
        )
        e_type, e_machine, e_version, e_entry, e_phoff, e_shoff = struct.unpack_from(
            "<HHIQQQ", data, 16
        )
        e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from(
            "<HHHHH", data, 52
        )
        require(
            e_type in (2, 3)
            and e_machine == expected_machine
            and e_version == 1
            and e_entry != 0
            and e_ehsize == 64
            and e_phentsize == 56
            and 1 <= e_phnum <= 1024
            and e_phoff >= 64
            and e_phoff + e_phnum * 56 <= len(data)
            and (
                e_shnum == 0
                or (e_shentsize == 64 and e_shoff >= 64 and e_shoff + e_shnum * 64 <= len(data))
            ),
            f"invalid ELF64 header for {target}",
        )
        has_load = False
        executable_entry = False
        has_interp = False
        has_dynamic = False
        is_pie = False
        for i in range(e_phnum):
            pos = e_phoff + i * 56
            p_type, p_flags, p_offset, p_vaddr, _, p_filesz, p_memsz = struct.unpack_from(
                "<IIQQQQQ", data, pos
            )
            if p_type == 1:
                require(
                    p_filesz <= p_memsz and p_offset + p_filesz <= len(data),
                    "ELF64 PT_LOAD extent",
                )
                has_load = True
                if (
                    p_flags & 1
                    and p_filesz > 0
                    and p_vaddr <= e_entry < p_vaddr + p_filesz
                    and not (p_offset == 0 and p_vaddr == 0 and e_entry < 64)
                ):
                    executable_entry = True
            elif p_type == 3:
                require(
                    not has_interp
                    and 3 <= p_filesz <= 4096
                    and p_filesz <= p_memsz
                    and p_offset + p_filesz <= len(data),
                    "ELF64 PT_INTERP extent",
                )
                interp = data[p_offset : p_offset + p_filesz]
                require(
                    interp.startswith(b"/") and interp.endswith(b"\x00") and b"\x00" not in interp[:-1],
                    "invalid ELF64 PT_INTERP",
                )
                has_interp = True
            elif p_type == 2:
                require(
                    not has_dynamic
                    and p_filesz <= p_memsz
                    and p_offset + p_filesz <= len(data)
                    and p_filesz % 16 == 0,
                    "ELF64 PT_DYNAMIC extent",
                )
                has_dynamic = True
                if e_type == 3:
                    for j in range(min(p_filesz // 16, 4096)):
                        d_tag, d_val = struct.unpack_from("<QQ", data, p_offset + j * 16)
                        if d_tag == 0:
                            break
                        if d_tag == 0x6FFFFFFB and d_val & 0x08000000:
                            is_pie = True
        require(
            has_load and executable_entry and (e_type == 2 or has_interp or is_pie),
            f"expected a complete {target} ELF64 executable",
        )
    else:
        raise ValueError("unknown image target")


def make_suite(directory, target, windows_compiler=None, *, hosted=False):
    if target == INTEL and windows_compiler is None and host_target() == INTEL:
        windows_compiler = TOOL
    require(
        target != INTEL or windows_compiler is not None,
        "a complete Intel suite needs --windows-compiler",
    )
    suffix = ".exe" if target == INTEL else ""
    files, cases, expected = {}, [], []
    frames = b"".join(
        struct.pack("<IIB34s", f.original_length, f.steps, f.expected, f.data) for f in corpus()
    )
    (directory / "frames.bin").write_bytes(frames)
    files["frames.bin"] = sha(frames)
    frame = directory / "frame.c"
    frame.write_bytes(run(TOOL, "emit-c", "examples/frame.pep"))
    for opt in ("0", "2"):
        driver = directory / ("decoder" + opt + suffix)
        cc = (
            [
                zig(),
                "cc",
                "-target",
                "x86_64-windows-gnu",
                "-s",
                "-g0",
                "-fsanitize-undefined-strip-path-components=-1",
                *(["-DPP_HOSTED_WINDOWS"] if hosted else []),
            ]
            if target == INTEL
            else ["clang", "-arch", "arm64"]
            if target == ARM
            else ["cc"]
        )
        run(
            *cc,
            "-std=c11",
            "-O" + opt,
            "-ffp-contract=off",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            "native",
            frame,
            HERE / "chip_driver.c",
            "-o",
            driver,
            *(["-lpsapi"] if target == INTEL else []),
        )
        image(driver, target)
        files[driver.name] = sha(driver.read_bytes())
        cases.append({"binary": driver.name, "arguments": [], "exit": 0})
        expected.append(None)
        for example, arguments, answer in CASES:
            src = case_source(example)
            binary = directory / (example.replace("/", "_") + opt + suffix)
            if binary.name not in files:
                run(LAUNCHER, "build", src, "-o", binary, "--opt", opt, "--target", target)
                image(binary, target)
                files[binary.name] = sha(binary.read_bytes())
            code = 4 if answer == "L001" else 3 if answer.startswith("trap.") else 0
            reference = json.loads(run(TOOL, "run", src, "--json", *arguments, expected=code))
            require(reference.get("code" if code else "value") == answer, f"oracle {example}")
            if code:
                for key in ("message", "file", "line", "column"):
                    reference.pop(key, None)
            case = {"binary": binary.name, "arguments": ["--json", *arguments], "exit": code}
            if example == "message":
                # Exercise Unicode argv and redirected UTF-8 independently.
                cases.append(case.copy())
                expected.append(reference)
                case["arguments"] = ["--json", "--stdin"]
                case["input"] = base64.b64encode((arguments[0] + "\n").encode()).decode()
            cases.append(case)
            expected.append(reference)
        # The Windows CRT must not silently accept extra input after Ctrl-Z.
        for data in (b'"ok"\n\x1a', b'"bad\\x"\n', b"\n", b'"\xff"\n'):
            failure = json.loads(
                run(TOOL, "run", "examples/message.pep", "--json", "--stdin", data=data, expected=2)
            )
            require(failure["code"] == "input", failure)
            failure.pop("file")
            cases.append(
                {
                    "binary": "message" + opt + suffix,
                    "arguments": ["--json", "--stdin"],
                    "input": base64.b64encode(data).decode(),
                    "exit": 2,
                }
            )
            expected.append(failure)
    compiler = TOOL if target != INTEL else windows_compiler
    image(compiler, target)
    program = "pepola" + suffix
    shutil.copy2(compiler, directory / program)
    files[program] = sha(compiler.read_bytes())
    for src in (*EXAMPLES, "scopes"):
        name = Path(src).name + ".pep"
        data = case_source(src).read_bytes()
        (directory / name).write_bytes(data)
        files[name] = sha(data)
    invocations = [
        ["check", "main.pep"],
        ["run", "main.pep", "4", "0.5"],
        ["run", "message.pep", '"世界🌍"'],
        ["run", "buffer.pep", "1", "38"],
        ["run", "core.pep"],
        ["run", "frame.pep", FRAME, "4"],
        ["run", "previous.pep", "42"],
        ["doc", "borrow"],
        ["doc", "R001"],
        ["test", "scopes.pep"],
        ["run", "scopes.pep", "3", "1"],
        ["inspect", "scopes.pep", "--path", "[]"],
    ]
    invocations += [
        ["test", name + ".pep"]
        for name in ("main", "message", "buffer", "counter", "core", "real", "ticks", "transfer")
    ]
    for invocation in invocations:
        args = [*invocation, "--json"]
        reference = json.loads(run(TOOL, *args, cwd=directory))
        require(reference["ok"], f"compiler case {invocation}")
        cases.append({"binary": program, "arguments": args, "exit": 0})
        expected.append(reference)
    # All six inputs use the same bytes on both computers, independent of file paths.
    goal = "module survey\nfn main()->u32!{}=0\nfn test_goal()->bool!{}=eq(main(),42)\n"
    choose = ["choose", "-", "--path", "[]", "--before", "0", "--candidate", "42", "--candidate"]
    for invocation, source, status, outcome in [
        (["check", "-"], "module m\nfn f(x:list(u32,))->unit!{}=unit", 1, "P001"),
        (["check", "-"], "module m\nfn f(x:list(u32,257))->unit!{}=unit", 4, "L001"),
        (
            ["check", "-"],
            "module m\nfn f()->unit!{}=own(b,list(0),let(x,freeze(b),borrow(b,v,unit)))",
            1,
            "R001",
        ),
        ([*choose, "7"], goal, 0, 0),
        ([*choose, "add(41,1)"], goal, 1, "V002"),
        ([*choose, "add(41,1)", "--fuel", "4"], goal, 4, "L001"),
    ]:
        data = source.encode()
        args = [*invocation, "--json"]
        ref = json.loads(run(TOOL, *args, data=data, cwd=directory, expected=status))
        require(ref.get("code" if status else "choice") == outcome, (invocation, ref))
        cases.append(
            {
                "binary": program,
                "arguments": args,
                "exit": status,
                "input": base64.b64encode(data).decode(),
            }
        )
        expected.append(ref)
    require(len(cases) == 102 and len(files) == 38, "incomplete native verification plan")
    return files, cases, expected


def mac_execute(directory, cases, files):
    processor = run("sysctl", "-n", "machdep.cpu.brand_string").decode().strip()
    require(
        platform.machine() == "arm64"
        and processor.startswith("Apple ")
        and run("sysctl", "-n", "sysctl.proc_translated").strip() == b"0",
        "native Apple silicon required",
    )
    results = []
    for index, case in enumerate(cases):
        output = run(
            directory / case["binary"],
            *case["arguments"],
            cwd=directory,
            expected=case["exit"],
            data=base64.b64decode(case.get("input", "")),
        )
        require(
            output.startswith(b"{")
            and output.endswith(b"\n")
            and output.count(b"\n") == 1
            and b"\r" not in output,
            f"expected one LF-terminated JSON record at {index}",
        )
        results.append(
            {
                "index": index,
                "binary": case["binary"],
                "exit": case["exit"],
                "result": strict_json(output),
            }
        )
    return {
        "processor": processor,
        "os": "macOS " + platform.mac_ver()[0],
        "files": files,
        "lf_records": len(results),
        "runs": results,
    }


def linux_os_label():
    pretty = f"Linux {platform.release()}"
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        for line in os_release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty = line.split("=", 1)[1].strip().strip('"')
                break
    return f"{pretty} (kernel {platform.release()})"


def linux_execute(directory, cases, files, target):
    require(platform.system() == "Linux" and host_target() == target, f"matching Linux host required for {target}")
    results = []
    for index, case in enumerate(cases):
        output = run(
            directory / case["binary"],
            *case["arguments"],
            cwd=directory,
            expected=case["exit"],
            data=base64.b64decode(case.get("input", "")),
        )
        require(
            output.startswith(b"{")
            and output.endswith(b"\n")
            and output.count(b"\n") == 1
            and b"\r" not in output,
            f"expected one LF-terminated JSON record at {index}",
        )
        results.append(
            {
                "index": index,
                "binary": case["binary"],
                "exit": case["exit"],
                "result": strict_json(output),
            }
        )
    return {
        "processor": f"Linux {platform.machine()}",
        "os": linux_os_label(),
        "files": files,
        "lf_records": len(results),
        "runs": results,
    }


def bundle(directory, cases, files):
    require(
        sum((directory / name).stat().st_size for name in files) <= 16 * 1024 * 1024,
        "unpacked files exceed 16 MiB",
    )
    # ProcessStartInfo.Arguments is one MS-style command line. Only fixed cases
    # from this script are used and ProcessStartInfo never invokes a shell.
    prepared = [
        {**case, "index": index, "cli": subprocess.list2cmdline(case["arguments"])}
        for index, case in enumerate(cases)
    ]
    plan = {"cases": prepared, "files": [{"name": k, "sha256": files[k]} for k in sorted(files)]}
    buf = io.BytesIO()
    # Both transports must produce the same digest regardless of mtimes, modes
    # and local compression libraries. The outer distribution ZIP is compressed.
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(files):
            member = directory / name
            require(Path(name).name == name and member.is_file() and not member.is_symlink(), name)
            data = member.read_bytes()
            require(sha(data) == files[name], f"changed file {name}")
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o100644 if name.endswith((".bin", ".pep")) else 0o100755) << 16
            archive.writestr(info, data)
        info = zipfile.ZipInfo("plan.json")
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        archive.writestr(info, json.dumps(plan, sort_keys=True, separators=(",", ":")))
    payload = buf.getvalue()
    require(len(payload) <= 16 * 1024 * 1024, "bundle exceeds 16 MiB")
    return payload


def receiver(payload, *, disk=False):
    script = (HERE / "chips.ps1").read_text().replace("ARCHIVE_SHA256", sha(payload))
    if disk:
        require(script.count("$disk = $false") == 1, "missing file mode switch")
        return script.replace("$disk = $false", "$disk = $true")
    # Stream mode is only used in the local PowerShell rehearsal.
    return script


def pc_execute(payload, files, alias):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", alias), "use a configured SSH host alias")
    require(0 < len(payload) <= 16 * 1024 * 1024, "invalid suite size")
    opts = (
        "-oStrictHostKeyChecking=yes",
        "-oUpdateHostKeys=no",
        "-oBatchMode=yes",
        "-oClearAllForwardings=yes",
        "-oForwardAgent=no",
        "-oControlPath=none",
        "-oConnectTimeout=10",
    )
    # Windows' default SSH shell may stall on large redirected input. Transfer
    # the exact disk kit over SFTP and use SSH only to invoke its verified script.
    remote = "pepola-verify-" + os.urandom(16).hex()
    script = receiver(payload, disk=True).encode("ascii")
    command = f"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$dir = Join-Path $HOME '{remote}'
$script = Join-Path $dir 'verify.ps1'
if (!(Test-Path -LiteralPath $script -PathType Leaf)) {{ throw 'Expected the same SFTP and SSH home' }}
if ((Get-FileHash -LiteralPath $script -Algorithm SHA256).Hash -ne '{sha(script)}') {{
    throw 'Verifier transfer mismatch'
}}
& $script
$file = Get-Item -LiteralPath (Join-Path $dir 'result.json')
if ($file.Length -gt 2097152) {{ throw 'Oversized result' }}
(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
"""
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    require(len(encoded) < 7900, "Windows command line too long")
    with tempfile.TemporaryDirectory(prefix="pepola-pc-") as tmp:
        folder = Path(tmp)
        (folder / "tests.zip").write_bytes(payload)
        (folder / "verify.ps1").write_bytes(script)

        def transfer(batch):
            run("sftp", "-b", "-", *opts, alias, cwd=folder, data=batch.encode("ascii"))

        # Never clean an existing path if exclusive creation fails.
        transfer(f"mkdir {remote}\n")
        try:
            transfer(f"cd {remote}\nput tests.zip\nput verify.ps1\n")
            digest = (
                run(
                    "ssh",
                    "-T",
                    "-n",
                    *opts,
                    alias,
                    "powershell.exe",
                    "-NoProfile",
                    "-NoLogo",
                    "-NonInteractive",
                    "-EncodedCommand",
                    encoded,
                )
                .strip()
                .lower()
            )
            require(re.fullmatch(rb"[0-9a-f]{64}", digest), "missing PC report digest")
            transfer(f"get {remote}/result.json result.json\n")
            path = folder / "result.json"
            require(
                not path.is_symlink() and path.is_file() and path.stat().st_size <= 2 * 1024 * 1024,
                "invalid result",
            )
            raw = path.read_bytes()
            require(sha(raw).encode() == digest, "PC result transfer mismatch")
            result = strict_json(raw)
        finally:
            primary = sys.exception()
            try:
                transfer(
                    f"-rm {remote}/result.json\n-rm {remote}/verify.ps1\n"
                    f"-rm {remote}/tests.zip\nrmdir {remote}\n"
                )
            except (RuntimeError, OSError) as exc:
                detail = f"PC transfer cleanup unconfirmed for {remote}"
                if primary is None:
                    raise RuntimeError(detail) from exc
                primary.add_note(detail)
    verify_receiver(result, sha(payload), files)
    require("Windows" in result["os"], "expected a Windows report")
    return result


def verify_receiver(report, digest, files):
    require(
        report["cleaned"] is True and report["archive"] == digest and report["files"] == files,
        "transfer or cleanup mismatch",
    )
    require(
        all(
            isinstance(report.get(k), str) and report[k].strip()
            for k in ("processor", "os", "powershell")
        ),
        "missing CPU, OS or PowerShell",
    )


DECODER_FIELDS = frozenset(
    {"cpu", "rows", "one_short", "repeat", "elapsed_ms", "peak_before_bytes", "peak_after_bytes"}
)


def windows_execute(directory, cases, files):
    require(os.name == "nt" and host_target() == INTEL, "native Windows x64 required")
    results = []
    for index, case in enumerate(cases):
        output = run(
            directory / case["binary"],
            *case["arguments"],
            cwd=directory,
            expected=case["exit"],
            data=base64.b64decode(case.get("input", "")),
        )
        require(
            output.startswith(b"{")
            and output.endswith(b"\n")
            and output.count(b"\n") == 1
            and b"\r" not in output,
            f"expected one LF-terminated JSON record at {index}",
        )
        results.append(
            {
                "index": index,
                "binary": case["binary"],
                "exit": case["exit"],
                "result": strict_json(output),
            }
        )
    return {
        "processor": platform.processor() or "x86_64",
        "os": f"Windows {platform.version()}",
        "files": files,
        "lf_records": len(results),
        "runs": results,
    }


def verify_decoder(result, target, *, hosted=False):
    if target == INTEL and hosted:
        cpu_ok = (
            isinstance(result.get("cpu"), str)
            and re.fullmatch(r"Windows-x86_64-[A-Za-z0-9_]+", result["cpu"]) is not None
        )
    else:
        cpu = {
            ARM: "Apple-arm64",
            INTEL: "GenuineIntel-x86_64",
            LINUX_ARM64: "Linux-arm64",
            LINUX_X64: "Linux-x86_64",
        }[target]
        cpu_ok = result.get("cpu") == cpu
    require(
        isinstance(result, dict)
        and result.keys() == DECODER_FIELDS
        and cpu_ok
        and same(
            [result["rows"], result["one_short"], result["repeat"]],
            [11276, 11276, [20000, 10000, 30000]],
        )
        and type(result["elapsed_ms"]) in (int, float)
        and math.isfinite(result["elapsed_ms"])
        and result["elapsed_ms"] > 0
        and all(
            type(result[key]) is int and result[key] > 0
            for key in ("peak_before_bytes", "peak_after_bytes")
        )
        and result["peak_after_bytes"] >= result["peak_before_bytes"],
        "CPU, memory or decoder mismatch",
    )


def verify(report, cases, expected, target, *, hosted=False):
    """Return a newly attributed inventory. Only raw receiver rows omit inputs."""
    require(
        type(report.get("runs")) is list
        and type(report.get("lf_records")) is int
        and len(report["runs"]) == report["lf_records"] == len(cases) == len(expected),
        "wrong response count or framing",
    )
    attributed = []
    raw_fields = {"index", "exit", "binary", "result"}
    archived = "executed" in report
    for index, (row, case, reference) in enumerate(
        zip(report["runs"], cases, expected, strict=True)
    ):
        inputs = {k: case[k] for k in ("arguments", "input", "input_sha256") if k in case}
        require(type(row) is dict and raw_fields <= row.keys(), f"invalid evidence at {index}")
        if archived or row.keys() != raw_fields:
            require(
                row.keys() == raw_fields | inputs.keys()
                and all(same(row[k], v) for k, v in inputs.items()),
                f"input mismatch at {index}",
            )
        require(
            type(row["index"]) is int and row["index"] == index and row["binary"] == case["binary"],
            f"wrong invocation at {index}",
        )
        require(type(row["exit"]) is int and row["exit"] == case["exit"], "exit mismatch")
        result = row["result"]
        if reference is None:
            verify_decoder(result, target, hosted=hosted)
        else:
            require(same(result, reference), (case, result, reference))
        attributed.append({**row, **inputs})
    return attributed


def main():
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pc", metavar="SSH_ALIAS", help="also execute on the authorized Windows PC"
    )
    parser.add_argument(
        "--cross", action="store_true", help="also compile Windows binaries locally"
    )
    parser.add_argument(
        "--keep", type=Path, help="retain the exact files in a fresh local directory"
    )
    parser.add_argument(
        "--windows-compiler", type=Path, help="include the freshly built Intel Windows tool"
    )
    parser.add_argument(
        "--hosted-windows",
        action="store_true",
        help="run the 102-case suite locally on a hosted Windows x64 VM",
    )
    args = parser.parse_args()
    if (args.pc or args.cross) and not args.windows_compiler:
        parser.error("--pc and --cross need --windows-compiler for the full 102-case plan")
    if args.windows_compiler and not (args.pc or args.cross):
        parser.error("--windows-compiler requires --cross or --pc")
    version = run(LAUNCHER, "--version").decode().strip()
    if args.keep:
        args.keep.mkdir(mode=0o700)
    host = host_target()
    if args.hosted_windows:
        require(host == INTEL and not args.pc and not args.cross, "hosted Windows x64 required")
        zig_ver = run(zig(), "version").decode().strip()
        report = {
            **provenance(),
            "compiler": version,
            "toolchain": "Zig " + zig_ver,
            "zig": zig_ver,
            "hosted": True,
        }
        targets = [INTEL]
    else:
        cc_bin = "clang" if host == ARM else "cc"
        report = {
            **provenance(),
            "compiler": version,
            "toolchain": (
                "Zig " + run(zig(), "version").decode().strip()
                if host == INTEL
                else run(cc_bin, "--version").decode().splitlines()[0]
            ),
        }
        targets = [host] + ([INTEL] if args.cross or args.pc else [])
    for target in targets:
        with tempfile.TemporaryDirectory(prefix="pepola-chips-") as tmp:
            directory = Path(tmp)
            hosted = args.hosted_windows and target == INTEL
            files, cases, expected = make_suite(
                directory, target, args.windows_compiler, hosted=hosted
            )
            if target == ARM:
                result = mac_execute(directory, cases, files)
            elif target in LINUX_TARGETS:
                result = linux_execute(directory, cases, files, target)
            elif hosted:
                payload = bundle(directory, cases, files)
                result = windows_execute(directory, cases, files)
                result["bundle_sha256"] = sha(payload)
                result["hosted"] = True
            else:
                report["zig"] = run(zig(), "version").decode().strip()
                payload = bundle(directory, cases, files)
                if not args.pc:
                    result = {"files": files, "bundle_sha256": sha(payload), "executed": False}
                else:
                    result = pc_execute(payload, files, args.pc)
                    result["bundle_sha256"] = result["archive"]
            if target != INTEL or args.pc or hosted:
                result["runs"] = verify(result, cases, expected, target, hosted=hosted)
                result["executed"] = True
            result["planned_cases"] = len(cases)
            result["compiler_cases"] = sum(c["binary"] in ("pepola", "pepola.exe") for c in cases)
            result["compiler_sha256"] = files["pepola" if target != INTEL else "pepola.exe"]
            require(result["compiler_cases"] == 26, "incomplete compiler coverage")
            result["file_bytes"] = {name: (directory / name).stat().st_size for name in files}
            if args.keep:
                sub = args.keep / target
                sub.mkdir(mode=0o700)
                for name, digest in files.items():
                    shutil.copy2(directory / name, sub / name)
                    require(sha((sub / name).read_bytes()) == digest, "retained file changed")
                if hosted:
                    (args.keep / "bundle.zip").write_bytes(payload)
                    (args.keep / "bundle.sha256").write_text(
                        sha(payload) + "\n", encoding="ascii", newline="\n"
                    )
            report[target] = result
    sys.stdout.buffer.write(
        (json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    )


if __name__ == "__main__":
    main()
