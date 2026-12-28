from __future__ import annotations

from typing import Any

from app.providers.api_football import _as_int
from app.providers.base import (
    Capability,
    FootballProvider,
    ProviderCompetition,
    ProviderFixture,
    ProviderSeason,
    ProviderTeam,
    normalise_status,
)
from app.providers.http_client import ResilientHttpClient


class FootballDataOrgProvider(FootballProvider):
    slug = "football-data-org"
    name = "Football-Data.org"
    capabilities = frozenset({
        Capability.COMPETITIONS, Capability.SEASONS, Capability.TEAMS,
        Capability.FIXTURES, Capability.HISTORICAL_RESULTS, Capability.STANDINGS,
    })

    def __init__(self, api_key: str, *, transport: Any = None, requests_per_minute: int = 10) -> None:
        if not api_key:
            raise ValueError("FOOTBALL_DATA_API_KEY is required")
        self.http = ResilientHttpClient(
            "https://api.football-data.org/v4",
            headers={"X-Auth-Token": api_key},
            requests_per_minute=requests_per_minute,
            transport=transport,
        )

    async def close(self) -> None:
        await self.http.close()

    async def get_countries(self) -> list:
        self._require(Capability.COUNTRIES)
        return []

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        payload = await self.http.request_json("/competitions")
        return [
            ProviderCompetition(c["code"], c["name"], competition_type="cup" if c.get("plan") == "TIER_FOUR" else "league")
            for c in payload.get("competitions", [])
            if not country_external_id or str(c.get("area", {}).get("id")) == str(country_external_id)
        ]

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        payload = await self.http.request_json(f"/competitions/{competition_external_id}/seasons")
        return [
            ProviderSeason(str(s["startDate"][:4]), competition_external_id, f"{s['startDate'][:4]}/{s['endDate'][:4]}",
                           _as_int(s["startDate"][:4]) or 2026, s.get("startDate"), s.get("endDate"), bool(s.get("current")))
            for s in payload.get("seasons", [])
        ]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        params = {"season": season_external_id} if season_external_id else None
        payload = await self.http.request_json(f"/competitions/{competition_external_id}/teams", params)
        return [
            ProviderTeam(str(t["id"]), t["name"], logo_url=t.get("crest"))
            for t in payload.get("teams", [])
        ]

    @staticmethod
    def _parse_fixture(item: dict[str, Any]) -> ProviderFixture:
        score = item.get("score") or {}
        ft = score.get("fullTime") or {}
        ht = score.get("halfTime") or {}
        return ProviderFixture(
            external_id=str(item["id"]),
            competition_external_id=str((item.get("competition") or {}).get("code") or (item.get("competition") or {}).get("id")),
            season_external_id=str((item.get("season") or {}).get("startDate", "")[:4]) or None,
            home_team_external_id=str((item.get("homeTeam") or {}).get("id")),
            away_team_external_id=str((item.get("awayTeam") or {}).get("id")),
            kickoff_at=str(item.get("utcDate")),
            status=normalise_status(item.get("status")),
            home_score=_as_int(ft.get("home")),
            away_score=_as_int(ft.get("away")),
            half_time_home_score=_as_int(ht.get("home")),
            half_time_away_score=_as_int(ht.get("away")),
            round=item.get("matchday"),
            raw=item,
        )

    async def get_fixtures(self, *, date: str | None = None, competition_external_id: str | None = None,
                           season_external_id: str | None = None, from_date: str | None = None,
                           to_date: str | None = None) -> list[ProviderFixture]:
        params: dict[str, Any] = {}
        if date:
            params["dateFrom"] = f"{date}T00:00:00Z"
            params["dateTo"] = f"{date}T23:59:59Z"
        if from_date:
            params["dateFrom"] = from_date
        if to_date:
            params["dateTo"] = to_date
        if competition_external_id:
            path = f"/competitions/{competition_external_id}/matches"
            if season_external_id:
                params["season"] = season_external_id
        else:
            path = "/matches"
        payload = await self.http.request_json(path, params)
        return [self._parse_fixture(item) for item in payload.get("matches", [])]

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        return await self.get_fixtures(competition_external_id=competition_external_id, season_external_id=season_external_id)

    async def get_standings(self, competition_external_id: str, season_external_id: str | None = None) -> list[dict[str, Any]]:
        params = {"season": season_external_id} if season_external_id else None
        payload = await self.http.request_json(f"/competitions/{competition_external_id}/standings", params)
        return payload.get("standings", [])
