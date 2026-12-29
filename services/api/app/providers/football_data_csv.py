from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone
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
)
from app.providers.http_client import ResilientHttpClient

LEAGUES: dict[str, tuple[str, str]] = {
    "E0": ("Premier League", "England"),
    "E1": ("Championship", "England"),
    "E2": ("League One", "England"),
    "E3": ("League Two", "England"),
    "EC": ("National League", "England"),
    "D1": ("Bundesliga", "Germany"),
    "D2": ("2. Bundesliga", "Germany"),
    "I1": ("Serie A", "Italy"),
    "I2": ("Serie B", "Italy"),
    "SP1": ("La Liga", "Spain"),
    "SP2": ("Segunda Division", "Spain"),
    "F1": ("Ligue 1", "France"),
    "F2": ("Ligue 2", "France"),
    "N1": ("Eredivisie", "Netherlands"),
    "P1": ("Primeira Liga", "Portugal"),
    "B1": ("Pro League", "Belgium"),
    "T1": ("Super Lig", "Turkey"),
    "SC0": ("Premiership", "Scotland"),
}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "unknown"


def _season_year(season: str) -> int:
    return 2000 + int(season[:2])


class FootballDataCsvProvider(FootballProvider):
    slug = "football-data-csv"
    name = "Football-Data.co.uk CSV"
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

    def __init__(self, *, transport: Any = None) -> None:
        self.http = ResilientHttpClient(settings.history_csv_base_url, requests_per_minute=20, transport=transport)
        self.leagues = [x.strip() for x in settings.history_csv_leagues.split(",") if x.strip()]
        configured_seasons = [x.strip() for x in settings.history_csv_seasons.split(",") if x.strip()]
        self.seasons = configured_seasons or self._default_seasons()
        self._rows: list[tuple[str, str, dict[str, str]]] | None = None

    @staticmethod
    def _default_seasons() -> list[str]:
        """Use the current and previous European football seasons by default."""
        now = datetime.now(timezone.utc)
        start_year = now.year if now.month >= 8 else now.year - 1
        return [
            f"{start_year % 100:02d}{(start_year + 1) % 100:02d}",
            f"{(start_year - 1) % 100:02d}{start_year % 100:02d}",
        ]

    async def _load_rows(self) -> list[tuple[str, str, dict[str, str]]]:
        if self._rows is not None:
            return self._rows
        rows: list[tuple[str, str, dict[str, str]]] = []
        for season in self.seasons:
            for league in self.leagues:
                try:
                    text = await self.http.request_text(f"/mmz4281/{season}/{league}.csv")
                except Exception:
                    continue
                reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
                for raw in reader:
                    if raw.get("HomeTeam") and raw.get("AwayTeam") and raw.get("Date"):
                        rows.append((season, league, raw))
        if settings.history_csv_include_upcoming:
            try:
                text = await self.http.request_text("/fixtures.csv")
                reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
                for raw in reader:
                    league = (raw.get("Div") or "").strip()
                    if league and raw.get("HomeTeam") and raw.get("AwayTeam") and raw.get("Date"):
                        rows.append(("upcoming", league, raw))
            except Exception:
                pass
        self._rows = rows
        return rows

    def _team_id(self, name: str) -> str:
        return f"fdteam:{_slug(name)}"

    def _kickoff(self, raw: dict[str, str]) -> str:
        date_part = (raw.get("Date") or "").strip()
        time_part = (raw.get("Time") or "12:00").strip() or "12:00"
        try:
            return datetime.strptime(f"{date_part} {time_part}", "%d/%m/%Y %H:%M").replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            return datetime.strptime(date_part, "%d/%m/%Y").replace(tzinfo=timezone.utc).isoformat()

    @staticmethod
    def _int(raw: dict[str, str], key: str) -> int | None:
        try:
            return int(float(raw[key]))
        except (KeyError, TypeError, ValueError):
            return None

    def _fixture(self, season: str, league: str, raw: dict[str, str]) -> ProviderFixture:
        home = raw["HomeTeam"]
        away = raw["AwayTeam"]
        home_score = self._int(raw, "FTHG")
        away_score = self._int(raw, "FTAG")
        has_score = home_score is not None and away_score is not None
        status = "finished" if has_score else "scheduled"
        season_id = self.seasons[0] if season == "upcoming" and self.seasons else season
        external_season = "upcoming" if season == "upcoming" else season
        return ProviderFixture(
            external_id=f"fd:{league}:{external_season}:{_slug(home)}:{_slug(away)}:{raw['Date']}",
            competition_external_id=f"fd:{league}",
            season_external_id=f"fd:{league}:{season_id}",
            home_team_external_id=self._team_id(home),
            away_team_external_id=self._team_id(away),
            kickoff_at=self._kickoff(raw),
            status=status,
            home_score=home_score,
            away_score=away_score,
            half_time_home_score=self._int(raw, "HTHG"),
            half_time_away_score=self._int(raw, "HTAG"),
            raw=raw,
        )

    async def get_countries(self) -> list[ProviderCountry]:
        seen: dict[str, str] = {}
        for league in self.leagues:
            if league in LEAGUES:
                country = LEAGUES[league][1]
                seen.setdefault(_slug(country), country)
        return [ProviderCountry(external_id=key, name=name, code=name[:3].upper()) for key, name in seen.items()]

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        items: list[ProviderCompetition] = []
        for league in self.leagues:
            if league not in LEAGUES:
                continue
            name, country = LEAGUES[league]
            if country_external_id and country_external_id != _slug(country):
                continue
            items.append(
                ProviderCompetition(
                    external_id=f"fd:{league}",
                    name=name,
                    country_external_id=_slug(country),
                    short_name=league,
                    competition_type="league",
                )
            )
        return items

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        return [
            ProviderSeason(
                external_id=f"{competition_external_id}:{season}",
                competition_external_id=competition_external_id,
                name=f"{_season_year(season)}/{str(_season_year(season) + 1)[-2:]}",
                year=_season_year(season),
                is_current=index == 0,
            )
            for index, season in enumerate(self.seasons)
        ]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        seen: dict[str, str] = {}
        target_season = season_external_id.split(":")[-1] if season_external_id else None
        for season, league, raw in await self._load_rows():
            if competition_external_id != f"fd:{league}":
                continue
            if season_external_id and f"fd:{league}:{season}" != season_external_id:
                # include upcoming fixtures mapped to the current configured season
                if not (season == "upcoming" and target_season in self.seasons):
                    continue
            seen[self._team_id(raw["HomeTeam"])] = raw["HomeTeam"]
            seen[self._team_id(raw["AwayTeam"])] = raw["AwayTeam"]
        return [ProviderTeam(external_id=key, name=name) for key, name in seen.items()]

    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        competition_external_id: str | None = None,
        season_external_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[ProviderFixture]:
        items = [self._fixture(season, league, raw) for season, league, raw in await self._load_rows()]
        if competition_external_id:
            items = [f for f in items if f.competition_external_id == str(competition_external_id)]
        if season_external_id:
            items = [f for f in items if f.season_external_id == str(season_external_id)]
        if date:
            items = [f for f in items if f.kickoff_at[:10] == date]
        if from_date:
            items = [f for f in items if f.kickoff_at[:10] >= from_date]
        if to_date:
            items = [f for f in items if f.kickoff_at[:10] <= to_date]
        return items

    async def get_fixture_statistics(self, fixture_external_id: str) -> list[ProviderFixtureStatistic]:
        for season, league, raw in await self._load_rows():
            fixture = self._fixture(season, league, raw)
            if fixture.external_id != fixture_external_id:
                continue
            stats = []
            for prefix, team_external_id in (("H", fixture.home_team_external_id), ("A", fixture.away_team_external_id)):
                possession = self._int(raw, f"{prefix}P")
                stats.append(
                    ProviderFixtureStatistic(
                        fixture_external_id=fixture_external_id,
                        team_external_id=team_external_id,
                        period="fulltime",
                        possession=float(possession) if possession is not None else None,
                        shots=self._int(raw, f"{prefix}S"),
                        shots_on_target=self._int(raw, f"{prefix}ST"),
                        corners=self._int(raw, f"{prefix}C"),
                        yellow_cards=self._int(raw, f"{prefix}Y"),
                        red_cards=self._int(raw, f"{prefix}R"),
                        fouls=self._int(raw, f"{prefix}F"),
                    )
                )
            return stats
        return []

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        items = await self.get_fixtures(competition_external_id=competition_external_id, season_external_id=season_external_id)
        return [f for f in items if f.status == "finished"]

    async def get_h2h(self, home_team_external_id: str, away_team_external_id: str) -> list[ProviderFixture]:
        pair = {home_team_external_id, away_team_external_id}
        return [
            fixture
            for season, league, raw in await self._load_rows()
            for fixture in [self._fixture(season, league, raw)]
            if fixture.status == "finished" and {fixture.home_team_external_id, fixture.away_team_external_id} == pair
        ]
