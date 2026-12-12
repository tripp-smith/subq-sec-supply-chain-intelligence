# Findings: SubQ Savant on SEC supply-chain filings

Pilot evaluation of `subq-savant-1.4` on public semiconductor / AI-infrastructure SEC annual reports. Plan hash `a8cec72bd38efe4389fd8339fba32556978d31c91ead17c7933eca45dc441765`. Shadow costs use paid-rate floors even when preview billing was free.

## Headline results

1. **Completed live conditions returned usable answers** for short and medium inputs: no-evidence (1.7k tokens), oracle / T0 excerpts (~2.5k), BM25 retrieval (~17k), T1 (~398k), and one T2 layout (~970k provider input).
2. **Key planted facts held** when evidence was present (Fabrinet NVIDIA/Cisco concentration 27.6% / 18.2%, NVIDIA $30.8B obligations, ASML PPE €2,067.2m / €2,155.6m). Empty-corpus controls did not invent those figures.
3. **Requests near 1M–2M tokens repeatedly failed** with a connection drop after ~6 minutes and no response body (`RemoteProtocolError: Server disconnected without sending a response`), including after Files API upload + `file_id`. Largest completed provider input remains **970,081** tokens (A_T2 layout A only).
4. **SubQ docs** advertise a 4M context window and document `504 model_backend_timeout` / `502` / `529` with retry guidance. They do **not** document this silent disconnect. Rate-limit refusals would be `429`; our failures were not.

## What completed

| Condition | Provider input tokens | Layouts / replicates |
|---|---:|---|
| C no-evidence | 1,651 | R1, R2 |
| C oracle | 2,484 | R1, R2 |
| A T0 (required blocks) | 2,486 | A, B |
| C retrieval (BM25) | 16,983 | R1, R2 |
| A T1 | 398,118 | A, B |
| A T2 | 970,081 | A only |

## What failed (technical skips)

| Condition | Local estimate | Outcome |
|---|---:|---|
| A T2 layout B | ~946k | Multiple disconnects (inline and later retries) |
| A T3 layouts A/B | ~1.83M | Disconnects; B not sent after A failed |
| File-upload retries (T2 A, T3 A) | same scale | Upload `processed`; generation still disconnected |

See [exports/findings/phase5_technical_skips.json](exports/findings/phase5_technical_skips.json).

## Cost / ops

- Preflight shadow ~$0.0237 (5 generations).
- Cumulative shadow exposure after Phase 5 ~$0.29 at paid floors ($0.10 / $0.50 per MTok).
- $1 untouched reserve retained; unresolved unknown charges reconciled at $0 actual when no usage returned.
- Free/preview window noted through 2026-12-13 in the pilot plan; confirm console billing independently.

## Limits of interpretation

- Gold is `provisional_local_evidence` (local corpus search, not SubQ-adjudicated).
- Questions were batched (16 per request); layouts are sensitivity checks, not large-N inference.
- No peer model was run on the same corpora — no ranking vs GPT/Claude/Gemini.
- T0 is evidence excerpts, not a full 128k distractor pack; T3 never returned, so the primary T0-vs-T3 contrast is incomplete.

## Artifact index

| Path | Contents |
|---|---|
| [exports/findings/](exports/findings/) | Pilot plan, approval stamp, preflight, inventory, partial eval, sample review, technical skips |
| [reports/](reports/) | Same report copies under `reports/` |
| [plans/completed/](plans/completed/) | Closed phase plans 01–05 |
| [benchmarks/](benchmarks/) | Frozen questions + gold |
| [spec.md](spec.md) | Full research specification |

## Reproduce offline

```zsh
uv sync --locked --group dev
uv run pytest
uv run python -m sec_supply_chain preflight --dry-run
uv run python -m sec_supply_chain benchmark validate
```

Live SubQ calls require `SUBQ_API_KEY` in the environment (never commit it) and an approved `--plan-hash`.
