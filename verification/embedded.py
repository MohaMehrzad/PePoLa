"""Build and exercise generated PePoLa code in two emulators. No device access."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

import elftools
from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn import arm_const as arm

from frames import Frame, corpus

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIXTURE = HERE / "embedded"
FLASH = 0x08000000
RAM = 0x20000000
STACK = RAM + 31 * 1024
TOP = RAM + 32 * 1024
NO_SITE = 2**32 - 1
TARGETS = {
    "cortex-m4": ("thumb-freestanding-eabi", "cortex_m4", "reset0", "EM_ARM"),
    "rv32imac": ("riscv32-freestanding-none", "generic_rv32+m+a+c", "start", "EM_RISCV"),
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def link(zig: str, temp: Path, target: str, extra: int) -> tuple[bytes, int] | str:
    triple, cpu, start, arch = TARGETS[target]
    script = (FIXTURE / "layout.ld").read_text(encoding="ascii")
    (temp / "fixture.ld").write_text(f"challenge_bytes = {extra};\n" + script, encoding="ascii")
    image = temp / f"{target}-{extra}.elf"
    args = [
        zig, "cc", "-target", triple, "-mcpu=" + cpu, "-std=c11", "-ffreestanding",
        "-nostdlib", "-fno-builtin", "-fno-sanitize=all", "-fno-stack-protector",
        "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-Oz", "-g",
        "-Wall", "-Wextra", "-Werror", "-I", ROOT / "native", FIXTURE / "driver.c",
        f"{target}.o", "-Wl,-e," + start, "-Wl,-T,fixture.ld", "-Wl,-z,stack-size=1024",
        "-o", image,
    ]
    built = subprocess.run(args, cwd=temp, capture_output=True, text=True, timeout=120)
    if extra > STACK - RAM - 64:
        assert built.returncode and "overflowed by 1 byte" in built.stderr, built.stderr
        return next(s for s in built.stderr.splitlines() if "overflowed by 1 byte" in s)
    assert built.returncode == 0 and not built.stderr, built.stderr
    elf = ELFFile(io.BytesIO(image.read_bytes()))
    assert elf.header.e_machine == arch and elf.elfclass == 32 and elf.little_endian
    assert elf.header.e_type == "ET_EXEC"
    symbols = elf.get_section_by_name(".symtab")
    assert symbols.get_symbol_by_name("pepola_run")
    assert not [s.name for s in symbols.iter_symbols() if s.name and s["st_shndx"] == "SHN_UNDEF"]
    assert not [s.name for s in elf.iter_sections() if s["sh_type"] in ("SHT_REL", "SHT_RELA")]
    region = elf.get_section_by_name(".reserve")
    assert region["sh_addr"] == STACK and region["sh_size"] == 1024
    assert region["sh_type"] == "SHT_NOBITS"
    memory = bytearray(65536)
    extent = 0
    areas = []
    stack_notes = []
    for seg in elf.iter_segments():
        if seg["p_type"] == "PT_GNU_STACK":
            stack_notes.append(seg["p_memsz"])
        if seg["p_type"] != "PT_LOAD":
            continue
        base, size = seg["p_paddr"], seg["p_memsz"]
        assert seg["p_vaddr"] == base
        if base >= RAM:
            assert seg["p_filesz"] == 0
            areas.append((base, size))
        else:
            assert FLASH <= base < base + size <= FLASH + len(memory)
            assert seg["p_filesz"] == size
            memory[base - FLASH : base - FLASH + size] = seg.data()
            extent = max(extent, base + size - FLASH)
    assert areas == [(RAM, 64 + extra), (STACK, 1024)], areas
    assert stack_notes == [1024] and extent > 0
    assert elf.header.e_entry == symbols.get_symbol_by_name(start)[0]["st_value"]
    return bytes(memory[:extent]), elf.header.e_entry


def unpaid_site(row: Frame, source: bytes) -> int:
    # The last charged node on each path is a literal in the published frame.
    if row.steps == 5:
        return source.index(b",2,if(") + 1
    if row.steps == 9:
        return source.index(b",2,opt(") + 1
    if row.steps == 22:
        return source.rindex(b",2)") + 1
    return source.index(b",0,1)") + 1 + 2 * row.expected


def exercise(target: str, image: bytes, start: int, cases: list[Frame], source: bytes) -> dict:
    if target == "cortex-m4":
        cpu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB)
        cpu.ctl_set_cpu_model(arm.UC_CPU_ARM_CORTEX_M4)
        assert cpu.ctl_get_cpu_model() == arm.UC_CPU_ARM_CORTEX_M4
        assert struct.unpack_from("<II", image) == (TOP, start) and start & 1
        cpu.reg_write(arm.UC_ARM_REG_SP, TOP)
    else:
        cpu = uc.Uc(uc.UC_ARCH_RISCV, uc.UC_MODE_RISCV32)
        assert start == FLASH
    cpu.mem_map(FLASH, 65536, uc.UC_PROT_EXEC | uc.UC_PROT_READ)
    cpu.mem_map(RAM, 32768, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
    cpu.mem_write(FLASH, image)
    state = cpu.context_save()
    stack_seen = 0
    mailbox_writes = []
    invalid = []
    payload_end = 0

    def watch(machine, access, address, size, value, _):
        nonlocal stack_seen
        end = address + size
        if STACK <= address and end <= TOP:
            stack_seen = max(stack_seen, TOP - address)
        elif access == uc.UC_MEM_WRITE:
            mailbox_writes.append((address - RAM, size, value))
            if address == RAM + 60:
                machine.emu_stop()
        elif not (RAM <= address and end <= payload_end or RAM + 40 <= address and end <= RAM + 44):
            invalid.append((address, size))

    cpu.hook_add(uc.UC_HOOK_MEM_READ | uc.UC_HOOK_MEM_WRITE, watch, begin=RAM, end=TOP - 1)
    verdicts = bytearray()
    receipts = hashlib.sha256()
    max_steps = 0
    rows = 0
    fills = [bytes(32768), bytes([0xA5]) * 32768]
    for i, row in enumerate(cases):
        payload_end = RAM + 4 + min(row.original_length, 34)
        trials = [(row.steps, 0, row.expected, NO_SITE), (row.steps - 1, 4, 0, unpaid_site(row, source))]
        if i < 12:
            trials.append((0, 4, 0, source.index(b"=if(") + 1))
        for fuel, status, answer, site in trials:
            cpu.context_restore(state)
            cpu.mem_write(RAM, fills[rows % 2])
            cpu.mem_write(RAM, struct.pack("<I34s2xI", row.original_length, row.data, fuel))
            cpu.mem_write(RAM + 44, b"\xff" * 20)
            mailbox_writes.clear()
            cpu.emu_start(start, FLASH + len(image), count=100000)
            result = bytes(cpu.mem_read(RAM + 44, 20))
            got = struct.unpack("<5I", result)
            wanted = (answer, status, fuel, site, 0x5A)
            assert got == wanted, (target, i, row, fuel, got, wanted)
            assert mailbox_writes == [(44 + 4 * j, 4, v) for j, v in enumerate(wanted)]
            assert not invalid, (target, i, row, invalid[:4])
            receipts.update(result)
            if status == 0:
                verdicts.append(answer)
                max_steps = max(max_steps, fuel)
            rows += 1
    assert max_steps == 359 and len(verdicts) == len(cases)
    return {
        "complete": len(cases), "exhausted": rows - len(cases),
        "counts": [verdicts.count(i) for i in range(3)], "max_steps": max_steps,
        "deepest_observed_stack_access": stack_seen, "invalid_reads": len(invalid),
        "verdict_sha256": digest(verdicts), "output_sha256": receipts.hexdigest(),
    }


def main():
    if not __debug__:
        raise SystemExit("Run verification with Python assertions enabled")
    tool = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "target/release/pepola"
    zig = os.environ.get("ZIG") or shutil.which("zig")
    if not zig:
        raise SystemExit("Set ZIG to the Zig 0.15.2 executable")
    zig = str(Path(zig).resolve())
    version = subprocess.check_output([zig, "version"], text=True, timeout=15).strip()
    assert version == "0.15.2" and uc.__version__ == "2.1.4" and elftools.__version__ == "0.33"
    frame = ROOT / "examples/frame.pep"
    source = frame.read_bytes()
    generated = subprocess.check_output([tool, "emit-c", frame], timeout=30)
    cases = corpus()
    report = {"zig": version, "unicorn": uc.__version__, "pyelftools": elftools.__version__,
              "source_sha256": digest(source), "generated_sha256": digest(generated)}
    with tempfile.TemporaryDirectory(prefix="pepola-embedded-") as d:
        temp = Path(d)
        report["clang"] = subprocess.check_output(["clang", "--version"], text=True, timeout=15).splitlines()[0]
        for target in TARGETS:
            obj = temp / f"{target}.o"
            result = json.loads(subprocess.check_output(
                [tool, "build", frame, "--target", target, "-o", obj, "--json"],
                timeout=120, cwd=temp, env={**os.environ, "ZIG": zig}))
            assert result["ok"] and result["target"] == target and result["symbol"] == "frame"
            module = ELFFile(io.BytesIO(obj.read_bytes()))
            assert module.header.e_type == "ET_REL" and module.header.e_machine == TARGETS[target][3]
            symbols = module.get_section_by_name(".symtab")
            assert symbols.get_symbol_by_name("pepola_run")
            assert not [s.name for s in symbols.iter_symbols() if s.name and s["st_shndx"] == "SHN_UNDEF"]
            image, start = link(zig, temp, target, 0)
            padding = STACK - RAM - 64
            assert link(zig, temp, target, padding) == (image, start)
            diagnostic = link(zig, temp, target, padding + 1)
            report[target] = {
                "undefined_object_symbols": 0, "source_id": result["source_id"],
                "flash_extent": len(image), "flash_sha256": digest(image),
                "mailbox": 64, "stack_reserved": TOP - STACK, "overflow_check": diagnostic,
                **exercise(target, image, start, cases, source),
            }
    assert report["cortex-m4"]["output_sha256"] == report["rv32imac"]["output_sha256"]
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
