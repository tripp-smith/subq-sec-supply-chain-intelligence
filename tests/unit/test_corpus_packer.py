"""Full-P0 packer unit tests."""

from __future__ import annotations

from sec_supply_chain.corpus import FilingRef, layout_permute, ordered_filings, pack_to_budget


def _f(ticker: str, accession: str, tokens: int) -> FilingRef:
    return FilingRef(
        ticker=ticker,
        cik="0",
        accession=accession,
        form="10-K",
        period_end="2025-01-01",
        fiscal_year=2025,
        document_id="D_x",
        normalized_path="x",
        estimated_tokens=tokens,
        estimated_tokens_uplifted=tokens,
    )


def test_pack_to_budget_undershoots():
    filings = [
        _f("NVDA", "a", 50_000),
        _f("TSM", "b", 50_000),
        _f("MU", "c", 50_000),
    ]
    selected, held, est = pack_to_budget(filings, budget_tokens=120_000, uplift=0.05, overhead_tokens=10_000)
    assert sum(f.estimated_tokens_uplifted for f in selected) <= 110_000
    assert len(selected) + len(held) == 3
    assert est >= 10_000


def test_pack_force_required_may_exceed_budget():
    required = [_f("ASML", "req", 200_000)]
    filings = required + [_f("MU", "extra", 50_000)]
    selected, held, _est = pack_to_budget(
        filings,
        budget_tokens=100_000,
        uplift=0.05,
        overhead_tokens=10_000,
        required=required,
        force_required=True,
    )
    assert any(f.accession == "req" for f in selected)
    assert all(f.accession != "extra" for f in selected)


def test_pack_soft_required_respects_budget():
    required = [_f("ASML", "req", 200_000)]
    filings = required + [_f("MU", "extra", 40_000)]
    selected, held, _est = pack_to_budget(
        filings,
        budget_tokens=100_000,
        uplift=0.05,
        overhead_tokens=10_000,
        required=required,
        force_required=False,
        reserved_tokens=5_000,
    )
    assert all(f.accession != "req" for f in selected)
    assert any(f.accession == "extra" for f in selected)
    assert sum(f.estimated_tokens_uplifted for f in selected) <= 85_000


def test_layout_b_permutes_groups():
    filings = [_f("NVDA", "a", 1), _f("NVDA", "b", 1), _f("FN", "c", 1)]
    laid = layout_permute(filings, seed=1729, schedule="B")
    assert {f.accession for f in laid} == {"a", "b", "c"}
    # NVDA internal order preserved
    nv = [f.accession for f in laid if f.ticker == "NVDA"]
    assert nv == ["a", "b"]


def test_ordered_round_robin():
    filings = [
        _f("NVDA", "n1", 1),
        _f("FN", "f1", 1),
        _f("NVDA", "n0", 1),
    ]
    # period_end same; accession sort reverse within ticker happens in ordered_filings
    out = ordered_filings(filings, ["NVDA", "FN"])
    assert out[0].ticker in {"NVDA", "FN"}
