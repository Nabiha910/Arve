"""Constants for the deterministic development-set augmentation."""

from decimal import Decimal, ROUND_HALF_UP


SYNTHETIC_SEED = 42
SYNTHETIC_CLEAN_FRACTION = Decimal("0.03")
SYNTHETIC_TYPES = ("party_name_changed", "quantity_changed")


def synthetic_copy_count(clean_count: int) -> int:
    if clean_count < 0:
        raise ValueError("clean invoice count cannot be negative")
    return int(
        (Decimal(clean_count) * SYNTHETIC_CLEAN_FRACTION).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )
