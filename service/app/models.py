"""SQLAlchemy models mirroring the seed's structure.

One table per section and per repeated sub-record of ``demo/factory_seed.json``.
The mapping is checked by ``tests/test_models.py``, which fails if a section of
the seed has no table here, so the schema cannot drift away from the data it is
generated from.

Seed section -> table
    dataset                       dataset
    company                       company
    warehouses[]                  warehouse
    workstations[]                workstation
    items[]                       item
    routing + operations[]        routing, routing_operation
    bom + materials[]             bom, bom_material
    commercial_flow.customer      customer
    commercial_flow.quotation     quotation
    commercial_flow.sales_order   sales_order
    production_flow.material_request  material_request
    production_flow.work_order    work_order
    production_flow.quality_checkpoint (+ criteria[], measurements[])  quality_checkpoint, qc_criterion, qc_measurement
    production_flow.delivery_note delivery_note
    controls.roles[]              control_role
    controls.posting_policy       control
"""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import Date, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Dataset(Base):
    __tablename__ = "dataset"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    classification: Mapped[str] = mapped_column(String(200))
    generated_for: Mapped[str] = mapped_column(String(200))


class Company(Base):
    __tablename__ = "company"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    currency: Mapped[str] = mapped_column(String(3))
    fiscal_year: Mapped[int] = mapped_column(Integer)


class Warehouse(Base):
    __tablename__ = "warehouse"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    type: Mapped[str] = mapped_column(String(40))


class Workstation(Base):
    __tablename__ = "workstation"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(String(200), default="")
    minutes_per_day: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class Item(Base):
    __tablename__ = "item"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    group: Mapped[str] = mapped_column("item_group", String(60))
    uom: Mapped[str] = mapped_column(String(20))
    reorder_level: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    standard_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    on_hand: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class Routing(Base):
    __tablename__ = "routing"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    operations: Mapped[List["RoutingOperation"]] = relationship(
        back_populates="routing", cascade="all, delete-orphan", order_by="RoutingOperation.sequence"
    )


