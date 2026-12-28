from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class PredictionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    fixture_id: str
    model_version_id: str
    market: str
    selection: str
    raw_probability: float
    calibrated_probability: float
    fair_odds: float
    selection_family: str | None = None
    is_statistically_supported: bool = False
    evidence_sources: list[str] = Field(default_factory=list)
    evidence_detail: dict = Field(default_factory=dict)
    confidence_label: str
    confidence_score: float | None = None
    is_published: bool
    published_at: datetime | None = None
    generated_at: datetime
    fixture: dict | None = None


class PredictionFeatureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    fixture_id: str
    model_version_id: str
    feature_set: dict
    computed_at: datetime


class MarketOut(BaseModel):
    market_id: str
    label: str
    category: str
    model_family: str
    required_data: list[str]


class PerformanceSummary(BaseModel):
    total_graded: int = 0
    wins: int = 0
    losses: int = 0
    voids: int = 0
    accuracy: float | None = None
    hypothetical_roi: float | None = None
    by_market: list[dict] = Field(default_factory=list)
    by_competition: list[dict] = Field(default_factory=list)
    monthly_trends: list[dict] = Field(default_factory=list)


class PredictionResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    prediction_id: str
    match_result_id: str
    outcome: str
    odds_used: float | None = None
    profit_units: float
    settled_at: datetime
    prediction: PredictionOut | None = None


class PublishRequest(BaseModel):
    prediction_ids: list[str] = Field(min_length=1, max_length=500)

    @field_validator("prediction_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("prediction_ids must not contain duplicates")
        return value
