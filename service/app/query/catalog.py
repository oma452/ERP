"""A small snapshot of the names and quantities a question can mention.

Used to resolve words in a question ("film", "the delivery note") into the codes
the database actually holds, and to derive the numbers every quantity answer
depends on: the batch count, the production quantity, the working days in the
work-order window and the calendar the engine would judge it against. All of it
comes from ``erp_validation``, the same code the validation report uses, so the
query layer and the report cannot drift apart by a batch or a day.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from erp_validation.calendar import single_shift
from erp_validation.quantities import batch_count, production_quantity
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models


@dataclass(frozen=True)
class Catalog:
    items: Tuple[Tuple[str, str, str], ...] = ()       # code, name, group
    warehouses: Tuple[Tuple[str, str], ...] = ()      # name, type
    workstations: Tuple[Tuple[str, str], ...] = ()    # name, description
    documents: Tuple[Tuple[str, str], ...] = ()       # doc_type, reference
    criteria: Tuple[str, ...] = ()                    # QC criteria
    operations: Tuple[str, ...] = ()                  # routing operation names
    order_quantity: float = 0.0                       # what the sales order asks for
    bom_quantity: float = 0.0                         # the BOM's base quantity
    quoted_item: str = ""                             # the item the quotation prices
    finished_item: str = ""                           # the item the BOM builds
    components: Tuple[str, ...] = ()                  # the items the BOM consumes
    working_days: int = 0                             # working days in the work-order window
    calendar_minutes: float = 0.0                     # productive minutes per day, per station

    @classmethod
    def load(cls, session: Session) -> "Catalog":
        item_rows = session.execute(
            select(models.Item.id, models.Item.code, models.Item.name, models.Item.group).order_by(models.Item.id)
        ).all()
        items = tuple((code, name, group) for _id, code, name, group in item_rows)
        code_by_id = {row_id: code for row_id, code, _name, _group in item_rows}
        component_ids = {
            row[0] for row in session.execute(select(models.BomMaterial.item_id)).all()
        }
        components = tuple(code for row_id, code in code_by_id.items() if row_id in component_ids)
        warehouses = tuple(
            (row.name, row.type)
            for row in session.execute(select(models.Warehouse).order_by(models.Warehouse.id)).scalars()
        )
        workstations = tuple(
            (row.name, row.description or "")
            for row in session.execute(select(models.Workstation).order_by(models.Workstation.id)).scalars()
        )
        documents: List[Tuple[str, str]] = []
        order_quantity = 0.0
        window = None
        for doc_type, model in (
            ("quotation", models.Quotation),
            ("sales order", models.SalesOrder),
            ("material request", models.MaterialRequest),
            ("work order", models.WorkOrder),
            ("quality checkpoint", models.QualityCheckpoint),
            ("delivery note", models.DeliveryNote),
        ):
            row = session.execute(select(model).order_by(model.id).limit(1)).scalar_one_or_none()
            if row is not None:
                documents.append((doc_type, row.reference))
                if doc_type == "sales order":
                    # the same row the document list already reads
                    order_quantity = float(row.quantity)
                elif doc_type == "work order":
                    window = (row.planned_start, row.planned_end)
        criteria = tuple(
            row.criterion
            for row in session.execute(select(models.QCCriterion).order_by(models.QCCriterion.position)).scalars()
        )
        operations = tuple(
            row.operation
            for row in session.execute(select(models.RoutingOperation).order_by(models.RoutingOperation.sequence)).scalars()
        )
        bom = session.execute(select(models.Bom).order_by(models.Bom.id).limit(1)).scalar_one_or_none()
        quoted = session.execute(
            select(models.Item.code)
            .join(models.Quotation, models.Quotation.item_id == models.Item.id)
            .order_by(models.Quotation.id)
            .limit(1)
        ).scalar_one_or_none()

        # the calendar the engine would judge this plan against when none is given
        calendar = single_shift()
        working_days = len(calendar.working_days_between(*window)) if window else 0

        return cls(
            items=items,
            warehouses=warehouses,
            workstations=workstations,
            documents=tuple(documents),
            criteria=criteria,
            operations=operations,
            order_quantity=order_quantity,
            bom_quantity=float(bom.quantity) if bom is not None else 0.0,
            quoted_item=quoted or "",
            finished_item=code_by_id.get(bom.finished_item_id, "") if bom is not None else "",
            components=components,
            working_days=working_days,
            calendar_minutes=calendar.minutes_per_day,
        )

    # -- quantities ---------------------------------------------------------

    @property
    def batches(self) -> int:
        """Whole BOM batches for the order, by the engine's own arithmetic."""
        return batch_count(self.order_quantity, self.bom_quantity)

    @property
    def planned_quantity(self) -> float:
        """What the plan builds: the order rounded up to whole batches."""
        return production_quantity(self.order_quantity, self.bom_quantity)

    def batches_for(self, quantity: float) -> int:
        return batch_count(quantity, self.bom_quantity)

    def planned_quantity_for(self, quantity: float) -> float:
        return production_quantity(quantity, self.bom_quantity)

    # -- slot resolution ----------------------------------------------------

    def find_item(self, question: str) -> Tuple[str, str]:
        """Return (item_code, matched_term); code is empty when nothing matched."""
        lowered = question.lower()
        best: Tuple[int, str, str] = (0, "", "")
        for code, name, _group in self.items:
            if code.lower() in lowered:
                return code, code
            tokens = [token for token in name.lower().split() if len(token) > 2]
            hits = sum(1 for token in tokens if token in lowered)
            if hits > best[0]:
                best = (hits, code, " ".join(tokens[:2]))
        return (best[1], best[2]) if best[0] else ("", "")

    def find_all_items(self, question: str) -> Tuple[str, ...]:
        """Every item the question plausibly names, so a caller can tell one from several."""
        lowered = question.lower()
        hits: List[str] = []
        for code, name, _group in self.items:
            if code.lower() in lowered:
                hits.append(code)
                continue
            tokens = [token for token in name.lower().split() if len(token) > 2]
            if any(token in lowered for token in tokens):
                hits.append(code)
        return tuple(hits)

    def find_warehouse(self, question: str) -> Tuple[str, str]:
        lowered = question.lower()
        for name, kind in self.warehouses:
            if name.lower() in lowered or kind.lower() in lowered:
                return name, kind
        return "", ""

    def find_criterion(self, question: str) -> str:
        lowered = question.lower()
        for criterion in self.criteria:
            if criterion.lower() in lowered:
                return criterion
        return ""

    def find_operation(self, question: str) -> str:
        lowered = question.lower()
        for operation in self.operations:
            words = [word for word in operation.lower().split() if len(word) > 3]
            if operation.lower() in lowered or any(word in lowered for word in words):
                return operation
        return ""

    def find_workstation(self, question: str) -> str:
        lowered = question.lower()
        words = [word for word in lowered.replace("?", " ").split() if len(word) >= 4]
        for name, description in self.workstations:
            if name.lower() in lowered:
                return name
            for token in (description or "").lower().split():
                if len(token) < 5:
                    continue
                stem = token[:6]
                if any(word.startswith(stem) or stem.startswith(word[:6]) for word in words if word):
                    return name
        return ""

    def document_references(self) -> Dict[str, str]:
        return {doc_type: reference for doc_type, reference in self.documents}
