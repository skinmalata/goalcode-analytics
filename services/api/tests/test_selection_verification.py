from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.football import Fixture, Team
from app.models.predictions import ModelVersion, Prediction, PredictionRun
from app.services.booking_codes_service import create_code_from_pool
from app.services.selection_verification import IndependentSelectionVerifier

CSV_HEADER = "Date,HomeTeam,AwayTeam,FTHG,FTAG\n"


def _csv_body(rows: list[tuple[str, str, str, int, int]]) -> str:
    return CSV_HEADER + "".join(f"{d},{h},{a},{hg},{ag}\n" for d, h, a, hg, ag in rows)


def _make_verifier(rows: list[tuple[str, str, str, int, int]], monkeypatch) -> IndependentSelectionVerifier:
    body = _csv_body(rows).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/mmz4281/2627/E0.csv":
            return httpx.Response(200, content=body)
        return httpx.Response(404)

    monkeypatch.setattr(settings, "history_csv_leagues", "E0")
    monkeypatch.setattr(settings, "history_csv_seasons", "2627")
    monkeypatch.setattr(settings, "openfootball_leagues", "en.1")
    monkeypatch.setattr(settings, "openfootball_seasons", "2026-27")
    return IndependentSelectionVerifier(transport=httpx.MockTransport(handler))


FULHAM_ARSENAL_ROWS = [
    ("18/10/2025", "Fulham", "Arsenal", 0, 1),
    ("02/05/2026", "Arsenal", "Fulham", 3, 0),
    ("01/12/2026", "Fulham", "Everton", 0, 2),
    ("02/12/2026", "Chelsea", "Arsenal", 1, 1),
    ("06/12/2026", "Fulham", "Chelsea", 0, 3),
    ("08/12/2026", "Arsenal", "Everton", 3, 0),
    ("12/12/2026", "Fulham", "Newcastle", 0, 4),
    ("13/12/2026", "Aston Villa", "Arsenal", 1, 4),
    ("19/12/2026", "Brentford", "Fulham", 1, 2),
    ("20/12/2026", "Tottenham", "Arsenal", 2, 3),
    ("26/12/2026", "Man City", "Fulham", 1, 1),
    ("27/12/2026", "Everton", "Arsenal", 1, 1),
]

VILLA_LIVERPOOL_ROWS = [
    ("15/05/2026", "Aston Villa", "Liverpool", 4, 2),
    ("01/11/2025", "Liverpool", "Aston Villa", 2, 0),
    ("01/12/2026", "Aston Villa", "Brentford", 3, 0),
    ("02/12/2026", "Man City", "Liverpool", 1, 2),
    ("06/12/2026", "Aston Villa", "Everton", 2, 1),
    ("08/12/2026", "Liverpool", "Chelsea", 2, 0),
    ("12/12/2026", "Aston Villa", "Fulham", 2, 0),
    ("13/12/2026", "Newcastle", "Liverpool", 2, 1),
    ("19/12/2026", "Aston Villa", "Man Utd", 2, 0),
    ("20/12/2026", "Liverpool", "Tottenham", 1, 1),
    ("26/12/2026", "Aston Villa", "Brighton", 2, 0),
    ("27/12/2026", "Liverpool", "Everton", 1, 0),
]


@pytest.mark.asyncio
async def test_independent_verification_rejects_contradicted_double_chance(monkeypatch):
    verifier = _make_verifier(FULHAM_ARSENAL_ROWS, monkeypatch)
    try:
        result = await verifier.verify(
            home="Fulham", away="Arsenal",
            market="DOUBLE_CHANCE_HOME_DRAW", selection="HOME_DRAW",
        )
    finally:
        await verifier.close()
    assert result.verified is False
    assert result.form_hits <= 4
    assert result.h2h_hits == 0
    assert "does not support" in result.reason or "contradicts" in result.reason


