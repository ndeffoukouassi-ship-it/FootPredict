"""Configuration for the free, public TheSportsDB v1 provider."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "FootPredict API"
    API_V1_STR: str = "/api/v1"
    # TheSportsDB explicitly publishes the shared free key 123.
    SPORTSDB_BASE_URL: str = "https://www.thesportsdb.com/api/v1/json/123"
    REDIS_URL: str = "redis://localhost:6379"
    # Ignore obsolete API_FOOTBALL_KEY / API_FOOTBALL_BASE_URL environment entries.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
