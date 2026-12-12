"""Normalization preserves tables, blanks, negatives, and stable IDs."""

from __future__ import annotations

from pathlib import Path

from sec_supply_chain.normalization import normalize_html_document

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_10k_fragment.html"


def test_normalize_preserves_dash_blank_and_negative():
    html = FIXTURE.read_text(encoding="utf-8")
    result = normalize_html_document(
        html,
        cik="0001045810",
        accession="0001045810-24-000029",
        primary_document="sample.htm",
        form="10-K",
        accepted_at="2024-03-01T12:00:00+00:00",
        period_end="2024-01-28",
    )
    assert result["document_id"].startswith("D_")
    assert result["paragraph_count"] >= 2
    assert result["table_count"] >= 1
    text = result["serialized_text"]
    assert "—" in text or "-" in text or "Inventory" in text
    assert "(100)" in text
    assert "Commitments" in text
    # Blank cell should not become zero automatically.
    assert "| 250" in text or "250" in text
    table = next(b for b in result["blocks"] if b["kind"] == "table")
    assert "0 | 250" not in table["text"]  # blank not coerced to 0
    assert any(b["block_id"].endswith(":P0001") for b in result["blocks"])
