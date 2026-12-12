"""Corpus inventory reporting with calibrated token estimates."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from sec_supply_chain.config import AppConfig


def load_latest_normalized_manifest(cfg: AppConfig) -> dict[str, Any]:
    path = cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml"
    if not path.is_file():
        # Fall back to raw if normalize not run.
        path = cfg.repo_root / "data" / "manifests" / "latest_raw_manifest.yaml"
    if not path.is_file():
        raise FileNotFoundError("No corpus manifest found; run acquire/normalize first")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def build_inventory(cfg: AppConfig) -> dict[str, Any]:
    payload = load_latest_normalized_manifest(cfg)
    records = payload.get("records") or []
    by_ticker: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_ticker[str(rec.get("ticker_at_resolution") or "?")].append(rec)

    total_raw = 0
    total_norm = 0
    total_tokens = 0
    total_uplifted = 0
    acquired = 0
    normalized = 0
    skipped = 0
    ambiguous_tables = 0

    issuer_rows: list[dict[str, Any]] = []
    for ticker, recs in sorted(by_ticker.items()):
        a = sum(1 for r in recs if r.get("status") in {"acquired", "normalized"})
        n = sum(1 for r in recs if r.get("status") == "normalized")
        s = sum(1 for r in recs if r.get("status") == "skipped")
        tokens = sum(int(r.get("estimated_tokens") or 0) for r in recs)
        uplifted = sum(
            int(r.get("estimated_tokens_uplifted") or 0)
            or int((r.get("estimated_tokens") or 0) * (1 + cfg.context.initial_estimation_uplift))
            for r in recs
            if r.get("status") == "normalized"
        )
        raw_bytes = sum(int(r.get("raw_bytes") or 0) for r in recs)
        norm_bytes = sum(int(r.get("normalized_bytes") or 0) for r in recs)
        amb = sum(int(r.get("ambiguous_tables") or 0) for r in recs)
        issuer_rows.append(
            {
                "ticker": ticker,
                "cik": recs[0].get("issuer_cik"),
                "name": recs[0].get("issuer_name"),
                "acquired_or_normalized": a,
                "normalized": n,
                "skipped": s,
                "raw_bytes": raw_bytes,
                "normalized_bytes": norm_bytes,
                "estimated_tokens": tokens,
                "estimated_tokens_uplifted": uplifted,
                "ambiguous_tables": amb,
            }
        )
        acquired += a
        normalized += n
        skipped += s
        total_raw += raw_bytes
        total_norm += norm_bytes
        total_tokens += tokens
        total_uplifted += uplifted
        ambiguous_tables += amb

    skips = [
        {
            "ticker": r.get("ticker_at_resolution"),
            "accession": r.get("accession"),
            "reason": r.get("skip_reason") or r.get("status"),
        }
        for r in records
        if r.get("status") not in {"acquired", "normalized"}
    ]

    return {
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "release_id": payload.get("release_id"),
        "tokenizer_proxy": payload.get("tokenizer_proxy") or cfg.context.tokenizer_proxy,
        "estimation_uplift": payload.get("estimation_uplift")
        if payload.get("estimation_uplift") is not None
        else cfg.context.initial_estimation_uplift,
        "calibration_note": (
            "Plan 02 live calibration: o200k_base max underestimation ~0.39%; "
            "keep 5% uplift (do not reduce to 2% yet)."
        ),
        "issuer_count": len(issuer_rows),
        "filings_acquired_or_normalized": acquired,
        "filings_normalized": normalized,
        "filings_skipped": skipped,
        "total_raw_bytes": total_raw,
        "total_normalized_bytes": total_norm,
        "total_estimated_tokens": total_tokens,
        "total_estimated_tokens_uplifted": total_uplifted,
        "ambiguous_tables": ambiguous_tables,
        "issuers": issuer_rows,
        "skips": skips,
        "normalize_failures": payload.get("normalize_failures") or [],
    }


def write_corpus_inventory_report(cfg: AppConfig, inventory: dict[str, Any] | None = None) -> Path:
    inv = inventory or build_inventory(cfg)
    path = cfg.repo_root / "reports" / "corpus_inventory.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Corpus inventory",
        "",
        f"- Generated at (UTC): `{inv['generated_at_utc']}`",
        f"- Release: `{inv.get('release_id')}`",
        f"- Tokenizer proxy: `{inv['tokenizer_proxy']}`",
        f"- Estimation uplift: `{inv['estimation_uplift']}`",
        f"- Calibration: {inv['calibration_note']}",
        "",
        "## Totals",
        "",
        f"- Issuers: **{inv['issuer_count']}**",
        f"- Filings acquired/normalized rows: **{inv['filings_acquired_or_normalized']}**",
        f"- Filings normalized: **{inv['filings_normalized']}**",
        f"- Skipped/failed rows: **{inv['filings_skipped']}**",
        f"- Raw bytes: **{inv['total_raw_bytes']}**",
        f"- Normalized bytes: **{inv['total_normalized_bytes']}**",
        f"- Estimated tokens (local): **{inv['total_estimated_tokens']}**",
        f"- Estimated tokens (+uplift): **{inv['total_estimated_tokens_uplifted']}**",
        f"- Ambiguous tables marked: **{inv['ambiguous_tables']}**",
        "",
        "## By issuer",
        "",
        "| Ticker | CIK | Norm | Skip | Raw bytes | Norm bytes | Tokens | Tokens+uplift |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in inv["issuers"]:
        lines.append(
            f"| {row['ticker']} | {row['cik']} | {row['normalized']} | {row['skipped']} | "
            f"{row['raw_bytes']} | {row['normalized_bytes']} | {row['estimated_tokens']} | "
            f"{row['estimated_tokens_uplifted']} |"
        )

    lines.extend(["", "## Skips / failures", ""])
    if not inv["skips"] and not inv["normalize_failures"]:
        lines.append("_None recorded._")
    else:
        for s in inv["skips"]:
            lines.append(
                f"- `{s.get('ticker')}` `{s.get('accession') or '—'}`: {s.get('reason')}"
            )
        for f in inv["normalize_failures"]:
            lines.append(f"- normalize: {f}")

    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- Token counts are local `tiktoken` estimates with plan-02 uplift, not provider-measured corpus usage.",
            "- Normalization preserves semantics best-effort; ambiguous multirow/colspan tables are flagged.",
            "- Missing years or issuers are listed above; no silent substitution of guessed filings.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
