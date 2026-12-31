from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import MAX_POOL_HORIZON_HOURS
from app.core.database import get_session
from app.models.basketball import (
    BasketballCompetition, BasketballFixture, BasketballTeam, StrategyPick, StrategyRun,
)
from app.models.football import Competition, Fixture, Team
from app.schemas.strategy import GuardPatch, StrategyRunRequest
from app.security.auth import AuthContext, record_audit, require_admin
from app.services.strategy_service import (
    ensure_guard, evaluate_guards, load_candidates, run_strategy,
)

router = APIRouter(prefix="/strategy", tags=["strategy"])


async def _enrich_picks(session: AsyncSession, picks: list[StrategyPick]) -> list[dict[str, Any]]:
    f_fixtures = {str(f.id): f for f in (await session.execute(select(Fixture))).scalars().all()}
    b_fixtures = {str(f.id): f for f in (await session.execute(select(BasketballFixture))).scalars().all()}
    f_teams = {str(t.id): t.name for t in (await session.execute(select(Team))).scalars().all()}
    f_comps = {str(c.id): c.name for c in (await session.execute(select(Competition))).scalars().all()}
    b_teams = {str(t.id): t.name for t in (await session.execute(select(BasketballTeam))).scalars().all()}
    b_comps = {str(c.id): c.name for c in (await session.execute(select(BasketballCompetition))).scalars().all()}
    out: list[dict[str, Any]] = []
    for p in picks:
        fixture = f_fixtures.get(str(p.fixture_id)) if p.sport == "football" else b_fixtures.get(str(p.fixture_id))
        teams = f_teams if p.sport == "football" else b_teams
        comps = f_comps if p.sport == "football" else b_comps
        out.append({
            "sport": p.sport, "fixture_id": str(p.fixture_id),
            "match_label": (f"{teams.get(fixture.home_team_id, 'Home')} vs {teams.get(fixture.away_team_id, 'Away')}"
                            if fixture is not None else f"{p.sport} #{str(p.fixture_id)[:8]}"),
            "competition": (comps.get(fixture.competition_id, p.sport.title())
                            if fixture is not None else p.sport.title()),
            "kickoff_at": fixture.kickoff_at.isoformat() if fixture is not None else None,
            "market": p.market, "selection": p.selection, "fair_odds": p.fair_odds,
            "selection_family": p.selection_family, "evidence_sources": p.evidence_sources,
            "evidence_detail": p.evidence_detail, "rank": p.rank,
        })
    return out


@router.get("/status")
async def strategy_status(session: AsyncSession = Depends(get_session)):
    guard = await ensure_guard(session)
    halted = await evaluate_guards(session, guard)
    pool, _candidates = await load_candidates(session, guard)
    return {
        "guards": {
            "is_active": guard.is_active,
            "halted_reason": halted,
            "pool_hours_max": guard.pool_hours_max,
            "max_picks_per_day": guard.max_picks_per_day,
            "max_picks_per_fixture": guard.max_picks_per_fixture,
            "target_odds_min": guard.target_odds_min,
            "target_odds_max": guard.target_odds_max,
            "max_p_value": guard.max_p_value,
            "min_wilson_lower": guard.min_wilson_lower,
            "min_freshness_minutes": guard.min_freshness_minutes,
            "max_rolling_drawdown": guard.max_rolling_drawdown,
            "min_qualified_matches": guard.min_qualified_matches,
        },
        "pool": pool.__dict__,
    }


@router.get("/picks")
async def strategy_picks(session: AsyncSession = Depends(get_session)):
    guard = await ensure_guard(session)
    pool, _candidates = await load_candidates(session, guard)
    run = (await session.execute(select(StrategyRun).order_by(StrategyRun.created_at.desc()))).scalars().first()
    if run is None:
        return {"run_id": None, "pool": pool.__dict__, "guards_active": False,
                "halted_reason": "No strategy run has executed yet", "picks": [], "rejection_ledger": []}
    picks = (await session.execute(select(StrategyPick).where(
        StrategyPick.strategy_run_id == run.id).order_by(StrategyPick.rank))).scalars().all()
    return {
        "run_id": str(run.id), "pool": pool.__dict__,
        "guards_active": run.guards_active, "halted_reason": run.halted_reason,
        "candidates_checked": run.candidates_checked,
        "picks": await _enrich_picks(session, picks),
        "rejection_ledger": run.rejection_ledger,
    }


@router.post("/run")
async def execute_strategy(
    body: StrategyRunRequest,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    result = await run_strategy(session, refresh=body.refresh)
    await record_audit(session, auth=auth, action="strategy.run", resource_type="strategy",
                       resource_id=result.run_id, request=request,
                       details={"refresh": body.refresh, "picks": len(result.picks), "halted_reason": result.halted_reason})
    return {
        "run_id": result.run_id, "pool": result.pool.__dict__,
        "guards_active": result.guards_active, "halted_reason": result.halted_reason,
        "candidates_checked": result.candidates_checked, "picks": result.picks,
        "rejection_ledger": result.rejection_ledger,
    }


@router.patch("/guard")
async def update_guard(
    body: GuardPatch,
    request: Request,
    auth: AuthContext = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    guard = await ensure_guard(session)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(guard, key, value)
    guard.pool_hours_max = min(int(guard.pool_hours_max), MAX_POOL_HORIZON_HOURS)
    guard.target_odds_max = max(guard.target_odds_max, guard.target_odds_min)
    await session.commit()
    await record_audit(session, auth=auth, action="strategy.guard.update", resource_type="strategy",
                       resource_id=guard.id, request=request, details=body.model_dump(exclude_none=True))
    return {"guards": {c.name: getattr(guard, c.name) for c in guard.__table__.columns}}
