from __future__ import annotations

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.providers.manual import ManualProvider
from app.providers.registry import configured_provider_slugs, get_default_provider
from app.providers.sportybet import SportyBetProvider
from app.services.ingestion_service import run_ingestion

PAYLOAD = {
    "countries": [{"external_id": "ENG", "name": "England", "code": "ENG"}],
    "competitions": [{"external_id": "EPL", "name": "Premier League", "country_external_id": "ENG"}],
    "seasons": [{"external_id": "2026", "competition_external_id": "EPL", "name": "2026", "year": 2026, "is_current": True}],
    "teams": [
        {"external_id": "T1", "name": "Home FC", "competition_external_id": "EPL"},
        {"external_id": "T2", "name": "Away FC", "competition_external_id": "EPL"},
    ],
    "fixtures": [
        {
            "external_id": "F1",
            "competition_external_id": "EPL",
            "season_external_id": "2026",
            "home_team_external_id": "T1",
            "away_team_external_id": "T2",
            "kickoff_at": "2026-12-29T20:00:00+00:00",
            "status": "scheduled",
        }
    ],
}


@pytest.mark.asyncio
async def test_manual_provider_used_without_api_keys(monkeypatch):
    monkeypatch.setattr(settings, "api_football_key", "")
    monkeypatch.setattr(settings, "sportmonks_api_key", "")
    monkeypatch.setattr(settings, "football_data_api_key", "")

    assert configured_provider_slugs() == ["sportybet", "football-data-csv", "manual"]
    assert isinstance(get_default_provider(), SportyBetProvider)


@pytest.mark.asyncio
async def test_manual_provider_reads_local_fixtures(monkeypatch):
    monkeypatch.setattr(ManualProvider, "_load", lambda self: PAYLOAD)
    provider = ManualProvider("nonexistent.json")

    assert len(await provider.get_countries()) == 1
    assert len(await provider.get_competitions("ENG")) == 1
    assert len(await provider.get_seasons("EPL")) == 1
    assert len(await provider.get_teams("EPL")) == 2
    fixtures = await provider.get_fixtures(date="2026-12-29", competition_external_id="EPL")
    assert len(fixtures) == 1
    assert fixtures[0].status == "scheduled"


@pytest.mark.asyncio
async def test_manual_ingestion_succeeds_with_empty_dataset(client, monkeypatch):
    monkeypatch.setattr(ManualProvider, "_load", lambda self: {})
    async with SessionLocal() as session:
        log = await run_ingestion(session, ManualProvider("nonexistent.json"))
    assert log.status == "completed"
    assert log.records_processed == 0
