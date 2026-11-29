"""Collect a LIMITED free TheSportsDB seasonal sample for offline testing.

Free v1 only returns a small subset per season/league; this is NOT suitable for
a 1,000-match validation. No paid football API and no private secret is used.

Example (from api/):
 python -m app.services.collect_history --league 4328 --season 2024-2025 --output history.json
"""
import argparse
import asyncio
import json
from pathlib import Path

from app.services.football_api import football_api, normalize_event


async def fetch_history(leagues, seasons):
    fixtures = {}
    for league, season in zip(leagues, seasons):
        season = f"{season}-{int(season) + 1}" if season.isdigit() and len(season) == 4 else season
        payload = await football_api._request("eventsseason.php", {"id": league, "s": season})
        events = payload.get("events") or []
        for raw in events:
            event = normalize_event(raw)
            if not event or event["fixture"]["status"]["short"] != "FT":
                continue
            goals = event["goals"]
            if goals["home"] is not None and goals["away"] is not None:
                fixtures[event["fixture"]["id"]] = event
        print(f"Ligue {league}, saison {season}: {len(events)} événements gratuits obtenus (couverture partielle)")
    return sorted(fixtures.values(), key=lambda x: (x["fixture"]["date"], x["fixture"]["id"]))


def main():
    parser = argparse.ArgumentParser(description="Collecte limitée gratuite TheSportsDB")
    parser.add_argument("--league", action="append", type=int, required=True,
                        help="ID de ligue TheSportsDB, par ex. 4328 pour Premier League")
    parser.add_argument("--season", action="append", required=True,
                        help="Saison TheSportsDB, par ex. 2024-2025")
    parser.add_argument("--output", type=Path, default=Path("history.json"))
    args = parser.parse_args()
    if len(args.league) != len(args.season):
        parser.error("Chaque --league doit avoir une --season correspondante.")
    rows = asyncio.run(fetch_history(args.league, args.season))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} matchs terminés enregistrés. Historique incomplet : ne pas en déduire une fiabilité statistique.")


if __name__ == "__main__":
    main()
