"""Local BM25 retrieval with gold-file isolation."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from sec_supply_chain.config import AppConfig

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?", re.I)
_BLOCK_RE = re.compile(
    r'<(BLOCK|TABLE) id="([^"]+)">(.*?)</\1>',
    re.S | re.I,
)


@dataclass
class Passage:
    block_id: str
    text: str
    accession: str
    ticker: str
    document_id: str | None


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text)]


class BM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.passages: list[Passage] = []
        self.doc_freqs: dict[str, int] = defaultdict(int)
        self.doc_lens: list[int] = []
        self.avgdl = 0.0
        self._tf: list[Counter[str]] = []

    def add(self, passages: Iterable[Passage]) -> None:
        for p in passages:
            toks = tokenize(p.text)
            tf = Counter(toks)
            self.passages.append(p)
            self._tf.append(tf)
            self.doc_lens.append(len(toks))
            for term in tf:
                self.doc_freqs[term] += 1
        self.avgdl = sum(self.doc_lens) / max(1, len(self.doc_lens))

    def search(self, query: str, top_k: int = 20) -> list[tuple[Passage, float]]:
        q = tokenize(query)
        n = len(self.passages)
        scores = [0.0] * n
        for term in q:
            df = self.doc_freqs.get(term, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, tf in enumerate(self._tf):
                f = tf.get(term, 0)
                if not f:
                    continue
                dl = self.doc_lens[i]
                denom = f + self.k1 * (1 - self.b + self.b * dl / max(self.avgdl, 1e-9))
                scores[i] += idf * (f * (self.k1 + 1)) / denom
        ranked = sorted(enumerate(scores), key=lambda x: x[1], reverse=True)
        out: list[tuple[Passage, float]] = []
        for i, s in ranked[:top_k]:
            if s <= 0:
                break
            out.append((self.passages[i], s))
        return out


def extract_passages_from_normalized(
    cfg: AppConfig,
    members: list[dict[str, Any]],
) -> list[Passage]:
    passages: list[Passage] = []
    for m in members:
        path = cfg.repo_root / m["normalized_path"]
        text = path.read_text(encoding="utf-8", errors="replace")
        for kind, bid, body in _BLOCK_RE.findall(text):
            body = re.sub(r"\s+", " ", body).strip()
            if len(body) < 40:
                continue
            passages.append(
                Passage(
                    block_id=bid,
                    text=body,
                    accession=m["accession"],
                    ticker=m["ticker"],
                    document_id=m.get("document_id"),
                )
            )
    return passages


def assert_no_gold_leakage(cfg: AppConfig, index_paths: list[Path]) -> None:
    gold_root = cfg.repo_root / "benchmarks" / "gold"
    if not gold_root.exists():
        return
    gold_texts = []
    for p in gold_root.rglob("*"):
        if p.is_file() and p.suffix in {".json", ".yaml", ".yml", ".md"}:
            gold_texts.append(p.read_text(encoding="utf-8", errors="replace"))
    blob = "\n".join(gold_texts)
    for path in index_paths:
        raw = path.read_bytes()
        # Index should not embed full gold files.
        if b"answerability" in raw and b"required_evidence" in raw and b"gold_answer" in raw:
            raise RuntimeError(f"Possible gold leakage into index artifact {path}")
        # Soft check: do not store entire gold file contents
        for gt in gold_texts:
            if len(gt) > 200 and gt[:200].encode("utf-8") in raw:
                raise RuntimeError(f"Gold file prefix found in {path}")


def build_index_for_corpus(
    cfg: AppConfig,
    corpus_manifest_path: Path,
) -> dict[str, Any]:
    manifest = json.loads(corpus_manifest_path.read_text(encoding="utf-8"))
    members = manifest["members"]
    passages = extract_passages_from_normalized(cfg, members)
    index = BM25Index()
    index.add(passages)
    out_dir = cfg.repo_root / "data" / "indexes" / manifest["corpus_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    # Persist passages for deterministic offline retrieval (BM25-only baseline).
    payload = {
        "corpus_id": manifest["corpus_id"],
        "method": "bm25_only",
        "note": "Local embeddings unavailable/disabled; labeled BM25-only baseline.",
        "rrf_k": 60,
        "passage_count": len(passages),
        "passages": [
            {
                "block_id": p.block_id,
                "accession": p.accession,
                "ticker": p.ticker,
                "document_id": p.document_id,
                "text": p.text,
            }
            for p in passages
        ],
    }
    out_path = out_dir / "bm25_passages.json"
    out_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    meta_path = out_dir / "index_meta.json"
    meta = {
        "corpus_id": manifest["corpus_id"],
        "method": "bm25_only",
        "passage_count": len(passages),
        "passages_path": str(out_path.relative_to(cfg.repo_root)),
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    assert_no_gold_leakage(cfg, [out_path, meta_path])
    return meta


def build_default_indexes(cfg: AppConfig) -> dict[str, Any]:
    """Index A/T3 layout A corpus used for Experiment C retrieval."""
    t3 = (
        cfg.repo_root
        / "data"
        / "corpora"
        / "dilution"
        / "T3"
        / "manifest_LA.json"
    )
    if not t3.is_file():
        raise FileNotFoundError(f"Missing T3 corpus manifest: {t3}")
    meta = build_index_for_corpus(cfg, t3)
    return {"indexes": [meta]}


def retrieve_for_questions(
    cfg: AppConfig,
    *,
    corpus_id: str,
    questions: list[dict[str, str]],
    per_question_quota: int = 8,
    total_input_cap: int = 64_000,
) -> dict[str, Any]:
    from sec_supply_chain.tokenization import estimate_tokens

    meta_path = cfg.repo_root / "data" / "indexes" / corpus_id / "bm25_passages.json"
    payload = json.loads(meta_path.read_text(encoding="utf-8"))
    passages = [
        Passage(
            block_id=p["block_id"],
            text=p["text"],
            accession=p["accession"],
            ticker=p["ticker"],
            document_id=p.get("document_id"),
        )
        for p in payload["passages"]
    ]
    index = BM25Index()
    index.add(passages)
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    used_tokens = 0
    per_q: dict[str, list[dict[str, Any]]] = {}
    for q in questions:
        qid = q["question_id"]
        hits = index.search(q["prompt"], top_k=per_question_quota * 3)
        kept = []
        for passage, score in hits:
            if passage.block_id in seen:
                continue
            toks = estimate_tokens(passage.text, encoding_name=cfg.context.tokenizer_proxy)
            if used_tokens + toks > total_input_cap:
                continue
            item = {
                "block_id": passage.block_id,
                "score": score,
                "tokens": toks,
                "accession": passage.accession,
                "ticker": passage.ticker,
                "text": passage.text,
            }
            kept.append(item)
            selected.append(item)
            seen.add(passage.block_id)
            used_tokens += toks
            if len(kept) >= per_question_quota:
                break
        per_q[qid] = kept
    return {
        "method": "bm25_only",
        "corpus_id": corpus_id,
        "total_tokens": used_tokens,
        "total_input_cap": total_input_cap,
        "per_question": per_q,
        "union_block_ids": [s["block_id"] for s in selected],
    }
