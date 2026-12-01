"""API-FOOTBALL Pro is the only live football data provider."""
from app.services.api_football_paid import paid_football_api, PaidProviderError
from app.services.paid_provider_check import check_paid_provider


class ActiveFootball:
    async def status(self) -> dict:
        paid = await check_paid_provider()
        return {
            "status": "ok" if paid["ready"] else "unavailable",
            "provider": "API-FOOTBALL",
            "mode": "paid" if paid["ready"] else "paid-unavailable",
            "paid_ready": paid["ready"],
            "reason": paid.get("reason"),
        }

    async def _require_paid(self):
        paid = await check_paid_provider()
        if not paid["ready"]:
            category = {
                "invalid_key": "auth", "missing_key": "auth",
                "rate_limited": "quota", "network_error": "network",
            }.get(paid.get("reason"), "provider")
            raise PaidProviderError(category)

    async def get_fixtures_today(self) -> list[dict]:
        await self._require_paid()
        return await paid_football_api.get_fixtures_today()

    async def get_fixture_by_id(self, fixture_id: int) -> dict:
        await self._require_paid()
        return await paid_football_api.get_fixture_by_id(fixture_id)

    @staticmethod
    def provider_for(fixture: dict):
        if fixture.get("source") != "api-football":
            raise PaidProviderError("provider")
        return paid_football_api


active_football = ActiveFootball()
