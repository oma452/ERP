# Fault-injection benchmark

The corrected demo seed passes all 33 rules with 0 errors and 0 warnings. That proves
the seed is clean; it says nothing about whether the rules would notice if it stopped
being clean. This benchmark measures that: it injects exactly one realistic fault per
variant into `demo/factory_seed.json` (100 variants, ten categories of ten), runs the
full engine on each variant, and records what fired.

Reproduce it with:

```bash
make benchmark        # or: cd validation && python -m erp_validation.cli --benchmark
```

The generator is deterministic - same seed, same 100 variants, same order, no randomness
and no clock - and lives in `validation/erp_validation/benchmark.py`.

## Definitions

- **Caught (error)**: at least one `ERROR` finding, or the seed no longer parses (a
  required field removed is refused by the schema layer before any rule runs; those are
  counted here and listed separately below).
- **Caught (warning only)**: no error, at least one `WARN`. The engine noticed, but a
  non-strict import gate would still let the data through.
- **Missed**: no error and no warning. The corrupted seed validates clean.

The catalogue deliberately includes faults a factory dataset really contains that this
engine has no rule for - a reorder level too low for the forecast but above one order's
draw, opening stock inflated by a misplaced zero, a BOM line that understates the
recipe, a unit relabelled from kilograms to grams or tonnes, duplicate warehouse and
workstation master records, a ten-times price typo. The score below is whatever it is;
the faults were not tuned to flatter it.

## Results

Baseline (uncorrupted seed): 0 errors, 0 warnings.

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
| duplicate-identifiers | 10 | 8 | 0 | 2 | 80.0% |
| commercial-sanity | 10 | 0 | 6 | 4 | 60.0% |
| **Total** | **100** | **69** | **17** | **14** | **86.0%** |

Overall catch rate **86.0%** (86 of 100); error-only catch rate **69.0%** (69 of 100). 3 of the error catches are schema-layer refusals, listed below.

Every caught variant's error/warning findings carried an explanation and a suggested fix: 83 of 83.

## Misses, and why

- **stock-and-reorder-07** (stock-and-reorder): film reorder level 700 kg: above one order's draw, below the 991.7 kg the forecast recommends. QTY-005 only compares the level with one order's draw (576 kg) and the projected balance (824 kg). Judging 700 kg too low needs the forecast's lead-time demand, which the validation rules do not consult.
- **stock-and-reorder-08** (stock-and-reorder): film opening stock inflated tenfold by a misplaced zero (14,000 kg). No rule checks whether a stock balance is plausible for the warehouse or the order size; a larger balance only makes every shortage check easier to pass.
- **stock-and-reorder-10** (stock-and-reorder): ink reorder level not recorded at all. A missing reorder level is treated as 'no trigger declared' and the shortage row still reports COVERED; no rule requires a reorder level on a raw material.
- **quantity-arithmetic-09** (quantity-arithmetic): BOM film line understated at 40 kg per 1,000 instead of 48 kg. The requirement is derived from the BOM, so a wrong recipe produces a wrong requirement that still reconciles with stock. Nothing in the seed states the true consumption to compare against.
- **unit-mismatch-06** (unit-mismatch): ink unit relabelled from KG to G, numbers unchanged. Grams are a known unit and the BOM conversion is declared, not derived from a unit family, so 15.6 'G' against 45 'G' on hand still reconciles. The engine checks that units agree, not that the chosen unit is the sane scale.
- **unit-mismatch-07** (unit-mismatch): film unit relabelled from KG to TON, numbers unchanged. Same gap as the gram relabel: tonnes are registered, the declared conversion still divides cleanly, and 576 'TON' against 1,400 'TON' passes every check.
- **capacity-overload-09** (capacity-overload): printing run time understated at 20 minutes per 1,000 instead of 38. A faster route only fits the window more easily. No rule knows the true run time, so optimistic routing data is invisible to a feasibility check.
- **qc-evidence-10** (qc-evidence): seal integrity reading 120 N/15mm, ten times the plausible value, inside its >= 8 limit. The limit is one-sided, so any reading above it is evidence. No rule checks a measurement for physical plausibility, only against the limit written beside it.
- **duplicate-identifiers-09** (duplicate-identifiers): finished-goods warehouse declared twice. Warehouses are indexed by name when the context is built, so the duplicate silently overwrites the first record and no rule counts master records.
- **duplicate-identifiers-10** (duplicate-identifiers): printing workstation declared twice. Same gap as the duplicate warehouse: workstations are looked up by name, and no rule checks the master list itself for duplicates.
- **commercial-sanity-05** (commercial-sanity): quoted rate keyed ten times too high (62.0 instead of 6.2). COST-001 only guards the floor. A quote far above standard reads as a healthy margin, so an overpricing typo is invisible.
- **commercial-sanity-06** (commercial-sanity): standard rate decimal-slipped to 0.485. The comparison still passes, with an implausible margin recorded as INFO. No rule bounds the margin from above.
- **commercial-sanity-09** (commercial-sanity): film grouped as Finished Good. Only the item the BOM builds has its group checked. A raw material grouped as a finished good is not examined by any rule.
- **commercial-sanity-10** (commercial-sanity): quoted rate exactly at standard, a zero-margin order. COST-001 fires strictly below standard. Pricing at standard, with no margin for conversion cost, passes as a 0.0 per cent margin INFO finding.

