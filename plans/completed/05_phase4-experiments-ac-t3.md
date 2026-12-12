# Plan: Phase 4 Experiments A/C Through T3

## Status: **Completed** (2026-12-07) — with documented deferrals (A_T2 B / A_T3 provider disconnects)

**Review source:** [spec.md](../spec.md) §10.1–§10.4, §16 Phase 4  
**Ops update:** SubQ free until **2026-12-13**. Do **not** drop A/C scope for $5 anxiety during the free window; still record shadow cost at paid floors. Confirm console free/preview status before first live A call.

## Objective

Execute gated live evaluation for context dilution (Experiment A) through T3 and retrieval/reasoning diagnostics (Experiment C) on **full-P0-packed** corpora, under an approved plan hash. Produce comparable T0 vs T3 plus oracle/retrieval/no-evidence baselines, or document a technical blocker.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Live runs only with `--plan-hash` matching frozen plan; refuse if corpus/prompt/config hashes changed |
| D2 | Experiment A: T0–T3 both layout seeds (or skip recorded); 16 questions batched per request; corpora from full-P0 packer |
| D3 | Experiment C: oracle ≤32K, retrieval ≤64K, no-evidence ≤4K, two replicates; reuse A/T3 as direct-context |
| D4 | Independently reviewed sample; parse/schema/citation checks recorded |
| D5 | Shadow ledger updated; $1 reserve policy retained for post-free planning; unknown-charge blocks further live work |
| D6 | Operator confirms free-window / console billing status (and autotopup) before first live A call |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Runner | Gated order: A T0, C short baselines (interchangeable before A/T3), A T1–T3 |
| Artifacts | `runs/requests/`, `runs/responses/`, telemetry |
| Review | Sample adjudication separate from model self-grade |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V0 | Operator console confirmation (free until date, autotopup, org limits) | Recorded non-secret |
| V1 | `uv run python -m sec_supply_chain run --plan-hash APPROVED_HASH --live` | Only planned IDs |
| V2 | Budget status | Shadow tracked; no unknown_charge left open |
| V3 | Response artifacts + incomplete/invalid flags | No silent re-prompt |
| V4 | Partial evaluate on executed tiers | Metrics denominators correct |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [04_phase3-gold-corpus-retrieval.md](04_phase3-gold-corpus-retrieval.md) | Frozen gold, full-P0 corpora, priced approved plan |
| [02_phase1-live-preflight.md](02_phase1-live-preflight.md) | Access and calibration |

## Out of scope

- A T4/T5 (plan 06) — but schedule them in the free window after T3 if time allows
- Experiment B and D
- Unbatched diagnostics unless separately approved

## Pitfalls

1. Batch interference: 16 answers in one request are not independent trials.
2. Free preview does not prove T5 admission or remove output-cap risk.
3. Inspect early outputs for technical completeness only; schema changes need versioned reruns.
4. After **2026-12-13**, paid rates may apply — finish core A/C before then if possible.
5. Keep 5% uplift; small preflight success does not authorize ignoring admission checks.
