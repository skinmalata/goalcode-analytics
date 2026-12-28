from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any, Callable

from packages.prediction_engine.markets.grading import MatchScore, grade_prediction

SELECTION_FAMILIES: dict[str, str] = {
    "TEAM_TO_SCORE_": "team_to_score",
    "COMBO_": "combo",
    "OVER_": "match_goals",
    "UNDER_": "match_goals",
    "1X2_": "winner",
    "DOUBLE_CHANCE_": "double_chance",
    "DNB_": "dnb",
    "BK_ML_": "winner",
    "BK_SPREAD_": "handicap",
    "BK_TOTAL_": "match_points",
    "BK_TEAM_PTS_": "team_points",
    "BK_COMBO_": "combo",
}

DEFAULT_MIN_ODDS = 3.0
DEFAULT_MAX_ODDS = 5.0
DEFAULT_MIN_H2H_SAMPLE = 3
DEFAULT_MIN_FORM_SAMPLE = 8
DEFAULT_MAX_FORM_MATCHES_PER_TEAM = 10
DEFAULT_SIGNIFICANCE = 0.05


def selection_family(market: str) -> str | None:
    for prefix, family in SELECTION_FAMILIES.items():
        if market.startswith(prefix):
            return family
    return None


def wilson_lower_bound(successes: int, trials: int, z: float = 1.96) -> float:
    if trials <= 0:
        return 0.0
    p = successes / trials
    denom = 1.0 + z * z / trials
    centre = p + z * z / (2.0 * trials)
    margin = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * trials)) / trials)
    return max(0.0, (centre - margin) / denom)


def binomial_upper_tail(successes: int, trials: int, baseline: float) -> float:
    if trials <= 0:
        return 1.0
    if successes <= 0:
        return 1.0
    baseline = min(max(baseline, 1e-9), 1.0 - 1e-9)
    return sum(
        math.comb(trials, i) * (baseline ** i) * ((1.0 - baseline) ** (trials - i))
        for i in range(successes, trials + 1)
    )


@dataclass(frozen=True)
class EvidenceSample:
    source: str
    sample_size: int
    hits: int
    hit_rate: float
    wilson_lower: float
    p_value: float
    significant: bool


@dataclass(frozen=True)
class EvidenceAssessment:
    is_statistically_supported: bool
    family: str | None
    model_probability: float
    fair_odds: float
    meets_target_odds: bool
    sources: list[str] = field(default_factory=list)
    h2h: EvidenceSample | None = None
    recent_form: EvidenceSample | None = None
    empirical_probability: float | None = None
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _evaluate(history: list[dict[str, Any]], market: str, selection: str,
              grade_fn: Callable[[str, str, int, int], str]) -> tuple[int, int]:
    hits = trials = 0
    for match in history:
        h, a = match["home_goals"], match["away_goals"]
        outcome = grade_fn(market, selection, h, a)
        if outcome in ("void", "pushed"):
            continue
        trials += 1
        if outcome == "won":
            hits += 1
    return hits, trials


def _football_grade(market: str, selection: str, h: int, a: int) -> str:
    return grade_prediction(market, selection, MatchScore(h, a)).outcome


def _sample_evidence(source: str, history: list[dict[str, Any]], market: str, selection: str,
                     minimum_sample: int, baseline: float, significance: float,
                     grade_fn: Callable[[str, str, int, int], str]) -> EvidenceSample | None:
    hits, trials = _evaluate(history, market, selection, grade_fn)
    if trials < minimum_sample:
        return None
    rate = hits / trials
    lower = wilson_lower_bound(hits, trials)
    p_value = binomial_upper_tail(hits, trials, baseline)
    return EvidenceSample(
        source=source,
        sample_size=trials,
        hits=hits,
        hit_rate=rate,
        wilson_lower=lower,
        p_value=p_value,
        significant=(p_value <= significance and lower > baseline and rate >= baseline),
    )


