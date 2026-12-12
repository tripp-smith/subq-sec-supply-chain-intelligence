"""Load non-secret project configuration from YAML."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RESEARCH_CONFIG = REPO_ROOT / "config" / "research.yaml"
DEFAULT_COMPANIES_CONFIG = REPO_ROOT / "config" / "companies.yaml"
DEFAULT_RETRIEVAL_CONFIG = REPO_ROOT / "config" / "retrieval.yaml"
DEFAULT_LEDGER_PATH = REPO_ROOT / "runs" / "budget.sqlite"
PROMPTS_DIR = REPO_ROOT / "prompts"


class ConfigError(RuntimeError):
    """Invalid or missing configuration."""


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


@dataclass(frozen=True)
class BudgetConfig:
    initial_credit_usd: Decimal
    nominal_plan_usd: Decimal
    hard_ceiling_usd: Decimal
    untouched_reserve_usd: Decimal
    preflight_cap_usd: Decimal
    preflight_generation_limit: int
    input_usd_per_million_floor: Decimal
    output_usd_per_million_floor: Decimal
    assume_cache_discount: bool
    allow_top_up: bool
    require_approved_plan_hash: bool
    halt_on_unknown_charge: bool


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    base_url: str
    model: str
    api_key_env: str
    endpoint: str
    reasoning_effort: str
    max_output_tokens: int
    timeout_seconds: float
    automatic_retries: int
    concurrency: int


@dataclass(frozen=True)
class ContextConfig:
    advertised_limit: int
    provisional_operating_ceiling: int
    stress_test_target: int
    minimum_context_headroom: int
    initial_estimation_uplift: float
    minimum_calibrated_uplift: float
    target_tolerance_fraction: float
    tokenizer_proxy: str
    tiers: tuple[int, ...]


@dataclass(frozen=True)
class ResearchSettings:
    filing_start: str
    acceptance_cutoff_utc: str
    data_policy: str
    live_default: bool
    sec_requests_per_second: float
    company_scope: str


@dataclass(frozen=True)
class AppConfig:
    research: ResearchSettings
    provider: ProviderConfig
    budget: BudgetConfig
    context: ContextConfig
    experiments: dict[str, Any]
    retrieval: dict[str, Any]
    companies: dict[str, Any]
    repo_root: Path
    ledger_path: Path

    @property
    def prompts_dir(self) -> Path:
        return self.repo_root / "prompts"


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"Missing config file: {path}")
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Config root must be a mapping: {path}")
    return data


def load_config(
    research_path: Path | None = None,
    companies_path: Path | None = None,
    retrieval_path: Path | None = None,
    ledger_path: Path | None = None,
    repo_root: Path | None = None,
) -> AppConfig:
    root = repo_root or REPO_ROOT
    research_data = load_yaml(research_path or root / "config" / "research.yaml")
    companies = load_yaml(companies_path or root / "config" / "companies.yaml")
    retrieval = load_yaml(retrieval_path or root / "config" / "retrieval.yaml")

    r = research_data["research"]
    p = research_data["provider"]
    b = research_data["budget"]
    c = research_data["context"]

    return AppConfig(
        research=ResearchSettings(
            filing_start=str(r["filing_start"]),
            acceptance_cutoff_utc=str(r["acceptance_cutoff_utc"]),
            data_policy=str(r["data_policy"]),
            live_default=bool(r["live_default"]),
            sec_requests_per_second=float(r["sec_requests_per_second"]),
            company_scope=str(r["company_scope"]),
        ),
        provider=ProviderConfig(
            name=str(p["name"]),
            base_url=str(p["base_url"]),
            model=str(p["model"]),
            api_key_env=str(p["api_key_env"]),
            endpoint=str(p["endpoint"]),
            reasoning_effort=str(p["reasoning_effort"]),
            max_output_tokens=int(p["max_output_tokens"]),
            timeout_seconds=float(p["timeout_seconds"]),
            automatic_retries=int(p["automatic_retries"]),
            concurrency=int(p["concurrency"]),
        ),
        budget=BudgetConfig(
            initial_credit_usd=_dec(b["initial_credit_usd"]),
            nominal_plan_usd=_dec(b["nominal_plan_usd"]),
            hard_ceiling_usd=_dec(b["hard_ceiling_usd"]),
            untouched_reserve_usd=_dec(b["untouched_reserve_usd"]),
            preflight_cap_usd=_dec(b["preflight_cap_usd"]),
            preflight_generation_limit=int(b["preflight_generation_limit"]),
            input_usd_per_million_floor=_dec(b["input_usd_per_million_floor"]),
            output_usd_per_million_floor=_dec(b["output_usd_per_million_floor"]),
            assume_cache_discount=bool(b["assume_cache_discount"]),
            allow_top_up=bool(b["allow_top_up"]),
            require_approved_plan_hash=bool(b["require_approved_plan_hash"]),
            halt_on_unknown_charge=bool(b["halt_on_unknown_charge"]),
        ),
        context=ContextConfig(
            advertised_limit=int(c["advertised_limit"]),
            provisional_operating_ceiling=int(c["provisional_operating_ceiling"]),
            stress_test_target=int(c["stress_test_target"]),
            minimum_context_headroom=int(c["minimum_context_headroom"]),
            initial_estimation_uplift=float(c["initial_estimation_uplift"]),
            minimum_calibrated_uplift=float(c["minimum_calibrated_uplift"]),
            target_tolerance_fraction=float(c["target_tolerance_fraction"]),
            tokenizer_proxy=str(c["tokenizer_proxy"]),
            tiers=tuple(int(t) for t in c["tiers"]),
        ),
        experiments=dict(research_data.get("experiments") or {}),
        retrieval=retrieval,
        companies=companies,
        repo_root=root,
        ledger_path=ledger_path or root / "runs" / "budget.sqlite",
    )


def read_prompt(name: str, *, repo_root: Path | None = None) -> str:
    path = (repo_root or REPO_ROOT) / "prompts" / name
    if not path.is_file():
        raise ConfigError(f"Missing prompt file: {path}")
    return path.read_text(encoding="utf-8")
