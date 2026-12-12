# Plan: Phase 0 Foundation (scaffold, budget, adapter)

## Status: **Completed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §15–§17 Phase 0; plans workflow intake

## Objective

Stand up the local Python research platform so every SubQ generation path is gated by a durable budget ledger, credentials stay environment-only, and offline dry-run CLI works before any live or SEC network work. This is spec Phase 0: configuration, secret handling, SQLite reservation lifecycle, Responses API adapter, and mock tests. No corpus acquisition and no paid inference.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Python 3.12 + `uv` project with pinned `pyproject.toml` / `uv.lock`; package `sec_supply_chain` under `src/sec_supply_chain/` with modules matching spec §15.2 (stubs acceptable for post-Phase-0 modules); CLI via `__main__.py` and `cli.py` |
| D2 | `config/companies.yaml`, `config/research.yaml`, `config/retrieval.yaml` reflect §15.3 research/provider/budget/context/experiments; `prompts/system.txt` matches §11.1 verbatim; `closed_tasks.txt` and `discovery.txt` present |
| D3 | `SUBQ_API_KEY` and `SEC_USER_AGENT` inherited from process env only; live ops fail closed if missing; tests prove logs/artifacts never contain credential values |
| D4 | SQLite ledger at `runs/budget.sqlite` implements planned→reserved→submitted→completed/rejected/unknown_charge→reconciled; hard ceiling $4.00, untouched reserve $1.00, preflight cap $0.10; duplicate deterministic run IDs refused |
| D5 | SubQ adapter uses OpenAI SDK against `https://api.subq.ai/v1`, model `subq-savant-1.4`, Responses create, `max_retries=0`, timeout 900s; generation requires a durable reservation (no bypass path) |
| D6 | Default CLI is offline/dry-run; paid generation requires `--live` and an approved plan hash; `preflight --dry-run` succeeds without network |
| D7 | Offline pytest covers budget arithmetic at listed tiers, cumulative reservation, concurrent/duplicate prevention, hard/preflight caps, zero-priced-preview shadow cost, changed price floor, unknown-charge halt/resume, missing API key, mock Responses success/429/401/5xx/timeout/output-cap/invalid schema |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables | Key paths |
|--------|--------------|-----------|
| Package scaffold | `uv` project, layout, `.gitignore` for data/runs/secrets | `pyproject.toml`, `src/sec_supply_chain/` |
| Config + prompts | YAML configs, system/closed/discovery prompts | `config/`, `prompts/` |
| Budget ledger | Transactional reserve/reconcile, shadow cost floors | `src/sec_supply_chain/budget.py`, `runs/budget.sqlite` |
| SubQ adapter | Transport + reservation guard | `src/sec_supply_chain/subq_client.py`, `runner.py` |
| CLI | `preflight`, `budget status`, dry-run defaults | `cli.py`, `__main__.py` |
| Tests | Unit + mocked integration, fixtures | `tests/unit/`, `tests/fixtures/` |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | `uv sync --locked` | Lock resolves; Python 3.12 |
| V2 | `uv run pytest` | All Phase 0 offline tests green |
| V3 | `uv run python -m sec_supply_chain preflight --dry-run` | Exit 0; no network; ledger dry checks run |
| V4 | `uv run python -m sec_supply_chain budget status` | Shows ceiling/reserve/preflight caps; no secrets |
| V5 | Tests or static check: no `responses.create` / transport call without reservation | No unguarded generation path |
| V6 | Missing `SUBQ_API_KEY` with `--live` fails closed with actionable error | Offline commands still usable |

## Dependencies

| Plan | Requirement |
|------|-------------|
| — | None (first plan). Blocked only by local `uv` / Python 3.12 |

## Out of scope

- Live SubQ calls (`preflight --live`, Experiment A–D)
- SEC EDGAR download or normalization
- Gold questions, corpora, retrieval indexes
- Reports with real experiment results
- Git init/commit unless separately requested

## Pitfalls

1. Do not invent `SEC_USER_AGENT` contact details or write `SUBQ_API_KEY` into config, `.env`, logs, or CLI args.
2. Do not auto-source `~/.zshrc`; inherit env or document `zsh -ic '…'` for IDE shells.
3. Shadow cost must use paid-rate floors even if preview pricing is free; never lower the shadow budget for zero actual charges.
4. Automatic SDK retries must stay disabled (`max_retries=0`); charge status on transport failure is unknown until reconciled.
5. Stub later modules without implementing acquire/normalize/scoring logic in this plan.
