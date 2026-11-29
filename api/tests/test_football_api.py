"""Regressions for the public TheSportsDB adapter. No real key or network calls."""
import unittest
from unittest.mock import patch

import httpx

from app.services.football_api import FootballAPI, FootballProviderError, normalize_event


def sample_event(finished=False):
    return {
        "idEvent": "2494113",
        "strSport": "Soccer",
        "strTimestamp": "2026-11-29T12:00:00",
        "dateEvent": "2026-11-29",
        "strHomeTeam": "Everton",
        "strAwayTeam": "Liverpool",
        "idHomeTeam": "133615",
        "idAwayTeam": "133602",
        "idLeague": "4328",
        "strLeague": "English Premier League",
        "strCountry": "England",
        "strStatus": "FT" if finished else "NS",
        "intHomeScore": "1" if finished else None,
        "intAwayScore": "2" if finished else None,
    }


class FreeFootballTests(unittest.IsolatedAsyncioTestCase):
    async def run_mock(self, responder, callback):
        api = FootballAPI()
        client = httpx.AsyncClient(transport=httpx.MockTransport(responder))
        with patch("app.services.football_api.httpx.AsyncClient", return_value=client):
            return await callback(api)

    async def test_day_endpoint_uses_public_free_provider_no_paid_header(self):
        def responder(request):
            self.assertIn("www.thesportsdb.com", str(request.url))
            self.assertIn("/123/eventsday.php", str(request.url))
            self.assertNotIn("x-apisports-key", request.headers)
            return httpx.Response(200, json={"events": [sample_event()]})

        result = await self.run_mock(responder, lambda api: api.get_fixtures_today())
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["fixture"]["id"], 2494113)
        self.assertEqual(result[0]["teams"]["home"]["id"], 133615)
        self.assertEqual(result[0]["fixture"]["status"]["short"], "NS")

    async def test_event_lookup_and_goals(self):
        def responder(request):
            self.assertIn("eventsday.php", str(request.url))
            return httpx.Response(200, json={"events": [sample_event(finished=True)]})
        result = await self.run_mock(responder, lambda api: api.get_fixture_by_id(2494113))
        self.assertEqual(result["goals"], {"home": 1, "away": 2})
        self.assertEqual(result["fixture"]["status"]["short"], "FT")

    async def test_today_list_reused_by_predictions_without_extra_provider_calls(self):
        calls = []
        def responder(request):
            calls.append(request.url.path)
            self.assertIn("eventsday.php", str(request.url))
            return httpx.Response(200, json={"events": [sample_event()]})
        async def scenario(api):
            first = await api.get_fixtures_today()
            second = await api.get_fixture_by_id(2494113)
            third = await api.get_fixture_by_id(2494113)
            return first, second, third
        first, second, third = await self.run_mock(responder, scenario)
        self.assertEqual(len(calls), 1)
        self.assertEqual(first[0]["fixture"]["id"], second["fixture"]["id"])
        self.assertEqual(third["fixture"]["id"], 2494113)

    async def test_missing_events_returns_empty(self):
        result = await self.run_mock(
            lambda request: httpx.Response(200, json={"events": None}),
            lambda api: api.get_fixtures_today(),
        )
        self.assertEqual(result, [])

    async def test_sparse_free_history_does_not_invent_other_matches(self):
        def responder(request):
            self.assertIn("eventslast.php", str(request.url))
            return httpx.Response(200, json={"results": [sample_event(finished=True)]})
        result = await self.run_mock(
            responder,
            lambda api: api.get_last_fixtures(133615, last=20, before="2026-11-30T00:00:00+00:00"),
        )
        self.assertEqual(len(result), 1)
        result_before = await self.run_mock(
            responder,
            lambda api: api.get_last_fixtures(133615, last=20, before="2026-11-28T00:00:00+00:00"),
        )
        self.assertEqual(result_before, [])

    async def test_no_injuries_or_head_to_head_fabrication(self):
        api = FootballAPI()
        self.assertEqual(await api.get_injuries(1), [])
        self.assertEqual(await api.get_head_to_head(1, 2), [])

    async def test_http_429(self):
        with self.assertRaises(FootballProviderError) as caught:
            await self.run_mock(
                lambda request: httpx.Response(429),
                lambda api: api.get_fixture_by_id(1),
            )
        self.assertEqual(caught.exception.category, "quota")

    async def test_request_cache_prevents_repeated_free_api_calls(self):
        calls = []
        def responder(request):
            calls.append(1)
            return httpx.Response(200, json={"events": [sample_event()]})
        async def scenario(api):
            await api.get_fixtures_today()
            await api.get_fixtures_today()
        await self.run_mock(responder, scenario)
        self.assertEqual(len(calls), 1)

    def test_invalid_rows_are_skipped(self):
        self.assertIsNone(normalize_event({"strSport": "Baseball", "idEvent": "3"}))
        self.assertIsNone(normalize_event({"strSport": "Soccer"}))


if __name__ == "__main__":
    unittest.main()
