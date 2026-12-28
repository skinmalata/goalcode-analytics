from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.football import (
    Competition, Country, DataProvider, Fixture, FixtureStatistic, OddsSnapshot,
    ProviderPayload, ProviderSyncLog, Season, Team,
)
from app.providers.base import Capability, FootballProvider

logger = get_logger("services.ingestion")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _provider_row(session: AsyncSession, provider: FootballProvider) -> DataProvider:
    row = (await session.execute(select(DataProvider).where(DataProvider.slug == provider.slug))).scalar_one_or_none()
    if row is None:
        row = DataProvider(
            name=provider.name,
            slug=provider.slug,
            base_url=getattr(provider.http, "base_url", ""),
            api_key_env_var={
                "api-football": "API_FOOTBALL_KEY",
                "sportmonks": "SPORTMONKS_API_KEY",
                "football-data-org": "FOOTBALL_DATA_API_KEY",
            }.get(provider.slug, ""),
            is_active=True,
            capabilities={c.value: provider.supports(c) for c in Capability},
        )
        session.add(row)
        await session.flush()
    return row


async def record_payload(session: AsyncSession, provider_id: str, endpoint: str, payload: Any, external_id: str | None = None) -> None:
    encoded = json.dumps(payload, sort_keys=True, default=str)
    digest = hashlib.sha256(encoded.encode()).hexdigest()
    existing = (await session.execute(
        select(ProviderPayload).where(
            ProviderPayload.provider_id == provider_id,
            ProviderPayload.endpoint == endpoint,
            ProviderPayload.external_id == external_id,
        )
    )).scalar_one_or_none()
    if existing is None:
        session.add(ProviderPayload(provider_id=provider_id, endpoint=endpoint, external_id=external_id,
                                    payload=payload if isinstance(payload, dict) else {"data": payload},
                                    response_hash=digest, received_at=_utcnow()))
    elif existing.response_hash != digest:
        existing.payload = payload if isinstance(payload, dict) else {"data": payload}
        existing.response_hash = digest
        existing.received_at = _utcnow()


async def upsert_countries(session: AsyncSession, provider_id: str, items: list[Any]) -> int:
    existing = {str(c.external_id): c for c in (await session.execute(
        select(Country).where(Country.provider_id == provider_id)
    )).scalars()}
    count = 0
    for item in items:
        row = existing.get(item.external_id)
        if row is None:
            session.add(Country(provider_id=provider_id, external_id=item.external_id, name=item.name, code=item.code))
            count += 1
        else:
            row.name, row.code = item.name, item.code
    return count


async def upsert_competitions(session: AsyncSession, provider_id: str, items: list[Any]) -> int:
    existing = {str(c.external_id): c for c in (await session.execute(
        select(Competition).where(Competition.provider_id == provider_id)
    )).scalars()}
    countries = {str(c.external_id): str(c.id) for c in (await session.execute(
        select(Country).where(Country.provider_id == provider_id)
    )).scalars()}
    count = 0
    for item in items:
        row = existing.get(item.external_id)
        country_id = countries.get(item.country_external_id) if item.country_external_id else None
        if row is None:
            session.add(Competition(provider_id=provider_id, country_id=country_id, external_id=item.external_id,
                                    name=item.name, short_name=item.short_name, competition_type=item.competition_type))
            count += 1
        else:
            row.name, row.country_id, row.competition_type = item.name, country_id, item.competition_type
    return count


async def upsert_seasons(session: AsyncSession, provider_id: str, competition_id: str, items: list[Any]) -> int:
    existing = {str(s.year): s for s in (await session.execute(
        select(Season).where(Season.competition_id == competition_id)
    )).scalars()}
    count = 0
    for item in items:
        row = existing.get(str(item.year))
        if row is None:
            session.add(Season(competition_id=competition_id, provider_id=provider_id, external_id=item.external_id,
                               name=item.name, year=item.year, is_current=item.is_current))
            count += 1
        else:
            row.is_current = item.is_current
            row.external_id = item.external_id
    return count


async def upsert_teams(session: AsyncSession, provider_id: str, items: list[Any]) -> int:
    existing = {str(t.external_id): t for t in (await session.execute(
        select(Team).where(Team.provider_id == provider_id)
    )).scalars()}
    count = 0
    for item in items:
        row = existing.get(item.external_id)
        if row is None:
            session.add(Team(provider_id=provider_id, external_id=item.external_id, name=item.name,
                             short_name=item.short_name, logo_url=item.logo_url))
            count += 1
        else:
            row.name, row.short_name, row.logo_url = item.name, item.short_name, item.logo_url
    return count


