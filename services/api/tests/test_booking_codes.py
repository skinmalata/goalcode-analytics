from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

import app.services.booking_codes_service as booking_codes_module
from app.core.database import SessionLocal
from app.models.football import Fixture, Team
from app.models.predictions import ModelVersion, Prediction, PredictionRun
from app.providers.sportybet import parse_event_markets
from app.services.booking_codes_service import (
    SportyBetBookingClient,
    build_event_index,
    create_code_from_pool,
    find_event,
    find_optimal_combination,
    map_market_to_selection,
    selection_accuracy_score,
)

CREATE_PAYLOAD = {"bizCode": 10000, "isAvailable": True, "data": {"shareCode": "KA6J7J"}}
DECODE_PAYLOAD = {
    "bizCode": 10000,
    "isAvailable": True,
    "message": "Success",
    "data": {
        "shareCode": "KA6J7J",
        "ticket": {"selections": [{"eventId": "sr:match:72221546", "marketId": "1", "outcomeId": "1"}]},
    },
}


@pytest.mark.asyncio
async def test_sportybet_booking_code_mint_and_decode():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["current-country"] == "NG"
        if request.method == "POST":
            assert request.url.path == "/api/ng/orders/share"
            return httpx.Response(200, json=CREATE_PAYLOAD)
        return httpx.Response(200, json=DECODE_PAYLOAD)

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    selections = [{"eventId": "sr:match:72221546", "marketId": "1", "specifier": None, "outcomeId": "1"}]
    async with client.http.client:
        created = await client.create_code(selections)
        decoded = await client.decode_code("ka6j7j")

    assert created["code"] == "KA6J7J"
    assert json.loads(seen[0].content) == {"selections": selections}
    assert seen[1].url.path == "/api/ng/orders/share/KA6J7J"
    assert decoded["data"]["ticket"]["selections"][0]["eventId"] == "sr:match:72221546"


@pytest.mark.asyncio
async def test_sportybet_booking_code_falls_back_to_mobile_origin_when_blocked():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url.host) == "www.sportybet.com":
            return httpx.Response(403, text="")
        return httpx.Response(200, json=CREATE_PAYLOAD)

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    selections = [{"eventId": "sr:match:72221546", "marketId": "1", "outcomeId": "1"}]
    async with client.http.client:
        created = await client.create_code(selections)

    assert created["code"] == "KA6J7J"
    assert seen[0].url.host == "www.sportybet.com"
    assert any(request.url.host == "mobile.sportybet.com" for request in seen)


@pytest.mark.asyncio
async def test_sportybet_booking_code_does_not_replay_accepted_202_to_mobile_origin():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(202, text="")

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    selections = [{"eventId": "sr:match:72221546", "marketId": "1", "outcomeId": "1"}]
    async with client.http.client:
        with pytest.raises(RuntimeError, match="accepted request but did not complete it"):
            await client.create_code(selections)

    assert len(seen) == 1
    assert seen[0].url.host == "www.sportybet.com"


