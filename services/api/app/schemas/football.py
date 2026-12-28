from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class CompetitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    short_name: str | None = None
    competition_type: str
    is_active: bool
    country_id: str | None = None


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    short_name: str | None = None
    logo_url: str | None = None


class FixtureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    external_id: str
    competition_id: str
    season_id: str | None = None
    home_team_id: str
    away_team_id: str
    kickoff_at: datetime
    status: str
    home_score: int | None = None
    away_score: int | None = None
    half_time_home_score: int | None = None
    half_time_away_score: int | None = None
    round: str | None = None
    home_team: TeamOut | None = None
    away_team: TeamOut | None = None
    competition: CompetitionOut | None = None


class FixtureStatisticOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    team_id: str
    period: str
    possession: float | None = None
    shots: int | None = None
    shots_on_target: int | None = None
    corners: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    fouls: int | None = None


class FixtureDetailOut(FixtureOut):
    statistics: list[FixtureStatisticOut] = Field(default_factory=list)


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    fixture_id: str
    home_score: int | None = None
    away_score: int | None = None
    half_time_home_score: int | None = None
    half_time_away_score: int | None = None
    status: str
    settled_at: datetime | None = None
