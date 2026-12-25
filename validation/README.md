# Seed validation engine

A domain engine that checks the synthetic factory seed in `demo/factory_seed.json`
and refuses to call it importable when it is not. `demo/seed_factory.py` is now a thin wrapper over this engine; it used to
assert that a handful of JSON keys existed and then print ten hardcoded
strings whatever the data said.

Standard library only at runtime. `pytest` runs the tests and `pytest-cov`
measures coverage; both come from `requirements-dev.txt`. `ruff` lints and
comes from `service/requirements-dev.txt`, which `make install` at the
repository root installs alongside this package.

## What it checks

The seed is parsed into typed models for every section (company, warehouses,
items, workstations, routing, BOM, customer, quotation, sales order, material
request, work order, QC checkpoint, delivery note, controls). A seed that does
not match the schema fails with the JSON path that caused it. 33 rules then run
over the parsed data:

| Group | Rules | What they prove |
| --- | --- | --- |
| Seed | `SEED-001`..`004` | the dataset is marked synthetic, the company/currency/fiscal year are stated, document references are unique, roles and the posting policy exist |
| Referential | `REF-001`..`008` | every referenced item, warehouse, workstation, routing, BOM and customer exists, every document in the chain is for the item the BOM builds, and quotation -> sales order -> material request -> work order -> QC -> delivery note is a closed chain |
| Quantity | `QTY-001`..`006` | gross material requirement from the BOM against order quantity and batch size, quantity agreement across the chain, and a shortage report netted against on-hand stock and reorder levels |
| Unit of measure | `UOM-001`..`004` | finished goods in counts and components in kilograms convert through a declared factor, not a guess |
| Capacity | `CAP-001`..`004` | routing minutes for the quantity the plan actually builds, judged station by station against that station's own declared daily capacity and the working days in the window, with the tightest station named |
| Quality | `QC-001`..`003` | every measurement satisfies the limit written beside it, the checkpoint names an inspector and a timestamp, and nothing is dispatched before it passes |
| Dates | `DATE-001`..`003` | documents fall in a workable order inside the fiscal year, on working days |
| Commercial | `COST-001` | the quoted rate is not below the standard rate |

Every finding carries a rule id, a severity (`ERROR`, `WARN`, `INFO`) and a
message that names the record and the numbers involved. `ERROR` means the data
is wrong. `WARN` means the data does not say, so the engine had to assume
something, and it prints the assumption. `INFO` is the arithmetic the engine
did, so a reviewer can check it by hand.

## Explainable findings

Every finding also carries an `explanation` and a `suggested_fix`, in the
text report (`Why:` / `Fix:` lines), the `--json-out` output and the API's
`/validation` response. The explanation says why the rule failed with the
actual numbers and documents involved; the fix is the smallest concrete
change that would make the rule pass, stated as a value to set. The
inventory, capacity, quality and referential families compute their fixes
from the context; other rules get a generic explanation from their title.
Examples from the pre-correction fixture:

- `REF-003` on `PRN-01`: the routing runs on a workstation the master does
  not declare; the fix is to add `PRN-01` to the workstations section with
  `minutes_per_day`.
- `QC-002`: the checkpoint claims `PASS - illustrative` with no outcome
  field, measurements, inspector or timestamp; the fix lists the evidence to
  record, one measurement per criterion with value, unit and limit.
- A stock shortage states the requirement, the on-hand balance and the exact
  quantity to add; a capacity failure names the bottleneck station, its load
  and minutes per day, and the earliest `planned_end` that fits.
- A reorder level below one order's draw is explained as a trigger that
  fires only after stock is already short, with the level to raise it to.

## Run it

```bash
cd validation
python -m erp_validation.cli                      # validates ../demo/factory_seed.json
python -m erp_validation.cli --seed ../demo/factory_seed.json --plan-out plan.json
python -m erp_validation.cli --calendar double --strict
python -m erp_validation.cli --list-rules
python -m erp_validation.cli --forecast            # demand forecast + backtest
python -m erp_validation.cli --simulate            # 90-day what-if summary
python -m erp_validation.cli --benchmark           # 100-fault injection benchmark
python -m erp_validation.cli --import-erpnext --dry-run   # ERPNext import gate, no network calls
python -m erp_validation.cli --simulate --days 180 --demand-multiplier 2 --lead-time-days 7
```

Exit codes: `0` everything held, `1` at least one rule failed, `2` the seed could
not be read or parsed. JSON output is rounded to three decimals, so no quantity
carries a binary-float tail. Useful flags: `--json-out` for the full machine-readable
result, `--report` to also write the text report, `--calendar
single|double|continuous`, `--hours-per-shift`, `--shifts`, `--efficiency`,
`--scrap`, `--tolerance`, `--assume-zero-stock`, `--no-positional-links`,
`--strict` (warnings become failures).

