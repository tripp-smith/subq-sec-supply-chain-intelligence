"""Stable evidence document and block IDs."""

from __future__ import annotations

import hashlib
import re


def cik10(cik: str | int) -> str:
    return str(int(str(cik).lstrip("0") or "0")).zfill(10)


def accession_undashed(accession: str) -> str:
    return accession.replace("-", "")


def document_id(cik: str | int, accession: str, primary_document: str) -> str:
    raw = f"{cik10(cik)}|{accession}|{primary_document}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"D_{digest}"


def block_id(doc_id: str, kind: str, ordinal: int) -> str:
    """kind: P for paragraph/block, T for table."""
    prefix = "P" if kind.upper().startswith("P") else "T"
    return f"{doc_id}:{prefix}{ordinal:04d}"


def block_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def escape_structural(text: str) -> str:
    """Escape source text that resembles structural delimiters."""
    return (
        text.replace("<DOCUMENT", "&lt;DOCUMENT")
        .replace("</DOCUMENT", "&lt;/DOCUMENT")
        .replace("<SECTION", "&lt;SECTION")
        .replace("</SECTION", "&lt;/SECTION")
        .replace("<BLOCK", "&lt;BLOCK")
        .replace("</BLOCK", "&lt;/BLOCK")
        .replace("<TABLE", "&lt;TABLE")
        .replace("</TABLE", "&lt;/TABLE")
    )


_ITEM_RE = re.compile(r"^\s*item\s+(\d+[a-z]?)\s*[.\-:]?\s*(.*)$", re.IGNORECASE)
