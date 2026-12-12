# Plan: Phase 7 Scoring, Reporting, and Investment Decision

## Status: **Proposed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §13–§14, §18, §16 Phase 7

## Objective

Offline-score all executed runs, publish reproducible reports and exports with provenance, apply the failure taxonomy, and issue an Expand / Constrain / Diagnose / Stop recommendation. Partial results must still produce honest reports listing skipped experiments.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | `evaluate` produces per-answer records, aggregate metrics with correct denominators (NA for zero dens), failure codes (§13.2–§13.5) |
| D2 | Reports: `corpus_inventory.md`, `preflight.md`, `benchmark_results.md`, `failure_analysis.md`, `supply_chain_intelligence.md`, `dashboard.html` (dark default + light option) |
| D3 | Exports: entities/relationships/production_signals parquet, dependency_matrix.csv, supply_chain.graphml, answers.jsonl, claims/scores parquet, usage_ledger.csv |
| D4 | Decision memo answers operational context, retrieval comparison, whether more credit is warranted, and next experiment (§14, §18) |
| D5 | Model-generated claims visually/textually distinct from independently verified findings; no invented chart data |
| D6 | Offline report generation works from fixtures and partial results (pytest) |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Scoring | Citation/quote/gold/calc metrics; capacity gates descriptive only |
| Reporting | Markdown + Plotly dashboard |
| Exports | Parquet/CSV/GraphML + usage ledger |
| Decision | Expand / Constrain / Diagnose / Stop |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | `uv run python -m sec_supply_chain evaluate` | Scores + failure codes |
| V2 | `uv run python -m sec_supply_chain report` | All listed artifacts or explicit missing status |
| V3 | `uv run python -m sec_supply_chain budget status` | Ledger export aligns with `exports/usage_ledger.csv` |
| V4 | Fixture-based offline report tests (§17.1) | No fabricated series |
| V5 | Pilot completion checklist §17.2 marked with status per component | Honest partials OK |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [05_phase4-experiments-ac-t3.md](05_phase4-experiments-ac-t3.md) | Core executed results (minimum for meaningful memo) |
| [06_phase5-expansion-stress.md](06_phase5-expansion-stress.md) | If executed |
| [07_phase6-discovery.md](07_phase6-discovery.md) | If executed |
| [03_phase2-sec-corpus.md](03_phase2-sec-corpus.md) | Inventory report inputs |

## Out of scope

- Automatically spending further credit
- 180+ task expansion or multi-model bakeoff
- Claiming statistical population effects from two layouts / batched answers

## Pitfalls

1. Do not pool 192 batched answers as 192 independent questions.
2. Relative retention vs T0 is meaningless if T0 accuracy is near zero.
3. Research success ≠ readiness gates met; credible negative results are valid outcomes.
