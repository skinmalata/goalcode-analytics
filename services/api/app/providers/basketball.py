from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.providers.base import ProviderError, normalise_status
from app.providers.http_client import ResilientHttpClient


@dataclass(frozen=True)
class BasketballProviderFixture:
    external_id: str
    competition_external_id: str
    home_team_external_id: str
    away_team_external_id: str
    kickoff_at: str
    status: str
    home_score: int | None = None
    away_score: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BasketballTeamGame:
    fixture_external_id: str
    team_external_id: str
    opponent_external_id: str
    played_at: str
    points_for: int
    points_against: int
    is_home: bool


class BasketballProvider:
    slug = "api-football-basketball"
    name = "API-Football Basketball v1"

    def __init__(self, api_key: str, *, transport: Any = None, requests_per_minute: int = 30) -> None:
        self.http = ResilientHttpClient(
            "https://v1.basketball.api-sports.io",
            headers={"x-apisports-key": api_key},
            requests_per_minute=requests_per_minute,
            transport=transport,
        )

    async def close(self) -> None:
        await self.http.close()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        payload = await self.http.request_json(path, params)
        data = payload.get("response")
        if data is None:
            raise ProviderError(f"Unexpected basketball response shape from {path}")
        return data if isinstance(data, list) else [data]

    @staticmethod
    def _status(raw: dict[str, Any]) -> str:
        short = str(raw.get("status", {}).get("short", ""))
        if short in ("NS", "TBD", " PST "):
            return "scheduled"
        if short in ("FT", "AOT", "OT"):
            return "finished"
        return normalise_status(raw.get("status", {}).get("long"))

    @classmethod
    def _parse_game(cls, raw: dict[str, Any]) -> BasketballProviderFixture | None:
        teams = raw.get("teams") or {}
        scores = raw.get("scores") or {}
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        league = raw.get("league") or {}
        if not home.get("id") or not away.get("id") or not raw.get("date"):
            return None
        home_score = scores.get("home")
        away_score = scores.get("away")
        return BasketballProviderFixture(
            external_id=str(raw.get("id")),
            competition_external_id=str(league.get("id")),
            home_team_external_id=str(home["id"]),
            away_team_external_id=str(away["id"]),
            kickoff_at=str(raw["date"]),
            status=cls._status(raw),
            home_score=int(home_score) if home_score is not None else None,
            away_score=int(away_score) if away_score is not None else None,
            raw=raw,
        )

    async def get_competitions(self) -> list[dict[str, Any]]:
        rows = await self._get("leagues")
        return [{
            "external_id": str(r.get("id")),
            "name": str(r.get("name")),
            "country": (r.get("country") or {}).get("name"),
        } for r in rows if r.get("id") and r.get("name")]

    async def get_teams(self, competition_external_id: str, season: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"league": competition_external_id}
        if season:
            params["season"] = season
        rows = await self._get("teams", params)
        return [{
            "external_id": str((r.get("team") or {}).get("id")),
            "name": str((r.get("team") or {}).get("name")),
            "short_name": (r.get("team") or {}).get("code"),
            "logo_url": (r.get("team") or {}).get("logo"),
        } for r in rows if (r.get("team") or {}).get("id")]

    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
        competition_external_id: str | None = None,
    ) -> list[BasketballProviderFixture]:
        params: dict[str, Any] = {}
        if date:
            params["date"] = date
        elif from_date and to_date:
            params["from"] = from_date
            params["to"] = to_date
        else:
            today = datetime.now(timezone.utc).date()
            params["from"] = today.isoformat()
            params["to"] = (today + timedelta(days=2)).isoformat()
        if competition_external_id:
            params["league"] = competition_external_id
        rows = await self._get("games", params)
        return [p for r in rows if (p := self._parse_game(r)) is not None]

    async def get_h2h(self, home_team_external_id: str, away_team_external_id: str) -> list[BasketballProviderFixture]:
        rows = await self._get("games/h2h", {"h2h": f"{home_team_external_id}-{away_team_external_id}"})
        return [p for r in rows if (p := self._parse_game(r)) is not None and p.status == "finished"]

    async def get_recent_games(self, team_external_id: str, last: int = 20) -> list[BasketballTeamGame]:
        rows = await self._get("games", {"team": team_external_id, "last": last})
        games: list[BasketballTeamGame] = []
        for raw in rows:
            fixture = self._parse_game(raw)
            if fixture is None or fixture.status != "finished":
                continue
            if fixture.home_score is None or fixture.away_score is None:
                continue
            is_home = fixture.home_team_external_id == str(team_external_id)
            if not is_home and fixture.away_team_external_id != str(team_external_id):
                continue
            games.append(BasketballTeamGame(
                fixture_external_id=fixture.external_id,
                team_external_id=str(team_external_id),
                opponent_external_id=fixture.away_team_external_id if is_home else fixture.home_team_external_id,
                played_at=fixture.kickoff_at,
                points_for=fixture.home_score if is_home else fixture.away_score,
                points_against=fixture.away_score if is_home else fixture.home_score,
                is_home=is_home,
            ))
        return sorted(games, key=lambda g: g.played_at)
