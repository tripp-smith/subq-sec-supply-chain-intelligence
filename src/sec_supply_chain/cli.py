"""Command-line interface. Default is offline; --live required for SubQ generation."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sec_supply_chain import __version__
from sec_supply_chain.budget import BudgetError, UnknownChargeHalt, ledger_from_config
from sec_supply_chain.config import ConfigError, load_config
from sec_supply_chain.preflight import (
    OperatorConfirmation,
    PreflightError,
    run_live_preflight,
    utc_now,
)
from sec_supply_chain.runner import RunnerError, dry_run_preflight
from sec_supply_chain.secrets import CredentialError, redact_secrets


def _print(data: object) -> None:
    text = data if isinstance(data, str) else json.dumps(data, indent=2, sort_keys=True)
    sys.stdout.write(redact_secrets(text) + "\n")


def cmd_preflight(args: argparse.Namespace) -> int:
    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    ledger = ledger_from_config(cfg)
    if args.live:
        from sec_supply_chain.secrets import credential_presence

        if not credential_presence().subq_api_key_present:
            raise CredentialError(
                "SUBQ_API_KEY is not available in this process. "
                "Export it in your shell and relaunch; "
                "example: zsh -ic 'uv run python -m sec_supply_chain preflight --live "
                "--confirm-balance-usd 5.00 --confirm-autotopup disabled'"
            )
        if not args.confirm_balance_usd:
            raise CredentialError(
                "Live preflight requires operator confirmation flags, e.g. "
                "--confirm-balance-usd 5.00 --confirm-autotopup disabled "
                "--confirm-rate-basis paid_floors"
            )
        try:
            balance = Decimal(str(args.confirm_balance_usd))
        except InvalidOperation as exc:
            raise CredentialError("Invalid --confirm-balance-usd") from exc
        operator = OperatorConfirmation(
            balance_usd=balance,
            autotopup=args.confirm_autotopup,
            rate_basis=args.confirm_rate_basis,
            notes=args.confirm_notes or "",
            confirmed_at_utc=utc_now(),
        )
        try:
            report = run_live_preflight(cfg, ledger, operator=operator)
        except UnknownChargeHalt as exc:
            _print({"error": str(exc)})
            return 2
        _print(
            {
                "mode": "live",
                "status": "ok",
                "session": report.get("session"),
                "report_path": report.get("report_path"),
                "telemetry_path": report.get("telemetry_path"),
                "calibration": report.get("calibration"),
                "budget": report.get("budget"),
                "generation_count": len(report.get("generations") or []),
            }
        )
        return 0
    report = dry_run_preflight(cfg, ledger)
    _print(report)
    return 0


def cmd_budget_status(args: argparse.Namespace) -> int:
    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    ledger = ledger_from_config(cfg)
    _print(ledger.status_report())
    return 0


def cmd_version(_: argparse.Namespace) -> int:
    _print({"version": __version__})
    return 0


def cmd_acquire(args: argparse.Namespace) -> int:
    from sec_supply_chain.acquisition import acquire_p0_annuals
    from sec_supply_chain.sec_http import SecHttpError

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if args.scope != "p0":
        raise ConfigError("Only --scope p0 is implemented in plan 03")
    try:
        result = acquire_p0_annuals(
            cfg,
            annual_limit=5 if args.annual_first else 5,
            download_companyfacts=bool(args.companyfacts),
        )
    except SecHttpError as exc:
        raise ConfigError(str(exc)) from exc
    _print({"status": "ok", **result})
    return 0


def cmd_normalize(args: argparse.Namespace) -> int:
    from sec_supply_chain.normalization import normalize_from_manifest

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    manifest = Path(args.manifest) if getattr(args, "manifest", None) else None
    result = normalize_from_manifest(cfg, manifest)
    _print({"status": "ok", **result})
    return 0


def cmd_inventory(args: argparse.Namespace) -> int:
    from sec_supply_chain.inventory import build_inventory, write_corpus_inventory_report

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    inv = build_inventory(cfg)
    path = write_corpus_inventory_report(cfg, inv)
    _print(
        {
            "status": "ok",
            "report_path": str(path),
            "filings_normalized": inv["filings_normalized"],
            "total_estimated_tokens": inv["total_estimated_tokens"],
            "total_estimated_tokens_uplifted": inv["total_estimated_tokens_uplifted"],
            "tokenizer_proxy": inv["tokenizer_proxy"],
            "estimation_uplift": inv["estimation_uplift"],
        }
    )
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    from sec_supply_chain.benchmark import BenchmarkError, validate_benchmark

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if (args.subcommand or "validate") != "validate":
        raise ConfigError("Only 'benchmark validate' is implemented")
    try:
        result = validate_benchmark(cfg)
    except BenchmarkError as exc:
        raise ConfigError(str(exc)) from exc
    _print({"status": "ok", **result})
    return 0


def cmd_corpus(args: argparse.Namespace) -> int:
    from sec_supply_chain.benchmark import required_accessions
    from sec_supply_chain.corpus import build_all_corpora

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if args.family not in {"all", "dilution", "expansion", "discovery"}:
        raise ConfigError("Unsupported --family")
    req = required_accessions(cfg)
    index = build_all_corpora(cfg, required_accessions=req)
    _print({"status": "ok", "family": args.family, **index})
    return 0


def cmd_retrieval(args: argparse.Namespace) -> int:
    from sec_supply_chain.retrieval import build_default_indexes

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if (args.subcommand or "index") != "index":
        raise ConfigError("Only 'retrieval index' is implemented")
    result = build_default_indexes(cfg)
    _print({"status": "ok", **result})
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    from sec_supply_chain.plan import write_pilot_plan

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if not args.pilot:
        raise ConfigError("Only --pilot is implemented")
    plan = write_pilot_plan(cfg)
    _print(
        {
            "status": "ok",
            "plan_hash": plan["plan_hash"],
            "path": plan.get("path"),
            "total_shadow_usd_including_preflight": plan["total_shadow_usd_including_preflight"],
            "free_until_utc": plan["free_until_utc"],
            "operator_approval_required": True,
        }
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    from sec_supply_chain.experiment_exec import OperatorLiveConfirm, execute_phase5

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    ledger = ledger_from_config(cfg)
    if not args.plan_hash:
        raise ConfigError("--plan-hash is required")
    stages = [s.strip() for s in (args.stages or "").split(",") if s.strip()] or None
    confirm = None
    if args.live:
        if not args.confirm_approve_plan:
            raise ConfigError("Live run requires --confirm-approve-plan")
        if args.confirm_free_window != "accepted":
            raise ConfigError("Live run requires --confirm-free-window accepted")
        confirm = OperatorLiveConfirm(
            free_window_accepted=True,
            approve_plan=True,
            autotopup=args.confirm_autotopup,
            balance_usd=args.confirm_balance_usd,
            notes=args.confirm_notes or "",
        )
    summary = execute_phase5(
        cfg,
        ledger,
        plan_hash=args.plan_hash,
        live=bool(args.live),
        confirm=confirm,
        stages=stages,
        corpus_input_mode=args.corpus_input,
    )
    _print(summary)
    return 0 if summary.get("status") in {"ok", "halted_unknown_charge"} else 1


def cmd_evaluate(args: argparse.Namespace) -> int:
    from sec_supply_chain.experiment_exec import partial_evaluate_phase5

    cfg = load_config(ledger_path=Path(args.ledger) if args.ledger else None)
    if not args.plan_hash:
        raise ConfigError("--plan-hash is required for partial evaluate")
    report = partial_evaluate_phase5(cfg, args.plan_hash)
    _print(report)
    return 0


def _stub(name: str) -> Callable[[argparse.Namespace], int]:
    def _cmd(_: argparse.Namespace) -> int:
        _print(
            {
                "command": name,
                "status": "not_implemented",
                "message": f"'{name}' is stubbed until a later plan phase.",
            }
        )
        return 0

    return _cmd


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sec_supply_chain",
        description="SEC supply-chain intelligence / SubQ benchmark runner",
    )
    parser.add_argument("--ledger", help="Override path to budget.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)

    pre = sub.add_parser("preflight", help="Preflight checks (default dry-run)")
    pre.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Offline checks only (default)",
    )
    pre.add_argument(
        "--live",
        action="store_true",
        help="Enable live SubQ generation (Phase 1+; gated by ledger)",
    )
    pre.add_argument(
        "--confirm-balance-usd",
        help="Operator-stated console balance USD (required for --live)",
    )
    pre.add_argument(
        "--confirm-autotopup",
        choices=["disabled", "enabled", "unknown"],
        default="unknown",
        help="Operator confirmation of automatic top-up status",
    )
    pre.add_argument(
        "--confirm-rate-basis",
        choices=["paid_floors", "account_confirmed", "unknown"],
        default="paid_floors",
        help="Pricing basis used for shadow ledger",
    )
    pre.add_argument(
        "--confirm-notes",
        default="",
        help="Optional non-secret operator notes (org limits, payload caps)",
    )
    pre.set_defaults(func=cmd_preflight)

    bud = sub.add_parser("budget", help="Budget ledger commands")
    bud_sub = bud.add_subparsers(dest="budget_command", required=True)
    bud_status = bud_sub.add_parser("status", help="Show ledger exposure and caps")
    bud_status.set_defaults(func=cmd_budget_status)

    ver = sub.add_parser("version", help="Print package version")
    ver.set_defaults(func=cmd_version)

    acq = sub.add_parser("acquire", help="Download SEC filings (Phase 2)")
    acq.add_argument("--scope", default="p0")
    acq.add_argument("--annual-first", action="store_true")
    acq.add_argument(
        "--companyfacts",
        action="store_true",
        help="Also download XBRL companyfacts JSON for validation",
    )
    acq.set_defaults(func=cmd_acquire)

    norm = sub.add_parser("normalize", help="Normalize filings to evidence blocks (Phase 2)")
    norm.add_argument("--manifest", help="Raw manifest path (default: latest_raw_manifest.yaml)")
    norm.set_defaults(func=cmd_normalize)

    inv = sub.add_parser("inventory", help="Corpus token inventory (Phase 2)")
    inv.set_defaults(func=cmd_inventory)

    bench = sub.add_parser("benchmark", help="Benchmark gold validation (Phase 3)")
    bench.add_argument("subcommand", nargs="?", default="validate")
    bench.set_defaults(func=cmd_benchmark)

    corp = sub.add_parser("corpus", help="Build corpus families (Phase 3)")
    corp.add_argument("subcommand", nargs="?", default="build", help="build (default)")
    corp.add_argument("--family", default="all")
    corp.set_defaults(func=cmd_corpus)

    ret = sub.add_parser("retrieval", help="Build local retrieval index (Phase 3)")
    ret.add_argument("subcommand", nargs="?", default="index")
    ret.set_defaults(func=cmd_retrieval)

    pln = sub.add_parser("plan", help="Price an execution plan (Phase 3)")
    pln.add_argument("--pilot", action="store_true")
    pln.add_argument("--dry-run", action="store_true", default=True)
    pln.set_defaults(func=cmd_plan)

    runp = sub.add_parser("run", help="Execute an approved live plan (Phase 4+)")
    runp.add_argument("--plan-hash", required=True)
    runp.add_argument("--live", action="store_true")
    runp.add_argument(
        "--stages",
        default="",
        help="Comma-separated stage IDs (default: Phase 5 A_T0–T3 + C baselines)",
    )
    runp.add_argument("--confirm-approve-plan", action="store_true")
    runp.add_argument(
        "--confirm-free-window",
        choices=["accepted", "declined"],
        default="declined",
        help="Operator confirmation that free/preview window status was checked",
    )
    runp.add_argument(
        "--confirm-autotopup",
        choices=["disabled", "enabled", "unknown"],
        default="unknown",
    )
    runp.add_argument("--confirm-balance-usd", default=None)
    runp.add_argument("--confirm-notes", default="")
    runp.add_argument(
        "--corpus-input",
        choices=["inline", "file"],
        default="inline",
        help="Attach Experiment A corpora inline or via Files API file_id",
    )
    runp.set_defaults(func=cmd_run)

    ev = sub.add_parser("evaluate", help="Partial offline scoring for executed runs")
    ev.add_argument("--plan-hash", required=True)
    ev.set_defaults(func=cmd_evaluate)

    report = sub.add_parser("report", help="Generate reports and exports (Phase 7)")
    report.set_defaults(func=_stub("report"))

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args))
    except (ConfigError, BudgetError, CredentialError, RunnerError, PreflightError, FileNotFoundError) as exc:
        sys.stderr.write(redact_secrets(f"error: {exc}") + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