@pytest.mark.asyncio
async def test_sportybet_booking_code_uses_node_axios_bridge(monkeypatch):
    seen = {}

    class FakeProcess:
        returncode = 0

        async def communicate(self, body):
            seen["body"] = json.loads(body)
            return json.dumps({"status": 200, "data": CREATE_PAYLOAD}).encode(), b""

    async def fake_create_subprocess_exec(*args, **kwargs):
        seen["args"] = args
        return FakeProcess()

    monkeypatch.setattr(booking_codes_module.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    client = SportyBetBookingClient()
    selections = [{"eventId": "sr:match:72221546", "marketId": "1", "specifier": None, "outcomeId": "1"}]
    async with client.http.client:
        created = await client.create_code(selections)

    assert created["code"] == "KA6J7J"
    assert seen["args"][0].lower().endswith(("node", "node.exe"))
    assert seen["body"]["url"] == "https://www.sportybet.com/api/ng/orders/share"
    assert seen["body"]["payload"] == {"selections": selections}
    assert seen["body"]["headers"]["Current-Country"] == "NG"


@pytest.mark.asyncio
async def test_node_axios_share_bridge_treats_202_as_not_minted(monkeypatch):
    class FakeProcess:
        returncode = 0

        async def communicate(self, _body):
            return json.dumps({"status": 202, "data": ""}).encode(), b""

    async def fake_create_subprocess_exec(*_args, **_kwargs):
        return FakeProcess()

    monkeypatch.setattr(booking_codes_module.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    client = SportyBetBookingClient()
    async with client.http.client:
        with pytest.raises(RuntimeError, match="HTTP 202"):
            await client.create_code([{"eventId": "sr:match:1", "marketId": "1", "outcomeId": "1"}])


@pytest.mark.asyncio
async def test_sportybet_booking_code_rejects_failed_provider_response():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"bizCode": 5000, "message": "Selection unavailable"})

    client = SportyBetBookingClient(transport=httpx.MockTransport(handler))
    async with client.http.client:
        with pytest.raises(ValueError, match="Selection unavailable"):
            await client.create_code([{"eventId": "sr:match:1", "marketId": "1", "outcomeId": "1"}])


def test_robust_fixture_matching_guards_womens_squads_and_country_tags():
    events = [
        {"event_id": "sr:match:1", "date": "2026-12-29", "home": "CF Tigres UANL", "away": "Club America", "league": "Mexico - Liga MX, Women"},
        {"event_id": "sr:match:2", "date": "2026-12-29", "home": "Bayern Munich", "away": "Borussia Dortmund", "league": "Germany - Bundesliga"},
        {"event_id": "sr:match:3", "date": "2026-12-29", "home": "Bayern Munich II", "away": "Borussia Dortmund", "league": "Germany - 3. Liga"},
        {"event_id": "sr:match:4", "date": "2026-12-29", "home": "Huracan FC", "away": "River Plate", "league": "Argentina - Liga Profesional"},
    ]
    by_date = build_event_index(events)

    assert find_event(by_date, "2026-12-29", "Tigres UANL W (MEX)", "America (MEX)")["event_id"] == "sr:match:1"
    assert find_event(by_date, "2026-12-29", "Tigres UANL (MEX)", "America (MEX)") is None
    assert find_event(by_date, "2026-12-29", "Bayern Munich", "Borussia Dortmund")["event_id"] == "sr:match:2"
    assert find_event(by_date, "2026-12-29", "Bayern Munich II", "Borussia Dortmund")["event_id"] == "sr:match:3"
    assert find_event(by_date, "2026-12-29", "Huracan (URU)", "River Plate (ARG)") is None


def test_detail_markets_map_btts_dnb_double_chance_and_over_under():
    html = """
    <div class="m-market-item"><div class="m-market-item-title">Double Chance</div>
      <a class="m-outcome" href="/?marketId=10&outcomeId=9&odds=1.44"><span class="m-desc">Home or Draw</span></a>
    </div>
    <div class="m-market-item"><div class="m-market-item-title">GG/NG</div>
      <a class="m-outcome" href="/?marketId=21&outcomeId=12&odds=1.80"><span class="m-desc">Yes</span></a>
      <a class="m-outcome" href="/?marketId=21&outcomeId=13&odds=1.95"><span class="m-desc">No</span></a>
    </div>
    <div class="m-market-item"><div class="m-market-item-title">Draw No Bet</div>
      <a class="m-outcome" href="/?marketId=15&outcomeId=30&odds=1.72"><span class="m-desc">Home</span></a>
    </div>
    <div class="m-market-item"><div class="m-market-item-title">Over/Under</div>
      <a class="m-outcome" href="/?marketId=18&outcomeId=12&specifier=total%3D2.5&odds=1.91"></a>
    </div>
    """
    event = {"event_id": "sr:match:99", "markets": parse_event_markets(html)}
    assert map_market_to_selection("DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW", event)["outcomeId"] == "9"
    assert map_market_to_selection("BTTS_YES", "YES", event)["marketId"] == "21"
    assert map_market_to_selection("BTTS_NO", "NO", event)["outcomeId"] == "13"
    assert map_market_to_selection("DNB_HOME", "HOME", event)["marketId"] == "15"
    assert map_market_to_selection("OVER_2.5", "OVER", event)["specifier"] == "total=2.5"


