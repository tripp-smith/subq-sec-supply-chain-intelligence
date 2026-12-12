"""Environment credential handling — never log or persist secret values."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass


class CredentialError(RuntimeError):
    """Missing or invalid credentials for a live operation."""


_SECRET_ENV_NAMES = ("SUBQ_API_KEY",)


@dataclass(frozen=True)
class EnvCredentials:
    subq_api_key_present: bool
    sec_user_agent_present: bool


def credential_presence() -> EnvCredentials:
    return EnvCredentials(
        subq_api_key_present=bool(os.environ.get("SUBQ_API_KEY")),
        sec_user_agent_present=bool(os.environ.get("SEC_USER_AGENT")),
    )


def require_subq_api_key() -> str:
    key = os.environ.get("SUBQ_API_KEY")
    if not key:
        raise CredentialError(
            "SUBQ_API_KEY is not available in this process. "
            "Export it in your shell (e.g. interactive zsh) and relaunch; "
            "do not paste the key into the repo or CLI. "
            "Example: zsh -ic 'uv run python -m sec_supply_chain preflight --live'"
        )
    return key


def require_sec_user_agent() -> str:
    ua = os.environ.get("SEC_USER_AGENT")
    if not ua or "@" not in ua:
        raise CredentialError(
            "SEC_USER_AGENT must be set to a descriptive identity with contact email. "
            "Do not invent a contact. Example: "
            "export SEC_USER_AGENT='ResearchBot yourname@example.com'"
        )
    return ua


def redact_secrets(text: str) -> str:
    """Best-effort redaction if a key accidentally appears in text."""
    key = os.environ.get("SUBQ_API_KEY")
    out = text
    if key:
        out = out.replace(key, "[REDACTED_SUBQ_API_KEY]")
    # Redact bearer-looking tokens in logs.
    out = re.sub(
        r"(Bearer\s+)[A-Za-z0-9._\\-]{8,}",
        r"\1[REDACTED]",
        out,
        flags=re.IGNORECASE,
    )
    return out


def assert_no_secret_leak(text: str) -> None:
    key = os.environ.get("SUBQ_API_KEY")
    if key and key in text:
        raise AssertionError("Secret value leaked into log/artifact text")
