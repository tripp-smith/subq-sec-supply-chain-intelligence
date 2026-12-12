"""Offline budget ledger tests (spec §8, §17.1)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from sec_supply_chain.budget import (
    BudgetError,
    BudgetLedger,
    DuplicateRunError,
    UnknownChargeHalt,
    make_run_id,
    reserve_cost_usd,
    shadow_cost_usd,
)
from sec_supply_chain.config import load_config


@pytest.fixture
def cfg(tmp_path: Path):
    return load_config(ledger_path=tmp_path / "budget.sqlite")


@pytest.fixture
def ledger(cfg) -> BudgetLedger:
    return BudgetLedger(cfg.ledger_path, cfg.budget)


def test_shadow_cost_at_listed_tiers(cfg):
    # Nominal max cost at 2M input + 24k output ≈ 0.212 from table (without uplift).
    cost = shadow_cost_usd(
        2_000_000,
        24_000,
        input_per_m=cfg.budget.input_usd_per_million_floor,
        output_per_m=cfg.budget.output_usd_per_million_floor,
    )
    assert cost == Decimal("0.2120")

    # T0 128k
    t0 = shadow_cost_usd(
        128_000,
        24_000,
        input_per_m=cfg.budget.input_usd_per_million_floor,
        output_per_m=cfg.budget.output_usd_per_million_floor,
    )
    assert t0 == Decimal("0.0248")


def test_zero_priced_preview_keeps_shadow(ledger: BudgetLedger, cfg):
    """Actual free preview must not lower shadow planning cost."""
    rid = make_run_id(
        model=cfg.provider.model,
        input_hash="h1",
        prompt_version="p1",
        experiment="preflight",
        layout_or_replicate="smoke",
        inference_config="high",
    )
    ledger.plan_run(
        run_id=rid,
        experiment="preflight",
        estimated_input_tokens=1000,
        max_output_tokens=100,
        is_preflight=True,
    )
    ledger.reserve(rid)
    ledger.mark_submitted(rid)
    ledger.mark_completed(rid, input_tokens=1000, output_tokens=50)
    ledger.reconcile(rid, actual_usd=Decimal("0"))
    row = ledger.get_run(rid)
    assert Decimal(row["shadow_usd"]) > 0
    assert Decimal(row["actual_usd"]) == Decimal("0")
    # Exposure uses shadow for completed until policy says otherwise —
    # completed_shadow still counts shadow.
    totals = ledger.totals()
    assert totals.completed_shadow_usd > 0


def test_changed_price_floor_uses_greater_rate(cfg, tmp_path: Path):
    higher = BudgetLedger(
        tmp_path / "b2.sqlite",
        cfg.budget,
        input_rate=Decimal("0.20"),
        output_rate=Decimal("1.00"),
    )
    cost = reserve_cost_usd(
        1_000_000,
        24_000,
        cfg.budget,
        input_per_m=higher.input_rate,
        output_per_m=higher.output_rate,
    )
    floor = reserve_cost_usd(1_000_000, 24_000, cfg.budget)
    assert cost > floor
    assert higher.input_rate == Decimal("0.20")


def test_duplicate_run_id_refused(ledger: BudgetLedger, cfg):
    rid = make_run_id(
        model=cfg.provider.model,
        input_hash="same",
        prompt_version="p",
        experiment="a_t0",
        layout_or_replicate="1729",
        inference_config="high",
    )
    ledger.plan_run(
        run_id=rid,
        experiment="a_t0",
        estimated_input_tokens=128_000,
        max_output_tokens=24_000,
    )
    with pytest.raises(DuplicateRunError):
        ledger.plan_run(
            run_id=rid,
            experiment="a_t0",
            estimated_input_tokens=128_000,
            max_output_tokens=24_000,
        )


def test_hard_ceiling_and_reserve(ledger: BudgetLedger, cfg):
    # ~50M input @ $0.10/M + 24k output exceeds the $4 hard ceiling.
    rid1 = "run_big_1"
    ledger.plan_run(
        run_id=rid1,
        experiment="stress",
        estimated_input_tokens=50_000_000,
        max_output_tokens=24_000,
    )
    with pytest.raises(BudgetError):
        ledger.reserve(rid1)


def test_cumulative_reservation(ledger: BudgetLedger):
    for i, tokens in enumerate([128_000, 500_000, 1_000_000]):
        rid = f"run_cum_{i}"
        ledger.plan_run(
            run_id=rid,
            experiment="a",
            estimated_input_tokens=tokens,
            max_output_tokens=24_000,
        )
        ledger.reserve(rid)
    totals = ledger.totals()
    assert totals.pending_reserved_usd > 0
    assert totals.exposure_usd <= Decimal("4.00")


def test_preflight_cap(ledger: BudgetLedger):
    # Two medium preflight reservations that together exceed $0.10.
    ledger.plan_run(
        run_id="pf1",
        experiment="preflight",
        estimated_input_tokens=400_000,
        max_output_tokens=24_000,
        is_preflight=True,
    )
    ledger.reserve("pf1")
    ledger.plan_run(
        run_id="pf2",
        experiment="preflight",
        estimated_input_tokens=400_000,
        max_output_tokens=24_000,
        is_preflight=True,
    )
    with pytest.raises(BudgetError, match="Preflight"):
        ledger.reserve("pf2")


def test_unknown_charge_halts_live(ledger: BudgetLedger):
    ledger.plan_run(
        run_id="u1",
        experiment="preflight",
        estimated_input_tokens=1000,
        max_output_tokens=100,
        is_preflight=True,
    )
    ledger.reserve("u1")
    ledger.mark_submitted("u1")
    ledger.mark_unknown_charge("u1", detail="timeout")
    with pytest.raises(UnknownChargeHalt):
        ledger.assert_live_allowed()
    ledger.plan_run(
        run_id="u2",
        experiment="preflight",
        estimated_input_tokens=1000,
        max_output_tokens=100,
        is_preflight=True,
    )
    with pytest.raises(UnknownChargeHalt):
        ledger.reserve("u2")


def test_resume_after_reconcile_unknown(ledger: BudgetLedger):
    ledger.plan_run(
        run_id="u3",
        experiment="preflight",
        estimated_input_tokens=1000,
        max_output_tokens=100,
        is_preflight=True,
    )
    ledger.reserve("u3")
    ledger.mark_unknown_charge("u3")
    ledger.reconcile("u3", actual_usd=Decimal("0"), input_tokens=1000, output_tokens=10)
    ledger.assert_live_allowed()
