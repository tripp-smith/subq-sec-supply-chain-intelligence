# Plan: Phase 3 Gold Annotation, Corpus Families, and Local Retrieval

## Status: **Completed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §6, §9, §10.4, §16 Phase 3  
**Ops update:** SubQ Savant advertised **free until 2026-12-13**. Keep paid-rate **shadow** ledger; prioritize freezing full-P0 corpora and completing live A–D before free window ends.

## Objective

Freeze independent gold for the closed benchmark (16 questions) and Experiment B set (8), build DILUTION / EXPANSION / DISCOVERY corpora from the **full P0** normalized universe (all 8 issuers / 39 annuals), index local retrieval without gold leakage, and produce a priced execution plan for operator approval before Phase 4 live runs.

## Full P0 corpus policy

Inventory is ~7.28M local tokens (~7.65M with 5% uplift). A single request still cannot exceed admitted context (~4M advertised). **Full P0** means:

1. **Source universe** = every normalized P0 annual (no issuer dropped by policy; include ASML/TSM).
2. **Tier packing** fills each tier from that universe with whole filings / whole sections only; undershoot rather than exceed; no padding.
3. **Selection order (seeded, fixed before seeing model outputs):** round-robin across the eight tickers by role diversity (`NVDA, TSM, MU, ASML, FN, AVGO, ANET, MSFT`), newest filing first within ticker, until the tier token budget (with 5% uplift + overhead) is filled.
4. **T3 / DISCOVERY / EXPANSION 2M:** maximize issuer coverage under the packer; record which filings were included vs held out.
5. **T4/T5:** pack additional held-out full-P0 filings (same order) so stress tiers are supersets where feasible.
6. If complementary coverage of the remainder is useful after the primary 2M discovery run, propose a **second** priced discovery pack from held-out P0 filings (free-window opportunity)—do not silently merge into the frozen primary corpus.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Frozen **16** closed questions + gold (documented reduction only if annotation cannot finish); SubQ not sole adjudicator |
| D2 | Experiment B **eight**-question set with tier-specific gold; answerability transitions documented |
| D3 | DILUTION corpora for T0–T5 packed from **full P0** per policy above; required evidence invariant; layouts A/B seeds `[1729, 2718]` |
| D4 | EXPANSION 500K/2M nested from full P0; DISCOVERY ~2M from full P0 packer; membership/held-out lists recorded |
| D5 | Local retrieval index over the A/T3 (and C) document membership (BM25 + optional local embeddings; RRF k=60); no paid embeddings; no gold leakage |
| D6 | Oracle evidence union fits ≤32K or question set/budget adjusted before freeze |
| D7 | Priced plan under `runs/plans/`; admission **5% uplift**; shadow costs at paid floors; note free-until-2026-12-13 for actual billing; prior preflight shadow ~$0.0237 recorded; operator approval before live A |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Gold | `benchmarks/questions/`, `benchmarks/gold/`, rubrics; prefer non-ambiguous tables |
| Corpora | `corpus build --family all` with full-P0 packer; manifests under `data/corpora/` |
| Retrieval | `retrieval index`; `config/retrieval.yaml` |
| Plan | `plan --pilot --dry-run`; approved hash; free-window schedule note |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | `uv run python -m sec_supply_chain benchmark validate` | Gold/schema/invariance |
| V2 | `uv run python -m sec_supply_chain corpus build --family all` | Immutable `corpus_id` + hashes; all 8 tickers represented in T3/DISCOVERY membership **or** explicit held-out reason |
| V3 | `uv run python -m sec_supply_chain retrieval index` | Deterministic ranks; isolation tests |
| V4 | `uv run python -m sec_supply_chain plan --pilot --dry-run` | Priced plan; hash; free-window + shadow notes |
| V5 | Tests: dilution evidence present; full-P0 packer unit tests; no gold leakage | Green |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [03_phase2-sec-corpus.md](03_phase2-sec-corpus.md) | Full P0 normalized inventory (39 annuals) |
| [02_phase1-live-preflight.md](02_phase1-live-preflight.md) | Calibration; 5% uplift |

## Out of scope

- Live Experiment A–D execution (plans 05–07)
- Fabricating financial facts for templates
- Dropping ASML/TSM from the source universe to “make packing easy”
- Assuming the entire 7.65M fits in one request

## Pitfalls

1. Do not choose dilution distractors after seeing model results.
2. A15/A16 must stay unanswerable across dilution tiers or be replaced before freeze.
3. Prefer reducing the **question** set over thinning the **issuer** universe if annotation time is short.
4. Preflight live generation limit is already **5/5**.
5. Shadow ledger still uses paid floors even while preview is free; do not delete cost accounting.
6. Free window ends **2026-12-13** — freeze corpora/gold and schedule live runs before then.
7. Avoid gold that depends on unresolved ambiguous tables (~7300 flagged) until manually checked.
