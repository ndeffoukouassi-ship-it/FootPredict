"""Historical free predictions must use only real prior matches, no same-day leakage."""
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from app.services.historical_results import canonical_team, history_from_csv
from app.services.prediction_engine import prediction_engine
from app.api.v1.predictions import get_prediction


def fixture():
    return {
        "league": {"id": 4351, "name": "Brazilian Serie A", "country": "Brazil"},
        "fixture": {"id": 2398551, "date": "2026-11-29T20:00:00+00:00", "status": {"short": "NS"}},
        "teams": {
            "home": {"id": 10, "name": "Atlético Mineiro"},
            "away": {"id": 20, "name": "Vasco da Gama"},
        },
        "goals": {"home": None, "away": None},
    }


def history_csv():
    rows = ["gw,date,time,home,away,ft_home,ft_away,ft_result,source"]
    for day in range(1, 13):
        rows.append(f"1,2026-10-{day:02d},20:00,Atlético-MG,Club A,{day % 3 + 1},1,H,espn")
        rows.append(f"1,2026-11-{day:02d},20:00,Club B,Vasco da Gama,0,{day % 2 + 1},A,espn")
    # A future or same-day score must never influence the forecast.
    rows.append("37,2026-11-29,21:00,Atlético-MG,Vasco da Gama,10,0,H,espn")
    rows.append("38,2026-12-03,20:00,Club B,Vasco da Gama,0,10,A,espn")
    return "\n".join(rows) + "\n"


class HistoricPredictionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.match = fixture()
        self.historical = history_from_csv(history_csv(), self.match)

    def test_alias_names_and_full_history(self):
        self.assertEqual(canonical_team("Atlético Mineiro"), canonical_team("Atlético-MG"))
        self.assertEqual(canonical_team("Grêmio"), "gremio")
        self.assertEqual(len(self.historical["home"]), 12)
        self.assertEqual(len(self.historical["away"]), 12)
        self.assertEqual(self.historical["total_results"], 24)

    def test_no_same_day_or_future_information_leakage(self):
        for row in self.historical["home"] + self.historical["away"]:
            self.assertLess(row["fixture"]["date"][:10], "2026-11-29")
            self.assertNotIn(10, row["goals"].values())

    def test_real_history_produces_full_probability_report(self):
        p = prediction_engine.predict(
            2398551, 10, 20, self.historical["home"], self.historical["away"]
        )
        self.assertEqual(p.analysis["sample_size"], 12)
        self.assertEqual(len(p.likely_scores), 5)
        self.assertAlmostEqual(p.home_win + p.draw + p.away_win, 1.0, places=2)
        self.assertGreater(p.over_15, 0)
        self.assertGreater(p.btts_yes, 0)

    async def test_prediction_route_uses_paid_history_only(self):
        paid_match = dict(self.match, source="api-football")
        async def history(team_id, last, before):
            return self.historical["home"] if team_id == 10 else self.historical["away"]
        with patch("app.api.v1.predictions.active_football.get_fixture_by_id",
                   new_callable=AsyncMock, return_value=paid_match), \
             patch("app.services.api_football_paid.paid_football_api.get_last_fixtures",
                   new_callable=AsyncMock, side_effect=history), \
             patch("app.services.api_football_paid.paid_football_api.get_head_to_head",
                   new_callable=AsyncMock, return_value=[]), \
             patch("app.services.api_football_paid.paid_football_api.get_injuries",
                   new_callable=AsyncMock, return_value=[]), \
             patch("app.services.historical_results.free_historical_results.for_fixture",
                   new_callable=AsyncMock) as free:
            prediction = await get_prediction(2398551)
        self.assertEqual(prediction.analysis["sample_size"], 12)
        self.assertEqual(prediction.analysis["history_source"], "API-FOOTBALL")
        self.assertEqual(len(prediction.likely_scores), 5)
        free.assert_not_called()

    async def test_completed_matches_get_no_prematch_prediction(self):
        ended = dict(fixture(), source="api-football")
        ended["fixture"]["status"]["short"] = "FT"
        with patch("app.api.v1.predictions.active_football.get_fixture_by_id",
                   new_callable=AsyncMock, return_value=ended):
            with self.assertRaises(HTTPException) as error:
                await get_prediction(2398551)
        self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
