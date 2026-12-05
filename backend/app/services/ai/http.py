"""Shared HTTP transport with uniform provider error classification."""
from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from .types import ProviderError

_client: Optional[httpx.AsyncClient] = None


def client() -> httpx.AsyncClient:
    """One pooled client per process; per-call timeouts are passed explicitly."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
    return _client


async def aclose() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


def _retry_after(response: httpx.Response) -> Optional[float]:
    header = response.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    text = response.text or ""
    # Google sends RetryInfo {"retryDelay": "27s"}; others say "retry in 27s".
    match = (re.search(r'"retryDelay"\s*:\s*"([\d.]+)s"', text)
             or re.search(r"retry[_ ]in\s+([\d.]+)s", text, re.IGNORECASE))
    return float(match.group(1)) if match else None


# Exhausted money or a daily cap: waiting minutes does not help.
_DEPLETION_MARKERS = (
    "prepayment credits", "credits are depleted", "credit balance is too low",
    "insufficient_quota", "billing_hard_limit", "account is not active", "payment required",
)


def _quota_kind(body: str) -> Optional[str]:
    """'rate' for a per-minute limit, 'cap' for a daily/total cap, None if unstated.

    Gemini and OpenAI both phrase plain rate limits as "You exceeded your
    current quota, please check your plan and billing details", so wording
    alone cannot separate a busy minute from empty credits; the structured
    details can.
    """
    lowered = body.lower()
    if "insufficient_quota" in lowered:
        return "cap"
    if "rate_limit_exceeded" in lowered:
        return "rate"
    quota_ids = re.findall(r'"quotaid"\s*:\s*"([^"]+)"', lowered)
    if quota_ids:
        if any("perday" in q for q in quota_ids):
            return "cap"
        if any("permin" in q or "persecond" in q for q in quota_ids):
            return "rate"
    if '"retrydelay"' in lowered:
        return "rate"
    return None


def classify(provider: str, response: httpx.Response) -> ProviderError:
    """Turn a non-2xx response into a ProviderError without leaking secrets."""
    full = response.text or ""
    body = full[:500]
    lowered = full.lower()
    status = response.status_code
    if status == 402:
        billing = True
    elif status in (403, 429):
        kind = _quota_kind(full) if status == 429 else None
        if kind == "rate":
            billing = False
        elif kind == "cap" or any(marker in lowered for marker in _DEPLETION_MARKERS):
            billing = True
        else:
            # Unstructured message: only explicit money words mean billing.
            billing = any(marker in lowered for marker in ("credit", "billing", "payment"))
            billing = billing and "rate limit" not in lowered and "too many requests" not in lowered
    else:
        billing = False
    retryable = not billing and (status == 429 or status == 408 or status >= 500)
    return ProviderError(
        f"{provider} returned HTTP {status}: {body}",
        provider=provider,
        status=status,
        retryable=retryable,
        billing=billing,
        retry_after=_retry_after(response) if retryable else None,
    )


async def post_json(
    provider: str,
    url: str,
    *,
    json: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> dict[str, Any]:
    try:
        response = await client().post(url, json=json, headers=headers, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ProviderError(f"{provider} timed out", provider=provider, retryable=True) from exc
    except httpx.TransportError as exc:
        raise ProviderError(
            f"{provider} connection failed: {type(exc).__name__}", provider=provider, retryable=True
        ) from exc
    if response.status_code >= 400:
        raise classify(provider, response)
    return response.json()


async def get_json(
    provider: str, url: str, *, headers: dict[str, str], timeout: float
) -> dict[str, Any]:
    try:
        response = await client().get(url, headers=headers, timeout=timeout)
    except httpx.HTTPError as exc:
        raise ProviderError(
            f"{provider} request failed: {type(exc).__name__}", provider=provider, retryable=True
        ) from exc
    if response.status_code >= 400:
        raise classify(provider, response)
    return response.json()
