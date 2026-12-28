from __future__ import annotations

from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AccumulatorLegInput(BaseModel):
    prediction_id: UUID

    @field_validator("prediction_id", mode="after")
    @classmethod
    def as_string(cls, value: UUID) -> str:
        return str(value)


class AccumulatorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    prediction_ids: list[UUID] = Field(min_length=1, max_length=20)
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("prediction_ids", mode="after")
    @classmethod
    def unique_predictions(cls, value: list[UUID]) -> list[str]:
        result = [str(v) for v in value]
        if len(set(result)) != len(result):
            raise ValueError("Duplicate prediction_id in accumulator")
        return result


class AccumulatorLegOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    prediction_id: str
    fixture_id: str
    market: str
    selection: str
    probability: float
    fair_odds: float | None = None
    match_label: str | None = None


class AccumulatorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    status: str
    legs_count: int
    combined_probability: float | None = None
    independence_warning: bool
    notes: str | None = None
    created_at: datetime
    legs: list[AccumulatorLegOut] = Field(default_factory=list)


class BookingIntegrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    slug: str
    mode: str
    is_active: bool
    is_verified: bool
    config: dict


class BookingCodeCreate(BaseModel):
    code: str = Field(min_length=3, max_length=64)
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_code(self):
        if not any(ch.isalnum() for ch in self.code):
            raise ValueError("Booking code must contain alphanumeric characters")
        return self


class BookingCodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    code: str
    source: str
    is_verified: bool
    notes: str | None = None
    created_at: datetime
