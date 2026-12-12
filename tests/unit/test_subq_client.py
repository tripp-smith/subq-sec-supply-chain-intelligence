"""Mock Responses API transport and reservation guard tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from openai import APIConnectionError, APIStatusError, APITimeoutError

from sec_supply_chain.budget import BudgetLedger
from sec_supply_chain.config import load_config
from sec_supply_chain.subq_client import (
    DurableReservation,
    UnguardedGenerationError,
    make_client,
    transport,
    verify_reservation,
)


@pytest.fixture
def cfg(tmp_path: Path):
    return load_config(ledger_path=tmp_path / "budget.sqlite")


@pytest.fixture
def ledger(cfg) -> BudgetLedger:
    return BudgetLedger(cfg.ledger_path, cfg.budget)


def _reserve(
    ledger: BudgetLedger,
    run_id: str = "run_test",
    *,
    estimated_input_tokens: int = 1000,
    max_output_tokens: int = 100,
) -> DurableReservation:
    from sec_supply_chain.budget import RunStatus

    ledger.plan_run(
        run_id=run_id,
        experiment="preflight",
        estimated_input_tokens=estimated_input_tokens,
        max_output_tokens=max_output_tokens,
        is_preflight=True,
    )
    ledger.reserve(run_id)
    return DurableReservation(run_id=run_id, status=RunStatus.RESERVED)


def test_unguarded_transport_rejected(ledger: BudgetLedger, cfg):
    client = MagicMock()
    with pytest.raises(UnguardedGenerationError):
        transport(
            client,
            provider=cfg.provider,
            instructions="x",
            payload="y",
            ledger=ledger,
            reservation=DurableReservation(run_id="missing", status="reserved"),  # type: ignore[arg-type]
        )
    client.responses.create.assert_not_called()


def test_missing_api_key(monkeypatch, cfg):
    monkeypatch.delenv("SUBQ_API_KEY", raising=False)
    from sec_supply_chain.secrets import CredentialError

    with pytest.raises(CredentialError):
        make_client(cfg.provider)


def test_success_usage(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger)
    usage = SimpleNamespace(
        input_tokens=10,
        output_tokens=5,
        output_tokens_details=SimpleNamespace(reasoning_tokens=2),
    )
    response = SimpleNamespace(
        id="resp_1",
        usage=usage,
        output_text='{"answers":[]}',
        output=[],
    )
    client = MagicMock()
    client.responses.create.return_value = response
    result = transport(
        client,
        provider=cfg.provider,
        instructions="sys",
        payload="body",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error is None
    assert result.input_tokens == 10
    assert result.output_tokens == 5
    assert ledger.get_run(reservation.run_id)["status"] == "completed"
    kwargs = client.responses.create.call_args.kwargs
    assert kwargs["model"] == "subq-savant-1.4"
    assert "temperature" not in kwargs


def test_http_401(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger, "run_401")
    client = MagicMock()
    err = APIStatusError("denied", response=MagicMock(status_code=401), body=None)
    err.status_code = 401
    client.responses.create.side_effect = err
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error == "http_401"
    assert ledger.get_run(reservation.run_id)["status"] == "rejected"


def test_http_429(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger, "run_429")
    client = MagicMock()
    err = APIStatusError("rate", response=MagicMock(status_code=429), body=None)
    err.status_code = 429
    client.responses.create.side_effect = err
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error == "http_429"
    assert ledger.get_run(reservation.run_id)["status"] == "rejected"


def test_http_500_unknown_charge(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger, "run_500")
    client = MagicMock()
    err = APIStatusError("boom", response=MagicMock(status_code=500), body=None)
    err.status_code = 500
    client.responses.create.side_effect = err
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error == "http_500"
    assert ledger.get_run(reservation.run_id)["status"] == "unknown_charge"


def test_timeout_unknown_charge(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger, "run_to")
    client = MagicMock()
    client.responses.create.side_effect = APITimeoutError(request=MagicMock())
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error == "timeout"
    assert ledger.get_run(reservation.run_id)["status"] == "unknown_charge"


def test_connection_unknown_charge(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(ledger, "run_conn")
    client = MagicMock()
    client.responses.create.side_effect = APIConnectionError(request=MagicMock())
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
    )
    assert result.error == "connection"
    assert ledger.get_run(reservation.run_id)["status"] == "unknown_charge"


def test_output_cap_marks_incomplete(monkeypatch, ledger: BudgetLedger, cfg):
    monkeypatch.setenv("SUBQ_API_KEY", "test-key-not-real")
    reservation = _reserve(
        ledger,
        "run_cap",
        estimated_input_tokens=128_000,
        max_output_tokens=24_000,
    )
    usage = SimpleNamespace(input_tokens=10, output_tokens=24_000, output_tokens_details=None)
    response = SimpleNamespace(id="resp_cap", usage=usage, output_text="{}", output=[])
    client = MagicMock()
    client.responses.create.return_value = response
    result = transport(
        client,
        provider=cfg.provider,
        instructions="s",
        payload="p",
        ledger=ledger,
        reservation=verify_reservation(ledger, reservation.run_id),
        output_cap=24_000,
    )
    assert result.incomplete is True
    assert result.error == "output_cap"


def test_invalid_schema_parse():
    from pydantic import ValidationError

    from sec_supply_chain.schemas import ClosedBenchmarkResponse

    with pytest.raises(ValidationError):
        ClosedBenchmarkResponse.model_validate({"answers": [{"question_id": "A01"}]})


def test_duplicate_question_detection():
    from sec_supply_chain.schemas import ClosedBenchmarkResponse

    payload = {
        "answers": [
            {
                "question_id": "A01",
                "answerability": "insufficient_evidence",
                "answer": "unknown",
                "confidence": 0.5,
            },
            {
                "question_id": "A01",
                "answerability": "insufficient_evidence",
                "answer": "unknown",
                "confidence": 0.5,
            },
        ]
    }
    model = ClosedBenchmarkResponse.model_validate(payload)
    ids = [a.question_id for a in model.answers]
    assert len(ids) != len(set(ids))
