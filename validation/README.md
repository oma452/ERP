# Seed validation engine

A domain engine that checks the synthetic factory seed in `demo/factory_seed.json`
and refuses to call it importable when it is not. It replaces the 35-line
`demo/seed_factory.py`, which asserted that a handful of JSON keys existed and
then printed ten hardcoded strings whatever the data said.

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

## Run it

```bash
cd validation
python -m erp_validation.cli                      # validates ../demo/factory_seed.json
python -m erp_validation.cli --seed ../demo/factory_seed.json --plan-out plan.json
python -m erp_validation.cli --calendar double --strict
python -m erp_validation.cli --list-rules
```

Exit codes: `0` everything held, `1` at least one rule failed, `2` the seed could
not be read or parsed. JSON output is rounded to three decimals, so no quantity
carries a binary-float tail. Useful flags: `--json-out` for the full machine-readable
result, `--report` to also write the text report, `--calendar
single|double|continuous`, `--hours-per-shift`, `--shifts`, `--efficiency`,
`--scrap`, `--tolerance`, `--assume-zero-stock`, `--no-positional-links`,
`--strict` (warnings become failures).

```bash
python -m pytest                                    # 160 tests, including one corrupted seed per rule
python -m pytest --cov=erp_validation               # 94 per cent of statements
python -m ruff check ..                             # nothing, config in ../ruff.toml
```

The coverage number is measured, not estimated: 94 per cent of statements on
2026-12-23, with `make coverage` at the repository root failing below 92. The two
modules a tracer cannot see from the subprocess tests, the CLI and the report
renderer, are covered by `tests/test_cli_inprocess.py`, which calls `main()` and
`render()` directly.

## The capacity calendar is an assumption, and the report says so

The seed declares no working calendar, so capacity cannot be judged without one.
The default is one eight-hour shift, Monday to Friday, no holidays, 100 per cent
productive. Every capacity number in the report is conditional on that calendar,
and `--calendar`/`--hours-per-shift`/`--efficiency` let a reviewer try another.
The same applies to on-hand stock: the seed records none, so the engine reports
the requirement and the reorder level and refuses to invent a shortage from
missing data. `--assume-zero-stock` makes that assumption explicit.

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

## Synthetic data

`demo/factory_seed.json` is synthetic. Every company, customer, item, quantity,
rate, date and reference in it is invented for a portfolio walkthrough. Nothing
here connects to ERPNext, holds credentials, or posts, submits or imports a
record: the engine is read-only and the import plan is a dry run.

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