def test_candidate_scoring_prefers_high_probability_and_odds_fit():
    strong = {"odds": 1.45, "forecast_probability": 0.72, "market": "DOUBLE_CHANCE_HOME_DRAW"}
    weak = {"odds": 2.80, "forecast_probability": 0.30, "market": "1X2_AWAY"}
    assert selection_accuracy_score(strong) > selection_accuracy_score(weak)
    chosen = find_optimal_combination(
        [
            {"event": {"event_id": "a"}, "native": {"eventId": "a"}, "odds": 2.10, "market": "1X2_HOME", "forecast_probability": 0.55},
            {"event": {"event_id": "b"}, "native": {"eventId": "b"}, "odds": 2.40, "market": "OVER_2.5", "forecast_probability": 0.52},
        ],
        5.0,
        max_legs=4,
    )
    assert len(chosen) == 2
    assert abs(2.10 * 2.40 - 5.0) <= 5.0 * 0.10


@pytest.mark.asyncio
async def test_create_code_from_pool_uses_evidence_predictions_and_heals_rejected_legs(client, monkeypatch):
    _ac, ids = client
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    kickoff = now + timedelta(hours=6)
    day = kickoff.date().isoformat()
    day_later = (kickoff + timedelta(hours=3)).date().isoformat()
    index = {
        "events": [
            {
                "event_id": "sr:match:101", "date": day, "sport": "football",
                "home": "Arsenal", "away": "Chelsea", "league": "England - Premier League",
                "odds": {"1": 2.10, "X": 3.40, "2": 3.60}, "totals": {}, "outcomes": [],
                "markets": {},
            },
            {
                "event_id": "sr:match:102", "date": day_later, "sport": "football",
                "home": "Chelsea", "away": "Everton", "league": "England - Premier League",
                "odds": {"1": 2.15, "X": 3.20, "2": 3.50}, "totals": {}, "outcomes": [],
                "markets": {},
            },
            {
                "event_id": "sr:match:103", "date": day_later, "sport": "football",
                "home": "Liverpool", "away": "Everton", "league": "England - Premier League",
                "odds": {"1": 1.90, "X": 3.50, "2": 4.10}, "totals": {}, "outcomes": [],
                "markets": {},
            },
        ]
    }

    class FakeProvider:
        async def get_event_index(self):
            return index

    attempts = []

    class FakeBookingClient:
        def __init__(self):
            @asynccontextmanager
            async def _noop():
                yield
            self.http = SimpleNamespace(client=_noop())

        async def create_code(self, selections):
            attempts.append([item["eventId"] for item in selections])
            if len(attempts) == 1:
                raise ValueError("SportyBet rejected the selections: invalid")
            return {"code": "HEALED1", "selections": selections}

    class FakeVerifier:
        async def verify(self, *, home, away, market, selection):
            return SimpleNamespace(as_dict=lambda: {"verified": True, "reason": "Fake verified"})

    async with SessionLocal() as session:
        model = ModelVersion(id=str(uuid4()), name="Test", version="test-pool-1", algorithm="poisson", is_active=True, config={})
        run = PredictionRun(id=str(uuid4()), model_version_id=model.id, run_type="scheduled", status="completed")
        session.add_all([model, run])
        teams = {team.name: team.id for team in (await session.execute(select(Team))).scalars().all()}
        extra_fixture = Fixture(
            id=str(uuid4()), provider_id=ids["provider"], external_id="upcoming-3",
            competition_id=ids["competition"], home_team_id=teams["Liverpool"], away_team_id=teams["Everton"],
            kickoff_at=kickoff + timedelta(hours=3), status="scheduled", statistics_last_synced_at=now,
        )
        session.add(extra_fixture)
        await session.flush()
        fixtures = (await session.execute(select(Fixture).where(Fixture.status == "scheduled"))).scalars().all()
        by_home = {str(fixture.home_team_id): fixture for fixture in fixtures}
        for team_name, market, selection in (
            ("Arsenal", "1X2_HOME", "HOME"),
            ("Chelsea", "DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW"),
            ("Liverpool", "1X2_HOME", "HOME"),
        ):
            fixture = by_home.get(str(teams[team_name]))
            if fixture is None:
                continue
            session.add(Prediction(
                id=str(uuid4()), fixture_id=fixture.id, prediction_run_id=run.id, model_version_id=model.id,
                market=market, selection=selection, raw_probability=0.62, calibrated_probability=0.62,
                fair_odds=1.61, is_statistically_supported=True, evidence_sources=["h2h", "recent_form"],
                confidence_label="high", confidence_score=0.72, is_published=False,
            ))
        await session.commit()
        result = await create_code_from_pool(
            session, target_odds=3.5, max_legs=4,
            provider=FakeProvider(), client=FakeBookingClient(), verifier=FakeVerifier(),
        )

    assert result["code"] == "HEALED1"
    assert result["resolved_count"] >= 2
    assert len(attempts) >= 2
    assert set(attempts[0]) != set(attempts[1])
    assert result["combined_odds"] >= 1.5
    assert all(item["evidence_sources"] == ["h2h", "recent_form"] for item in result["matches"])
    assert all(item["independent_verification"]["verified"] for item in result["matches"])


