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
from app.providers.api_football import _as_float, _as_int


class SportmonksProvider(FootballProvider):
    slug = "sportmonks"
    name = "Sportmonks"
    capabilities = frozenset({
        Capability.COUNTRIES, Capability.COMPETITIONS, Capability.SEASONS,
        Capability.TEAMS, Capability.FIXTURES, Capability.FIXTURE_STATISTICS,
        Capability.HISTORICAL_RESULTS, Capability.STANDINGS, Capability.ODDS,
    })

    def __init__(self, api_key: str, *, transport: Any = None, requests_per_minute: int = 60) -> None:
        if not api_key:
            raise ValueError("SPORTMONKS_API_KEY is required")
        self.http = ResilientHttpClient(
            "https://api.sportmonks.com/v3/football",
            requests_per_minute=requests_per_minute,
            transport=transport,
        )
        self.api_key = api_key

    async def close(self) -> None:
        await self.http.close()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        request_params = {"api_token": self.api_key, "per_page": 50, **(params or {})}
        payload = await self.http.request_json(path, request_params)
        data = payload.get("data", [])
        return data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])

    async def get_countries(self) -> list[ProviderCountry]:
        return [ProviderCountry(str(c["id"]), c["name"], c.get("iso2") or c.get("iso3")) for c in await self._get("/countries")]

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        params = {"filters[country_id]": country_external_id} if country_external_id else None
        return [
            ProviderCompetition(str(c["id"]), c["name"], str(c.get("country_id")) if c.get("country_id") else None, c.get("short_name"))
            for c in await self._get("/leagues", params)
        ]

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        return [
            ProviderSeason(str(s["id"]), competition_external_id, s.get("name") or str(s.get("year")), _as_int(s.get("year")) or 2026,
                           s.get("start_date"), s.get("end_date"), bool(s.get("is_current")))
            for s in await self._get("/seasons", {"filters[league_id]": competition_external_id})
        ]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        params = {"filters[leagues]": competition_external_id}
        if season_external_id:
            params["filters[seasons]"] = season_external_id
        return [
            ProviderTeam(str(t["id"]), t["name"], str(t.get("country_id")) if t.get("country_id") else None, t.get("short_name"), t.get("logo_path"))
            for t in await self._get("/teams", params)
        ]

    @staticmethod
    def _parse_fixture(item: dict[str, Any]) -> ProviderFixture:
        scores = item.get("scores") or {}
        ft = next((s for s in scores if (s.get("description") or "").lower() in {"ft", "final", "after extra time", "aet"}), None) or {}
        ht = next((s for s in scores if "half" in (s.get("description") or "").lower()), None) or {}
        state = item.get("state") or {}
        return ProviderFixture(
            external_id=str(item["id"]),
            competition_external_id=str(item.get("league_id")),
            season_external_id=str(item["season_id"]) if item.get("season_id") else None,
            home_team_external_id=str((item.get("participants") or [{}])[0].get("id")) if item.get("participants") else "",
            away_team_external_id=str((item.get("participants") or [{}, {}])[1].get("id")) if len(item.get("participants") or []) > 1 else "",
            kickoff_at=str(item.get("starting_at")),
            status=normalise_status(state.get("short_name") or state.get("name")),
            home_score=_as_int(ft.get("score", {}).get("home") if isinstance(ft.get("score"), dict) else None),
            away_score=_as_int(ft.get("score", {}).get("away") if isinstance(ft.get("score"), dict) else None),
            half_time_home_score=_as_int(ht.get("score", {}).get("home") if isinstance(ht.get("score"), dict) else None),
            half_time_away_score=_as_int(ht.get("score", {}).get("away") if isinstance(ht.get("score"), dict) else None),
            raw=item,
        )

    async def get_fixtures(self, *, date: str | None = None, competition_external_id: str | None = None,
                           season_external_id: str | None = None, from_date: str | None = None,
                           to_date: str | None = None) -> list[ProviderFixture]:
        params: dict[str, Any] = {}
        if date:
            params["filters[date]"] = date
        if competition_external_id:
            params["filters[league_id]"] = competition_external_id
        if season_external_id:
            params["filters[season_id]"] = season_external_id
        if from_date:
            params["filters[starting_at][gte]"] = from_date
        if to_date:
            params["filters[starting_at][lte]"] = to_date
        return [self._parse_fixture(item) for item in await self._get("/fixtures", params)]

    async def get_historical_results(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderFixture]:
        return await self.get_fixtures(competition_external_id=competition_external_id, season_external_id=season_external_id)

    async def get_fixture_statistics(self, fixture_external_id: str) -> list[ProviderFixtureStatistic]:
        result = []
        for item in await self._get(f"/fixtures/{fixture_external_id}/statistics"):
            data = item.get("data") or []
            team_stats = next((entry for entry in data if entry.get("type_id") == 52), None) or (data[0] if data else {})
            result.append(ProviderFixtureStatistic(
                fixture_external_id=fixture_external_id,
                team_external_id=str(item.get("participant_id")),
                possession=_as_float(team_stats.get("possession")),
                shots=_as_int(team_stats.get("total_shots")),
                shots_on_target=_as_int(team_stats.get("shots_on_target")),
                corners=_as_int(team_stats.get("corners")),
                yellow_cards=_as_int(team_stats.get("yellowcards")),
                red_cards=_as_int(team_stats.get("redcards")),
            ))
        return result

    async def get_standings(self, competition_external_id: str, season_external_id: str | None = None) -> list[dict[str, Any]]:
        params = {"filters[season_id]": season_external_id} if season_external_id else None
        return await self._get(f"/standings/leagues/{competition_external_id}", params)

    async def get_odds(self, fixture_external_id: str) -> list[ProviderOdds]:
        result = []
        for item in await self._get("/odds", {"filters[fixture_id]": fixture_external_id}):
            market = (item.get("market_description") or item.get("name") or "").upper()
            odds = _as_float(item.get("odds"))
            if odds and odds > 1.0:
                result.append(ProviderOdds(fixture_external_id, market, str(item.get("label") or item.get("name")), odds,
                                           (item.get("bookmaker") or {}).get("name", "unknown"), str(item.get("updated_at") or "")))
        return result
