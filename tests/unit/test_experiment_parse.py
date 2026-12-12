"""Closed-response parse and dry-run gate tests."""

from __future__ import annotations

import json
from pathlib import Path

from sec_supply_chain.cli import main
from sec_supply_chain.experiment_exec import parse_closed_response


def _valid_answers() -> dict:
    answers = []
    for i in range(1, 17):
        answers.append(
            {
                "question_id": f"A{i:02d}",
                "answerability": "insufficient_evidence",
                "answer": "n/a",
                "confidence": 0.1,
                "claims": [],
                "calculations": [],
                "limitations": [],
                "missing_evidence": ["none"],
            }
        )
    return {"answers": answers}


def test_parse_closed_response_ok():
    raw = json.dumps(_valid_answers())
    parsed = parse_closed_response(raw)
    assert parsed["parse_ok"] is True
    assert parsed["missing_ids"] == []
    assert len(parsed["answers"]) == 16


def test_parse_closed_response_missing_ids():
    data = _valid_answers()
    data["answers"] = data["answers"][:14]
    parsed = parse_closed_response(json.dumps(data))
    assert parsed["parse_ok"] is False
    assert "A15" in parsed["missing_ids"]


def test_run_dry_requires_plan_hash(tmp_path: Path, capsys):
    ledger = tmp_path / "budget.sqlite"
    code = main(["--ledger", str(ledger), "run", "--plan-hash", "deadbeef" * 8])
    # Missing plan file -> error
    assert code == 1
    err = capsys.readouterr().err
    assert "No plan found" in err or "plan" in err.lower()
