# Plan: Phase 1 Live Preflight and Token Calibration

## Status: **Completed** (2026-12-07)

**Review source:** [spec.md](../spec.md) §6.1, §7.3, §8, §16 Phase 1

## Objective

Validate SubQ account access, billing assumptions, and local token estimation against provider-reported usage within a hard preflight envelope of $0.10 and at most five paid-generation submissions. Produce a non-secret preflight report and update safety uplift before any benchmark inference.

## Definition of done

| # | Criterion |
|---|-----------|
| D1 | Operator-confirmed console balance, rates, org limits, and auto-top-up status recorded (non-secret) with timestamp |
| D2 | `GET /models` confirms pinned `subq-savant-1.4`; abort rather than substitute |
| D3 | One small known-answer smoke request succeeds; usage fields parsed; assistant output separated from reasoning items |
| D4 | Up to four calibration requests (e.g. 8K/32K/64K/128K as needed); total preflight generations ≤ 5 and shadow/reconciled cost ≤ $0.10 |
| D5 | Local tokenizer proxy calibrated; sample error and conservative uplift recorded (≥5% until approved reduction, never below 2%) |
| D6 | `reports/preflight.md` written with access, pricing floors, limits, calibration, and budget checks — no secrets |

All D*n* must be true before closure.

## Workstreams

| Stream | Deliverables |
|--------|--------------|
| Live preflight CLI | `preflight --live` gated by ledger + preflight cap |
| Calibration | Representative public payloads; usage reconciliation |
| Report | `reports/preflight.md` |

## Verification matrix

| Step | Command / check | Pass |
|------|-----------------|------|
| V1 | `zsh -ic 'uv run python -m sec_supply_chain preflight --live'` (or inherited env) | Smoke + calibration within envelope |
| V2 | Ledger: preflight lifecycle reconciled or `unknown_charge` halted | No silent retries |
| V3 | `reports/preflight.md` present; grep confirms no API key material | Non-secret |
| V4 | Budget status shows preflight spend ≤ $0.10 | Cap held |

## Dependencies

| Plan | Requirement |
|------|-------------|
| [01_phase0-foundation.md](01_phase0-foundation.md) | Closed first: ledger, adapter, dry-run CLI |

## Out of scope

- Benchmark/discovery inference (Experiments A–D)
- SEC corpus acquisition
- Raising estimation uplift reductions for T5 without explicit approval

## Pitfalls

1. Do not infer account billing from public preview-free docs alone.
2. A successful small request does not establish T5 admission.
3. On timeout/5xx/missing usage: keep full reservation; halt further live calls until reconciled.