@pytest.mark.asyncio
async def test_independent_verification_accepts_supported_double_chance(monkeypatch):
    verifier = _make_verifier(VILLA_LIVERPOOL_ROWS, monkeypatch)
    try:
        result = await verifier.verify(
            home="Aston Villa", away="Liverpool",
            market="DOUBLE_CHANCE_HOME_DRAW", selection="HOME_DRAW",
        )
    finally:
        await verifier.close()
    assert result.verified is True
    assert result.form_hits >= 6
    assert "Independently verified" in result.reason


@pytest.mark.asyncio
async def test_independent_verification_falls_back_for_unmapped_team(monkeypatch):
    verifier = _make_verifier(VILLA_LIVERPOOL_ROWS, monkeypatch)
    try:
        result = await verifier.verify(
            home="Atletico Otro", away="Liverpool",
            market="DOUBLE_CHANCE_HOME_DRAW", selection="HOME_DRAW",
        )
    finally:
        await verifier.close()
    assert result.verified is True
    assert "unavailable" in result.reason.lower()
    assert result.source == "goalcode_evidence"


def _make_openfootball_verifier(rows: list[dict], monkeypatch) -> IndependentSelectionVerifier:
    body = {"name": "Austrian 2. Liga 2025/26", "matches": rows}
    import json
    payload = json.dumps(body).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/mmz4281/2627/E0.csv":
            return httpx.Response(200, content=_csv_body([]).encode("utf-8"))
        if request.url.path.endswith("/2025-26/at.2.json"):
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    monkeypatch.setattr(settings, "history_csv_leagues", "E0")
    monkeypatch.setattr(settings, "history_csv_seasons", "2627")
    monkeypatch.setattr(settings, "openfootball_leagues", "at.2")
    monkeypatch.setattr(settings, "openfootball_seasons", "2025-26")
    return IndependentSelectionVerifier(transport=httpx.MockTransport(handler))


OPENFOOTBALL_MATCHES = [
    {"date": "2026-10-01", "team1": "Austria Salzburg", "team2": "FC Kufstein", "score": {"ft": [2, 0], "ht": [1, 0]}},
    {"date": "2026-10-05", "team1": "Austria Salzburg", "team2": "Rapid Wien", "score": {"ft": [2, 1], "ht": [1, 0]}},
    {"date": "2026-10-12", "team1": "Wacker Innsbruck", "team2": "Austria Salzburg", "score": [0, 3]},
    {"date": "2026-10-19", "team1": "Austria Salzburg", "team2": "Sturm Graz", "score": {"ft": [1, 0]}},
    {"date": "2026-10-26", "team1": "Austria Salzburg", "team2": "LASK", "score": {"ft": [0, 2], "ht": [0, 1]}},
    {"date": "2026-11-02", "team1": "Austria Salzburg", "team2": "SV Ried", "score": {"ft": [1, 2]}},
    {"date": "2026-10-04", "team1": "FC Kufstein", "team2": "Rapid Wien", "score": {"ft": [0, 2]}},
    {"date": "2026-10-11", "team1": "FC Kufstein", "team2": "Sturm Graz", "score": {"ft": [1, 3]}},
    {"date": "2026-10-18", "team1": "Wacker Innsbruck", "team2": "FC Kufstein", "score": [1, 3]},
    {"date": "2026-10-25", "team1": "SV Ried", "team2": "FC Kufstein", "score": {"ft": [2, 0], "ht": [1, 0]}},
    {"date": "2026-11-01", "team1": "FC Kufstein", "team2": "LASK", "score": {"ft": [3, 1], "ht": [2, 0]}},
]


def test_openfootball_default_seasons_are_formatted(monkeypatch):
    monkeypatch.setattr(settings, "openfootball_seasons", "")
    seasons = IndependentSelectionVerifier._openfootball_seasons()
    assert len(seasons) == 2
    assert all(re.match(r"^\d{4}-\d{2}$", season) for season in seasons)


