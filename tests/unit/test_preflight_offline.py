"""Offline preflight helpers: calibration math and report writing."""

from __future__ import annotations

from pathlib import Path

from sec_supply_chain.preflight import write_preflight_report
from sec_supply_chain.tokenization import (
    CalibrationSample,
    estimate_tokens,
    make_calibration_payload,
    summarize_calibration,
)


def test_make_calibration_payload_near_target():
    text = make_calibration_payload(2048)
    n = estimate_tokens(text)
    assert 2000 <= n <= 2100


def test_summarize_calibration_keeps_initial_uplift():
    samples = [
        CalibrationSample("a", 1000, 1000, 0.0, False),
        CalibrationSample("b", 980, 1000, -0.02, True),
    ]
    summary = summarize_calibration(
        samples, tokenizer_name="o200k_base", initial_uplift=0.05, minimum_uplift=0.02
    )
    assert summary.recommended_uplift >= 0.05


def test_write_preflight_report_no_secrets(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "should-not-appear-in-report")
    report = {
        "mode": "live",
        "session": "test",
        "recorded_at_utc": "2026-12-07T00:00:00+00:00",
        "provider": {
            "base_url": "https://api.subq.ai/v1",
            "pinned_model": "subq-savant-1.4",
            "model_accessible": True,
            "reasoning_effort": "high",
            "preflight_output_cap": 512,
        },
        "operator_confirmation": {
            "balance_usd": "5.00",
            "autotopup": "disabled",
            "rate_basis": "paid_floors",
            "notes": "ok",
            "confirmed_at_utc": "2026-12-07T00:00:00+00:00",
        },
        "pricing_assumptions": {
            "input_usd_per_million_floor": "0.10",
            "output_usd_per_million_floor": "0.50",
            "assume_cache_discount": False,
            "note": "floors",
        },
        "limits": {
            "preflight_cap_usd": "0.10",
            "preflight_generation_limit": 5,
            "hard_ceiling_usd": "4.00",
            "untouched_reserve_usd": "1.00",
            "note": "no T5",
        },
        "generations": [
            {
                "label": "smoke",
                "run_id": "run_x",
                "local_estimate": 20,
                "input_tokens": 30,
                "output_tokens": 10,
                "error": None,
            }
        ],
        "calibration": {
            "tokenizer": "o200k_base",
            "recommended_uplift": 0.05,
            "max_underestimation": 0.0,
            "mean_abs_relative_error": 0.0,
            "notes": "n=0",
        },
        "budget": {"preflight_shadow_usd": "0.01"},
    }
    path = write_preflight_report(tmp_path / "preflight.md", report)
    text = path.read_text(encoding="utf-8")
    assert "should-not-appear-in-report" not in text
    assert "subq-savant-1.4" in text
