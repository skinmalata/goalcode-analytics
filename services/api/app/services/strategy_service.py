from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MAX_POOL_HORIZON_HOURS, settings
from app.models.basketball import (
    BasketballCompetition, BasketballFixture, BasketballPrediction, BasketballTeam,
    StrategyGuard, StrategyPick, StrategyRun,
)
from app.models.football import Competition, DataProvider, Fixture, Team
from app.models.predictions import Prediction
from app.models.results import PredictionResult
from app.providers.basketball import BasketballProvider
from app.providers.football_data_csv import FootballDataCsvProvider
from app.providers.registry import get_default_provider, get_shared_sportybet_provider
from app.services.basketball_service import _naive_utc, pool_bounds, run_basketball_prediction_pipeline
from app.services.ingestion_service import run_ingestion
from app.services.prediction_service import run_prediction_pipeline


@dataclass
class PoolStatus:
    horizon_hours: int
    starts_at: str
    ends_at: str
    total_fixtures: int
    football_fixtures: int
    basketball_fixtures: int
    fresh_fixtures: int
    qualified_fixtures: int
    qualified_picks: int
    status: str
    reason: str


@dataclass
class Candidate:
    sport: str
    fixture_id: str
    kickoff_at: datetime
    competition: str
    match_label: str
    prediction_id: str
    market: str
    selection: str
    fair_odds: float
    probability: float
    selection_family: str | None
    evidence_sources: list[str]
    evidence_detail: dict[str, Any]
    wilson_lower: float
    p_value: float


@dataclass
class StrategyResult:
    run_id: str
    pool: PoolStatus
    guards_active: bool
    halted_reason: str | None
    candidates_checked: int
    picks: list[dict[str, Any]]
    rejection_ledger: list[dict[str, Any]] = field(default_factory=list)


async def ensure_guard(session: AsyncSession, sport: str = "all") -> StrategyGuard:
    guard = (await session.execute(select(StrategyGuard).where(StrategyGuard.sport == sport))).scalars().first()
    if guard is None:
        guard = StrategyGuard(
            sport=sport, is_active=True, pool_hours_max=settings.pool_horizon_hours,
            target_odds_min=settings.target_odds_min, target_odds_max=settings.target_odds_max,
            min_qualified_matches=settings.min_qualified_matches,
        )
        session.add(guard)
        await session.commit()
        guard.pool_hours_max = min(max(int(guard.pool_hours_max or 0), settings.pool_horizon_hours), MAX_POOL_HORIZON_HOURS)
    return guard


async def evaluate_guards(session: AsyncSession, guard: StrategyGuard) -> str | None:
    if not guard.is_active:
        return "Strategy guard is manually paused"
    recent = (await session.execute(
        select(PredictionResult).order_by(PredictionResult.settled_at.desc()).limit(60)
    )).scalars().all()
    if recent:
        cumulative = 0.0
        lowest = 0.0
        for row in reversed(recent):
            cumulative += float(row.profit_units or 0.0)
            lowest = min(lowest, cumulative)
        drawdown = max(0.0, -lowest) / 20.0
        if drawdown > guard.max_rolling_drawdown:
            return f"Auto-halt: recent drawdown {drawdown:.1%} exceeds {guard.max_rolling_drawdown:.1%} limit"
    return None