async def upsert_fixtures(session: AsyncSession, provider_id: str, items: list[Any]) -> tuple[int, int]:
    existing = {str(f.external_id): f for f in (await session.execute(
        select(Fixture).where(Fixture.provider_id == provider_id)
    )).scalars()}
    competitions = {str(c.external_id): str(c.id) for c in (await session.execute(select(Competition))).scalars()}
    seasons = {str(s.external_id): str(s.id) for s in (await session.execute(select(Season))).scalars()}
    teams = {str(t.external_id): str(t.id) for t in (await session.execute(select(Team))).scalars()}
    created = updated = 0
    for item in items:
        competition_id = competitions.get(item.competition_external_id)
        home_id = teams.get(item.home_team_external_id)
        away_id = teams.get(item.away_team_external_id)
        if not competition_id or not home_id or not away_id:
            logger.warning("fixture_skipped_missing_reference", external_id=item.external_id)
            continue
        kickoff = datetime.fromisoformat(item.kickoff_at.replace("Z", "+00:00"))
        kickoff = (kickoff if kickoff.tzinfo else kickoff.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
        row = existing.get(item.external_id)
        if row is None:
            session.add(Fixture(
                provider_id=provider_id, external_id=item.external_id, competition_id=competition_id,
                season_id=seasons.get(item.season_external_id) if item.season_external_id else None,
                home_team_id=home_id, away_team_id=away_id, kickoff_at=kickoff, status=item.status,
                home_score=item.home_score, away_score=item.away_score,
                half_time_home_score=item.half_time_home_score, half_time_away_score=item.half_time_away_score,
                round=item.round, statistics_last_synced_at=_utcnow() if item.status == "finished" else None,
            ))
            created += 1
        else:
            row.status = item.status
            row.home_score = item.home_score
            row.away_score = item.away_score
            row.half_time_home_score = item.half_time_home_score
            row.half_time_away_score = item.half_time_away_score
            row.kickoff_at = kickoff
            updated += 1
    return created, updated


async def run_ingestion(
    session: AsyncSession,
    provider: FootballProvider,
    *,
    date: str | None = None,
    competition_external_ids: list[str] | None = None,
) -> ProviderSyncLog:
    provider_row = await _provider_row(session, provider)
    log = ProviderSyncLog(provider_id=provider_row.id, job_name="fixture-ingestion", status="running", started_at=_utcnow())
    session.add(log)
    await session.flush()
    processed = created = 0
    try:
        if provider.supports(Capability.COUNTRIES):
            countries = await provider.get_countries()
            await record_payload(session, provider_row.id, "countries", [c.__dict__ for c in countries])
            created += await upsert_countries(session, provider_row.id, countries)
            processed += len(countries)
        comps = []
        if provider.supports(Capability.COMPETITIONS):
            for country_id in ([None] if not competition_external_ids else competition_external_ids):
                batch = await provider.get_competitions(country_id)
                comps.extend(batch)
                processed += len(batch)
        await record_payload(session, provider_row.id, "competitions", [c.__dict__ for c in comps])
        created += await upsert_competitions(session, provider_row.id, comps)

        comp_rows = (await session.execute(select(Competition).where(Competition.provider_id == provider_row.id))).scalars().all()
        for comp in comp_rows:
            if competition_external_ids and comp.external_id not in competition_external_ids:
                continue
            if provider.supports(Capability.SEASONS):
                seasons = await provider.get_seasons(comp.external_id)
                created += await upsert_seasons(session, provider_row.id, str(comp.id), seasons)
                processed += len(seasons)
            season_external_id = next((s.external_id for s in seasons if s.is_current), None) if provider.supports(Capability.SEASONS) else None
            if provider.supports(Capability.TEAMS):
                teams = await provider.get_teams(comp.external_id, season_external_id)
                await record_payload(session, provider_row.id, f"teams/{comp.external_id}", [t.__dict__ for t in teams])
                created += await upsert_teams(session, provider_row.id, teams)
                processed += len(teams)
            fixtures = await provider.get_fixtures(date=date, competition_external_id=comp.external_id, season_external_id=season_external_id)
            await record_payload(session, provider_row.id, f"fixtures/{comp.external_id}", [f.raw for f in fixtures])
            c, _u = await upsert_fixtures(session, provider_row.id, fixtures)
            created += c
            processed += len(fixtures)

        fixture_rows = (await session.execute(select(Fixture).where(Fixture.provider_id == provider_row.id))).scalars().all()
        if provider.supports(Capability.FIXTURE_STATISTICS):
            for fixture in fixture_rows[:50]:
                stats = await provider.get_fixture_statistics(fixture.external_id)
                for stat in stats:
                    team_row = (await session.execute(select(Team).where(
                        Team.provider_id == provider_row.id, Team.external_id == stat.team_external_id
                    ))).scalar_one_or_none()
                    if team_row is None:
                        continue
                    existing = (await session.execute(select(FixtureStatistic).where(
                        FixtureStatistic.fixture_id == fixture.id,
                        FixtureStatistic.team_id == team_row.id,
                        FixtureStatistic.period == stat.period,
                    ))).scalar_one_or_none()
                    values = dict(possession=stat.possession, shots=stat.shots, shots_on_target=stat.shots_on_target,
                                  corners=stat.corners, yellow_cards=stat.yellow_cards, red_cards=stat.red_cards, fouls=stat.fouls)
                    if existing is None:
                        session.add(FixtureStatistic(fixture_id=fixture.id, team_id=team_row.id, period=stat.period, **values))
                        created += 1
                    else:
                        for k, v in values.items():
                            setattr(existing, k, v)
                fixture.statistics_last_synced_at = _utcnow()
                processed += len(stats)

        log.status = "completed"
        log.records_processed = processed
        log.records_created = created
        log.finished_at = _utcnow()
        await session.commit()
    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)[:1000]
        log.finished_at = _utcnow()
        await session.commit()
        raise
    return log