```bash
python -m pytest                                    # 248 tests, including one corrupted seed per rule
python -m pytest --cov=erp_validation               # 93 per cent of statements
python -m ruff check ..                             # nothing, config in ../ruff.toml
```

The coverage number is measured, not estimated: 94.21 per cent of statements
on 2026-12-24, with `make coverage` at the repository root failing below 92. The two
modules a tracer cannot see from the subprocess tests, the CLI and the report
renderer, are covered by `tests/test_cli_inprocess.py`, which calls `main()` and
`render()` directly.

## The capacity calendar is an assumption, and the report says so

The seed declares no working calendar, so capacity cannot be judged without one.
The default is one eight-hour shift, Monday to Friday, no holidays, 100 per cent
productive. Every capacity number in the report is conditional on that calendar,
and `--calendar`/`--hours-per-shift`/`--efficiency` let a reviewer try another.
The same applies to on-hand stock: where a seed records none, the engine
reports the requirement and the reorder level and refuses to invent a
shortage from missing data. `--assume-zero-stock` makes that assumption
explicit.

## The seed as it stands

`demo/factory_seed.json` passes cleanly: **0 errors, 0 warnings, exit 0**. Strict
mode passes too.

Three of those zeros came from changing policy numbers rather than filling gaps,
and each was chosen to be the smallest defensible change:

| Decision | Value | Why |
| --- | --- | --- |
| film reorder level | 180 -> 750 kg | one order draws 576 kg, so a 180 kg trigger fires only after stock is already short. 750 kg is one order's draw plus about 30 per cent safety, not the order quantity itself |
| ink reorder level | 12 -> 20 kg | same logic: one order draws 15.6 kg, so the level sits at 15.6 plus 28 per cent safety |
| `CVR-02` capacity | 480 -> 600 minutes per day | a modelling choice: the converter runs a ten-hour station day, which is how a converter is usually crewed. Capacity is judged per station, so this declaration is not needed to make the plan fit; it changes which station is the tightest one (PRN-01 at 0.95 of the window, not CVR-02) |

Opening stock moved with the reorder levels so the balance after issue stays
above them: 1,400 kg of film (824 kg left) and 45 kg of ink (29.4 kg left).

### What the correction changed

The pre-correction seed is kept as `validation/fixtures/factory_seed.json`, and
`tests/test_engine.py::test_original_seed_open_defects_are_pinned` still pins its
five error findings across three rules. `tests/test_corrected_seed.py` asserts that the shipped seed passes,
that no business fact changed (customer, items, quantities, rates, routing
times), and that the set of edited field paths is exactly the documented list, so
an undocumented edit to the seed fails the suite.

| Change | Why |
| --- | --- |
| added a `workstations` section: `PRN-01`, `CVR-02`, `QC-01`, each with a description and minutes per day | the routing ran on three workstations that did not exist |
| work order planned end moved from `2026-09-22` to `2026-09-23` | the original correction was driven by a route-total check that has since been replaced. On the current model a two-day window also fits (456, 528 and 144 minutes against 960 per station), so the three-day window is now a lead-time choice, not a requirement |
| QC record given `outcome: PASS`, `inspector: QC Inspector`, `checked_at`, one measurement per criterion, `rejected_quantity: 0` | `"PASS - illustrative"` was a typed-in pass, not inspection evidence |
| explicit back-references on the sales order, material request, work order, QC checkpoint and delivery note | the chain was only implied by nesting, so an import carried no traceability |
| `uom: Nos` on the BOM base quantity and on all five documents | the unit of every quantity was being assumed |
| `on_hand` on all three items: 1,400 kg film, 45 kg ink, 0 finished goods | no opening stock, so no shortage could be netted against anything |
| film reorder level 180 -> 750 kg, ink 12 -> 20 kg | a trigger below one order's draw fires only once stock is already short |
| `CVR-02` capacity 600 minutes per day | the converter is crewed for a ten-hour day, so its 528 minutes are judged against 600 rather than 480 |
| `order_date` on the sales order, `posting_date` on the delivery note | neither document could be placed in time |

`on_hand` is the field the engine reads as the opening balance. Nothing else about
the scenario moved: same customer, same three items, same 12,000 units, same
4.85 and 6.2 rates, same routing times, same delivery date.

## Forecasting and simulation

`erp_validation/forecasting.py` and `erp_validation/simulation.py` live in
this package because they are standard-library only and derive everything
from the same typed seed the rules check; the service exposes them through
the same bridge as validation, so no heavy forecasting dependency is added.

The seed holds one sales order, not a demand history. The daily demand rate
is derived from the seed (12,000 units over the work order's 3 working days
= 4,000 finished units/day, exploded through the BOM to 192 kg/day of film
and 5.2 kg/day of ink, assuming the order repeats back to back). The history
around that rate is modelled deterministically - weekday pattern, slow
trend, seeded noise - and every report states that assumption. Two methods
are backtested on the held-out last 14 of 60 working days: a moving-average
baseline and Holt's linear-trend smoothing. Measured MAE: film 12.882 kg
(moving average) vs 14.993 kg (Holt); ink 0.420 kg vs 0.537 kg. The winner
forecasts the next 14 days, and the recommended reorder level is mean
forecast demand x lead time + safety stock (`service_z` x backtest RMSE x
sqrt(lead time)). At 5 days lead: 991.7 kg film and 28.8 kg ink recommended,
against the seed's 750 kg and 20 kg (4.0 and 3.7 days of forecast demand).

