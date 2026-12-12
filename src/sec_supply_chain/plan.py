"""Priced pilot execution plan generation."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sec_supply_chain.budget import reserve_cost_usd, shadow_cost_usd
from sec_supply_chain.config import AppConfig


def _tier_cost(cfg: AppConfig, input_tokens: int) -> Decimal:
    return reserve_cost_usd(
        int(input_tokens * (1 + cfg.context.initial_estimation_uplift)),
        cfg.provider.max_output_tokens,
        cfg.budget,
    )


def build_pilot_plan(cfg: AppConfig, *, prior_preflight_shadow: Decimal = Decimal("0.0237")) -> dict[str, Any]:
    # Nominal schedule from spec §8.3 with free-window note.
    rows = [
        ("preflight_done", 0, 0, prior_preflight_shadow, "already executed"),
        ("A_T0", 128_000, 2, None, "dilution layouts A/B"),
        ("A_T1", 500_000, 2, None, "dilution layouts A/B"),
        ("A_T2", 1_000_000, 2, None, "dilution layouts A/B"),
        ("A_T3", 2_000_000, 2, None, "dilution layouts A/B"),
        ("A_T4", 3_000_000, 2, None, "stress; admit if safe"),
        ("A_T5", 3_800_000, 2, None, "stress; admit if safe"),
        ("B_E500K", 500_000, 1, None, "expansion"),
        ("B_E2M", 2_000_000, 1, None, "expansion"),
        ("C_oracle", 32_000, 2, None, "short baseline"),
        ("C_retrieval", 64_000, 2, None, "bm25_only"),
        ("C_no_evidence", 4_000, 2, None, "control"),
        ("D_discovery", 2_000_000, 2, None, "full-P0 pack"),
    ]
    line_items = []
    total = Decimal("0")
    for name, tokens, n, fixed, note in rows:
        if fixed is not None:
            cost = fixed
        else:
            cost = _tier_cost(cfg, tokens) * n
        total += cost
        line_items.append(
            {
                "stage": name,
                "input_tokens_nominal": tokens,
                "requests": n,
                "shadow_reserve_usd": str(cost),
                "notes": note,
            }
        )

    body = {
        "plan_type": "pilot",
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "model": cfg.provider.model,
        "free_until_utc": "2026-12-13T23:59:59Z",
        "shadow_uses_paid_floors": True,
        "prior_preflight_shadow_usd": str(prior_preflight_shadow),
        "hard_ceiling_usd": str(cfg.budget.hard_ceiling_usd),
        "untouched_reserve_usd": str(cfg.budget.untouched_reserve_usd),
        "estimation_uplift": cfg.context.initial_estimation_uplift,
        "corpus_policy": "p0_full",
        "line_items": line_items,
        "total_shadow_usd_including_preflight": str(total),
        "operator_approval_required": True,
        "notes": [
            "Actual billing may be $0 during free window; shadow ledger still uses paid floors.",
            "Confirm console free/preview status and autotopup before --live.",
            "T4/T5 subject to admission checks.",
        ],
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    plan_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    body["plan_hash"] = plan_hash
    return body


def write_pilot_plan(cfg: AppConfig) -> dict[str, Any]:
    plan = build_pilot_plan(cfg)
    out = cfg.repo_root / "runs" / "plans" / f"pilot_{plan['plan_hash'][:16]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    latest = cfg.repo_root / "runs" / "plans" / "latest_pilot_plan.json"
    latest.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    plan["path"] = str(out)
    return plan
