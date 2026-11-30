"""Read-only validation of the existing Render API-FOOTBALL credential.

The /status endpoint does not use the daily quota (API-SPORTS documentation).
No access token, account identity, raw provider response or secret is logged
or returned. The free provider remains active until a separate validated
cutover.
"""
import asyncio
import logging
import os
import re
import time

import httpx

logger = logging.getLogger(__name__)
STATUS_URL = "https://v3.football.api-sports.io/status"
_CACHE_SECONDS = 180
_cached = None
_cached_until = 0.0
_lock = asyncio.Lock()


def normalize_copied_key(value: str) -> tuple[str, str]:
    """Extract obvious copied dashboard/header formats without logging secrets.

    A raw key is unchanged except for surrounding whitespace. If a user copies
    'API_FOOTBALL_KEY=...' or 'x-apisports-key: ...', safely use only its value.
    The returned format label never contains any characters of the key itself.
    """
    cleaned = (value or "").strip()
    copied_format = "plain"
    prefixes = (
        (r"(?i)^API_FOOTBALL_KEY\\s*=", "assignment"),
        (r"(?i)^x-apisports-key\\s*:", "header"),
    )
    for regex, label in prefixes:
        match = re.match(regex, cleaned)
        if match:
            cleaned = cleaned[match.end():].strip()
            copied_format = label
            break
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        cleaned = cleaned[1:-1].strip()
        copied_format = "quoted" if copied_format == "plain" else copied_format
    if not cleaned:
        return "", "empty"
    if re.search(r"\\s", cleaned) or any(ch in cleaned for ch in "<>{}"):
        return cleaned, "unexpected_characters"
    if cleaned.lower() in ("your_api_key", "your_key", "api_key", "paste your api key"):
        return cleaned, "placeholder"
    return cleaned, copied_format


def parse_status(status_code: int, payload: object) -> dict:
    """Only expose a coarse status; never expose account or secret material."""
    if status_code in (401, 403):
        return {"ready": False, "reason": "invalid_key"}
    if status_code == 429:
        return {"ready": False, "reason": "rate_limited"}
    if status_code >= 500:
        return {"ready": False, "reason": "provider_unavailable"}
    if status_code != 200 or not isinstance(payload, dict):
        return {"ready": False, "reason": "invalid_provider_response"}
    errors = payload.get("errors")
    if errors:
        if isinstance(errors, dict) and ("token" in errors or "auth" in errors):
            return {"ready": False, "reason": "invalid_key"}
        if isinstance(errors, dict) and "requests" in errors:
            return {"ready": False, "reason": "rate_limited"}
        return {"ready": False, "reason": "provider_rejected"}
    if payload.get("get") != "status" or not isinstance(payload.get("response"), dict):
        return {"ready": False, "reason": "invalid_provider_response"}
    subscription = payload["response"].get("subscription")
    if not isinstance(subscription, dict):
        return {"ready": False, "reason": "subscription_not_confirmed"}
    if subscription.get("active") is not True:
        return {"ready": False, "reason": "subscription_inactive"}
    return {"ready": True, "reason": "active"}


async def check_paid_provider() -> dict:
    global _cached, _cached_until
    key, key_format = normalize_copied_key(os.environ.get("API_FOOTBALL_KEY", ""))
    if not key:
        return {"ready": False, "reason": "missing_key", "key_format": key_format}
    if _cached is not None and time.monotonic() < _cached_until:
        return _cached
    async with _lock:
        if _cached is not None and time.monotonic() < _cached_until:
            return _cached
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(STATUS_URL, headers={"x-apisports-key": key})
                try:
                    payload = resp.json()
                except ValueError:
                    payload = None
                outcome = parse_status(resp.status_code, payload)
                outcome["key_format"] = key_format
        except httpx.RequestError as exc:
            logger.warning("API-FOOTBALL paid status check network=%s", type(exc).__name__)
            outcome = {"ready": False, "reason": "network_error", "key_format": key_format}
        _cached = outcome
        _cached_until = time.monotonic() + _CACHE_SECONDS
        return outcome
