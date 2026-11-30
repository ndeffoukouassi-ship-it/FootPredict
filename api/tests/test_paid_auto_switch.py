"""Safe paid-provider auto activation, no real secrets or external calls."""
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from app.services.api_football_paid import PaidFootballAPI, PaidProviderError
from app.services.active_football import ActiveFootball
from app.services.football_api import football_api as free_football_api
from app.services.api_football_paid import paid_football_api


def fixture(i=123, status="NS", day="2026-11-30T21:00:00+00:00", hg=None, ag=None):
    return {
        "fixture": {"id": i, "date": day, "status": {"short": status}},
        "teams": {
            "home": {"id": 11, "name": "Home Club"},
            "away": {"id": 22, "name": "Away Club"}
        },
        "league": {"id": 39, "name": "Premier League", "country": "England", "season": 2026},
        "goals": {"home": hg, "away": ag},
    }


class PaidFootballAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def _mock(self, handler, callback):
        api = PaidFootballAPI()
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch.dict("os.environ", {"API_FOOTBALL_KEY": "test-not-a-real-key"}):
            with patch("app.services.api_football_paid.httpx.AsyncClient", return_value=client):
                return await callback(api)

    async def test_paid_fixture_listing_uses_correct_api_and_secret_header(self):
        requests = []
        def handler(request):
            requests.append(request)
            self.assertEqual(request.headers["x-apisports-key"], "test-not-a-real-key")
            self.assertEqual(request.url.host, "v3.football.api-sports.io")
            return httpx.Response(200, json={"errors": [], "response": [fixture()]})

        rows = await self._mock(handler, lambda api: api.get_fixtures_today())
        self.assertEqual(rows[0]["source"], "api-football")
        self.assertEqual(rows[0]["fixture"]["id"], 123)
        self.assertEqual(len(requests), 1)

    async def test_last_matches_drop_results_on_or_after_kickoff(self):
        rows = [
            fixture(i=1, status="FT", day="2026-11-15T20:00:00+00:00", hg=2, ag=1),
            fixture(i=2, status="FT", day="2026-12-01T20:00:00+00:00", hg=3, ag=0),
            fixture(i=3, status="NS", day="2026-11-01T20:00:00+00:00")
        ]
        def handler(request):
            return httpx.Response(200, json={"errors": {}, "response": rows})

        history = await self._mock(handler, lambda api: api.get_last_fixtures(
            11, last=20, before="2026-11-30T21:00:00+00:00"))
        self.assertEqual([row["fixture"]["id"] for row in history], [1])

    async def test_paid_provider_auth_error_never_exposes_key(self):
        with self.assertRaises(PaidProviderError) as caught:
            await self._mock(lambda request: httpx.Response(
                200, json={"errors": {"token": "Error/Missing application key"}, "response": []}),
                lambda api: api.get_fixtures_today())
        self.assertEqual(caught.exception.category, "auth")
        self.assertNotIn("test-not-a-real-key", str(caught.exception))

    async def test_missing_key(self):
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(PaidProviderError) as caught:
                await PaidFootballAPI().get_fixtures_today()
        self.assertEqual(caught.exception.category, "auth")


class SafeSwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_paid_feed_when_confirmed(self):
        switched = ActiveFootball()
        with patch("app.services.active_football.check_paid_provider",
                   new_callable=AsyncMock, return_value={"ready": True}):
            with patch.object(paid_football_api, "get_fixtures_today",
                              new_callable=AsyncMock, return_value=[dict(fixture(), source="api-football")]):
                rows = await switched.get_fixtures_today()
        self.assertEqual(rows[0]["source"], "api-football")

    async def test_invalid_paid_key_uses_free_data_without_paid_requests(self):
        switched = ActiveFootball()
        with patch("app.services.active_football.check_paid_provider",
                   new_callable=AsyncMock, return_value={"ready": False}):
            with patch.object(free_football_api, "get_fixtures_today",
                              new_callable=AsyncMock, return_value=[fixture()]):
                with patch.object(paid_football_api, "get_fixtures_today",
                                  new_callable=AsyncMock) as paid:
                    rows = await switched.get_fixtures_today()
        self.assertEqual(len(rows), 1)
        paid.assert_not_called()

    async def test_paid_network_failure_falls_back_safely(self):
        switched = ActiveFootball()
        with patch("app.services.active_football.check_paid_provider",
                   new_callable=AsyncMock, return_value={"ready": True}):
            with patch.object(paid_football_api, "get_fixtures_today",
                              new_callable=AsyncMock, side_effect=PaidProviderError("network")):
                with patch.object(free_football_api, "get_fixtures_today",
                                  new_callable=AsyncMock, return_value=[fixture()]):
                    rows = await switched.get_fixtures_today()
        self.assertEqual(rows[0]["fixture"]["id"], 123)

    def test_provider_selection_is_fixture_specific(self):
        switched = ActiveFootball()
        self.assertIs(switched.provider_for(dict(fixture(), source="api-football")), paid_football_api)
        self.assertIs(switched.provider_for(fixture()), free_football_api)


if __name__ == "__main__":
    unittest.main()
