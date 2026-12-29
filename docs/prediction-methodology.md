# Prediction Methodology

GoalCode produces statistical probability estimates, not guarantees. Fair odds are `1 / probability`; no bookmaker odds are fabricated.

## Football

- xG-based attacking and defensive strength from recent matches with time decay and shrinkage.
- Poisson score matrix with Dixon-Coles low-score correction.
- Separate distribution models for corners and cards (negative binomial), BTTS, team goals, halves and combo outcomes.
- Chronological calibration holdout for reliability and Brier/log-loss measurement.

## Basketball

- Decayed recent scoring averages with league mean shrinkage and home advantage.
- Independent points distributions for home and away teams; total and team-points over/under probabilities; moneyline, spread (with pushes) and combo probabilities.
- Catalog IDs embed lines (for example `BK_TOTAL_OVER_215.5`, `BK_COMBO_HOME_ML_TOTAL_OVER_215_5`).
- Grading via `packages/prediction_engine/basketball/markets/grading.py` (`basketball_grade_fn`).

## Evidence gate

`packages/prediction_engine/evidence/selection.py` grades historical H2H and recent-form matches for the exact market/selection using `grade_prediction` (football) or `basketball_grade_fn` (basketball), then applies:

- One-sided binomial upper-tail test `p <= 0.05` against the model probability.
- Wilson lower confidence bound above `1 / max_odds = 0.20`.
- Qualification accepts significant H2H evidence, significant recent-form evidence, or both. Each source needs its own minimum sample: 3 H2H meetings or 8 recent-form matches (max 10 per team, no future matches).
- Target fair odds band `3.0–5.0` (probability `0.20–0.333`).

Selection families:
- Football: `team_to_score`, `combo`, `match_goals`, `winner`, `double_chance`, `dnb`.
- Basketball: `winner`, `handicap`, `match_points`, `team_points`, `combo`.

## 48-hour fail-safe strategy

The rolling 48-hour pool exists to ensure qualified matches are available. It never relaxes evidence thresholds to fill a slate:

- Requires at least 3 qualified matches (`min_qualified_matches`) for a `healthy` pool; otherwise reports `thin` or `empty` and halts publishing.
- Caps: 10 picks/day, 2 picks/fixture, 1 outcome family/fixture, 48h hard horizon, 180-minute statistics freshness.
- Guards: `p <= 0.05`, Wilson lower `>= 0.20`, target odds `3.0–5.0`, rolling drawdown `<= 15%` over recent graded results, manual pause.
- Every rejected candidate is recorded in `rejection_ledger` with its reason.
