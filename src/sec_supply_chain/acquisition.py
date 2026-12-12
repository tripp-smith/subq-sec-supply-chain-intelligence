"""SEC EDGAR acquisition for P0 annual primary documents."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from sec_supply_chain.config import AppConfig
from sec_supply_chain.evidence import accession_undashed, cik10
from sec_supply_chain.sec_http import SecClient, SecHttpError

TICKER_INDEX_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
ARCHIVE_URL = (
    "https://www.sec.gov/Archives/edgar/data/{cik_int}/{acc_nodash}/{primary_document}"
)
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"

ANNUAL_FORMS = {"10-K", "20-F"}


@dataclass
class IssuerResolution:
    ticker: str
    cik: str
    cik_int: int
    name: str
    exchange: str | None
    annual_form: str
    resolved_at_utc: str


@dataclass
class ManifestRecord:
    issuer_cik: str
    issuer_name: str
    ticker_at_resolution: str
    accession: str
    form: str
    primary_document: str
    document_type: str
    source_url: str
    accepted_at_utc: str | None
    filed_date: str | None
    period_end: str | None
    fiscal_year: int | None
    fiscal_quarter: int | None
    amends_accession: str | None
    retrieved_at_utc: str
    raw_sha256: str | None
    normalized_sha256: str | None
    raw_bytes: int | None
    normalized_bytes: int | None
    estimated_tokens: int | None
    normalizer_version: str | None
    status: str
    skip_reason: str | None = None
    raw_path: str | None = None


def parse_cutoff(iso: str) -> datetime:
    # Accept Z suffix.
    text = iso.replace("Z", "+00:00")
    return datetime.fromisoformat(text)


def parse_sec_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(value, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def resolve_tickers(
    client: SecClient,
    companies: list[dict[str, Any]],
) -> list[IssuerResolution]:
    index = client.get_json(TICKER_INDEX_URL, use_cache=True)
    # Format: {"fields":[...], "data":[[cik, name, ticker, exchange], ...]}
    fields = index.get("fields") or []
    rows = index.get("data") or []
    field_map = {name: i for i, name in enumerate(fields)}
    by_ticker: dict[str, dict[str, Any]] = {}
    for row in rows:
        ticker = str(row[field_map["ticker"]]).upper()
        by_ticker[ticker] = {
            "cik": row[field_map["cik"]],
            "name": row[field_map["name"]],
            "ticker": ticker,
            "exchange": row[field_map["exchange"]] if "exchange" in field_map else None,
        }

    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    resolved: list[IssuerResolution] = []
    missing: list[str] = []
    for company in companies:
        ticker = str(company["ticker"]).upper()
        hit = by_ticker.get(ticker)
        if not hit:
            missing.append(ticker)
            continue
        cik = cik10(hit["cik"])
        resolved.append(
            IssuerResolution(
                ticker=ticker,
                cik=cik,
                cik_int=int(cik),
                name=str(hit["name"]),
                exchange=hit.get("exchange"),
                annual_form=str(company.get("annual_form") or "10-K"),
                resolved_at_utc=now,
            )
        )
    if missing:
        raise SecHttpError(f"Tickers not found in SEC index: {', '.join(missing)}")
    return resolved


def _recent_filings_from_submissions(
    submissions: dict[str, Any],
    *,
    annual_form: str,
    filing_start: date,
    cutoff: datetime,
    limit: int,
) -> list[dict[str, Any]]:
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form") or []
    accessions = recent.get("accessionNumber") or []
    primary = recent.get("primaryDocument") or []
    accepted = recent.get("acceptanceDateTime") or []
    filed = recent.get("filingDate") or []
    report_date = recent.get("reportDate") or []
    items = []
    for i, form in enumerate(forms):
        if form != annual_form and form not in ANNUAL_FORMS:
            continue
        # Prefer the configured annual form; still accept matching annual class.
        if annual_form and form != annual_form:
            # Allow 10-K vs 20-F mismatch only if company form matches exactly.
            continue
        acc = accessions[i]
        acc_dt = parse_sec_datetime(accepted[i] if i < len(accepted) else None)
        filed_d = filed[i] if i < len(filed) else None
        if acc_dt and acc_dt > cutoff:
            continue
        if filed_d:
            try:
                fd = date.fromisoformat(filed_d)
                if fd < filing_start:
                    continue
            except ValueError:
                pass
        items.append(
            {
                "form": form,
                "accession": acc,
                "primary_document": primary[i] if i < len(primary) else None,
                "accepted_at_utc": acc_dt.isoformat() if acc_dt else None,
                "filed_date": filed_d,
                "period_end": report_date[i] if i < len(report_date) else None,
            }
        )
    # Recent list is usually newest-first; keep order and take limit.
    return items[:limit]


def acquire_p0_annuals(
    cfg: AppConfig,
    *,
    annual_limit: int = 5,
    download_companyfacts: bool = False,
) -> dict[str, Any]:
    raw_root = cfg.repo_root / "data" / "raw"
    manifest_dir = cfg.repo_root / "data" / "manifests"
    validation_dir = cfg.repo_root / "data" / "validation"
    cache_dir = cfg.repo_root / "data" / "raw" / "_http_cache"
    for path in (raw_root, manifest_dir, validation_dir, cache_dir):
        path.mkdir(parents=True, exist_ok=True)

    filing_start = date.fromisoformat(cfg.research.filing_start)
    cutoff = parse_cutoff(cfg.research.acceptance_cutoff_utc)
    companies = list(cfg.companies.get("p0") or [])

    records: list[ManifestRecord] = []
    resolutions: list[IssuerResolution] = []
    errors: list[str] = []

    with SecClient(
        cache_dir=cache_dir,
        requests_per_second=cfg.research.sec_requests_per_second,
    ) as client:
        resolutions = resolve_tickers(client, companies)
        (validation_dir / "issuer_resolution.json").write_text(
            json.dumps([asdict(r) for r in resolutions], indent=2) + "\n",
            encoding="utf-8",
        )

        for issuer in resolutions:
            sub_url = SUBMISSIONS_URL.format(cik10=issuer.cik)
            try:
                submissions = client.get_json(sub_url, use_cache=True)
            except SecHttpError as exc:
                errors.append(str(exc))
                records.append(
                    ManifestRecord(
                        issuer_cik=issuer.cik,
                        issuer_name=issuer.name,
                        ticker_at_resolution=issuer.ticker,
                        accession="",
                        form=issuer.annual_form,
                        primary_document="",
                        document_type="primary",
                        source_url=sub_url,
                        accepted_at_utc=None,
                        filed_date=None,
                        period_end=None,
                        fiscal_year=None,
                        fiscal_quarter=None,
                        amends_accession=None,
                        retrieved_at_utc=datetime.now(timezone.utc)
                        .replace(microsecond=0)
                        .isoformat(),
                        raw_sha256=None,
                        normalized_sha256=None,
                        raw_bytes=None,
                        normalized_bytes=None,
                        estimated_tokens=None,
                        normalizer_version=None,
                        status="skipped",
                        skip_reason=f"submissions_fetch_failed:{exc}",
                    )
                )
                continue

            filings = _recent_filings_from_submissions(
                submissions,
                annual_form=issuer.annual_form,
                filing_start=filing_start,
                cutoff=cutoff,
                limit=annual_limit,
            )
            if not filings:
                records.append(
                    ManifestRecord(
                        issuer_cik=issuer.cik,
                        issuer_name=issuer.name,
                        ticker_at_resolution=issuer.ticker,
                        accession="",
                        form=issuer.annual_form,
                        primary_document="",
                        document_type="primary",
                        source_url=sub_url,
                        accepted_at_utc=None,
                        filed_date=None,
                        period_end=None,
                        fiscal_year=None,
                        fiscal_quarter=None,
                        amends_accession=None,
                        retrieved_at_utc=datetime.now(timezone.utc)
                        .replace(microsecond=0)
                        .isoformat(),
                        raw_sha256=None,
                        normalized_sha256=None,
                        raw_bytes=None,
                        normalized_bytes=None,
                        estimated_tokens=None,
                        normalizer_version=None,
                        status="skipped",
                        skip_reason="no_annual_filings_in_window",
                    )
                )
                continue

            for filing in filings:
                primary = filing["primary_document"]
                accession = filing["accession"]
                if not primary:
                    records.append(
                        _skip_record(
                            issuer,
                            filing,
                            reason="missing_primary_document",
                            source_url=sub_url,
                        )
                    )
                    continue
                url = ARCHIVE_URL.format(
                    cik_int=issuer.cik_int,
                    acc_nodash=accession_undashed(accession),
                    primary_document=primary,
                )
                dest_dir = raw_root / issuer.cik / accession_undashed(accession)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / primary
                try:
                    fetched = client.get_bytes(url, use_cache=True)
                except SecHttpError as exc:
                    records.append(
                        _skip_record(
                            issuer,
                            filing,
                            reason=f"download_failed:{exc}",
                            source_url=url,
                        )
                    )
                    errors.append(str(exc))
                    continue

                # Do not store tiny/error bodies as filings.
                if len(fetched.content) < 200:
                    records.append(
                        _skip_record(
                            issuer,
                            filing,
                            reason="content_too_small",
                            source_url=url,
                        )
                    )
                    continue

                if not dest.exists() or hashlib_file(dest) != fetched.sha256:
                    dest.write_bytes(fetched.content)

                fy = None
                if filing.get("period_end"):
                    try:
                        fy = date.fromisoformat(filing["period_end"]).year
                    except ValueError:
                        fy = None

                records.append(
                    ManifestRecord(
                        issuer_cik=issuer.cik,
                        issuer_name=issuer.name,
                        ticker_at_resolution=issuer.ticker,
                        accession=accession,
                        form=filing["form"],
                        primary_document=primary,
                        document_type="primary",
                        source_url=url,
                        accepted_at_utc=filing.get("accepted_at_utc"),
                        filed_date=filing.get("filed_date"),
                        period_end=filing.get("period_end"),
                        fiscal_year=fy,
                        fiscal_quarter=None,
                        amends_accession=None,
                        retrieved_at_utc=fetched.retrieved_at_utc,
                        raw_sha256=fetched.sha256,
                        normalized_sha256=None,
                        raw_bytes=len(fetched.content),
                        normalized_bytes=None,
                        estimated_tokens=None,
                        normalizer_version=None,
                        status="acquired",
                        raw_path=str(dest.relative_to(cfg.repo_root)),
                    )
                )

            if download_companyfacts:
                facts_url = COMPANYFACTS_URL.format(cik10=issuer.cik)
                try:
                    facts = client.get_bytes(facts_url, use_cache=True)
                    facts_path = validation_dir / f"companyfacts_{issuer.cik}.json"
                    facts_path.write_bytes(facts.content)
                except SecHttpError as exc:
                    errors.append(f"companyfacts {issuer.ticker}: {exc}")

    release_id = datetime.now(timezone.utc).strftime("corpus_%Y%m%dT%H%M%SZ")
    manifest_path = manifest_dir / f"{release_id}_raw_manifest.yaml"
    payload = {
        "release_id": release_id,
        "created_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "scope": "p0",
        "annual_limit": annual_limit,
        "filing_start": cfg.research.filing_start,
        "acceptance_cutoff_utc": cfg.research.acceptance_cutoff_utc,
        "issuers": [asdict(r) for r in resolutions],
        "records": [asdict(r) for r in records],
        "errors": errors,
    }
    manifest_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    # Also write a stable pointer for normalize/inventory.
    latest = manifest_dir / "latest_raw_manifest.yaml"
    latest.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    acquired = sum(1 for r in records if r.status == "acquired")
    skipped = sum(1 for r in records if r.status == "skipped")
    return {
        "release_id": release_id,
        "manifest_path": str(manifest_path),
        "issuers": len(resolutions),
        "acquired": acquired,
        "skipped": skipped,
        "errors": errors,
    }


def _skip_record(
    issuer: IssuerResolution,
    filing: dict[str, Any],
    *,
    reason: str,
    source_url: str,
) -> ManifestRecord:
    return ManifestRecord(
        issuer_cik=issuer.cik,
        issuer_name=issuer.name,
        ticker_at_resolution=issuer.ticker,
        accession=str(filing.get("accession") or ""),
        form=str(filing.get("form") or issuer.annual_form),
        primary_document=str(filing.get("primary_document") or ""),
        document_type="primary",
        source_url=source_url,
        accepted_at_utc=filing.get("accepted_at_utc"),
        filed_date=filing.get("filed_date"),
        period_end=filing.get("period_end"),
        fiscal_year=None,
        fiscal_quarter=None,
        amends_accession=None,
        retrieved_at_utc=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        raw_sha256=None,
        normalized_sha256=None,
        raw_bytes=None,
        normalized_bytes=None,
        estimated_tokens=None,
        normalizer_version=None,
        status="skipped",
        skip_reason=reason,
    )


def hashlib_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