@pytest.mark.asyncio
async def test_independent_verification_falls_back_to_openfootball(monkeypatch):
    verifier = _make_openfootball_verifier(OPENFOOTBALL_MATCHES, monkeypatch)
    try:
        result = await verifier.verify(
            home="Austria Salzburg", away="Kufstein",
            market="1X2_HOME", selection="HOME",
        )
    finally:
        await verifier.close()
    assert result.verified is True
    assert result.source == "openfootball/football.json"
    assert result.form_hits >= 6
    assert result.h2h_trials == 1
    assert result.recent_home_matches[0]["half_time_home_score"] == 1


@pytest.mark.asyncio
async def test_verify_basketball_uses_sportscore_recent_form_and_h2h(monkeypatch):
    verifier = IndependentSelectionVerifier()

    async def fake_resolve(name):
        if name == "Hapoel Holon":
            return ("Hapoel Holon", "hapoel-holon")
        if name == "Ironi Ness Ziona":
            return ("Ironi Ness Ziona", "ironi-ness-ziona")
        return None

    def row(date, home, away, hs, as_):
        return {
            "date": date, "league": "Ligat HaAl", "home": home, "away": away,
            "home_goals": hs, "away_goals": as_,
            "half_time_home_goals": None, "half_time_away_goals": None,
            "home_corners": None, "away_corners": None, "home_fouls": None,
            "away_fouls": None, "total_cards": None,
        }

    async def fake_load_team(slug):
        if slug == "hapoel-holon":
            return [
                row((2026, 12, 28), "Bnei Herzliya", "Hapoel Holon", 68, 78),
                row((2026, 12, 23), "Cholet", "Hapoel Holon", 68, 73),
                row((2026, 12, 18), "Hapoel Holon", "Maccabi Ashdod", 56, 58),
                row((2026, 12, 14), "Ironi Ness Ziona", "Hapoel Holon", 87, 94),
                row((2026, 12, 9), "Hapoel Holon", "Subotica Spartak", 69, 75),
                row((2026, 12, 5), "Maccabi Ironi Ramat Gan", "Hapoel Holon", 79, 98),
            ]
        return [
            row((2026, 12, 14), "Ironi Ness Ziona", "Hapoel Holon", 87, 94),
            row((2026, 12, 20), "Ironi Ness Ziona", "Maccabi Tel Aviv", 89, 92),
            row((2026, 12, 15), "Hapoel Be er Sheva", "Ironi Ness Ziona", 70, 88),
            row((2026, 12, 10), "Ironi Ness Ziona", "Maccabi Haifa", 81, 86),
            row((2026, 12, 6), "Hapoel Gilboa Galil", "Ironi Ness Ziona", 78, 85),
        ]

    monkeypatch.setattr(verifier, "_sportscore_resolve", fake_resolve)
    monkeypatch.setattr(verifier, "_sportscore_load_team", fake_load_team)
    result = await verifier.verify_basketball(
        home="Hapoel Holon", away="Ironi Ness Ziona", market="OVER_140.5", selection="OVER",
    )
    assert result.verified
    assert result.source == "sportscore.com/basketball"
    assert result.form_trials >= 6
    assert result.h2h_trials == 1
    assert result.recent_home_matches[0]["home_score"] + result.recent_home_matches[0]["away_score"] == 177
    await verifier.close()


