from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.football import Fixture, FixtureStatistic
from app.models.predictions import Prediction, PredictionEvaluation
from app.models.results import (
    LeaguePerformance, MarketPerformance, MatchResult, PerformanceSnapshot, PredictionResult,
)
from packages.prediction_engine.markets.grading import MatchScore, grade_prediction

logger = get_logger("services.grading")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _aggregate_performance(session: AsyncSession) -> None:
    rows = (await session.execute(
        select(PredictionResult, Prediction.market, Fixture.competition_id)
        .join(Prediction, Prediction.id == PredictionResult.prediction_id)
        .join(Fixture, Fixture.id == Prediction.fixture_id)
    )).all()

    markets: dict[str, dict[str, float]] = {}
    leagues: dict[str, dict[str, float]] = {}
    monthly: dict[str, dict[str, float]] = {}
    overall = {"wins": 0, "losses": 0, "voids": 0, "profit": 0.0, "stakes": 0.0}

    for result, market, competition_id in rows:
        bucket = markets.setdefault(str(market), {"wins": 0, "losses": 0, "voids": 0, "profit": 0.0, "stakes": 0.0})
        league = leagues.setdefault(str(competition_id), {"wins": 0, "losses": 0, "voids": 0, "profit": 0.0, "stakes": 0.0})
        month = result.settled_at.strftime("%Y-%m")
        monthly_bucket = monthly.setdefault(month, {"wins": 0, "losses": 0, "voids": 0, "profit": 0.0, "stakes": 0.0})
        for target in (overall, bucket, league, monthly_bucket):
            if result.outcome == "won":
                target["wins"] += 1
            elif result.outcome == "lost":
                target["losses"] += 1
            elif result.outcome in ("void", "pushed"):
                target["voids"] += 1
            target["profit"] += float(result.profit_units or 0.0)
            if result.outcome in ("won", "lost"):
                target["stakes"] += 1.0

    def metrics(data: dict[str, float]) -> tuple[float | None, float | None]:
        decided = data["wins"] + data["losses"]
        accuracy = data["wins"] / decided if decided else None
        roi = data["profit"] / data["stakes"] if data["stakes"] else None
        return accuracy, roi

    for market, data in markets.items():
        obj = (await session.execute(select(MarketPerformance).where(MarketPerformance.market == market))).scalar_one_or_none()
        accuracy, roi = metrics(data)
        if obj is None:
            session.add(MarketPerformance(market=market, total=data["wins"] + data["losses"] + data["voids"],
                                          wins=int(data["wins"]), losses=int(data["losses"]), voids=int(data["voids"]),
                                          accuracy=accuracy, roi=roi))
        else:
            obj.total = int(data["wins"] + data["losses"] + data["voids"])
            obj.wins, obj.losses, obj.voids = int(data["wins"]), int(data["losses"]), int(data["voids"])
            obj.accuracy, obj.roi = accuracy, roi

    for competition_id, data in leagues.items():
        obj = (await session.execute(select(LeaguePerformance).where(LeaguePerformance.competition_id == competition_id))).scalar_one_or_none()
        accuracy, roi = metrics(data)
        if obj is None:
            session.add(LeaguePerformance(competition_id=competition_id, total=int(data["wins"] + data["losses"] + data["voids"]),
                                          wins=int(data["wins"]), losses=int(data["losses"]), voids=int(data["voids"]),
                                          accuracy=accuracy, roi=roi))
        else:
            obj.total = int(data["wins"] + data["losses"] + data["voids"])
            obj.wins, obj.losses, obj.voids = int(data["wins"]), int(data["losses"]), int(data["voids"])
            obj.accuracy, obj.roi = accuracy, roi

    accuracy, roi = metrics(overall)
    today = _utcnow().date()
    snapshot = (await session.execute(
        select(PerformanceSnapshot).where(
            PerformanceSnapshot.snapshot_date == today,
            PerformanceSnapshot.scope == "global",
            PerformanceSnapshot.scope_key == "all",
        )
    )).scalar_one_or_none()
    if snapshot is None:
        session.add(PerformanceSnapshot(snapshot_date=today, scope="global", scope_key="all",
                                        total_predictions=int(overall["wins"] + overall["losses"] + overall["voids"]),
                                        wins=int(overall["wins"]), losses=int(overall["losses"]), voids=int(overall["voids"]),
                                        accuracy=accuracy, roi=roi))
    else:
        snapshot.total_predictions = int(overall["wins"] + overall["losses"] + overall["voids"])
        snapshot.wins, snapshot.losses, snapshot.voids = int(overall["wins"]), int(overall["losses"]), int(overall["voids"])
        snapshot.accuracy, snapshot.roi = accuracy, roi


