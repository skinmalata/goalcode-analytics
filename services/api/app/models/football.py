from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Integer, String, Text, Uuid, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid4())


class DataProvider(Base):
    __tablename__ = "data_providers"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String, unique=True)
    slug: Mapped[str] = mapped_column(String, unique=True)
    base_url: Mapped[str] = mapped_column(String)
    api_key_env_var: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=30)
    freshness_threshold_minutes: Mapped[int] = mapped_column(Integer, default=180)
    capabilities: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class Country(Base):
    __tablename__ = "countries"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    code: Mapped[str | None] = mapped_column(String, nullable=True)
    flag_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class Competition(Base):
    __tablename__ = "competitions"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    country_id: Mapped[str | None] = mapped_column(ForeignKey("countries.id", ondelete="SET NULL"), nullable=True)
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    short_name: Mapped[str | None] = mapped_column(String, nullable=True)
    competition_type: Mapped[str] = mapped_column(String, default="league")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    logo_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class Season(Base):
    __tablename__ = "seasons"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id", ondelete="CASCADE"))
    provider_id: Mapped[str | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True)
    external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    name: Mapped[str] = mapped_column(String)
    year: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(Date, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("competition_id", "year"),)


class Venue(Base):
    __tablename__ = "venues"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    city: Mapped[str | None] = mapped_column(String, nullable=True)
    country_id: Mapped[str | None] = mapped_column(ForeignKey("countries.id", ondelete="SET NULL"), nullable=True)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    surface: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    country_id: Mapped[str | None] = mapped_column(ForeignKey("countries.id", ondelete="SET NULL"), nullable=True)
    venue_id: Mapped[str | None] = mapped_column(ForeignKey("venues.id", ondelete="SET NULL"), nullable=True)
    external_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    short_name: Mapped[str | None] = mapped_column(String, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class Fixture(Base):
    __tablename__ = "fixtures"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String)
    sport: Mapped[str] = mapped_column(String, default="football")
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id", ondelete="CASCADE"))
    season_id: Mapped[str | None] = mapped_column(ForeignKey("seasons.id", ondelete="SET NULL"), nullable=True)
    home_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    away_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    venue_id: Mapped[str | None] = mapped_column(ForeignKey("venues.id", ondelete="SET NULL"), nullable=True)
    kickoff_at: Mapped[datetime] = mapped_column()
    status: Mapped[str] = mapped_column(String, default="scheduled")
    status_short: Mapped[str | None] = mapped_column(String, nullable=True)
    round: Mapped[str | None] = mapped_column(String, nullable=True)
    matchday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    half_time_home_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    half_time_away_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    statistics_last_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    odds_last_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "external_id"),)


class TeamStatistic(Base):
    __tablename__ = "team_statistics"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    competition_id: Mapped[str | None] = mapped_column(ForeignKey("competitions.id", ondelete="SET NULL"), nullable=True)
    season_id: Mapped[str | None] = mapped_column(ForeignKey("seasons.id", ondelete="SET NULL"), nullable=True)
    scope: Mapped[str] = mapped_column(String, default="overall")
    window_matches: Mapped[int] = mapped_column(Integer, default=0)
    matches_played: Mapped[int] = mapped_column(Integer, default=0)
    wins: Mapped[int] = mapped_column(Integer, default=0)
    draws: Mapped[int] = mapped_column(Integer, default=0)
    losses: Mapped[int] = mapped_column(Integer, default=0)
    goals_for: Mapped[float] = mapped_column(Float, default=0)
    goals_against: Mapped[float] = mapped_column(Float, default=0)
    clean_sheets: Mapped[int] = mapped_column(Integer, default=0)
    failed_to_score: Mapped[int] = mapped_column(Integer, default=0)
    shots_for: Mapped[float | None] = mapped_column(Float, nullable=True)
    shots_against: Mapped[float | None] = mapped_column(Float, nullable=True)
    shots_on_target_for: Mapped[float | None] = mapped_column(Float, nullable=True)
    shots_on_target_against: Mapped[float | None] = mapped_column(Float, nullable=True)
    possession_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    corners_for: Mapped[float | None] = mapped_column(Float, nullable=True)
    corners_against: Mapped[float | None] = mapped_column(Float, nullable=True)
    cards_for: Mapped[float | None] = mapped_column(Float, nullable=True)
    cards_against: Mapped[float | None] = mapped_column(Float, nullable=True)
    xg_for: Mapped[float | None] = mapped_column(Float, nullable=True)
    xg_against: Mapped[float | None] = mapped_column(Float, nullable=True)
    as_of_date: Mapped[datetime] = mapped_column(Date, default=utcnow)
    computed_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("team_id", "competition_id", "season_id", "scope", "window_matches"),)


class FixtureStatistic(Base):
    __tablename__ = "fixture_statistics"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    fixture_id: Mapped[str] = mapped_column(ForeignKey("fixtures.id", ondelete="CASCADE"))
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String, default="fulltime")
    possession: Mapped[float | None] = mapped_column(Float, nullable=True)
    shots: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shots_on_target: Mapped[int | None] = mapped_column(Integer, nullable=True)
    corners: Mapped[int | None] = mapped_column(Integer, nullable=True)
    yellow_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    red_cards: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fouls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    offsides: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pass_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    xg: Mapped[float | None] = mapped_column(Float, nullable=True)
    saves: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("fixture_id", "team_id", "period"),)


class HeadToHead(Base):
    __tablename__ = "head_to_head"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    home_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    away_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"))
    competition_id: Mapped[str | None] = mapped_column(ForeignKey("competitions.id", ondelete="SET NULL"), nullable=True)
    played_at: Mapped[datetime] = mapped_column()
    home_score: Mapped[int] = mapped_column(Integer)
    away_score: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String, default="finished")
    source_provider_id: Mapped[str | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("home_team_id", "away_team_id", "played_at"),)


class OddsSnapshot(Base):
    __tablename__ = "odds_snapshots"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    fixture_id: Mapped[str] = mapped_column(ForeignKey("fixtures.id", ondelete="CASCADE"))
    market: Mapped[str] = mapped_column(String)
    selection: Mapped[str] = mapped_column(String)
    odds: Mapped[float] = mapped_column(Float)
    bookmaker: Mapped[str] = mapped_column(String, default="unknown")
    captured_at: Mapped[datetime] = mapped_column(default=utcnow)
    source_provider_id: Mapped[str | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True)
    __table_args__ = (UniqueConstraint("fixture_id", "market", "selection", "bookmaker", "captured_at"),)


class ProviderSyncLog(Base):
    __tablename__ = "provider_sync_logs"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    job_name: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    records_processed: Mapped[int] = mapped_column(Integer, default=0)
    records_created: Mapped[int] = mapped_column(Integer, default=0)
    records_updated: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(nullable=True)
    meta: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ProviderPayload(Base):
    __tablename__ = "provider_payloads"
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(String)
    external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    response_hash: Mapped[str] = mapped_column(String)
    received_at: Mapped[datetime] = mapped_column(default=utcnow)
    __table_args__ = (UniqueConstraint("provider_id", "endpoint", "external_id"),)
