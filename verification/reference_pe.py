"""Explain the R1 Windows image differences without replacing the original hashes.

Use compare() only after reference.from_ticket() has checked each native run.
The PE/COFF header fields are specified in Microsoft's PE format reference:
https://learn.microsoft.com/windows/win32/debug/pe-format
"""

import struct

if __package__:
    from .reference import digest, read, require
else:
    from reference import digest, read, require


BUILDS = (
    "build-windows-x86_64", "build-k-0", "build-named-0",
    "build-k-2", "build-named-2", "native-fixture-first",
)
UNOPTIMIZED = {"build-k-0", "build-named-0"}


def _header(data):
    """Locate the fixed fields in a complete x86-64 PE32+ executable."""
    require(len(data) >= 64 and data[:2] == b"MZ", "missing DOS header")
    pe, = struct.unpack_from("<I", data, 60)
    require(64 <= pe <= len(data) - 136 and pe % 4 == 0, "invalid PE offset")
    signature, machine, count = struct.unpack_from("<4sHH", data, pe)
    optional, flags, magic = struct.unpack_from("<HHH", data, pe + 20)
    require(signature == b"PE\0\0" and machine == 0x8664 and magic == 0x20B
            and 1 <= count <= 96 and flags & 0x2002 == 2, "expected x86-64 PE32+")
    entry, = struct.unpack_from("<I", data, pe + 40)
    size, headers = struct.unpack_from("<II", data, pe + 80)
    directories, = struct.unpack_from("<I", data, pe + 132)
    sections = pe + 24 + optional
    require(optional >= 112 + 8 * directories and sections + 40 * count <= headers <= len(data)
            and headers <= entry < size, "invalid PE header extent")
    found = False
    for pos in range(sections, sections + count * 40, 40):
        virtual, address, length, offset = struct.unpack_from("<4I", data, pos + 8)
        traits, = struct.unpack_from("<I", data, pos + 36)
        require(not length or headers <= offset <= len(data) - length, "invalid PE section extent")
        if traits & 0x20000000 and address <= entry < address + min(virtual, length):
            found = True
    require(found, "missing executable entry")
    return pe


def _checksum(data, offset):
    # Fold little-endian words with end-around carry. Omit the CheckSum
    # field from the sum, then add the original file length in bytes.
    words = data[:offset] + data[offset + 4:] + bytes(len(data) % 2)
    total = sum(word for word, in struct.iter_unpack("<H", words))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (total + len(data)) & 0xFFFFFFFF


def differences(left, right):
    """Reject any change beyond TimeDateStamp and its verified PE CheckSum."""
    require(len(left) == len(right), "different PE lengths")
    pe = _header(left)
    require(_header(right) == pe, "different PE header offsets")
    stamp, check = pe + 8, pe + 88
    pair = left, right
    timestamps = [struct.unpack_from("<I", blob, stamp)[0] for blob in pair]
    checksums = [struct.unpack_from("<I", blob, check)[0] for blob in pair]
    require(left[:stamp] == right[:stamp] and left[stamp + 4:check] == right[stamp + 4:check]
            and left[check + 4:] == right[check + 4:], "unexpected PE bytes outside timestamp and checksum")
    if any(checksums):
        require(all(checksums) and checksums == [_checksum(blob, check) for blob in pair],
                "wrong or missing PE checksum")
    fields, offsets = [], []
    for name, start in (("TimeDateStamp", stamp), ("CheckSum", check)):
        changed = [i for i in range(start, start + 4) if left[i] != right[i]]
        if changed:
            fields.append(name)
            offsets.extend(changed)
    return {
        "sha256": [digest(blob) for blob in pair], "bytes": len(left),
        "changed_fields": fields, "changed_offsets": offsets,
        "timestamp_offset": stamp, "timestamps": timestamps,
        "checksum_offset": check, "checksums": checksums, "checksum_verified": all(checksums),
    }


def compare(first_folder, first_record, second_folder, second_record):
    """Check six generated images from two verified R1 Windows captures."""
    require(first_record["attempt"] != second_record["attempt"], "same Windows attempt")
    folders = first_folder, second_folder
    builds = [[row for row in record["cases"] if "image" in row]
              for record in (first_record, second_record)]
    for rows in builds:
        require(tuple(row["id"] for row in rows) == BUILDS, "wrong Windows build inventory")
    report = {}
    for first, second in zip(*builds, strict=True):
        name = first["id"]
        require(first["cc"]["source"] == second["cc"]["source"], f"{name} changed C")
        images = []
        for folder, row in zip(folders, (first, second), strict=True):
            require(row["image"] == row["cc"]["image"] == row["program"]["executable"]["sha256"],
                    f"{name} wrong generated image")
            images.append(read(folder, row["image"]))
        detail = differences(*images)
        if name in UNOPTIMIZED:
            require(detail["checksums"] == [0, 0], f"{name} unexpected generated PE checksum")
            windows = []
            for row, stamp in zip((first, second), detail["timestamps"], strict=True):
                start = row["cc"]["started_ns"]
                end = row["program"]["started_ns"]
                require("-O0" in row["cc"]["args"] and 0 < start <= end
                        and start // 10**9 <= stamp <= end // 10**9,
                        f"{name} timestamp outside build interval")
                windows.append([start, end])
            detail["build_windows_ns"] = windows
        else:
            require(not detail["changed_fields"], f"{name} optimized PE changed")
        report[name] = detail
    return report
