from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

from app.core.config import settings
from app.providers.base import (
    Capability,
    FootballProvider,
    ProviderCompetition,
    ProviderCountry,
    ProviderFixture,
    ProviderOdds,
    ProviderSeason,
    ProviderTeam,
    ProviderError,
    normalise_status,
)
from app.providers.http_client import ResilientHttpClient

SPORT_ID = "sr:sport:1"
MARKET_IDS = "1,18,10,29,11,26,36,14,60100"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "unknown"


class SportyBetProvider(FootballProvider):
    slug = "sportybet"
    name = "SportyBet"
    capabilities = frozenset(
        {
            Capability.COUNTRIES,
            Capability.COMPETITIONS,
            Capability.SEASONS,
            Capability.TEAMS,
            Capability.FIXTURES,
            Capability.ODDS,
        }
    )

    def __init__(
        self,
        region: str | None = None,
        *,
        base_url: str | None = None,
        transport: Any = None,
    ) -> None:
        self.region = (region or settings.sportybet_region).lower()
        origin = (base_url or settings.sportybet_api_base_url).rstrip("/")
        self.http = ResilientHttpClient(
            origin,
            headers={
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9",
                "Origin": origin,
                "Referer": f"{origin}/{self.region}/sport/football",
                "Current-Country": self.region.upper(),
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            },
            requests_per_minute=12,
            transport=transport,
        )
        self._tournaments: list[dict[str, Any]] | None = None

    async def _load_tournaments(self, timeline: float = 48) -> list[dict[str, Any]]:
        if self._tournaments is not None:
            return self._tournaments
        path = f"/api/{self.region}/factsCenter/pcUpcomingEvents"
        tournaments: list[dict[str, Any]] = []
        total = 1
        page = 1
        while len(tournaments) < total and page <= 20:
            payload = await self.http.request_json(
                path,
                params={
                    "sportId": SPORT_ID,
                    "marketId": MARKET_IDS,
                    "pageSize": 100,
                    "pageNum": page,
                    "todayGames": "false",
                    "timeline": timeline,
                    "_t": int(time.time() * 1000),
                },
            )
            if payload.get("bizCode") != 10000:
                raise ProviderError(f"SportyBet returned bizCode {payload.get('bizCode')}")
            data = payload.get("data") or {}
            batch = data.get("tournaments") or []
            total = int(data.get("totalNum") or 0)
            if not batch:
                break
            tournaments.extend(batch)
            page += 1
        self._tournaments = tournaments
        return tournaments

    async def get_countries(self) -> list[ProviderCountry]:
        seen: dict[str, str] = {}
        for tournament in await self._load_tournaments():
            name = str(tournament.get("categoryName") or "Unknown")
            seen.setdefault(_slug(name), name)
        return [ProviderCountry(external_id=key, name=name, code=name[:3].upper()) for key, name in seen.items()]

    async def get_competitions(self, country_external_id: str | None = None) -> list[ProviderCompetition]:
        items: list[ProviderCompetition] = []
        for tournament in await self._load_tournaments():
            category = _slug(str(tournament.get("categoryName") or "Unknown"))
            if country_external_id is not None and category != country_external_id:
                continue
            items.append(
                ProviderCompetition(
                    external_id=str(tournament["id"]),
                    name=str(tournament.get("name") or tournament["id"]),
                    country_external_id=category,
                    competition_type="league",
                )
            )
        return items

    async def get_seasons(self, competition_external_id: str) -> list[ProviderSeason]:
        year = datetime.now(timezone.utc).year
        return [
            ProviderSeason(
                external_id=f"{competition_external_id}:{year}",
                competition_external_id=competition_external_id,
                name=str(year),
                year=year,
                is_current=True,
            )
        ]

    async def get_teams(self, competition_external_id: str, season_external_id: str | None = None) -> list[ProviderTeam]:
        seen: dict[str, str] = {}
        for tournament in await self._load_tournaments():
            if str(tournament.get("id")) != str(competition_external_id):
                continue
            for event in tournament.get("events") or []:
                for prefix in ("home", "away"):
                    external_id = event.get(f"{prefix}TeamId")
                    name = event.get(f"{prefix}TeamName")
                    if external_id and name:
                        seen[str(external_id)] = str(name)
        return [ProviderTeam(external_id=key, name=name) for key, name in seen.items()]

    @staticmethod
    def _kickoff(event: dict[str, Any]) -> str:
        millis = int(event.get("estimateStartTime") or 0)
        return datetime.fromtimestamp(millis / 1000, tz=timezone.utc).isoformat()

    @staticmethod
    def _status(event: dict[str, Any]) -> str:
        status = normalise_status(event.get("status") or event.get("matchStatus"))
        if status == "unknown":
            status = "scheduled"
        return status

    async def get_fixtures(
        self,
        *,
        date: str | None = None,
        competition_external_id: str | None = None,
        season_external_id: str | None = None,
        from_date: str | None = None,
        to_date: str | None = None,
    ) -> list[ProviderFixture]:
        items: list[ProviderFixture] = []
        for tournament in await self._load_tournaments():
            competition_id = str(tournament["id"])
            if competition_external_id and competition_id != str(competition_external_id):
                continue
            for event in tournament.get("events") or []:
                kickoff = self._kickoff(event)
                season_id = f"{competition_id}:{kickoff[:4]}"
                if season_external_id and season_id != str(season_external_id):
                    continue
                if date and kickoff[:10] != date:
                    continue
                if from_date and kickoff[:10] < from_date:
                    continue
                if to_date and kickoff[:10] > to_date:
                    continue
                items.append(
                    ProviderFixture(
                        external_id=str(event["eventId"]),
                        competition_external_id=competition_id,
                        season_external_id=season_id,
                        home_team_external_id=str(event["homeTeamId"]),
                        away_team_external_id=str(event["awayTeamId"]),
                        kickoff_at=kickoff,
                        status=self._status(event),
                        raw=event,
                    )
                )
        return items

    async def get_odds(self, fixture_external_id: str) -> list[ProviderOdds]:
        captured_at = datetime.now(timezone.utc).isoformat()
        result: list[ProviderOdds] = []
        for tournament in await self._load_tournaments():
            for event in tournament.get("events") or []:
                if str(event.get("eventId")) != str(fixture_external_id):
                    continue
                for market in event.get("markets") or []:
                    for outcome in market.get("outcomes") or []:
                        try:
                            odds = float(outcome["odds"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        result.append(
                            ProviderOdds(
                                fixture_external_id=fixture_external_id,
                                market=str(market["id"]),
                                selection=str(outcome.get("desc") or outcome.get("id")),
                                odds=odds,
                                bookmaker=self.name,
                                captured_at=captured_at,
                            )
                        )
        return result