async def load_candidates(session: AsyncSession, guard: StrategyGuard) -> tuple[PoolStatus, list[Candidate]]:
    start, end = pool_bounds(guard.pool_hours_max)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    fresh_cutoff = now - timedelta(minutes=guard.min_freshness_minutes)

    football = (await session.execute(select(Fixture).where(
        Fixture.status == "scheduled", Fixture.kickoff_at >= start, Fixture.kickoff_at <= end,
    ))).scalars().all()
    basketball = (await session.execute(select(BasketballFixture).where(
        BasketballFixture.status == "scheduled", BasketballFixture.kickoff_at >= start, BasketballFixture.kickoff_at <= end,
    ))).scalars().all()
    f_by_id = {str(f.id): f for f in football}
    b_by_id = {str(f.id): f for f in basketball}
    f_teams = {str(t.id): t.name for t in (await session.execute(select(Team))).scalars().all()}
    f_comps = {str(c.id): c.name for c in (await session.execute(select(Competition))).scalars().all()}
    b_teams = {str(t.id): t.name for t in (await session.execute(select(BasketballTeam))).scalars().all()}
    b_comps = {str(c.id): c.name for c in (await session.execute(select(BasketballCompetition))).scalars().all()}

    fresh = sum(1 for f in football if f.statistics_last_synced_at and f.statistics_last_synced_at >= fresh_cutoff)
    fresh += sum(1 for f in basketball if f.statistics_last_synced_at and f.statistics_last_synced_at >= fresh_cutoff)
    candidates: list[Candidate] = []
    f_preds = (await session.execute(select(Prediction).where(
        Prediction.is_statistically_supported.is_(True),
        Prediction.fair_odds >= guard.target_odds_min,
        Prediction.fair_odds <= guard.target_odds_max,
        Prediction.fixture_id.in_(list(f_by_id)),
    ))).scalars().all()
    for p in f_preds:
        fixture = f_by_id[str(p.fixture_id)]
        detail = dict(p.evidence_detail or {})
        candidates.append(Candidate(
            sport="football", fixture_id=str(p.fixture_id), kickoff_at=fixture.kickoff_at,
            competition=f_comps.get(fixture.competition_id, "Football"),
            match_label=f"{f_teams.get(fixture.home_team_id, 'Home')} vs {f_teams.get(fixture.away_team_id, 'Away')}",
            prediction_id=str(p.id), market=str(p.market), selection=str(p.selection),
            fair_odds=float(p.fair_odds), probability=float(p.calibrated_probability),
            selection_family=p.selection_family, evidence_sources=list(p.evidence_sources or []),
            evidence_detail=detail,
            wilson_lower=float(detail.get("effective_wilson_lower") or detail.get("h2h", {}).get("wilson_lower") or detail.get("recent_form", {}).get("wilson_lower") or 0.0),
            p_value=float(detail.get("h2h", {}).get("p_value") if detail.get("h2h", {}).get("significant") else detail.get("recent_form", {}).get("p_value") or 1.0),
        ))

    b_preds = (await session.execute(select(BasketballPrediction).where(
        BasketballPrediction.is_statistically_supported.is_(True),
        BasketballPrediction.fair_odds >= guard.target_odds_min,
        BasketballPrediction.fair_odds <= guard.target_odds_max,
        BasketballPrediction.fixture_id.in_(list(b_by_id)),
    ))).scalars().all()
    for p in b_preds:
        fixture = b_by_id[str(p.fixture_id)]
        detail = dict(p.evidence_detail or {})
        candidates.append(Candidate(
            sport="basketball", fixture_id=str(p.fixture_id), kickoff_at=fixture.kickoff_at,
            competition=b_comps.get(fixture.competition_id, "Basketball"),
            match_label=f"{b_teams.get(fixture.home_team_id, 'Home')} vs {b_teams.get(fixture.away_team_id, 'Away')}",
            prediction_id=str(p.id), market=str(p.market), selection=str(p.selection),
            fair_odds=float(p.fair_odds), probability=float(p.calibrated_probability),
            selection_family=p.selection_family, evidence_sources=list(p.evidence_sources or []),
            evidence_detail=detail,
            wilson_lower=float(detail.get("effective_wilson_lower") or detail.get("h2h", {}).get("wilson_lower") or detail.get("recent_form", {}).get("wilson_lower") or 0.0),
            p_value=float(detail.get("h2h", {}).get("p_value") if detail.get("h2h", {}).get("significant") else detail.get("recent_form", {}).get("p_value") or 1.0),
        ))

    qualified_fixtures = len({(c.sport, c.fixture_id) for c in candidates})
    if qualified_fixtures >= guard.min_qualified_matches:
        status, reason = "healthy", f"{qualified_fixtures} qualified matches in the rolling {guard.pool_hours_max}h pool"
    elif qualified_fixtures > 0:
        status, reason = "thin", f"Only {qualified_fixtures} qualified matches in {guard.pool_hours_max}h; requiring {guard.min_qualified_matches}. Refresh data, never relax evidence standards."
    else:
        status, reason = "empty", f"No statistically supported 3–5 odds picks in the {guard.pool_hours_max}h pool. Refresh data; do not publish unproven picks."

    pool = PoolStatus(
        horizon_hours=guard.pool_hours_max, starts_at=start.isoformat(), ends_at=end.isoformat(),
        total_fixtures=len(football) + len(basketball),
        football_fixtures=len(football), basketball_fixtures=len(basketball),
        fresh_fixtures=fresh, qualified_fixtures=qualified_fixtures,
        qualified_picks=len(candidates), status=status, reason=reason,
    )
    return pool, candidates