The pattern is consistent: the engine is strong on internal consistency - broken
references, disagreeing quantities, impossible schedules, missing QC evidence - and
blind to plausible-looking values that are simply wrong, because nothing else in the
seed states the truth to compare them against. Closing those gaps needs either master
data the seed does not carry (true recipe, true run times, warehouse capacity, price
bands) or rules that consult the forecast and simulation, which the validator
deliberately does not do today.

## Caught with a warning only

These were noticed, but a non-strict gate (`--strict` off) would import them:

- **stock-and-reorder-05** (stock-and-reorder): film reorder level back at 180 kg, below one order's draw [QTY-005]
- **stock-and-reorder-06** (stock-and-reorder): ink reorder level back at 12 kg, below one order's draw [QTY-005]
- **stock-and-reorder-09** (stock-and-reorder): film opening stock not recorded at all [QTY-005]
- **unit-mismatch-08** (unit-mismatch): sales order states no unit for its quantity [UOM-004]
- **unit-mismatch-09** (unit-mismatch): BOM states no unit for its base quantity [UOM-002]
- **schedule-and-dates-07** (schedule-and-dates): work order planned to start on a Saturday [DATE-003]
- **schedule-and-dates-09** (schedule-and-dates): delivery note posted after the promised delivery date [DATE-001]
- **schedule-and-dates-10** (schedule-and-dates): sales order records no order date [DATE-001]
- **capacity-overload-07** (capacity-overload): printing station declares no daily capacity [CAP-004]
- **missing-fields-and-metadata-02** (missing-fields-and-metadata): classification marks the dataset synthetic but does not forbid production use [SEED-001]
- **missing-fields-and-metadata-09** (missing-fields-and-metadata): posting policy no longer reads as a prohibition [SEED-004]
- **commercial-sanity-01** (commercial-sanity): quoted rate 4.00 against a 4.85 standard rate [COST-001]
- **commercial-sanity-02** (commercial-sanity): quoted rate a fraction below standard (4.84 against 4.85) [COST-001]
- **commercial-sanity-03** (commercial-sanity): quoted rate recorded as zero [COST-001]
- **commercial-sanity-04** (commercial-sanity): finished good has no standard rate to compare the quote against [COST-001]
- **commercial-sanity-07** (commercial-sanity): finished good grouped as Raw Material [UOM-002]
- **commercial-sanity-08** (commercial-sanity): quoted rate recorded as negative [COST-001]

## Schema-layer refusals

These variants never reached the rules; the typed parser refused them and named the
JSON path. They count as caught, but they measure the schema, not the 33 rules:

- **missing-fields-and-metadata-05** (missing-fields-and-metadata): generated_for section removed entirely. schema layer refused the seed: seed: missing required sections: generated_for
- **missing-fields-and-metadata-06** (missing-fields-and-metadata): quotation rate removed entirely. schema layer refused the seed: commercial_flow.quotation.rate: required field is missing
- **missing-fields-and-metadata-07** (missing-fields-and-metadata): delivery note warehouse removed entirely. schema layer refused the seed: production_flow.delivery_note.warehouse: required field is missing

## Full listing

