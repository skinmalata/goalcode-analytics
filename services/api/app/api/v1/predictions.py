from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.config import settings
from app.core.errors import NotFoundError
from app.models.football import Competition, Fixture, Team
from app.models.predictions import Prediction, PredictionFeature
from app.schemas.common import Paginated
from app.schemas.predictions import PerformanceSummary, PredictionFeatureOut, PredictionOut
from app.services.performance_service import get_performance_summary

router = APIRouter(prefix="/predictions", tags=["predictions"])


async def _enrich(session: AsyncSession, predictions: list[Prediction]) -> list[PredictionOut]:
    if not predictions:
        return []
    fixture_ids = {p.fixture_id for p in predictions}
    fixtures = {str(f.id): f for f in (await session.execute(select(Fixture).where(Fixture.id.in_(fixture_ids)))).scalars()}
    team_ids = {tid for f in fixtures.values() for tid in (f.home_team_id, f.away_team_id)}
    teams = {str(t.id): t.name for t in (await session.execute(select(Team).where(Team.id.in_(team_ids)))).scalars()} if team_ids else {}
    comp_ids = {f.competition_id for f in fixtures.values()}
    comps = {str(c.id): c.name for c in (await session.execute(select(Competition).where(Competition.id.in_(comp_ids)))).scalars()} if comp_ids else {}
    result = []
    for p in predictions:
        out = PredictionOut.model_validate(p)
        f = fixtures.get(str(p.fixture_id))
        if f:
            out.fixture = {
                "id": str(f.id),
                "kickoff_at": f.kickoff_at.isoformat(),
                "status": f.status,
                "home_team": teams.get(str(f.home_team_id), "Home"),
                "away_team": teams.get(str(f.away_team_id), "Away"),
                "competition": comps.get(str(f.competition_id), ""),
                "competition_id": str(f.competition_id),
            }
        result.append(out)
    return result


@router.get("", response_model=Paginated[PredictionOut])
async def list_predictions(
    date_filter: date | None = Query(default=None, alias="date"),
    competition_id: str | None = None,
    market: str | None = None,
    min_probability: float | None = Query(default=None, ge=0, le=1),
    target_odds_min: float | None = Query(default=None, ge=1),
    target_odds_max: float | None = Query(default=None, ge=1),
    evidence_only: bool = False,
    within_pool: bool = False,
    selection_family: str | None = None,
    published_only: bool = True,
    search: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> Paginated[PredictionOut]:
    query = select(Prediction).join(Fixture, Fixture.id == Prediction.fixture_id)
    count_query = select(func.count()).select_from(Prediction).join(Fixture, Fixture.id == Prediction.fixture_id)
    if within_pool:
        pool_start = datetime.now(timezone.utc).replace(tzinfo=None)
        pool_end = pool_start + timedelta(hours=min(settings.pool_horizon_hours, 48))
        query = query.where(Fixture.kickoff_at >= pool_start, Fixture.kickoff_at <= pool_end)
        count_query = count_query.where(Fixture.kickoff_at >= pool_start, Fixture.kickoff_at <= pool_end)
    if date_filter:
        start = datetime(date_filter.year, date_filter.month, date_filter.day)
        end = datetime(date_filter.year, date_filter.month, date_filter.day, 23, 59, 59, 999999)
        query = query.where(Fixture.kickoff_at >= start, Fixture.kickoff_at <= end)
        count_query = count_query.where(Fixture.kickoff_at >= start, Fixture.kickoff_at <= end)
    if competition_id:
        query = query.where(Fixture.competition_id == competition_id)
        count_query = count_query.where(Fixture.competition_id == competition_id)
    if market:
        query = query.where(Prediction.market == market)
        count_query = count_query.where(Prediction.market == market)
    if min_probability is not None:
        query = query.where(Prediction.calibrated_probability >= min_probability)
        count_query = count_query.where(Prediction.calibrated_probability >= min_probability)
    if target_odds_min is not None:
        query = query.where(Prediction.fair_odds >= target_odds_min)
        count_query = count_query.where(Prediction.fair_odds >= target_odds_min)
    if target_odds_max is not None:
        query = query.where(Prediction.fair_odds <= target_odds_max)
        count_query = count_query.where(Prediction.fair_odds <= target_odds_max)
    if evidence_only:
        query = query.where(Prediction.is_statistically_supported.is_(True))
        count_query = count_query.where(Prediction.is_statistically_supported.is_(True))
    if selection_family:
        query = query.where(Prediction.selection_family == selection_family)
        count_query = count_query.where(Prediction.selection_family == selection_family)
    if published_only:
        query = query.where(Prediction.is_published.is_(True))
        count_query = count_query.where(Prediction.is_published.is_(True))
    if search:
        pattern = f"%{search.strip()}%"
        query = query.join(Team, or_(Team.id == Fixture.home_team_id, Team.id == Fixture.away_team_id)).where(Team.name.ilike(pattern)).distinct()
        count_query = count_query.join(Team, or_(Team.id == Fixture.home_team_id, Team.id == Fixture.away_team_id)).where(Team.name.ilike(pattern)).distinct()

    total = (await session.execute(count_query)).scalar_one()
    rows = (await session.execute(query.order_by(Prediction.calibrated_probability.desc(), Fixture.kickoff_at).offset(offset).limit(limit))).scalars().all()
    return Paginated(items=await _enrich(session, list(rows)), total=total, limit=limit, offset=offset)


@router.get("/today", response_model=list[PredictionOut])
async def today_predictions(session: AsyncSession = Depends(get_session)):
    today = date.today()
    return (await list_predictions(date_filter=today, published_only=True, limit=200, session=session)).items


@router.get("/performance", response_model=PerformanceSummary)
async def prediction_performance(session: AsyncSession = Depends(get_session)):
    return await get_performance_summary(session)


@router.get("/features/{fixture_id}", response_model=list[PredictionFeatureOut])
async def fixture_features(fixture_id: str, session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(PredictionFeature).where(PredictionFeature.fixture_id == fixture_id))).scalars()
    return [PredictionFeatureOut.model_validate(r) for r in rows]


@router.get("/{prediction_id}", response_model=PredictionOut)
async def get_prediction(prediction_id: str, session: AsyncSession = Depends(get_session)):
    row = (await session.execute(select(Prediction).where(Prediction.id == prediction_id))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Prediction not found")
    return (await _enrich(session, [row]))[0]
