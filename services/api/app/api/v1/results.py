from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.models.results import MatchResult, PredictionResult
from app.schemas.common import Paginated
from app.schemas.football import ResultOut
from app.schemas.predictions import PerformanceSummary, PredictionResultOut
from app.services.performance_service import get_performance_summary

router = APIRouter(tags=["results"])


@router.get("/results", response_model=Paginated[ResultOut])
async def list_results(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
                       session: AsyncSession = Depends(get_session)):
    from sqlalchemy import func
    total = (await session.execute(select(func.count()).select_from(MatchResult))).scalar_one()
    rows = (await session.execute(select(MatchResult).order_by(MatchResult.settled_at.desc()).offset(offset).limit(limit))).scalars()
    return Paginated(items=[ResultOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/results/performance", response_model=PerformanceSummary)
async def results_performance(session: AsyncSession = Depends(get_session)):
    return await get_performance_summary(session)


@router.get("/results/graded", response_model=Paginated[PredictionResultOut])
async def graded_predictions(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
                             session: AsyncSession = Depends(get_session)):
    from sqlalchemy import func
    total = (await session.execute(select(func.count()).select_from(PredictionResult))).scalar_one()
    rows = (await session.execute(select(PredictionResult).order_by(PredictionResult.settled_at.desc()).offset(offset).limit(limit))).scalars()
    return Paginated(items=[PredictionResultOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)
