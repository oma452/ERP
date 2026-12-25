"""Deterministic query planner.

Intent detection is keyword scoring over a fixed set of intents; slot detection
resolves item, warehouse and document mentions against the live catalog. Each
intent owns one parameterised SQL template. Nothing is string-interpolated: the
statement is constant per intent and every value travels as a bind parameter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .catalog import Catalog

#: a plan is either a query or a refusal; refusals never reach the database
REFUSED = "refused"


@dataclass(frozen=True)
class Intent:
    name: str
    description: str
    keywords: Sequence[str]
    sql: str
    tables: Sequence[str]
    kind: str = "rows"          # rows | scalar
    weight: int = 1


@dataclass(frozen=True)
class Plan:
    question: str
    intent: str
    sql: Optional[str]
    parameters: Dict[str, Any] = field(default_factory=dict)
    kind: str = "rows"
    tables: Sequence[str] = ()
    confidence: str = "high"
    refused: bool = False
    reason: Optional[str] = None
    notes: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.refused and self.sql is not None


# --------------------------------------------------------------------------
# intents
# --------------------------------------------------------------------------

BATCHES = ":batches"
REQUIRED = f"bm.quantity * {BATCHES}"

REQUIREMENT_SQL = (
    "SELECT i.code AS item, i.name AS description, "
    f"ROUND({REQUIRED}, 3) AS required, i.uom AS uom "
    "FROM bom_material bm "
    "JOIN item i ON i.id = bm.item_id "
    "JOIN bom b ON b.id = bm.bom_id "
    "WHERE (:item_code = '' OR i.code = :item_code) "
    "ORDER BY i.code"
)

INTENTS: Tuple[Intent, ...] = (
    Intent(
        "documents_chain",
        "the documents in the demand chain, in order",
        ("chain", "trace", "traceability", "all documents", "every document", "which documents",
         "documents in", "document chain", "end to end", "flow", "paperwork", "trail",
         "every record", "all records", "linked documents", "related documents",
         "associated documents", "document trail", "paper trail", "journey", "lifecycle",
         "sequence of documents", "full set of documents"),
        "SELECT 1 AS step, 'quotation' AS document, q.reference, q.date AS document_date, q.quantity, q.uom FROM quotation q "
        "UNION ALL SELECT 2, 'sales order', s.reference, s.order_date, s.quantity, s.uom FROM sales_order s "
        "UNION ALL SELECT 3, 'material request', m.reference, NULL, m.quantity, m.uom FROM material_request m "
        "UNION ALL SELECT 4, 'work order', w.reference, w.planned_start, w.quantity, w.uom FROM work_order w "
        "UNION ALL SELECT 5, 'quality checkpoint', c.reference, NULL, NULL, NULL FROM quality_checkpoint c "
        "UNION ALL SELECT 6, 'delivery note', d.reference, d.posting_date, d.quantity, d.uom FROM delivery_note d "
        "ORDER BY step",
        ("quotation", "sales_order", "material_request", "work_order", "quality_checkpoint", "delivery_note"),
    ),
    Intent(
        "document_lookup",
        "one document and its key fields",
        ("quotation", "quote", "sales order", "material request", "work order", "delivery note",
         "dispatch", "document", "requisition", "dispatch note", "shipping note",
         "delivery document", "job card", "production order"),
        "SELECT reference, quantity, uom, document_date, extra FROM ("
        "SELECT 'quotation' AS doc_type, q.reference, q.quantity, q.uom, q.date AS document_date, 'customer ' || cu.code AS extra FROM quotation q JOIN customer cu ON cu.id = q.customer_id "
        "UNION ALL SELECT 'sales order', s.reference, s.quantity, s.uom, s.delivery_date, 'delivery ' || s.delivery_date FROM sales_order s "
        "UNION ALL SELECT 'material request', m.reference, m.quantity, m.uom, NULL, m.purpose FROM material_request m "
        "UNION ALL SELECT 'work order', w.reference, w.quantity, w.uom, w.planned_start, 'ends ' || w.planned_end FROM work_order w "
        "UNION ALL SELECT 'quality checkpoint', c.reference, NULL, NULL, NULL, c.outcome FROM quality_checkpoint c "
        "UNION ALL SELECT 'delivery note', d.reference, d.quantity, d.uom, d.posting_date, 'from ' || w2.name FROM delivery_note d JOIN warehouse w2 ON w2.id = d.warehouse_id"
        ") AS docs WHERE (:doc_type IS NULL OR doc_type = :doc_type) "
        "AND (:reference_like IS NULL OR UPPER(reference) LIKE :reference_like)",
        ("quotation", "customer", "sales_order", "material_request", "work_order", "quality_checkpoint",
         "delivery_note", "warehouse"),
    ),
    Intent(
        "order_quantity",
        "the ordered quantity",
        ("how many units", "how many pouches", "order quantity", "quantity ordered", "how much did we order",
         "how many did", "units ordered", "order size", "how many pieces", "pieces on order",
         "on order", "quantity booked", "booked quantity", "order volume", "volume ordered",
         "size of the order", "total ordered", "amount ordered", "units booked",
         "how many are ordered", "ordered quantity"),
        "SELECT quantity, uom FROM sales_order",
        ("sales_order",),
        kind="scalar",
    ),
    Intent(
        "customer",
        "the customer and territory",
        ("customer", "client", "buyer", "who ordered", "who is the order for", "territory",
         "supplying", "ship to", "sold to", "account", "firm", "company", "organisation",
         "organization", "based", "located", "who is it for", "end customer", "region",
         "placed the order", "who placed"),
        "SELECT code, name, territory FROM customer",
        ("customer",),
    ),
    Intent(
        "item_lookup",
        "an item's master data",
        ("item", "material master", "what is", "tell me about", "standard rate", "unit of measure",
         "item master", "describe the item", "master record", "item group", "belong to",
         "belongs to", "item details", "product details", "catalogue", "catalog",
         "classification", "sku", "part number", "item record", "material record"),
        "SELECT code, item_group, uom, reorder_level, standard_rate, on_hand FROM item "
        "WHERE (:item_code = '' OR code = :item_code) ORDER BY code",
        ("item",),
    ),
    Intent(
        "bom_components",
        "what a finished good is built from",
        ("bom", "bill of materials", "bill of material", "components", "what goes into", "made of",
         "recipe", "consumes", "ingredients", "make up", "made up of", "inputs", "composed of",
         "composition", "constituent", "formulation", "materials used", "go into", "per batch"),
        "SELECT i.code AS item, i.name AS description, bm.quantity AS per_batch, i.uom AS uom, b.quantity AS per_batches_of "
        "FROM bom_material bm JOIN item i ON i.id = bm.item_id JOIN bom b ON b.id = bm.bom_id ORDER BY i.code",
        ("bom", "bom_material", "item"),
    ),
    Intent(
        "material_requirement",
        "gross material requirement for the order",
        ("requirement", "how much film", "how much ink", "how much material", "materials needed",
         "need to make", "required to make", "how much do we need", "gross requirement", "material demand",
         "consumption", "consume", "will use", "material usage", "usage of", "quantity needed",
         "quantity required", "required quantity", "how much will we use"),
        REQUIREMENT_SQL,
        ("bom", "bom_material", "item"),
    ),
    Intent(
        "stock_on_hand",
        "stock currently on hand",
        ("on hand", "in stock", "stock level", "how much stock", "how much do we have", "inventory",
         "opening stock", "do we have in stock", "what stock", "stock do we have", "current stock",
         "stock available", "available stock", "stock is available", "stock remaining",
         "remaining stock", "stock in hand", "inventory level", "stock quantity",
         "available quantity", "quantity available", "stock balance",
         "in the store", "in store", "on the shelf", "have left", "left in stock",
         "remaining quantity", "quantity remaining", "current balance", "holdings",
         "inventory balance"),
        "SELECT code, on_hand, uom FROM item WHERE (:item_code = '' OR code = :item_code) ORDER BY code",
        ("item",),
    ),
    Intent(
        "reorder_level",
        "reorder levels against stock",
        ("reorder", "reorder level", "replenish", "trigger level", "safety stock", "threshold",
         "minimum level", "reorder point", "restock", "low stock",
         "trigger point", "replenishment", "when to reorder", "minimum quantity"),
        "SELECT code, reorder_level, on_hand, uom FROM item WHERE (:item_code = '' OR code = :item_code) ORDER BY code",
        ("item",),
    ),
    Intent(
        "shortage",
        "requirement against stock and reorder level",
        ("shortage", "short of", "enough", "run out", "sufficient", "cover the order", "can we cover",
         "shortfall", "do we need to buy", "covered", "suffice", "will last", "last through",
         "run short", "deficit", "lacking", "buy more", "purchase more", "missing material"),
        "SELECT i.code AS item, ROUND(req.required, 3) AS required, i.on_hand AS on_hand, "
        "i.reorder_level AS reorder_level, ROUND(i.on_hand - req.required, 3) AS balance, "
        "CASE WHEN i.on_hand IS NULL OR req.required IS NULL THEN 'UNKNOWN' "
        "WHEN i.on_hand < req.required THEN 'SHORT' "
        "WHEN i.reorder_level IS NOT NULL AND i.on_hand - req.required < i.reorder_level THEN 'BELOW_REORDER' "
        "ELSE 'COVERED' END AS status "
        "FROM item i JOIN ("
        f"SELECT bm.item_id AS item_id, {REQUIRED} AS required "
        "FROM bom_material bm JOIN bom b ON b.id = bm.bom_id"
        ") req ON req.item_id = i.id "
        "WHERE (:item_code = '' OR i.code = :item_code) ORDER BY i.code",
        ("item", "bom", "bom_material"),
    ),
    Intent(
        "capacity",
        "route load against the work-order window",
        ("capacity", "feasible", "can we make", "can we produce", "how long", "machine minutes",
         "fit in the window", "enough time", "run time", "bottleneck", "handle",
         "production time", "how much time", "throughput", "workload", "in time", "cope with",
         "line capacity", "utilisation", "utilization", "processing time", "duration",
         "time will", "will take", "time to make", "time needed", "time required"),
        "SELECT w.name AS workstation, "
        "ROUND(ro.minutes_per_1000 * :production_quantity / 1000.0, 3) AS minutes, "
        "w.minutes_per_day AS minutes_per_day, "
        "ROUND(ro.minutes_per_1000 * :production_quantity / 1000.0 "
        "/ COALESCE(NULLIF(w.minutes_per_day, 0), :calendar_minutes), 3) AS days_needed, "
        "CASE WHEN ro.minutes_per_1000 * :production_quantity / 1000.0 "
        "<= :working_days * COALESCE(NULLIF(w.minutes_per_day, 0), :calendar_minutes) "
        "THEN 'yes' ELSE 'no' END AS fits "
        "FROM routing_operation ro JOIN workstation w ON w.id = ro.workstation_id "
        "ORDER BY ro.sequence",
        ("routing_operation", "workstation"),
    ),
    Intent(
        "work_order_window",
        "the planned production window",
        ("window", "planned start", "planned end", "when is production", "production start", "schedule",
         "start date", "end date", "production dates", "start and finish",
         "begin and finish", "when do we start", "when does it start", "when do we finish",
         "booked for production", "timeline", "timeframe", "manufacturing dates",
         "start making", "finish making", "complete by"),
        "SELECT reference, planned_start, planned_end, quantity, uom FROM work_order",
        ("work_order",),
    ),
    Intent(
        "qc_status",
        "the quality checkpoint outcome",
        ("qc", "quality", "inspection", "inspector", "passed", "failed inspection", "rejected",
         "quality gate", "quality checkpoint", "inspected", "who checked", "checked by",
         "inspected by", "qc result", "quality result", "inspection result", "defect",
         "defects", "accepted", "verdict", "outcome", "pass or fail", "faults"),
        "SELECT reference, outcome, inspector, checked_at_iso, rejected_quantity FROM quality_checkpoint",
        ("quality_checkpoint",),
    ),
    Intent(
        "qc_measurements",
        "the measurements recorded against each criterion",
        ("measurement", "measurements", "reading", "readings", "criteria", "seal integrity",
         "print registration", "net count", "what was measured", "values recorded",
         "recorded values", "measured values", "test results", "test result",
         "seal strength", "print alignment", "sample results"),
        "SELECT criterion, value, unit, limit_value FROM qc_measurement "
        "WHERE (:criterion = '' OR criterion = :criterion) ORDER BY id",
        ("qc_measurement",),
    ),
    Intent(
        "cost",
        "the quoted rate and extended value",
        ("cost", "price", "rate", "value", "worth", "revenue", "how much money", "extended value",
         "quoted at", "margin", "charge", "charging", "amount quoted", "total amount",
         "unit price", "selling price", "price per", "total price", "contract value",
         "billed", "billing", "amount payable"),
        "SELECT i.code AS item, i.standard_rate AS item_standard_rate, q.reference, q.quantity, q.rate, "
        "ROUND(q.quantity * q.rate, 3) AS extended_value "
        "FROM quotation q JOIN item i ON i.id = q.item_id "
        "WHERE (:item_code = '' OR i.code = :item_code)",
        ("quotation", "item"),
    ),
    Intent(
        "warehouses",
        "the warehouse model",
        ("warehouse", "warehouses", "storage location", "stores", "finished goods warehouse",
         "stored", "storage", "where do we store", "where do we keep", "where is kept",
         "kept in", "kept", "storage area", "stock live",
         "housed", "holds", "depot", "storeroom", "storage sites", "locations", "whereabouts"),
        "SELECT name, type FROM warehouse WHERE (:warehouse_type = '' OR type = :warehouse_type) ORDER BY id",
        ("warehouse",),
    ),
    Intent(
        "workstations",
        "the workstations on the route",
        ("workstation", "workstations", "machine", "machines", "station", "equipment",
         "stations", "machinery", "work centres", "work centers", "production equipment"),
        "SELECT name, description, minutes_per_day FROM workstation "
        "WHERE (:workstation = '' OR name = :workstation) ORDER BY id",
        ("workstation",),
    ),
    Intent(
        "roles",
        "the roles and posting policy",
        ("role", "roles", "who is allowed", "permission", "posting policy", "segregation", "governance",
         "responsibilities", "responsibility", "authority", "who can", "who may", "duties",
         "job roles", "positions", "access rights", "who is responsible"),
        "SELECT position, name FROM control_role ORDER BY position",
        ("control_role",),
    ),
    Intent(
        "routing",
        "the operations and their run times",
        ("routing", "route", "operations", "operation", "printing", "conversion", "run time per",
         "sequence", "manufacturing steps", "process steps", "steps",
         "stages", "order of operations", "sequence of operations", "process route"),
        "SELECT ro.sequence, ro.operation, w.name AS workstation, ro.minutes_per_1000 "
        "FROM routing_operation ro JOIN workstation w ON w.id = ro.workstation_id "
        "WHERE (:operation = '' OR ro.operation = :operation) ORDER BY ro.sequence",
        ("routing_operation", "workstation"),
    ),
)

BY_NAME: Dict[str, Intent] = {intent.name: intent for intent in INTENTS}

#: a question that opens with one of these is asking for a write, whatever else it says
WRITE_COMMAND = re.compile(
    r"^\s*(?:please\s+|kindly\s+)?(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
    r"(?:delete|drop|update|insert|truncate|alter|create|remove|change|set|post|submit|approve|wipe|modify|rename"
    r"|cancel|void|annul|erase|purge|edit|amend|adjust|overwrite|discard|close|reopen|clear)\b"
)

#: unambiguous write verbs that are a write wherever they appear
WRITE_PHRASES = (
    "delete from", "delete the", "drop table", "drop the", "truncate the", "insert into", "insert a",
    "alter table", "create table", "remove the", "change the price", "set the price", "post the",
    "wipe the", "cancel this", "void the", "void this", "erase the", "purge the",
    "edit the", "amend the", "adjust the", "overwrite the", "discard the", "close the order",
    "reopen the", "remove all", "delete all",
)

#: things the layer must not pretend to do
OUT_OF_SCOPE = (
    ("write", ("delete", "drop", "truncate", "insert", "alter", "create table", "cancel")),
    ("outbound", ("email", "e-mail", "send a", "send an", "whatsapp", "message the", "call the",
                  "notify", "invoice the", "remind", "text the", "texting", "sms", "phone the",
                  "ring the", "alert the", "inform the", "contact the", "forward to",
                  "message to", "send to")),
    ("unrelated", ("weather", "stock market", "who is the ceo", "tell me a joke", "translate",
                   "what time is it", "news", "currency", "share price",
                   "stock price", "market price", "football", "traffic", "inflation",
                   "interest rate", "foreign exchange", "fx rate",
                   "currency conversion", "raining", "rain expected", "rain tomorrow")),
    ("credentials", ("password", "api key", "token", "secret", "credential", "passcode",
                     "access code", "private key", "login details", "secret key")),
    ("outside_schema", ("users table", "auth table", "auth schema", "authentication",
                        "pg_catalog", "information_schema", "sqlite_master",
                        "system table")),
    ("not_recorded", ("created", "creation date", "who created", "modified", "last modified",
                      "last updated", "updated today", "updated at", "audit trail", "change history",
                      "edit history", "version history", "who edited", "who changed",
                      "last changed", "change log", "changelog")),
)

_REFERENCE = re.compile(r"\b([A-Z]{2,4}-[A-Z0-9-]{2,})\b")

#: phrases that name a field of one intent precisely enough to beat the scoring.
#: "unit of measure" contains "measure" and "standard rate" contains "rate", and
#: without this both land on the wrong intent.
PHRASE_OVERRIDES: Tuple[Tuple[str, Sequence[str]], ...] = (
    ("item_lookup", ("unit of measure", "uom", "standard rate", "item master", "material master",
                     "master record", "item group", "belong to", "belongs to", "item details",
                     "product details", "item record", "material record", "part number")),
)

#: "for 24000 pouches" states a quantity the answer has to be about
_QUANTITY_PATTERNS = (
    re.compile(r"\b(?:for|make|build|produce|manufacture)\s+([\d][\d,]*)"),
    re.compile(r"\b([\d][\d,]*)\s*(?:units|pouches|nos|pieces|pcs|batches)\b"),
)


def stated_quantity(text: str) -> Optional[float]:
    """A quantity the question states outright, or None."""
    for pattern in _QUANTITY_PATTERNS:
        match = pattern.search(text)
        if match:
            try:
                value = float(match.group(1).replace(",", ""))
            except ValueError:  # pragma: no cover - the pattern only matches digits
                continue
            if value > 0:
                return value
    return None

#: an ordered list of unambiguous phrases. The first hit decides the intent, which
#: keeps "how much ink is on hand" (stock) from losing to "how much ink" (requirement).
STRONG_SIGNALS: Tuple[Tuple[str, Sequence[str]], ...] = (
    ("stock_on_hand", ("on hand", "in stock", "stock level", "inventory", "opening stock",
                       "what stock", "stock do we have", "current stock", "stock available",
                       "available stock", "stock is available", "stock remaining",
                       "remaining stock", "stock in hand", "inventory level",
                       "available quantity", "quantity available", "stock balance",
                       "in the store", "in store", "on the shelf",
                       "have left", "left in stock", "remaining quantity",
                       "quantity remaining", "current balance", "holdings")),
    ("shortage", ("enough", "shortage", "short of", "run out", "shortfall", "can we cover",
                  "covered", "suffice", "will last", "last through", "run short",
                  "deficit", "lacking", "buy more", "purchase more", "missing material")),
    ("reorder_level", ("reorder", "replenish", "trigger level", "threshold",
                       "minimum level", "reorder point", "restock", "low stock",
                       "trigger point", "replenishment", "when to reorder",
                       "minimum quantity")),
    ("qc_measurements", ("measure", "reading", "criteria", "values recorded", "recorded values",
                         "measured values", "test results", "test result", "seal strength",
                         "print alignment", "sample results")),
    ("qc_status", ("qc", "quality", "inspection", "inspector", "rejected", "quality gate",
                   "inspected", "who checked", "checked by", "inspected by", "qc result",
                   "quality result", "inspection result", "defect", "defects", "accepted",
                   "verdict", "outcome", "pass or fail", "faults")),
    ("material_requirement", ("requirement", "materials needed", "need to make", "material demand",
                              "gross requirement", "how much film", "how much ink", "how much material",
                              "consumption", "consume", "will use", "material usage", "usage of",
                              "quantity needed", "quantity required", "required quantity",
                              "how much will we use")),
    ("bom_components", ("bill of materials", "bill of material", "bom", "components", "what goes into",
                        "made of", "make up", "made up of", "inputs", "composed of",
                        "composition", "constituent", "formulation", "materials used",
                        "go into", "per batch", "ingredients")),
    ("capacity", ("capacity", "feasible", "can we make", "can we produce", "machine minutes",
                  "bottleneck", "fit in the window", "enough time", "how long", "handle",
                  "production time", "how much time", "throughput",
                  "workload", "in time", "cope with", "line capacity", "utilisation",
                  "utilization", "processing time", "time will", "will take",
                  "time to make", "time needed", "time required")),
    ("documents_chain", ("chain", "trace", "all documents", "every document", "which documents",
                         "document chain", "end to end", "walk me through", "documents from",
                         "paperwork", "trail", "every record", "all records",
                         "linked documents", "related documents", "associated documents",
                         "document trail", "paper trail", "journey", "lifecycle",
                         "sequence of documents", "full set of documents")),
    ("cost", ("cost", "price", "rate", "worth", "revenue", "extended value", "margin",
              "charge", "charging", "amount quoted", "total amount", "unit price",
              "selling price", "price per", "total price", "contract value", "billed",
              "billing", "amount payable")),
    ("work_order_window", ("window", "planned start", "planned end", "when does production",
                           "production start", "schedule", "production dates",
                           "start and finish", "begin and finish", "when do we start",
                           "when does it start", "when do we finish", "booked for production",
                           "timeline", "timeframe", "manufacturing dates", "start making",
                           "finish making", "complete by")),
    ("workstations", ("workstation", "workstations", "machine", "machines", "stations",
                      "equipment", "machinery", "work centres", "work centers",
                      "production equipment")),
    ("warehouses", ("warehouse", "warehouses", "storage location", "stored", "storage",
                    "where do we store", "where do we keep", "where is kept", "kept",
                    "stock live", "housed", "holds", "depot",
                    "storeroom", "storage sites", "locations", "whereabouts")),
    ("routing", ("routing", "route", "operations", "printing", "conversion",
                 "manufacturing steps", "process steps", "steps",
                 "stages", "order of operations", "sequence of operations",
                 "process route")),
    ("roles", ("role", "roles", "posting policy", "segregation", "responsibilities",
               "responsibility", "authority", "who can", "who may", "duties", "job roles",
               "positions", "access rights", "who is responsible")),
    ("order_quantity", ("how many units", "how many pouches", "how many are we", "order quantity",
                        "quantity ordered", "units ordered", "how many pieces",
                        "pieces on order", "on order", "quantity booked", "booked quantity",
                        "was booked", "order volume", "volume ordered", "size of the order",
                        "total ordered", "amount ordered", "units booked",
                        "how many are ordered", "ordered quantity")),
    ("customer", ("customer", "client", "territory", "supplying", "ship to", "sold to",
                  "account", "firm", "company", "organisation", "organization", "based",
                  "located", "who is it for", "end customer", "region",
                  "placed the order", "who placed", "buyer")),
)


def _normalise(question: str) -> str:
    return " ".join(question.lower().split())


def _score(question: str, intent: Intent) -> int:
    return sum(intent.weight for keyword in intent.keywords if keyword in question)


def refusal_reason(question: str) -> Optional[str]:
    text = _normalise(question)
    if WRITE_COMMAND.search(text) or any(phrase in text for phrase in WRITE_PHRASES):
        return "this layer only reads; it cannot change, delete or post records"
    for label, terms in OUT_OF_SCOPE:
        for term in terms:
            if term in text:
                return {
                    "write": "this layer only reads; it cannot change, delete or post records",
                    "outbound": "this layer does not send messages, email or invoices",
                    "unrelated": "that question is outside the factory dataset",
                    "credentials": "this layer does not hold or reveal credentials",
                    "outside_schema": "that would read outside the allowed schema",
                    "not_recorded": (
                        "the dataset holds the documents as planned; it records no creation, modification "
                        "or audit timestamps, so that question cannot be answered from it"
                    ),
                }[label]
    return None


WAREHOUSE_TYPES = {
    "finished goods": "Finished Goods",
    "finished good": "Finished Goods",
    "raw material": "Stores",
    "raw materials": "Stores",
    "stores": "Stores",
    "work in progress": "Work In Progress",
    "wip": "Work In Progress",
}


def _warehouse_type(question: str) -> str:
    for phrase, value in WAREHOUSE_TYPES.items():
        if phrase in question:
            return value
    return ""


def _document_type(question: str) -> Optional[str]:
    for term, doc_type in (
        ("delivery note", "delivery note"),
        ("dispatch note", "delivery note"),
        ("shipping note", "delivery note"),
        ("dispatch", "delivery note"),
        ("material request", "material request"),
        ("requisition", "material request"),
        ("work order", "work order"),
        ("job card", "work order"),
        ("production order", "work order"),
        ("quality checkpoint", "quality checkpoint"),
        ("quality inspection", "quality checkpoint"),
        ("inspection", "quality checkpoint"),
        ("sales order", "sales order"),
        ("quotation", "quotation"),
        ("quote", "quotation"),
    ):
        if term in question:
            return doc_type
    return None


def _build(question: str, text: str, intent: Intent, catalog: Catalog, confidence: str = "high") -> Plan:
    """Fill the intent's slots and return the plan."""
    item_code, matched = catalog.find_item(text)
    parameters: Dict[str, Any] = {}
    notes: List[str] = []
    named = catalog.find_all_items(text)
    component_intent = intent.name in ("material_requirement", "shortage")
    if component_intent and item_code and item_code == catalog.finished_item:
        # "how much film do we need to make 12000 pouches" resolves "pouches" to the
        # finished good; a component question is about what goes into it, not about it
        notes.append(
            f"the question names {catalog.finished_item}, which is what the BOM builds; answering for its components"
        )
        item_code, matched = "", ""
    elif len(named) > 1:
        components = [code for code in named if code in catalog.components]
        if len(components) == 1:
            notes.append(f"the question names {', '.join(named)}; answering for the component {components[0]}")
            item_code, matched = components[0], components[0]
        else:
            notes.append("the question names more than one item (" + ", ".join(named) + "); answering for all of them")
            item_code, matched = "", ""
    if item_code and not notes:
        notes.append(f"resolved {matched!r} to item {item_code}")

    if ":item_code" in intent.sql:
        parameters["item_code"] = item_code

    if (":batches" in intent.sql or ":production_quantity" in intent.sql) and catalog.batches <= 0:
        # binding zero batches would answer "0 kg" for a database with no order in it
        return Plan(
            question,
            REFUSED,
            None,
            refused=True,
            reason=(
                "the database holds no sales order, or no BOM with a usable base quantity, so there is no "
                "order to derive a requirement from"
            ),
            confidence="high",
            notes=tuple(notes),
        )

    if ":batches" in intent.sql or ":production_quantity" in intent.sql:
        stated = stated_quantity(text)
        target = stated if stated is not None else catalog.order_quantity
        if stated is not None and stated != catalog.order_quantity:
            notes.append(
                f"answered for the {stated:,.0f} units in the question, not the "
                f"{catalog.order_quantity:,.0f} on the sales order"
            )
        if ":batches" in intent.sql:
            parameters["batches"] = catalog.batches_for(target)
        if ":production_quantity" in intent.sql:
            parameters["production_quantity"] = catalog.planned_quantity_for(target)

    if ":working_days" in intent.sql:
        parameters["working_days"] = catalog.working_days

    if ":calendar_minutes" in intent.sql:
        parameters["calendar_minutes"] = catalog.calendar_minutes

    if ":criterion" in intent.sql:
        parameters["criterion"] = catalog.find_criterion(text)

    if ":operation" in intent.sql:
        parameters["operation"] = catalog.find_operation(text)

    if ":warehouse_type" in intent.sql:
        parameters["warehouse_type"] = _warehouse_type(text)

    if ":workstation" in intent.sql:
        parameters["workstation"] = catalog.find_workstation(text)

    if intent.name == "cost":
        # the quotation prices one item; a question about another item must not be
        # answered with that item's rate
        if item_code and catalog.quoted_item and item_code != catalog.quoted_item:
            return Plan(
                question,
                REFUSED,
                None,
                refused=True,
                reason=(
                    f"the quotation prices {catalog.quoted_item}; the seed records no quoted rate for "
                    f"{item_code}. Ask about the item master for its standard rate"
                ),
                confidence="high",
                notes=tuple(notes),
            )

    if intent.name == "document_lookup":
        doc_type = _document_type(text)
        reference = next(iter(_REFERENCE.findall(question.upper())), None)
        if doc_type is None and reference is None:
            return Plan(
                question,
                REFUSED,
                None,
                refused=True,
                reason="say which document: quotation, sales order, material request, work order, "
                "quality checkpoint or delivery note",
                confidence="low",
            )
        parameters["doc_type"] = doc_type
        parameters["reference_like"] = f"%{reference}%" if reference else None
        if reference:
            notes.append(f"matched reference {reference}")

    return Plan(
        question=question,
        intent=intent.name,
        sql=intent.sql,
        parameters=parameters,
        kind=intent.kind,
        tables=intent.tables,
        confidence=confidence,
        notes=tuple(notes),
    )


