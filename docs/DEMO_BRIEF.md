# Factory ERP Demonstrator — Delivery Brief

## Purpose

This is a controlled walkthrough of an ERPNext-style packaging operation. It presents one connected demand-to-dispatch scenario so reviewers can assess process design without exposing operational data or standing up a live environment.

## Scenario at a glance

Nile Harvest Foods (Demo) requests 12,000 stand-up pouches. The sales order drives a manufacturing material request, a work order through printing/conversion/QC, finished-goods receipt, and a dispatch reference. The source of truth is the synthetic seed in `demo/factory_seed.json`.

## Delivery workstreams

| Workstream | Artefact | Acceptance signal |
| --- | --- | --- |
| Commercial | Quotation and sales-order references | Item, quantity, date aligned |
| Planning | BOM, routing, material request | Material demand traceable to order |
| Shop floor | Work-order operation sequence | Workstations and QC handoff clear |
| Quality | Three inspection criteria | QC outcome recorded with measured evidence; dispatch is gated on the pass |
| Warehouse | RAW / WIP / FG location model | Movement stages are unambiguous |
| Finance | Control handoff only | No invoice or ledger is posted |

## Rollout posture

| Gate | Owner | Demonstrator position |
| --- | --- | --- |
| Master-data approval | Operations lead | Example only |
| Opening-stock reconciliation | Warehouse + finance | Example opening stock is in the seed so shortage can be netted; a real reconciliation is still required before any rollout |
| User acceptance | Process owners | Walkthrough-ready |
| Cutover authorization | Project sponsor | Not applicable |
| Live posting | Finance controller | Explicitly prohibited |

## Assumptions and exclusions

All identities, values, dates, workstation codes, and quantities are invented. The dataset illustrates structure and lets the validation engine exercise capacity, costing and inventory arithmetic on invented numbers; it is not evidence about legal compliance, tax treatment, actual customer history, or real inventory. The seed policy values behind the clean validation report (reorder levels, opening stock, work-order end date, QC measurements) are documented in `validation/README.md`. Any real rollout requires a separate discovery, data-cleaning, approval, and controlled migration phase.
