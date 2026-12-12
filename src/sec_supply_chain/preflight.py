"""Live and dry-run preflight: model access, smoke, token calibration, report."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from openai import OpenAI

from sec_supply_chain.budget import BudgetLedger, make_run_id
from sec_supply_chain.config import AppConfig, read_prompt
from sec_supply_chain.secrets import redact_secrets, require_subq_api_key
from sec_supply_chain.subq_client import (
    TransportResult,
    make_client,
    transport,
    verify_reservation,
)
from sec_supply_chain.tokenization import (
    CalibrationSample,
    estimate_tokens,
    make_calibration_payload,
    summarize_calibration,
)

PREFLIGHT_OUTPUT_CAP = 512
SMOKE_INSTRUCTIONS = (
    "Answer with a single JSON object only, no markdown. "
    'Schema: {"answer": string, "confidence": number}.'
)
SMOKE_PAYLOAD = (
    "Known-answer smoke test. Question: What is 2 + 2? "
    'Respond exactly as JSON {"answer":"4","confidence":1.0}.'
)


class PreflightError(RuntimeError):
    """Preflight policy or access failure."""


@dataclass(frozen=True)
class OperatorConfirmation:
    balance_usd: Decimal
    autotopup: str  # disabled | enabled | unknown
    rate_basis: str  # paid_floors | account_confirmed | unknown
    notes: str
    confirmed_at_utc: str

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "balance_usd": str(self.balance_usd),
            "autotopup": self.autotopup,
            "rate_basis": self.rate_basis,
            "notes": self.notes,
            "confirmed_at_utc": self.confirmed_at_utc,
            "source": "operator_cli_flags",
        }


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def list_model_ids(client: OpenAI) -> list[str]:
    page = client.models.list()
    data = getattr(page, "data", None) or []
    ids: list[str] = []
    for item in data:
        mid = getattr(item, "id", None) or (item.get("id") if isinstance(item, dict) else None)
        if mid:
            ids.append(str(mid))
    return ids


def confirm_pinned_model(client: OpenAI, pinned: str) -> list[str]:
    ids = list_model_ids(client)
    if pinned not in ids:
        raise PreflightError(
            f"Pinned model {pinned!r} is not available on this account. "
            f"Accessible models: {ids[:20]}{'…' if len(ids) > 20 else ''}. "
            "Aborting rather than substituting another model."
        )
    return ids


def _run_generation(
    cfg: AppConfig,
    ledger: BudgetLedger,
    client: OpenAI,
    *,
    session: str,
    label: str,
    instructions: str,
    payload: str,
    estimated_input_tokens: int,
    max_output_tokens: int = PREFLIGHT_OUTPUT_CAP,
) -> tuple[str, TransportResult]:
    run_id = make_run_id(
        model=cfg.provider.model,
        input_hash=label,
        prompt_version="preflight_v1",
        experiment="preflight",
        layout_or_replicate=f"{session}:{label}",
        inference_config=f"effort={cfg.provider.reasoning_effort};cap={max_output_tokens}",
    )
    ledger.plan_run(
        run_id=run_id,
        experiment="preflight",
        estimated_input_tokens=estimated_input_tokens,
        max_output_tokens=max_output_tokens,
        is_preflight=True,
        meta={"label": label, "session": session},
    )
    ledger.reserve(run_id)
    reservation = verify_reservation(ledger, run_id)
    result = transport(
        client,
        provider=cfg.provider,
        instructions=instructions,
        payload=payload,
        ledger=ledger,
        reservation=reservation,
        output_cap=max_output_tokens,
    )
    if result.error in {"timeout", "connection", "missing_usage"} or (
        result.error and result.error.startswith("http_5")
    ):
        raise PreflightError(
            f"Preflight generation {label!r} ended with {result.error}; "
            "reservation retained as unknown_charge / halt further live calls"
        )
    if result.error in {"http_401", "http_403"}:
        raise PreflightError(f"Access denied during {label}: {result.error}")
    if result.error == "http_429":
        raise PreflightError("Rate limited during preflight; not auto-retrying")
    if result.input_tokens is None or result.output_tokens is None:
        raise PreflightError(f"Missing usage fields for {label}")
    return run_id, result


def run_live_preflight(
    cfg: AppConfig,
    ledger: BudgetLedger,
    *,
    operator: OperatorConfirmation,
    calibration_targets: list[int] | None = None,
    write_report: bool = True,
) -> dict[str, Any]:
    """Execute §7.3 live preflight within the $0.10 / 5-generation envelope."""
    require_subq_api_key()
    ledger.assert_live_allowed()

    session = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    client = make_client(cfg.provider)
    model_ids = confirm_pinned_model(client, cfg.provider.model)

    targets = calibration_targets or [8_000, 32_000, 64_000, 128_000]
    # Reserve one slot for smoke; at most 4 calibrations → ≤5 generations.
    max_cal = min(4, cfg.budget.preflight_generation_limit - 1)
    targets = targets[:max_cal]

    tokenizer = cfg.context.tokenizer_proxy
    system = read_prompt("system.txt", repo_root=cfg.repo_root)

    generations: list[dict[str, Any]] = []
    samples: list[CalibrationSample] = []

    # Smoke
    smoke_est = estimate_tokens(SMOKE_INSTRUCTIONS + "\n" + SMOKE_PAYLOAD, encoding_name=tokenizer)
    smoke_id, smoke = _run_generation(
        cfg,
        ledger,
        client,
        session=session,
        label="smoke",
        instructions=SMOKE_INSTRUCTIONS,
        payload=SMOKE_PAYLOAD,
        estimated_input_tokens=max(smoke_est + 64, 256),
    )
    generations.append(
        {
            "label": "smoke",
            "run_id": smoke_id,
            "local_estimate": smoke_est,
            "input_tokens": smoke.input_tokens,
            "output_tokens": smoke.output_tokens,
            "reasoning_tokens": smoke.reasoning_tokens,
            "response_id": smoke.response_id,
            "incomplete": smoke.incomplete,
            "error": smoke.error,
            "output_preview": (smoke.output_text or "")[:200],
        }
    )

    # Calibration
    for target in targets:
        body = make_calibration_payload(target, encoding_name=tokenizer)
        instructions = (
            "You are calibrating token accounting. "
            "Reply with JSON only: "
            '{"ok": true, "approx_chars": <int>}.'
        )
        # Count full serialized prompt roughly as instructions + body.
        local = estimate_tokens(instructions + "\n" + body, encoding_name=tokenizer)
        # Uplift for reservation
        estimated_upper = int(local * (1 + cfg.context.initial_estimation_uplift)) + 256
        run_id, result = _run_generation(
            cfg,
            ledger,
            client,
            session=session,
            label=f"cal_{target}",
            instructions=instructions,
            payload=body,
            estimated_input_tokens=estimated_upper,
        )
        provider_in = int(result.input_tokens or 0)
        rel = (local - provider_in) / provider_in if provider_in else 0.0
        sample = CalibrationSample(
            label=f"cal_{target}",
            local_estimate=local,
            provider_input_tokens=provider_in,
            relative_error=rel,
            underestimation=local < provider_in,
        )
        samples.append(sample)
        generations.append(
            {
                "label": sample.label,
                "run_id": run_id,
                "local_estimate": local,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "reasoning_tokens": result.reasoning_tokens,
                "response_id": result.response_id,
                "incomplete": result.incomplete,
                "error": result.error,
                "relative_error": rel,
            }
        )

    summary = summarize_calibration(
        samples,
        tokenizer_name=tokenizer,
        initial_uplift=cfg.context.initial_estimation_uplift,
        minimum_uplift=cfg.context.minimum_calibrated_uplift,
    )
    budget = ledger.status_report()
    report: dict[str, Any] = {
        "mode": "live",
        "session": session,
        "recorded_at_utc": utc_now(),
        "provider": {
            "base_url": cfg.provider.base_url,
            "pinned_model": cfg.provider.model,
            "model_accessible": True,
            "models_sample": model_ids[:30],
            "reasoning_effort": cfg.provider.reasoning_effort,
            "preflight_output_cap": PREFLIGHT_OUTPUT_CAP,
        },
        "operator_confirmation": operator.to_public_dict(),
        "pricing_assumptions": {
            "input_usd_per_million_floor": str(cfg.budget.input_usd_per_million_floor),
            "output_usd_per_million_floor": str(cfg.budget.output_usd_per_million_floor),
            "assume_cache_discount": cfg.budget.assume_cache_discount,
            "note": (
                "Shadow ledger uses paid-rate floors even if preview billing is free. "
                "Do not infer account billing from public docs alone."
            ),
        },
        "limits": {
            "preflight_cap_usd": str(cfg.budget.preflight_cap_usd),
            "preflight_generation_limit": cfg.budget.preflight_generation_limit,
            "hard_ceiling_usd": str(cfg.budget.hard_ceiling_usd),
            "untouched_reserve_usd": str(cfg.budget.untouched_reserve_usd),
            "advertised_context": cfg.context.advertised_limit,
            "note": "Small successful requests do not establish T5 admission.",
        },
        "generations": generations,
        "calibration": {
            "tokenizer": summary.tokenizer_name,
            "recommended_uplift": summary.recommended_uplift,
            "max_underestimation": summary.max_underestimation,
            "mean_abs_relative_error": summary.mean_abs_relative_error,
            "notes": summary.notes,
            "samples": [asdict(s) for s in summary.samples],
        },
        "budget": budget,
        "system_prompt_bytes": len(system.encode("utf-8")),
    }

    telemetry_dir = cfg.repo_root / "runs" / "telemetry"
    telemetry_dir.mkdir(parents=True, exist_ok=True)
    telemetry_path = telemetry_dir / f"preflight_{session}.json"
    telemetry_path.write_text(
        redact_secrets(json.dumps(report, indent=2, sort_keys=True)) + "\n",
        encoding="utf-8",
    )
    report["telemetry_path"] = str(telemetry_path)

    if write_report:
        md_path = write_preflight_report(cfg.repo_root / "reports" / "preflight.md", report)
        report["report_path"] = str(md_path)

    preflight_spend = Decimal(str(budget["preflight_shadow_usd"]))
    if preflight_spend > cfg.budget.preflight_cap_usd:
        raise PreflightError(
            f"Preflight shadow spend {preflight_spend} exceeded cap "
            f"{cfg.budget.preflight_cap_usd}"
        )
    return report


def write_preflight_report(path: Path, report: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    op = report["operator_confirmation"]
    cal = report["calibration"]
    lines = [
        "# Preflight report",
        "",
        f"- Recorded at (UTC): `{report['recorded_at_utc']}`",
        f"- Session: `{report['session']}`",
        f"- Mode: `{report['mode']}`",
        "",
        "## Model access",
        "",
        f"- Base URL: `{report['provider']['base_url']}`",
        f"- Pinned model: `{report['provider']['pinned_model']}`",
        f"- Accessible: **{report['provider']['model_accessible']}**",
        f"- Reasoning effort: `{report['provider']['reasoning_effort']}`",
        f"- Preflight output cap: `{report['provider']['preflight_output_cap']}`",
        "",
        "## Operator confirmation (non-secret)",
        "",
        f"- Stated balance USD: `{op['balance_usd']}`",
        f"- Autotopup: `{op['autotopup']}`",
        f"- Rate basis: `{op['rate_basis']}`",
        f"- Confirmed at: `{op['confirmed_at_utc']}`",
        f"- Notes: {op.get('notes') or '_none_'}",
        "",
        "## Pricing assumptions",
        "",
        f"- Input floor USD/MTok: `{report['pricing_assumptions']['input_usd_per_million_floor']}`",
        f"- Output floor USD/MTok: `{report['pricing_assumptions']['output_usd_per_million_floor']}`",
        f"- Assume cache discount: `{report['pricing_assumptions']['assume_cache_discount']}`",
        f"- {report['pricing_assumptions']['note']}",
        "",
        "## Limits",
        "",
        f"- Preflight cap USD: `{report['limits']['preflight_cap_usd']}`",
        f"- Preflight generation limit: `{report['limits']['preflight_generation_limit']}`",
        f"- Hard ceiling USD: `{report['limits']['hard_ceiling_usd']}`",
        f"- Untouched reserve USD: `{report['limits']['untouched_reserve_usd']}`",
        f"- {report['limits']['note']}",
        "",
        "## Generations",
        "",
        "| Label | Run ID | Local est. | Provider in | Provider out | Error |",
        "|---|---|---:|---:|---:|---|",
    ]
    for g in report["generations"]:
        lines.append(
            f"| {g['label']} | `{g['run_id']}` | {g.get('local_estimate')} | "
            f"{g.get('input_tokens')} | {g.get('output_tokens')} | {g.get('error') or ''} |"
        )
    lines.extend(
        [
            "",
            "## Token calibration",
            "",
            f"- Tokenizer proxy: `{cal['tokenizer']}`",
            f"- Recommended uplift: `{cal['recommended_uplift']}`",
            f"- Max underestimation: `{cal['max_underestimation']}`",
            f"- Mean abs relative error: `{cal['mean_abs_relative_error']}`",
            f"- Notes: {cal['notes']}",
            "",
            "## Budget snapshot",
            "",
            "```json",
            json.dumps(report["budget"], indent=2, sort_keys=True),
            "```",
            "",
            "## Secrets",
            "",
            "This report contains no API keys. Credentials remain in process environment only.",
            "",
        ]
    )
    text = redact_secrets("\n".join(lines))
    path.write_text(text, encoding="utf-8")
    return path
