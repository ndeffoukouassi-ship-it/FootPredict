import asyncio
from fastapi import APIRouter, HTTPException, Query
from typing import List, Optional
from app.services.football_api import FootballProviderError
from app.services.active_football import active_football
from app.services.historical_results import free_historical_results
from app.models.schemas import FixtureBasic, MatchAnalysis, FormInfo, TeamBasic, RecentTeamResult, LeagueStanding, InjuryInfo
from datetime import datetime
from app.services.prediction_engine import prediction_engine

router = APIRouter()


def _parse_fixture(raw: dict) -> FixtureBasic:
    fixture = raw["fixture"]
    teams = raw["teams"]
    league = raw["league"]
    goals = raw["goals"]

    return FixtureBasic(
        id=fixture["id"],
        date=datetime.fromisoformat(fixture["date"].replace("Z", "+00:00")),
        status=fixture["status"]["short"],
        home_team=TeamBasic(
            id=teams["home"]["id"],
            name=teams["home"]["name"],
            logo=teams["home"].get("logo")
        ),
        away_team=TeamBasic(
            id=teams["away"]["id"],
            name=teams["away"]["name"],
            logo=teams["away"].get("logo")
        ),
        league_name=league["name"],
        league_country=league["country"],
        provider="API-FOOTBALL" if raw.get("source") == "api-football" else "TheSportsDB",
        home_goals=goals["home"],
        away_goals=goals["away"]
    )



def _recent_results(rows: list, team_id: int) -> list[RecentTeamResult]:
    """Only report completed matches returned by the provider, never fill gaps."""
    output = []
    for match in rows:
        teams = match["teams"]
        is_home = teams["home"]["id"] == team_id
        if not is_home and teams["away"]["id"] != team_id:
            continue
        gf = match["goals"]["home" if is_home else "away"]
        ga = match["goals"]["away" if is_home else "home"]
        if gf is None or ga is None:
            continue
        output.append(RecentTeamResult(
            date=datetime.fromisoformat(match["fixture"]["date"].replace("Z", "+00:00")),
            opponent=teams["away" if is_home else "home"]["name"],
            at_home=is_home,
            goals_for=gf,
            goals_against=ga,
            result="V" if gf > ga else "N" if gf == ga else "D",
        ))
    return output


def _standing(rows: list, team_id: int) -> Optional[LeagueStanding]:
    """TheSportsDB free key exposes at most five positions, not the whole ranking."""
    for row in rows:
        if str(row.get("idTeam")) != str(team_id):
            continue
        try:
            return LeagueStanding(
                rank=int(row["intRank"]),
                played=int(row["intPlayed"]),
                won=int(row["intWin"]),
                drawn=int(row["intDraw"]),
                lost=int(row["intLoss"]),
                goals_for=int(row["intGoalsFor"]),
                goals_against=int(row["intGoalsAgainst"]),
                points=int(row["intPoints"]),
                form=row.get("strForm"),
                season=row.get("strSeason"),
                updated_at=row.get("dateUpdated"),
            )
        except (ValueError, TypeError, KeyError):
            return None
    return None


def _summarize_team(name: str, recent: list[RecentTeamResult],
                    standing: Optional[LeagueStanding]) -> list[str]:
    notes = []
    if standing is not None:
        notes.append(
            f"{name} : {standing.rank}e de son championnat, "
            f"{standing.points} points en {standing.played} matchs "
            f"({standing.won} victoires, {standing.drawn} nuls, "
            f"{standing.lost} défaites, {standing.goals_for} buts marqués, "
            f"{standing.goals_against} encaissés)."
        )
    if recent:
        last = recent[0]
        label = {"V": "victoire", "N": "nul", "D": "défaite"}[last.result]
        position = "à domicile" if last.at_home else "à l'extérieur"
        date = last.date.strftime("%d/%m/%Y")
        notes.append(
            f"Dernier match disponible de {name} : {label} "
            f"({last.goals_for}-{last.goals_against}) face à {last.opponent}, "
            f"{position}, le {date}."
        )
    else:
        notes.append(f"Aucun résultat récent exploitable fourni pour {name}.")
    return notes


@router.get("/today", response_model=List[FixtureBasic])
async def get_today_matches(
    league: Optional[int] = Query(None, description="ID de ligue (ex: 61 = Ligue 1)")
):
    try:
        raw_fixtures = await active_football.get_fixtures_today()
        
        fixtures = []
        for raw in raw_fixtures:
            if league and raw["league"]["id"] != league:
                continue
            fixtures.append(_parse_fixture(raw))
        
        return fixtures
    except FootballProviderError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail="Erreur interne lors du chargement des matchs.")


