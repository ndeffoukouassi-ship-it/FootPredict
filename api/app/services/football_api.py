"""Free TheSportsDB v1 adapter for the FootPredict fixture schema.

The shared public key 123 is documented by TheSportsDB. No API-FOOTBALL key
or paid API is contacted. Free v1 endpoints return very limited histories;
never invent unavailable head-to-head or injury data.
"""
import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class FootballProviderError(Exception):
    _messages = {
        "quota": "Le service gratuit TheSportsDB a atteint sa limite de requêtes. Réessayez plus tard.",
        "network": "Impossible de joindre TheSportsDB pour le moment. Réessayez plus tard.",
        "provider": "Les données de matchs TheSportsDB sont momentanément indisponibles.",
    }

    def __init__(self, category: str = "provider"):
        self.category = category
        super().__init__(self._messages.get(category, self._messages["provider"]))

    @property
    def http_status(self) -> int:
        return 429 if self.category == "quota" else 503


def _to_int(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "") else None
    except (ValueError, TypeError):
        return None


def _kickoff(raw: Dict[str, Any]) -> str:
    timestamp = raw.get("strTimestamp")
    if not timestamp:
        day = raw.get("dateEvent") or "1970-01-01"
        clock = raw.get("strTime") or "00:00:00"
        timestamp = f"{day}T{clock}"
    try:
        value = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError) as exc:
        raise ValueError("Horodatage de match TheSportsDB invalide") from exc


