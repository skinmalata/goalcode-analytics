from __future__ import annotations

import httpx
import pytest

from app.providers.football_data_csv import FootballDataCsvProvider

CSV = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,HS,AS,HST,AST,HC,AC,HY,AY,HR,AR,HF,AF\r\n"
    "E0,15/08/2025,20:00,Liverpool,Bournemouth,4,2,H,1,0,H,19,10,10,3,7,10,6,7,1,2,0,0\r\n"
)


def _provider() -> FootballDataCsvProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mmz4281/2526/E0.csv"
        return httpx.Response(200, text=CSV)

    provider = FootballDataCsvProvider(transport=httpx.MockTransport(handler))
    provider.leagues = ["E0"]
    provider.seasons = ["2526"]
    return provider


@pytest.mark.asyncio
async def test_csv_provider_maps_historical_results_and_stats():
    provider = _provider()
    countries = await provider.get_countries()
    competitions = await provider.get_competitions("england")
    seasons = await provider.get_seasons("fd:E0")
    teams = await provider.get_teams("fd:E0")
    fixtures = await provider.get_fixtures()
    stats = await provider.get_fixture_statistics(fixtures[0].external_id)
    h2h = await provider.get_h2h(fixtures[0].home_team_external_id, fixtures[0].away_team_external_id)

    assert countries[0].name == "England"
    assert competitions[0].name == "Premier League"
    assert seasons[0].is_current is True
    assert len(teams) == 2
    assert len(fixtures) == 1
    assert fixtures[0].status == "finished"
    assert (fixtures[0].home_score, fixtures[0].away_score) == (4, 2)
    assert fixtures[0].kickoff_at.startswith("2025-08-15")
    assert len(stats) == 2
    assert stats[0].shots == 19
    assert len(h2h) == 1
