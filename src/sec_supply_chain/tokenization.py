"""Token estimation and calibration helpers."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean


def estimate_tokens(text: str, *, encoding_name: str = "o200k_base") -> int:
    """Estimate tokens using a pinned tiktoken proxy when available."""
    try:
        import tiktoken
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("tiktoken is required for token estimates") from exc
    enc = tiktoken.get_encoding(encoding_name)
    return len(enc.encode(text))


_SEED_PARAGRAPH = (
    "Public SEC disclosures describe semiconductor manufacturing capacity, "
    "inventory commitments, customer concentration, capital expenditure, and "
    "supply-chain dependencies among designers, foundries, equipment makers, "
    "and cloud infrastructure operators. Tables may show multi-period values, "
    "negative numbers, dashes for blanks, footnotes, and unit changes. "
)


def make_calibration_payload(target_tokens: int, *, encoding_name: str = "o200k_base") -> str:
    """Build public synthetic narrative approximating target token count."""
    import tiktoken

    enc = tiktoken.get_encoding(encoding_name)
    seed_ids = enc.encode(_SEED_PARAGRAPH)
    if not seed_ids:
        raise RuntimeError("empty tokenizer seed")
    out: list[int] = []
    while len(out) < target_tokens:
        out.extend(seed_ids)
    return enc.decode(out[:target_tokens])


@dataclass(frozen=True)
class CalibrationSample:
    label: str
    local_estimate: int
    provider_input_tokens: int
    relative_error: float  # (local - provider) / provider
    underestimation: bool


@dataclass(frozen=True)
class CalibrationSummary:
    tokenizer_name: str
    samples: tuple[CalibrationSample, ...]
    max_underestimation: float
    mean_abs_relative_error: float
    recommended_uplift: float
    notes: str


def summarize_calibration(
    samples: list[CalibrationSample],
    *,
    tokenizer_name: str,
    initial_uplift: float,
    minimum_uplift: float,
) -> CalibrationSummary:
    if not samples:
        return CalibrationSummary(
            tokenizer_name=tokenizer_name,
            samples=(),
            max_underestimation=0.0,
            mean_abs_relative_error=0.0,
            recommended_uplift=max(initial_uplift, minimum_uplift),
            notes="No calibration samples; keep initial uplift.",
        )
    under = [max(0.0, -s.relative_error) for s in samples]
    abs_err = [abs(s.relative_error) for s in samples]
    max_under = max(under) if under else 0.0
    # Conservative: keep at least initial uplift until explicitly approved lower.
    recommended = max(initial_uplift, minimum_uplift, max_under + 0.01)
    notes = (
        f"n={len(samples)}; max underestimation={max_under:.4f}; "
        f"mean |rel err|={mean(abs_err):.4f}. "
        "Small samples cannot certify near-limit accuracy."
    )
    return CalibrationSummary(
        tokenizer_name=tokenizer_name,
        samples=tuple(samples),
        max_underestimation=max_under,
        mean_abs_relative_error=mean(abs_err),
        recommended_uplift=recommended,
        notes=notes,
    )
