"""Check the complete image before publishing a fresh or cached rehearsal build.

Follow the frozen Phase 5 src/images.rs checks including the stricter ELF
extents in 5ec213a. The 8 MiB rehearsal image budget is a separate constraint.
"""

import struct

LIMIT = 8 * 1024 * 1024


def matches(data: bytes, target: str) -> bool:
    if len(data) > LIMIT:
        return False
    try:
        if target == "mac-arm64":
            return _mach(data)
        if target == "windows-x86_64":
            return _pe(data)
        if target in ("linux-arm64", "linux-x86_64"):
            return _elf(data, 183 if target == "linux-arm64" else 62)
    except struct.error:
        return False
    return False


def _mach(data):
    magic, cpu, _, kind, count, size, _, _ = struct.unpack_from("<8I", data)
    end = 32 + size
    if (magic, cpu, kind) != (0xFEEDFACF, 0x0100000C, 2) or end > len(data) or 8 * count > size:
        return False
    pos, entry, text_size = 32, None, None
    for _ in range(count):
        cmd, n = struct.unpack_from("<II", data, pos)
        if n < 8 or n % 8 or pos + n > end:
            return False
        if cmd == 0x19:
            offset, length, _, flags, sections = struct.unpack_from("<QQIII", data, pos + 40)
            if n != 72 + 80 * sections or offset + length > len(data):
                return False
            if data[pos + 8:pos + 15] == b"__TEXT\0" and flags & 4:
                if text_size is not None or offset:
                    return False
                text_size = length
        if cmd == 0x80000028:
            if n != 24 or entry is not None:
                return False
            entry, = struct.unpack_from("<Q", data, pos + 8)
        pos += n
    return pos == end and entry is not None and text_size is not None and end <= entry < text_size


def _elf(data, machine):
    ident, kind, cpu, version, entry, ph, sh, _, hdr, ps, pn, ss, sn, _ = struct.unpack_from(
        "<16sHHIQQQIHHHHHH", data)
    if (ident[:7] != b"\x7fELF\x02\x01\x01" or ident[7] not in (0, 3) or any(ident[8:])
            or kind not in (2, 3) or cpu != machine or version != 1 or not entry
            or hdr != 64 or ps != 56 or not 1 <= pn <= 1024 or ph < 64 or ph + pn * ps > len(data)
            or (sn and (ss != 64 or sh < 64 or sh + sn * ss > len(data)))):
        return False
    executable = interpreter = dynamic = pie = False
    for i in range(pn):
        typ, flags, off, addr, _, size, mem, _ = struct.unpack_from("<II6Q", data, ph + i * ps)
        if typ in (1, 2, 3) and (size > mem or off + size > len(data)):
            return False
        if typ == 1:
            if addr + mem >= 1 << 64:
                return False
            if flags & 1 and addr <= entry < addr + size and (off or addr or entry >= 64):
                executable = True
        elif typ == 3:
            if interpreter or not 3 <= size <= 4096:
                return False
            path = data[off:off + size]
            if path[:1] != b"/" or path[-1] or b"\0" in path[:-1]:
                return False
            interpreter = True
        elif typ == 2:
            if dynamic or size % 16:
                return False
            dynamic = True
            for j in range(min(size // 16, 4096)):
                tag, value = struct.unpack_from("<QQ", data, off + j * 16)
                if tag == 0:
                    break
                if tag == 0x6FFFFFFB and value & 0x08000000:
                    pie = True
    return executable and (kind == 2 or interpreter or pie)


def _pe(data):
    start, = struct.unpack_from("<I", data, 60)
    if data[:2] != b"MZ" or start < 64 or data[start:start + 6] != b"PE\0\0\x64\x86":
        return False
    count, = struct.unpack_from("<H", data, start + 6)
    optional, flags, fmt = struct.unpack_from("<3H", data, start + 20)
    entry, = struct.unpack_from("<I", data, start + 40)
    size, headers = struct.unpack_from("<II", data, start + 80)
    directories, = struct.unpack_from("<I", data, start + 132)
    pos = start + 24 + optional
    if (not 1 <= count <= 96 or flags & 0x2002 != 2 or fmt != 0x20B
            or optional < 112 + directories * 8 or pos + 40 * count > headers
            or headers > len(data) or not headers <= entry < size):
        return False
    executable = False
    for i in range(count):
        length, addr, raw, offset, attr = struct.unpack_from("<4I12xI", data, pos + 40 * i + 8)
        if raw and (offset < headers or offset + raw > len(data)):
            return False
        if attr & 0x20000000 and addr <= entry < addr + min(length, raw):
            executable = True
    return executable