@pytest.mark.asyncio
async def test_create_code_from_pool_filters_unverified_selections(client, monkeypatch):
    _ac, ids = client
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    kickoff = now + timedelta(hours=6)
    day = kickoff.date().isoformat()
    day_later = (kickoff + timedelta(hours=2)).date().isoformat()
    index = {
        "events": [
            {
                "event_id": "sr:match:201", "date": day, "sport": "football",
                "home": "Fulham", "away": "Arsenal", "league": "England - Premier League",
                "odds": {"1": 3.20, "X": 3.40, "2": 1.90}, "totals": {}, "outcomes": [],
                "markets": {},
            },
            {
                "event_id": "sr:match:202", "date": (kickoff + timedelta(hours=1)).date().isoformat(), "sport": "football",
                "home": "Aston Villa", "away": "Liverpool", "league": "England - Premier League",
                "odds": {"1": 2.15, "X": 3.20, "2": 3.50}, "totals": {}, "outcomes": [],
                "markets": {},
            },
            {
                "event_id": "sr:match:203", "date": day_later, "sport": "football",
                "home": "Chelsea", "away": "Everton", "league": "England - Premier League",
                "odds": {"1": 1.90, "X": 3.50, "2": 4.10}, "totals": {}, "outcomes": [],
                "markets": {},
            },
        ]
    }

    class FakeProvider:
        async def get_event_index(self):
            return index

    class FakeBookingClient:
        def __init__(self):
            from contextlib import asynccontextmanager
            @asynccontextmanager
            async def _noop():
                yield
            self.http = SimpleNamespace(client=_noop())

        async def create_code(self, selections):
            return {"code": "VERIF1", "selections": selections}

    async with SessionLocal() as session:
        model = ModelVersion(id=str(uuid4()), name="Test", version="test-verifier", algorithm="poisson", is_active=True, config={})
        run = PredictionRun(id=str(uuid4()), model_version_id=model.id, run_type="scheduled", status="completed")
        session.add_all([model, run])
        teams = {team.name: team.id for team in (await session.execute(select(Team))).scalars().all()}
        for name in ("Fulham", "Aston Villa"):
            if name not in teams:
                team = Team(id=str(uuid4()), provider_id=ids["provider"], external_id=name, name=name)
                session.add(team)
                teams[name] = team.id
        await session.flush()
        fixtures_by_key: dict[tuple[str, str], Fixture] = {}
        for home, away, external_id, hours in (
            ("Fulham", "Arsenal", "verifier-1", 0),
            ("Aston Villa", "Liverpool", "verifier-2", 1),
            ("Chelsea", "Everton", "verifier-3", 2),
        ):
            fixture = Fixture(
                id=str(uuid4()), provider_id=ids["provider"], external_id=external_id,
                competition_id=ids["competition"], home_team_id=teams[home], away_team_id=teams[away],
                kickoff_at=kickoff + timedelta(hours=hours), status="scheduled", statistics_last_synced_at=now,
            )
            session.add(fixture)
            fixtures_by_key[(home, away)] = fixture
        await session.flush()
        for (home, away), market, selection in (
            (("Fulham", "Arsenal"), "DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW"),
            (("Aston Villa", "Liverpool"), "DOUBLE_CHANCE_HOME_DRAW", "HOME_DRAW"),
            (("Chelsea", "Everton"), "1X2_HOME", "HOME"),
        ):
            fixture = fixtures_by_key.get((home, away))
            if fixture is None:
                continue
            session.add(Prediction(
                id=str(uuid4()), fixture_id=fixture.id, prediction_run_id=run.id, model_version_id=model.id,
                market=market, selection=selection, raw_probability=0.62, calibrated_probability=0.62,
                fair_odds=1.61, is_statistically_supported=True, evidence_sources=["h2h", "recent_form"],
                confidence_label="high", confidence_score=0.72, is_published=False,
            ))
        await session.commit()
        verifier = _make_verifier(FULHAM_ARSENAL_ROWS + VILLA_LIVERPOOL_ROWS, monkeypatch)
        try:
            result = await create_code_from_pool(
                session, target_odds=3.5, max_legs=4,
                provider=FakeProvider(), client=FakeBookingClient(), verifier=verifier,
            )
        finally:
            await verifier.close()

    assert result["code"] == "VERIF1"
    homes = {item["home_team"] for item in result["matches"]}
    assert "Fulham" not in homes
    assert all(item["independent_verification"]["verified"] for item in result["matches"])
