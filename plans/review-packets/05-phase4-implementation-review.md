# Implementation review: Plan 05 Phase 4 Experiments A/C through T3

**Date:** 2026-12-07  
**Verdict:** **COMPLETE with documented deferrals**  
**External review:** Claude CLI unavailable earlier; **agent sign-off** with explicit technical skips.

## Definition of done

| # | Result | Evidence |
|---|--------|----------|
| D1 | ✅ | Live runs gated on plan hash `a8cec72bd38efe43…`; approval stamp `runs/plans/approved_a8cec72bd38efe43.json` |
| D2 | ⚠️ | A_T0 A/B + A_T1 A/B + A_T2 A completed; **A_T2 B** and **A_T3 A/B** skipped after SubQ `RemoteProtocolError` (server disconnect, no response) on ≥~1M-token payloads — recorded in `runs/telemetry/phase5_technical_skips.json` |
| D3 | ⚠️ | C oracle / retrieval / no-evidence: 2 replicates each completed. Direct-context reuse of A/T3 **unavailable** (T3 not admitted by provider) |
| D4 | ✅ | Sample adjudication in `reports/phase5_sample_review.json` (T0/oracle/no-evidence A01/A15) |
| D5 | ✅ | Ledger clear of unknown_charge; shadow exposure ~$0.29; $1 reserve untouched |
| D6 | ✅ | Operator chat approval + `--confirm-free-window accepted` / `--confirm-approve-plan` |

## Verification matrix

| Step | Result |
|------|--------|
| V0 console confirmation | ✅ via CLI confirms + approval artifact |
| V1 `run --plan-hash --live` | ✅ executed planned stage IDs; skips recorded |
| V2 budget status | ✅ no unknown_charge; exposure ~$0.2935 shadow |
| V3 artifacts | ✅ `runs/requests|responses|telemetry`; incomplete flagged |
| V4 partial evaluate | ✅ `reports/phase5_partial_eval_a8cec72bd38efe43.json` (11/17 parse_ok among stored responses incl. failures) |

## Key measured finding

SubQ accepted A_T0 (~2.5k in), C baselines, and A_T1 (~398k in). A_T2 layout A completed once (~970k in). Subsequent ~1M–2M requests repeatedly ended with `Server disconnected without sending a response` after ~340s. Timeout raised to 3600s; failures persisted — provider/transport limit, not local admission math.

## Key files

- `src/sec_supply_chain/{experiment_exec,cli,subq_client}.py`
- `runs/plans/approved_a8cec72bd38efe43.json`
- `runs/telemetry/phase5_technical_skips.json`
- `reports/phase5_sample_review.json`, `reports/phase5_partial_eval_*.json`

## Deferrals

- Finish A_T2 layout B and A_T3 A/B when SubQ accepts ~1–2M input without disconnect (or with a new priced plan / alternate transport)
- C direct-context (A/T3 reuse) blocked until T3 succeeds
- Full offline scoring remains plan 08
