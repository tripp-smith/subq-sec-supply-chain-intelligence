# Corpus inventory

- Generated at (UTC): `2026-12-07T15:26:20+00:00`
- Release: `corpus_20261207T152316Z`
- Tokenizer proxy: `o200k_base`
- Estimation uplift: `0.05`
- Calibration: Plan 02 live calibration: o200k_base max underestimation ~0.39%; keep 5% uplift (do not reduce to 2% yet).

## Totals

- Issuers: **8**
- Filings acquired/normalized rows: **39**
- Filings normalized: **39**
- Skipped/failed rows: **0**
- Raw bytes: **239967717**
- Normalized bytes: **25570428**
- Estimated tokens (local): **7283467**
- Estimated tokens (+uplift): **7647619**
- Ambiguous tables marked: **7300**

## By issuer

| Ticker | CIK | Norm | Skip | Raw bytes | Norm bytes | Tokens | Tokens+uplift |
|---|---|---:|---:|---:|---:|---:|---:|
| ANET | 0001596532 | 4 | 0 | 8833350 | 2058846 | 482282 | 506394 |
| ASML | 0000937966 | 5 | 0 | 102001587 | 8264145 | 2519097 | 2645050 |
| AVGO | 0001730168 | 5 | 0 | 14859254 | 2438432 | 633959 | 665654 |
| FN | 0001408710 | 5 | 0 | 12204940 | 2298114 | 582340 | 611454 |
| MSFT | 0000789019 | 5 | 0 | 39784470 | 2257083 | 640828 | 672866 |
| MU | 0000723125 | 5 | 0 | 11783138 | 2040919 | 512840 | 538479 |
| NVDA | 0001045810 | 5 | 0 | 11339114 | 2009036 | 509232 | 534691 |
| TSM | 0001046179 | 5 | 0 | 39161864 | 4203853 | 1402889 | 1473031 |

## Skips / failures

_None recorded._

## Limitations

- Token counts are local `tiktoken` estimates with plan-02 uplift, not provider-measured corpus usage.
- Normalization preserves semantics best-effort; ambiguous multirow/colspan tables are flagged.
- Missing years or issuers are listed above; no silent substitution of guessed filings.
