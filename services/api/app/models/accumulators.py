from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.football import _uuid, utcnow


class Accumulator(Base):
    __tablename__ = "accumulators"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String, default="Untitled accumulator")
    status: Mapped[str] = mapped_column(String, default="draft")
    legs_count: Mapped[int] = mapped_column(Integer, default=0)
    combined_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    independence_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class AccumulatorLeg(Base):
    __tablename__ = "accumulator_legs"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    accumulator_id: Mapped[str] = mapped_column(ForeignKey("accumulators.id", ondelete="CASCADE"))
    prediction_id: Mapped[str] = mapped_column(ForeignKey("predictions.id", ondelete="CASCADE"))
    fixture_id: Mapped[str] = mapped_column(ForeignKey("fixtures.id", ondelete="CASCADE"))
    market: Mapped[str] = mapped_column(String)
    selection: Mapped[str] = mapped_column(String)
    probability: Mapped[float] = mapped_column(Float)
    fair_odds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("accumulator_id", "prediction_id"),)


class BookingIntegration(Base):
    __tablename__ = "booking_integrations"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String, unique=True)
    slug: Mapped[str] = mapped_column(String, unique=True)
    mode: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    docs_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class BookingRequest(Base):
    __tablename__ = "booking_requests"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    accumulator_id: Mapped[str | None] = mapped_column(ForeignKey("accumulators.id", ondelete="SET NULL"), nullable=True)
    integration_id: Mapped[str] = mapped_column(ForeignKey("booking_integrations.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String, default="draft")
    selections: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class BookingCode(Base):
    __tablename__ = "booking_codes"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    booking_request_id: Mapped[str] = mapped_column(ForeignKey("booking_requests.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String, default="user_entered")
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("booking_request_id", "code"),)
