# Preflight report

- Recorded at (UTC): `2026-12-07T14:56:40+00:00`
- Session: `20261207T145609Z`
- Mode: `live`

## Model access

- Base URL: `https://api.subq.ai/v1`
- Pinned model: `subq-savant-1.4`
- Accessible: **True**
- Reasoning effort: `high`
- Preflight output cap: `512`

## Operator confirmation (non-secret)

- Stated balance USD: `5.00`
- Autotopup: `unknown`
- Rate basis: `paid_floors`
- Confirmed at: `2026-12-07T14:56:09+00:00`
- Notes: Owner-stated starting credit from spec.md; console not scraped by runner; org limits/autotopup not independently verified

## Pricing assumptions

- Input floor USD/MTok: `0.10`
- Output floor USD/MTok: `0.50`
- Assume cache discount: `False`
- Shadow ledger uses paid-rate floors even if preview billing is free. Do not infer account billing from public docs alone.

## Limits

- Preflight cap USD: `0.10`
- Preflight generation limit: `5`
- Hard ceiling USD: `4.00`
- Untouched reserve USD: `1.00`
- Small successful requests do not establish T5 admission.

## Generations

| Label | Run ID | Local est. | Provider in | Provider out | Error |
|---|---|---:|---:|---:|---|
| smoke | `run_41f27e5960d3b1629f4c48a3613cd33b` | 53 | 85 | 53 |  |
| cal_8000 | `run_d468a0d5f0f9bde1550a64ace9119533` | 7888 | 7919 | 325 |  |
| cal_32000 | `run_e361129de9925d7b8843c67af6764ee4` | 31474 | 31505 | 437 |  |
| cal_64000 | `run_1d4b593924867d76e27c2a910a1c04f5` | 62922 | 62953 | 512 | output_cap |
| cal_128000 | `run_dd7a9526872c1ef316998c286c4bd456` | 125819 | 125850 | 210 |  |

## Token calibration

- Tokenizer proxy: `o200k_base`
- Recommended uplift: `0.05`
- Max underestimation: `0.003914635686324031`
- Mean abs relative error: `0.0014093405839490426`
- Notes: n=4; max underestimation=0.0039; mean |rel err|=0.0014. Small samples cannot certify near-limit accuracy.

## Budget snapshot

```json
{
  "assume_cache_discount": false,
  "completed_shadow_usd": "0.0237",
  "exposure_usd": "0.0237",
  "hard_ceiling_usd": "4.00",
  "input_usd_per_million": "0.10",
  "ledger_path": "/Users/tripp/Desktop/dev/tripp-smith/subq-sec-supply-chain-intelligence/runs/budget.sqlite",
  "output_usd_per_million": "0.50",
  "pending_reserved_usd": "0",
  "preflight_cap_usd": "0.10",
  "preflight_generation_limit": 5,
  "preflight_generations": 5,
  "preflight_shadow_usd": "0.0237",
  "reconciled_actual_usd": "0",
  "spendable_without_reserve_usd": "4.00",
  "unknown_charge_blocking": false,
  "unknown_charge_usd": "0",
  "untouched_reserve_usd": "1.00"
}
```

## Secrets

This report contains no API keys. Credentials remain in process environment only.
