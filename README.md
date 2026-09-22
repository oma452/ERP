# Shibl Factory ERP Demonstrator

An intentionally small, **synthetic-data-only** reference project for demonstrating a packaging-factory flow in ERPNext/Frappe. It is a portfolio/demo artefact, not a production ERP database, migration, or financial record.

## What the demo covers

| Workstream | Demonstrated outcome |
| --- | --- |
| Sales | Quotation-to-order traceability for two sample customers |
| Planning | Demand translated to work orders and material requests |
| Manufacturing | One packaging route with machine, QC, and yield checkpoints |
| Inventory | Raw material, WIP, and finished-goods warehouse movement |
| Finance | Suggested account mapping and invoice-control checkpoints |
| Governance | Roles, cutover gates, and acceptance evidence |

The files are deliberately compact: one representative scenario is used to show the data relationships that a larger rollout would contain. All names, quantities, contacts, and reference numbers are invented.

## Start here

1. Read [the demo brief](docs/DEMO_BRIEF.md) for scope and implementation status.
2. Inspect [the synthetic seed](demo/factory_seed.json) to see the master and transaction-shaped records.
3. Run `python demo/seed_factory.py` to validate and print a dry-run import plan. It never connects to ERPNext and never creates records.
4. Use [the operations playbook](docs/OPERATIONS_PLAYBOOK.md) as the walkthrough script.

## Repository map

```text
demo/
  factory_seed.json       representative, fictional ERPNext-shaped records
  seed_factory.py         local validator and dry-run planner
docs/
  DEMO_BRIEF.md           scope, delivery status, controls
  OPERATIONS_PLAYBOOK.md  sales → production → dispatch walkthrough
```

## Boundaries

- No credentials, API endpoints, real customer data, financial postings, or live inventory are stored here.
- `seed_factory.py` is read-only; it has no HTTP client, database driver, or write path.
- Any production implementation must use approved master data, a controlled migration, and finance sign-off.

## Demo status

| Area | Status | Evidence |
| --- | --- | --- |
| Process design | Ready for walkthrough | `docs/OPERATIONS_PLAYBOOK.md` |
| Master-data example | Ready | `demo/factory_seed.json` |
| Import safety | Validated locally | `demo/seed_factory.py` |
| Live configuration | Out of scope | No environment integration |
