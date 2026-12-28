from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class DashboardOut(BaseModel):
    fixtures_total: int
    upcoming_fixtures: int
    published_predictions: int
    graded_predictions: int
    active_providers: list[str]
    emergency_pause: bool
    jobs: list[dict] = Field(default_factory=list)
    recent_alerts: list[dict] = Field(default_factory=list)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    job_type: str
    enabled: bool
    schedule_cron: str | None = None
    interval_minutes: int
    last_run_at: datetime | None = None
    consecutive_failures: int = 0


class SettingsPatch(BaseModel):
    emergency_pause: bool | None = None
    auto_publish_predictions: bool | None = None
    prediction_min_probability: float | None = Field(default=None, ge=0.05, le=0.99)
    prediction_max_selections_per_fixture: int | None = Field(default=None, ge=1, le=20)
    target_odds_min: float | None = Field(default=None, ge=1.5, le=8.0)
    target_odds_max: float | None = Field(default=None, ge=2.0, le=12.0)
    ingestion_enabled: bool | None = None
    predictions_enabled: bool | None = None
    grading_enabled: bool | None = None


class ProviderConfigOut(BaseModel):
    slug: str
    name: str
    base_url: str
    is_active: bool
    credentials_configured: bool
    api_key_env_var: str
    capabilities: list[str]
    freshness_threshold_minutes: int
    rate_limit_per_minute: int
