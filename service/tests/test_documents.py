"""The six document endpoints."""
from __future__ import annotations

from app import models
from sqlalchemy import delete


def test_document_index_lists_the_whole_chain(client):
    body = client.get("/documents").json()
    assert body["count"] == 6
    assert [entry["type"] for entry in body["documents"]] == [
        "quotation",
        "sales-order",
        "material-request",
        "work-order",
        "quality-checkpoint",
        "delivery-note",
    ]
    quantities = {entry["type"]: entry["quantity"] for entry in body["documents"]}
    assert quantities["quotation"] == 12000
    assert quantities["work-order"] == 12000
    assert quantities["quality-checkpoint"] == 0  # a checkpoint has no quantity of its own
    references = [entry["reference"] for entry in body["documents"]]
    assert references[0] == "QTN-DEMO-2609-01"
    assert references[-1] == "DN-DEMO-2609-01"


def test_quotation_document(client):
    body = client.get("/documents/quotation").json()
    assert body["reference"] == "QTN-DEMO-2609-01"
    assert body["date"] == "2026-09-14"
    assert body["customer"]["code"] == "CUST-DEMO-01"
    assert body["item"]["code"] == "FG-POUCH-500"
    assert body["rate"] == {"amount": 6.2, "currency": "EGP"}
    assert body["extended_value"] == {"amount": 74400.0, "currency": "EGP"}
    assert body["next_document"] == "SO-DEMO-2609-01"


def test_sales_order_document(client):
    body = client.get("/documents/sales-order").json()
    assert body["reference"] == "SO-DEMO-2609-01"
    assert body["order_date"] == "2026-09-15"
    assert body["delivery_date"] == "2026-09-28"
    assert body["quotation"] == "QTN-DEMO-2609-01"
    assert body["next_document"] == "MR-DEMO-2609-01"


def test_material_request_document(client):
    body = client.get("/documents/material-request").json()
    assert body["purpose"] == "Manufacture"
    assert body["sales_order"] == "SO-DEMO-2609-01"
    assert body["bom"] == "BOM-FG-POUCH-500-001"
    assert body["next_document"] == "WO-DEMO-2609-01"


def test_work_order_document_carries_the_route(client):
    body = client.get("/documents/work-order").json()
    assert body["routing"] == "RT-POUCH-01"
    assert body["planned_start"] == "2026-09-21"
    assert body["planned_end"] == "2026-09-23"
    assert [operation["workstation"] for operation in body["operations"]] == ["PRN-01", "CVR-02", "QC-01"]
    assert [operation["minutes_per_1000"] for operation in body["operations"]] == [38.0, 44.0, 12.0]


def test_quality_checkpoint_document_is_evidence(client):
    body = client.get("/documents/quality-checkpoint").json()
    assert body["outcome"] == "PASS"
    assert body["inspector"] == "QC Inspector"
    assert body["checked_at"] == "2026-09-24T09:30:00+02:00"
    assert body["criteria"] == ["seal integrity", "print registration", "net count"]
    assert len(body["measurements"]) == 3
    assert body["measurements"][0] == {
        "criterion": "seal integrity",
        "value": 12.0,
        "unit": "N/15mm",
        "limit": ">= 8",
    }


def test_delivery_note_document(client):
    body = client.get("/documents/delivery-note").json()
    assert body["warehouse"] == {"name": "FG - SHD", "type": "Finished Goods"}
    assert body["posting_date"] == "2026-09-25"
    assert body["work_order"] == "WO-DEMO-2609-01"
    assert body["next_document"] is None


def test_unknown_document_type_is_404(client):
    response = client.get("/documents/packing-list")
    assert response.status_code == 404
    assert "unknown document type" in response.json()["detail"]


def test_missing_document_is_404(client, database):
    session = database.session()
    session.execute(delete(models.DeliveryNote))
    session.commit()
    session.close()
    response = client.get("/documents/delivery-note")
    assert response.status_code == 404
    assert "no delivery-note document is loaded" in response.json()["detail"]
