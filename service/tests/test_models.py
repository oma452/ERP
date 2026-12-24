"""The schema must cover every section of the seed it is generated from."""
from __future__ import annotations

from app import models

EXPECTED = {
    "dataset": "dataset",
    "company": "company",
    "warehouses": "warehouse",
    "workstations": "workstation",
    "items": "item",
    "routing": "routing",
    "routing.operations": "routing_operation",
    "bom": "bom",
    "bom.materials": "bom_material",
    "commercial_flow.customer": "customer",
    "commercial_flow.quotation": "quotation",
    "commercial_flow.sales_order": "sales_order",
    "production_flow.material_request": "material_request",
    "production_flow.work_order": "work_order",
    "production_flow.quality_checkpoint": "quality_checkpoint",
    "production_flow.quality_checkpoint.criteria": "qc_criterion",
    "production_flow.quality_checkpoint.measurements": "qc_measurement",
    "production_flow.delivery_note": "delivery_note",
    "controls": "control",
    "controls.roles": "control_role",
}


def test_every_seed_section_has_a_table():
    tables = set(models.Base.metadata.tables)
    missing = {section: table for section, table in EXPECTED.items() if table not in tables}
    assert missing == {}


def test_no_table_is_unmapped():
    mapped = {table for table in models.Base.metadata.tables.values()}
    assert len(mapped) == len(EXPECTED)


def test_seed_keys_are_all_covered(seed_payload):
    """Every top-level key in the seed file is accounted for by a table."""
    covered = {section.split(".")[0] for section in EXPECTED}
    # classification and generated_for are columns of the dataset table
    assert set(seed_payload) - {"classification", "generated_for"} == covered
    dataset_columns = set(models.Dataset.__table__.columns.keys())
    assert {"classification", "generated_for"} <= dataset_columns


def test_nested_records_are_covered(seed_payload):
    for key in ("routing", "bom", "commercial_flow", "production_flow", "controls"):
        assert f"{key}." in " ".join(EXPECTED) or key in EXPECTED
    assert "operations" in seed_payload["routing"]
    assert "materials" in seed_payload["bom"]
    assert "measurements" in seed_payload["production_flow"]["quality_checkpoint"]
    assert "criteria" in seed_payload["production_flow"]["quality_checkpoint"]
    assert "roles" in seed_payload["controls"]


def test_quality_timestamp_survives_as_text():
    column = models.QualityCheckpoint.__table__.columns["checked_at_iso"]
    assert column.type.python_type is str
