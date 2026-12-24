"""The typed models must reject structurally wrong seeds with a useful path."""
from __future__ import annotations

import copy

import pytest
from erp_validation.models import Seed, SeedError


def test_repository_seed_parses_into_every_section(raw_data):
    seed = Seed.parse(raw_data)
    assert seed.dataset == "Shibl Factory Demonstrator"
    assert [warehouse.name for warehouse in seed.warehouses] == ["RAW - SHD", "WIP - SHD", "FG - SHD"]
    assert [item.code for item in seed.items] == ["RM-FLM-030", "RM-INK-BLK", "FG-POUCH-500"]
    assert seed.routing.name == "RT-POUCH-01"
    assert [operation.workstation for operation in seed.routing.operations] == ["PRN-01", "CVR-02", "QC-01"]
    assert seed.bom.finished_item == "FG-POUCH-500"
    assert [line.item for line in seed.bom.materials] == ["RM-FLM-030", "RM-INK-BLK"]
    assert seed.commercial_flow.customer.code == "CUST-DEMO-01"
    assert seed.commercial_flow.quotation.quantity == 12000
    assert seed.commercial_flow.sales_order.delivery_date.isoformat() == "2026-09-28"
    assert seed.production_flow.work_order.planned_start.isoformat() == "2026-09-21"
    assert seed.production_flow.quality_checkpoint.criteria == ("seal integrity", "print registration", "net count")
    assert seed.production_flow.delivery_note.warehouse == "FG - SHD"
    assert seed.controls.roles[0] == "Sales Coordinator"
    assert seed.workstations == ()


def test_missing_section_is_named(raw_data):
    broken = copy.deepcopy(raw_data)
    del broken["production_flow"]
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert "production_flow" in str(excinfo.value)


def test_wrong_type_reports_the_json_path(raw_data):
    broken = copy.deepcopy(raw_data)
    broken["bom"]["quantity"] = "1000"
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert excinfo.value.path == "bom.quantity"
    assert "expected a number" in str(excinfo.value)


def test_malformed_date_is_rejected(raw_data):
    broken = copy.deepcopy(raw_data)
    broken["commercial_flow"]["quotation"]["date"] = "14/09/2026"
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert excinfo.value.path == "commercial_flow.quotation.date"
    assert "ISO date" in str(excinfo.value)


def test_reference_with_surrounding_space_is_rejected(raw_data):
    broken = copy.deepcopy(raw_data)
    broken["items"][0]["code"] = " RM-FLM-030"
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert "whitespace" in str(excinfo.value)


def test_empty_reference_is_rejected(raw_data):
    broken = copy.deepcopy(raw_data)
    broken["production_flow"]["delivery_note"]["reference"] = "   "
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert excinfo.value.path == "production_flow.delivery_note.reference"


def test_unknown_extra_fields_are_tolerated(raw_data):
    extended = copy.deepcopy(raw_data)
    extended["notes_for_reviewer"] = "ignored"
    extended["items"][0]["hsn_code"] = "3920"
    seed = Seed.parse(extended)
    assert seed.items[0].code == "RM-FLM-030"


def test_fiscal_year_must_be_a_number(raw_data):
    broken = copy.deepcopy(raw_data)
    broken["company"]["fiscal_year"] = "twenty twenty six"
    with pytest.raises(SeedError) as excinfo:
        Seed.parse(broken)
    assert excinfo.value.path == "company.fiscal_year"
