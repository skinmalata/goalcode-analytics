from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class Capability(StrEnum):
    COUNTRIES = "countries"
    COMPETITIONS = "competitions"
    SEASONS = "seasons"
    TEAMS = "teams"
    FIXTURES = "fixtures"
    FIXTURE_STATISTICS = "fixture_statistics"
    HISTORICAL_RESULTS = "historical_results"
    H2H = "h2h"
    STANDINGS = "standings"
    ODDS = "odds"


class UnsupportedCapabilityError(NotImplementedError):
    pass


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProviderCountry:
    external_id: str
    name: str
    code: str | None = None


@dataclass(frozen=True)
class ProviderCompetition:
    external_id: str
    name: str
    country_external_id: str | None = None
    short_name: str | None = None
    competition_type: str = "league"


@dataclass(frozen=True)
class ProviderSeason:
    external_id: str
    competition_external_id: str
    name: str
    year: int
    start_date: str | None = None
    end_date: str | None = None
    is_current: bool = False


@dataclass(frozen=True)
class ProviderTeam:
    external_id: str
    name: str
    country_external_id: str | None = None
    short_name: str | None = None
    logo_url: str | None = None


@dataclass(frozen=True)
class ProviderFixture:
    external_id: str
    competition_external_id: str
    season_external_id: str | None
    home_team_external_id: str
    away_team_external_id: str
    kickoff_at: str
    status: str
    home_score: int | None = None
    away_score: int | None = None
    half_time_home_score: int | None = None
    half_time_away_score: int | None = None
    round: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderFixtureStatistic:
    fixture_external_id: str
    team_external_id: str
    period: str = "fulltime"
    possession: float | None = None
    shots: int | None = None
    shots_on_target: int | None = None
    corners: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    fouls: int | None = None


@dataclass(frozen=True)
class ProviderOdds:
    fixture_external_id: str
    market: str
    selection: str
    odds: float
    bookmaker: str
    captured_at: str


CANONICAL_STATUSES = {
    "scheduled": "scheduled", "ns": "scheduled", "not started": "scheduled", "upcoming": "scheduled",
    "live": "live", "inplay": "live", "1h": "live", "2h": "live", "ht": "live", "et": "live", "p": "live",
    "finished": "finished", "ft": "finished", "aet": "finished", "after extra time": "finished", "won": "finished",
    "postponed": "postponed", "postp": "postponed",
    "cancelled": "cancelled", "canceled": "cancelled", "canc": "cancelled",
    "abandoned": "abandoned", "abd": "abandoned",
    "suspended": "postponed", "interrupted": "postponed",
}


def normalise_status(status: str | None) -> str:
    return CANONICAL_STATUSES.get(str(status or "").strip().lower(), "unknown")


def parse_utc(value: str | None) -> str | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    return datetime.fromisoformat(text).astimezone().isoformat()


class FootballProvider(ABC):
    slug: str
    name: str
    capabilities: frozenset[Capability]

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities

    def _require(self, capability: Capability) -> None:
        if not self.supports(capability):
            raise UnsupportedCapabilityError(f"{self.name} does not support {capability.value}")

    @abstractmethod
    async def get_countries(self) -> list[ProviderCountry]: ...

    @abstractmethod
    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]: ...

    @abstractmethod
    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]: ...

    @abstractmethod
    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]: ...

    @abstractmethod
    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        competition_external_id: str | None = None,
        season_external_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[ProviderFixture]: ...

    async def get_fixture_statistics(self, fixture_external_id: str) -> list[ProviderFixtureStatistic]:
        self._require(Capability.FIXTURE_STATISTICS)
        raise NotImplementedError

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        self._require(Capability.HISTORICAL_RESULTS)
        raise NotImplementedError

    async def get_h2h(self, home_team_external_id: str, away_team_external_id: str) -> list[ProviderFixture]:
        self._require(Capability.H2H)
        raise NotImplementedError

    async def get_standings(self, competition_external_id: str, season_external_id: str | None = None) -> list[dict[str, Any]]:
        self._require(Capability.STANDINGS)
        raise NotImplementedError

    async def get_odds(self, fixture_external_id: str) -> list[ProviderOdds]:
        self._require(Capability.ODDS)
        raise NotImplementedError
