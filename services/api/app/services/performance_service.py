from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.predictions import Prediction
from app.models.results import MarketPerformance, PerformanceSnapshot, PredictionResult
from app.schemas.predictions import PerformanceSummary


async def get_performance_summary(session: AsyncSession) -> PerformanceSummary:
    rows = (await session.execute(
        select(PredictionResult, Prediction.market)
        .join(Prediction, Prediction.id == PredictionResult.prediction_id)
    )).all()
    wins = sum(1 for r, _ in rows if r.outcome == "won")
    losses = sum(1 for r, _ in rows if r.outcome == "lost")
    voids = sum(1 for r, _ in rows if r.outcome in ("void", "pushed"))
    decided = wins + losses
    stakes = wins + losses
    profit = sum(float(r.profit_units or 0) for r, _ in rows)
    market_rows = (await session.execute(select(MarketPerformance).order_by(MarketPerformance.total.desc()))).scalars().all()
    snapshots = (await session.execute(
        select(PerformanceSnapshot)
        .where(PerformanceSnapshot.scope == "global")
        .order_by(PerformanceSnapshot.snapshot_date)
    )).scalars().all()
    return PerformanceSummary(
        total_graded=len(rows),
        wins=wins,
        losses=losses,
        voids=voids,
        accuracy=wins / decided if decided else None,
        hypothetical_roi=profit / stakes if stakes else None,
        by_market=[{
            "market": m.market, "total": m.total, "wins": m.wins, "losses": m.losses,
            "voids": m.voids, "accuracy": m.accuracy, "roi": m.roi,
        } for m in market_rows],
        by_competition=[],
        monthly_trends=[{
            "date": s.snapshot_date.isoformat(), "accuracy": s.accuracy, "roi": s.roi,
            "total": s.total_predictions,
        } for s in snapshots],
    )
