# Implementation review: Plan 04 Phase 3 gold / corpora / retrieval

**Date:** 2026-12-07  
**Verdict:** **COMPLETE**  
**External review:** Claude CLI OAuth expired; **agent sign-off** used per plan-workflow (blocking D*/V* all green locally).

## Definition of done

| # | Result | Evidence |
|---|--------|----------|
| D1 | ✅ | 16 closed questions + gold under `benchmarks/`; `review_status: provisional_local_evidence`; SubQ not sole adjudicator |
| D2 | ✅ | 8 Experiment B questions with tier gold in `benchmarks/gold/expansion_b_gold.json` |
| D3 | ✅ | DILUTION T0–T5 layouts A/B; T0 = required evidence blocks (~9k tok); T1/T2 = blocks + packed filings; T3–T5 force whole required + pack; seeds 1729/2718 |
| D4 | ✅ | EXPANSION E500K/E2M + DISCOVERY D2M; membership/held-out in manifests; T3/E2M/D2M cover all 8 issuers |
| D5 | ✅ | BM25-only index on T3 LA (`data/indexes/dilution_T3_LA_*`); gold isolation assert; no paid embeddings |
| D6 | ✅ | Oracle evidence union ~607 tokens (`benchmark validate`); fits ≤32K |
| D7 | ✅ | `runs/plans/pilot_a8cec72bd38efe43.json`; plan hash `a8cec72bd38efe43…`; shadow ~$3.1810 incl. preflight; free-until-2026-12-13 noted; operator approval required |

## Verification matrix

| Step | Result |
|------|--------|
| V1 `benchmark validate` | ✅ 16+8; oracle 607; required filings present; A15/A16 insufficient |
| V2 `corpus build --family all` | ✅ 15 artifacts; T3/D2M/E2M all 8 tickers |
| V3 `retrieval index` | ✅ BM25 passages 24129; isolation checks |
| V4 `plan --pilot --dry-run` | ✅ priced plan + hash; free-window note |
| V5 tests | ✅ 43 passed (packer force/soft required; retrieval isolation) |

## Key measured finding

Required gold filings (NVDA + FN + ASML 20-F) sum to ~905k uplifted tokens. Tiers ≤1M cannot keep whole required filings *and* meaningful distractors, so T0–T2/E500K preserve the evidence invariant via required BLOCK/TABLE excerpts, then pack whole filings into remaining budget.

## Key files

- `benchmarks/questions/`, `benchmarks/gold/`
- `src/sec_supply_chain/{corpus,retrieval,benchmark,plan}.py`
- `data/corpora/{dilution,expansion,discovery}/`
- `data/indexes/`
- `runs/plans/pilot_a8cec72bd38efe43.json`

## Deferrals

- Gold remains `provisional_local_evidence` pending optional human spot-check before live A
- Local embeddings / RRF fusion deferred; BM25-only labeled baseline
- Strict whole-filing nesting T0⊂T1 not applicable (T0 is block-excerpt mode by design)
- Live Experiment A–D execution remains plans 05–07
