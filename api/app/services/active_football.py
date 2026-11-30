"""Automatic fail-safe switch: paid football feed only after validation.

The free feed is retained and used whenever the paid provider is not ready.
Provider-specific match details are never passed to the wrong vendor.
"""
import logging
from app.services.football_api import football_api as free_football_api, FootballProviderError
from app.services.api_football_paid import paid_football_api, PaidProviderError
from app.services.paid_provider_check import check_paid_provider

logger = logging.getLogger(__name__)


class ActiveFootball:
    async def status(self) -> dict:
        paid = await check_paid_provider()
        return {
            "status": "ok",
            "provider": "API-FOOTBALL" if paid["ready"] else "TheSportsDB",
            "mode": "paid" if paid["ready"] else "free-fallback",
            "paid_ready": paid["ready"],
        }

    async def get_fixtures_today(self) -> list[dict]:
        paid = await check_paid_provider()
        if paid["ready"]:
            try:
                return await paid_football_api.get_fixtures_today()
            except PaidProviderError as exc:
                logger.warning("Paid fixtures unavailable, use free fallback: %s", exc.category)
        return await free_football_api.get_fixtures_today()

    async def get_fixture_by_id(self, fixture_id: int) -> dict:
        paid = await check_paid_provider()
        if paid["ready"]:
            try:
                result = await paid_football_api.get_fixture_by_id(fixture_id)
                if result:
                    return result
            except PaidProviderError as exc:
                logger.warning("Paid fixture unavailable, try free fallback: %s", exc.category)
        return await free_football_api.get_fixture_by_id(fixture_id)

    @staticmethod
    def provider_for(fixture: dict):
        return paid_football_api if fixture.get("source") == "api-football" else free_football_api


active_football = ActiveFootball()
