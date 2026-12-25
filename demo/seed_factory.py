"""Validate the fictional demo seed with the real validation engine.

This used to be a key-presence checker that printed a hardcoded plan whatever
the data said. It is now a thin wrapper: it runs the same 33-rule engine as
``validation/`` over ``factory_seed.json``, refuses a seed that is not marked
synthetic or that fails validation, and prints the ERPNext import plan derived
from the seed itself. No network, no database, no records created.

    python demo/seed_factory.py            # from the repository root
    python demo/seed_factory.py other.json # validate a different seed file
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional, Sequence

DEMO_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEMO_DIR.parent
# The engine lives in validation/; make the wrapper work from a bare checkout
# without installing anything.
sys.path.insert(0, str(REPO_ROOT / "validation"))

from erp_validation.engine import LoadError, load_seed, run_rules  # noqa: E402
from erp_validation.erpnext_import import plan_import  # noqa: E402
from erp_validation.findings import ERROR, WARN  # noqa: E402
from erp_validation.report import render  # noqa: E402


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    seed_path = Path(args[0]) if args else DEMO_DIR / "factory_seed.json"

    try:
        raw = json.loads(seed_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAIL: cannot read seed {seed_path}: {exc}", file=sys.stderr)
        return 2
    if "SYNTHETIC" not in str(raw.get("classification", "")):
        print("Refusing a seed that is not marked synthetic.", file=sys.stderr)
        return 1

    try:
        seed = load_seed(seed_path)
    except LoadError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    result = run_rules(seed)
    errors = [f for f in result.findings if f.severity == ERROR]
    warnings = [f for f in result.findings if f.severity == WARN]
    print(render(result))
    if errors:
        print(
            f"Seed failed validation with {len(errors)} error(s); not importable.",
            file=sys.stderr,
        )
        return 1

    steps = plan_import(seed)
    print(f"Validated: {raw.get('dataset', seed_path.name)}")
    print(
        f"Validation: PASS ({len(errors)} errors, {len(warnings)} warnings, "
        f"{len(result.rules_run)} rules)"
    )
    print("Mode: OFFLINE DRY RUN — no records will be created")
    print(f"Planned ERPNext records ({len(steps)}, in dependency order):")
    for step in steps:
        print(f"  - {step.doctype}: {step.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
