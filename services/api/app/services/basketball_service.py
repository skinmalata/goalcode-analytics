from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MAX_POOL_HORIZON_HOURS, settings
from app.models.basketball import (
    BasketballCompetition, BasketballFixture, BasketballHeadToHead,
    BasketballPrediction, BasketballTeam,
)
from app.providers.basketball import BasketballProvider
from packages.prediction_engine.basketball import (
    BasketballFeatures, basketball_grade_fn, generate_basketball_predictions,
)
from packages.prediction_engine.evidence.selection import assess_evidence


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).replace(tzinfo=None)


def pool_bounds(hours: int | None = None) -> tuple[datetime, datetime]:
    now = _utcnow().replace(tzinfo=None)
    return now, now + timedelta(hours=min(int(hours or settings.pool_horizon_hours), MAX_POOL_HORIZON_HOURS))


async def upsert_basketball_fixtures(
    session: AsyncSession, provider: BasketballProvider
) -> tuple[int, str]:
    start, end = pool_bounds()
    rows = await provider.get_fixtures(
        from_date=start.date().isoformat(),
        to_date=(end.date() + timedelta(days=1)).isoformat(),
    )
    created = 0
    for item in rows:
        kickoff = _parse_utc(item.kickoff_at)
        if not (start <= kickoff <= end):
            continue
        comp = (await session.execute(select(BasketballCompetition).where(
            BasketballCompetition.provider_id == "basketball-provider",
            BasketballCompetition.external_id == item.competition_external_id,
        ))).scalars().first()
        if comp is None:
            comp = BasketballCompetition(
                provider_id="basketball-provider", external_id=item.competition_external_id,
                name=item.competition_external_id,
            )
            session.add(comp)
            await session.flush()
        teams = []
        for external_id in (item.home_team_external_id, item.away_team_external_id):
            team = (await session.execute(select(BasketballTeam).where(
                BasketballTeam.external_id == external_id,
            ))).scalars().first()
            if team is None:
                team = BasketballTeam(provider_id="basketball-provider", external_id=external_id, name=external_id)
                session.add(team)
                await session.flush()
            teams.append(team)
        existing = (await session.execute(select(BasketballFixture).where(
            BasketballFixture.external_id == item.external_id,
        ))).scalars().first()
        if existing is None:
            session.add(BasketballFixture(
                provider_id="basketball-provider",
                external_id=item.external_id,
                competition_id=comp.id,
                home_team_id=teams[0].id,
                away_team_id=teams[1].id,
                kickoff_at=kickoff,
                status=item.status,
                home_score=item.home_score,
                away_score=item.away_score,
                statistics_last_synced_at=_utcnow().replace(tzinfo=None),
            ))
            created += 1
        else:
            existing.status = item.status
            existing.kickoff_at = kickoff
            existing.home_score = item.home_score
            existing.away_score = item.away_score
            existing.statistics_last_synced_at = _utcnow().replace(tzinfo=None)
    await session.commit()
    return created, "ok"


async def ingest_basketball_history(
    session: AsyncSession, provider: BasketballProvider, *, games_per_team: int = 20
) -> int:
    start, end = pool_bounds()
    fixtures = (await session.execute(select(BasketballFixture).where(
        BasketballFixture.kickoff_at >= start, BasketballFixture.kickoff_at <= end,
    ))).scalars().all()
    external_to_id = {t.external_id: str(t.id) for t in (await session.execute(select(BasketballTeam))).scalars()}
    known_external = {str(t.id): t.external_id for t in (await session.execute(select(BasketballTeam))).scalars()}
    seen: set[tuple[str, str, datetime]] = set()
    inserted = 0
    for fixture in fixtures:
        for team_id in (fixture.home_team_id, fixture.away_team_id):
            ext = known_external.get(str(team_id))
            if not ext:
                continue
            for game in await provider.get_recent_games(ext, last=games_per_team):
                home_id = external_to_id.get(game.opponent_external_id) if not game.is_home else str(team_id)
                away_id = external_to_id.get(game.opponent_external_id) if game.is_home else str(team_id)
                played_at = _parse_utc(game.played_at)
                if not home_id or not away_id or played_at >= fixture.kickoff_at:
                    continue
                key = (home_id, away_id, played_at)
                if key in seen:
                    continue
                seen.add(key)
                session.add(BasketballHeadToHead(
                    home_team_id=home_id, away_team_id=away_id, played_at=played_at,
                    home_score=game.points_for if game.is_home else game.points_against,
                    away_score=game.points_against if game.is_home else game.points_for,
                    status="finished",
                ))
                inserted += 1
    await session.commit()
    return inserted


