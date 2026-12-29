from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import ConflictError, NotFoundError
from app.models.accumulators import Accumulator, AccumulatorLeg
from app.models.football import Fixture, Team
from app.models.predictions import Prediction

def _market_family(market: str) -> str:
    if any(k in market for k in ("CORNERS", "CORNER")):
        return "corners"
    if "CARDS" in market:
        return "cards"
    if market.startswith(("HT_", "HTFT_", "FIRST_HALF_", "WIN_EITHER_HALF_")):
        return "half_time"
    if market.startswith(("HOME_GOALS", "AWAY_GOALS", "TEAM_TO_SCORE", "CLEAN_SHEET")):
        return "team_goals"
    return "goals"


@dataclass(frozen=True)
class CombinedOdds:
    combined_probability: float
    combined_fair_odds: float
    independence_assumption: bool
    warnings: list[str]


def compute_combined_odds(selections: list[dict[str, Any]]) -> CombinedOdds:
    """Compute a combined probability with explicit warnings when independence fails.

    Multiplication is only labelled an exact combined probability when all legs belong
    to distinct fixtures and distinct market families. Otherwise it is presented as an
    indicative estimate with a correlation warning.
    """
    warnings: list[str] = []
    if not selections:
        return CombinedOdds(0.0, 0.0, False, ["No selections"])

    fixture_ids = [str(s.get("fixture_id")) for s in selections]
    markets = [str(s.get("market")) for s in selections]
    if len(set(fixture_ids)) != len(fixture_ids):
        warnings.append("Multiple selections are from the same fixture and are not independent")
    families = [_market_family(m) for m in markets]
    if len(set(families)) != len(families):
        warnings.append("Selections belong to the same statistical market family and may be correlated")
    if len(set(fixture_ids)) < len(fixture_ids) and len(set(families)) == len(families):
        warnings.append("Same-fixture goals, corners and halves markets can be statistically dependent")

    product = 1.0
    for item in selections:
        p = float(item["probability"])
        if not 0 <= p <= 1:
            raise ValueError("Selection probability must be between 0 and 1")
        product *= p
    independent = len(warnings) == 0
    return CombinedOdds(
        combined_probability=product,
        combined_fair_odds=1.0 / product if product > 0 else 0.0,
        independence_assumption=independent,
        warnings=warnings,
    )


async def create_accumulator(
    session: AsyncSession,
    *,
    user_id: str,
    name: str,
    prediction_ids: list[str],
    notes: str | None = None,
) -> Accumulator:
    rows = (await session.execute(
        select(Prediction, Fixture)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
        .where(Prediction.id.in_(prediction_ids))
    )).all()
    found = {str(p.id): (p, f) for p, f in rows}
    missing = [pid for pid in prediction_ids if pid not in found]
    if missing:
        raise NotFoundError(f"Predictions not found: {', '.join(missing)}")
    unpublished = [pid for pid in prediction_ids if not found[pid][0].is_published]
    if unpublished:
        raise ConflictError("Only published predictions can be added to an accumulator")
    unsupported = [
        pid for pid in prediction_ids
        if not found[pid][0].is_statistically_supported
        or not set(found[pid][0].evidence_sources or []).intersection({"h2h", "recent_form"})
    ]
    if unsupported:
        raise ConflictError("Every selection must have significant H2H or recent-form evidence")
    pool_start = datetime.now(timezone.utc).replace(tzinfo=None)
    pool_end = pool_start + timedelta(hours=min(settings.pool_horizon_hours, 48))
    outside_pool = [
        pid for pid in prediction_ids
        if found[pid][1].kickoff_at is None
        or not pool_start <= found[pid][1].kickoff_at <= pool_end
    ]
    if outside_pool:
        raise ConflictError("Every selection must start within the rolling 48-hour pool")

    selections = [
        {"fixture_id": str(found[pid][1].id), "market": found[pid][0].market, "probability": float(found[pid][0].calibrated_probability)}
        for pid in prediction_ids
    ]
    combined = compute_combined_odds(selections)
    accumulator = Accumulator(
        user_id=user_id,
        name=name,
        status="saved",
        legs_count=len(selections),
        combined_probability=combined.combined_probability,
        independence_warning=not combined.independence_assumption,
        notes=notes,
    )
    session.add(accumulator)
    await session.flush()
    for pid in prediction_ids:
        prediction, fixture = found[pid]
        session.add(AccumulatorLeg(
            accumulator_id=accumulator.id,
            prediction_id=prediction.id,
            fixture_id=fixture.id,
            market=prediction.market,
            selection=prediction.selection,
            probability=prediction.calibrated_probability,
            fair_odds=prediction.fair_odds,
        ))
    await session.commit()
    return accumulator


async def format_accumulator(session: AsyncSession, accumulator: Accumulator) -> dict[str, Any]:
    legs = (await session.execute(select(AccumulatorLeg).where(AccumulatorLeg.accumulator_id == accumulator.id))).scalars().all()
    fixture_ids = list({leg.fixture_id for leg in legs})
    fixtures = (await session.execute(select(Fixture).where(Fixture.id.in_(fixture_ids)))).scalars().all()
    team_ids = list({tid for f in fixtures for tid in (f.home_team_id, f.away_team_id)})
    teams = (await session.execute(select(Team).where(Team.id.in_(team_ids)))).scalars().all()
    team_names = {str(t.id): t.name for t in teams}
    fixture_map = {str(f.id): f for f in fixtures}
    leg_items = []
    for leg in legs:
        fixture = fixture_map.get(str(leg.fixture_id))
        label = None
        if fixture:
            label = f"{team_names.get(str(fixture.home_team_id), 'Home')} vs {team_names.get(str(fixture.away_team_id), 'Away')}"
        leg_items.append({
            "id": str(leg.id),
            "prediction_id": str(leg.prediction_id),
            "fixture_id": str(leg.fixture_id),
            "market": leg.market,
            "selection": leg.selection,
            "probability": leg.probability,
            "fair_odds": leg.fair_odds,
            "match_label": label,
        })
    combined = compute_combined_odds(leg_items)
    return {
        "id": str(accumulator.id),
        "name": accumulator.name,
        "status": accumulator.status,
        "legs_count": accumulator.legs_count,
        "combined_probability": combined.combined_probability,
        "combined_fair_odds": combined.combined_fair_odds,
        "independence_warning": not combined.independence_assumption,
        "warnings": combined.warnings,
        "notes": accumulator.notes,
        "created_at": accumulator.created_at,
        "legs": leg_items,
    }
