from __future__ import annotations

import json

import httpx
import pytest

from app.providers.api_football import APIFootballProvider
from app.providers.base import Capability, UnsupportedCapabilityError
from app.providers.football_data import FootballDataOrgProvider
from app.providers.sportmonks import SportmonksProvider


class MockTransport(httpx.AsyncBaseTransport):
    def __init__(self, responses: dict[str, dict]):
        self.responses = responses
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        candidates = [path]
        for prefix in ("/v3/football", "/v4"):
            if path.startswith(prefix):
                candidates.append(path[len(prefix):] or "/")
        payload = next((self.responses[c] for c in candidates if c in self.responses), {})
        return httpx.Response(200, json=payload, request=request)


@pytest.mark.asyncio
async def test_api_football_parses_fixtures_and_stats():
    transport = MockTransport({
        "/fixtures": {"response": [{
            "fixture": {"id": 101, "date": "2026-05-01T15:00:00+00:00", "status": {"short": "FT"}},
            "league": {"id": 39, "season": 2025, "round": "Regular Season - 34"},
            "teams": {"home": {"id": 33, "name": "Home"}, "away": {"id": 34, "name": "Away"}},
            "goals": {"home": 2, "away": 1},
            "score": {"halftime": {"home": 1, "away": 0}},
        }]},
        "/fixtures/statistics": {"response": [{
            "team": {"id": 33},
            "statistics": [
                {"type": "Ball Possession", "value": "58%"},
                {"type": "Total Shots", "value": 14},
                {"type": "Shots on Goal", "value": 6},
                {"type": "Corner Kicks", "value": 7},
                {"type": "Yellow Cards", "value": 2},
            ],
        }]},
        "/odds": {"response": [{
            "update": "2026-05-01T14:00:00+00:00",
            "bookmaker": {"name": "Bet365"},
            "bets": [{"market": {"name": "Home/Away/Draw"}, "values": [{"value": "Home", "odd": "1.95"}]}],
        }]},
    })
    provider = APIFootballProvider("test-key", transport=transport)
    fixtures = await provider.get_fixtures(date="2026-05-01")
    assert len(fixtures) == 1
    assert fixtures[0].status == "finished"
    assert (fixtures[0].home_score, fixtures[0].away_score) == (2, 1)
    assert fixtures[0].half_time_home_score == 1
    stats = await provider.get_fixture_statistics("101")
    assert stats[0].corners == 7 and stats[0].possession == 58.0
    odds = await provider.get_odds("101")
    assert odds[0].odds == 1.95
    assert "test-key" in str(transport.requests[0].headers)
    await provider.close()


@pytest.mark.asyncio
async def test_sportmonks_capabilities_and_parsing():
    transport = MockTransport({
        "/fixtures": {"data": [{
            "id": 55, "league_id": 8, "season_id": 220, "starting_at": "2026-05-02T16:00:00Z",
            "state": {"short_name": "FT"},
            "participants": [{"id": 10, "meta": {"location": "home"}}, {"id": 11, "meta": {"location": "away"}}],
            "scores": [
                {"description": "CURRENT", "score": {"home": 0, "away": 0}},
                {"description": "FT", "score": {"home": 3, "away": 2}},
                {"description": "1ST_HALF", "score": {"home": 1, "away": 1}},
            ],
        }]},
    })
    provider = SportmonksProvider("test-token", transport=transport)
    assert provider.supports(Capability.FIXTURE_STATISTICS)
    assert not provider.supports(Capability.H2H)
    fixtures = await provider.get_fixtures(date="2026-05-02")
    assert fixtures[0].home_score == 3 and fixtures[0].half_time_home_score == 1
    assert fixtures[0].status == "finished"
    with pytest.raises(UnsupportedCapabilityError):
        await provider.get_h2h("10", "11")
    await provider.close()


@pytest.mark.asyncio
async def test_football_data_org_capabilities_and_parsing():
    transport = MockTransport({
        "/competitions/PL/matches": {"matches": [{
            "id": 900, "utcDate": "2026-05-03T14:00:00Z", "status": "FINISHED",
            "competition": {"code": "PL"}, "season": {"startDate": "2025-08-01"},
            "homeTeam": {"id": 57}, "awayTeam": {"id": 58},
            "score": {"fullTime": {"home": 1, "away": 1}, "halfTime": {"home": 0, "away": 0}},
        }]},
        "/competitions/PL/teams": {"teams": [{"id": 57, "name": "Team A", "crest": "https://example.com/a.png"}]},
    })
    provider = FootballDataOrgProvider("test-token", transport=transport)
    assert not provider.supports(Capability.FIXTURE_STATISTICS)
    assert not provider.supports(Capability.H2H)
    assert not provider.supports(Capability.ODDS)
    fixtures = await provider.get_fixtures(competition_external_id="PL", season_external_id="2025")
    assert fixtures[0].status == "finished" and fixtures[0].home_score == 1
    teams = await provider.get_teams("PL", "2025")
    assert teams[0].logo_url == "https://example.com/a.png"
    with pytest.raises(UnsupportedCapabilityError):
        await provider.get_fixture_statistics("900")
    await provider.close()


@pytest.mark.asyncio
async def test_provider_rate_limit_retry():
    class RateLimitThenOk(httpx.AsyncBaseTransport):
        def __init__(self):
            self.count = 0

        async def handle_async_request(self, request):
            self.count += 1
            if self.count == 1:
                return httpx.Response(429, headers={"Retry-After": "0"}, request=request)
            return httpx.Response(200, json={"response": []}, request=request)

    transport = RateLimitThenOk()
    provider = APIFootballProvider("key", transport=transport, requests_per_minute=600)
    assert await provider.get_countries() == []
    assert transport.count == 2
    await provider.close()
