"""API-FOOTBALL paid data adapter. Uses an existing Render secret, never a hardcoded key."""
import asyncio
import logging
import os
import time
from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx
from app.services.football_api import FootballProviderError
from app.services.paid_provider_check import normalize_copied_key

logger = logging.getLogger(__name__)
BASE_URL = "https://v3.football.api-sports.io"


class PaidProviderError(FootballProviderError):
    _paid_messages = {
        "auth": "La clé API-FOOTBALL payante n'est pas reconnue sur Render.",
        "quota": "Le quota de l'API-FOOTBALL payante est atteint.",
        "network": "Le fournisseur API-FOOTBALL est temporairement inaccessible.",
        "provider": "Les données API-FOOTBALL sont momentanément indisponibles.",
    }

    def __init__(self, category="provider"):
        self.category = category
        Exception.__init__(self, self._paid_messages.get(category, self._paid_messages["provider"]))

    @property
    def http_status(self):
        return 429 if self.category == "quota" else 503


class PaidFootballAPI:
    def __init__(self):
        self._cache: dict[str, tuple[float, dict]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def _request(self, endpoint: str, params: Optional[dict] = None) -> dict:
        key, _ = normalize_copied_key(os.environ.get("API_FOOTBALL_KEY", ""))
        if not key:
            raise PaidProviderError("auth")
        params = params or {}
        cache_key = endpoint + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        cached = self._cache.get(cache_key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        lock = self._locks.setdefault(cache_key, asyncio.Lock())
        async with lock:
            cached = self._cache.get(cache_key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
            try:
                async with httpx.AsyncClient(timeout=25) as client:
                    response = await client.get(
                        f"{BASE_URL}/{endpoint}", headers={"x-apisports-key": key}, params=params
                    )
                    response.raise_for_status()
                    payload = response.json()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                category = "auth" if status in (401, 403) else "quota" if status == 429 else "provider"
                logger.warning("Paid football provider failed endpoint=%s category=%s status=%s", endpoint, category, status)
                raise PaidProviderError(category) from exc
            except httpx.RequestError as exc:
                logger.warning("Paid football provider network error endpoint=%s type=%s", endpoint, type(exc).__name__)
                raise PaidProviderError("network") from exc
            except ValueError as exc:
                raise PaidProviderError("provider") from exc

            if not isinstance(payload, dict):
                raise PaidProviderError("provider")
            errors = payload.get("errors")
            if errors:
                err_str = str(errors).lower()
                if isinstance(errors, dict) and ("token" in errors or "auth" in errors):
                    category = "auth"
                elif "key" in err_str or "auth" in err_str:
                    category = "auth"
                elif "requests" in err_str or "quota" in err_str or "rate limit" in err_str:
                    category = "quota"
                else:
                    category = "provider"
                logger.warning("Paid football provider rejected endpoint=%s category=%s", endpoint, category)
                raise PaidProviderError(category)
            if not isinstance(payload.get("response"), (list, dict)):
                raise PaidProviderError("provider")
            if len(self._cache) > 400:
                self._cache.clear()
                self._locks.clear()
            ttl = 180 if endpoint == "fixtures" and "date" in params else 600
            self._cache[cache_key] = (time.monotonic() + ttl, payload)
            return payload

    async def get_fixtures_today(self) -> list[dict]:
        day = datetime.now(ZoneInfo("Africa/Abidjan")).date().isoformat()
        data = await self._request("fixtures", {"date": day, "timezone": "Africa/Abidjan"})
        return [dict(raw, source="api-football") for raw in data.get("response", [])]

    async def get_fixture_by_id(self, fixture_id: int) -> dict:
        # Leverage the cached daily fixture list to reduce paid requests.
        for raw in await self.get_fixtures_today():
            if raw["fixture"]["id"] == fixture_id:
                return raw
        data = await self._request("fixtures", {"id": fixture_id})
        results = data.get("response") or []
        return dict(results[0], source="api-football") if results else {}

    async def get_last_fixtures(self, team_id: int, last: int = 20,
                                before: Optional[str] = None) -> list[dict]:
        data = await self._request("fixtures", {"team": team_id, "last": min(last, 20)})
        cutoff = datetime.fromisoformat(before.replace("Z", "+00:00")) if before else None
        result = []
        for raw in data.get("response") or []:
            info = raw.get("fixture") or {}
            goals = raw.get("goals") or {}
            if (info.get("status") or {}).get("short") != "FT":
                continue
            if goals.get("home") is None or goals.get("away") is None:
                continue
            if cutoff:
                kickoff = datetime.fromisoformat(info["date"].replace("Z", "+00:00"))
                if kickoff >= cutoff:
                    continue
            result.append(raw)
        return result[:last]

    async def get_head_to_head(self, team1_id: int, team2_id: int,
                               last: int = 8, before: Optional[str] = None) -> list[dict]:
        data = await self._request("fixtures/headtohead", {
            "h2h": f"{team1_id}-{team2_id}", "last": min(last, 10)
        })
        rows = data.get("response") or []
        if before:
            rows = [x for x in rows if x.get("fixture", {}).get("date", "") < before]
        return rows

    async def get_injuries(self, fixture_id: int) -> list[dict]:
        data = await self._request("injuries", {"fixture": fixture_id})
        return data.get("response") or []

    async def get_league_standings(self, league_id: int,
                                   season: Optional[int] = None) -> list[dict]:
        if not season:
            return []
        data = await self._request("standings", {"league": league_id, "season": season})
        rows = []
        for entry in data.get("response") or []:
            for group in (entry.get("league") or {}).get("standings") or []:
                for team in group:
                    all_stats = team.get("all") or {}
                    goals = all_stats.get("goals") or {}
                    rows.append({
                        "idTeam": (team.get("team") or {}).get("id"),
                        "intRank": team.get("rank"),
                        "intPlayed": all_stats.get("played"),
                        "intWin": all_stats.get("win"),
                        "intDraw": all_stats.get("draw"),
                        "intLoss": all_stats.get("lose"),
                        "intGoalsFor": goals.get("for"),
                        "intGoalsAgainst": goals.get("against"),
                        "intPoints": team.get("points"),
                        "strForm": team.get("form"),
                        "strSeason": str(season),
                    })
        return rows


paid_football_api = PaidFootballAPI()