@router.get("/{fixture_id}", response_model=FixtureBasic)
async def get_fixture(fixture_id: int):
    try:
        raw = await active_football.get_fixture_by_id(fixture_id)
        if not raw:
            raise HTTPException(status_code=404, detail="Match non trouvé")
        return _parse_fixture(raw)
    except HTTPException:
        raise
    except FootballProviderError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail="Erreur interne dans l’analyse du match.")


@router.get("/{fixture_id}/analysis", response_model=MatchAnalysis)
async def get_match_analysis(fixture_id: int):
    try:
        raw = await active_football.get_fixture_by_id(fixture_id)
        if not raw:
            raise HTTPException(status_code=404, detail="Match non trouvé")

        fixture = _parse_fixture(raw)
        match_api = active_football.provider_for(raw)
        home_id = fixture.home_team.id
        away_id = fixture.away_team.id

        historical = await free_historical_results.for_fixture(raw)
        if historical is not None and min(len(historical["home"]), len(historical["away"])) >= 5:
            home_last, away_last = historical["home"], historical["away"]
            standings = historical["standings"]
        else:
            home_last, away_last = await asyncio.gather(
                match_api.get_last_fixtures(home_id, last=20, before=raw["fixture"]["date"]),
                match_api.get_last_fixtures(away_id, last=20, before=raw["fixture"]["date"]),
            )
            # Unavailable standings must not hide the rest of the factual analysis.
            try:
                standings = await match_api.get_league_standings(raw["league"]["id"], season=raw["league"].get("season"))
            except FootballProviderError:
                standings = []

        home_form = prediction_engine._team_stats(home_last, home_id)
        away_form = prediction_engine._team_stats(away_last, away_id)
        home_recent = _recent_results(home_last[:5], home_id)
        away_recent = _recent_results(away_last[:5], away_id)
        home_standing = _standing(standings, home_id)
        away_standing = _standing(standings, away_id)

        summary = (
            _summarize_team(fixture.home_team.name, home_recent, home_standing)
            + _summarize_team(fixture.away_team.name, away_recent, away_standing)
        )

        # Context and observed results are facts, not a forecast.
        if historical is not None and min(len(historical["home"]), len(historical["away"])) >= 5:
            notes = [
                "Source : open-matchday, résultats 2026 du championnat brésilien (usage non commercial, attribution requise).",
                "Classement calculé avec les résultats disponibles du CSV : ce n'est pas un classement officiel.",
                "Forme calculée sur les résultats antérieurs au jour du match, jamais sur des résultats futurs.",
                "Blessures et compositions non disponibles dans cette source gratuite.",
            ]
        elif raw.get("source") == "api-football":
            notes = [
                "Source : API-FOOTBALL Pro. Résultats antérieurs au coup d'envoi utilisés pour la forme.",
                "Les données de blessures dépendent de la couverture du fournisseur.",
                "Le pronostic est une estimation statistique, pas une garantie de résultat.",
            ]
        else:
            notes = [
                "Analyse factuelle basée sur les seuls résultats et classements accessibles gratuitement.",
                "Le classement gratuit est limité aux cinq premiers clubs des ligues couvertes.",
                "La recherche de résultats récents est généralement limitée à un match à domicile par équipe.",
                "Blessures et face-à-face non disponibles : ils ne sont pas pris en compte.",
            ]
        enough_matches = min(home_form["matches"], away_form["matches"]) >= 5
        if not enough_matches:
            summary.append(
                "Ces données ne suffisent pas pour identifier sérieusement un favori, "
                "proposer un score exact ou calculer des probabilités de paris."
            )

        injuries = []
        if raw.get("source") == "api-football":
            try:
                raw_injuries = await match_api.get_injuries(fixture_id)
                injuries = [
                    InjuryInfo(
                        player_name=(inj.get("player") or {}).get("name") or "Joueur non identifié",
                        player_id=(inj.get("player") or {}).get("id"),
                        type=inj.get("type"),
                        reason=inj.get("reason"),
                        importance="medium",
                    )
                    for inj in raw_injuries
                ]
            except FootballProviderError:
                notes.append("Données de blessures indisponibles pour cette rencontre.")

        return MatchAnalysis(
            fixture=fixture,
            home_form=FormInfo(score=round(home_form["form"], 3), matches=home_form["matches"]),
            away_form=FormInfo(score=round(away_form["form"], 3), matches=away_form["matches"]),
            injuries=injuries,
            notes=notes,
            home_recent=home_recent,
            away_recent=away_recent,
            home_standing=home_standing,
            away_standing=away_standing,
            data_quality="partial" if not enough_matches else "historical",
            analysis_summary=summary,
        )
    except HTTPException:
        raise
    except FootballProviderError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    except Exception as e:
        raise HTTPException(status_code=500, detail="Erreur interne dans l’analyse du match.")
