from __future__ import annotations

from typing import Any

from app.providers.base import (
    Capability,
    FootballProvider,
    ProviderCompetition,
    ProviderCountry,
    ProviderFixture,
    ProviderFixtureStatistic,
    ProviderOdds,
    ProviderSeason,
    ProviderTeam,
    normalise_status,
)
from app.providers.http_client import ResilientHttpClient


def _as_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(str(value).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


class APIFootballProvider(FootballProvider):
    slug = "api-football"
    name = "API-Football"
    capabilities = frozenset(Capability)

    def __init__(self, api_key: str, *, transport: Any = None, requests_per_minute: int = 30) -> None:
        if not api_key:
            raise ValueError("API_FOOTBALL_KEY is required")
        self.http = ResilientHttpClient(
            "https://v3.football.api-sports.io",
            headers={"x-apisports-key": api_key},
            requests_per_minute=requests_per_minute,
            transport=transport,
        )

    async def close(self) -> None:
        await self.http.close()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        payload = await self.http.request_json(path, params)
        response = payload.get("response", [])
        return response if isinstance(response, list) else []

    async def get_countries(self) -> list[ProviderCountry]:
        return [
            ProviderCountry(str(item["country"]["id"]), item["country"]["name"], item["country"].get("code"))
            for item in await self._get("/countries")
            if isinstance(item.get("country"), dict)
        ]

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        params = {"country": country_external_id} if country_external_id else None
        result = []
        for item in await self._get("/leagues", params):
            league = item.get("league") or {}
            country = item.get("country") or {}
            result.append(ProviderCompetition(
                external_id=str(league.get("id")),
                name=league.get("name", ""),
                country_external_id=str(country["id"]) if country.get("id") is not None else None,
                short_name=league.get("name"),
                competition_type=str(league.get("type", "league")).lower(),
            ))
        return result

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        result = []
        for item in await self._get("/leagues/seasons", {"league": competition_external_id}):
            year = _as_int(item)
            if year is None:
                continue
            result.append(ProviderSeason(str(year), competition_external_id, str(year), year, is_current=False))
        return result

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        params = {"league": competition_external_id}
        if season_external_id:
            params["season"] = season_external_id
        return [
            ProviderTeam(
                str(item["team"]["id"]), item["team"]["name"],
                logo_url=item["team"].get("logo"),
            )
            for item in await self._get("/teams", params)
            if isinstance(item.get("team"), dict)
        ]

    @staticmethod
    def _parse_fixture(item: dict[str, Any]) -> ProviderFixture:
        fixture = item.get("fixture") or {}
        league = item.get("league") or {}
        teams = item.get("teams") or {}
        goals = item.get("goals") or {}
        score = item.get("score") or {}
        ht = score.get("halftime") or {}
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        return ProviderFixture(
            external_id=str(fixture.get("id")),
            competition_external_id=str(league.get("id")),
            season_external_id=str(league.get("season")) if league.get("season") is not None else None,
            home_team_external_id=str(home.get("id")),
            away_team_external_id=str(away.get("id")),
            kickoff_at=str(fixture.get("date")),
            status=normalise_status((fixture.get("status") or {}).get("short") or (fixture.get("status") or {}).get("long")),
            home_score=_as_int(goals.get("home")),
            away_score=_as_int(goals.get("away")),
            half_time_home_score=_as_int(ht.get("home")),
            half_time_away_score=_as_int(ht.get("away")),
            round=league.get("round"),
            raw=item,
        )

    async def get_fixtures(self, *, date: str | None = None, competition_external_id: str | None = None,
                           season_external_id: str | None = None, from_date: str | None = None,
                           to_date: str | None = None) -> list[ProviderFixture]:
        params: dict[str, Any] = {}
        if date:
            params["date"] = date
        if competition_external_id:
            params["league"] = competition_external_id
        if season_external_id:
            params["season"] = season_external_id
        if from_date:
            params["from"] = from_date
        if to_date:
            params["to"] = to_date
        return [self._parse_fixture(item) for item in await self._get("/fixtures", params)]

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        return await self.get_fixtures(competition_external_id=competition_external_id, season_external_id=season_external_id, to_date=None)

    async def get_h2h(self, home_team_external_id: str, away_team_external_id: str) -> list[ProviderFixture]:
        return [self._parse_fixture(item) for item in await self._get("/fixtures/h2h", {
            "h2h": f"{home_team_external_id}-{away_team_external_id}"
        })]

    async def get_fixture_statistics(self, fixture_external_id: str) -> list[ProviderFixtureStatistic]:
        stats_map: dict[str, dict[str, float | int | None]] = {}
        for item in await self._get("/fixtures/statistics", {"fixture": fixture_external_id}):
            team_id = str((item.get("team") or {}).get("id"))
            values = {s.get("type"): _as_float(s.get("value")) for s in item.get("statistics", []) if isinstance(s, dict)}
            stats_map[team_id] = values
        result = []
        for team_id, values in stats_map.items():
            result.append(ProviderFixtureStatistic(
                fixture_external_id=fixture_external_id,
                team_external_id=team_id,
                possession=values.get("Ball Possession"),
                shots=_as_int(values.get("Total Shots")),
                shots_on_target=_as_int(values.get("Shots on Goal")),
                corners=_as_int(values.get("Corner Kicks")),
                yellow_cards=_as_int(values.get("Yellow Cards")),
                red_cards=_as_int(values.get("Red Cards")),
                fouls=_as_int(values.get("Fouls")),
            ))
        return result

    async def get_standings(self, competition_external_id: str, season_external_id: str | None = None) -> list[dict[str, Any]]:
        params = {"league": competition_external_id}
        if season_external_id:
            params["season"] = season_external_id
        return await self._get("/standings", params)

    async def get_odds(self, fixture_external_id: str) -> list[ProviderOdds]:
        result = []
        for item in await self._get("/odds", {"fixture": fixture_external_id}):
            bookmaker = (item.get("bookmaker") or {}).get("name", "unknown")
            for bet in item.get("bets", []):
                market = (bet.get("market") or {}).get("name", "")
                for value in bet.get("values", []):
                    odds = _as_float(value.get("odd"))
                    if odds and odds > 1.0:
                        result.append(ProviderOdds(fixture_external_id, market, str(value.get("value")), odds, bookmaker, str(item.get("update")) or ""))
        return result
