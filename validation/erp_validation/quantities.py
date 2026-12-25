"""Quantities the engine and the query layer must derive the same way.

The batch count is the one number both sides have to agree on to the unit: the
material requirement is ``batches x per-batch`` and the route load is sized on
the same production quantity, so a disagreement of one batch is a disagreement
of a whole BOM line. It is defined here once, and both callers use it.

Before this module existed the engine used ``math.ceil`` and the SQL layer used
``CAST((order + base - 1) / base AS INTEGER)``, which is a ceiling only for
whole-number quantities: an order of 12000.5 came out as 13 batches in the
report and 12 in the query layer.
"""
from __future__ import annotations

import math

#: float slack that keeps 0.3 / 0.1 from becoming 3.0000000000000004 batches
EPSILON = 1e-9


def batch_count(order_quantity: float, base_quantity: float) -> int:
    """Whole BOM batches an order needs; 0 when the BOM base is unusable."""
    if base_quantity <= 0:
        return 0
    ratio = order_quantity / base_quantity
    if not math.isfinite(ratio) or ratio > 1e15:
        return 0  # unusable magnitudes; QTY-001/QTY-002 report the seed itself
    return int(math.ceil(ratio - EPSILON))


def production_quantity(order_quantity: float, base_quantity: float) -> float:
    """What the plan actually builds: whole batches, never a part batch.

    Falls back to the order quantity when the BOM base is unusable, because the
    capacity check still has to size something and QTY-001 reports the bad BOM.
    """
    batches = batch_count(order_quantity, base_quantity)
    if batches <= 0:
        return order_quantity if order_quantity > 0 else 0.0
    return batches * base_quantity