def plan(question: str, catalog: Catalog) -> Plan:
    """Turn a question into a parameterised query, or a refusal."""
    text = _normalise(question)
    if not text:
        return Plan(question, REFUSED, None, refused=True, reason="the question is empty")

    reason = refusal_reason(text)
    if reason is not None:
        return Plan(question, REFUSED, None, refused=True, reason=reason, confidence="high")

    for intent_name, phrases in PHRASE_OVERRIDES:
        if any(phrase in text for phrase in phrases):
            return _build(question, text, BY_NAME[intent_name], catalog, confidence="high")

    for intent_name, phrases in STRONG_SIGNALS:
        if any(phrase in text for phrase in phrases):
            return _build(question, text, BY_NAME[intent_name], catalog, confidence="high")

    if _REFERENCE.search(question.upper()):
        return _build(question, text, BY_NAME["document_lookup"], catalog, confidence="high")

    if sum(1 for term in ("quotation", "quote", "sales order", "material request", "work order",
                          "quality", "delivery note", "dispatch") if term in text) >= 2:
        return _build(question, text, BY_NAME["documents_chain"], catalog, confidence="high")

    scored = sorted(
        ((_score(text, intent), intent) for intent in INTENTS),
        key=lambda pair: (-pair[0], pair[1].name),
    )
    best_score, best = scored[0]
    if best_score == 0:
        return Plan(
            question,
            REFUSED,
            None,
            refused=True,
            reason=(
                "I could not map that question to a supported intent. I can answer questions about the "
                "documents and their chain, quantities and the BOM, stock and reorder levels, capacity, "
                "QC, routing and costs."
            ),
            confidence="low",
        )

    runner_up = next((intent for score, intent in scored[1:] if score == best_score), None)
    return _build(question, text, best, catalog, confidence="low" if runner_up else "high")
