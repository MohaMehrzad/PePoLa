"""Independent binary32 expectations from exact integer ratios and square roots."""

from fractions import Fraction
from math import isqrt, inf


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