_pool_refresh_lock = asyncio.Lock()


async def refresh_pool(session: AsyncSession, guard: StrategyGuard) -> list[str]:
    # The scheduler and a first builder request may both notice an empty pool.
    # Serialize refreshes in-process to avoid duplicate provider upserts.
    async with _pool_refresh_lock:
        return await _refresh_pool_unlocked(session, guard)


async def _refresh_pool_unlocked(session: AsyncSession, guard: StrategyGuard) -> list[str]:
    notes: list[str] = []
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    end = now + timedelta(hours=guard.pool_hours_max)
    provider = None
    try:
        shared_schedule = settings.football_data_provider == "sportybet"
        provider = get_shared_sportybet_provider() if shared_schedule else get_default_provider()
        if shared_schedule:
            # The resolver owns a process-wide, persistent SportyBet schedule
            # cache. Ingest its full index once, as WinFullTime does, instead of
            # rescanning every league for each calendar day in the 48h window.
            log = await run_ingestion(session, provider)
        else:
            async with provider.http.client:
                log = await run_ingestion(session, provider)
        notes.append(f"football schedule: {log.status}; {log.records_processed} records processed")
    except ValueError:
        notes.append("football provider credentials not configured; using stored fixtures")
    except Exception as exc:
        notes.append(f"football refresh failed: {type(exc).__name__}: {exc}")

    # SportyBet's website feed is undocumented and can change its markup. If it
    # fails or returns no upcoming football fixtures, use Football-Data's
    # keyless fixtures CSV as a schedule fallback. Never combine both feeds when
    # the primary feed is populated, which would duplicate matches in the pool.
    primary_has_fixtures = False
    if provider is not None and provider.slug == "sportybet":
        provider_id = (await session.execute(
            select(DataProvider.id).where(DataProvider.slug == provider.slug)
        )).scalar_one_or_none()
        if provider_id is not None:
            primary_has_fixtures = (await session.execute(
                select(Fixture.id).where(
                    Fixture.provider_id == provider_id,
                    Fixture.status == "scheduled",
                    Fixture.kickoff_at >= now,
                    Fixture.kickoff_at <= end,
                ).limit(1)
            )).first() is not None

        if not primary_has_fixtures:
            fallback = FootballDataCsvProvider()
            try:
                async with fallback.http.client:
                    log = await run_ingestion(session, fallback)
                    notes.append(f"football-data fallback: {log.status}; {log.records_processed} records processed")
            except Exception as exc:
                notes.append(f"football-data fallback failed: {type(exc).__name__}: {exc}")

    try:
        await run_prediction_pipeline(session, auto_publish=False)
    except Exception as exc:
        notes.append(f"prediction refresh failed: {type(exc).__name__}: {exc}")

    if settings.api_football_key:
        basketball_provider = BasketballProvider(settings.api_football_key)
        try:
            summary = await run_basketball_prediction_pipeline(session, basketball_provider)
            notes.append(f"basketball pool: {summary['fixtures_in_pool']} fixtures, {summary['predictions_created']} supported picks")
        except Exception as exc:
            notes.append(f"basketball refresh failed: {type(exc).__name__}: {exc}")
        finally:
            await basketball_provider.close()
    else:
        await run_basketball_prediction_pipeline(session)
        notes.append("basketball provider credentials not configured; using stored fixtures")
    return notes


