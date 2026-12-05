"""Shared polite async HTTP utilities for Scryfield upstream adapters."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from scryfield.errors import UpstreamError

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0)


class RateLimiter:
    """Simple minimum-interval async rate limiter per upstream host."""

    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval = min_interval_seconds
        self._lock = asyncio.Lock()
        self._last_time = 0.0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            remaining = self._min_interval - (now - self._last_time)
            if remaining > 0:
                await asyncio.sleep(remaining)
            self._last_time = time.monotonic()


def parse_retry_after(header_value: str | None, default: float = 2.0, cap: float = 10.0) -> float:
    if not header_value:
        return default
    try:
        secs = float(header_value.strip())
        return max(0.5, min(secs, cap))
    except ValueError:
        return default


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    source: str,
    rate_limiter: RateLimiter | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any | None = None,
    headers: dict[str, str] | None = None,
    allow_statuses: set[int] | None = None,
    allow_non_json_content_type: bool = False,
    max_attempts: int = 3,
) -> tuple[int, dict[str, str], Any]:
    """Perform a polite HTTP request with Retry-After handling and JSON validation."""
    allowed = allow_statuses or set()
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        if rate_limiter is not None:
            await rate_limiter.wait()
        try:
            resp = await client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            last_error = exc
            if attempt < max_attempts:
                await asyncio.sleep(min(2.0 * attempt, 5.0))
                continue
            raise UpstreamError(f"{source} request timed out: {url}") from exc
        except httpx.HTTPError as exc:
            last_error = exc
            if attempt < max_attempts:
                await asyncio.sleep(min(1.5 * attempt, 4.0))
                continue
            raise UpstreamError(f"{source} network error: {exc}") from exc

        if resp.status_code in (429, 502, 503, 504) and attempt < max_attempts:
            delay = parse_retry_after(resp.headers.get("Retry-After"), default=1.5 * attempt)
            await asyncio.sleep(delay)
            continue

        if resp.status_code in allowed:
            try:
                body = resp.json()
            except ValueError:
                body = None
            return resp.status_code, dict(resp.headers), body

        if resp.status_code >= 400:
            detail = _extract_error_detail(resp)
            raise UpstreamError(f"{source} returned HTTP {resp.status_code}: {detail}")

        ct = (resp.headers.get("content-type") or "").lower()
        if not allow_non_json_content_type and "json" not in ct:
            snippet = resp.text[:160].replace("\n", " ").strip()
            raise UpstreamError(
                f"{source} returned unexpected Content-Type {ct!r} (possible challenge or HTML error page): {snippet}"
            )

        try:
            data = resp.json()
        except ValueError as exc:
            snippet = resp.text[:160].replace("\n", " ").strip()
            raise UpstreamError(f"{source} returned invalid JSON: {snippet}") from exc

        return resp.status_code, dict(resp.headers), data

    raise UpstreamError(f"{source} request failed after {max_attempts} attempts: {last_error}")


def _extract_error_detail(resp: httpx.Response) -> str:
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            for key in ("details", "detail", "message", "error", "title"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        return json.dumps(payload)[:240]
    except ValueError:
        return (resp.text or resp.reason_phrase or "unknown error")[:240].replace("\n", " ").strip()
