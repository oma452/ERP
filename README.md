# Shibl Factory ERP Demonstrator

An intentionally small, **synthetic-data-only** reference project for demonstrating a packaging-factory flow in ERPNext/Frappe. It is a portfolio and demonstration artefact—not a production ERP database—and is being developed in collaboration with another contributor.

> **Team project.** Forked from [ahmedwalid00/shibl](https://github.com/ahmedwalid00/shibl).
> **My part:** _TODO (Omar): one line on what you built here._

## Skills demonstrated

- ERPNext/Frappe process modeling
- Enterprise resource planning (ERP) workflows
- Sales and quotation-to-order traceability
- Production planning and work-order design
- Manufacturing route and bill-of-materials concepts
- Inventory and warehouse movement
- Quality-control checkpoints
- Finance and invoice-control mapping
- Synthetic master-data and transaction-data design
- Python validation and dry-run import planning
- Operations documentation and implementation governance

## What the demo covers

| Workstream | Demonstrated outcome |
| --- | --- |
| Sales | Quotation-to-order traceability for two sample customers |
| Planning | Demand translated to work orders and material requests |
| Manufacturing | One packaging route with machine, QC, and yield checkpoints |
| Inventory | Raw material, WIP, and finished-goods warehouse movement |
| Finance | Suggested account mapping and invoice-control checkpoints |
| Governance | Roles, cutover gates, and acceptance evidence |

The files are deliberately compact: one representative scenario is used to show the data relationships that a larger rollout would contain. All names, quantities, contacts, and reference numbers are fictional.

## Collaboration

This project is being developed in collaboration with another contributor, combining ERP process design, documentation, and implementation-focused review.

## Start here

1. Read [the demo brief](docs/DEMO_BRIEF.md) for scope and implementation status.
2. Inspect [the synthetic seed](demo/factory_seed.json) to see the master and transaction-shaped records.
3. Run `python demo/seed_factory.py` to validate and print a dry-run import plan. It never connects to ERPNext and never creates records.
4. Use [the operations playbook](docs/OPERATIONS_PLAYBOOK.md) as the walkthrough script.

Running the validator prints:

```text
$ python demo/seed_factory.py
Validated: Shibl Factory Demonstrator
Mode: OFFLINE DRY RUN — no records will be created
Planned sequence:
  - Company context
  - Warehouses
  - Items
  - Routing and BOM
  - Customer and quotation
  - Sales order
  - Material request
  - Work order
  - QC checkpoint
  - Delivery note
Representative order: SO-DEMO-2609-01
```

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
