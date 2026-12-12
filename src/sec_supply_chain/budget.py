"""Transactional SQLite budget ledger and reservation gate."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any, Iterator

from sec_supply_chain.config import AppConfig, BudgetConfig

MILLION = Decimal("1000000")
TWOPLACES = Decimal("0.0001")


class RunStatus(StrEnum):
    PLANNED = "planned"
    RESERVED = "reserved"
    SUBMITTED = "submitted"
    COMPLETED = "completed"
    REJECTED = "rejected"
    UNKNOWN_CHARGE = "unknown_charge"
    RECONCILED = "reconciled"


class BudgetError(RuntimeError):
    """Budget or ledger policy violation."""


class DuplicateRunError(BudgetError):
    """Deterministic run ID already exists."""


class UnknownChargeHalt(BudgetError):
    """Live operations blocked until unknown charges are resolved."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def shadow_cost_usd(
    input_tokens: int,
    output_tokens: int,
    *,
    input_per_m: Decimal,
    output_per_m: Decimal,
) -> Decimal:
    """Conservative shadow cost; ignores cache discount by policy."""
    cost = (
        Decimal(input_tokens) * input_per_m / MILLION
        + Decimal(output_tokens) * output_per_m / MILLION
    )
    return cost.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def reserve_cost_usd(
    estimated_upper_input: int,
    max_output_tokens: int,
    cfg: BudgetConfig,
    *,
    input_per_m: Decimal | None = None,
    output_per_m: Decimal | None = None,
) -> Decimal:
    return shadow_cost_usd(
        estimated_upper_input,
        max_output_tokens,
        input_per_m=input_per_m or cfg.input_usd_per_million_floor,
        output_per_m=output_per_m or cfg.output_usd_per_million_floor,
    )


