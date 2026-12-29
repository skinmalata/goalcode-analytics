from __future__ import annotations

import httpx
import pytest

from app.providers.base import ProviderError
from app.providers.sportybet import (
    SportyBetProvider,
    parse_event_index,
    parse_league_list,
    parse_totals_markets,
)
from app.services.booking_codes_service import map_market_to_selection

LEAGUE_HTML = """
<ul class="m-filter-league">
  <li class="m-list-item"><a href="/ng/lite/events?&amp;sportId=sr:sport:1&amp;tournamentId=sr:tournament:17"><div>England - Premier League</div></a></li>
</ul>
"""

EVENT_HTML = """
<div class="m-event-list-item">
  <div class="m-item-title">England - Premier League</div>
  <div class="m-day-title m-event-left"><div class="m-title-text">29/12 Tuesday</div></div>
  <div class="m-event">
    <div class="m-event-meta"><span class="m-event-time">20:30</span></div>
    <a class="m-event-left no-score" href="/ng/lite/preMatch/detail?sportId=sr:sport:1&amp;eventId=sr:match:72221546&amp;marketGroupsName=Main">
      <div class="m-home-team"><div class="m-team-name">Hull City</div></div>
      <div class="m-away-team"><div class="m-team-name">Leeds United</div></div>
    </a>
    <div class="m-event-right"><div class="m-event-outcomes">
      <a class="m-outcome" href="/ng/lite/events?eventId=sr:match:72221546&amp;marketId=1&amp;outcomeId=1&amp;odds=4.64">4.64</a>
      <a class="m-outcome" href="/ng/lite/events?eventId=sr:match:72221546&amp;marketId=1&amp;outcomeId=2&amp;odds=3.70">3.70</a>
      <a class="m-outcome" href="/ng/lite/events?eventId=sr:match:72221546&amp;marketId=1&amp;outcomeId=3&amp;odds=1.87">1.87</a>
    </div></div>
  </div>
</div>
"""

TOTALS_HTML = """
<div class="m-event">
  <a class="m-event-left" href="/ng/lite/preMatch/detail?eventId=sr:match:72221546"></a>
  <a class="m-outcome" href="/ng/lite/events?eventId=sr:match:72221546&amp;marketId=18&amp;outcomeId=12&amp;specifier=total%3D2.5&amp;odds=2.10">2.10</a>
  <a class="m-outcome" href="/ng/lite/events?eventId=sr:match:72221546&amp;marketId=18&amp;outcomeId=13&amp;specifier=total%3D2.5&amp;odds=1.79">1.79</a>
</div>
"""


class _EmptyStore:
    async def load(self):
        return None

    async def save(self, index):
        pass


def _provider() -> SportyBetProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["current-country"] == "NG"
        url = request.url
        if "condition/league" in url.path:
            if url.params.get("sportId") != "sr:sport:1":
                return httpx.Response(200, text="<ul class='m-filter-league'></ul>")
            return httpx.Response(200, text=LEAGUE_HTML)
        if url.params.get("marketId") == "18":
            return httpx.Response(200, text=TOTALS_HTML)
        return httpx.Response(200, text=EVENT_HTML)

    return SportyBetProvider(transport=httpx.MockTransport(handler), snapshot_store=_EmptyStore())


def test_parsers_extract_leagues_events_and_totals():
    leagues = parse_league_list(LEAGUE_HTML)
    assert leagues == [{
        "tid": "sr:tournament:17",
        "name": "England - Premier League",
        "country": "England",
        "competition": "Premier League",
    }]
    events = parse_event_index(EVENT_HTML, "football")
    assert len(events) == 1
    assert events[0]["event_id"] == "sr:match:72221546"
    assert events[0]["home"] == "Hull City"
    assert events[0]["away"] == "Leeds United"
    assert events[0]["date"] is not None
    assert events[0]["kickoff_at"].startswith(events[0]["date"])
    assert events[0]["odds"] == {"1": 4.64, "X": 3.7, "2": 1.87}
    totals = parse_totals_markets(TOTALS_HTML)
    assert totals["sr:match:72221546"]["2.5"]["over"]["outcome_id"] == "12"
    assert totals["sr:match:72221546"]["2.5"]["under"]["specifier"] == "total=2.5"


def test_league_parser_finds_links_outside_the_old_wrapper():
    html = '<a href="/ng/lite/events?tournamentId=sr:tournament:88">Italy - Serie A</a>'
    leagues = parse_league_list(html)
    assert leagues[0]["tid"] == "sr:tournament:88"
    assert leagues[0]["competition"] == "Serie A"


@pytest.mark.asyncio
async def test_sportybet_maps_fixtures_and_odds_from_lite_html():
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
    assert fixtures[0].external_id == "sr:match:72221546"
    assert fixtures[0].home_team_external_id == "sbteam:hull-city"
    assert fixtures[0].status == "scheduled"
    assert fixtures[0].raw["odds"] == {"1": 4.64, "X": 3.7, "2": 1.87}
    assert len(odds) == 5
    assert odds[0].odds == 4.64
    assert odds[0].bookmaker == "SportyBet"


@pytest.mark.asyncio
async def test_sportybuilder_selection_mapping():
    index = {"events": parse_event_index(EVENT_HTML, "football")}
    index["events"][0]["totals"] = parse_totals_markets(TOTALS_HTML).get("sr:match:72221546", {})
    event = index["events"][0]
    assert map_market_to_selection("1X2_HOME", "HOME", event) == {
        "eventId": "sr:match:72221546", "marketId": "1", "specifier": None, "outcomeId": "1"
    }
    assert map_market_to_selection("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", event) == {
        "eventId": "sr:match:72221546", "marketId": "10", "specifier": None, "outcomeId": "9"
    }
    assert map_market_to_selection("OVER_2.5", "OVER", event) == {
        "eventId": "sr:match:72221546", "marketId": "18", "specifier": "total=2.5", "outcomeId": "12"
    }
    assert map_market_to_selection("1X2_HOME", "AWAY", event) is None
    assert map_market_to_selection("UNDER_2.5", "OVER", event) is None
    assert map_market_to_selection("BTTS_YES", "YES", event) is None


@pytest.mark.asyncio
async def test_provider_restores_fresh_persisted_schedule_without_scraping():
    class FreshStore:
        async def load(self):
            from datetime import datetime, timezone
            return {"fetched_at": datetime.now(timezone.utc).isoformat(), "events": [{"event_id": "cached"}]}

        async def save(self, _index):
            raise AssertionError("fresh cache should not be rewritten")

    def handler(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("fresh cache should avoid a network scrape")

    provider = SportyBetProvider(transport=httpx.MockTransport(handler), snapshot_store=FreshStore())
    index = await provider.get_event_index()
    assert index["events"][0]["event_id"] == "cached"
    await provider.close()


@pytest.mark.asyncio
async def test_provider_rejects_empty_schedule_and_does_not_persist_it():
    class EmptyStore:
        saved = False

        async def load(self):
            return None

        async def save(self, _index):
            self.saved = True

    store = EmptyStore()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html></html>")

    provider = SportyBetProvider(transport=httpx.MockTransport(handler), snapshot_store=store)
    with pytest.raises(ProviderError, match="no scheduled events"):
        await provider.get_event_index(force=True)
    assert store.saved is False
    await provider.close()
