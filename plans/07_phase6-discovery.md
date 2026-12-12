# Plan: Phase 6 Autonomous Discovery (Experiment D)

## Status: **Proposed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §10.5, §11.3, §12, §16 Phase 6  
**Ops update:** Free until **2026-12-13**. Keep Experiment D in the primary free-window schedule (do not drop D to save $5). Primary discovery corpus packed from **full P0**; optional complementary held-out pack if time/credit (free) allow.

## Objective

Run two independent discovery requests against the frozen ~2M full-P0 DISCOVERY corpus (≤12 ranked findings each), then independently adjudicate claims into verified vs candidate layers. Optionally run a second priced pair on held-out full-P0 filings to cover remainder of the ~7.65M inventory.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Two discovery replicates on primary ~2M full-P0 corpus; max 12 findings per run |
| D2 | Findings parsed against discovery schema; compound claims split |
| D3 | Independent human review: verified / partial / unsupported / unverifiable |
| D4 | Candidate vs verified graphs kept distinct; anonymous counterparties not merged without support |
| D5 | Cross-run overlap and claim-level validity scored; shadow ledger updated |
| D6 | Optional complementary held-out pack: executed under a separate plan hash **or** explicitly deferred with membership list |

All D*n* must be true before closure (D6 may be deferred with documentation).

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Live D | Two primary requests; discovery prompt contract |
| Optional D′ | Complementary held-out P0 pack (free-window) |
| Adjudication | Reviewer decisions; candidate vs verified |
| Ontology draft | Entities/relationships/signals pending plan 08 |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | Live D under plan hash | Two replicates or documented skip |
| V2 | Review coverage recorded | Model does not self-grade |
| V3 | Shadow/budget status | No open unknown_charge |
| V4 | No investment/returns claims | Research-only framing |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [04_phase3-gold-corpus-retrieval.md](04_phase3-gold-corpus-retrieval.md) | Full-P0 DISCOVERY corpus frozen |
| [05_phase4-experiments-ac-t3.md](05_phase4-experiments-ac-t3.md) | Prefer A/C first for comparability; during free window, D is not budget-sacrificed |

## Out of scope

- Predictive returns / stock-picking validation
- Full 25-company (P1) inference
- Automatic reserve diagnostics

## Pitfalls

1. Industry-level dependency ≠ bilateral commercial relationship.
2. Do not convert qualitative commentary into fabricated numeric signals.
3. Free window ends **2026-12-13** — prioritize primary D; D′ only if primary is done.
4. Do not claim the model “saw all P0” unless membership lists show it.
