"""Retrieval gold-isolation checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sec_supply_chain.config import load_config
from sec_supply_chain.retrieval import assert_no_gold_leakage


def test_assert_no_gold_leakage_on_clean_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = tmp_path
    gold = repo / "benchmarks" / "gold"
    gold.mkdir(parents=True)
    gold.joinpath("closed_a_gold.json").write_text(
        json.dumps(
            {
                "answers": [{"question_id": "A01", "gold_answer": "x"}],
                "answerability": {"A01": True},
                "required_evidence": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    idx = repo / "data" / "indexes" / "x"
    idx.mkdir(parents=True)
    clean = idx / "bm25_passages.json"
    clean.write_text(json.dumps({"passages": [{"text": "supplier concentration"}]}) + "\n", encoding="utf-8")

    monkeypatch.chdir(repo)
    # Minimal AppConfig via load if possible; else monkeypatch attribute.
    try:
        cfg = load_config(repo)
    except Exception:
        class _Cfg:
            repo_root = repo

        cfg = _Cfg()  # type: ignore[assignment]
    assert_no_gold_leakage(cfg, [clean])


def test_assert_no_gold_leakage_detects_answer_keys(tmp_path: Path):
    repo = tmp_path
    (repo / "benchmarks" / "gold").mkdir(parents=True)
    (repo / "benchmarks" / "gold" / "x.json").write_text('{"note":"gold"}\n', encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "answerability": {},
                "required_evidence": [],
                "gold_answer": "leak",
            }
        ),
        encoding="utf-8",
    )

    class _Cfg:
        repo_root = repo

    with pytest.raises(RuntimeError, match="gold leakage"):
        assert_no_gold_leakage(_Cfg(), [bad])  # type: ignore[arg-type]
