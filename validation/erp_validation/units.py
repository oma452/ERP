"""Unit-of-measure handling for finished goods versus bill-of-materials lines.

The seed expresses the finished good in counts ("Nos") and its components in
kilograms. That is normal for packaging: film and ink are consumed by weight.
The conversion is therefore *declared* by the BOM ("this many KG per this many
Nos") rather than computed from a unit family, and the engine refuses to
invent a factor that the data does not contain.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


class UnitError(ValueError):
    """A unit that is unknown, or two units that cannot be converted."""


#: canonical unit -> (family, factor to the family's base unit)
UNITS: Dict[str, Tuple[str, float]] = {
    "KG": ("mass", 1.0),
    "G": ("mass", 0.001),
    "MG": ("mass", 0.000001),
    "TON": ("mass", 1000.0),
    "NOS": ("count", 1.0),
    "PCS": ("count", 1.0),
    "UNIT": ("count", 1.0),
    "DOZEN": ("count", 12.0),
    "L": ("volume", 1.0),
    "ML": ("volume", 0.001),
    "M": ("length", 1.0),
    "M2": ("area", 1.0),
    "M3": ("volume", 1000.0),
    "ROLL": ("count", 1.0),
}


def canonical(uom: str) -> str:
    """Normalise a unit label; raise UnitError when it is not in the registry."""
    if not isinstance(uom, str):
        raise UnitError(f"unit must be a string, got {type(uom).__name__}")
    key = uom.strip().upper()
    if not key:
        raise UnitError("unit is empty")
    if key not in UNITS:
        known = ", ".join(sorted(UNITS))
        raise UnitError(f"unknown unit {uom!r}; known units are {known}")
    return key


def family(uom: str) -> str:
    return UNITS[canonical(uom)][0]


def convert(quantity: float, from_uom: str, to_uom: str) -> float:
    """Convert within a family; refuse to cross families without a declared factor."""
    source, target = canonical(from_uom), canonical(to_uom)
    source_family, source_factor = UNITS[source]
    target_family, target_factor = UNITS[target]
    if source_family != target_family:
        raise UnitError(
            f"cannot convert {from_uom!r} to {to_uom!r}: different families "
            f"({source_family} vs {target_family}); a declared conversion factor is required"
        )
    return quantity * source_factor / target_factor


def same_family(left: str, right: str) -> bool:
    try:
        return family(left) == family(right)
    except UnitError:
        return False


@dataclass(frozen=True)
class DeclaredConversion:
    """A conversion the BOM states directly: `base_quantity` of the finished good
    consumes `component_quantity` of the component."""

    finished_uom: str
    component_uom: str
    base_quantity: float
    component_quantity: float

    @property
    def cross_family(self) -> bool:
        return not same_family(self.finished_uom, self.component_uom)

    def per_finished_unit(self) -> float:
        if self.base_quantity <= 0:
            raise UnitError("BOM base quantity must be greater than zero to derive a factor")
        return self.component_quantity / self.base_quantity

    def describe(self) -> str:
        factor = self.per_finished_unit()
        kind = "declared cross-family" if self.cross_family else "same-family"
        return (
            f"{factor:.6g} {self.component_uom} per 1 {self.finished_uom} "
            f"({kind}, from {self.component_quantity:g} {self.component_uom} per "
            f"{self.base_quantity:g} {self.finished_uom})"
        )


def resolve(uom: Optional[str], default: str) -> str:
    """Use the stated unit, else the default the caller is assuming."""
    return canonical(uom) if uom else canonical(default)
