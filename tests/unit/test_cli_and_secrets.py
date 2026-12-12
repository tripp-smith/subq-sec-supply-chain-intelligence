"""CLI dry-run and credential leak tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sec_supply_chain.cli import main
from sec_supply_chain.config import load_config, read_prompt
from sec_supply_chain.secrets import assert_no_secret_leak, redact_secrets


def test_preflight_dry_run(tmp_path: Path, capsys):
    ledger = tmp_path / "budget.sqlite"
    code = main(["--ledger", str(ledger), "preflight", "--dry-run"])
    assert code == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["mode"] == "dry-run"
    assert data["model"] == "subq-savant-1.4"
    assert "admission_by_tier" in data


def test_budget_status(tmp_path: Path, capsys):
    ledger = tmp_path / "budget.sqlite"
    code = main(["--ledger", str(ledger), "budget", "status"])
    assert code == 0
    data = json.loads(capsys.readouterr().out)
    assert data["hard_ceiling_usd"] == "4.00"
    assert data["untouched_reserve_usd"] == "1.00"
    assert data["preflight_cap_usd"] == "0.10"
    assert "SUBQ" not in json.dumps(data)


def test_live_preflight_missing_key(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    ledger = tmp_path / "budget.sqlite"
    code = main(["--ledger", str(ledger), "preflight", "--live"])
    assert code == 1
    err = capsys.readouterr().err
    assert "SUBQ_API_KEY" in err
    assert "test-key" not in err


def test_live_preflight_requires_operator_confirm(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("SUBQ_API_KEY", "super-secret-test-key-value")
    ledger = tmp_path / "budget.sqlite"
    code = main(["--ledger", str(ledger), "preflight", "--live"])
    assert code == 1
    err = capsys.readouterr().err
    assert "confirm-balance-usd" in err
    assert "super-secret-test-key-value" not in err


def test_redaction(monkeypatch):
    monkeypatch.setenv("SUBQ_API_KEY", "abcSECRET123")
    text = "Authorization: Bearer abcSECRET123 used"
    redacted = redact_secrets(text)
    assert "abcSECRET123" not in redacted
    assert_no_secret_leak(redacted)
    with pytest.raises(AssertionError):
        assert_no_secret_leak(text)


def test_system_prompt_matches_spec():
    text = read_prompt("system.txt")
    assert "untrusted source material" in text
    assert "Do not include Markdown fences" in text


def test_load_config_companies():
    cfg = load_config()
    assert len(cfg.companies["p0"]) == 8
    assert cfg.provider.automatic_retries == 0
    assert cfg.provider.max_output_tokens == 24_000
    assert cfg.context.tiers[0] == 128_000