| Fault | Category | Outcome | Rules fired | Expected rule fired |
| --- | --- | --- | --- | --- |
| referential-integrity-01 | referential-integrity | caught_error | REF-008 | yes |
| referential-integrity-02 | referential-integrity | caught_error | REF-001, REF-008 | yes |
| referential-integrity-03 | referential-integrity | caught_error | QTY-005, REF-001, UOM-003 | yes |
| referential-integrity-04 | referential-integrity | caught_error | REF-002 | yes |
| referential-integrity-05 | referential-integrity | caught_error | REF-002 | yes |
| referential-integrity-06 | referential-integrity | caught_error | REF-003 | yes |
| referential-integrity-07 | referential-integrity | caught_error | REF-004 | yes |
| referential-integrity-08 | referential-integrity | caught_error | REF-005 | yes |
| referential-integrity-09 | referential-integrity | caught_error | REF-006 | yes |
| referential-integrity-10 | referential-integrity | caught_error | REF-007 | yes |
| stock-and-reorder-01 | stock-and-reorder | caught_error | QTY-005 | yes |
| stock-and-reorder-02 | stock-and-reorder | caught_error | QTY-005 | yes |
| stock-and-reorder-03 | stock-and-reorder | caught_error | QTY-005 | yes |
| stock-and-reorder-04 | stock-and-reorder | caught_error | QTY-005 | yes |
| stock-and-reorder-05 | stock-and-reorder | caught_warning | QTY-005 | yes |
| stock-and-reorder-06 | stock-and-reorder | caught_warning | QTY-005 | yes |
| stock-and-reorder-07 | stock-and-reorder | missed | - | no |
| stock-and-reorder-08 | stock-and-reorder | missed | - | no |
| stock-and-reorder-09 | stock-and-reorder | caught_warning | QTY-005 | yes |
| stock-and-reorder-10 | stock-and-reorder | missed | - | no |
| quantity-arithmetic-01 | quantity-arithmetic | caught_error | QTY-003 | yes |
| quantity-arithmetic-02 | quantity-arithmetic | caught_error | QTY-003, QTY-004 | yes |
| quantity-arithmetic-03 | quantity-arithmetic | caught_error | QTY-003 | yes |
| quantity-arithmetic-04 | quantity-arithmetic | caught_error | QTY-003, QTY-006 | yes |
| quantity-arithmetic-05 | quantity-arithmetic | caught_error | CAP-001, CAP-003, QTY-001, QTY-002, UOM-003 | yes |
| quantity-arithmetic-06 | quantity-arithmetic | caught_error | QTY-001, UOM-003 | yes |
| quantity-arithmetic-07 | quantity-arithmetic | caught_error | QTY-001, UOM-003 | yes |
| quantity-arithmetic-08 | quantity-arithmetic | caught_error | QTY-004 | yes |
| quantity-arithmetic-09 | quantity-arithmetic | missed | - | no |
| quantity-arithmetic-10 | quantity-arithmetic | caught_error | QTY-003, QTY-004 | yes |
| unit-mismatch-01 | unit-mismatch | caught_error | UOM-001, UOM-003 | yes |
| unit-mismatch-02 | unit-mismatch | caught_error | UOM-002, UOM-004 | yes |
| unit-mismatch-03 | unit-mismatch | caught_error | UOM-002 | yes |
| unit-mismatch-04 | unit-mismatch | caught_error | UOM-004 | yes |
| unit-mismatch-05 | unit-mismatch | caught_error | UOM-004 | yes |
| unit-mismatch-06 | unit-mismatch | missed | - | no |
| unit-mismatch-07 | unit-mismatch | missed | - | no |
| unit-mismatch-08 | unit-mismatch | caught_warning | UOM-004 | yes |
| unit-mismatch-09 | unit-mismatch | caught_warning | UOM-002 | yes |
| unit-mismatch-10 | unit-mismatch | caught_error | UOM-004 | yes |
| schedule-and-dates-01 | schedule-and-dates | caught_error | DATE-001 | yes |
| schedule-and-dates-02 | schedule-and-dates | caught_error | DATE-001 | yes |
| schedule-and-dates-03 | schedule-and-dates | caught_error | DATE-001 | yes |
| schedule-and-dates-04 | schedule-and-dates | caught_error | CAP-002, CAP-003, DATE-001, DATE-003 | yes |
| schedule-and-dates-05 | schedule-and-dates | caught_error | DATE-002 | yes |
| schedule-and-dates-06 | schedule-and-dates | caught_error | DATE-002 | yes |
| schedule-and-dates-07 | schedule-and-dates | caught_warning | DATE-003 | yes |
| schedule-and-dates-08 | schedule-and-dates | caught_error | QC-003 | yes |
| schedule-and-dates-09 | schedule-and-dates | caught_warning | DATE-001 | yes |
| schedule-and-dates-10 | schedule-and-dates | caught_warning | DATE-001 | yes |
| capacity-overload-01 | capacity-overload | caught_error | CAP-003 | yes |
| capacity-overload-02 | capacity-overload | caught_error | CAP-003 | yes |
| capacity-overload-03 | capacity-overload | caught_error | CAP-003 | yes |
| capacity-overload-04 | capacity-overload | caught_error | CAP-003 | yes |
| capacity-overload-05 | capacity-overload | caught_error | CAP-003 | yes |
| capacity-overload-06 | capacity-overload | caught_error | CAP-004 | yes |
| capacity-overload-07 | capacity-overload | caught_warning | CAP-004 | yes |
| capacity-overload-08 | capacity-overload | caught_error | CAP-001 | yes |
| capacity-overload-09 | capacity-overload | missed | - | no |
| capacity-overload-10 | capacity-overload | caught_error | CAP-002, CAP-003, DATE-003 | yes |
| qc-evidence-01 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-02 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-03 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-04 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-05 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-06 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-07 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-08 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-09 | qc-evidence | caught_error | QC-002, QC-003 | yes |
| qc-evidence-10 | qc-evidence | missed | - | no |
| missing-fields-and-metadata-01 | missing-fields-and-metadata | caught_error | SEED-001 | yes |
| missing-fields-and-metadata-02 | missing-fields-and-metadata | caught_warning | SEED-001 | yes |
| missing-fields-and-metadata-03 | missing-fields-and-metadata | caught_error | SEED-002 | yes |
| missing-fields-and-metadata-04 | missing-fields-and-metadata | caught_error | DATE-002, SEED-002 | yes |
| missing-fields-and-metadata-05 | missing-fields-and-metadata | parse_error | - | yes |
| missing-fields-and-metadata-06 | missing-fields-and-metadata | parse_error | - | yes |
| missing-fields-and-metadata-07 | missing-fields-and-metadata | parse_error | - | yes |
| missing-fields-and-metadata-08 | missing-fields-and-metadata | caught_error | SEED-004 | yes |
| missing-fields-and-metadata-09 | missing-fields-and-metadata | caught_warning | SEED-004 | yes |
| missing-fields-and-metadata-10 | missing-fields-and-metadata | caught_error | REF-003 | yes |
| duplicate-identifiers-01 | duplicate-identifiers | caught_error | REF-006, SEED-003 | yes |
| duplicate-identifiers-02 | duplicate-identifiers | caught_error | SEED-003 | yes |
| duplicate-identifiers-03 | duplicate-identifiers | caught_error | SEED-003 | yes |
| duplicate-identifiers-04 | duplicate-identifiers | caught_error | QTY-001 | yes |
| duplicate-identifiers-05 | duplicate-identifiers | caught_error | CAP-001 | yes |
| duplicate-identifiers-06 | duplicate-identifiers | caught_error | QC-001 | yes |
| duplicate-identifiers-07 | duplicate-identifiers | caught_error | SEED-004 | yes |
| duplicate-identifiers-08 | duplicate-identifiers | caught_error | QTY-005, REF-001, UOM-003 | yes |
| duplicate-identifiers-09 | duplicate-identifiers | missed | - | no |
| duplicate-identifiers-10 | duplicate-identifiers | missed | - | no |
| commercial-sanity-01 | commercial-sanity | caught_warning | COST-001 | yes |
| commercial-sanity-02 | commercial-sanity | caught_warning | COST-001 | yes |
| commercial-sanity-03 | commercial-sanity | caught_warning | COST-001 | yes |
| commercial-sanity-04 | commercial-sanity | caught_warning | COST-001 | yes |
| commercial-sanity-05 | commercial-sanity | missed | - | no |
| commercial-sanity-06 | commercial-sanity | missed | - | no |
| commercial-sanity-07 | commercial-sanity | caught_warning | UOM-002 | yes |
| commercial-sanity-08 | commercial-sanity | caught_warning | COST-001 | yes |
| commercial-sanity-09 | commercial-sanity | missed | - | no |
| commercial-sanity-10 | commercial-sanity | missed | - | no |

## Limitations

- One fault per variant, injected into one small synthetic seed. Real corruption is
  often several faults at once, and interacting faults can mask each other.
- The catalogue is hand-written around what the 33 rules claim to check, plus the
  plausible-value faults listed above. It is a regression net and an honesty check,
  not a proof of coverage against arbitrary corruption.
- Catching a fault is not the same as diagnosing it: the listing records which rules
  fired, and the expected-rule column shows whether the rule that should have caught
  it was among them.
