from __future__ import annotations

from datetime import datetime
from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Paginated(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    status: str
    environment: str
    database: str
    version: str = "1.0.0"
    timestamp: datetime


class AuditEntry(ORMModel):
    id: str
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    details: dict = Field(default_factory=dict)
    created_at: datetime
