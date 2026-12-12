"""SubQ Responses API adapter. All generation requires a durable reservation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI

from sec_supply_chain.budget import BudgetError, BudgetLedger, RunStatus
from sec_supply_chain.config import AppConfig, ProviderConfig
from sec_supply_chain.secrets import require_subq_api_key

# Responses API accepts a plain string or a list of content parts / message items.
ResponseInput = str | list[Any]


class ReservationToken(Protocol):
    run_id: str


@dataclass(frozen=True)
class DurableReservation:
    """Proof that the ledger holds a reserved/submitted slot for this run."""

    run_id: str
    status: RunStatus


@dataclass
class TransportResult:
    response: Any
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    response_id: str | None
    output_text: str | None
    incomplete: bool
    error: str | None = None


class UnguardedGenerationError(BudgetError):
    """Raised if transport is invoked without a durable reservation."""


def make_client(provider: ProviderConfig) -> OpenAI:
    # OpenAI SDK v2 uses httpx2; pass a plain timeout float (seconds) for
    # long-context read/write. Speculative connection errors are retried by
    # the experiment runner via attempt ids, not SDK retries.
    key = require_subq_api_key()
    return OpenAI(
        api_key=key,
        base_url=provider.base_url,
        timeout=float(provider.timeout_seconds),
        max_retries=provider.automatic_retries,
    )


def upload_assistants_file(
    client: OpenAI,
    path: Path,
    *,
    filename: str | None = None,
) -> dict[str, Any]:
    """Upload a local document via POST /v1/files (purpose=assistants)."""
    name = filename or path.name
    with path.open("rb") as fh:
        created = client.files.create(file=(name, fh), purpose="assistants")
    return {
        "id": getattr(created, "id", None),
        "filename": getattr(created, "filename", name),
        "bytes": getattr(created, "bytes", None),
        "status": getattr(created, "status", None),
        "purpose": getattr(created, "purpose", None),
    }


def wait_file_processed(
    client: OpenAI,
    file_id: str,
    *,
    timeout_seconds: float = 120.0,
    poll_seconds: float = 1.0,
) -> dict[str, Any]:
    """Poll until an uploaded file reaches processed (or error/timeout)."""
    import time

    deadline = time.monotonic() + timeout_seconds
    last: Any = None
    while time.monotonic() < deadline:
        last = client.files.retrieve(file_id)
        status = getattr(last, "status", None)
        if status in {"processed", "error", None}:
            # Text files are processed immediately; None treated as usable.
            if status == "error":
                raise RuntimeError(f"File {file_id} failed processing")
            return {
                "id": getattr(last, "id", file_id),
                "status": status or "processed",
                "filename": getattr(last, "filename", None),
                "bytes": getattr(last, "bytes", None),
            }
        time.sleep(poll_seconds)
    raise TimeoutError(f"Timed out waiting for file {file_id} to process (last={last})")


def _usage_field(usage: Any, name: str) -> int | None:
    if usage is None:
        return None
    if isinstance(usage, dict):
        value = usage.get(name)
    else:
        value = getattr(usage, name, None)
    return int(value) if value is not None else None


def extract_output_text(response: Any) -> str | None:
    text = getattr(response, "output_text", None)
    if isinstance(text, str) and text:
        return text
    # Fall back: concatenate assistant message texts if present.
    chunks: list[str] = []
    for item in getattr(response, "output", None) or []:
        item_type = getattr(item, "type", None) or (
            item.get("type") if isinstance(item, dict) else None
        )
        if item_type == "message":
            content = getattr(item, "content", None) or (
                item.get("content") if isinstance(item, dict) else None
            )
            for part in content or []:
                part_type = getattr(part, "type", None) or (
                    part.get("type") if isinstance(part, dict) else None
                )
                if part_type in {"output_text", "text"}:
                    value = getattr(part, "text", None) or (
                        part.get("text") if isinstance(part, dict) else None
                    )
                    if value:
                        chunks.append(str(value))
    return "\n".join(chunks) if chunks else None


def verify_reservation(ledger: BudgetLedger, run_id: str) -> DurableReservation:
    row = ledger.get_run(run_id)
    if row is None:
        raise UnguardedGenerationError(f"No ledger row for run_id={run_id}")
    status = RunStatus(row["status"])
    if status not in {RunStatus.RESERVED, RunStatus.SUBMITTED}:
        raise UnguardedGenerationError(
            f"Run {run_id} is not reserved/submitted (status={status})"
        )
    return DurableReservation(run_id=run_id, status=status)


def transport(
    client: OpenAI,
    *,
    provider: ProviderConfig,
    instructions: str,
    payload: ResponseInput,
    ledger: BudgetLedger,
    reservation: DurableReservation,
    output_cap: int | None = None,
) -> TransportResult:
    """Private adapter: caller must hold a durable budget reservation."""
    if reservation.run_id is None:
        raise UnguardedGenerationError("Missing reservation run_id")
    verified = verify_reservation(ledger, reservation.run_id)
    if verified.run_id != reservation.run_id:
        raise UnguardedGenerationError("Reservation mismatch")

    ledger.mark_submitted(reservation.run_id)
    try:
        response = client.responses.create(
            model=provider.model,
            instructions=instructions,
            input=payload,
            reasoning={"effort": provider.reasoning_effort},
            max_output_tokens=output_cap or provider.max_output_tokens,
        )
    except APITimeoutError as exc:
        ledger.mark_unknown_charge(reservation.run_id, detail=f"timeout:{exc}")
        return TransportResult(
            response=None,
            input_tokens=None,
            output_tokens=None,
            reasoning_tokens=None,
            response_id=None,
            output_text=None,
            incomplete=True,
            error="timeout",
        )
    except APIConnectionError as exc:
        detail = f"connection:{type(exc).__name__}:{exc!r}"
        cause = getattr(exc, "__cause__", None)
        if cause is not None:
            detail += f"|cause={type(cause).__name__}:{cause!r}"
        ledger.mark_unknown_charge(reservation.run_id, detail=detail[:2000])
        return TransportResult(
            response=None,
            input_tokens=None,
            output_tokens=None,
            reasoning_tokens=None,
            response_id=None,
            output_text=None,
            incomplete=True,
            error="connection",
        )
    except APIStatusError as exc:
        status = exc.status_code
        if status in {401, 403}:
            ledger.mark_rejected(reservation.run_id, detail=f"http_{status}")
            return TransportResult(
                response=None,
                input_tokens=None,
                output_tokens=None,
                reasoning_tokens=None,
                response_id=None,
                output_text=None,
                incomplete=True,
                error=f"http_{status}",
            )
        if status == 429:
            # Provider docs: typically not charged; still record and reconcile.
            ledger.mark_rejected(reservation.run_id, detail="http_429")
            return TransportResult(
                response=None,
                input_tokens=None,
                output_tokens=None,
                reasoning_tokens=None,
                response_id=None,
                output_text=None,
                incomplete=True,
                error="http_429",
            )
        if status >= 500:
            ledger.mark_unknown_charge(reservation.run_id, detail=f"http_{status}")
            return TransportResult(
                response=None,
                input_tokens=None,
                output_tokens=None,
                reasoning_tokens=None,
                response_id=None,
                output_text=None,
                incomplete=True,
                error=f"http_{status}",
            )
        ledger.mark_rejected(reservation.run_id, detail=f"http_{status}")
        return TransportResult(
            response=None,
            input_tokens=None,
            output_tokens=None,
            reasoning_tokens=None,
            response_id=None,
            output_text=None,
            incomplete=True,
            error=f"http_{status}",
        )

    usage = getattr(response, "usage", None)
    input_tokens = _usage_field(usage, "input_tokens")
    output_tokens = _usage_field(usage, "output_tokens")
    # Reasoning may be nested under output_tokens_details depending on SDK.
    reasoning_tokens = _usage_field(usage, "reasoning_tokens")
    if reasoning_tokens is None and usage is not None:
        details = getattr(usage, "output_tokens_details", None)
        if details is not None:
            reasoning_tokens = _usage_field(details, "reasoning_tokens")

    if input_tokens is None or output_tokens is None:
        ledger.mark_unknown_charge(reservation.run_id, detail="missing_usage")
        return TransportResult(
            response=response,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            response_id=getattr(response, "id", None),
            output_text=extract_output_text(response),
            incomplete=True,
            error="missing_usage",
        )

    cap = output_cap or provider.max_output_tokens
    incomplete = output_tokens >= cap
    ledger.mark_completed(
        reservation.run_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        provider_response_id=getattr(response, "id", None),
    )
    return TransportResult(
        response=response,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        reasoning_tokens=reasoning_tokens,
        response_id=getattr(response, "id", None),
        output_text=extract_output_text(response),
        incomplete=incomplete,
        error="output_cap" if incomplete else None,
    )


def guarded_generate(
    cfg: AppConfig,
    ledger: BudgetLedger,
    *,
    run_id: str,
    instructions: str,
    payload: ResponseInput,
    client: OpenAI | None = None,
) -> TransportResult:
    """Public entry: reserve must already be held; verifies before transport."""
    reservation = verify_reservation(ledger, run_id)
    active = client or make_client(cfg.provider)
    return transport(
        active,
        provider=cfg.provider,
        instructions=instructions,
        payload=payload,
        ledger=ledger,
        reservation=reservation,
    )