`simulation.py` runs an (s, S) replenishment policy forward over working
days: when inventory position (stock plus on-order) falls to the reorder
level `s`, order up to `S = s + lot size`, arriving after the lead time.
Demand multiplier, horizon, lead time, reorder levels, opening stock, lot
sizes and unit costs are all parameters. The seed declares no raw-material
rates, so unit costs are labelled planning assumptions (film 85 EGP/kg, ink
320 EGP/kg by default). Measured over 90 days at the seed rate: the current
levels stock out on 12 days per material with average inventory value
25,563 EGP; the recommended levels, rounded up to whole kilograms
(992 kg film, 29 kg ink), stock out on 0 days at 41,509 EGP average. Unmet demand is recorded and lost; no backorder queue is kept.

## Fault-injection benchmark

`erp_validation/benchmark.py` measures whether the rules notice corruption:
100 variants of the clean seed, exactly one realistic fault each, ten
categories of ten (referential integrity, stock and reorder, quantity
arithmetic, unit mismatch, schedule and dates, capacity overload, QC
evidence, missing fields and metadata, duplicate identifiers, commercial
sanity). Each variant runs the full engine; the outcome is caught with an
error, caught with a warning only, or missed. Measured: **86.0% caught**
(69 error, including 3 schema-layer refusals; 17 warning-only; 14 missed).
The catalogue deliberately includes plausible-value faults the engine has no
rule for - inflated opening stock, an understated BOM line, a KG-to-G unit
relabel, duplicate warehouse/workstation masters, a ten-times price typo -
and every miss is analysed in
[../docs/FAULT_INJECTION_BENCHMARK.md](../docs/FAULT_INJECTION_BENCHMARK.md),
regenerated by `make benchmark` at the repository root. The generator is
deterministic and the published numbers are pinned by tests, so a rule change
that alters detection fails the suite until the report is regenerated.

## ERPNext import gate

`erp_validation/erpnext_import.py` is the step after the dry-run plan. It
validates the seed with this engine first and **refuses on any error**:
findings printed with explanations and fixes, non-zero exit, zero network
calls, no flag to skip the gate. `--dry-run` validates and prints the exact
24 records and payloads that would be created, also with zero network calls.
A clean seed is pushed through the REST resource API
(`/api/resource/<DocType>`): company, warehouses, workstations, items with
reorder levels, opening stock as Material Receipt stock entries, operations,
routing, BOM, customer, quotation, sales order, material request, work
order, quality inspection with readings, delivery note. Existence is checked
before each create, so re-running does not duplicate; opening stock is only
created when its item was newly created. A non-2xx response stops the import
and reports the partial state plainly - created, existing, failed, pending -
with no rollback claimed. Records are drafts; nothing is submitted or posted.

Credentials come from the environment only: `ERPNEXT_URL` plus
`ERPNEXT_API_KEY` / `ERPNEXT_API_SECRET` (token auth, preferred) or
`ERPNEXT_USERNAME` / `ERPNEXT_PASSWORD` (session login). Mapping assumptions
(item groups as written in the seed, reorder quantity equal to the level,
routing minutes per 1,000 carried into `time_in_mins`, QC reading fields,
document references sent as `name`) are documented in the module docstring.

**Not verified against a live ERPNext instance** - none is available here.
Coverage is mocked-HTTP tests (refusal with zero calls, dry-run, successful
sequence, token and session auth headers, API error and partial-failure
reporting) plus the dry run. First real run: throwaway site, dry run first.

## Synthetic data

`demo/factory_seed.json` is synthetic. Every company, customer, item, quantity,
rate, date and reference in it is invented for a portfolio walkthrough. The
engine itself is read-only and holds no credentials; the only code that
connects to ERPNext is the import gate above, only when explicitly run with
credentials in the environment, and it creates draft records only.

## Add this to the repository README

> **Validation.** `validation/` holds a domain engine that checks
> `demo/factory_seed.json` against 33 rules: referential integrity across the
> quotation-to-dispatch chain, material requirement against order quantity and
> reorder levels, capacity against the work-order window and a shift calendar,
> unit conversion between finished goods and components, and a quality gate that
> refuses dispatch before a measured pass. Run `cd validation && python -m
> pytest` for the tests, or `python -m erp_validation.cli --seed
> ../demo/factory_seed.json` for the report. The engine exits non-zero when the
> data does not hold up. The seed currently reports 0 errors and 0 warnings. The
> seed data is synthetic.