async def grade_completed_fixtures(session: AsyncSession) -> dict[str, int]:
    fixtures = (await session.execute(
        select(Fixture).where(Fixture.status == "finished", Fixture.home_score.is_not(None), Fixture.away_score.is_not(None))
    )).scalars().all()
    stat_rows = (await session.execute(select(FixtureStatistic).where(FixtureStatistic.period == "fulltime"))).scalars().all()
    stats_map: dict[tuple[str, str], FixtureStatistic] = {(str(s.fixture_id), str(s.team_id)): s for s in stat_rows}

    graded_count = 0
    for fixture in fixtures:
        existing_result = (await session.execute(
            select(MatchResult).where(MatchResult.fixture_id == fixture.id)
        )).scalar_one_or_none()
        if existing_result is None:
            existing_result = MatchResult(
                fixture_id=fixture.id,
                home_score=fixture.home_score,
                away_score=fixture.away_score,
                half_time_home_score=fixture.half_time_home_score,
                half_time_away_score=fixture.half_time_away_score,
                status="finished",
                settled_at=_utcnow(),
            )
            session.add(existing_result)
            await session.flush()

        home_stat = stats_map.get((str(fixture.id), str(fixture.home_team_id)))
        away_stat = stats_map.get((str(fixture.id), str(fixture.away_team_id)))
        total_cards = None
        if home_stat and away_stat and home_stat.yellow_cards is not None and away_stat.yellow_cards is not None:
            total_cards = (home_stat.yellow_cards + away_stat.yellow_cards +
                           (home_stat.red_cards or 0) + (away_stat.red_cards or 0))
        score = MatchScore(
            home_score=fixture.home_score,
            away_score=fixture.away_score,
            status="finished" if existing_result.status == "finished" else existing_result.status,
            half_time_home_score=existing_result.half_time_home_score,
            half_time_away_score=existing_result.half_time_away_score,
            home_corners=home_stat.corners if home_stat else None,
            away_corners=away_stat.corners if away_stat else None,
            total_cards=total_cards,
        )
        predictions = (await session.execute(
            select(Prediction).where(Prediction.fixture_id == fixture.id)
        )).scalars().all()
        already_graded = set((await session.execute(
            select(PredictionResult.prediction_id).where(
                PredictionResult.prediction_id.in_([p.id for p in predictions])
            )
        )).scalars())
        for prediction in predictions:
            if prediction.id in already_graded:
                continue
            outcome = grade_prediction(
                prediction.market, prediction.selection, score, odds=prediction.fair_odds
            )
            session.add(PredictionResult(
                prediction_id=prediction.id,
                match_result_id=existing_result.id,
                outcome=outcome.outcome,
                odds_used=prediction.fair_odds,
                profit_units=outcome.profit_units,
                settled_at=_utcnow(),
            ))
            observed = outcome.outcome == "won" if outcome.outcome in ("won", "lost") else None
            if observed is not None:
                p = float(prediction.calibrated_probability)
                session.add(PredictionEvaluation(
                    prediction_id=prediction.id,
                    brier_score=(p - float(observed)) ** 2,
                    log_loss=-(float(observed) * math.log(max(p, 1e-12)) +
                               (1 - float(observed)) * math.log(max(1 - p, 1e-12))),
                    calibration_bucket=min(9, int(p * 10)),
                    observed_outcome=observed,
                ))
            graded_count += 1
    await session.flush()
    await _aggregate_performance(session)
    await session.commit()
    return {"fixtures": len(fixtures), "predictions_graded": graded_count}
