"""ERPNext import gate: validate first, refuse on errors, then push via REST.

The validation engine has always produced a dry-run import plan and stopped
there. This module is the step after the plan: it takes a seed that passes
validation and creates the corresponding records in a running ERPNext/Frappe
instance through the REST resource API (``/api/resource/<DocType>``).

The gate comes first and is not optional:

- The seed is parsed and run through all 33 rules before anything else.
- If validation has **errors**, the import is refused: the findings are
  printed with their explanations and suggested fixes, the exit code is
  non-zero, and **zero network calls are made**. There is no flag to skip
  the gate.
- ``--dry-run`` validates, then prints exactly what would be created,
  payload by payload, and also makes zero network calls.

Credentials come from the environment only, never from code or arguments:

- ``ERPNEXT_URL`` - base URL of the instance, e.g. ``https://erp.example.com``
- ``ERPNEXT_API_KEY`` + ``ERPNEXT_API_SECRET`` - token auth
  (``Authorization: token <key>:<secret>``), the preferred route
- or ``ERPNEXT_USERNAME`` + ``ERPNEXT_PASSWORD`` - session login through
  ``/api/method/login``, cookie carried on later requests

Idempotency is check-then-create: before creating a record the importer
asks ``GET /api/resource/<DocType>/<name>`` whether it already exists, and
skips it if so. Re-running the import therefore does not duplicate records
that carry the seed's own names/references. Records ERPNext names itself
(opening-stock entries) cannot be checked that way; they are only created
when the item they stock was itself newly created, and the assumption is
documented at the mapping below.

Honest limitation: this has **not** been verified against a live ERPNext
instance - none is available in this environment. It is covered by mocked
HTTP tests (refusal, dry-run, call sequence, auth headers, error handling,
partial failure) and by dry-run output. Field names follow the ERPNext
doctype schemas as documented, but a real instance may reject a payload
this code believes is fine, for example where a site has renamed item
groups, warehouses or naming series. The first real run should be against
a throwaway site, with ``--dry-run`` read first.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .context import Config
from .findings import ERROR, WARN
from .models import Seed, SeedError

#: (method, url, headers, json body or None) -> (status, parsed json or text, response headers)
Transport = Callable[
    [str, str, Dict[str, str], Optional[Dict[str, Any]]],
    Tuple[int, Any, Dict[str, str]],
]

ENV_URL = "ERPNEXT_URL"
ENV_API_KEY = "ERPNEXT_API_KEY"
ENV_API_SECRET = "ERPNEXT_API_SECRET"
ENV_USERNAME = "ERPNEXT_USERNAME"
ENV_PASSWORD = "ERPNEXT_PASSWORD"


class ImportRefused(RuntimeError):
    """Validation failed; the import was refused before any network call."""

    def __init__(self, message: str, findings: Sequence[Dict[str, Any]] = ()) -> None:
        super().__init__(message)
        self.findings = list(findings)


class ImportConfigError(RuntimeError):
    """Missing or incomplete environment configuration."""


class ERPNextAPIError(RuntimeError):
    """A non-2xx response from the instance, reported as it arrived."""

    def __init__(self, method: str, url: str, status: int, body: Any) -> None:
        self.method = method
        self.url = url
        self.status = status
        self.body = body
        detail = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        super().__init__(f"{method} {url} -> HTTP {status}: {detail[:500]}")


# --------------------------------------------------------------------------
# configuration and transport
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ERPNextConfig:
    base_url: str
    api_key: Optional[str] = None
    api_secret: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None

    @property
    def auth_mode(self) -> str:
        return "token" if self.api_key and self.api_secret else "session"

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "ERPNextConfig":
        env = os.environ if environ is None else environ
        base_url = (env.get(ENV_URL) or "").strip().rstrip("/")
        if not base_url:
            raise ImportConfigError(
                f"{ENV_URL} is not set; point it at the ERPNext instance, e.g. https://erp.example.com"
            )
        api_key = (env.get(ENV_API_KEY) or "").strip() or None
        api_secret = (env.get(ENV_API_SECRET) or "").strip() or None
        username = (env.get(ENV_USERNAME) or "").strip() or None
        password = env.get(ENV_PASSWORD) or None
        if bool(api_key) != bool(api_secret):
            raise ImportConfigError(f"{ENV_API_KEY} and {ENV_API_SECRET} must be set together")
        if not (api_key and api_secret) and not (username and password):
            raise ImportConfigError(
                f"no credentials in the environment: set {ENV_API_KEY} + {ENV_API_SECRET} "
                f"(preferred) or {ENV_USERNAME} + {ENV_PASSWORD}"
            )
        return cls(
            base_url=base_url,
            api_key=api_key,
            api_secret=api_secret,
            username=username,
            password=password,
        )


def urllib_transport(
    method: str, url: str, headers: Dict[str, str], body: Optional[Dict[str, Any]]
) -> Tuple[int, Any, Dict[str, str]]:
    """Default transport: standard-library HTTP, JSON in and out."""
    data = None
    request_headers = dict(headers)
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, _maybe_json(raw), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return exc.code, _maybe_json(raw), dict(exc.headers.items()) if exc.headers else {}


def _maybe_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


class ERPNextClient:
    """Thin REST client over an injectable transport, so tests never touch a network."""

    def __init__(self, config: ERPNextConfig, transport: Optional[Transport] = None) -> None:
        self.config = config
        self.transport = transport or urllib_transport
        self._cookie: Optional[str] = None
        self._logged_in = False

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.config.auth_mode == "token":
            headers["Authorization"] = f"token {self.config.api_key}:{self.config.api_secret}"
        elif self._cookie:
            headers["Cookie"] = self._cookie
        return headers

    def _login(self) -> None:
        if self._logged_in or self.config.auth_mode != "session":
            return
        url = f"{self.config.base_url}/api/method/login"
        status, body, headers = self.transport(
            "POST",
            url,
            {"Accept": "application/json"},
            {"usr": self.config.username, "pwd": self.config.password},
        )
        if not 200 <= status < 300:
            raise ERPNextAPIError("POST", url, status, body)
        cookie = headers.get("Set-Cookie") or headers.get("set-cookie")
        if cookie:
            # keep the session cookie pair only; attributes are for browsers
            self._cookie = cookie.split(";", 1)[0]
        self._logged_in = True

    def request(
        self, method: str, path: str, body: Optional[Dict[str, Any]] = None
    ) -> Tuple[int, Any]:
        self._login()
        url = f"{self.config.base_url}{path}"
        status, payload, _headers = self.transport(method, url, self._headers(), body)
        return status, payload

    def exists(self, doctype: str, name: str) -> bool:
        """True when the record is already there; raises on any answer but 200/404."""
        path = "/api/resource/{}/{}".format(
            urllib.parse.quote(doctype, safe=""), urllib.parse.quote(name, safe="")
        )
        status, payload = self.request("GET", path)
        if status == 200:
            return True
        if status == 404:
            return False
        raise ERPNextAPIError("GET", f"{self.config.base_url}{path}", status, payload)

    def create(self, doctype: str, payload: Dict[str, Any]) -> Any:
        path = "/api/resource/{}".format(urllib.parse.quote(doctype, safe=""))
        status, response = self.request("POST", path, payload)
        if not 200 <= status < 300:
            raise ERPNextAPIError("POST", f"{self.config.base_url}{path}", status, response)
        return response


# --------------------------------------------------------------------------
# seed -> ERPNext mapping
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ImportStep:
    """One record to create, in dependency order."""

    doctype: str
    name: str
    payload: Dict[str, Any]
    #: False for records ERPNext names itself, which cannot be existence-checked
    check_existing: bool = True
    #: only create when this earlier step was newly created (opening stock)
    only_if_created: Optional[str] = None
    note: str = ""

    @property
    def key(self) -> str:
        return f"{self.doctype}:{self.name}"


def _uom_name(uom: str) -> str:
    """ERPNext UOM names are title-cased masters ('Kg', 'Nos'); the seed writes KG/Nos."""
    return {"KG": "Kg", "NOS": "Nos"}.get(uom.strip().upper(), uom.strip())


def plan_import(seed: Seed) -> List[ImportStep]:
    """Map the seed to ERPNext records, in the order they must be created.

    Mapping assumptions, where the seed does not decide the answer:

    - The company is created with the seed's currency and country Egypt
      (the seed's company is an Egyptian demonstrator); an instance that
      already has the company skips the step.
    - Warehouse types map to ERPNext's ``warehouse_type`` values as written;
      a site that renamed its warehouse types will reject these.
    - Item groups are taken from the seed (``Raw Material``, ``Finished
      Good``); ERPNext ships ``Raw Material`` but a site may call the other
      ``Finished Goods``. The payload uses the seed's words so the dry run
      shows exactly what to adjust.
    - A reorder level becomes one ``reorder_levels`` row against the stores
      warehouse, with ``material_request_type`` Purchase and reorder quantity
      equal to the level (the seed states no lot size).
    - Opening stock becomes a ``Stock Entry`` (Material Receipt) into the
      stores warehouse for raw materials and the finished-goods warehouse
      for the finished item, valued at the standard rate where the seed
      states one and at 0 otherwise - a real site must set a valuation rate.
      Stock entries are named by ERPNext, so they are only created when the
      item itself was newly created; re-runs do not double the stock.
    - Routing operations need ``Operation`` masters first; each operation's
      ``time_in_mins`` is the seed's minutes per 1,000 units, which ERPNext
      treats as the operation time for the BOM quantity - an approximation
      stated here rather than hidden.
    - The BOM is created with ``with_operations`` and the routing attached,
      and submitted state is left to the site: records are created as
      drafts, nothing is submitted or posted by this tool.
    - Quality Inspection readings map one seed measurement to one reading
      row (``specification``, ``reading_1``, ``status`` from the checkpoint
      outcome). ERPNext's reading fields vary by version; the limit and unit
      travel in ``specification`` text so nothing is silently dropped.
    - Document references (QTN-..., SO-..., WO-...) are sent as ``name``.
      Where a doctype's naming series overrides the supplied name, the
      existence check on re-run looks for the seed reference and may not
      find the record ERPNext actually created; that is a site
      configuration question the dry run cannot settle.
    """
    company = seed.company
    steps: List[ImportStep] = [
        ImportStep(
            doctype="Company",
            name=company.name,
            payload={
                "doctype": "Company",
                "company_name": company.name,
                "abbr": "SHD",
                "default_currency": company.currency,
                "country": "Egypt",
            },
        )
    ]

    for warehouse in seed.warehouses:
        steps.append(
            ImportStep(
                doctype="Warehouse",
                name=warehouse.name,
                payload={
                    "doctype": "Warehouse",
                    "warehouse_name": warehouse.name,
                    "warehouse_type": warehouse.type,
                    "company": company.name,
                    "is_group": 0,
                },
            )
        )

    for station in seed.workstations:
        steps.append(
            ImportStep(
                doctype="Workstation",
                name=station.name,
                payload={
                    "doctype": "Workstation",
                    "workstation_name": station.name,
                    "description": station.description,
                    "production_capacity": station.minutes_per_day,
                },
            )
        )

    stores = next((w.name for w in seed.warehouses if w.type == "Stores"), None)
    finished_goods = next((w.name for w in seed.warehouses if w.type == "Finished Goods"), None)

    for item in seed.items:
        payload: Dict[str, Any] = {
            "doctype": "Item",
            "item_code": item.code,
            "item_name": item.name,
            "item_group": item.group,
            "stock_uom": _uom_name(item.uom),
            "is_stock_item": 1,
            "valuation_rate": item.standard_rate or 0,
        }
        if item.reorder_level is not None and stores:
            payload["reorder_levels"] = [
                {
                    "warehouse": stores,
                    "material_request_type": "Purchase",
                    "warehouse_reorder_level": item.reorder_level,
                    "warehouse_reorder_qty": item.reorder_level,
                }
            ]
        steps.append(ImportStep(doctype="Item", name=item.code, payload=payload))

        if item.on_hand:
            target = finished_goods if item.group.lower() == "finished good" else stores
            if target:
                steps.append(
                    ImportStep(
                        doctype="Stock Entry",
                        name=f"opening stock {item.code}",
                        payload={
                            "doctype": "Stock Entry",
                            "stock_entry_type": "Material Receipt",
                            "company": company.name,
                            "items": [
                                {
                                    "item_code": item.code,
                                    "qty": item.on_hand,
                                    "uom": _uom_name(item.uom),
                                    "t_warehouse": target,
                                    "basic_rate": item.standard_rate or 0,
                                }
                            ],
                        },
                        check_existing=False,
                        only_if_created=f"Item:{item.code}",
                        note="opening stock; created only when the item was newly created",
                    )
                )

    for operation in seed.routing.operations:
        steps.append(
            ImportStep(
                doctype="Operation",
                name=operation.operation,
                payload={"doctype": "Operation", "name": operation.operation},
            )
        )
    steps.append(
        ImportStep(
            doctype="Routing",
            name=seed.routing.name,
            payload={
                "doctype": "Routing",
                "routing_name": seed.routing.name,
                "operations": [
                    {
                        "operation": operation.operation,
                        "workstation": operation.workstation,
                        "time_in_mins": operation.minutes_per_1000,
                    }
                    for operation in seed.routing.operations
                ],
            },
            note="time_in_mins carries the seed's minutes per 1,000 units",
        )
    )

    bom = seed.bom
    steps.append(
        ImportStep(
            doctype="BOM",
            name=bom.name,
            payload={
                "doctype": "BOM",
                "name": bom.name,
                "item": bom.finished_item,
                "quantity": bom.quantity,
                "uom": _uom_name(bom.uom or "Nos"),
                "company": company.name,
                "with_operations": 1,
                "routing": seed.routing.name,
                "items": [
                    {"item_code": line.item, "qty": line.quantity} for line in bom.materials
                ],
            },
        )
    )

    customer = seed.commercial_flow.customer
    steps.append(
        ImportStep(
            doctype="Customer",
            name=customer.code,
            payload={
                "doctype": "Customer",
                "customer_name": customer.name,
                "customer_type": "Company",
                "territory": customer.territory,
            },
            note="ERPNext names customers by customer_name unless the site uses a naming series",
        )
    )

    quotation = seed.commercial_flow.quotation
    steps.append(
        ImportStep(
            doctype="Quotation",
            name=quotation.reference,
            payload={
                "doctype": "Quotation",
                "name": quotation.reference,
                "quotation_to": "Customer",
                "party_name": customer.name,
                "transaction_date": quotation.date.isoformat(),
                "company": company.name,
                "items": [
                    {
                        "item_code": quotation.item,
                        "qty": quotation.quantity,
                        "uom": _uom_name(quotation.uom or "Nos"),
                        "rate": quotation.rate,
                    }
                ],
            },
        )
    )

    order = seed.commercial_flow.sales_order
    steps.append(
        ImportStep(
            doctype="Sales Order",
            name=order.reference,
            payload={
                "doctype": "Sales Order",
                "name": order.reference,
                "customer": customer.name,
                "transaction_date": order.order_date.isoformat() if order.order_date else None,
                "delivery_date": order.delivery_date.isoformat(),
                "company": company.name,
                "items": [
                    {
                        "item_code": order.item or quotation.item,
                        "qty": order.quantity,
                        "uom": _uom_name(order.uom or "Nos"),
                        "rate": quotation.rate,
                        "prevdoc_docname": quotation.reference,
                    }
                ],
            },
        )
    )

    request = seed.production_flow.material_request
    steps.append(
        ImportStep(
            doctype="Material Request",
            name=request.reference,
            payload={
                "doctype": "Material Request",
                "name": request.reference,
                "material_request_type": request.purpose,
                "company": company.name,
                "items": [
                    {
                        "item_code": request.item or order.item or quotation.item,
                        "qty": request.quantity,
                        "uom": _uom_name(request.uom or "Nos"),
                        "sales_order": order.reference,
                    }
                ],
            },
        )
    )

    work = seed.production_flow.work_order
    steps.append(
        ImportStep(
            doctype="Work Order",
            name=work.reference,
            payload={
                "doctype": "Work Order",
                "name": work.reference,
                "production_item": work.item or order.item or quotation.item,
                "bom_no": work.bom or bom.name,
                "qty": work.quantity,
                "company": company.name,
                "planned_start_date": work.planned_start.isoformat(),
                "planned_end_date": work.planned_end.isoformat(),
                "sales_order": order.reference,
                "material_request": request.reference,
                "wip_warehouse": next(
                    (w.name for w in seed.warehouses if w.type == "Work In Progress"), None
                ),
                "fg_warehouse": finished_goods,
            },
        )
    )

    checkpoint = seed.production_flow.quality_checkpoint
    steps.append(
        ImportStep(
            doctype="Quality Inspection",
            name=checkpoint.reference,
            payload={
                "doctype": "Quality Inspection",
                "name": checkpoint.reference,
                "inspection_type": "In Process",
                "reference_type": "Work Order",
                "reference_name": work.reference,
                "item_code": work.item or order.item or quotation.item,
                "report_date": checkpoint.checked_at.date().isoformat()
                if checkpoint.checked_at
                else None,
                "inspected_by": checkpoint.inspector,
                "status": "Accepted" if (checkpoint.outcome or "").upper() == "PASS" else "Rejected",
                "readings": [
                    {
                        "specification": (
                            f"{measurement.criterion} ({measurement.unit}, limit {measurement.limit})"
                            if measurement.limit
                            else f"{measurement.criterion} ({measurement.unit})"
                        ),
                        "reading_1": str(measurement.value),
                        "status": "Accepted"
                        if (checkpoint.outcome or "").upper() == "PASS"
                        else "Rejected",
                    }
                    for measurement in checkpoint.measurements
                ],
            },
            note="reading fields vary by ERPNext version; limit and unit travel in specification text",
        )
    )

    note = seed.production_flow.delivery_note
    steps.append(
        ImportStep(
            doctype="Delivery Note",
            name=note.reference,
            payload={
                "doctype": "Delivery Note",
                "name": note.reference,
                "customer": customer.name,
                "posting_date": note.posting_date.isoformat() if note.posting_date else None,
                "company": company.name,
                "items": [
                    {
                        "item_code": order.item or quotation.item,
                        "qty": note.quantity,
                        "uom": _uom_name(note.uom or "Nos"),
                        "warehouse": note.warehouse,
                        "against_sales_order": order.reference,
                    }
                ],
            },
        )
    )
    return steps


# --------------------------------------------------------------------------
# the gate and the import run
# --------------------------------------------------------------------------


@dataclass
class ImportReport:
    dry_run: bool
    created: List[str] = field(default_factory=list)
    existing: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    failed: Optional[str] = None
    failure: Optional[str] = None
    pending: List[str] = field(default_factory=list)
    warnings: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed is None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "ok": self.ok,
            "created": self.created,
            "existing": self.existing,
            "skipped": self.skipped,
            "failed": self.failed,
            "failure": self.failure,
            "pending": self.pending,
            "warnings": self.warnings,
        }


def validate_for_import(seed: Seed, config: Optional[Config] = None) -> List[Dict[str, Any]]:
    """Run the engine; return warning findings, or refuse on any error.

    This is the gate. It runs before a client is even constructed, so a
    refused import cannot have made a network call.
    """
    from .engine import run_rules

    result = run_rules(seed, config or Config())
    errors = [finding.as_dict() for finding in result.findings if finding.severity == ERROR]
    if errors:
        raise ImportRefused(
            f"validation failed with {len(errors)} error(s); import refused, no network calls made",
            findings=errors,
        )
    return [finding.as_dict() for finding in result.findings if finding.severity == WARN]


def import_seed(
    seed: Seed,
    client: Optional[ERPNextClient] = None,
    *,
    dry_run: bool = False,
    config: Optional[Config] = None,
) -> ImportReport:
    """Validate, then create what is missing. Stops at the first API error.

    A partial failure is reported as it stands: what was created, what
    already existed, what failed, and what was never attempted. Nothing is
    rolled back - ERPNext has no multi-record transaction over REST - and
    re-running is safe because existing records are skipped.
    """
    warnings = validate_for_import(seed, config)
    steps = plan_import(seed)
    report = ImportReport(dry_run=dry_run, warnings=warnings)

    if dry_run:
        report.pending = [step.key for step in steps]
        return report
    if client is None:
        raise ImportConfigError("a client is required unless dry_run is set")

    created_keys = set()
    for index, step in enumerate(steps):
        try:
            if step.only_if_created and step.only_if_created not in created_keys:
                report.skipped.append(step.key)
                continue
            if step.check_existing and client.exists(step.doctype, step.name):
                report.existing.append(step.key)
                continue
            client.create(step.doctype, step.payload)
            report.created.append(step.key)
            created_keys.add(step.key)
        except ERPNextAPIError as exc:
            report.failed = step.key
            report.failure = str(exc)
            report.pending = [later.key for later in steps[index + 1:]]
            return report
    return report


def render_import_plan(steps: Sequence[ImportStep]) -> str:
    """The dry-run output: every record, in order, with its exact payload."""
    lines = [f"Dry run: {len(steps)} record(s) would be checked and created if missing.", ""]
    for index, step in enumerate(steps, start=1):
        lines.append(f"{index:>2}. {step.doctype} {step.name}")
        if step.note:
            lines.append(f"    note: {step.note}")
        if step.only_if_created:
            lines.append(f"    only if newly created: {step.only_if_created}")
        for payload_line in json.dumps(step.payload, indent=2, ensure_ascii=False).splitlines():
            lines.append(f"    {payload_line}")
    lines += ["", "No network calls were made."]
    return "\n".join(lines)


def render_import_report(report: ImportReport) -> str:
    lines = []
    if report.warnings:
        lines.append(f"Validation passed with {len(report.warnings)} warning(s):")
        for warning in report.warnings:
            lines.append(f"  [WARN] {warning['rule']} {warning['subject']}: {warning['message']}")
    if report.dry_run:
        lines.append("Dry run complete; nothing was created.")
        return "\n".join(lines)
    lines.append(f"Created {len(report.created)}: {', '.join(report.created) or '-'}")
    lines.append(f"Already existed {len(report.existing)}: {', '.join(report.existing) or '-'}")
    if report.skipped:
        lines.append(f"Skipped {len(report.skipped)}: {', '.join(report.skipped)}")
    if report.failed:
        lines.append(f"FAILED at {report.failed}: {report.failure}")
        lines.append(
            f"Partial import: {len(report.created)} created before the failure, "
            f"{len(report.pending)} not attempted ({', '.join(report.pending) or '-'}). "
            "Nothing was rolled back; fix the cause and re-run - existing records are skipped."
        )
    else:
        lines.append("Import complete.")
    return "\n".join(lines)


def render_refusal(refused: ImportRefused) -> str:
    lines = [f"REFUSED: {refused}", ""]
    for finding in refused.findings:
        lines.append(f"[ERROR] {finding['rule']} {finding['subject']}: {finding['message']}")
        if finding.get("explanation"):
            lines.append(f"  Why: {finding['explanation']}")
        if finding.get("suggested_fix"):
            lines.append(f"  Fix: {finding['suggested_fix']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="erp-import",
        description=(
            "Validate the factory seed and import it into ERPNext through the REST API. "
            "Refuses, with zero network calls, when validation has errors."
        ),
    )
    parser.add_argument("--seed", type=Path, default=None, help="seed file (default: demo/factory_seed.json)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print exactly what would be created; make no network calls",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="write the import report JSON here")
    return parser


def main(argv: Optional[Sequence[str]] = None, transport: Optional[Transport] = None) -> int:
    from .cli import default_seed
    from .engine import LoadError, load_seed

    args = build_parser().parse_args(argv)
    seed_path = args.seed or default_seed()
    try:
        seed = load_seed(seed_path)
    except LoadError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    try:
        if args.dry_run:
            warnings = validate_for_import(seed)
            steps = plan_import(seed)
            if warnings:
                print(f"Validation passed with {len(warnings)} warning(s).")
            print(render_import_plan(steps))
            report = ImportReport(dry_run=True, pending=[step.key for step in steps], warnings=warnings)
        else:
            # Gate before configuration: a refused seed must not need credentials,
            # and must never reach the network.
            validate_for_import(seed)
            client = ERPNextClient(ERPNextConfig.from_env(), transport=transport)
            report = import_seed(seed, client)
            print(render_import_report(report))
    except ImportRefused as refused:
        print(render_refusal(refused), file=sys.stderr)
        return 1
    except ImportConfigError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    except SeedError as exc:  # pragma: no cover - load_seed already converts these
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2

    if args.json_out:
        args.json_out.write_text(
            json.dumps(report.as_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return 0 if report.ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
