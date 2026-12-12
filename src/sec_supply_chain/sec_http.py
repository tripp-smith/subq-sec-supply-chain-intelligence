"""Throttled SEC HTTP client with caching and fair-access identity."""

from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from sec_supply_chain.secrets import require_sec_user_agent


class SecHttpError(RuntimeError):
    """SEC fetch failure that should stop or be recorded."""


@dataclass
class FetchResult:
    url: str
    status_code: int
    content_type: str | None
    content: bytes
    sha256: str
    retrieved_at_utc: str
    from_cache: bool
    error: str | None = None


class RateLimiter:
    """Aggregate SEC traffic ≤ requests_per_second."""

    def __init__(self, requests_per_second: float = 2.0) -> None:
        self.min_interval = 1.0 / requests_per_second if requests_per_second > 0 else 0.0
        self._last = 0.0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        now = time.monotonic()
        elapsed = now - self._last
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last = time.monotonic()


class SecClient:
    def __init__(
        self,
        *,
        cache_dir: Path,
        requests_per_second: float = 2.0,
        timeout: float = 60.0,
        max_retries: int = 4,
        user_agent: str | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.limiter = RateLimiter(requests_per_second)
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent or require_sec_user_agent()
        self._client = httpx.Client(
            headers={
                "User-Agent": self.user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> SecClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        parsed = urlparse(url)
        suffix = Path(parsed.path).suffix or ".bin"
        if len(suffix) > 8:
            suffix = ".bin"
        return self.cache_dir / f"{digest}{suffix}"

    def _meta_path(self, url: str) -> Path:
        return self._cache_path(url).with_suffix(self._cache_path(url).suffix + ".meta.json")

    def get_bytes(
        self,
        url: str,
        *,
        use_cache: bool = True,
        accept: str | None = None,
    ) -> FetchResult:
        cache_path = self._cache_path(url)
        meta_path = self._meta_path(url)
        if use_cache and cache_path.is_file() and meta_path.is_file():
            content = cache_path.read_bytes()
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return FetchResult(
                url=url,
                status_code=int(meta.get("status_code", 200)),
                content_type=meta.get("content_type"),
                content=content,
                sha256=meta.get("sha256") or hashlib.sha256(content).hexdigest(),
                retrieved_at_utc=str(meta.get("retrieved_at_utc")),
                from_cache=True,
            )

        headers = {}
        if accept:
            headers["Accept"] = accept

        last_error: str | None = None
        for attempt in range(self.max_retries + 1):
            self.limiter.wait()
            try:
                resp = self._client.get(url, headers=headers)
            except httpx.HTTPError as exc:
                last_error = f"transport:{exc}"
                self._backoff(attempt)
                continue

            if resp.status_code in {403, 429}:
                raise SecHttpError(
                    f"SEC access blocked HTTP {resp.status_code} for {url}; stopping "
                    "(do not evade rate limits)"
                )
            if resp.status_code >= 500:
                last_error = f"http_{resp.status_code}"
                self._backoff(attempt)
                continue
            if resp.status_code != 200:
                raise SecHttpError(f"SEC HTTP {resp.status_code} for {url}")

            content = resp.content
            ctype = resp.headers.get("content-type")
            if self._looks_like_error_html(content, ctype):
                raise SecHttpError(f"Refusing to store error HTML for {url}")

            sha = hashlib.sha256(content).hexdigest()
            retrieved = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            if use_cache:
                cache_path.write_bytes(content)
                meta_path.write_text(
                    json.dumps(
                        {
                            "url": url,
                            "status_code": resp.status_code,
                            "content_type": ctype,
                            "sha256": sha,
                            "bytes": len(content),
                            "retrieved_at_utc": retrieved,
                        },
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            return FetchResult(
                url=url,
                status_code=resp.status_code,
                content_type=ctype,
                content=content,
                sha256=sha,
                retrieved_at_utc=retrieved,
                from_cache=False,
            )

        raise SecHttpError(f"SEC fetch failed after retries for {url}: {last_error}")

    def get_json(self, url: str, *, use_cache: bool = True) -> Any:
        result = self.get_bytes(url, use_cache=use_cache, accept="application/json")
        return json.loads(result.content.decode("utf-8"))

    @staticmethod
    def _backoff(attempt: int) -> None:
        # Exponential backoff with jitter; bounded.
        delay = min(30.0, (2**attempt) * 0.5) + random.uniform(0, 0.25)
        time.sleep(delay)

    @staticmethod
    def _looks_like_error_html(content: bytes, content_type: str | None) -> bool:
        head = content[:500].lower()
        if content_type and "html" in content_type.lower():
            if b"access denied" in head or b"request rate" in head or b"error" in head[:100]:
                # Ambiguous; only reject obvious SEC error pages.
                if b"sec.gov" in head and (b"denied" in head or b"rate" in head):
                    return True
        if b"your request has been denied" in head:
            return True
        return False
