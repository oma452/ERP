"""Number formatting for machine-readable output.

Binary floats leak tails like 15.600000000000001 into JSON. Every quantity and
amount this project emits is rounded to three decimals, which is finer than any
unit in the seed (kilograms to the gram, currency to the piaster) and coarse
enough that the tail cannot survive.
"""
from __future__ import annotations

import math
from typing import Any, Optional

DECIMALS = 3


def round_number(value: float, decimals: int = DECIMALS) -> Optional[float]:
    if not math.isfinite(value):
        return None  # Infinity/NaN are not JSON; a derived overflow reads as absent
    rounded = round(value, decimals)
    # -0.0 is legal JSON but reads as a defect; normalise it
    return 0.0 if rounded == 0 else rounded


def round_numbers(value: Any, decimals: int = DECIMALS) -> Any:
    """Recursively round every float in a JSON-shaped structure."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return round_number(value, decimals)
    if isinstance(value, dict):
        return {key: round_numbers(item, decimals) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [round_numbers(item, decimals) for item in value]
    return value
