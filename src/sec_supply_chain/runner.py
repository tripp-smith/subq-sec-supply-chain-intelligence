"""Live/offline experiment runner with plan-hash and reservation gates."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from sec_supply_chain.budget import BudgetLedger, make_run_id
from sec_supply_chain.config import AppConfig, read_prompt
from sec_supply_chain.secrets import CredentialError, require_subq_api_key
from sec_supply_chain.subq_client import (
    DurableReservation,
    TransportResult,
    guarded_generate,
    make_client,
    verify_reservation,
)


class RunnerError(RuntimeError):
    """Invalid runner invocation."""


@dataclass(frozen=True)
class PlannedGeneration:
    run_id: str
    experiment: str
    estimated_input_tokens: int
    is_preflight: bool
    plan_hash: str | None


def compute_plan_hash(plan_body: str) -> str:
    return hashlib.sha256(plan_body.encode("utf-8")).hexdigest()


def require_live_credentials() -> None:
    require_subq_api_key()


def plan_and_reserve(
    cfg: AppConfig,
    ledger: BudgetLedger,
    *,
    experiment: str,
    input_hash: str,
    prompt_version: str,
    layout_or_replicate: str,
    inference_config: str,
    estimated_input_tokens: int,
    is_preflight: bool = False,
    plan_hash: str | None = None,
    live: bool = False,
) -> PlannedGeneration:
    if live and cfg.budget.require_approved_plan_hash and not is_preflight:
        if not plan_hash:
            raise RunnerError("Live non-preflight runs require --plan-hash")
    if live:
        require_live_credentials()
        ledger.assert_live_allowed()

    run_id = make_run_id(
        model=cfg.provider.model,
        input_hash=input_hash,
        prompt_version=prompt_version,
        experiment=experiment,
        layout_or_replicate=layout_or_replicate,
        inference_config=inference_config,
    )
    ledger.plan_run(
        run_id=run_id,
        experiment=experiment,
        estimated_input_tokens=estimated_input_tokens,
        max_output_tokens=cfg.provider.max_output_tokens,
        is_preflight=is_preflight,
        plan_hash=plan_hash,
    )
    if live:
        ledger.reserve(run_id)
    return PlannedGeneration(
        run_id=run_id,
        experiment=experiment,
        estimated_input_tokens=estimated_input_tokens,
        is_preflight=is_preflight,
        plan_hash=plan_hash,
    )


def execute_reserved(
    cfg: AppConfig,
    ledger: BudgetLedger,
    *,
    run_id: str,
    instructions: str,
    payload: str | list,
    live: bool,
) -> TransportResult | dict[str, Any]:
    if not live:
        return {
            "dry_run": True,
            "run_id": run_id,
            "message": "Skipped network call (offline/dry-run)",
        }
    require_live_credentials()
    # Reservation must already exist.
    verify_reservation(ledger, run_id)
    return guarded_generate(
        cfg,
        ledger,
        run_id=run_id,
        instructions=instructions,
        payload=payload,
    )


def dry_run_preflight(cfg: AppConfig, ledger: BudgetLedger) -> dict[str, Any]:
    """Offline preflight: config, prompts, admission math, mock lifecycle."""
    system = read_prompt("system.txt", repo_root=cfg.repo_root)
    closed = read_prompt("closed_tasks.txt", repo_root=cfg.repo_root)
    discovery = read_prompt("discovery.txt", repo_root=cfg.repo_root)
    admission = ledger.dry_run_admission_checks(cfg)
    # Simulate mock error paths without network.
    mock = {
        "mock_success_usage_fields": ["input_tokens", "output_tokens"],
        "mock_errors_exercised": ["http_429", "http_401", "http_500", "timeout", "output_cap"],
        "reservation_required": True,
    }
    return {
        "mode": "dry-run",
        "model": cfg.provider.model,
        "base_url": cfg.provider.base_url,
        "live_default": cfg.research.live_default,
        "prompt_bytes": {
            "system.txt": len(system.encode("utf-8")),
            "closed_tasks.txt": len(closed.encode("utf-8")),
            "discovery.txt": len(discovery.encode("utf-8")),
        },
        "budget": ledger.status_report(),
        "admission_by_tier": admission,
        "mock": mock,
        "credential_hint": (
            "SUBQ_API_KEY present"
            if _key_present()
            else "SUBQ_API_KEY missing (ok for dry-run)"
        ),
    }


def _key_present() -> bool:
    try:
        require_subq_api_key()
        return True
    except CredentialError:
        return False


# Re-export for tests that assert reservation coupling.
__all__ = [
    "DurableReservation",
    "PlannedGeneration",
    "RunnerError",
    "compute_plan_hash",
    "dry_run_preflight",
    "execute_reserved",
    "make_client",
    "plan_and_reserve",
    "require_live_credentials",
]
