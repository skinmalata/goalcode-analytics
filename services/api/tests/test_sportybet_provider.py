from __future__ import annotations

import json

import httpx
import pytest

from app.providers.sportybet import SportyBetProvider

PAYLOAD = {
    "bizCode": 10000,
    "data": {
        "totalNum": 1,
        "tournaments": [
            {
                "id": "sr:tournament:17",
                "name": "Premier League",
                "categoryName": "England",
                "events": [
                    {
                        "eventId": "sr:match:72221546",
                        "homeTeamId": "sr:team:100",
                        "homeTeamName": "Hull City",
                        "awayTeamId": "sr:team:200",
                        "awayTeamName": "Leeds United",
                        "estimateStartTime": 1798572600000,
                        "status": "Not start",
                        "markets": [
                            {
                                "id": 1,
                                "desc": "1X2",
                                "outcomes": [
                                    {"id": "1", "desc": "Home", "odds": "4.44", "isActive": True},
                                    {"id": "2", "desc": "Draw", "odds": "3.60", "isActive": True},
                                    {"id": "3", "desc": "Away", "odds": "1.80", "isActive": True},
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    },
}


def _provider() -> SportyBetProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["current-country"] == "NG"
        assert request.url.params["sportId"] == "sr:sport:1"
        return httpx.Response(200, json=PAYLOAD)

    return SportyBetProvider(transport=httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_sportybet_maps_fixtures_and_odds():
    provider = _provider()
    countries = await provider.get_countries()
    competitions = await provider.get_competitions("england")
    teams = await provider.get_teams("sr:tournament:17")
    fixtures = await provider.get_fixtures()
    odds = await provider.get_odds("sr:match:72221546")

    assert countries[0].name == "England"
    assert competitions[0].external_id == "sr:tournament:17"
    assert len(teams) == 2
    assert len(fixtures) == 1
    assert fixtures[0].home_team_external_id == "sr:team:100"
    assert fixtures[0].status == "scheduled"
    assert fixtures[0].kickoff_at.startswith("2026-12-29")
    assert len(odds) == 3
    assert odds[0].odds == 4.44
    assert odds[0].bookmaker == "SportyBet"
