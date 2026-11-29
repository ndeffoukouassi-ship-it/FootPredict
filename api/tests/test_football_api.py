"""API-Football authentication and rate-limit regression tests.

All HTTP interactions use MockTransport; real API credentials are never needed.
"""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("API_FOOTBALL_KEY", "unit-test-placeholder")

import httpx
from app.services.football_api import FootballAPI, FootballProviderError, classify_provider_error


class FootballProviderTests(unittest.IsolatedAsyncioTestCase):
    async def _exercise(self, responder):
        api = FootballAPI()
        client = httpx.AsyncClient(transport=httpx.MockTransport(responder))
        with patch("app.services.football_api.httpx.AsyncClient", return_value=client):
            return await api._request("fixtures", {"date": "2026-11-29"})

    async def test_invalid_key_envelope_is_detected_even_when_http_200(self):
        def responder(request):
            self.assertIn("x-apisports-key", request.headers)
            return httpx.Response(200, json={
                "errors": {"token": "Error/Missing application key"}, "results": 0, "response": []
            })
        with self.assertRaises(FootballProviderError) as caught:
            await self._exercise(responder)
        self.assertEqual(caught.exception.category, "auth")
        self.assertEqual(caught.exception.http_status, 503)
        self.assertNotIn("unit-test-placeholder", str(caught.exception))

    async def test_quota_rejection(self):
        def responder(request):
            return httpx.Response(200, json={"errors": {"requests": "quota exceeded"}})
        with self.assertRaises(FootballProviderError) as caught:
            await self._exercise(responder)
        self.assertEqual(caught.exception.category, "quota")
        self.assertEqual(caught.exception.http_status, 429)

    async def test_valid_fixtures(self):
        result = await self._exercise(lambda request: httpx.Response(200, json={
            "errors": {}, "results": 1, "response": [{"fixture": {"id": 123}}]
        }))
        self.assertEqual(result["response"][0]["fixture"]["id"], 123)

    def test_classifier(self):
        self.assertEqual(classify_provider_error({"token": "Missing application key"}), "auth")
        self.assertEqual(classify_provider_error({"requests": "Limit reached"}), "quota")


if __name__ == "__main__":
    unittest.main()
