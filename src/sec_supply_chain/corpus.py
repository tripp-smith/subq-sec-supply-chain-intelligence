"""Full-P0 corpus packing and family construction."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from sec_supply_chain.config import AppConfig
from sec_supply_chain.tokenization import estimate_tokens

DEFAULT_PACK_ORDER = ["NVDA", "TSM", "MU", "ASML", "FN", "AVGO", "ANET", "MSFT"]
PROMPT_OVERHEAD_TOKENS = 8_000  # instructions + schema + question batch allowance


@dataclass(frozen=True)
class FilingRef:
    ticker: str
    cik: str
    accession: str
    form: str
    period_end: str | None
    fiscal_year: int | None
    document_id: str | None
    normalized_path: str
    estimated_tokens: int
    estimated_tokens_uplifted: int


def load_normalized_filings(cfg: AppConfig) -> list[FilingRef]:
    path = cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: list[FilingRef] = []
    for rec in payload.get("records") or []:
        if rec.get("status") != "normalized" or not rec.get("normalized_path"):
            continue
        tokens = int(rec.get("estimated_tokens") or 0)
        uplifted = int(
            rec.get("estimated_tokens_uplifted")
            or tokens * (1 + cfg.context.initial_estimation_uplift)
        )
        out.append(
            FilingRef(
                ticker=str(rec["ticker_at_resolution"]),
                cik=str(rec["issuer_cik"]),
                accession=str(rec["accession"]),
                form=str(rec["form"]),
                period_end=rec.get("period_end"),
                fiscal_year=rec.get("fiscal_year"),
                document_id=rec.get("document_id"),
                normalized_path=str(rec["normalized_path"]),
                estimated_tokens=tokens,
                estimated_tokens_uplifted=uplifted,
            )
        )
    return out


def _pack_order(cfg: AppConfig) -> list[str]:
    raw = None
    # Optional keys from research.yaml beyond typed settings.
    research_yaml = yaml.safe_load(
        (cfg.repo_root / "config" / "research.yaml").read_text(encoding="utf-8")
    )
    raw = (research_yaml.get("research") or {}).get("corpus_pack_order")
    return list(raw) if raw else list(DEFAULT_PACK_ORDER)


def ordered_filings(filings: list[FilingRef], pack_order: list[str]) -> list[FilingRef]:
    by_ticker: dict[str, list[FilingRef]] = {t: [] for t in pack_order}
    extras: list[FilingRef] = []
    for f in filings:
        if f.ticker in by_ticker:
            by_ticker[f.ticker].append(f)
        else:
            extras.append(f)
    for t in by_ticker:
        by_ticker[t].sort(key=lambda x: (x.period_end or "", x.accession), reverse=True)
    # Round-robin newest-first across tickers.
    queues = [by_ticker[t] for t in pack_order if by_ticker[t]]
    ordered: list[FilingRef] = []
    while any(queues):
        for q in queues:
            if q:
                ordered.append(q.pop(0))
    ordered.extend(sorted(extras, key=lambda x: (x.ticker, x.period_end or ""), reverse=True))
    return ordered


def pack_to_budget(
    filings: list[FilingRef],
    *,
    budget_tokens: int,
    uplift: float,
    overhead_tokens: int = PROMPT_OVERHEAD_TOKENS,
    required: list[FilingRef] | None = None,
    force_required: bool = True,
    reserved_tokens: int = 0,
) -> tuple[list[FilingRef], list[FilingRef], int]:
    """Pack whole filings until budget.

    When force_required is True, required filings are always kept (may exceed
    nominal tier). When False, required are only preferred if they fit; callers
    should inject required evidence blocks separately.
    """
    del uplift  # callers pass uplifted token fields on FilingRef
    effective_budget = max(0, budget_tokens - overhead_tokens - reserved_tokens)
    selected: list[FilingRef] = []
    used = 0
    required = list(required or [])
    required_ids = {f.accession for f in required}
    if force_required:
        for f in required:
            selected.append(f)
            used += f.estimated_tokens_uplifted
    for f in filings:
        if f.accession in required_ids and force_required:
            continue
        if f.accession in {s.accession for s in selected}:
            continue
        cost = f.estimated_tokens_uplifted
        if used + cost > effective_budget:
            continue
        selected.append(f)
        used += cost
    selected_ids = {f.accession for f in selected}
    held = [f for f in filings if f.accession not in selected_ids]
    return selected, held, used + overhead_tokens + reserved_tokens


def load_required_evidence_blocks(cfg: AppConfig) -> dict[str, Any]:
    """Extract gold-required BLOCK/TABLE excerpts from normalized filings."""
    import re

    gold = json.loads(
        (cfg.repo_root / "benchmarks" / "gold" / "closed_a_gold.json").read_text(encoding="utf-8")
    )
    needed: list[str] = []
    for ans in gold.get("answers") or []:
        for g in ans.get("required_evidence_groups") or []:
            needed.extend(g.get("block_ids") or [])
    seen: set[str] = set()
    block_ids: list[str] = []
    for b in needed:
        if b not in seen:
            seen.add(b)
            block_ids.append(b)

    man = yaml.safe_load(
        (cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml").read_text(
            encoding="utf-8"
        )
    )
    block_re = re.compile(r'<(BLOCK|TABLE) id="([^"]+)">(.*?)</\1>', re.S | re.I)
    excerpts: list[str] = []
    members: list[dict[str, Any]] = []
    for rec in man.get("records") or []:
        if rec.get("accession") not in set(gold.get("required_filings") or []):
            continue
        path = cfg.repo_root / rec["normalized_path"]
        text = path.read_text(encoding="utf-8", errors="replace")
        found = []
        for kind, bid, body in block_re.findall(text):
            if bid in seen:
                found.append(
                    f'<{kind.upper()} id="{bid}">\n{body.strip()}\n</{kind.upper()}>'
                )
        if not found:
            continue
        chunk = (
            f'<DOCUMENT id="{rec.get("document_id")}" accession="{rec["accession"]}" '
            f'ticker="{rec["ticker_at_resolution"]}">\n'
            + "\n".join(found)
            + "\n</DOCUMENT>\n"
        )
        excerpts.append(chunk)
        members.append(
            {
                "ticker": rec["ticker_at_resolution"],
                "cik": rec["issuer_cik"],
                "accession": rec["accession"],
                "form": rec["form"],
                "period_end": rec.get("period_end"),
                "fiscal_year": rec.get("fiscal_year"),
                "document_id": rec.get("document_id"),
                "normalized_path": rec["normalized_path"],
                "estimated_tokens": estimate_tokens(chunk, encoding_name=cfg.context.tokenizer_proxy),
                "estimated_tokens_uplifted": 0,
                "excerpt_blocks": [b for b in block_ids if b.startswith(str(rec.get("document_id")))],
                "member_kind": "required_blocks",
            }
        )
    body = "\n".join(excerpts)
    tokens = estimate_tokens(body, encoding_name=cfg.context.tokenizer_proxy)
    uplifted = int(tokens * (1 + cfg.context.initial_estimation_uplift))
    return {
        "body": body,
        "members": members,
        "block_ids": block_ids,
        "required_accessions": gold.get("required_filings") or [],
        "tokens": tokens,
        "tokens_uplifted": uplifted,
    }


def build_t0_required_blocks_corpus(
    cfg: AppConfig,
    *,
    layout: str,
    seed: int,
) -> dict[str, Any]:
    """T0 holds required gold evidence blocks (not whole mega-filings)."""
    import re

    bundle = load_required_evidence_blocks(cfg)
    members = list(bundle["members"])
    body = bundle["body"]
    if layout.upper() == "B":
        docs = re.findall(r"(<DOCUMENT\b.*?</DOCUMENT>\n?)", body, flags=re.S)
        if docs:
            rng = random.Random(seed)
            rng.shuffle(docs)
            body = "\n".join(docs)
            rng = random.Random(seed)
            rng.shuffle(members)

    uplifted = bundle["tokens_uplifted"] + PROMPT_OVERHEAD_TOKENS
    out_dir = cfg.repo_root / "data" / "corpora" / "dilution" / "T0"
    out_dir.mkdir(parents=True, exist_ok=True)
    layout_suffix = f"_L{layout}"
    text_path = out_dir / f"corpus{layout_suffix}.txt"
    text_path.write_text(body, encoding="utf-8")
    corpus_id = "dilution_T0" + layout_suffix + "_" + _corpus_hash([body])[:16]
    manifest = {
        "corpus_id": corpus_id,
        "family": "dilution",
        "tier_name": "T0",
        "layout": layout,
        "seed": seed,
        "target_tokens": 128_000,
        "estimated_input_tokens": uplifted,
        "uplift": cfg.context.initial_estimation_uplift,
        "tokenizer_proxy": cfg.context.tokenizer_proxy,
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "member_count": len(members),
        "tickers": sorted({m["ticker"] for m in members}),
        "required_accessions": bundle["required_accessions"],
        "required_block_ids": bundle["block_ids"],
        "members": members,
        "held_out": [],
        "corpus_text_path": str(text_path.relative_to(cfg.repo_root)),
        "serialization_hash": _corpus_hash([body]),
        "meta": {"t0_mode": "required_evidence_blocks"},
    }
    man_path = out_dir / f"manifest{layout_suffix}.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def write_blocks_plus_filings_corpus(
    cfg: AppConfig,
    *,
    family: str,
    tier_name: str,
    layout: str,
    seed: int,
    selected: list[FilingRef],
    held_out: list[FilingRef],
    target_tokens: int,
    required_accessions: list[str],
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Required gold blocks + packed whole filings under a tier budget."""
    bundle = load_required_evidence_blocks(cfg)
    block_body = bundle["body"]
    block_cost = bundle["tokens_uplifted"]
    parts = [block_body]
    members: list[dict[str, Any]] = list(bundle["members"])
    used = block_cost
    for f in selected:
        text = (cfg.repo_root / f.normalized_path).read_text(encoding="utf-8", errors="replace")
        parts.append(text)
        used += f.estimated_tokens_uplifted
        members.append({**asdict(f), "bytes": len(text.encode("utf-8")), "member_kind": "filing"})
    body = "\n\n".join(parts)
    est = used + PROMPT_OVERHEAD_TOKENS
    out_dir = cfg.repo_root / "data" / "corpora" / family / tier_name
    out_dir.mkdir(parents=True, exist_ok=True)
    layout_suffix = f"_L{layout}" if layout else ""
    text_path = out_dir / f"corpus{layout_suffix}.txt"
    text_path.write_text(body, encoding="utf-8")
    corpus_id = f"{family}_{tier_name}{layout_suffix}_" + _corpus_hash([body])[:16]
    manifest = {
        "corpus_id": corpus_id,
        "family": family,
        "tier_name": tier_name,
        "layout": layout,
        "seed": seed,
        "target_tokens": target_tokens,
        "estimated_input_tokens": est,
        "uplift": cfg.context.initial_estimation_uplift,
        "tokenizer_proxy": cfg.context.tokenizer_proxy,
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "member_count": len(members),
        "tickers": sorted({m["ticker"] for m in members}),
        "required_accessions": required_accessions,
        "required_block_ids": bundle["block_ids"],
        "members": members,
        "held_out": [asdict(f) for f in held_out],
        "corpus_text_path": str(text_path.relative_to(cfg.repo_root)),
        "serialization_hash": _corpus_hash([body]),
        "meta": {
            **(meta or {}),
            "mode": "required_blocks_plus_filings",
            "required_block_tokens_uplifted": block_cost,
        },
    }
    man_path = out_dir / f"manifest{layout_suffix}.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def layout_permute(
    selected: list[FilingRef],
    *,
    seed: int,
    schedule: str,
) -> list[FilingRef]:
    """Layout A: pack order. Layout B: seeded group permutation preserving within-filing integrity."""
    if schedule.upper() == "A":
        return list(selected)
    rng = random.Random(seed)
    # Group by ticker, permute ticker groups, keep within-ticker order.
    by_ticker: dict[str, list[FilingRef]] = {}
    for f in selected:
        by_ticker.setdefault(f.ticker, []).append(f)
    keys = list(by_ticker.keys())
    rng.shuffle(keys)
    out: list[FilingRef] = []
    for k in keys:
        out.extend(by_ticker[k])
    return out