class RoutingOperation(Base):
    __tablename__ = "routing_operation"
    __table_args__ = (UniqueConstraint("routing_id", "sequence", name="uq_routing_sequence"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    routing_id: Mapped[int] = mapped_column(ForeignKey("routing.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column(Integer)
    operation: Mapped[str] = mapped_column(String(120))
    workstation_id: Mapped[int] = mapped_column(ForeignKey("workstation.id"))
    minutes_per_1000: Mapped[float] = mapped_column(Float)

    routing: Mapped[Routing] = relationship(back_populates="operations")
    workstation: Mapped[Workstation] = relationship()


class Bom(Base):
    __tablename__ = "bom"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    finished_item_id: Mapped[int] = mapped_column(ForeignKey("item.id"))
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    scrap_percent: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    materials: Mapped[List["BomMaterial"]] = relationship(
        back_populates="bom", cascade="all, delete-orphan", order_by="BomMaterial.id"
    )

    finished_item: Mapped[Item] = relationship()


class BomMaterial(Base):
    __tablename__ = "bom_material"
    __table_args__ = (UniqueConstraint("bom_id", "item_id", name="uq_bom_material"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    bom_id: Mapped[int] = mapped_column(ForeignKey("bom.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("item.id"))
    quantity: Mapped[float] = mapped_column(Float)

    bom: Mapped[Bom] = relationship(back_populates="materials")
    item: Mapped[Item] = relationship()


class Customer(Base):
    __tablename__ = "customer"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    territory: Mapped[str] = mapped_column(String(120))


class Quotation(Base):
    __tablename__ = "quotation"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    date: Mapped[date] = mapped_column(Date)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customer.id"), nullable=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("item.id"))
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    rate: Mapped[float] = mapped_column(Float)

    customer: Mapped[Optional[Customer]] = relationship()
    item: Mapped[Item] = relationship()


class SalesOrder(Base):
    __tablename__ = "sales_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    order_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    quotation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("quotation.id"), nullable=True)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customer.id"), nullable=True)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item.id"), nullable=True)
    delivery_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    quotation: Mapped[Optional[Quotation]] = relationship()
    customer: Mapped[Optional[Customer]] = relationship()
    item: Mapped[Optional[Item]] = relationship()


class MaterialRequest(Base):
    __tablename__ = "material_request"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    purpose: Mapped[str] = mapped_column(String(60))
    sales_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sales_order.id"), nullable=True)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item.id"), nullable=True)
    bom_id: Mapped[Optional[int]] = mapped_column(ForeignKey("bom.id"), nullable=True)
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    sales_order: Mapped[Optional[SalesOrder]] = relationship()
    item: Mapped[Optional[Item]] = relationship()
    bom: Mapped[Optional[Bom]] = relationship()


class WorkOrder(Base):
    __tablename__ = "work_order"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    material_request_id: Mapped[Optional[int]] = mapped_column(ForeignKey("material_request.id"), nullable=True)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item.id"), nullable=True)
    bom_id: Mapped[Optional[int]] = mapped_column(ForeignKey("bom.id"), nullable=True)
    routing_id: Mapped[Optional[int]] = mapped_column(ForeignKey("routing.id"), nullable=True)
    planned_start: Mapped[date] = mapped_column(Date)
    planned_end: Mapped[date] = mapped_column(Date)
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    material_request: Mapped[Optional[MaterialRequest]] = relationship()
    item: Mapped[Optional[Item]] = relationship()
    bom: Mapped[Optional[Bom]] = relationship()
    routing: Mapped[Optional[Routing]] = relationship()


class QualityCheckpoint(Base):
    __tablename__ = "quality_checkpoint"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    work_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("work_order.id"), nullable=True)
    outcome: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    result: Mapped[str] = mapped_column(String(200), default="")
    inspector: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    #: stored as ISO 8601 text so the offset survives both SQLite and Postgres
    checked_at_iso: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    rejected_quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    work_order: Mapped[Optional[WorkOrder]] = relationship()
    criteria: Mapped[List["QCCriterion"]] = relationship(
        back_populates="checkpoint", cascade="all, delete-orphan", order_by="QCCriterion.position"
    )
    measurements: Mapped[List["QCMeasurement"]] = relationship(
        back_populates="checkpoint", cascade="all, delete-orphan", order_by="QCMeasurement.id"
    )


class QCCriterion(Base):
    __tablename__ = "qc_criterion"
    __table_args__ = (UniqueConstraint("checkpoint_id", "position", name="uq_qc_criterion"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    checkpoint_id: Mapped[int] = mapped_column(ForeignKey("quality_checkpoint.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    criterion: Mapped[str] = mapped_column(String(120))

    checkpoint: Mapped[QualityCheckpoint] = relationship(back_populates="criteria")


class QCMeasurement(Base):
    __tablename__ = "qc_measurement"

    id: Mapped[int] = mapped_column(primary_key=True)
    checkpoint_id: Mapped[int] = mapped_column(ForeignKey("quality_checkpoint.id", ondelete="CASCADE"))
    criterion: Mapped[str] = mapped_column(String(120))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    limit_value: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)

    checkpoint: Mapped[QualityCheckpoint] = relationship(back_populates="measurements")


class DeliveryNote(Base):
    __tablename__ = "delivery_note"

    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(String(60), unique=True)
    work_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("work_order.id"), nullable=True)
    sales_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sales_order.id"), nullable=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouse.id"))
    posting_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    quantity: Mapped[float] = mapped_column(Float)
    uom: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    work_order: Mapped[Optional[WorkOrder]] = relationship()
    sales_order: Mapped[Optional[SalesOrder]] = relationship()
    warehouse: Mapped[Warehouse] = relationship()


class Control(Base):
    __tablename__ = "control"

    id: Mapped[int] = mapped_column(primary_key=True)
    posting_policy: Mapped[str] = mapped_column(String(300))
    roles: Mapped[List["ControlRole"]] = relationship(
        back_populates="control", cascade="all, delete-orphan", order_by="ControlRole.position"
    )


class ControlRole(Base):
    __tablename__ = "control_role"
    __table_args__ = (UniqueConstraint("control_id", "position", name="uq_control_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    control_id: Mapped[int] = mapped_column(ForeignKey("control.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))

    control: Mapped[Control] = relationship(back_populates="roles")
