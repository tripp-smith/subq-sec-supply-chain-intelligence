# Plan: Phase 5 Evidence Expansion (B) and Stress Tiers (A T4/T5)

## Status: **Proposed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §10.3, §10.2 stress, §6.2 admission, §16 Phase 5  
**Ops update:** Free until **2026-12-13** — treat B and T4/T5 as **in-scope for the free window**, not first cuts for budget. Still admit only when context/headroom checks pass. Pack stress tiers from **full P0** held-out filings.

## Objective

Run Experiment B nested evidence expansion (500K and 2M) and, where safely admissible, Experiment A stress tiers T4/T5 using full-P0-packed supersets. Document rejection/skip rather than claiming four-million-token testing if admission fails.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Experiment B: one request each at 500K and 2M; paired transition table |
| D2 | Admission policy applied; T4/T5 only if upper-bound input + output + headroom within confirmed limits |
| D3 | A T4 and/or T5 two-layout runs completed **or** explicit skip/rejection with reason |
| D4 | No padding; undershoot preferred; membership drawn from full P0 packer supersets |
| D5 | Shadow ledger updated at paid floors; free-window actual billing noted separately |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Experiment B | Expansion corpora runs; case transition table |
| Stress A | T4/T5 from full-P0 supersets or documented inadmissible/skipped |
| Telemetry | Actual tokens vs nominal tiers |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | Live B under approved/amended plan | Both tiers or documented cut |
| V2 | Admission logs for T4/T5 | Safe admit or skip |
| V3 | Budget/shadow status | Recorded; unknown_charge clear |
| V4 | No false claim of full-4M or full-7.65M-in-one-request testing | Accurate reporting |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [05_phase4-experiments-ac-t3.md](05_phase4-experiments-ac-t3.md) | Core A/C through T3 |
| [04_phase3-gold-corpus-retrieval.md](04_phase3-gold-corpus-retrieval.md) | B gold and full-P0 expansion corpora |

## Out of scope

- Experiment D (plan 07)
- Max-effort or other-model comparisons
- Spending after free window without a new priced plan

## Pitfalls

1. B deltas are not pure length effects — content changes deliberately.
2. 5% uplift may make 3.8M inadmissible; shrink or skip — free does not waive admission.
3. Context/payload limit errors need a new priced plan and approval — no automatic resize-and-retry loop.
4. Schedule before **2026-12-13** while preview pricing holds.
