"""SEC HTTP helpers offline tests."""

from __future__ import annotations

import time

import pytest

from sec_supply_chain.sec_http import RateLimiter
from sec_supply_chain.secrets import CredentialError, require_sec_user_agent


def test_rate_limiter_spacing():
    limiter = RateLimiter(requests_per_second=10.0)
    t0 = time.monotonic()
    for _ in range(3):
        limiter.wait()
    elapsed = time.monotonic() - t0
    # 3 waits at 10 rps => roughly >= 0.2s between first and third after first immediate
    assert elapsed >= 0.15


def test_missing_sec_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(CredentialError):
        require_sec_user_agent()
