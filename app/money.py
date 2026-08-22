"""
Currency arithmetic helpers.

Rule: money is always a Decimal, never a float, from the moment it
enters a calculation to the moment it's stored. Rounding rule: every
computed amount is quantized to 2 decimal places using ROUND_HALF_UP
(standard "round 0.5 up" currency rounding) before it is stored or
compared -- never left to implicit float/Decimal truncation.
"""
from decimal import Decimal, ROUND_HALF_UP

TWO_PLACES = Decimal("0.01")


def to_money(value) -> Decimal:
    """Coerce any numeric input (str, float, int, Decimal) to a
    2-decimal-place Decimal using explicit HALF_UP rounding."""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def money_sum(*values) -> Decimal:
    total = Decimal("0")
    for v in values:
        total += to_money(v)
    return to_money(total)
