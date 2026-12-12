"""Benchmark load/validate helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sec_supply_chain.config import AppConfig


class BenchmarkError(RuntimeError):
    pass


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise BenchmarkError(f"Missing benchmark file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def validate_benchmark(cfg: AppConfig) -> dict[str, Any]:
    qpath = cfg.repo_root / "benchmarks" / "questions" / "closed_a.json"
    gpath = cfg.repo_root / "benchmarks" / "gold" / "closed_a_gold.json"
    bq = cfg.repo_root / "benchmarks" / "questions" / "expansion_b.json"
    bg = cfg.repo_root / "benchmarks" / "gold" / "expansion_b_gold.json"
    questions = _load_json(qpath)
    gold = _load_json(gpath)
    b_questions = _load_json(bq)
    b_gold = _load_json(bg)

    qids = [q["question_id"] for q in questions["questions"]]
    if len(qids) != 16 or len(set(qids)) != 16:
        raise BenchmarkError("closed_a must contain 16 unique question_ids")
    gids = [a["question_id"] for a in gold["answers"]]
    if set(qids) != set(gids):
        raise BenchmarkError("gold answers must match closed_a question ids exactly")

    b_qids = [q["question_id"] for q in b_questions["questions"]]
    if len(b_qids) != 8:
        raise BenchmarkError("expansion_b must contain 8 questions")
    for tier in ("E500K", "E2M"):
        answers = (b_gold.get("tier_gold") or {}).get(tier, {}).get("answers") or {}
        if set(b_qids) != set(answers):
            raise BenchmarkError(f"B gold tier {tier} missing answers")

    # Ensure A15/A16 remain insufficient_evidence
    by_id = {a["question_id"]: a for a in gold["answers"]}
    for uid in ("A15", "A16"):
        if by_id[uid]["answerability"] != "insufficient_evidence":
            raise BenchmarkError(f"{uid} must remain insufficient_evidence")

    # Required filings exist in normalized manifest
    import yaml

    man = yaml.safe_load(
        (cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml").read_text(
            encoding="utf-8"
        )
    )
    acc = {r.get("accession") for r in man.get("records") or [] if r.get("status") == "normalized"}
    missing = [a for a in gold.get("required_filings") or [] if a not in acc]
    if missing:
        raise BenchmarkError(f"required gold filings missing from corpus: {missing}")

    # Oracle budget estimate: union of required block texts
    oracle_tokens = estimate_oracle_tokens(cfg, gold)
    oracle_ok = oracle_tokens <= 32_000
    return {
        "closed_a_questions": len(qids),
        "expansion_b_questions": len(b_qids),
        "a15_a16_insufficient": True,
        "required_filings_present": True,
        "oracle_estimated_tokens": oracle_tokens,
        "oracle_fits_32k": oracle_ok,
        "review_status": gold.get("review_status"),
    }


def estimate_oracle_tokens(cfg: AppConfig, gold: dict[str, Any]) -> int:
    from sec_supply_chain.tokenization import estimate_tokens

    # Map block_id -> text via scanning required filings' normalized files.
    import yaml

    man = yaml.safe_load(
        (cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml").read_text(
            encoding="utf-8"
        )
    )
    needed: set[str] = set()
    for ans in gold.get("answers") or []:
        for g in ans.get("required_evidence_groups") or []:
            needed.update(g.get("block_ids") or [])
            for alt in g.get("alternatives") or []:
                needed.update(alt)

    block_text: dict[str, str] = {}
    import re

    block_re = re.compile(r'<(BLOCK|TABLE) id="([^"]+)">(.*?)</\1>', re.S | re.I)
    for rec in man.get("records") or []:
        if rec.get("accession") not in set(gold.get("required_filings") or []):
            continue
        path = cfg.repo_root / rec["normalized_path"]
        text = path.read_text(encoding="utf-8", errors="replace")
        for _, bid, body in block_re.findall(text):
            if bid in needed:
                block_text[bid] = re.sub(r"\s+", " ", body).strip()

    missing = needed - set(block_text)
    if missing:
        # Non-fatal for provisional gold that references blocks not yet resolved.
        pass
    blob = "\n".join(block_text[b] for b in sorted(block_text))
    return estimate_tokens(blob, encoding_name=cfg.context.tokenizer_proxy) if blob else 0


def required_accessions(cfg: AppConfig) -> list[str]:
    gold = _load_json(cfg.repo_root / "benchmarks" / "gold" / "closed_a_gold.json")
    return list(gold.get("required_filings") or [])