async def _load_basketball_history(session: AsyncSession, fixture: BasketballFixture) -> list[dict[str, Any]]:
    rows = (await session.execute(
        select(BasketballHeadToHead)
        .where(BasketballHeadToHead.status == "finished")
        .order_by(BasketballHeadToHead.played_at.desc())
        .limit(500)
    )).scalars().all()
    kickoff = fixture.kickoff_at
    return [{
        "played_at": r.played_at.isoformat(),
        "home_team_id": str(r.home_team_id),
        "away_team_id": str(r.away_team_id),
        "home_score": int(r.home_score),
        "away_score": int(r.away_score),
    } for r in rows if kickoff and r.played_at < kickoff]


async def generate_basketball_fixture_predictions(
    session: AsyncSession,
    fixture: BasketballFixture,
    *,
    target_odds_min: float = settings.target_odds_min,
    target_odds_max: float = settings.target_odds_max,
    min_freshness_minutes: int = 180,
    horizon_hours: int = settings.pool_horizon_hours,
) -> tuple[list[BasketballPrediction], list[str]]:
    now = _utcnow().replace(tzinfo=None)
    kickoff = fixture.kickoff_at
    start, end = pool_bounds(horizon_hours)
    if fixture.status != "scheduled" or kickoff is None or not (start <= kickoff <= end):
        return [], ["Fixture is outside the 48-hour scheduled pool"]
    if fixture.statistics_last_synced_at is not None:
        age = (now - fixture.statistics_last_synced_at).total_seconds() / 60.0
        if age > min_freshness_minutes:
            return [], [f"Basketball fixture statistics are stale ({age:.0f} minutes old)"]
    history = await _load_basketball_history(session, fixture)
    home_id, away_id = str(fixture.home_team_id), str(fixture.away_team_id)
    home_recent: list[tuple[int, int]] = []
    away_recent: list[tuple[int, int]] = []
    for m in history:
        h, a, mh, ma = m["home_team_id"], m["away_team_id"], m["home_score"], m["away_score"]
        if h == home_id:
            home_recent.append((mh, ma))
        elif a == home_id:
            home_recent.append((ma, mh))
        if h == away_id:
            away_recent.append((mh, ma))
        elif a == away_id:
            away_recent.append((ma, mh))
    if len(home_recent) < 5 or len(away_recent) < 5:
        return [], [f"Insufficient basketball history: home={len(home_recent)}, away={len(away_recent)}, required=5"]
    features = BasketballFeatures(home_recent=home_recent, away_recent=away_recent)
    generated = generate_basketball_predictions(features)

    existing = (await session.execute(select(BasketballPrediction).where(
        BasketballPrediction.fixture_id == fixture.id,
    ))).scalars().all()
    existing_keys = {(str(p.market), str(p.selection)) for p in existing}
    created: list[BasketballPrediction] = []
    for item in generated:
        evidence = assess_evidence(
            market=item.market, selection=item.selection, model_probability=item.raw_probability,
            home_team_id=home_id, away_team_id=away_id, h2h_matches=history, recent_matches=history,
            min_odds=target_odds_min, max_odds=target_odds_max, grade_fn=basketball_grade_fn,
        )
        if not evidence.is_statistically_supported or (item.market, item.selection) in existing_keys:
            continue
        prediction = BasketballPrediction(
            fixture_id=fixture.id,
            model_version_id="basketball-points-v1",
            market=item.market,
            selection=item.selection,
            raw_probability=item.raw_probability,
            calibrated_probability=item.raw_probability,
            fair_odds=item.fair_odds,
            selection_family=evidence.family,
            is_statistically_supported=True,
            evidence_sources=evidence.sources,
            evidence_detail=evidence.as_dict(),
            confidence_label="low",
            confidence_score=round(evidence.as_dict().get("effective_wilson_lower", 0.0), 4),
            is_published=False,
        )
        session.add(prediction)
        await session.flush()
        created.append(prediction)
        existing_keys.add((item.market, item.selection))
    return created, []


async def run_basketball_prediction_pipeline(
    session: AsyncSession, provider: BasketballProvider | None = None
) -> dict[str, Any]:
    start, end = pool_bounds()
    created_fixtures = 0
    history_rows = 0
    if provider is not None:
        created_fixtures, _ = await upsert_basketball_fixtures(session, provider)
        history_rows = await ingest_basketball_history(session, provider)
    fixtures = (await session.execute(select(BasketballFixture).where(
        BasketballFixture.status == "scheduled",
        BasketballFixture.kickoff_at >= start,
        BasketballFixture.kickoff_at <= end,
    ).order_by(BasketballFixture.kickoff_at))).scalars().all()
    created_predictions = 0
    rejected: list[dict[str, Any]] = []
    for fixture in fixtures:
        created, reasons = await generate_basketball_fixture_predictions(session, fixture)
        created_predictions += len(created)
        if reasons and not created:
            rejected.append({"fixture_id": str(fixture.id), "reasons": reasons})
    await session.commit()
    return {
        "fixtures_in_pool": len(fixtures),
        "fixtures_ingested": created_fixtures,
        "history_rows_ingested": history_rows,
        "predictions_created": created_predictions,
        "fixtures_rejected": len(rejected),
        "rejection_reasons": rejected,
    }
