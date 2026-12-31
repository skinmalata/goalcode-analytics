from __future__ import annotations

import sys
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[4]
PACKAGES = ROOT / "packages"
MAX_POOL_HORIZON_HOURS = 48
if str(PACKAGES) not in sys.path:
    sys.path.insert(0, str(PACKAGES))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    api_secret_key: str = ""
    database_url: str = ""
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    cors_origins: str = "http://localhost:3000,http://localhost:3001"
    rate_limit_per_minute: int = 120
    prediction_min_probability: float = 0.2
    prediction_max_selections_per_fixture: int = 6
    target_odds_min: float = 3.0
    target_odds_max: float = 5.0
    pool_horizon_hours: int = 48
    pool_refresh_minutes: int = 30
    min_qualified_matches: int = 3
    emergency_pause: bool = False
    auto_publish_predictions: bool = False
    scheduler_interval_minutes: int = 15
    run_scheduler_inline: bool = False
    public_builder_only: bool = True
    job_max_consecutive_failures: int = 3
    football_data_provider: str = "api-football"
    manual_data_file: str = "data/manual-data.json"
    sportybet_region: str = "ng"
    sportybet_api_base_url: str = "https://www.sportybet.com"
    sportybet_schedule_cache_bucket: str = "sportybet-schedule-cache"
    sportybet_schedule_cache_object: str = "upcoming/index.json"
    sportybet_seed_file: str = "data/sportybet-upcoming-index.json"
    history_csv_base_url: str = "https://www.football-data.co.uk"
    history_csv_leagues: str = "E0,E1,E2,E3,SC0,SC1,D1,D2,SP1,SP2,I1,I2,F1,F2,N1,B1,P1,T1,G1"
    # Empty means the current football season plus the prior season. This avoids
    # silently aging the historical sample after each season rolls over.
    history_csv_seasons: str = ""
    history_csv_include_upcoming: bool = True
    openfootball_base_url: str = "https://raw.githubusercontent.com/openfootball/football.json/master"
    openfootball_seasons: str = ""
    openfootball_leagues: str = "at.1,at.2,be.1,de.1,de.2,en.1,en.2,en.3,en.4,es.1,es.2,fr.1,fr.2,gr.1,it.1,it.2,nl.1,pt.1,sco.1,tr.1"
    sportscore_base_url: str = "https://sportscore.com"
    sportscore_enabled: bool = True
    api_football_key: str = ""
    sportmonks_api_key: str = ""
    football_data_api_key: str = ""

    @property
    def async_database_url(self) -> str:
        if self.database_url:
            return self.database_url.replace("postgresql://", "postgresql+asyncpg://")
        return "sqlite+aiosqlite:///:memory:"

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def provider_keys(self) -> dict[str, str]:
        return {
            "api-football": self.api_football_key,
            "sportmonks": self.sportmonks_api_key,
            "football-data-org": self.football_data_api_key,
        }


settings = Settings()
