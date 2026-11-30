"""No paid credentials are used in tests or exposed by the readiness response."""
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from app.services.paid_provider_check import parse_status, check_paid_provider, normalize_copied_key


class PaidProviderTests(unittest.IsolatedAsyncioTestCase):
    def test_normalize_header_assignment_and_quotes(self):
        self.assertEqual(normalize_copied_key("  abcdef012345  "), ("abcdef012345", "plain"))
        self.assertEqual(normalize_copied_key('API_FOOTBALL_KEY="abcdef012345"'), ("abcdef012345", "assignment"))
        self.assertEqual(normalize_copied_key("x-apisports-key: 'abcdef012345'"), ("abcdef012345", "header"))
        self.assertEqual(normalize_copied_key(" abc def "), ("abc def", "unexpected_characters"))
        self.assertEqual(normalize_copied_key(""), ("", "empty"))

    def test_missing_key_error_from_provider(self):
        payload = {"get": "status", "errors": {"token": "Missing application key"},
                   "results": 0, "response": []}
        self.assertEqual(parse_status(200, payload), {"ready": False, "reason": "invalid_key"})

    def test_subscription_active(self):
        payload = {"get": "status", "errors": [], "response": {
            "account": {"firstname": "PRIVATE", "email": "PRIVATE"},
            "subscription": {"plan": "Pro", "active": True}}}
        self.assertEqual(parse_status(200, payload), {"ready": True, "reason": "active"})
        self.assertNotIn("PRIVATE", str(parse_status(200, payload)))

    def test_subscription_inactive(self):
        payload = {"get": "status", "errors": [], "response": {
            "subscription": {"plan": "Pro", "active": False}}}
        self.assertEqual(parse_status(200, payload)["reason"], "subscription_inactive")

    def test_rejects_unexpected_response(self):
        self.assertFalse(parse_status(200, {"response": {"subscription": {"active": True}}})["ready"])

    async def test_missing_render_key_makes_no_request(self):
        with patch.dict("os.environ", {}, clear=True):
            result = await check_paid_provider()
        self.assertEqual(result["reason"], "missing_key")

    async def test_mocked_check_strips_key_and_never_leaks_it(self):
        response = httpx.Response(200, json={
            "get": "status", "errors": [], "response": {"subscription": {"active": True}}
        }, request=httpx.Request("GET", "https://v3.football.api-sports.io/status"))
        fake = AsyncMock()
        fake.get.return_value = response
        fake.__aenter__.return_value = fake
        fake.__aexit__.return_value = None
        import app.services.paid_provider_check as check
        with patch.dict("os.environ", {"API_FOOTBALL_KEY": "  SECRET-VALUE  "}):
            with patch.object(check, "_cached", None), patch.object(check, "_cached_until", 0):
                with patch.object(check.httpx, "AsyncClient", return_value=fake):
                    result = await check_paid_provider()
        self.assertTrue(result["ready"])
        self.assertEqual(fake.get.call_args.kwargs["headers"]["x-apisports-key"], "SECRET-VALUE")
        self.assertNotIn("SECRET-VALUE", str(result))


if __name__ == "__main__":
    unittest.main()
