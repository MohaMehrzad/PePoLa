"""Independent binary32 expectations from exact integer ratios and square roots."""

from fractions import Fraction
from math import isqrt, inf
import random
import struct


def rounded(value, *, root=False):
    """Round once to binary32, including gradual underflow and ties to even."""
    value = Fraction(value)
    if value == 0:
        return 0.0
    if root and value < 0:
        raise ValueError("negative root")
    magnitude = abs(value)
    exponent = magnitude.numerator.bit_length() - magnitude.denominator.bit_length()
    if Fraction(2) ** exponent > magnitude:
        exponent -= 1
    if root:
        exponent //= 2
    quantum = Fraction(2) ** max(-149, exponent - 23)
    # Compare against the midpoint exactly, squaring both sides for a root.
    if root:
        scaled = magnitude / (quantum * quantum)
        below = isqrt(scaled.numerator // scaled.denominator)
        difference = 4 * scaled - (2 * below + 1) ** 2
    else:
        scaled = magnitude / quantum
        below = scaled.numerator // scaled.denominator
        difference = 2 * scaled - (2 * below + 1)
    above = difference > 0 or (difference == 0 and below % 2 != 0)
    answer = (below + int(above)) * quantum
    result = inf if answer >= 2**128 else float(answer)
    return -result if value < 0 and result else result


def canonical(n):
    """A binary32 value is exactly representable as binary64 before formatting."""
    if n == 0:
        return "0.0"
    if n.is_integer() and abs(n) <= 2**24:
        return f"{int(n)}.0"
    mantissa, power = format(n, ".8e").split("e")
    number = mantissa.rstrip("0")
    if number.endswith("."):
        number += "0"
    return number + (f"e{int(power)}" if int(power) else "")


def magnitude(parts):
    total = sum(Fraction(rounded(part)) ** 2 for part in parts)
    value = rounded(total, root=True)
    return "trap.nonfinite" if value == inf else value


def vectors(count):
    """Exact half-way cases, power boundaries, then a repeatable stratified sample."""
    # 649^2 + 1680^2 = 1801^2. Both legs of this triangle fit exactly.
    # Its hypotenuse is the overflow midpoint (2^25 - 1) * 2^103.
    scale = ((2**25 - 1) // 1801) << 103
    x, y = 649 * scale, 1680 * scale
    for values in (
        (3.4028235e38, 1.0e35, 0.0),
        (-8.0e34, 0.0, 3.4028235e38),
        (2.72225918e38, 2.04169367e38, 0.0),
        (12000003, 16000004, 0),
        (1e-45, -16000004, 12000003),
        (12000009, 0, 16000012),
        (x - 2**103, y, 0),
        (x, y, 0),
        (y, -x, 1e-45),
        (x + 2**103, y, 0),
        (3 * 2**-149, -4 * 2**-149, 0),
        (2**-126, 2**-137, 2**-138),
        (2**-126 - 2**-149, 2**-149, 0),
        (1, 2**-12, 2**-12),
        (1, 2**-12, (1 + 2**-23) * 2**-12),
        # Widening and rounding once more would select the upper neighbor.
        (1 + 2**-23, (1 - 2894 * 2**-24) * 2**-12, (1 + 2896 * 2**-24) * 2**-12),
    ):
        yield tuple(canonical(rounded(v)) for v in values)
    randomizer = random.Random(0x4D223)
    for i in range(count):
        words = [randomizer.getrandbits(32) for _ in range(3)]
        band = (0, 1, 254, i % 255)[i % 4]
        for j, word in enumerate(words):
            if i % 8 < 4 or (word >> 23) & 255 == 255:
                words[j] = (word & 0x807FFFFF) | (band << 23)
        yield tuple(canonical(v) for v in struct.unpack(">3f", struct.pack(">3I", *words)))


def grid():
    edges = ["-1.0", "0.0", "-0.0", "1.0e-45", "1.001953125", "2.5", "3.4028235e38"]
    for sa in edges:
        for sb in edges:
            a, b = Fraction(rounded(sa)), Fraction(rounded(sb))
            results = [
                rounded(a + b),
                rounded(a - b),
                rounded(a * b),
                rounded(a / b) if b else "trap.divide_zero",
                rounded(a, root=True) if a >= 0 else "trap.domain",
                float(a < b),
            ]
            for op, expected in enumerate(results):
                if expected in (-inf, inf):
                    expected = "trap.nonfinite"
                yield [str(op), sa, sb], expected
