from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid4())


class BasketballCompetition(Base):
    __tablename__ = "basketball_competitions"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class BasketballTeam(Base):
    __tablename__ = "basketball_teams"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    short_name: Mapped[str | None] = mapped_column(String, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class BasketballFixture(Base):
    __tablename__ = "basketball_fixtures"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    competition_id: Mapped[str] = mapped_column(ForeignKey("basketball_competitions.id", ondelete="CASCADE"))
    home_team_id: Mapped[str] = mapped_column(ForeignKey("basketball_teams.id", ondelete="CASCADE"))
    away_team_id: Mapped[str] = mapped_column(ForeignKey("basketball_teams.id", ondelete="CASCADE"))
    kickoff_at: Mapped[datetime] = mapped_column()
    status: Mapped[str] = mapped_column(String, default="scheduled")
    home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statistics_last_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class BasketballHeadToHead(Base):
    __tablename__ = "basketball_head_to_head"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    home_team_id: Mapped[str] = mapped_column(ForeignKey("basketball_teams.id", ondelete="CASCADE"))
    away_team_id: Mapped[str] = mapped_column(ForeignKey("basketball_teams.id", ondelete="CASCADE"))
    played_at: Mapped[datetime] = mapped_column()
    home_score: Mapped[int] = mapped_column(Integer)
    away_score: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, default="finished")
    source_provider_id: Mapped[str | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("home_team_id", "away_team_id", "played_at"),)


class BasketballPrediction(Base):
    __tablename__ = "basketball_predictions"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    fixture_id: Mapped[str] = mapped_column(ForeignKey("basketball_fixtures.id", ondelete="CASCADE"))
    model_version_id: Mapped[str] = mapped_column(String)
    market: Mapped[str] = mapped_column(String)
    selection: Mapped[str] = mapped_column(String)
    raw_probability: Mapped[float] = mapped_column(Float)
    calibrated_probability: Mapped[float] = mapped_column(Float)
    fair_odds: Mapped[float] = mapped_column(Float)
    selection_family: Mapped[str | None] = mapped_column(String, nullable=True)
    is_statistically_supported: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_sources: Mapped[list] = mapped_column(JSON, default=list)
    evidence_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence_label: Mapped[str] = mapped_column(String, default="low")
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    generated_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("fixture_id", "market", "model_version_id"),)


class StrategyGuard(Base):
    __tablename__ = "strategy_guards"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    sport: Mapped[str] = mapped_column(String, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    halted_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    pool_hours_max: Mapped[int] = mapped_column(Integer, default=48)
    max_picks_per_day: Mapped[int] = mapped_column(Integer, default=10)
    max_picks_per_fixture: Mapped[int] = mapped_column(Integer, default=2)
    target_odds_min: Mapped[float] = mapped_column(Float, default=3.0)
    target_odds_max: Mapped[float] = mapped_column(Float, default=5.0)
    max_p_value: Mapped[float] = mapped_column(Float, default=0.05)
    min_wilson_lower: Mapped[float] = mapped_column(Float, default=0.2)
    min_freshness_minutes: Mapped[int] = mapped_column(Integer, default=180)
    max_rolling_drawdown: Mapped[float] = mapped_column(Float, default=0.15)
    min_qualified_matches: Mapped[int] = mapped_column(Integer, default=3)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class StrategyRun(Base):
    __tablename__ = "strategy_runs"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    sport: Mapped[str] = mapped_column(String, default="all")
    pool_hours: Mapped[int] = mapped_column(Integer, default=48)
    pool_size: Mapped[int] = mapped_column(Integer, default=0)
    candidates_checked: Mapped[int] = mapped_column(Integer, default=0)
    picks_selected: Mapped[int] = mapped_column(Integer, default=0)
    guards_active: Mapped[bool] = mapped_column(Boolean, default=True)
    halted_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    rejection_ledger: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class StrategyPick(Base):
    __tablename__ = "strategy_picks"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    strategy_run_id: Mapped[str] = mapped_column(ForeignKey("strategy_runs.id", ondelete="CASCADE"))
    sport: Mapped[str] = mapped_column(String)
    fixture_id: Mapped[str] = mapped_column(String)
    market: Mapped[str] = mapped_column(String)
    selection: Mapped[str] = mapped_column(String)
    fair_odds: Mapped[float] = mapped_column(Float)
    selection_family: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_sources: Mapped[list] = mapped_column(JSON, default=list)
    evidence_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    rank: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
