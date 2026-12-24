"""Shared fixtures.

The repository fixture (`demo/factory_seed.json`) is never modified. Tests that
need a rule to pass use `baseline()`, an in-memory repair of the same seed with
the missing master data filled in and a double shift declared; each failure test
then breaks exactly one thing in that baseline.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
from erp_validation.calendar import double_shift
from erp_validation.context import Config
from erp_validation.engine import load_seed, run_rules

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = PACKAGE_ROOT / "fixtures" / "factory_seed.json"
REPO_FIXTURE = PACKAGE_ROOT.parent / "demo" / "factory_seed.json"


def seed_path() -> Path:
    """The original seed snapshot, kept unchanged as the regression fixture."""
    return FIXTURE


def corrected_seed_path() -> Path:
    """The corrected repository seed that ships in demo/."""
    return REPO_FIXTURE


def raw_seed() -> Dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def baseline() -> Dict[str, Any]:
    """The seed repaired so every rule can pass.

    This is a test scaffold, not a proposed edit to the demo data: it adds the
    workstation master, the inspection evidence, the document back-references and
    the stock levels that the real seed omits, and raises the reorder levels so a
    single order does not trip them.
    """
    data = raw_seed()

    data["workstations"] = [
        {"name": "PRN-01", "description": "Flexographic printer", "minutes_per_day": 960},
        {"name": "CVR-02", "description": "Pouch converter", "minutes_per_day": 960},
        {"name": "QC-01", "description": "Inspection bench", "minutes_per_day": 960},
    ]
    for item in data["items"]:
        if item["code"] == "RM-FLM-030":
            item["on_hand"] = 2000.0
            item["reorder_level"] = 700
        elif item["code"] == "RM-INK-BLK":
            item["on_hand"] = 50.0
            item["reorder_level"] = 20
        else:
            item["on_hand"] = 0.0

    data["bom"]["uom"] = "Nos"
    data["bom"]["scrap_percent"] = 0.0

    flow = data["commercial_flow"]
    flow["quotation"]["customer"] = "CUST-DEMO-01"
    flow["quotation"]["uom"] = "Nos"
    flow["sales_order"].update(
        {
            "item": "FG-POUCH-500",
            "customer": "CUST-DEMO-01",
            "quotation": flow["quotation"]["reference"],
            "order_date": "2026-09-15",
            "uom": "Nos",
        }
    )

    production = data["production_flow"]
    production["material_request"].update(
        {
            "item": "FG-POUCH-500",
            "sales_order": flow["sales_order"]["reference"],
            "bom": data["bom"]["name"],
            "uom": "Nos",
        }
    )
    production["work_order"].update(
        {
            "item": "FG-POUCH-500",
            "material_request": production["material_request"]["reference"],
            "routing": data["routing"]["name"],
            "bom": data["bom"]["name"],
            "uom": "Nos",
        }
    )
    production["quality_checkpoint"].update(
        {
            "outcome": "PASS",
            "result": "PASS",
            "inspector": "QC Inspector",
            "checked_at": "2026-09-23T10:00:00+02:00",
            "work_order": production["work_order"]["reference"],
            "rejected_quantity": 0,
            "measurements": [
                {"criterion": "seal integrity", "value": 12.0, "unit": "N/15mm", "limit": ">= 8"},
                {"criterion": "print registration", "value": 0.2, "unit": "mm", "limit": "<= 0.5"},
                {"criterion": "net count", "value": 12000, "unit": "Nos", "limit": "= 12000"},
            ],
        }
    )
    production["delivery_note"].update(
        {
            "work_order": production["work_order"]["reference"],
            "sales_order": flow["sales_order"]["reference"],
            "posting_date": "2026-09-24",
            "uom": "Nos",
        }
    )
    return data


def write_seed(tmp_path: Path, data: Dict[str, Any], name: str = "seed.json") -> Path:
    target = tmp_path / name
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def run(data: Dict[str, Any], config: Optional[Config] = None, tmp_path: Optional[Path] = None):
    """Parse and validate an in-memory seed."""
    if tmp_path is None:
        import tempfile

        tmp_path = Path(tempfile.mkdtemp())
    path = write_seed(tmp_path, data)
    return run_rules(load_seed(path), config or Config())


def errors_for(result, rule_id: str):
    return [finding for finding in result.findings.errors if finding.rule == rule_id]


def warnings_for(result, rule_id: str):
    return [finding for finding in result.findings.warnings if finding.rule == rule_id]


@pytest.fixture()
def repo_seed_path() -> Path:
    return seed_path()


@pytest.fixture()
def clean_config() -> Config:
    return Config(calendar=double_shift())


@pytest.fixture()
def baseline_data() -> Dict[str, Any]:
    return baseline()


@pytest.fixture()
def raw_data() -> Dict[str, Any]:
    return raw_seed()


@pytest.fixture()
def tmp_seed(tmp_path: Path):
    def _write(data: Dict[str, Any]) -> Path:
        return write_seed(tmp_path, data)

    return _write
