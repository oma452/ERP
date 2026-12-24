"""One deliberately corrupted seed per rule.

Every rule in the registry has a mutation below that makes it fail. The last
test asserts the table covers the whole registry, so a new rule without a
corrupted seed fails the suite.
"""
from __future__ import annotations

import copy

import pytest
from conftest import baseline, run
from erp_validation.calendar import double_shift
from erp_validation.context import Config
from erp_validation.rules import RULES

BASE = Config(calendar=double_shift())


def _drop_stations(data):
    data["workstations"] = []


def _quotation_day(data):
    data["commercial_flow"]["quotation"]["date"] = "2025-09-14"


def _weekend_start(data):
    data["production_flow"]["work_order"]["planned_start"] = "2026-09-26"
    data["production_flow"]["work_order"]["planned_end"] = "2026-09-29"


def _order(data, quantity):
    for document in (
        data["commercial_flow"]["quotation"],
        data["commercial_flow"]["sales_order"],
        data["production_flow"]["material_request"],
        data["production_flow"]["work_order"],
        data["production_flow"]["delivery_note"],
    ):
        document["quantity"] = quantity
    return data


def _station_capacity(data, name, minutes):
    for station in data["workstations"]:
        if station["name"] == name:
            station["minutes_per_day"] = minutes
    return data


CORRUPTIONS = {
    "SEED-001": (lambda d: d.__setitem__("classification", "OPERATIONAL DATA - DO NOT SHARE"), BASE),
    "SEED-002": (lambda d: d["company"].__setitem__("currency", "EGPOUND"), BASE),
    "SEED-003": (lambda d: d["production_flow"]["delivery_note"].__setitem__("reference", "WO-DEMO-2609-01"), BASE),
    "SEED-004": (lambda d: d["controls"].__setitem__("roles", ["Sales Coordinator", "QC Inspector"]), BASE),
    "REF-001": (lambda d: d["bom"]["materials"][0].__setitem__("item", "RM-FLM-999"), BASE),
    "REF-002": (lambda d: d["production_flow"]["delivery_note"].__setitem__("warehouse", "FG - CAI"), BASE),
    "REF-003": (_drop_stations, BASE),
    "REF-004": (lambda d: d["production_flow"]["work_order"].__setitem__("routing", "RT-POUCH-99"), BASE),
    "REF-005": (lambda d: d["production_flow"]["work_order"].__setitem__("bom", "BOM-999"), BASE),
    "REF-006": (lambda d: d["production_flow"]["material_request"].__setitem__("sales_order", "SO-DEMO-2608-99"), BASE),
    "REF-007": (lambda d: d["commercial_flow"]["quotation"].__setitem__("customer", "CUST-999"), BASE),
    "REF-008": (lambda d: d["commercial_flow"]["quotation"].__setitem__("item", "RM-FLM-030"), BASE),
    "QTY-001": (lambda d: d["bom"].__setitem__("quantity", 0), BASE),
    "QTY-002": (lambda d: d["commercial_flow"]["sales_order"].__setitem__("quantity", 0), BASE),
    "QTY-003": (lambda d: d["production_flow"]["material_request"].__setitem__("quantity", 10000), BASE),
    "QTY-004": (lambda d: d["production_flow"]["material_request"].__setitem__("purpose", "Purchase"), BASE),
    "QTY-005": (lambda d: d["items"][0].__setitem__("on_hand", 0.0), Config(calendar=double_shift(), assume_zero_stock=True)),
    "QTY-006": (
        lambda d: (
            d["production_flow"]["work_order"].__setitem__("quantity", 9000),
            d["production_flow"]["material_request"].__setitem__("quantity", 9000),
        ),
        Config(calendar=double_shift(), quantity_tolerance=3000),
    ),
    "UOM-001": (lambda d: d["items"][0].__setitem__("uom", "Kgs"), BASE),
    "UOM-002": (lambda d: d["bom"].__setitem__("uom", "KG"), BASE),
    "UOM-003": (lambda d: d["bom"].__setitem__("quantity", 0), BASE),
    "UOM-004": (lambda d: d["commercial_flow"]["sales_order"].__setitem__("uom", "KG"), BASE),
    "CAP-001": (lambda d: d["routing"]["operations"][1].__setitem__("sequence", 10), BASE),
    "CAP-002": (lambda d: d["production_flow"]["work_order"].__setitem__("planned_end", "2026-09-20"), BASE),
    "CAP-003": (lambda d: _station_capacity(_order(d, 24000), "CVR-02", 200), BASE),
    "CAP-004": (lambda d: _station_capacity(d, "CVR-02", 0), BASE),
    "QC-001": (
        lambda d: d["routing"].__setitem__(
            "operations", [op for op in d["routing"]["operations"] if op["operation"] != "Final QC"]
        ),
        BASE,
    ),
    "QC-002": (lambda d: d["production_flow"]["quality_checkpoint"].__setitem__("measurements", []), BASE),
    "QC-003": (lambda d: d["production_flow"]["delivery_note"].__setitem__("posting_date", "2026-09-22"), BASE),
    "DATE-001": (lambda d: d["commercial_flow"]["sales_order"].__setitem__("delivery_date", "2026-09-21"), BASE),
    "DATE-002": (_quotation_day, BASE),
    "DATE-003": (_weekend_start, BASE),
    "COST-001": (lambda d: d["commercial_flow"]["quotation"].__setitem__("rate", 4.0), BASE),
}


@pytest.mark.parametrize("rule_id", sorted(CORRUPTIONS))
def test_corrupted_seed_fails_its_rule(rule_id, tmp_path):
    mutate, config = CORRUPTIONS[rule_id]
    data = copy.deepcopy(baseline())
    mutate(data)
    result = run(data, config, tmp_path)
    statuses = {entry["rule"]: entry["status"] for entry in result.rule_status()}
    # the assertion is that this rule reacted, not that the run failed: strict mode
    # makes any warning a failure, which would pass on an unrelated finding
    assert statuses[rule_id] in ("FAIL", "WARN"), f"{rule_id} did not react to its corrupted seed"


def test_every_registered_rule_has_a_corrupted_seed():
    assert set(CORRUPTIONS) == {rule.id for rule in RULES}
