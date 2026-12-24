# Demo Operations Playbook

## Walkthrough sequence

1. **Sales intake** — open `QTN-DEMO-2609-01`; show the 12,000-unit requirement for `FG-POUCH-500`.
2. **Commitment** — follow `SO-DEMO-2609-01` to its requested delivery date and customer reference.
3. **Planning** — show `BOM-FG-POUCH-500-001`; 1,000 pouches consume 48 kg film and 1.3 kg ink.
4. **Execution** — use `WO-DEMO-2609-01` and routing `RT-POUCH-01` to demonstrate printing, conversion, and final QC.
5. **Quality** — discuss seal integrity, print registration, and net count against the measured evidence on `QC-DEMO-2609-01`; dispatch is blocked until the checkpoint passes.
6. **Dispatch** — complete the story at `DN-DEMO-2609-01` from finished goods.

## Role handoffs

| From | To | Handoff | Control question |
| --- | --- | --- | --- |
| Sales Coordinator | Production Planner | Confirmed demand | Is the date feasible? |
| Production Planner | Warehouse Controller | Material request | Are components available and identified? |
| Shop-floor team | QC Inspector | Completed production | Does the batch meet the three criteria? |
| QC Inspector | Warehouse Controller | Released finished goods | Is dispatch blocked until QC passes? |
| Warehouse Controller | Finance Reviewer | Delivery evidence | Is billing review separate from physical dispatch? |

## Facilitator notes

Keep the demonstration in offline mode. Do not import, submit, post, or use the sample numbers for planning. `make validate` checks the seed against the 33 rules and prints the dry-run import plan; `make run` serves the same data read-only over HTTP. The point is to validate the sequence and ownership before deciding whether a real implementation is justified.
