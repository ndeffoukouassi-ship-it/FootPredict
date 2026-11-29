"""API-FOOTBALL access with safe, actionable errors and a small fixture cache."""
import asyncio
import logging
import time
from datetime import datetime
from typing import Optional, List, Dict, Any
from zoneinfo import ZoneInfo

import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)

_PUBLIC_MESSAGES = {
    "auth": "API-FOOTBALL ne reconnaît pas la clé configurée. L'administrateur doit vérifier API_FOOTBALL_KEY sur Render.",
    "quota": "Le quota de requêtes API-FOOTBALL est temporairement atteint. Réessayez plus tard.",
    "subscription": "L'abonnement API-FOOTBALL ne permet pas cet accès. Vérifier le compte fournisseur.",
    "network": "Le fournisseur des données football ne répond pas. Réessayez plus tard.",
    "provider": "Le fournisseur des données football est momentanément indisponible.",
}


class FootballProviderError(Exception):
    """Never expose the provider's raw error response or authentication material."""

    def __init__(self, category: str):
        self.category = category
        super().__init__(_PUBLIC_MESSAGES[category])

    @property
    def http_status(self) -> int:
        return 429 if self.category == "quota" else 503


def classify_provider_error(errors: Any) -> str:
    if isinstance(errors, dict):
        keys = {str(key).lower() for key in errors.keys()}
        if "token" in keys or "authentication" in keys:
            return "auth"
        if "requests" in keys or "rate" in keys:
            return "quota"
        if "access" in keys or "plan" in keys:
            return "subscription"
    message = str(errors).lower()
    if any(token in message for token in ("application key", "invalid key", "unauthorized", "api key", "authentication")):
        return "auth"
    if any(token in message for token in ("limit", "quota", "too many requests", "rate limit")):
        return "quota"
    if any(token in message for token in ("subscription", "plan", "not subscribed", "access denied")):
        return "subscription"
    return "provider"


class FootballAPI:
    def __init__(self):
        self.base_url = settings.API_FOOTBALL_BASE_URL.rstrip("/")
        # Strip accidental whitespace from copied dashboard keys.
        self.headers = {"x-apisports-key": settings.API_FOOTBALL_KEY.strip()}
        self._today_cache: Optional[tuple[str, float, List[Dict]]] = None
        self._today_lock = asyncio.Lock()

    async def _request(self, endpoint: str, params: Optional[Dict] = None) -> Dict[str, Any]:
        if not self.headers["x-apisports-key"]:
            raise FootballProviderError("auth")
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(
                    f"{self.base_url}/{endpoint}",
                    headers=self.headers,
                    params=params or {},
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            category = "auth" if status in (401, 403) else "quota" if status == 429 else "provider"
            logger.warning("API-FOOTBALL HTTP error: category=%s endpoint=%s status=%s", category, endpoint, status)
            raise FootballProviderError(category) from exc
        except httpx.RequestError as exc:
            logger.warning("API-FOOTBALL network error: endpoint=%s type=%s", endpoint, type(exc).__name__)
            raise FootballProviderError("network") from exc

        try:
            data = response.json()
        except ValueError as exc:
            logger.warning("API-FOOTBALL invalid JSON for endpoint=%s", endpoint)
            raise FootballProviderError("provider") from exc

        if not isinstance(data, dict):
            raise FootballProviderError("provider")
        if data.get("errors"):
            category = classify_provider_error(data["errors"])
            logger.warning("API-FOOTBALL provider rejected request: endpoint=%s category=%s", endpoint, category)
            raise FootballProviderError(category)
        return data

    async def get_fixtures_today(self) -> List[Dict]:
        # Use the local date of the audience rather than Oregon server time.
        today = datetime.now(ZoneInfo("Africa/Abidjan")).date().isoformat()
        now = time.monotonic()
        cache = self._today_cache
        if cache and cache[0] == today and cache[1] > now:
            return cache[2]
        async with self._today_lock:
            now = time.monotonic()
            cache = self._today_cache
            if cache and cache[0] == today and cache[1] > now:
                return cache[2]
            data = await self._request("fixtures", {"date": today})
            result = data.get("response", [])
            self._today_cache = (today, time.monotonic() + 180, result)
            return result

    async def get_fixture_by_id(self, fixture_id: int) -> Dict:
        data = await self._request("fixtures", {"id": fixture_id})
        response = data.get("response", [])
        return response[0] if response else {}

    async def get_last_fixtures(self, team_id: int, last: int = 10) -> List[Dict]:
        data = await self._request("fixtures", {"team": team_id, "last": last})
        return data.get("response", [])

    async def get_head_to_head(self, team1_id: int, team2_id: int, last: int = 10) -> List[Dict]:
        data = await self._request("fixtures/headtohead", {"h2h": f"{team1_id}-{team2_id}", "last": last})
        return data.get("response", [])

    async def get_injuries(self, fixture_id: int) -> List[Dict]:
        data = await self._request("injuries", {"fixture": fixture_id})
        return data.get("response", [])


football_api = FootballAPI()
