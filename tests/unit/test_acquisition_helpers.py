"""Offline acquisition helpers: CIK, accession, cutoff filtering."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sec_supply_chain.acquisition import (
    _recent_filings_from_submissions,
    parse_cutoff,
)
from sec_supply_chain.evidence import accession_undashed, block_id, cik10, document_id


def test_cik10_and_accession():
    assert cik10(1045810) == "0001045810"
    assert cik10("0001045810") == "0001045810"
    assert accession_undashed("0001045810-24-000029") == "000104581024000029"


def test_document_and_block_ids_stable():
    d1 = document_id("0001045810", "0001045810-24-000029", "nvda-20240128.htm")
    d2 = document_id("0001045810", "0001045810-24-000029", "nvda-20240128.htm")
    assert d1 == d2
    assert d1.startswith("D_")
    assert block_id(d1, "P", 42) == f"{d1}:P0042"
    assert block_id(d1, "T", 7) == f"{d1}:T0007"


def test_cutoff_filter():
    cutoff = parse_cutoff("2026-12-07T04:59:59Z")
    assert cutoff == datetime(2026, 12, 7, 4, 59, 59, tzinfo=timezone.utc)
    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "10-K", "10-Q"],
                "accessionNumber": ["A-1", "A-2", "A-3"],
                "primaryDocument": ["a.htm", "b.htm", "c.htm"],
                "acceptanceDateTime": [
                    "2026-12-08 10:00:00",  # after cutoff
                    "2024-03-01 12:00:00",
                    "2024-06-01 12:00:00",
                ],
                "filingDate": ["2026-12-08", "2024-03-01", "2024-06-01"],
                "reportDate": ["2026-01-01", "2024-01-01", "2024-04-01"],
            }
        }
    }
    items = _recent_filings_from_submissions(
        submissions,
        annual_form="10-K",
        filing_start=date(2021, 1, 1),
        cutoff=cutoff,
        limit=5,
    )
    assert [i["accession"] for i in items] == ["A-2"]
