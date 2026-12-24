"""The service serves one document of each type, and says so.

Every derived endpoint reads the first row of each document table and the query
layer reads ``SELECT quantity, uom FROM sales_order``. That is correct for a seed
with one of each and silently wrong for a database with two, so a database that
holds two is refused instead of half-answered.
"""
from __future__ import annotations

from app import models
from app.repository import DocumentCardinalityError, check_single_documents
from sqlalchemy import select


def _add_second_sales_order(database) -> None:
    session = database.session()
    try:
        first = session.execute(select(models.SalesOrder)).scalars().first()
        session.add(
            models.SalesOrder(
                reference="SO-DEMO-2609-02",
                delivery_date=first.delivery_date,
                customer_id=first.customer_id,
                item_id=first.item_id,
                quotation_id=first.quotation_id,
                quantity=24000.0,
                uom=first.uom,
                order_date=first.order_date,
            )
        )
        session.commit()
    finally:
        session.close()


def test_a_seeded_database_passes_the_check(seeded_session):
    check_single_documents(seeded_session)  # does not raise


def test_a_second_sales_order_is_a_shape_error(seeded_session):
    first = seeded_session.execute(select(models.SalesOrder)).scalars().first()
    seeded_session.add(
        models.SalesOrder(
            reference="SO-DEMO-2609-02",
            delivery_date=first.delivery_date,
            customer_id=first.customer_id,
            item_id=first.item_id,
            quotation_id=first.quotation_id,
            quantity=24000.0,
            uom=first.uom,
            order_date=first.order_date,
        )
    )
    seeded_session.commit()
    try:
        check_single_documents(seeded_session)
    except DocumentCardinalityError as exc:
        assert "2 sales orders" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("two sales orders should not pass the shape check")


def test_the_api_refuses_to_validate_two_sales_orders(client, database):
    _add_second_sales_order(database)
    response = client.get("/validation")
    assert response.status_code == 503
    assert "exactly one document of each type" in response.json()["detail"]


def test_the_query_layer_refuses_two_sales_orders_rather_than_picking_one(client, database):
    _add_second_sales_order(database)
    body = client.post("/query", json={"question": "how many units did we order"}).json()
    assert body["refused"] is True
    assert body["sql"] is None
    assert "exactly one document of each type" in body["reason"]


def test_the_document_endpoints_refuse_too(client, database):
    _add_second_sales_order(database)
    assert client.get("/documents").status_code == 503
    assert client.get("/capacity").status_code == 503