def _orient_matches(
    h2h_matches: list[dict[str, Any]],
    recent_matches: list[dict[str, Any]],
    home_team_id: str,
    away_team_id: str,
    max_per_team: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    h2h: list[dict[str, Any]] = []
    form: list[dict[str, Any]] = []
    home_recent: list[dict[str, Any]] = []
    away_recent: list[dict[str, Any]] = []
    for m in h2h_matches:
        ht, at = str(m["home_team_id"]), str(m["away_team_id"])
        if {ht, at} != {home_team_id, away_team_id}:
            continue
        if m.get("home_score") is None or m.get("away_score") is None:
            continue
        if ht == home_team_id:
            h, a = int(m["home_score"]), int(m["away_score"])
        else:
            h, a = int(m["away_score"]), int(m["home_score"])
        h2h.append({"home_goals": h, "away_goals": a})

    for m in recent_matches:
        ht, at = str(m["home_team_id"]), str(m["away_team_id"])
        if m.get("home_score") is None or m.get("away_score") is None:
            continue
        if {ht, at} == {home_team_id, away_team_id}:
            continue
        hs, as_ = int(m["home_score"]), int(m["away_score"])
        if ht == home_team_id:
            home_recent.append({"home_goals": hs, "away_goals": as_})
        elif at == home_team_id:
            home_recent.append({"home_goals": as_, "away_goals": hs})
        elif ht == away_team_id:
            away_recent.append({"home_goals": as_, "away_goals": hs})
        elif at == away_team_id:
            away_recent.append({"home_goals": hs, "away_goals": as_})
    form = home_recent[:max_per_team] + away_recent[:max_per_team]
    return h2h, form


def assess_evidence(
    *,
    market: str,
    selection: str,
    model_probability: float,
    home_team_id: str,
    away_team_id: str,
    h2h_matches: list[dict[str, Any]],
    recent_matches: list[dict[str, Any]],
    min_odds: float = DEFAULT_MIN_ODDS,
    max_odds: float = DEFAULT_MAX_ODDS,
    min_h2h_sample: int = DEFAULT_MIN_H2H_SAMPLE,
    min_form_sample: int = DEFAULT_MIN_FORM_SAMPLE,
    max_form_matches_per_team: int = DEFAULT_MAX_FORM_MATCHES_PER_TEAM,
    significance: float = DEFAULT_SIGNIFICANCE,
    grade_fn: Callable[[str, str, int, int], str] | None = None,
) -> EvidenceAssessment:
    """Gate a statistical probability with observable H2H or recent-form evidence.

    Baseline for the one-sided binomial test is the probability implied by the upper
    target-odds bound (1 / max_odds). A selection qualifies only when its model
    fair odds fall inside [min_odds, max_odds] and at least one evidence source has
    a statistically significant empirical hit rate above that baseline.
    """
    family = selection_family(market)
    fair_odds = 1.0 / model_probability if model_probability > 0 else 0.0
    meets_target_odds = min_odds <= fair_odds <= max_odds
    baseline = 1.0 / max_odds
    h2h, form = _orient_matches(h2h_matches, recent_matches, home_team_id, away_team_id, max_form_matches_per_team)
    evaluator = grade_fn or _football_grade
    h2h_sample = _sample_evidence("h2h", h2h, market, selection, min_h2h_sample, baseline, significance, evaluator)
    form_sample = _sample_evidence("recent_form", form, market, selection, min_form_sample, baseline, significance, evaluator)
    sources = [s.source for s in (h2h_sample, form_sample) if s and s.significant]
    supported = bool(sources) and meets_target_odds and family is not None
    significant_samples = [s for s in (h2h_sample, form_sample) if s and s.significant]
    empirical = sum(s.hits for s in significant_samples) / sum(s.sample_size for s in significant_samples) if significant_samples else None
    if not meets_target_odds:
        reason = f"Fair odds {fair_odds:.2f} outside target {min_odds:.1f}-{max_odds:.1f}"
    elif not family:
        reason = "Market family not in evidence-gated selection pool"
    elif not sources:
        reason = "Insufficient statistically significant head-to-head or recent-form evidence"
    else:
        reason = "Supported by " + " and ".join(sources)
    return EvidenceAssessment(
        is_statistically_supported=supported,
        family=family,
        model_probability=model_probability,
        fair_odds=fair_odds,
        meets_target_odds=meets_target_odds,
        sources=sources,
        h2h=h2h_sample,
        recent_form=form_sample,
        empirical_probability=empirical,
        reason=reason,
    )
