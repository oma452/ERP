"""Validate the fictional Shibl demo seed and print an offline import plan.

This program deliberately has no network, database, or ERPNext dependency.
"""
from __future__ import annotations

import json
from pathlib import Path

SEED = Path(__file__).with_name("factory_seed.json")
REQUIRED = ("company", "warehouses", "items", "routing", "bom", "commercial_flow", "production_flow")


def main() -> None:
    data = json.loads(SEED.read_text(encoding="utf-8"))
    missing = [key for key in REQUIRED if key not in data]
    if missing:
        raise SystemExit(f"Invalid demo seed; missing: {', '.join(missing)}")
    if "SYNTHETIC" not in data.get("classification", ""):
        raise SystemExit("Refusing a seed that is not marked synthetic.")

    print(f"Validated: {data['dataset']}")
    print("Mode: OFFLINE DRY RUN — no records will be created")
    print("Planned sequence:")
    for step in ("Company context", "Warehouses", "Items", "Routing and BOM", "Customer and quotation", "Sales order", "Material request", "Work order", "QC checkpoint", "Delivery note"):
        print(f"  - {step}")
    print(f"Representative order: {data['commercial_flow']['sales_order']['reference']}")


if __name__ == "__main__":
    main()
