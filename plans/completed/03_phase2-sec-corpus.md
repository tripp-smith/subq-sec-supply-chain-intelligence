# Plan: Phase 2 SEC Acquisition, Normalization, and Inventory

## Status: **Completed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §3–§5, §6.1, §16 Phase 2  
**Calibration source:** [02_phase1-live-preflight.md](02_phase1-live-preflight.md) / [reports/preflight.md](../../reports/preflight.md)

## Objective

Acquire public P0 annual filings for the eight-issuer universe (or document missing years), normalize with stable evidence IDs, maintain immutable manifests, and produce a measured/estimated token inventory. No SubQ credit consumption; SEC reads only under fair-access rules.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | P0 eight issuers resolved by CIK; ticker/name resolution persisted; cutoff `2026-12-07T04:59:59Z` / filing start `2021-01-01` enforced |
| D2 | Up to five most recent annual primary docs (10-K/20-F) per P0 company before cutoff acquired or missing/skipped recorded with reasons |
| D3 | Aggregate SEC traffic ≤ 2 rps; `SEC_USER_AGENT` required (fail closed if missing/no email); cache by accession/hash; no error HTML stored as filings |
| D4 | Manifest fields per §4.3; raw HTML and normalized text separate; immutable hashes |
| D5 | Normalization preserves tables/qualifiers/negatives/dashes; stable document and block IDs (§5.1); quality gates sampled (§5.2) |
| D6 | Token inventory with `o200k_base` and **5% estimation uplift** from plan 02 calibration (do not reduce to 2% yet); `reports/corpus_inventory.md` |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Acquire | `acquire --scope p0 --annual-first`; submissions + archive; optional company facts for validation |
| Normalize | HTML/XBRL → evidence blocks; `normalize` CLI |
| Manifest / inventory | `data/manifests/`, `inventory` CLI, corpus inventory report |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V0 | `SEC_USER_AGENT` present with contact email (use `zsh -ic '…'` if IDE shell lacks zshrc) | Fail closed otherwise |
| V1 | `zsh -ic 'uv run python -m sec_supply_chain acquire --scope p0 --annual-first'` | Filings or documented skips |
| V2 | `uv run python -m sec_supply_chain normalize` | Normalized artifacts + IDs |
| V3 | `uv run python -m sec_supply_chain inventory` | Token/bytes counts using uplift 0.05 |
| V4 | Offline unit tests: CIK/accession/cutoff/throttle/cache/manifest/normalization (§17.1) | Green |
| V5 | `reports/corpus_inventory.md` | Counts, limitations, skips, tokenizer + uplift noted |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [01_phase0-foundation.md](01_phase0-foundation.md) | Config, CLI, package layout |
| [02_phase1-live-preflight.md](02_phase1-live-preflight.md) | Tokenizer calibration: keep 5% uplift; preflight shadow already $0.0237 |

## Out of scope

- Full P1/P2 company downloads by default
- Every exhibit / complete submission bundle
- Gold annotation and corpus family builds
- Paid SubQ inference
- Re-running live SubQ preflight (generation limit 5/5 already consumed)

## Pitfalls

1. Do not silently replace missing filings with guessed text.
2. Foreign issuers may lack 10-Q; do not assume uniform form sets.
3. Never overwrite a normalized version used in a scored experiment.
4. Do not invent `SEC_USER_AGENT`; inherit from env / interactive zsh only.
5. Inventory token estimates must state `o200k_base` + 5% uplift; measured provider usage from plan 02 is calibration only, not corpus size.
