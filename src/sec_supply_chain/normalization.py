"""Normalize SEC HTML/primary documents into stable evidence blocks."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import warnings

import yaml
from bs4 import BeautifulSoup, NavigableString, Tag, XMLParsedAsHTMLWarning

from sec_supply_chain.config import AppConfig

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
from sec_supply_chain.evidence import (
    block_hash,
    block_id,
    document_id,
    escape_structural,
)
from sec_supply_chain.tokenization import estimate_tokens

NORMALIZER_VERSION = "norm_v1"
_WS_RE = re.compile(r"[ \t\f\v]+")
_BLANK_RE = re.compile(r"\n{3,}")


@dataclass
class EvidenceBlock:
    block_id: str
    kind: str  # paragraph | table
    section_path: str
    text: str
    text_hash: str
    locator: str | None
    ambiguous: bool = False
    notes: list[str] | None = None


def normalize_html_document(
    html: str | bytes,
    *,
    cik: str,
    accession: str,
    primary_document: str,
    form: str,
    accepted_at: str | None,
    period_end: str | None,
) -> dict[str, Any]:
    if isinstance(html, bytes):
        # SEC filings are often latin-1 / cp1252; prefer utf-8 then fallback.
        for enc in ("utf-8", "latin-1"):
            try:
                html = html.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            html = html.decode("utf-8", errors="replace")

    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    doc_id = document_id(cik, accession, primary_document)
    blocks: list[EvidenceBlock] = []
    para_i = 0
    table_i = 0
    current_section = "Document"

    body = soup.body or soup
    for el in body.descendants:
        if not isinstance(el, Tag):
            continue
        name = el.name.lower() if el.name else ""
        if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = _clean_text(el.get_text(" ", strip=True))
            if text:
                current_section = text[:200]
            continue
        if name == "table":
            # Skip nested tables; process outermost only.
            if el.find_parent("table") is not None:
                continue
            table_i += 1
            rendered, ambiguous, notes = _render_table(el)
            if not rendered.strip():
                continue
            bid = block_id(doc_id, "T", table_i)
            blocks.append(
                EvidenceBlock(
                    block_id=bid,
                    kind="table",
                    section_path=current_section,
                    text=escape_structural(rendered),
                    text_hash=block_hash(rendered),
                    locator=_dom_path(el),
                    ambiguous=ambiguous,
                    notes=notes or None,
                )
            )
            continue
        if name in {"p", "li", "div"}:
            # Avoid double-counting divs that only wrap a table/p.
            if name == "div" and el.find(["p", "table", "div"]):
                continue
            if el.find_parent("table") is not None:
                continue
            text = _clean_text(el.get_text(" ", strip=True))
            if len(text) < 40:
                continue
            para_i += 1
            bid = block_id(doc_id, "P", para_i)
            blocks.append(
                EvidenceBlock(
                    block_id=bid,
                    kind="paragraph",
                    section_path=current_section,
                    text=escape_structural(text),
                    text_hash=block_hash(text),
                    locator=_dom_path(el),
                )
            )

    serialized = _serialize_document(
        doc_id=doc_id,
        cik=cik,
        accession=accession,
        form=form,
        accepted_at=accepted_at,
        period_end=period_end,
        blocks=blocks,
    )
    norm_sha = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return {
        "document_id": doc_id,
        "cik": cik,
        "accession": accession,
        "primary_document": primary_document,
        "form": form,
        "accepted_at": accepted_at,
        "period_end": period_end,
        "normalizer_version": NORMALIZER_VERSION,
        "block_count": len(blocks),
        "paragraph_count": para_i,
        "table_count": table_i,
        "ambiguous_tables": sum(1 for b in blocks if b.ambiguous),
        "normalized_sha256": norm_sha,
        "normalized_bytes": len(serialized.encode("utf-8")),
        "blocks": [asdict(b) for b in blocks],
        "serialized_text": serialized,
    }


def normalize_from_manifest(cfg: AppConfig, manifest_path: Path | None = None) -> dict[str, Any]:
    manifest_path = manifest_path or (
        cfg.repo_root / "data" / "manifests" / "latest_raw_manifest.yaml"
    )
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest: {manifest_path}")
    payload = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    records = payload.get("records") or []
    out_root = cfg.repo_root / "data" / "normalized"
    out_root.mkdir(parents=True, exist_ok=True)

    updated: list[dict[str, Any]] = []
    failures: list[str] = []
    for rec in records:
        if rec.get("status") != "acquired" or not rec.get("raw_path"):
            updated.append(rec)
            continue
        raw_path = cfg.repo_root / rec["raw_path"]
        if not raw_path.is_file():
            rec = dict(rec)
            rec["status"] = "normalize_skipped"
            rec["skip_reason"] = "raw_missing"
            updated.append(rec)
            failures.append(f"missing raw {raw_path}")
            continue
        try:
            result = normalize_html_document(
                raw_path.read_bytes(),
                cik=rec["issuer_cik"],
                accession=rec["accession"],
                primary_document=rec["primary_document"],
                form=rec["form"],
                accepted_at=rec.get("accepted_at_utc"),
                period_end=rec.get("period_end"),
            )
        except Exception as exc:  # noqa: BLE001 — record and continue
            rec = dict(rec)
            rec["status"] = "normalize_failed"
            rec["skip_reason"] = f"normalize_error:{exc}"
            updated.append(rec)
            failures.append(f"{rec.get('accession')}: {exc}")
            continue

        dest_dir = out_root / rec["issuer_cik"] / rec["accession"].replace("-", "")
        dest_dir.mkdir(parents=True, exist_ok=True)
        text_path = dest_dir / f"{rec['primary_document']}.norm.txt"
        meta_path = dest_dir / f"{rec['primary_document']}.norm.json"
        # Never overwrite a hashed normalized artifact used in scored experiments:
        # if content differs, write a versioned file.
        if text_path.exists():
            existing = hashlib.sha256(text_path.read_bytes()).hexdigest()
            if existing != result["normalized_sha256"]:
                text_path = dest_dir / f"{rec['primary_document']}.{NORMALIZER_VERSION}.norm.txt"
                meta_path = dest_dir / f"{rec['primary_document']}.{NORMALIZER_VERSION}.norm.json"

        text_path.write_text(result["serialized_text"], encoding="utf-8")
        meta = {k: v for k, v in result.items() if k != "serialized_text"}
        # Keep block texts in meta for downstream corpus builders.
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

        tokens = estimate_tokens(
            result["serialized_text"], encoding_name=cfg.context.tokenizer_proxy
        )
        uplifted = int(tokens * (1 + cfg.context.initial_estimation_uplift))
        rec = dict(rec)
        rec["status"] = "normalized"
        rec["normalized_sha256"] = result["normalized_sha256"]
        rec["normalized_bytes"] = result["normalized_bytes"]
        rec["estimated_tokens"] = tokens
        rec["estimated_tokens_uplifted"] = uplifted
        rec["normalizer_version"] = NORMALIZER_VERSION
        rec["document_id"] = result["document_id"]
        rec["normalized_path"] = str(text_path.relative_to(cfg.repo_root))
        rec["normalized_meta_path"] = str(meta_path.relative_to(cfg.repo_root))
        rec["block_count"] = result["block_count"]
        rec["ambiguous_tables"] = result["ambiguous_tables"]
        updated.append(rec)

    release_id = payload.get("release_id") or "unknown"
    out_manifest = {
        **payload,
        "records": updated,
        "normalized_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "normalizer_version": NORMALIZER_VERSION,
        "tokenizer_proxy": cfg.context.tokenizer_proxy,
        "estimation_uplift": cfg.context.initial_estimation_uplift,
        "normalize_failures": failures,
    }
    out_path = cfg.repo_root / "data" / "manifests" / f"{release_id}_normalized_manifest.yaml"
    latest = cfg.repo_root / "data" / "manifests" / "latest_normalized_manifest.yaml"
    text = yaml.safe_dump(out_manifest, sort_keys=False)
    out_path.write_text(text, encoding="utf-8")
    latest.write_text(text, encoding="utf-8")
    return {
        "manifest_path": str(out_path),
        "normalized": sum(1 for r in updated if r.get("status") == "normalized"),
        "failures": failures,
    }


def _clean_text(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = _WS_RE.sub(" ", text)
    text = _BLANK_RE.sub("\n\n", text)
    return text.strip()


def _render_table(table: Tag) -> tuple[str, bool, list[str]]:
    notes: list[str] = []
    ambiguous = False
    rows: list[str] = []
    for tr in table.find_all("tr"):
        cells = []
        for cell in tr.find_all(["th", "td"], recursive=False):
            raw = cell.get_text(" ", strip=True).replace("\xa0", " ")
            # Preserve dashes/blanks; do not coerce to zero.
            if raw == "":
                raw = ""
            cells.append(raw)
            if cell.has_attr("colspan") or cell.has_attr("rowspan"):
                ambiguous = True
                notes.append("multirow_or_multicolumn_header")
        if cells:
            rows.append(" | ".join(cells))
    if ambiguous:
        notes = sorted(set(notes))
    return "\n".join(rows), ambiguous, notes


def _dom_path(el: Tag) -> str:
    parts: list[str] = []
    cur: Tag | NavigableString | None = el
    while isinstance(cur, Tag) and cur.name and cur.name.lower() != "[document]":
        parent = cur.parent
        if isinstance(parent, Tag):
            siblings = [c for c in parent.find_all(cur.name, recursive=False)]
            idx = siblings.index(cur) + 1 if cur in siblings else 1
            parts.append(f"{cur.name}[{idx}]")
        else:
            parts.append(cur.name)
        cur = parent
        if len(parts) > 12:
            break
    return "/" + "/".join(reversed(parts))


def _serialize_document(
    *,
    doc_id: str,
    cik: str,
    accession: str,
    form: str,
    accepted_at: str | None,
    period_end: str | None,
    blocks: list[EvidenceBlock],
) -> str:
    lines = [
        (
            f'<DOCUMENT id="{doc_id}" cik="{cik}" accession="{accession}" '
            f'form="{form}" accepted_at="{accepted_at or ""}" '
            f'period_end="{period_end or ""}">'
        )
    ]
    current = None
    for block in blocks:
        if block.section_path != current:
            if current is not None:
                lines.append("</SECTION>")
            current = block.section_path
            safe_path = escape_structural(current)
            lines.append(f'<SECTION path="{safe_path}">')
        if block.kind == "table":
            lines.append(f'<TABLE id="{block.block_id}">')
            lines.append(block.text)
            lines.append("</TABLE>")
        else:
            lines.append(f'<BLOCK id="{block.block_id}">')
            lines.append(block.text)
            lines.append("</BLOCK>")
    if current is not None:
        lines.append("</SECTION>")
    lines.append("</DOCUMENT>")
    return "\n".join(lines)
