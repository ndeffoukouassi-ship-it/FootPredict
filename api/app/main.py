from fastapi import FastAPI
from fastapi.responses import JSONResponse
from app.services.football_api import FootballProviderError
from app.services.active_football import active_football
from app.services.paid_provider_check import check_paid_provider
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.v1.router import api_router
from app.core.redis import close_redis

app = FastAPI(title=settings.APP_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)

@app.on_event("shutdown")
async def shutdown():
    await close_redis()

@app.get("/health")
async def health():
    return {"status": "ok", "app": settings.APP_NAME}

@app.get("/health/provider")
async def provider_health():
    """Show the currently selected provider without exposing account secrets."""
    return await active_football.status()


@app.get("/health/paid-provider")
async def paid_provider_health():
    """Read-only safe authentication status for the exclusive paid provider."""
    return await check_paid_provider()
