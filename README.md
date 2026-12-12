# SEC Supply Chain Intelligence

Reproducible research platform for ultra-long-context reasoning over public SEC disclosures in the semiconductor / AI infrastructure supply chain, evaluating SubQ Savant under real documentary workloads.

**Specification:** [spec.md](spec.md) (v2.0)  
**Findings:** [FINDINGS.md](FINDINGS.md) · [exports/findings/](exports/findings/)

## Status

Phases 0–5 complete through live A/C with documented T2B/T3 skips. Pilot hash `a8cec72bd38efe43…`. Shadow exposure ~$0.29 (paid floors). SubQ server disconnects blocked ≥~1M-token A_T2 B / A_T3 (including Files API `file_id` retries).

Completed: [01](plans/completed/01_phase0-foundation.md) · [02](plans/completed/02_phase1-live-preflight.md) · [03](plans/completed/03_phase2-sec-corpus.md) · [04](plans/completed/04_phase3-gold-corpus-retrieval.md) · [05 A/C](plans/completed/05_phase4-experiments-ac-t3.md)

**Next:** [06 expansion/stress](plans/06_phase5-expansion-stress.md) (T4/T5 subject to same provider admission)

See [plans/README.md](plans/README.md) for the full Phase 0–7 plan index.

## Quick start (offline)

```zsh
uv sync --locked --group dev
uv run pytest
uv run python -m sec_supply_chain preflight --dry-run
uv run python -m sec_supply_chain budget status
```

SEC network commands need `SEC_USER_AGENT` from your environment. If the IDE shell did not load `~/.zshrc`:

```zsh
zsh -ic 'uv run python -m sec_supply_chain acquire --scope p0 --annual-first'
```

## Quick links

| Doc | Role |
|-----|------|
| [spec.md](spec.md) | Product / technical north star |
| [plans/06_phase5-expansion-stress.md](plans/06_phase5-expansion-stress.md) | Active next implementation slice |
| [plans/BACKLOG.md](plans/BACKLOG.md) | Deferred / reserve ideas |
| [reports/preflight.md](reports/preflight.md) | Live preflight / calibration record |
| [reports/corpus_inventory.md](reports/corpus_inventory.md) | P0 filing / token inventory |
| [FINDINGS.md](FINDINGS.md) | Published pilot results summary |
| [exports/findings/](exports/findings/) | Sanitized plan / eval / skip artifacts |

## Credentials

- `SUBQ_API_KEY` — process environment only; never commit (see `.env.example`)
- `SEC_USER_AGENT` — descriptive identity + real contact email for SEC fair access (e.g. in `~/.zshrc`)

Live SubQ generation requires `--live` and an approved plan hash. Default CLI is offline dry-run. Raw filings, corpora, request/response dumps, and the budget SQLite ledger are gitignored and not published.
