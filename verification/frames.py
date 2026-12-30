"""Independent E1 inputs and expected outputs described in docs/controls.md."""

from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True)
class Frame:
    original_length: int
    data: bytes
    expected: int
    steps: int


def make_frame(raw: bytes, n: int | None = None) -> Frame:
    n = len(raw) if n is None else n
    assert 0 <= n < 2**32 and len(raw) >= min(n, 34)
    data = raw[: min(n, 34)].ljust(34, b"\0")
    if n < 2:
        return Frame(n, data, 2, 5)
    if n > 34:
        return Frame(n, data, 2, 9)
    payload = data[1 : n - 1]
    if data[0] != len(payload):
        return Frame(n, data, 2, 22)
    mismatch = (sum(payload) - data[n - 1]) % 256 != 0
    return Frame(n, data, int(mismatch), 39 + 10 * len(payload))


def corpus() -> list[Frame]:
    rows = [
        make_frame(bytes(v))
        for v in (
            [0, 0], [2, 255, 2, 1], [2, 255, 2, 2], [2, 255, 1], [33], [],
            [32] + [0] * 33, [33] + [0] * 34, [0], [0, 0, 0], [0, 1],
            [32] + [255] * 32 + [224],
        )
    ]
    for length in range(256):
        payload = bytes((5 * i + 3 * length) % 256 for i in range(length))
        prefix = bytes([length]) + payload
        check = sum(payload) % 256
        for suffix in ([check], [check ^ 1], [], [check, 0]):
            rows.append(make_frame(prefix + bytes(suffix)))
    assert len(rows) == 1036
    assert Counter(r.expected for r in rows) == {0: 37, 1: 35, 2: 964}
    for length in range(256):
        payload = bytearray((length + 31 * j) % 256 for j in range(32))
        if length <= 32:
            payload.insert(length, sum(payload[:length]) % 256)
        else:
            payload.append(0)
        raw = bytes([length]) + bytes(payload)
        for n in (*range(36), 255, 256, 2**32 - 2, 2**32 - 1):
            rows.append(make_frame(raw, n))
    assert len(rows) == 11276
    assert Counter(r.expected for r in rows) == {0: 70, 1: 35, 2: 11171}
    return rows
