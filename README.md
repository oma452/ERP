# Shibl Factory ERP Demonstrator

![tests](https://img.shields.io/badge/tests-629%20passing-brightgreen)
![coverage](https://img.shields.io/badge/coverage-engine%2095%25%20%C2%B7%20API%2096%25-brightgreen)
![lint](https://img.shields.io/badge/lint-ruff%20clean-brightgreen)
![eval](https://img.shields.io/badge/eval-42%2F42%20gold%20%C2%B7%2017%2F31%20frozen%20v2-blue)
![python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue)

A **synthetic-data-only** reference project for demonstrating a packaging-factory
flow in ERPNext/Frappe, with a domain validation engine that checks the demo
seed and a read-only FastAPI service that serves the seed and the engine's
reports. It is a portfolio and demonstration artefact — not a production ERP
database — and is being developed in collaboration with another contributor.

> **Team project.** Forked from [ahmedwalid00/shibl](https://github.com/ahmedwalid00/shibl).

The badges are static: they record the numbers from the run described under
Quick start, and `make test`, `make lint`, `make coverage`, `make eval` and `make benchmark`
reproduce each one.

![The what-if dashboard served by the API: demand, horizon, lead-time and reorder-level
sliders over film and ink stock charts with stockout days marked, summary cards, and the
forecast backtest table with recommended reorder levels](docs/erp-dashboard.png)

The screenshot above is the live dashboard for the seed (a chart rendered from
the same simulator and forecast output is in `docs/dashboard.svg`);
the live page is `make run`, then <http://127.0.0.1:8000/dashboard>. At the seed's current
reorder levels the 90-day simulation stocks out on 12 days per material; the
"Apply recommended reorder levels" button applies the forecast recommendation and the
stockouts disappear. Demand history behind the forecast is modelled, not observed, and
inventory values use labelled unit-cost assumptions - see Forecasting and simulation.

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
- Explainable findings: why a rule failed, with the smallest fix that passes
- Demand forecasting with a held-out backtest (moving average vs Holt)
- What-if inventory simulation with stockout and inventory-value trade-offs
- Fault-injection benchmark: 100 corrupted seeds, measured catch rate with misses analysed
- ERPNext import gate: validation refuses bad data before any network call, then REST import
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
| Validation | 33 rules over the seed: referential integrity, material requirement, capacity, unit conversion, quality gate, dates, commercial; every finding explains why it failed and the smallest change that would pass |
| Forecasting | Daily film/ink demand derived from the seed, moving-average vs Holt backtested on held-out days, recommended reorder levels from lead-time demand plus safety stock |
| Simulation | What-if inventory simulation (demand, reorder levels, opening stock, lead time) with stockout days, purchase orders and inventory value, plus a self-contained dashboard |
| Benchmark | 100 single-fault corruptions of the seed across ten categories; 88.0% caught (73 with an error, 15 warning-only, 12 missed and analysed) |
| Import gate | Seed validated first and refused on errors with zero network calls; clean seeds pushed to ERPNext over REST, idempotently, with a dry-run mode |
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
make test        # both suites: 335 engine tests, 294 API tests
make lint        # ruff over the repository, config in ruff.toml
make coverage    # both suites, coverage floors enforced
make eval        # query harness on the gold set (test half no longer blind), 85 per cent gate
make validate    # the validation CLI against demo/factory_seed.json
make benchmark   # fault-injection benchmark, writes docs/FAULT_INJECTION_BENCHMARK.md
make run         # the API on http://127.0.0.1:8000, SQLite, seed loaded
```

Measured on 2026-12-25 on Python 3.12.3: `make install`
completes, 629 tests pass (335 engine, 294 API), `ruff check .` reports nothing, coverage is 95 per
cent on the engine (95.08 measured, floor 92) and 96 per cent on the API
(96.29 measured, floor 93), the gold-set eval is 42 of 42 on its test half (after paraphrase broadening; no longer a blind figure, see `service/README.md`). A frozen paraphrase set written afterwards scored 13 of 31 at intent level on its first run; after a general planner broadening driven by a separate development set (40 of 40, tuned, not evidence), that frozen v1 set re-runs at 22 of 31 and a fresh frozen v2 set, written after the broadening was frozen and run once, scores 17 of 31. Both frozen sets are author-written, not stranger-blind. The fault-injection benchmark catches 88 of 100 injected faults, and the demo
seed exits 0.

`docker compose up` is the container path (Postgres + API, bound to localhost).
CI builds the image and smoke-tests it against SQLite, and the whole test
suite runs on SQLite. Docker Compose against Postgres has not been run end
to end, so the Postgres path is unverified. `make run` is the path exercised
locally.

## Start here

1. Read [the demo brief](docs/DEMO_BRIEF.md) for scope and implementation status.
2. Inspect [the synthetic seed](demo/factory_seed.json) to see the master and transaction-shaped records.
3. Run `make validate` to check the seed against the 33 rules and print the dry-run import plan. It never connects to ERPNext and never creates records.
4. Run `make run` and open <http://127.0.0.1:8000/docs> for the API, or ask it a question: `curl -s -X POST localhost:8000/query -H 'Content-Type: application/json' -d '{"question": "how much film do we need"}'`.
5. Open <http://127.0.0.1:8000/dashboard> for the what-if simulator, or run `python -m erp_validation.cli --forecast` and `--simulate` from `validation/` for the forecast backtest and the simulation summary.
6. Use [the operations playbook](docs/OPERATIONS_PLAYBOOK.md) as the walkthrough script.

Every finding now also carries an `explanation` (why the rule failed, with
the numbers and documents involved) and a `suggested_fix` (the smallest
change that would pass), in the CLI report and the `/validation` response
alike. On the pre-correction seed, for example, the QC gate explains that
the checkpoint claims a pass without measurements, inspector or timestamp,
and the fix names the evidence to record.

## Forecasting and simulation

The seed holds one sales order, not a demand history, so the daily demand
rate is derived from the seed itself: 12,000 units over the work order's 3
working days is 4,000 finished units a day, which explodes through the BOM
to 192 kg/day of film and 5.2 kg/day of ink. The history around that rate is
modelled deterministically (weekday pattern, slow trend, seeded noise) and
the report says so; the backtest holds out the last 14 of 60 working days.

Measured on that backtest: film MAE 12.882 kg for the moving-average
baseline against 14.993 kg for Holt, ink MAE 0.420 kg against 0.537 kg, so
the baseline wins on both materials. At a 5-day lead time the recommended
reorder levels are 991.7 kg of film and 28.8 kg of ink, against the seed's
750 kg and 20 kg, which cover 4.0 and 3.7 days of forecast demand.

The what-if simulator runs the seed's reorder policy forward. Over 90
working days at the seed rate, the current levels stock out on 12 days per
material (fill rate about 93 per cent, average inventory value 25,563 EGP
at the stated unit-cost assumptions). Raising the levels to the forecast
recommendation, rounded up to whole kilograms (992 kg film, 29 kg ink),
removes every stockout and raises average inventory value to 41,509 EGP. That trade-off - service level against cash tied in stock - is
the dashboard's whole point: sliders for demand, horizon, lead time, reorder
levels and opening stock, stock charts with stockout markers, and a button
that applies the recommended levels.

The seed currently reports 0 errors and 0 warnings. The pre-correction seed is
kept as `validation/fixtures/factory_seed.json` and still fails, which is what
the regression test pins. The seed changes behind the clean report — reorder
levels, opening stock, work-order end date, QC evidence — are documented in
[validation/README.md](validation/README.md).

## Fault-injection benchmark

A clean seed passing 33 rules proves the seed is clean, not that the rules
would notice corruption. `make benchmark` injects exactly one realistic fault
per variant into the seed - 100 variants, ten categories of ten - runs the
full engine on each, and records what fired. Measured result:

| Category | Injected | Caught (error) | Caught (warning only) | Missed | Catch rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| referential-integrity | 10 | 10 | 0 | 0 | 100.0% |
| stock-and-reorder | 10 | 4 | 3 | 3 | 70.0% |
| quantity-arithmetic | 10 | 9 | 0 | 1 | 90.0% |
| unit-mismatch | 10 | 6 | 2 | 2 | 80.0% |
| schedule-and-dates | 10 | 7 | 3 | 0 | 100.0% |
| capacity-overload | 10 | 8 | 1 | 1 | 90.0% |
| qc-evidence | 10 | 9 | 0 | 1 | 90.0% |
| missing-fields-and-metadata | 10 | 8 | 2 | 0 | 100.0% |
| duplicate-identifiers | 10 | 10 | 0 | 0 | 100.0% |
| commercial-sanity | 10 | 2 | 4 | 4 | 60.0% |
| **Total** | **100** | **73** | **15** | **12** | **88.0%** |

The catalogue deliberately includes faults this engine has no rule for: a
reorder level too low for the forecast but above one order's draw, opening
stock inflated by a misplaced zero, a BOM line that understates the recipe, a
unit relabelled from kilograms to grams or tonnes, a ten-times price typo.
Those 12 misses are
listed with an honest analysis of each in
[docs/FAULT_INJECTION_BENCHMARK.md](docs/FAULT_INJECTION_BENCHMARK.md). The
pattern: strong on internal consistency, blind to plausible-looking values
that are simply wrong, because nothing else in the seed states the truth.

## ERPNext import gate

The importer validates first and only then talks to ERPNext:

```bash
cd validation
python -m erp_validation.cli --import-erpnext --dry-run   # print every payload, no network calls
ERPNEXT_URL=https://erp.example.com ERPNEXT_API_KEY=... ERPNEXT_API_SECRET=... \
  python -m erp_validation.cli --import-erpnext           # the real import
```

If validation has errors the import is refused - findings printed with
explanations and fixes, non-zero exit, **zero network calls**. There is no
flag to skip the gate. A clean seed is pushed through the REST resource API
(company, warehouses, workstations, items with reorder levels, opening
stock, routing, BOM, customer, quotation, sales order, material request,
work order, quality inspection, delivery note - 24 records), checking
existence before each create so re-running does not duplicate. Credentials
come from the environment only (`ERPNEXT_URL` plus `ERPNEXT_API_KEY` /
`ERPNEXT_API_SECRET`, or `ERPNEXT_USERNAME` / `ERPNEXT_PASSWORD` for session
login); nothing is hardcoded or committed. Records are created as drafts;
nothing is submitted or posted.

Honest limitation: this has **not** been verified against a live ERPNext
instance - none is available here. It is covered by mocked-HTTP tests
(refusal, dry-run, call sequence, auth headers, API errors, partial failure)
and by the dry run. Field names follow the documented doctype schemas, but a
real site may have renamed item groups, warehouses or naming series; the
first real run belongs on a throwaway site, dry run read first. Mapping
assumptions are documented in `validation/erp_validation/erpnext_import.py`.

## Two-minute demo

1. **Validate** (20 seconds): `make validate` - 33 rules, 0 errors, 0 warnings,
   dry-run import plan. Then show it refusing bad data:
   `cd validation && python -m erp_validation.cli --seed fixtures/factory_seed.json`
   fails on the pre-correction seed, and every finding carries a `Why:` and a
   `Fix:` line.
2. **Explain** (20 seconds): `make benchmark` - 100 corrupted seeds, 88.0%
   caught, misses analysed in `docs/FAULT_INJECTION_BENCHMARK.md`. This is the
   proof the validation is measured, not asserted.
3. **Forecast** (30 seconds): `cd validation && python -m erp_validation.cli --forecast`
   - moving average beats Holt on both materials (film MAE 12.882 vs 14.993 kg);
   recommended reorder levels 991.7 kg film and 28.8 kg ink against the seed's
   750 and 20. Say plainly that the demand history is modelled.
4. **Simulate** (40 seconds): `make run`, open <http://127.0.0.1:8000/dashboard>.
   At current levels: 24 stockout material-days in 90 days. Click **Apply
   recommended reorder levels** (the button applies the recommendation
   rounded up to whole kilograms: 992 kg film, 29 kg ink): stockouts go to
   zero, average inventory value rises from 25,563 to 41,509 EGP at the
   stated unit-cost assumptions. Move
   the demand slider to show the trade-off move.
5. **Import gate** (10 seconds):
   `cd validation && python -m erp_validation.cli --import-erpnext --dry-run`
   prints the 24 ERPNext records that would be created, with zero network
   calls - and the same command refuses a corrupted seed before any call.

## Repository map

```text
demo/
  factory_seed.json       representative, fictional ERPNext-shaped records
  seed_factory.py         thin wrapper over the validation engine + import plan
validation/               domain validation engine, its tests and README
service/                  read-only FastAPI app, its tests, eval harness and README
docs/
  DEMO_BRIEF.md           scope, delivery status, controls
  OPERATIONS_PLAYBOOK.md  sales → production → dispatch walkthrough
  FAULT_INJECTION_BENCHMARK.md  100-fault benchmark results, misses analysed
  erp-dashboard.png       screenshot of the live what-if dashboard
  dashboard.svg           what-if simulation and forecast chart, rendered from real output
Makefile                  install / test / lint / coverage / eval / validate / benchmark / run
docker-compose.yml        Postgres + API for local demonstration
```

## Boundaries

- No credentials, real customer data, financial postings, or live inventory are stored here. The compose file's database password is a local-demo default, overridable with `POSTGRES_PASSWORD`, and the API port is bound to localhost because the API has no authentication.
- The validation engine is read-only and offline. The only code that connects to ERPNext is the import gate, only when explicitly run with credentials in the environment, and it creates draft records only - nothing is submitted or posted. It has not been verified against a live instance.
- The API serves exactly one document of each type and answers `503` rather than half-answering a database that holds more.
- The query layer is a deterministic planner by default, offline, with no API keys and no outbound calls. An optional text-to-SQL model adapter is off unless `ERP_QUERY_MODEL` is set, and its output passes the same two layers as everything else: a regex SQL guard that rejects unsafe shapes with a readable reason, and on SQLite an engine-level authorizer callback that denies any read outside the permitted tables however the statement is phrased. Postgres has no authorizer callback, so there the guard, the row cap and `statement_timeout` are what stands, and that path is unverified.
- Any production implementation must use approved master data, a controlled migration, and finance sign-off.

## Demo status

| Area | Status | Evidence |
| --- | --- | --- |
| Process design | Ready for walkthrough | `docs/OPERATIONS_PLAYBOOK.md` |
| Master-data example | Ready | `demo/factory_seed.json` |
| Seed validation | 33 rules, 0 errors, 0 warnings | `make validate`, `validation/` |
| API | Read-only, seed loaded on start | `make run`, `service/` |
| Query accuracy | 42/42 gold-set test half after paraphrase broadening (not blind); frozen paraphrases v1 13/31 first run (22/31 re-run after generalisation), frozen v2 17/31 run once, failures listed; dev set 40/40 tuned, not evidence | `make eval`, `service/README.md` |
| Forecast backtest | Moving average beats Holt on both materials (film MAE 12.882 vs 14.993 kg) | `GET /forecast`, `--forecast` |
| What-if simulation | Current levels: 12 stockout days per material in 90; recommended levels: 0 | `POST /simulate`, `/dashboard` |
| Fault-injection benchmark | 88.0% of 100 injected faults caught (73 error, 15 warning-only, 12 missed and analysed) | `make benchmark`, `docs/FAULT_INJECTION_BENCHMARK.md` |
| ERPNext import gate | Refuses invalid seeds with zero network calls; dry-run and mocked-HTTP tests pass; **not verified against a live ERPNext** | `--import-erpnext [--dry-run]` |
| Container path | Image built and smoke-tested in CI; Postgres not yet exercised end to end | `.github/workflows/api.yml` |
| Live ERPNext configuration | Out of scope | No environment integration |
