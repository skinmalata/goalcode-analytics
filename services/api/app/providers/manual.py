from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.providers.base import (
    Capability,
    FootballProvider,
    ProviderCompetition,
    ProviderCountry,
    ProviderFixture,
    ProviderFixtureStatistic,
    ProviderSeason,
    ProviderTeam,
    normalise_status,
)


class _NoopHttpClient:
    @property
    def base_url(self) -> str:
        return ""

    @asynccontextmanager
    async def client(self):
        yield self


class ManualProvider(FootballProvider):
    slug = "manual"
    name = "Manual local data"
    capabilities = frozenset(
        {
            Capability.COUNTRIES,
            Capability.COMPETITIONS,
            Capability.SEASONS,
            Capability.TEAMS,
            Capability.FIXTURES,
            Capability.FIXTURE_STATISTICS,
            Capability.HISTORICAL_RESULTS,
            Capability.H2H,
        }
    )

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path or settings.manual_data_file)
        self.http = _NoopHttpClient()

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _fixtures(self) -> list[ProviderFixture]:
        items: list[ProviderFixture] = []
        for raw in self._load().get("fixtures", []):
            if not isinstance(raw, dict):
                continue
            status = normalise_status(raw.get("status")) if raw.get("status") else "scheduled"
            items.append(
                ProviderFixture(
                    external_id=str(raw["external_id"]),
                    competition_external_id=str(raw["competition_external_id"]),
                    season_external_id=str(raw["season_external_id"]) if raw.get("season_external_id") else None,
                    home_team_external_id=str(raw["home_team_external_id"]),
                    away_team_external_id=str(raw["away_team_external_id"]),
                    kickoff_at=str(raw["kickoff_at"]),
                    status=status,
                    home_score=raw.get("home_score"),
                    away_score=raw.get("away_score"),
                    half_time_home_score=raw.get("half_time_home_score"),
                    half_time_away_score=raw.get("half_time_away_score"),
                    round=raw.get("round"),
                    raw=raw,
                )
            )
        return items

    async def get_countries(self) -> list[ProviderCountry]:
        return [ProviderCountry(**item) for item in self._load().get("countries", [])]

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        items = self._load().get("competitions", [])
        if country_external_id is not None:
            items = [item for item in items if item.get("country_external_id") == country_external_id]
        return [ProviderCompetition(**item) for item in items]

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        items = self._load().get("seasons", [])
        return [ProviderSeason(**item) for item in items if str(item.get("competition_external_id")) == str(competition_external_id)]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        items = self._load().get("teams", [])
        return [
            ProviderTeam(**{k: v for k, v in item.items() if k != "competition_external_id"})
            for item in items
            if str(item.get("competition_external_id")) == str(competition_external_id)
        ]

    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        competition_external_id: str | None = None,
        season_external_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[ProviderFixture]:
        items = self._fixtures()
        if date:
            items = [f for f in items if f.kickoff_at[:10] == date]
        if competition_external_id:
            items = [f for f in items if f.competition_external_id == str(competition_external_id)]
        if season_external_id:
            items = [f for f in items if f.season_external_id == str(season_external_id)]
        if from_date:
            items = [f for f in items if f.kickoff_at[:10] >= from_date]
        if to_date:
            items = [f for f in items if f.kickoff_at[:10] <= to_date]
        return items

    async def get_fixture_statistics(self, fixture_external_id: str) -> list[ProviderFixtureStatistic]:
        for fixture in self._fixtures():
            if fixture.external_id == str(fixture_external_id):
                return [ProviderFixtureStatistic(fixture_external_id=fixture.external_id, **item) for item in fixture.raw.get("statistics", [])]
        return []

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        items = await self.get_fixtures(competition_external_id=competition_external_id, season_external_id=season_external_id)
        return [f for f in items if f.status == "finished"]

    async def get_h2h(self, home_team_external_id: str, away_team_external_id: str) -> list[ProviderFixture]:
        pair = {str(home_team_external_id), str(away_team_external_id)}
        return [
            f
            for f in self._fixtures()
            if f.status == "finished" and {f.home_team_external_id, f.away_team_external_id} == pair
        ]
