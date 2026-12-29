from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.basketball import BasketballFixture, StrategyGuard
from app.models.football import DataProvider, Fixture
from app.models.predictions import ModelVersion
from app.services.basketball_service import generate_basketball_fixture_predictions, run_basketball_prediction_pipeline
from app.services.prediction_service import run_prediction_pipeline
from app.services import strategy_service


@pytest.mark.asyncio
async def test_48h_pool_and_multi_sport_strategy(client):
    ac, ids = client
    status = await ac.get("/api/v1/strategy/status")
    assert status.status_code == 200
    data = status.json()
    assert data["pool"]["horizon_hours"] == 48
    assert data["pool"]["football_fixtures"] == 2
    assert data["pool"]["basketball_fixtures"] == 3

    async with SessionLocal() as session:
        model = (await session.execute(select(ModelVersion).where(ModelVersion.is_active.is_(True)))).scalars().first()
        future = Fixture(
            id=str(uuid.uuid4()), provider_id=ids["provider"], external_id="outside-window",
            competition_id=ids["competition"], home_team_id=ids["teams"][0], away_team_id=ids["teams"][1],
            kickoff_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=72),
            status="scheduled", statistics_last_synced_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        session.add(future)
        await session.commit()
        await run_prediction_pipeline(session, auto_publish=False)
        bk_summary = await run_basketball_prediction_pipeline(session)
        assert bk_summary["fixtures_in_pool"] == 3
        assert bk_summary["predictions_created"] > 0

    run = await ac.post("/api/v1/strategy/run", json={"refresh": False}, headers={"x-test-role": "admin"})
    assert run.status_code == 200
    body = run.json()
    assert body["guards_active"] is True
    assert body["pool"]["status"] == "healthy"
    assert body["pool"]["qualified_fixtures"] >= 3
    assert len(body["picks"]) > 0
    assert {p["sport"] for p in body["picks"]} == {"football", "basketball"}
    assert all(3.0 <= p["fair_odds"] <= 5.0 for p in body["picks"])
    assert all(p["evidence_sources"] for p in body["picks"])
    assert all("48-hour" in p["reason"] for p in body["rejection_ledger"] if "48-hour" in str(p.get("reason", "")))

    picks = await ac.get("/api/v1/strategy/picks")
    assert picks.status_code == 200
    assert picks.json()["run_id"] == body["run_id"]
    assert picks.json()["picks"]


@pytest.mark.asyncio
async def test_strategy_guard_halt_and_caps(client):
    ac, _ids = client
    assert (await ac.get("/api/v1/strategy/status")).status_code == 200
    async with SessionLocal() as session:
        await run_basketball_prediction_pipeline(session)
        await run_prediction_pipeline(session, auto_publish=False)
        guard = (await session.execute(select(StrategyGuard))).scalars().first()
        guard.max_picks_per_day = 2
        guard.max_picks_per_fixture = 1
        await session.commit()

    run = await ac.post("/api/v1/strategy/run", json={"refresh": False}, headers={"x-test-role": "admin"})
    assert run.status_code == 200
    assert 0 < len(run.json()["picks"]) <= 2

    patch = await ac.patch("/api/v1/strategy/guard", json={"is_active": False}, headers={"x-test-role": "admin"})
    assert patch.status_code == 200
    halted = await ac.post("/api/v1/strategy/run", json={"refresh": False}, headers={"x-test-role": "admin"})
    assert halted.status_code == 200
    assert halted.json()["guards_active"] is False
    assert halted.json()["picks"] == []
    assert "paused" in halted.json()["halted_reason"].lower()


@pytest.mark.asyncio
async def test_sportybet_pool_refresh_ingests_schedule_once(client, monkeypatch):
    calls = []

    class CachedSportyBet:
        slug = "sportybet"

    async def fake_ingestion(_session, provider, **kwargs):
        calls.append((provider.slug, kwargs))
        return SimpleNamespace(status="completed", records_processed=7)

    async def fake_predictions(*_args, **_kwargs):
        return SimpleNamespace(predictions_created=0)

    async def fake_basketball(*_args, **_kwargs):
        return {"fixtures_in_pool": 0, "predictions_created": 0}

    monkeypatch.setattr(strategy_service.settings, "football_data_provider", "sportybet")
    monkeypatch.setattr(strategy_service, "get_shared_sportybet_provider", lambda: CachedSportyBet())
    monkeypatch.setattr(strategy_service, "run_ingestion", fake_ingestion)
    monkeypatch.setattr(strategy_service, "run_prediction_pipeline", fake_predictions)
    monkeypatch.setattr(strategy_service, "run_basketball_prediction_pipeline", fake_basketball)

    async with SessionLocal() as session:
        notes = await strategy_service.refresh_pool(session, SimpleNamespace(pool_hours_max=48))

    assert calls[0] == ("sportybet", {})
    assert len(calls) == 2  # one SportyBet index pass and one CSV fallback pass
    assert "football schedule: completed; 7 records processed" in notes
