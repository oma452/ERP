# Shibl Factory ERP Demonstrator

![tests](https://img.shields.io/badge/tests-355%20passing-brightgreen)
![coverage](https://img.shields.io/badge/coverage-engine%2094%25%20%C2%B7%20API%2095%25-brightgreen)
![lint](https://img.shields.io/badge/lint-ruff%20clean-brightgreen)
![eval](https://img.shields.io/badge/eval-92.9%25%20held%20out-blue)
![python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)

A **synthetic-data-only** reference project for demonstrating a packaging-factory
flow in ERPNext/Frappe, with a domain validation engine that checks the demo
seed and a read-only FastAPI service that serves the seed and the engine's
reports. It is a portfolio and demonstration artefact — not a production ERP
database — and is being developed in collaboration with another contributor.

> **Team project.** Forked from [ahmedwalid00/shibl](https://github.com/ahmedwalid00/shibl).

The badges are static: they record the numbers from the run described under
Quick start, and `make test`, `make lint`, `make coverage` and `make eval`
reproduce each one.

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
- Domain validation rules with a dry-run import plan
- Read-only API design over a relational seed
- Deterministic natural-language querying with a measured gold set
- Operations documentation and implementation governance

## What the demo covers

| Workstream | Demonstrated outcome |
| --- | --- |
| Sales | Quotation-to-order traceability for the sample customer |
| Planning | Demand translated to work orders and material requests |
| Manufacturing | One packaging route with machine, QC, and yield checkpoints |
| Inventory | Raw material, WIP, and finished-goods warehouse movement, netted against opening stock and reorder levels |
| Quality | A measured QC pass that gates dispatch |
| Finance | Suggested account mapping and invoice-control checkpoints |
| Validation | 33 rules over the seed: referential integrity, material requirement, capacity, unit conversion, quality gate, dates, commercial |
| API | The seed and every derived report served read-only over HTTP, plus plain-English questions answered with the SQL that ran |
| Governance | Roles, cutover gates, and acceptance evidence |

The files are deliberately compact: one representative scenario is used to show
the data relationships that a larger rollout would contain. All names,
quantities, contacts, and reference numbers are fictional.

## Collaboration

This project is being developed in collaboration with another contributor,
combining ERP process design, documentation, and implementation-focused review.

## Quick start

```bash
make install     # create .venv and install every dependency
make test        # both suites: 160 engine tests, 195 API tests
make lint        # ruff over the repository, config in ruff.toml
make coverage    # both suites, coverage floors enforced
make eval        # query harness on the held-out gold set, 85 per cent gate
make validate    # the validation CLI against demo/factory_seed.json
make run         # the API on http://127.0.0.1:8000, SQLite, seed loaded
```

Measured on 2026-12-24 on Python 3.12.3 from a clean checkout: `make install`
completes, 355 tests pass, `ruff check .` reports nothing, coverage is 94 per
cent on the engine (floor 92) and 95 per cent on the API (floor 93), the
held-out eval is 39 of 42 at 92.9 per cent, and the demo seed exits 0.

`docker compose up` is the container path (Postgres + API, bound to localhost).
It has not been run end to end: CI builds the image and smoke-tests it against
SQLite, and the whole test suite runs on SQLite; the Postgres code path is
covered by that CI smoke test only once it runs there. `make run` is the path
exercised locally.

## Start here

1. Read [the demo brief](docs/DEMO_BRIEF.md) for scope and implementation status.
2. Inspect [the synthetic seed](demo/factory_seed.json) to see the master and transaction-shaped records.
3. Run `make validate` to check the seed against the 33 rules and print the dry-run import plan. It never connects to ERPNext and never creates records.
4. Run `make run` and open <http://127.0.0.1:8000/docs> for the API, or ask it a question: `curl -s -X POST localhost:8000/query -H 'Content-Type: application/json' -d '{"question": "how much film do we need"}'`.
5. Use [the operations playbook](docs/OPERATIONS_PLAYBOOK.md) as the walkthrough script.

The seed currently reports 0 errors and 0 warnings. The pre-correction seed is
kept as `validation/fixtures/factory_seed.json` and still fails, which is what
the regression test pins. The seed changes behind the clean report — reorder
levels, opening stock, work-order end date, QC evidence — are documented in
[validation/README.md](validation/README.md).

## Repository map

```text
demo/
  factory_seed.json       representative, fictional ERPNext-shaped records
  seed_factory.py         legacy local validator, superseded by validation/
validation/               domain validation engine, its tests and README
service/                  read-only FastAPI app, its tests, eval harness and README
docs/
  DEMO_BRIEF.md           scope, delivery status, controls
  OPERATIONS_PLAYBOOK.md  sales → production → dispatch walkthrough
Makefile                  install / test / lint / coverage / eval / validate / run
docker-compose.yml        Postgres + API for local demonstration
```

## Boundaries

- No credentials, real customer data, financial postings, or live inventory are stored here. The compose file's database password is a local-demo default, overridable with `POSTGRES_PASSWORD`, and the API port is bound to localhost because the API has no authentication.
- The validation engine is read-only and offline; the import plan is a dry run. Nothing connects to ERPNext, posts, submits or imports a record.
- The API serves exactly one document of each type and answers `503` rather than half-answering a database that holds more.
- The query layer is a deterministic planner by default, offline, with no API keys and no outbound calls. An optional text-to-SQL model adapter is off unless `ERP_QUERY_MODEL` is set, and its output passes the same SQL guard as everything else.
- Any production implementation must use approved master data, a controlled migration, and finance sign-off.

## Demo status

| Area | Status | Evidence |
| --- | --- | --- |
| Process design | Ready for walkthrough | `docs/OPERATIONS_PLAYBOOK.md` |
| Master-data example | Ready | `demo/factory_seed.json` |
| Seed validation | 33 rules, 0 errors, 0 warnings | `make validate`, `validation/` |
| API | Read-only, seed loaded on start | `make run`, `service/` |
| Query accuracy | 92.9% held out (39/42), caveats stated | `make eval`, `service/README.md` |
| Container path | Image built and smoke-tested in CI; Postgres not yet exercised end to end | `.github/workflows/api.yml` |
| Live ERPNext configuration | Out of scope | No environment integration |