def _rank_key(c: Candidate) -> tuple[float, float, float, str, str]:
    return (-c.wilson_lower, c.p_value, c.fair_odds, c.fixture_id, c.market)


async def select_picks(session: AsyncSession, guard: StrategyGuard, *, persist: bool = True) -> StrategyResult:
    halted_reason = await evaluate_guards(session, guard)
    pool, candidates = await load_candidates(session, guard)
    if pool.status == "empty":
        halted_reason = halted_reason or pool.reason

    ledger: list[dict[str, Any]] = []
    selected: list[Candidate] = []
    if halted_reason is None:
        per_fixture: dict[tuple[str, str], int] = defaultdict(int)
        per_family: dict[tuple[str, str, str | None], int] = defaultdict(int)
        per_day: dict[str, int] = defaultdict(int)
        for c in sorted(candidates, key=_rank_key):
            fixture_key = (c.sport, c.fixture_id)
            family_key = (*fixture_key, c.selection_family)
            day_key = c.kickoff_at.date().isoformat()
            reject: str | None = None
            if c.p_value > guard.max_p_value:
                reject = f"Evidence p-value {c.p_value:.3f} exceeds {guard.max_p_value}"
            elif c.wilson_lower < guard.min_wilson_lower:
                reject = f"Wilson lower bound {c.wilson_lower:.3f} below {guard.min_wilson_lower}"
            elif per_fixture[fixture_key] >= guard.max_picks_per_fixture:
                reject = "Fixture pick cap reached"
            elif per_family[family_key] >= 1:
                reject = "Correlated outcome family already selected for this fixture"
            elif sum(per_day.values()) >= guard.max_picks_per_day:
                reject = "Daily pick cap reached"
            if reject:
                ledger.append({"sport": c.sport, "fixture_id": c.fixture_id, "market": c.market, "reason": reject})
                continue
            selected.append(c)
            per_fixture[fixture_key] += 1
            per_family[family_key] += 1
            per_day[day_key] += 1
    else:
        ledger.append({"scope": "strategy", "reason": halted_reason})

    picks = [{
        "sport": c.sport, "fixture_id": c.fixture_id, "match_label": c.match_label,
        "competition": c.competition, "kickoff_at": _naive_utc(c.kickoff_at).isoformat(),
        "market": c.market, "selection": c.selection, "fair_odds": c.fair_odds,
        "probability": c.probability, "selection_family": c.selection_family,
        "evidence_sources": c.evidence_sources, "evidence_detail": c.evidence_detail,
        "rank": idx + 1,
    } for idx, c in enumerate(selected)]

    run = StrategyRun(
        sport="all", pool_hours=guard.pool_hours_max, pool_size=pool.total_fixtures,
        candidates_checked=len(candidates), picks_selected=len(picks),
        guards_active=halted_reason is None, halted_reason=halted_reason,
        rejection_ledger=ledger[:200],
    )
    if persist:
        session.add(run)
        await session.flush()
        for p in picks:
            session.add(StrategyPick(
                strategy_run_id=run.id, sport=p["sport"], fixture_id=p["fixture_id"],
                market=p["market"], selection=p["selection"], fair_odds=p["fair_odds"],
                selection_family=p["selection_family"], evidence_sources=p["evidence_sources"],
                evidence_detail=p["evidence_detail"], rank=p["rank"],
            ))
        for c in selected:
            model = Prediction if c.sport == "football" else BasketballPrediction
            row = await session.get(model, c.prediction_id)
            if row is not None:
                row.is_published = True
        await session.commit()
    return StrategyResult(
        run_id=str(run.id) if persist else "preview", pool=pool,
        guards_active=halted_reason is None, halted_reason=halted_reason,
        candidates_checked=len(candidates), picks=picks, rejection_ledger=ledger[:200],
    )


async def run_strategy(
    session: AsyncSession, *, refresh: bool = False
) -> StrategyResult:
    guard = await ensure_guard(session)
    refresh_notes = await refresh_pool(session, guard) if refresh else []
    result = await select_picks(session, guard, persist=True)
    if refresh_notes:
        result.rejection_ledger = [*refresh_notes, *result.rejection_ledger]
    return result
