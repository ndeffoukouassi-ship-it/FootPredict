"""Read-only validation of the existing Render API-FOOTBALL credential.

The /status endpoint does not use the daily quota (API-SPORTS documentation).
No access token, account identity, raw provider response or secret is logged
or returned. The free provider remains active until a separate validated
cutover.
"""
import asyncio
import logging
import os
import time

import httpx

logger = logging.getLogger(__name__)
STATUS_URL = "https://v3.football.api-sports.io/status"
_CACHE_SECONDS = 180
_cached = None
_cached_until = 0.0
_lock = asyncio.Lock()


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
    key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not key:
        return {"ready": False, "reason": "missing_key"}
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
        except httpx.RequestError as exc:
            logger.warning("API-FOOTBALL paid status check network=%s", type(exc).__name__)
            outcome = {"ready": False, "reason": "network_error"}
        _cached = outcome
        _cached_until = time.monotonic() + _CACHE_SECONDS
        return outcome