def make_run_id(
    *,
    model: str,
    input_hash: str,
    prompt_version: str,
    experiment: str,
    layout_or_replicate: str,
    inference_config: str,
) -> str:
    payload = "|".join(
        [
            model,
            input_hash,
            prompt_version,
            experiment,
            layout_or_replicate,
            inference_config,
        ]
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"run_{digest[:32]}"


@dataclass(frozen=True)
class LedgerTotals:
    completed_shadow_usd: Decimal
    pending_reserved_usd: Decimal
    unknown_charge_usd: Decimal
    reconciled_actual_usd: Decimal
    preflight_shadow_usd: Decimal
    preflight_generations: int

    @property
    def exposure_usd(self) -> Decimal:
        return self.completed_shadow_usd + self.pending_reserved_usd + self.unknown_charge_usd


class BudgetLedger:
    """Single-process transactional ledger. Persist before network calls."""

    def __init__(
        self,
        path: Path,
        budget: BudgetConfig,
        *,
        input_rate: Decimal | None = None,
        output_rate: Decimal | None = None,
    ) -> None:
        self.path = path
        self.budget = budget
        self.input_rate = max(
            budget.input_usd_per_million_floor,
            input_rate or budget.input_usd_per_million_floor,
        )
        self.output_rate = max(
            budget.output_usd_per_million_floor,
            output_rate or budget.output_usd_per_million_floor,
        )
        self._lock = threading.RLock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS runs (
                        run_id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        experiment TEXT NOT NULL,
                        is_preflight INTEGER NOT NULL DEFAULT 0,
                        estimated_input_tokens INTEGER NOT NULL,
                        max_output_tokens INTEGER NOT NULL,
                        reserved_usd TEXT NOT NULL,
                        shadow_usd TEXT,
                        actual_usd TEXT,
                        input_tokens INTEGER,
                        output_tokens INTEGER,
                        reasoning_tokens INTEGER,
                        provider_response_id TEXT,
                        plan_hash TEXT,
                        meta_json TEXT NOT NULL DEFAULT '{}',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_id TEXT NOT NULL,
                        event TEXT NOT NULL,
                        detail TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY(run_id) REFERENCES runs(run_id)
                    )
                    """
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def _totals(self, conn: sqlite3.Connection) -> LedgerTotals:
        rows = conn.execute("SELECT * FROM runs").fetchall()
        completed = Decimal("0")
        pending = Decimal("0")
        unknown = Decimal("0")
        actual = Decimal("0")
        preflight = Decimal("0")
        preflight_gens = 0
        for row in rows:
            status = RunStatus(row["status"])
            reserved = Decimal(row["reserved_usd"])
            shadow = Decimal(row["shadow_usd"]) if row["shadow_usd"] is not None else reserved
            if status in {RunStatus.RESERVED, RunStatus.SUBMITTED}:
                pending += reserved
            elif status == RunStatus.UNKNOWN_CHARGE:
                unknown += reserved
            elif status in {RunStatus.COMPLETED, RunStatus.RECONCILED}:
                completed += shadow
                if row["actual_usd"] is not None:
                    actual += Decimal(row["actual_usd"])
            if row["is_preflight"] and status not in {
                RunStatus.REJECTED,
                RunStatus.PLANNED,
            }:
                # Count reserved/submitted/completed/unknown/reconciled preflight spend.
                if status in {
                    RunStatus.RESERVED,
                    RunStatus.SUBMITTED,
                    RunStatus.UNKNOWN_CHARGE,
                }:
                    preflight += reserved
                elif status in {RunStatus.COMPLETED, RunStatus.RECONCILED}:
                    preflight += shadow
                if status in {
                    RunStatus.SUBMITTED,
                    RunStatus.COMPLETED,
                    RunStatus.UNKNOWN_CHARGE,
                    RunStatus.RECONCILED,
                }:
                    preflight_gens += 1
        return LedgerTotals(
            completed_shadow_usd=completed,
            pending_reserved_usd=pending,
            unknown_charge_usd=unknown,
            reconciled_actual_usd=actual,
            preflight_shadow_usd=preflight,
            preflight_generations=preflight_gens,
        )

    def totals(self) -> LedgerTotals:
        with self._tx() as conn:
            return self._totals(conn)

    def has_unresolved_unknown_charges(self) -> bool:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT 1 FROM runs WHERE status = ? LIMIT 1",
                (RunStatus.UNKNOWN_CHARGE.value,),
            ).fetchone()
            return row is not None

    def assert_live_allowed(self) -> None:
        if self.budget.halt_on_unknown_charge and self.has_unresolved_unknown_charges():
            raise UnknownChargeHalt(
                "Unresolved unknown_charge runs block live inference; reconcile first"
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            return dict(row) if row else None

    def plan_run(
        self,
        *,
        run_id: str,
        experiment: str,
        estimated_input_tokens: int,
        max_output_tokens: int,
        is_preflight: bool = False,
        plan_hash: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now()
        reserved = reserve_cost_usd(
            estimated_input_tokens,
            max_output_tokens,
            self.budget,
            input_per_m=self.input_rate,
            output_per_m=self.output_rate,
        )
        with self._tx() as conn:
            existing = conn.execute(
                "SELECT run_id FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if existing:
                raise DuplicateRunError(f"Run ID already exists: {run_id}")
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, status, experiment, is_preflight,
                    estimated_input_tokens, max_output_tokens, reserved_usd,
                    plan_hash, meta_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    RunStatus.PLANNED.value,
                    experiment,
                    int(is_preflight),
                    estimated_input_tokens,
                    max_output_tokens,
                    str(reserved),
                    plan_hash,
                    json.dumps(meta or {}),
                    now,
                    now,
                ),
            )
            self._event(conn, run_id, "planned", f"reserved_estimate={reserved}")

    def reserve(
        self,
        run_id: str,
        *,
        require_live_clear: bool = True,
    ) -> Decimal:
        """Atomically move planned → reserved if caps allow."""
        with self._tx() as conn:
            if require_live_clear and self.budget.halt_on_unknown_charge:
                unk = conn.execute(
                    "SELECT 1 FROM runs WHERE status = ? LIMIT 1",
                    (RunStatus.UNKNOWN_CHARGE.value,),
                ).fetchone()
                if unk:
                    raise UnknownChargeHalt(
                        "Unresolved unknown_charge runs block live inference; reconcile first"
                    )
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise BudgetError(f"Unknown run_id: {run_id}")
            if RunStatus(row["status"]) != RunStatus.PLANNED:
                raise BudgetError(
                    f"Run {run_id} must be planned to reserve (status={row['status']})"
                )
            reserved = Decimal(row["reserved_usd"])
            totals = self._totals(conn)
            exposure = totals.exposure_usd + reserved
            if exposure > self.budget.hard_ceiling_usd:
                raise BudgetError(
                    f"Reservation {reserved} would make exposure {exposure} "
                    f"exceed hard ceiling {self.budget.hard_ceiling_usd}"
                )
            # Spendable without touching the $1 reserve relative to initial credit.
            spendable = self.budget.initial_credit_usd - self.budget.untouched_reserve_usd
            if exposure > spendable:
                raise BudgetError(
                    f"Reservation would invade untouched reserve "
                    f"(exposure {exposure} > spendable {spendable})"
                )
            if row["is_preflight"]:
                preflight_after = totals.preflight_shadow_usd + reserved
                if preflight_after > self.budget.preflight_cap_usd:
                    raise BudgetError(
                        f"Preflight spend {preflight_after} exceeds cap "
                        f"{self.budget.preflight_cap_usd}"
                    )
                if totals.preflight_generations >= self.budget.preflight_generation_limit:
                    raise BudgetError(
                        "Preflight generation limit reached "
                        f"({self.budget.preflight_generation_limit})"
                    )
            now = utc_now()
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ? WHERE run_id = ?",
                (RunStatus.RESERVED.value, now, run_id),
            )
            self._event(conn, run_id, "reserved", str(reserved))
            return reserved

    def mark_submitted(self, run_id: str) -> None:
        self._transition(run_id, {RunStatus.RESERVED}, RunStatus.SUBMITTED)

    def mark_completed(
        self,
        run_id: str,
        *,
        input_tokens: int,
        output_tokens: int,
        reasoning_tokens: int | None = None,
        provider_response_id: str | None = None,
        actual_usd: Decimal | None = None,
    ) -> Decimal:
        shadow = shadow_cost_usd(
            input_tokens,
            output_tokens,
            input_per_m=self.input_rate,
            output_per_m=self.output_rate,
        )
        with self._tx() as conn:
            row = self._require(conn, run_id, {RunStatus.SUBMITTED, RunStatus.RESERVED})
            # Still use paid-rate shadow even if actual is zero (preview).
            effective_actual = actual_usd if actual_usd is not None else shadow
            if effective_actual > Decimal(row["reserved_usd"]):
                raise BudgetError(
                    f"Reported/shadow cost {effective_actual} exceeds reservation "
                    f"{row['reserved_usd']}; stopping"
                )
            now = utc_now()
            conn.execute(
                """
                UPDATE runs SET status = ?, shadow_usd = ?, actual_usd = ?,
                    input_tokens = ?, output_tokens = ?, reasoning_tokens = ?,
                    provider_response_id = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (
                    RunStatus.COMPLETED.value,
                    str(shadow),
                    str(effective_actual) if actual_usd is not None else None,
                    input_tokens,
                    output_tokens,
                    reasoning_tokens,
                    provider_response_id,
                    now,
                    run_id,
                ),
            )
            self._event(conn, run_id, "completed", f"shadow={shadow}")
            return shadow

    def mark_rejected(self, run_id: str, detail: str | None = None) -> None:
        """Release reservation after a confirmed non-charge rejection (e.g. 401)."""
        with self._tx() as conn:
            self._require(conn, run_id, {RunStatus.RESERVED, RunStatus.SUBMITTED})
            now = utc_now()
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ? WHERE run_id = ?",
                (RunStatus.REJECTED.value, now, run_id),
            )
            self._event(conn, run_id, "rejected", detail)

    def mark_unknown_charge(self, run_id: str, detail: str | None = None) -> None:
        with self._tx() as conn:
            self._require(conn, run_id, {RunStatus.RESERVED, RunStatus.SUBMITTED})
            now = utc_now()
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ? WHERE run_id = ?",
                (RunStatus.UNKNOWN_CHARGE.value, now, run_id),
            )
            self._event(conn, run_id, "unknown_charge", detail)

    def reconcile(
        self,
        run_id: str,
        *,
        actual_usd: Decimal,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        with self._tx() as conn:
            row = self._require(
                conn,
                run_id,
                {RunStatus.COMPLETED, RunStatus.UNKNOWN_CHARGE, RunStatus.SUBMITTED},
            )
            reserved = Decimal(row["reserved_usd"])
            if actual_usd > reserved:
                raise BudgetError(
                    f"Reconciled cost {actual_usd} exceeds reservation {reserved}"
                )
            shadow = (
                shadow_cost_usd(
                    input_tokens if input_tokens is not None else row["input_tokens"] or 0,
                    output_tokens
                    if output_tokens is not None
                    else row["output_tokens"] or 0,
                    input_per_m=self.input_rate,
                    output_per_m=self.output_rate,
                )
                if input_tokens is not None or output_tokens is not None or row["shadow_usd"] is None
                else Decimal(row["shadow_usd"])
            )
            # Never lower shadow below paid-rate estimate when actual is free preview.
            if actual_usd == 0 and shadow > 0:
                # Keep shadow for planning; store actual separately.
                pass
            now = utc_now()
            conn.execute(
                """
                UPDATE runs SET status = ?, actual_usd = ?, shadow_usd = COALESCE(shadow_usd, ?),
                    input_tokens = COALESCE(?, input_tokens),
                    output_tokens = COALESCE(?, output_tokens),
                    updated_at = ?
                WHERE run_id = ?
                """,
                (
                    RunStatus.RECONCILED.value,
                    str(actual_usd),
                    str(shadow),
                    input_tokens,
                    output_tokens,
                    now,
                    run_id,
                ),
            )
            self._event(conn, run_id, "reconciled", f"actual={actual_usd}")

    def status_report(self) -> dict[str, Any]:
        totals = self.totals()
        return {
            "ledger_path": str(self.path),
            "hard_ceiling_usd": str(self.budget.hard_ceiling_usd),
            "untouched_reserve_usd": str(self.budget.untouched_reserve_usd),
            "preflight_cap_usd": str(self.budget.preflight_cap_usd),
            "preflight_generation_limit": self.budget.preflight_generation_limit,
            "input_usd_per_million": str(self.input_rate),
            "output_usd_per_million": str(self.output_rate),
            "assume_cache_discount": self.budget.assume_cache_discount,
            "completed_shadow_usd": str(totals.completed_shadow_usd),
            "pending_reserved_usd": str(totals.pending_reserved_usd),
            "unknown_charge_usd": str(totals.unknown_charge_usd),
            "reconciled_actual_usd": str(totals.reconciled_actual_usd),
            "exposure_usd": str(totals.exposure_usd),
            "preflight_shadow_usd": str(totals.preflight_shadow_usd),
            "preflight_generations": totals.preflight_generations,
            "unknown_charge_blocking": self.has_unresolved_unknown_charges(),
            "spendable_without_reserve_usd": str(
                self.budget.initial_credit_usd - self.budget.untouched_reserve_usd
            ),
        }

    def dry_run_admission_checks(self, cfg: AppConfig) -> list[dict[str, Any]]:
        """Offline checks for each context tier without writing the ledger."""
        results: list[dict[str, Any]] = []
        uplift = Decimal(str(1 + cfg.context.initial_estimation_uplift))
        for tier in cfg.context.tiers:
            upper = int((Decimal(tier) * uplift).to_integral_value(rounding=ROUND_HALF_UP))
            cost = reserve_cost_usd(
                upper,
                cfg.provider.max_output_tokens,
                self.budget,
                input_per_m=self.input_rate,
                output_per_m=self.output_rate,
            )
            admit = (
                upper + cfg.provider.max_output_tokens + cfg.context.minimum_context_headroom
                <= min(cfg.context.advertised_limit, 4_000_000)
            )
            results.append(
                {
                    "tier_input": tier,
                    "estimated_upper_input": upper,
                    "reserve_usd": str(cost),
                    "admission_ok": admit,
                }
            )
        return results

    def _transition(
        self,
        run_id: str,
        allowed: set[RunStatus],
        new_status: RunStatus,
        detail: str | None = None,
    ) -> None:
        with self._tx() as conn:
            self._require(conn, run_id, allowed)
            now = utc_now()
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ? WHERE run_id = ?",
                (new_status.value, now, run_id),
            )
            self._event(conn, run_id, new_status.value, detail)

    def _require(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        allowed: set[RunStatus],
    ) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise BudgetError(f"Unknown run_id: {run_id}")
        status = RunStatus(row["status"])
        if status not in allowed:
            raise BudgetError(
                f"Run {run_id} status {status} not in {[s.value for s in allowed]}"
            )
        return row

    def _event(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        event: str,
        detail: str | None,
    ) -> None:
        conn.execute(
            "INSERT INTO events (run_id, event, detail, created_at) VALUES (?, ?, ?, ?)",
            (run_id, event, detail, utc_now()),
        )


def ledger_from_config(cfg: AppConfig, path: Path | None = None) -> BudgetLedger:
    return BudgetLedger(path or cfg.ledger_path, cfg.budget)
