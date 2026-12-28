from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.football import Fixture, FixtureStatistic, HeadToHead, Team
from app.models.predictions import (
    ModelVersion, Prediction, PredictionFeature, PredictionRun, PredictionSelection,
)
from packages.prediction_engine.evidence.selection import assess_evidence
from packages.prediction_engine.features.engineer import build_features
from packages.prediction_engine.markets.generators import generate_predictions
from packages.prediction_engine.models.xg import estimate_expected_goals


def confidence_for_probability(probability: float, *, is_calibrated: bool, calibration_error: float | None = None) -> tuple[str, float]:
    """Derive a confidence tier from validated probability and model reliability.

    This is not a certainty estimate: the numeric score is discounted by calibration
    error and by whether the model version has been validated on a holdout sample.
    """
    reliability = 1.0 - min(float(calibration_error or 0.0), 0.5)
    if not is_calibrated:
        reliability *= 0.85
    score = round(max(0.0, min(1.0, probability * reliability)), 4)
    if score >= 0.70:
        label = "strong"
    elif score >= 0.58:
        label = "moderate"
    else:
        label = "low"
    return label, score


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _team_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-") or "unknown"


async def _canonical_team_ids(session: AsyncSession) -> dict[str, str]:
    rows = (await session.execute(select(Team))).scalars().all()
    return {str(t.id): _team_key(t.name) for t in rows}


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _load_historical_matches(
    session: AsyncSession,
    fixture: Fixture,
    team_ids: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    team_ids = team_ids if team_ids is not None else await _canonical_team_ids(session)
    rows = await session.execute(
        select(Fixture)
        .where(Fixture.status == "finished", Fixture.home_score.is_not(None), Fixture.away_score.is_not(None))
        .order_by(Fixture.kickoff_at.desc())
        .limit(400)
    )
    historical = list(rows.scalars())
    team_sides = {
        str(f.id): (str(f.home_team_id), str(f.away_team_id))
        for f in historical
    }
    stats_rows = await session.execute(select(FixtureStatistic).where(FixtureStatistic.period == "fulltime"))
    stats_by_fixture: dict[str, dict[str, int | None]] = {}
    for stat in stats_rows.scalars():
        sides = team_sides.get(str(stat.fixture_id))
        if sides is None:
            continue
        entry = stats_by_fixture.setdefault(str(stat.fixture_id), {})
        side = "home" if str(stat.team_id) == sides[0] else "away"
        entry[f"{side}_corners"] = stat.corners
        entry[f"{side}_cards"] = (stat.yellow_cards or 0) + (stat.red_cards or 0) if stat.yellow_cards is not None else None
        entry[f"{side}_shots"] = stat.shots
        entry[f"{side}_shots_on_target"] = stat.shots_on_target
        entry[f"{side}_possession"] = stat.possession
    results = []
    for f in historical:
        if _naive_utc(f.kickoff_at) >= _naive_utc(fixture.kickoff_at):
            continue
        side_stats = stats_by_fixture.get(str(f.id), {})
        results.append({
            "id": str(f.id),
            "played_at": _naive_utc(f.kickoff_at).isoformat(),
            "competition_id": str(f.competition_id),
            "season_id": str(f.season_id) if f.season_id else None,
            "home_team_id": team_ids.get(str(f.home_team_id), str(f.home_team_id)),
            "away_team_id": team_ids.get(str(f.away_team_id), str(f.away_team_id)),
            "home_score": int(f.home_score),
            "away_score": int(f.away_score),
            "half_time_home_score": f.half_time_home_score,
            "half_time_away_score": f.half_time_away_score,
            **side_stats,
        })
    return results


async def _load_h2h(
    session: AsyncSession,
    home_team_id: str,
    away_team_id: str,
    team_ids: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    team_ids = team_ids if team_ids is not None else await _canonical_team_ids(session)
    pair = {home_team_id, away_team_id}
    rows = await session.execute(select(HeadToHead).order_by(HeadToHead.played_at.desc()))
    result = []
    for h in rows.scalars():
        ht = team_ids.get(str(h.home_team_id), str(h.home_team_id))
        at = team_ids.get(str(h.away_team_id), str(h.away_team_id))
        if {ht, at} != pair:
            continue
        result.append({
            "played_at": _naive_utc(h.played_at).isoformat(),
            "home_team_id": ht,
            "away_team_id": at,
            "home_score": h.home_score,
            "away_score": h.away_score,
        })
    return result


async def _competition_baseline(session: AsyncSession, competition_id: str, history: list[dict[str, Any]]) -> float:
    comp_matches = [m for m in history if m["competition_id"] == str(competition_id)]
    sample = comp_matches if len(comp_matches) >= 10 else history
    if not sample:
        return 2.6
    return sum(m["home_score"] + m["away_score"] for m in sample) / len(sample)


def _count_baseline(history: list[dict[str, Any]], key: str) -> float | None:
    values = [m[f"home_{key}"] + m[f"away_{key}"] for m in history
              if m.get(f"home_{key}") is not None and m.get(f"away_{key}") is not None]
    return sum(values) / len(values) if len(values) >= 5 else None


async def generate_fixture_predictions(
    session: AsyncSession,
    fixture: Fixture,
    model_version: ModelVersion,
    *,
    min_probability: float = settings.prediction_min_probability,
    max_selections: int = settings.prediction_max_selections_per_fixture,
    freshness_threshold_minutes: int = 180,
    auto_publish: bool = False,
    run_id: str | None = None,
    evidence_gated: bool = True,
    target_odds_min: float = settings.target_odds_min,
    target_odds_max: float = settings.target_odds_max,
) -> tuple[list[Prediction], list[str]]:
    """Generate predictions for one fixture, returning (created_predictions, rejection_reasons)."""
    reasons: list[str] = []
    now = _utcnow()
    kickoff = _naive_utc(fixture.kickoff_at)
    if fixture.status != "scheduled" or kickoff is None or not (now <= kickoff <= now + timedelta(hours=settings.pool_horizon_hours)):
        return [], ["Fixture is not an eligible scheduled match within the 48-hour pool"]
    if fixture.statistics_last_synced_at is not None:
        age = (now - _naive_utc(fixture.statistics_last_synced_at)).total_seconds() / 60.0
        if age > freshness_threshold_minutes:
            return [], [f"Fixture statistics are stale ({age:.0f} minutes old)"]

    team_ids = await _canonical_team_ids(session)
    home_key = team_ids.get(str(fixture.home_team_id), str(fixture.home_team_id))
    away_key = team_ids.get(str(fixture.away_team_id), str(fixture.away_team_id))
    history = await _load_historical_matches(session, fixture, team_ids)
    home_sample = sum(1 for m in history if str(m["home_team_id"]) == home_key or str(m["away_team_id"]) == home_key)
    away_sample = sum(1 for m in history if str(m["home_team_id"]) == away_key or str(m["away_team_id"]) == away_key)
    min_sample = int(model_version.config.get("min_sample_matches", 5))
    if home_sample < min_sample or away_sample < min_sample:
        return [], [f"Insufficient historical matches: home={home_sample}, away={away_sample}, required={min_sample}"]

    h2h = await _load_h2h(session, home_key, away_key, team_ids)
    h2h_keys = {(m["played_at"], m["home_score"], m["away_score"]) for m in h2h}
    for m in history:
        ht, at = str(m["home_team_id"]), str(m["away_team_id"])
        if {ht, at} != {home_key, away_key}:
            continue
        if ht == home_key:
            hs, as_ = m["home_score"], m["away_score"]
        else:
            hs, as_ = m["away_score"], m["home_score"]
        key = (m["played_at"], hs, as_)
        if key not in h2h_keys:
            h2h.append({"played_at": m["played_at"], "home_team_id": home_key,
                        "away_team_id": away_key, "home_score": hs, "away_score": as_})
            h2h_keys.add(key)
    baseline_goals = await _competition_baseline(session, str(fixture.competition_id), history)
    fixture_dict = {
        "id": str(fixture.id),
        "kickoff_at": kickoff.isoformat(),
        "competition_id": str(fixture.competition_id),
        "season_id": str(fixture.season_id) if fixture.season_id else None,
        "home_team_id": home_key,
        "away_team_id": away_key,
    }
    features = build_features(
        fixture_dict,
        history,
        competition_baseline_goals=baseline_goals,
        competition_baseline_corners=_count_baseline(history, "corners"),
        competition_baseline_cards=_count_baseline(history, "cards"),
        head_to_head=h2h,
        minimum_sample=min_sample,
    )
    try:
        xg = estimate_expected_goals(features, minimum_sample=min_sample)
    except ValueError as exc:
        return [], [str(exc)]

    generated = generate_predictions(
        features,
        xg,
        rho=float(model_version.config.get("rho", -0.13)),
        max_selections_per_fixture=None if evidence_gated else max_selections,
    )
    calibrated_error = model_version.config.get("calibration_error")

    existing = await session.execute(
        select(Prediction).where(
            Prediction.fixture_id == fixture.id,
            Prediction.model_version_id == model_version.id,
        )
    )
    existing_keys = {(str(p.market), str(p.selection)) for p in existing.scalars()}

    created: list[Prediction] = []
    for item in generated:
        if not item.supported or item.raw_probability < min_probability:
            continue
        evidence = None
        if evidence_gated:
            evidence = assess_evidence(
                market=item.market,
                selection=item.selection,
                model_probability=item.raw_probability,
                home_team_id=home_key,
                away_team_id=away_key,
                h2h_matches=h2h,
                recent_matches=history,
                min_odds=target_odds_min,
                max_odds=target_odds_max,
            )
            if not evidence.is_statistically_supported:
                continue
        if (item.market, item.selection) in existing_keys:
            continue
        label, score = confidence_for_probability(
            item.raw_probability,
            is_calibrated=bool(model_version.is_calibrated),
            calibration_error=calibrated_error,
        )
        prediction = Prediction(
            fixture_id=fixture.id,
            prediction_run_id=run_id,
            model_version_id=model_version.id,
            market=item.market,
            selection=item.selection,
            raw_probability=item.raw_probability,
            calibrated_probability=item.raw_probability,
            fair_odds=item.fair_odds,
            selection_family=evidence.family if evidence else None,
            is_statistically_supported=bool(evidence and evidence.is_statistically_supported),
            evidence_sources=evidence.sources if evidence else [],
            evidence_detail=evidence.as_dict() if evidence else {},
            confidence_label=label,
            confidence_score=score,
            is_published=auto_publish,
            published_at=now if auto_publish else None,
            generated_at=now,
            model_config=model_version.config,
        )
        session.add(prediction)
        await session.flush()
        created.append(prediction)
        session.add(PredictionSelection(
            prediction_run_id=run_id,
            prediction_id=prediction.id,
            fixture_id=fixture.id,
            market=item.market,
            selection=item.selection,
            probability=item.raw_probability,
            rank=len(created),
        ))
        existing_keys.add((item.market, item.selection))

    feature_snapshot = await session.execute(
        select(PredictionFeature).where(
            PredictionFeature.fixture_id == fixture.id,
            PredictionFeature.model_version_id == model_version.id,
        )
    )
    if feature_snapshot.scalar_one_or_none() is None:
        session.add(PredictionFeature(
            fixture_id=fixture.id,
            model_version_id=model_version.id,
            feature_set={
                **features.to_feature_snapshot(),
                "expected_home_goals": xg.home,
                "expected_away_goals": xg.away,
                "home_form": features.home_recent_matches[:5],
                "away_form": features.away_recent_matches[:5],
            },
            computed_at=now,
        ))
    return created, reasons


async def run_prediction_pipeline(
    session: AsyncSession,
    *,
    auto_publish: bool = False,
    fixture_ids: list[str] | None = None,
    triggered_by: str | None = None,
) -> PredictionRun:
    result = await session.execute(select(ModelVersion).where(ModelVersion.is_active.is_(True)))
    model = result.scalars().first()
    if model is None:
        raise ValueError("No active model version is configured")

    run = PredictionRun(
        model_version_id=model.id,
        run_type="manual" if triggered_by else "scheduled",
        triggered_by=triggered_by,
        status="running",
        started_at=_utcnow(),
    )
    session.add(run)
    await session.flush()

    now = _utcnow().replace(tzinfo=None)
    horizon_end = now + timedelta(hours=settings.pool_horizon_hours)
    query = select(Fixture).where(
        Fixture.status == "scheduled",
        Fixture.kickoff_at >= now,
        Fixture.kickoff_at <= horizon_end,
    ).order_by(Fixture.kickoff_at)
    if fixture_ids:
        query = query.where(Fixture.id.in_(fixture_ids))
    fixtures = (await session.execute(query)).scalars().all()

    rejection_reasons: list[dict[str, Any]] = []
    created_total = 0
    for fixture in fixtures:
        created, reasons = await generate_fixture_predictions(
            session, fixture, model, auto_publish=auto_publish, run_id=run.id
        )
        created_total += len(created)
        if reasons and not created:
            rejection_reasons.append({"fixture_id": str(fixture.id), "reasons": reasons})
    await session.commit()

    run.fixtures_evaluated = len(fixtures)
    run.predictions_created = created_total
    run.predictions_rejected = len(rejection_reasons)
    run.rejection_reasons = rejection_reasons
    run.status = "completed"
    run.finished_at = _utcnow()
    await session.commit()
    return run
