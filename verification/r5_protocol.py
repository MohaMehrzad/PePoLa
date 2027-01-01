"""Versioned, bounded byte channels for the Stage 0 installed host."""

from __future__ import annotations

import hashlib
import io
import struct

CHUNK = 65536
SOURCE = 65535
PACKAGE = 4 * CHUNK
OUTPUT = 8 * 1024 * 1024
# Version, request, channel, offset and payload length. Zero length ends a stream.
HEADER = struct.Struct("<BIBII")
C, REPLY, DIAGNOSTIC, TRANSPORT = range(1, 5)


class Failure(Exception):
    def __init__(self, code, secondary=None):
        super().__init__(code)
        self.code = code
        self.secondary = secondary


def require(ok, code):
    if not ok:
        raise Failure(code)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def frames(data, request, channel, first=CHUNK):
    require(0 < first <= CHUNK, "chunk")
    offset = 0
    while offset < len(data):
        part = data[offset:offset + (first if not offset else CHUNK)]
        yield HEADER.pack(1, request, channel, offset, len(part)) + part
        offset += len(part)
    yield HEADER.pack(1, request, channel, offset, 0)


def receive(packets, sink, request, channel, limit, expected):
    """Bind the end marker to the producer's digest, including for empty output."""
    done = False
    offset = 0
    digest = hashlib.sha256()
    for packet in packets:
        require(not done and len(packet) >= HEADER.size, "framing")
        version, rid, stream, start, n = HEADER.unpack_from(packet)
        require((version, rid, stream, start) == (1, request, channel, offset), "framing")
        require(n <= CHUNK and len(packet) == HEADER.size + n, "framing")
        require(n <= limit - offset, "L001")
        if not n:
            done = True
            continue
        data = memoryview(packet)[HEADER.size:]
        while data:
            written = sink.write(data)
            require(type(written) is int and 0 < written <= len(data), "write_failed")
            digest.update(data[:written])
            offset += written
            data = data[written:]
    require(done, "framing")
    require(digest.hexdigest() == expected, "integrity")
    try:
        sink.flush()
    except OSError as exc:
        raise Failure("flush_failed") from exc
    return offset


class Sink(io.BytesIO):
    """Controlled host faults. A flush failure follows a successful write."""

    def __init__(self, fault=""):
        super().__init__()
        self.fault = fault
        self.accepted = 0
        self.flushes = 0

    def write(self, data):
        if self.fault == "zero":
            return 0
        if self.fault == "stop" and self.accepted:
            raise BrokenPipeError()
        n = super().write(data[:2] if self.fault in ("short", "stop") else data)
        self.accepted += n
        return n

    def flush(self):
        self.flushes += 1
        if self.fault == "flush":
            raise BrokenPipeError()
        super().flush()


def damaged(packets, fault):
    for index, packet in enumerate(packets):
        if index == 1 and fault == "drop":
            continue
        if index == 0 and fault == "replace":
            packet = packet[:-1] + bytes([packet[-1] ^ 1])
        if index == 0 and fault == "duplicate":
            yield packet
        yield packet


def transfer(data, request, channel, limit, *, first=CHUNK, fault="", sink=None):
    sink = Sink(fault) if sink is None else sink
    packets = frames(data, request, channel, first)
    try:
        receive(damaged(packets, fault), sink, request, channel, limit, sha(data))
    except OSError as exc:
        raise Failure("write_failed") from exc
    return sink.getvalue()