@pytest.mark.asyncio
async def test_create_code_from_pool_basketball_only_shuffle(client):
    _ac, _ids = client
    day = datetime.now(timezone.utc).date().isoformat()
    events = []
    for index in range(1, 6):
        event_id = f"sr:match:b{index}"
        events.append({
            "event_id": event_id, "date": day, "sport": "basketball",
            "home": f"Home {index}", "away": f"Away {index}", "league": "Basketball League",
            "odds": {"1": 1.71, "2": 2.05},
            "totals": {"170.5": {
                "over": {"market_id": "2", "outcome_id": "1", "specifier": "total=170.5", "odds": 1.72},
                "under": {"market_id": "2", "outcome_id": "2", "specifier": "total=170.5", "odds": 1.73},
            }},
            "markets": {"moneyline": {
                "home": {"market_id": "1", "outcome_id": "1", "specifier": None},
                "away": {"market_id": "1", "outcome_id": "2", "specifier": None},
            }},
            "outcomes": [
                {"market_id": "1", "outcome_id": "1", "specifier": "", "odds": 1.71},
                {"market_id": "1", "outcome_id": "2", "specifier": "", "odds": 2.05},
                {"market_id": "2", "outcome_id": "1", "specifier": "total=170.5", "odds": 1.72},
                {"market_id": "2", "outcome_id": "2", "specifier": "total=170.5", "odds": 1.73},
            ],
        })

    class FakeProvider:
        async def get_event_index(self, *, force=False):
            return {"events": events}

    class FakeBookingClient:
        def __init__(self):
            @asynccontextmanager
            async def _noop():
                yield
            self.http = SimpleNamespace(client=_noop())

        async def create_code(self, selections):
            return {"code": "BASK1", "selections": selections}

    async with SessionLocal() as session:
        result = await create_code_from_pool(
            session, target_odds=3.5, max_legs=4, sport="basketball",
            include_basketball=True, shuffle=True, seed=77,
            provider=FakeProvider(), client=FakeBookingClient(),
        )

    assert result["code"] == "BASK1"
    assert len(result["matches"]) >= 2
    assert all(item["sport"] == "basketball" for item in result["matches"])
    assert all(item["independent_verification"]["source"] == "sportybet_market" for item in result["matches"])
