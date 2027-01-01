"""Frame prepared R6 operations. This is also used by the relocated host.

Little endian R6 v1. The 12-byte header holds magic, starting byte position,
and operation count. The 32 four-byte directory rows contain file ID, origin
(0 local, 1 embedded), and byte length. Files in ID order are followed by the
unsigned decimal operands, each terminated by LF. No expected result travels
with these inputs. Module 31 is the embedded import in this rehearsal.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence


def pack(
    sources: Sequence[bytes],
    values: Sequence[int],
    *,
    embedded: int = 31,
    offset: int = 0,
) -> bytes:
    if len(sources) != 32 or type(embedded) is not int or not 0 <= embedded < 32:
        raise ValueError("expected 32 modules and one embedded file ID")
    if any(type(b) is not bytes or len(b) > 65535 for b in sources):
        raise ValueError("expected byte strings of at most 65535 bytes")
    if sum(map(len, sources)) > 262144:
        raise ValueError("package exceeds 262144 bytes")
    if type(offset) is not int or not 0 <= offset <= 0xFFFFFFFF:
        raise ValueError("invalid starting byte position")
    if not 1 <= len(values) <= 64 or any(
        type(x) is not int or not 0 <= x <= 0xFFFFFFFF for x in values
    ):
        raise ValueError("expected 1 to 64 unsigned 32-bit operands")
    header = struct.pack("<4sII", b"R6\x01\0", offset, len(values))
    directory = b"".join(
        struct.pack("<BBH", i, int(i == embedded), len(data))
        for i, data in enumerate(sources)
    )
    operands = b"".join(f"{n}\n".encode("ascii") for n in values)
    return header + directory + b"".join(sources) + operands
