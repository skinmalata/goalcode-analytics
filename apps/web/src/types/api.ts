export type PredictionItem = {
  id: string;
  fixture_id: string;
  market: string;
  selection: string;
  raw_probability: number;
  calibrated_probability: number;
  fair_odds: number | null;
  selection_family: "team_to_score" | "combo" | "match_goals" | "winner" | "double_chance" | "dnb" | "handicap" | "match_points" | "team_points" | null;
  is_statistically_supported: boolean;
  evidence_sources: string[];
  evidence_detail: {
    reason?: string;
    h2h?: { sample_size: number; hits: number; hit_rate: number; wilson_lower: number; p_value: number; significant: boolean } | null;
    recent_form?: { sample_size: number; hits: number; hit_rate: number; wilson_lower: number; p_value: number; significant: boolean } | null;
  };
  confidence_label: string;
  confidence_score: number;
  is_published: boolean;
  model_config?: Record<string, unknown> | null;
  match_label?: string;
  kickoff_at?: string;
  fixture?: {
    id?: string;
    kickoff_at?: string;
    status?: string;
    home_team?: string;
    away_team?: string;
    competition?: string;
    competition_id?: string;
  } | null;
};

export type PredictionList = {
  items: PredictionItem[];
  total: number;
  limit: number;
  offset: number;
};

export type FixtureItem = {
  id: string;
  external_id: string;
  kickoff_at: string;
  status: string;
  home_team: { id: string; name: string; short_name?: string | null };
  away_team: { id: string; name: string; short_name?: string | null };
  competition?: { id: string; name: string } | null;
  home_score?: number | null;
  away_score?: number | null;
  statistics?: Array<{ period: string; corners_home?: number | null; corners_away?: number | null }>;
};

export type MarketSpec = {
  code: string;
  label: string;
  category: string;
  requires: string[];
  status: string;
};

export type AccumulatorOut = {
  id: string;
  name: string;
  status: string;
  legs_count: number;
  combined_probability: number | null;
  independence_warning: boolean;
  notes: string | null;
  created_at: string;
  legs: Array<{
    id: string;
    prediction_id: string;
    fixture_id: string;
    market: string;
    selection: string;
    probability: number;
    fair_odds: number | null;
    match_label: string | null;
  }>;
};

export type AccumulatorList = {
  items: AccumulatorOut[];
  total: number;
  limit: number;
  offset: number;
};

export type AdminDashboard = {
  fixtures_total: number;
  upcoming_fixtures: number;
  published_predictions: number;
  graded_predictions: number;
  active_providers: string[];
  emergency_pause: boolean;
  jobs: Array<{ id: string; name: string; job_type: string; enabled: boolean; interval_minutes: number; consecutive_failures: number }>;
  recent_alerts: Array<{ id: string; severity: string; message: string; created_at: string }>;
};

export type PerformanceSummary = {
  total_graded: number;
  settled: number;
  won: number;
  lost: number;
  void: number;
  accuracy: number;
  brier_score: number | null;
  log_loss: number | null;
  roi: number | null;
  calibration_bins?: Array<{ bucket: string; count: number; actual: number; predicted: number }>;
};

export type StrategyPoolStatus = {
  horizon_hours: number;
  starts_at: string;
  ends_at: string;
  total_fixtures: number;
  football_fixtures: number;
  basketball_fixtures: number;
  fresh_fixtures: number;
  qualified_fixtures: number;
  qualified_picks: number;
  status: "healthy" | "thin" | "empty";
  reason: string;
};

export type StrategyGuards = {
  is_active: boolean;
  halted_reason: string | null;
  pool_hours_max: number;
  max_picks_per_day: number;
  max_picks_per_fixture: number;
  target_odds_min: number;
  target_odds_max: number;
  max_p_value: number;
  min_wilson_lower: number;
  min_freshness_minutes: number;
  max_rolling_drawdown: number;
  min_qualified_matches: number;
};

export type StrategyStatus = { guards: StrategyGuards; pool: StrategyPoolStatus };

export type StrategyPickItem = {
  sport: string;
  fixture_id: string;
  market: string;
  selection: string;
  fair_odds: number;
  selection_family: string | null;
  evidence_sources: string[];
  evidence_detail: PredictionItem["evidence_detail"];
  rank: number;
  match_label?: string;
  competition?: string;
  kickoff_at?: string;
  probability?: number;
};

export type StrategyPicksOut = {
  run_id: string | null;
  pool: StrategyPoolStatus;
  guards_active: boolean;
  halted_reason: string | null;
  candidates_checked?: number;
  picks: StrategyPickItem[];
  rejection_ledger: Array<{ sport?: string; fixture_id?: string; market?: string; reason: string }>;
};
