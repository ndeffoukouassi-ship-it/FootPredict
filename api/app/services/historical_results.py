"""Non-commercial historical Brazilian Serie A results for FootPredict.

Source: open-matchday (https://github.com/oladeeayo/open-matchday),
reused with attribution for informational/non-commercial use only.
Upstream provider rights remain with their original owners. Do NOT use these
CSV files in a paid version of the app without an appropriate data licence.

Importantly, we exclude all matches played ON OR AFTER the fixture's UTC day
and all matches after the current UTC day, preventing score leakage.
"""
import asyncio
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import logging
import time
import unicodedata

import httpx

logger = logging.getLogger(__name__)

RESULTS_URL = (
    "https://raw.githubusercontent.com/oladeeayo/open-matchday/master/"
    "data/BRA_1_serie-a/results_2627.csv"
)
SUPPORTED_LEAGUE = 4351  # Brazilian Serie A in TheSportsDB
SOURCE_NAME = "open-matchday (résultats 2026 du championnat brésilien)"
HISTORY_LIMIT = 20

# No fuzzy guesses: list only known equivalent spellings across the two sources.
ALIASES = {
    "atletico mineiro": "atletico mg",
    "atletico mg": "atletico mg",
    "athletico paranaense": "athletico pr",
    "atletico paranaense": "athletico pr",
    "athletico pr": "athletico pr",
    "red bull bragantino": "red bull bragantino",
    "bragantino": "red bull bragantino",
    "gremio fbpa": "gremio",
    "gremio": "gremio",
}


def canonical_team(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name or "")
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = "".join(ch if ch.isalnum() else " " for ch in folded.lower())
    key = " ".join(folded.split())
    return ALIASES.get(key, key)


def _other_team_id(name: str) -> int:
    # Negative IDs cannot collide with positive TheSportsDB team IDs.
    digest = hashlib.sha256(canonical_team(name).encode("utf-8")).digest()
    return -int.from_bytes(digest[:6], "big") - 1


def _cutoff(fixture: dict) -> date:
    kickoff_date = date.fromisoformat(fixture["fixture"]["date"][:10])
    # Conservative: never use a same-day result, even if in a different timezone.
    return min(kickoff_date, datetime.now(timezone.utc).date())


def _parse_rows(csv_text: str, fixture: dict) -> list[dict]:
    cutoff = _cutoff(fixture)
    home_ref = fixture["teams"]["home"]
    away_ref = fixture["teams"]["away"]
    home_name = canonical_team(home_ref["name"])
    away_name = canonical_team(away_ref["name"])
    if not home_name or not away_name or home_name == away_name:
        return []

    ids = {home_name: home_ref["id"], away_name: away_ref["id"]}
    rows = []
    for row in csv.DictReader(io.StringIO(csv_text)):
        try:
            played = date.fromisoformat(row["date"])
            gf, ga = int(row["ft_home"]), int(row["ft_away"])
            home = canonical_team(row["home"])
            away = canonical_team(row["away"])
            if not home or not away or home == away:
                continue
            if played >= cutoff or gf < 0 or ga < 0 or gf > 30 or ga > 30:
                continue
            # Origin is a CSV result only, not the fixture currently being predicted.
            sort_key = (played.isoformat(), row.get("time", ""))
            rows.append({
                "sort_key": sort_key,
                "fixture": {
                    "date": played.isoformat() + "T00:00:00+00:00",
                    "status": {"short": "FT"},
                },
                "teams": {
                    "home": {"id": ids.get(home, _other_team_id(home)), "name": row["home"]},
                    "away": {"id": ids.get(away, _other_team_id(away)), "name": row["away"]},
                },
                "goals": {"home": gf, "away": ga},
                "canon_home": home, "canon_away": away,
            })
        except (ValueError, KeyError, TypeError):
            continue
    rows.sort(key=lambda r: r["sort_key"], reverse=True)
    return rows


def _standings(rows: list[dict], ids: dict[str, int]) -> list[dict]:
    table: dict[str, dict] = {}
    for row in rows:
        home, away = row["canon_home"], row["canon_away"]
        hg, ag = row["goals"]["home"], row["goals"]["away"]
        for key, gf, ga in ((home, hg, ag), (away, ag, hg)):
            record = table.setdefault(key, {
                "played": 0, "wins": 0, "draws": 0, "losses": 0,
                "gf": 0, "ga": 0, "points": 0,
            })
            record["played"] += 1
            record["gf"] += gf
            record["ga"] += ga
            record["wins" if gf > ga else "draws" if gf == ga else "losses"] += 1
            record["points"] += 3 if gf > ga else 1 if gf == ga else 0

    order = sorted(table.items(), key=lambda kv: (
        -kv[1]["points"], -(kv[1]["gf"] - kv[1]["ga"]), -kv[1]["gf"], kv[0],
    ))
    result = []
    for rank, (name, stats) in enumerate(order, 1):
        result.append({
            "idTeam": ids.get(name, _other_team_id(name)),
            "intRank": rank,
            "intPlayed": stats["played"],
            "intWin": stats["wins"],
            "intDraw": stats["draws"],
            "intLoss": stats["losses"],
            "intGoalsFor": stats["gf"],
            "intGoalsAgainst": stats["ga"],
            "intPoints": stats["points"],
            "strSeason": "2026",
        })
    return result


def history_from_csv(csv_text: str, fixture: dict) -> dict:
    rows = _parse_rows(csv_text, fixture)
    home = fixture["teams"]["home"]
    away = fixture["teams"]["away"]
    home_name = canonical_team(home["name"])
    away_name = canonical_team(away["name"])
    home_rows = [r for r in rows if home_name in (r["canon_home"], r["canon_away"])]
    away_rows = [r for r in rows if away_name in (r["canon_home"], r["canon_away"])]
    ids = {home_name: home["id"], away_name: away["id"]}
    # Return only public football fixture data in the existing engine format.
    def cleaned(match):
        return {"fixture": match["fixture"], "teams": match["teams"], "goals": match["goals"]}
    return {
        "home": [cleaned(r) for r in home_rows[:HISTORY_LIMIT]],
        "away": [cleaned(r) for r in away_rows[:HISTORY_LIMIT]],
        "standings": _standings(rows, ids),
        "source": SOURCE_NAME,
        "total_results": len(rows),
    }


class FreeHistoricalResults:
    def __init__(self):
        self._text: str | None = None
        self._expires: float = 0
        self._lock = asyncio.Lock()

    async def _fetch(self) -> str:
        if self._text and self._expires > time.monotonic():
            return self._text
        async with self._lock:
            if self._text and self._expires > time.monotonic():
                return self._text
            async with httpx.AsyncClient(timeout=22, follow_redirects=True) as client:
                response = await client.get(RESULTS_URL)
                response.raise_for_status()
                text = response.text
            if "date,home,away" not in text[:400] and "home,away,ft_home" not in text[:400]:
                raise ValueError("Unexpected historical CSV schema")
            self._text = text
            self._expires = time.monotonic() + 3600
            return text

    async def for_fixture(self, fixture: dict) -> dict | None:
        if int(fixture["league"].get("id") or 0) != SUPPORTED_LEAGUE:
            return None
        if fixture["fixture"]["date"][:4] != "2026":
            return None
        try:
            return history_from_csv(await self._fetch(), fixture)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Open-matchday history unavailable: type=%s", type(exc).__name__)
            return None


free_historical_results = FreeHistoricalResults()
