"""Factual paid match analysis tests: real values, empty data, and optional standings."""
import unittest
from unittest.mock import AsyncMock, patch
from app.api.v1.matches import get_match_analysis, _recent_results, _standing
from app.services.football_api import FootballProviderError


def fixture(fixture_id, home, away, home_goals=None, away_goals=None,
            date="2026-11-20T18:00:00+00:00", status="FT"):
    return {
        "fixture": {"id": fixture_id, "date": date, "status": {"short": status}},
        "teams": {
            "home": {"id": home[0], "name": home[1], "logo": None},
            "away": {"id": away[0], "name": away[1], "logo": None},
        },
        "league": {"id": 4328, "name": "Example league", "country": "England"},
        "goals": {"home": home_goals, "away": away_goals},
    }


class FactualAnalysisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.future = fixture(
            999, (101, "Home FC"), (202, "Away FC"),
            date="2026-11-29T20:00:00+00:00", status="NS",
        )
        self.future["source"] = "api-football"
        self.home_past = fixture(1, (101, "Home FC"), (303, "Team C"), 2, 1)
        self.away_past = fixture(2, (404, "Team D"), (202, "Away FC"), 0, 2)
        self.rows = [
            {"idTeam": "101", "intRank": "3", "intPlayed": "12", "intWin": "7",
             "intDraw": "3", "intLoss": "2", "intGoalsFor": "19",
             "intGoalsAgainst": "10", "intPoints": "24", "strForm": "WWLDW"},
            {"idTeam": "202", "intRank": "5", "intPlayed": "12", "intWin": "6",
             "intDraw": "3", "intLoss": "3", "intGoalsFor": "17",
             "intGoalsAgainst": "12", "intPoints": "21"},
        ]

    async def _run(self, standings):
        async def history(team_id, last, before):
            return [self.home_past] if team_id == 101 else [self.away_past]
        with patch("app.api.v1.matches.active_football.get_fixture_by_id",
                   new_callable=AsyncMock, return_value=self.future), \
             patch("app.services.api_football_paid.paid_football_api.get_last_fixtures",
                   new_callable=AsyncMock, side_effect=history), \
             patch("app.services.api_football_paid.paid_football_api.get_league_standings",
                   new_callable=AsyncMock, side_effect=standings), \
             patch("app.services.api_football_paid.paid_football_api.get_injuries",
                   new_callable=AsyncMock, return_value=[]):
            return await get_match_analysis(999)

    async def test_recent_results_and_rankings_are_factual(self):
        result = await self._run(lambda league, season=None: self.rows)
        self.assertEqual(result.home_recent[0].goals_for, 2)
        self.assertEqual(result.home_recent[0].opponent, "Team C")
        self.assertEqual(result.home_recent[0].result, "V")
        self.assertEqual(result.away_recent[0].goals_for, 2)
        self.assertEqual(result.away_recent[0].goals_against, 0)
        self.assertFalse(result.away_recent[0].at_home)
        self.assertEqual(result.home_standing.rank, 3)
        self.assertEqual(result.away_standing.rank, 5)
        self.assertEqual(result.data_quality, "partial")
        self.assertTrue(any("Dernier match disponible" in line for line in result.analysis_summary))
        self.assertTrue(any("ne suffisent pas" in line for line in result.analysis_summary))

    async def test_unavailable_standings_do_not_break_analysis(self):
        def error(league, season=None):
            raise FootballProviderError("provider")
        result = await self._run(error)
        self.assertIsNone(result.home_standing)
        self.assertTrue(result.home_recent)
        self.assertEqual(result.home_recent[0].result, "V")

    def test_missing_team_and_rank_not_in_free_table(self):
        self.assertIsNone(_standing(self.rows, 9999))
        self.assertEqual(_recent_results([self.home_past], 9999), [])


if __name__ == "__main__":
    unittest.main()