def normalize_event(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Map TheSportsDB events to the schema already used by FootPredict."""
    if not isinstance(raw, dict) or raw.get("strSport") not in ("Soccer", None):
        return None
    match_id = _to_int(raw.get("idEvent"))
    home_id = _to_int(raw.get("idHomeTeam"))
    away_id = _to_int(raw.get("idAwayTeam"))
    if not all((match_id, home_id, away_id, raw.get("strHomeTeam"), raw.get("strAwayTeam"))):
        return None
    home_goals = _to_int(raw.get("intHomeScore"))
    away_goals = _to_int(raw.get("intAwayScore"))
    status = raw.get("strStatus")
    if not status:
        status = "FT" if home_goals is not None and away_goals is not None else "NS"
    if str(raw.get("strPostponed") or "").lower() == "yes":
        status = "PST"
    return {
        "fixture": {"id": match_id, "date": _kickoff(raw), "status": {"short": str(status)}},
        "teams": {
            "home": {"id": home_id, "name": raw["strHomeTeam"], "logo": raw.get("strHomeTeamBadge")},
            "away": {"id": away_id, "name": raw["strAwayTeam"], "logo": raw.get("strAwayTeamBadge")},
        },
        "league": {
            "id": _to_int(raw.get("idLeague")) or 0,
            "name": raw.get("strLeague") or "Compétition inconnue",
            "country": raw.get("strCountry") or "Non renseigné",
        },
        "goals": {"home": home_goals, "away": away_goals},
    }


class FootballAPI:
    def __init__(self):
        self.base_url = settings.SPORTSDB_BASE_URL.rstrip("/")
        self._cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._locks: Dict[str, asyncio.Lock] = {}

    async def _request(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        params = params or {}
        key = endpoint + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached and cached[0] > now:
            return cached[1]

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self._cache.get(key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
            try:
                async with httpx.AsyncClient(timeout=22.0, follow_redirects=True) as client:
                    response = await client.get(f"{self.base_url}/{endpoint}", params=params)
                    response.raise_for_status()
                    data = response.json()
            except httpx.HTTPStatusError as exc:
                category = "quota" if exc.response.status_code == 429 else "provider"
                logger.warning("TheSportsDB HTTP error: category=%s endpoint=%s status=%d",
                               category, endpoint, exc.response.status_code)
                raise FootballProviderError(category) from exc
            except httpx.RequestError as exc:
                logger.warning("TheSportsDB network failure: endpoint=%s type=%s", endpoint, type(exc).__name__)
                raise FootballProviderError("network") from exc
            except ValueError as exc:
                raise FootballProviderError("provider") from exc

            if not isinstance(data, dict) or data.get("error"):
                raise FootballProviderError("provider")
            # Never cache failures. A 3-minute TTL reduces calls to the free API.
            ttl = 180 if endpoint == "eventsday.php" else 600
            if len(self._cache) >= 300:
                self._cache.clear()
                self._locks.clear()
            self._cache[key] = (time.monotonic() + ttl, data)
            return data

    async def get_fixtures_today(self) -> List[Dict[str, Any]]:
        day = datetime.now(ZoneInfo("Africa/Abidjan")).date().isoformat()
        data = await self._request("eventsday.php", {"d": day, "s": "Soccer"})
        return [event for raw in (data.get("events") or [])
                if (event := normalize_event(raw)) is not None]

    async def get_fixture_by_id(self, fixture_id: int) -> Dict[str, Any]:
        """Reuse the day's known fixtures; avoid one paid-style lookup per match.

        The public shared API key is rate-limited. The match list is fetched at
        most once per cache window, while individual predictions/analyses reuse
        its already normalized fixture details.
        """
        try:
            for event in await self.get_fixtures_today():
                if event["fixture"]["id"] == fixture_id:
                    return event
        except FootballProviderError as exc:
            # A previously loaded list remains useful briefly during quota
            # limits; do not use older-day data or invented event metadata.
            day = datetime.now(ZoneInfo("Africa/Abidjan")).date().isoformat()
            key = f"eventsday.php?d={day}&s=Soccer"
            cached = self._cache.get(key)
            if cached and time.monotonic() - cached[0] < 300:
                for raw in cached[1].get("events") or []:
                    event = normalize_event(raw)
                    if event and event["fixture"]["id"] == fixture_id:
                        return event
            raise exc
        # Handle direct links to past matches not in today's list.
        data = await self._request("lookupevent.php", {"id": fixture_id})
        for raw in data.get("events") or []:
            event = normalize_event(raw)
            if event and event["fixture"]["id"] == fixture_id:
                return event
        return {}

    async def get_last_fixtures(self, team_id: int, last: int = 10,
                                before: Optional[str] = None) -> List[Dict[str, Any]]:
        # TheSportsDB's free key usually returns only ONE recent HOME match.
        # Never infer additional matches or fabricate a form history.
        data = await self._request("eventslast.php", {"id": team_id})
        cutoff = datetime.fromisoformat(before.replace("Z", "+00:00")) if before else None
        completed: List[Dict[str, Any]] = []
        for raw in data.get("results") or []:
            event = normalize_event(raw)
            if not event or event["fixture"]["status"]["short"] != "FT":
                continue
            if event["goals"]["home"] is None or event["goals"]["away"] is None:
                continue
            event_time = datetime.fromisoformat(event["fixture"]["date"])
            if cutoff and event_time >= cutoff:
                continue
            completed.append(event)
        completed.sort(key=lambda event: event["fixture"]["date"], reverse=True)
        return completed[:last]

    async def get_head_to_head(self, team1_id: int, team2_id: int, last: int = 10) -> List[Dict]:
        # No unrestricted H2H feed in the free API.
        return []

    async def get_injuries(self, fixture_id: int) -> List[Dict]:
        # Injury records are unavailable on the free plan.
        return []

    async def get_league_standings(self, league_id: int, season: Optional[int] = None) -> List[Dict[str, Any]]:
        """Best-effort free top-five standings. The free tier does NOT give a full table."""
        if league_id <= 0:
            return []
        data = await self._request("lookuptable.php", {"l": league_id})
        rows = data.get("table")
        return rows if isinstance(rows, list) else []

    async def get_provider_status(self) -> Dict[str, str]:
        data = await self._request("lookupleague.php", {"id": 4328})
        if not data.get("leagues"):
            raise FootballProviderError("provider")
        return {"status": "ok", "provider": "TheSportsDB", "plan": "public-free-v1"}


football_api = FootballAPI()