def _corpus_hash(parts: list[str]) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def write_corpus_artifact(
    cfg: AppConfig,
    *,
    family: str,
    tier_name: str,
    layout: str,
    seed: int | None,
    selected: list[FilingRef],
    held_out: list[FilingRef],
    target_tokens: int,
    estimated_input_tokens: int,
    required_accessions: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    out_dir = cfg.repo_root / "data" / "corpora" / family / tier_name
    out_dir.mkdir(parents=True, exist_ok=True)
    layout_suffix = f"_L{layout}" if layout else ""
    members = []
    serialization_parts = []
    for f in selected:
        path = cfg.repo_root / f.normalized_path
        text = path.read_text(encoding="utf-8", errors="replace")
        members.append({**asdict(f), "bytes": len(text.encode("utf-8"))})
        serialization_parts.append(f.accession)
        serialization_parts.append(text)
    corpus_id = (
        f"{family}_{tier_name}{layout_suffix}_"
        + _corpus_hash(serialization_parts)[:16]
    )
    # Write concatenated corpus text for runners (large).
    text_path = out_dir / f"corpus{layout_suffix}.txt"
    with text_path.open("w", encoding="utf-8") as fh:
        for f in selected:
            fh.write((cfg.repo_root / f.normalized_path).read_text(encoding="utf-8", errors="replace"))
            fh.write("\n\n")
    manifest = {
        "corpus_id": corpus_id,
        "family": family,
        "tier_name": tier_name,
        "layout": layout,
        "seed": seed,
        "target_tokens": target_tokens,
        "estimated_input_tokens": estimated_input_tokens,
        "uplift": cfg.context.initial_estimation_uplift,
        "tokenizer_proxy": cfg.context.tokenizer_proxy,
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "member_count": len(selected),
        "tickers": sorted({f.ticker for f in selected}),
        "required_accessions": required_accessions or [],
        "members": members,
        "held_out": [asdict(f) for f in held_out],
        "corpus_text_path": str(text_path.relative_to(cfg.repo_root)),
        "serialization_hash": _corpus_hash(serialization_parts),
        "meta": meta or {},
    }
    man_path = out_dir / f"manifest{layout_suffix}.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_all_corpora(
    cfg: AppConfig,
    *,
    required_accessions: list[str] | None = None,
) -> dict[str, Any]:
    filings = load_normalized_filings(cfg)
    base_order = ordered_filings(filings, _pack_order(cfg))
    required = [f for f in base_order if f.accession in set(required_accessions or [])]
    # When forcing whole required filings, prefer them first. Soft/block packing
    # keeps round-robin order so distractors can fill under-budget tiers.
    req_ids = {f.accession for f in required}
    forced_order = required + [f for f in base_order if f.accession not in req_ids] if required else base_order

    tiers = {
        "T0": 128_000,
        "T1": 500_000,
        "T2": 1_000_000,
        "T3": 2_000_000,
        "T4": 3_000_000,
        "T5": 3_800_000,
    }
    seeds = (cfg.experiments.get("a") or {}).get("layout_seeds") or [1729, 2718]
    seed_a, seed_b = int(seeds[0]), int(seeds[1])

    artifacts: list[dict[str, Any]] = []
    block_bundle = load_required_evidence_blocks(cfg)
    required_whole_cost = sum(f.estimated_tokens_uplifted for f in required)

    # T0: required gold blocks only (keeps evidence invariant under 128k).
    for layout, seed in [("A", seed_a), ("B", seed_b)]:
        artifacts.append(build_t0_required_blocks_corpus(cfg, layout=layout, seed=seed))

    for tier_name, budget in tiers.items():
        if tier_name == "T0":
            continue
        # ASML 20-F alone is ~673k uplifted; when whole required filings leave
        # little headroom for distractors, keep evidence via blocks and pack
        # additional filings into the remainder (preserves T1⊂T2 dilution).
        headroom = budget - (required_whole_cost + PROMPT_OVERHEAD_TOKENS)
        use_blocks = headroom < 100_000
        if use_blocks:
            selected, held, _est = pack_to_budget(
                base_order,
                budget_tokens=budget,
                uplift=cfg.context.initial_estimation_uplift,
                required=required,
                force_required=False,
                reserved_tokens=block_bundle["tokens_uplifted"],
            )
            for layout, seed in [("A", seed_a), ("B", seed_b)]:
                laid = layout_permute(selected, seed=seed, schedule=layout)
                artifacts.append(
                    write_blocks_plus_filings_corpus(
                        cfg,
                        family="dilution",
                        tier_name=tier_name,
                        layout=layout,
                        seed=seed,
                        selected=laid,
                        held_out=held,
                        target_tokens=budget,
                        required_accessions=[f.accession for f in required],
                        meta={"required_forced": False},
                    )
                )
        else:
            selected, held, est = pack_to_budget(
                forced_order,
                budget_tokens=budget,
                uplift=cfg.context.initial_estimation_uplift,
                required=required,
                force_required=True,
            )
            for layout, seed in [("A", seed_a), ("B", seed_b)]:
                laid = layout_permute(selected, seed=seed, schedule=layout)
                artifacts.append(
                    write_corpus_artifact(
                        cfg,
                        family="dilution",
                        tier_name=tier_name,
                        layout=layout,
                        seed=seed,
                        selected=laid,
                        held_out=held,
                        target_tokens=budget,
                        estimated_input_tokens=est,
                        required_accessions=[f.accession for f in required],
                        meta={"required_forced": True},
                    )
                )

    # Expansion nested 500k / 2M
    for tier_name, budget in [("E500K", 500_000), ("E2M", 2_000_000)]:
        use_blocks = required_whole_cost + PROMPT_OVERHEAD_TOKENS > budget
        if use_blocks:
            selected, held, _est = pack_to_budget(
                base_order,
                budget_tokens=budget,
                uplift=cfg.context.initial_estimation_uplift,
                required=required,
                force_required=False,
                reserved_tokens=block_bundle["tokens_uplifted"],
            )
            artifacts.append(
                write_blocks_plus_filings_corpus(
                    cfg,
                    family="expansion",
                    tier_name=tier_name,
                    layout="A",
                    seed=seed_a,
                    selected=selected,
                    held_out=held,
                    target_tokens=budget,
                    required_accessions=[f.accession for f in required],
                    meta={"nested": True, "required_forced": False},
                )
            )
        else:
            selected, held, est = pack_to_budget(
                forced_order,
                budget_tokens=budget,
                uplift=cfg.context.initial_estimation_uplift,
                required=required,
                force_required=True,
            )
            artifacts.append(
                write_corpus_artifact(
                    cfg,
                    family="expansion",
                    tier_name=tier_name,
                    layout="A",
                    seed=seed_a,
                    selected=selected,
                    held_out=held,
                    target_tokens=budget,
                    estimated_input_tokens=est,
                    required_accessions=[f.accession for f in required],
                    meta={"nested": True, "required_forced": True},
                )
            )

    # Discovery 2M
    selected, held, est = pack_to_budget(
        base_order, budget_tokens=2_000_000, uplift=cfg.context.initial_estimation_uplift, required=None
    )
    art = write_corpus_artifact(
        cfg,
        family="discovery",
        tier_name="D2M",
        layout="A",
        seed=seed_a,
        selected=selected,
        held_out=held,
        target_tokens=2_000_000,
        estimated_input_tokens=est,
        meta={"no_gold_labels": True},
    )
    artifacts.append(art)

    index = {
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "artifact_count": len(artifacts),
        "corpora": [
            {
                "corpus_id": a["corpus_id"],
                "family": a["family"],
                "tier_name": a["tier_name"],
                "layout": a["layout"],
                "tickers": a["tickers"],
                "member_count": a["member_count"],
                "estimated_input_tokens": a["estimated_input_tokens"],
                "serialization_hash": a["serialization_hash"],
            }
            for a in artifacts
        ],
    }
    index_path = cfg.repo_root / "data" / "corpora" / "index.json"
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index
