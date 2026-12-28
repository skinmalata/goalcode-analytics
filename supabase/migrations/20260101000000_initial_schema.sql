CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE OR REPLACE FUNCTION public.gc_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TABLE public.data_providers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE,
    slug text NOT NULL UNIQUE,
    base_url text NOT NULL,
    api_key_env_var text NOT NULL,
    is_active boolean NOT NULL DEFAULT false,
    rate_limit_per_minute integer NOT NULL DEFAULT 30,
    freshness_threshold_minutes integer NOT NULL DEFAULT 180,
    capabilities jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.countries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    name text NOT NULL,
    code text,
    flag_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE public.competitions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    country_id uuid REFERENCES public.countries(id) ON DELETE SET NULL,
    external_id text NOT NULL,
    name text NOT NULL,
    short_name text,
    competition_type text NOT NULL DEFAULT 'league',
    is_active boolean NOT NULL DEFAULT true,
    logo_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE public.seasons (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    competition_id uuid NOT NULL REFERENCES public.competitions(id) ON DELETE CASCADE,
    provider_id uuid REFERENCES public.data_providers(id) ON DELETE SET NULL,
    external_id text,
    name text NOT NULL,
    year integer NOT NULL,
    start_date date,
    end_date date,
    is_current boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (competition_id, year)
);

CREATE TABLE public.venues (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    name text NOT NULL,
    city text,
    country_id uuid REFERENCES public.countries(id) ON DELETE SET NULL,
    capacity integer,
    surface text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE public.teams (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    country_id uuid REFERENCES public.countries(id) ON DELETE SET NULL,
    venue_id uuid REFERENCES public.venues(id) ON DELETE SET NULL,
    external_id text NOT NULL,
    name text NOT NULL,
    short_name text,
    logo_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE public.fixtures (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    competition_id uuid NOT NULL REFERENCES public.competitions(id) ON DELETE CASCADE,
    season_id uuid REFERENCES public.seasons(id) ON DELETE SET NULL,
    home_team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    away_team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    venue_id uuid REFERENCES public.venues(id) ON DELETE SET NULL,
    kickoff_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'scheduled',
    status_short text,
    round text,
    matchday integer,
    home_score integer CHECK (home_score IS NULL OR home_score >= 0),
    away_score integer CHECK (away_score IS NULL OR away_score >= 0),
    half_time_home_score integer CHECK (half_time_home_score IS NULL OR half_time_home_score >= 0),
    half_time_away_score integer CHECK (half_time_away_score IS NULL OR half_time_away_score >= 0),
    statistics_last_synced_at timestamptz,
    odds_last_synced_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id),
    CHECK (home_team_id <> away_team_id)
);

CREATE TABLE public.team_statistics (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    competition_id uuid REFERENCES public.competitions(id) ON DELETE SET NULL,
    season_id uuid REFERENCES public.seasons(id) ON DELETE SET NULL,
    scope text NOT NULL DEFAULT 'overall',
    window_matches integer NOT NULL DEFAULT 0,
    matches_played integer NOT NULL DEFAULT 0 CHECK (matches_played >= 0),
    wins integer NOT NULL DEFAULT 0,
    draws integer NOT NULL DEFAULT 0,
    losses integer NOT NULL DEFAULT 0,
    goals_for numeric(10,2) NOT NULL DEFAULT 0,
    goals_against numeric(10,2) NOT NULL DEFAULT 0,
    clean_sheets integer NOT NULL DEFAULT 0,
    failed_to_score integer NOT NULL DEFAULT 0,
    shots_for numeric(10,2),
    shots_against numeric(10,2),
    shots_on_target_for numeric(10,2),
    shots_on_target_against numeric(10,2),
    possession_avg numeric(5,2),
    corners_for numeric(10,2),
    corners_against numeric(10,2),
    cards_for numeric(10,2),
    cards_against numeric(10,2),
    xg_for numeric(10,4),
    xg_against numeric(10,4),
    as_of_date date NOT NULL DEFAULT CURRENT_DATE,
    computed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (team_id, competition_id, season_id, scope, window_matches)
);

CREATE TABLE public.fixture_statistics (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    period text NOT NULL DEFAULT 'fulltime',
    possession numeric(5,2),
    shots integer,
    shots_on_target integer,
    corners integer,
    yellow_cards integer,
    red_cards integer,
    fouls integer,
    offsides integer,
    passes integer,
    pass_accuracy numeric(5,2),
    xg numeric(8,4),
    saves integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fixture_id, team_id, period)
);

CREATE TABLE public.head_to_head (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    home_team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    away_team_id uuid NOT NULL REFERENCES public.teams(id) ON DELETE CASCADE,
    competition_id uuid REFERENCES public.competitions(id) ON DELETE SET NULL,
    played_at timestamptz NOT NULL,
    home_score integer NOT NULL CHECK (home_score >= 0),
    away_score integer NOT NULL CHECK (away_score >= 0),
    status text NOT NULL DEFAULT 'finished',
    source_provider_id uuid REFERENCES public.data_providers(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (home_team_id, away_team_id, played_at)
);

CREATE TABLE public.odds_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    market text NOT NULL,
    selection text NOT NULL,
    odds numeric(10,4) NOT NULL CHECK (odds > 1.0),
    bookmaker text NOT NULL DEFAULT 'unknown',
    captured_at timestamptz NOT NULL DEFAULT now(),
    source_provider_id uuid REFERENCES public.data_providers(id) ON DELETE SET NULL,
    UNIQUE (fixture_id, market, selection, bookmaker, captured_at)
);

CREATE TABLE public.provider_sync_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    job_name text NOT NULL,
    status text NOT NULL,
    records_processed integer NOT NULL DEFAULT 0,
    records_created integer NOT NULL DEFAULT 0,
    records_updated integer NOT NULL DEFAULT 0,
    error_message text,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE public.provider_payloads (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    endpoint text NOT NULL,
    external_id text,
    payload jsonb NOT NULL,
    response_hash text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, endpoint, external_id)
);

CREATE TABLE public.model_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    version text NOT NULL UNIQUE,
    description text,
    algorithm text NOT NULL,
    is_active boolean NOT NULL DEFAULT false,
    is_calibrated boolean NOT NULL DEFAULT false,
    config jsonb NOT NULL DEFAULT '{}'::jsonb,
    trained_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.model_parameters (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id uuid NOT NULL REFERENCES public.model_versions(id) ON DELETE CASCADE,
    key text NOT NULL,
    value jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (model_version_id, key)
);

CREATE TABLE public.prediction_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id uuid NOT NULL REFERENCES public.model_versions(id) ON DELETE RESTRICT,
    run_type text NOT NULL DEFAULT 'scheduled',
    triggered_by text,
    status text NOT NULL DEFAULT 'running',
    fixtures_evaluated integer NOT NULL DEFAULT 0,
    predictions_created integer NOT NULL DEFAULT 0,
    predictions_rejected integer NOT NULL DEFAULT 0,
    rejection_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    error_message text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE public.predictions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    prediction_run_id uuid NOT NULL REFERENCES public.prediction_runs(id) ON DELETE CASCADE,
    model_version_id uuid NOT NULL REFERENCES public.model_versions(id) ON DELETE RESTRICT,
    market text NOT NULL,
    selection text NOT NULL,
    raw_probability numeric(7,6) NOT NULL CHECK (raw_probability >= 0 AND raw_probability <= 1),
    calibrated_probability numeric(7,6) NOT NULL CHECK (calibrated_probability >= 0 AND calibrated_probability <= 1),
    fair_odds numeric(10,4) NOT NULL CHECK (fair_odds > 0),
    confidence_label text NOT NULL,
    confidence_score numeric(6,4),
    is_published boolean NOT NULL DEFAULT false,
    published_at timestamptz,
    generated_at timestamptz NOT NULL DEFAULT now(),
    model_config jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fixture_id, model_version_id, market, selection)
);

CREATE TABLE public.prediction_selections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_run_id uuid NOT NULL REFERENCES public.prediction_runs(id) ON DELETE CASCADE,
    prediction_id uuid NOT NULL REFERENCES public.predictions(id) ON DELETE CASCADE,
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    market text NOT NULL,
    selection text NOT NULL,
    probability numeric(7,6) NOT NULL,
    rank integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (prediction_run_id, fixture_id, market, selection)
);

CREATE TABLE public.prediction_features (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    model_version_id uuid NOT NULL REFERENCES public.model_versions(id) ON DELETE CASCADE,
    feature_set jsonb NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fixture_id, model_version_id)
);

CREATE TABLE public.prediction_evaluations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_id uuid NOT NULL UNIQUE REFERENCES public.predictions(id) ON DELETE CASCADE,
    brier_score numeric(8,6),
    log_loss numeric(10,6),
    calibration_bucket integer,
    observed_outcome boolean,
    evaluated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.model_backtests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model_version_id uuid NOT NULL REFERENCES public.model_versions(id) ON DELETE CASCADE,
    market text NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    sample_size integer NOT NULL DEFAULT 0,
    brier_score numeric(8,6),
    log_loss numeric(10,6),
    accuracy numeric(7,6),
    roi numeric(10,6),
    calibration_error numeric(8,6),
    results jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.match_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL UNIQUE REFERENCES public.fixtures(id) ON DELETE CASCADE,
    home_score integer CHECK (home_score IS NULL OR home_score >= 0),
    away_score integer CHECK (away_score IS NULL OR away_score >= 0),
    half_time_home_score integer CHECK (half_time_home_score IS NULL OR half_time_home_score >= 0),
    half_time_away_score integer CHECK (half_time_away_score IS NULL OR half_time_away_score >= 0),
    status text NOT NULL DEFAULT 'finished',
    result_code text,
    settled_at timestamptz,
    source_provider_id uuid REFERENCES public.data_providers(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.prediction_results (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    prediction_id uuid NOT NULL UNIQUE REFERENCES public.predictions(id) ON DELETE CASCADE,
    match_result_id uuid NOT NULL REFERENCES public.match_results(id) ON DELETE CASCADE,
    outcome text NOT NULL CHECK (outcome IN ('won', 'lost', 'void', 'pushed')),
    odds_used numeric(10,4),
    profit_units numeric(10,4) NOT NULL DEFAULT 0,
    settled_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.performance_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_date date NOT NULL,
    scope text NOT NULL DEFAULT 'global',
    scope_key text NOT NULL DEFAULT 'all',
    total_predictions integer NOT NULL DEFAULT 0,
    wins integer NOT NULL DEFAULT 0,
    losses integer NOT NULL DEFAULT 0,
    voids integer NOT NULL DEFAULT 0,
    accuracy numeric(7,6),
    roi numeric(10,6),
    brier_score numeric(8,6),
    log_loss numeric(10,6),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (snapshot_date, scope, scope_key)
);

CREATE TABLE public.market_performance (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    market text NOT NULL UNIQUE,
    total integer NOT NULL DEFAULT 0,
    wins integer NOT NULL DEFAULT 0,
    losses integer NOT NULL DEFAULT 0,
    voids integer NOT NULL DEFAULT 0,
    accuracy numeric(7,6),
    roi numeric(10,6),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.league_performance (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    competition_id uuid NOT NULL UNIQUE REFERENCES public.competitions(id) ON DELETE CASCADE,
    total integer NOT NULL DEFAULT 0,
    wins integer NOT NULL DEFAULT 0,
    losses integer NOT NULL DEFAULT 0,
    voids integer NOT NULL DEFAULT 0,
    accuracy numeric(7,6),
    roi numeric(10,6),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email text,
    display_name text,
    avatar_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.user_roles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL UNIQUE REFERENCES public.profiles(id) ON DELETE CASCADE,
    role text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'premium', 'operator', 'admin')),
    granted_by uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION public.gc_current_role()
RETURNS TEXT AS $$
    SELECT COALESCE(
        (SELECT r.role FROM public.user_roles r WHERE r.user_id = auth.uid()),
        'anonymous'
    );
$$ LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public;

CREATE OR REPLACE FUNCTION public.gc_is_admin()
RETURNS BOOLEAN AS $$
    SELECT public.gc_current_role() IN ('admin', 'operator');
$$ LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public;

CREATE TABLE public.subscriptions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    plan text NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'premium')),
    status text NOT NULL DEFAULT 'active',
    current_period_start timestamptz,
    current_period_end timestamptz,
    provider text,
    external_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.system_settings (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    description text,
    is_secret boolean NOT NULL DEFAULT false,
    updated_by uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.automation_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE,
    job_type text NOT NULL CHECK (job_type IN ('ingestion', 'predictions', 'grading')),
    enabled boolean NOT NULL DEFAULT true,
    schedule_cron text,
    interval_minutes integer NOT NULL DEFAULT 60,
    last_run_at timestamptz,
    next_run_at timestamptz,
    consecutive_failures integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.automation_job_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL REFERENCES public.automation_jobs(id) ON DELETE CASCADE,
    status text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    records_processed integer NOT NULL DEFAULT 0,
    error_message text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE public.audit_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
    action text NOT NULL,
    resource_type text,
    resource_id text,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    ip_address text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.system_alerts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    source text,
    message text NOT NULL,
    is_resolved boolean NOT NULL DEFAULT false,
    resolved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.accumulators (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    name text NOT NULL DEFAULT 'Untitled accumulator',
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'saved', 'exported')),
    legs_count integer NOT NULL DEFAULT 0,
    combined_probability numeric(9,8),
    independence_warning boolean NOT NULL DEFAULT false,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.accumulator_legs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    accumulator_id uuid NOT NULL REFERENCES public.accumulators(id) ON DELETE CASCADE,
    prediction_id uuid NOT NULL REFERENCES public.predictions(id) ON DELETE CASCADE,
    fixture_id uuid NOT NULL REFERENCES public.fixtures(id) ON DELETE CASCADE,
    market text NOT NULL,
    selection text NOT NULL,
    probability numeric(7,6) NOT NULL,
    fair_odds numeric(10,4),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (accumulator_id, prediction_id)
);

CREATE TABLE public.booking_integrations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL UNIQUE,
    slug text NOT NULL UNIQUE,
    mode text NOT NULL CHECK (mode IN ('manual', 'authorised_api')),
    is_active boolean NOT NULL DEFAULT true,
    is_verified boolean NOT NULL DEFAULT false,
    config jsonb NOT NULL DEFAULT '{}'::jsonb,
    docs_url text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.booking_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    accumulator_id uuid REFERENCES public.accumulators(id) ON DELETE SET NULL,
    integration_id uuid NOT NULL REFERENCES public.booking_integrations(id) ON DELETE RESTRICT,
    status text NOT NULL DEFAULT 'draft',
    selections jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.booking_codes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    booking_request_id uuid NOT NULL REFERENCES public.booking_requests(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    code text NOT NULL,
    source text NOT NULL DEFAULT 'user_entered' CHECK (source IN ('user_entered', 'integration')),
    is_verified boolean NOT NULL DEFAULT false,
    notes text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (booking_request_id, code)
);

CREATE INDEX idx_fixtures_kickoff ON public.fixtures (kickoff_at);
CREATE INDEX idx_fixtures_status_kickoff ON public.fixtures (status, kickoff_at);
CREATE INDEX idx_fixtures_competition ON public.fixtures (competition_id, kickoff_at);
CREATE INDEX idx_fixtures_teams ON public.fixtures (home_team_id, away_team_id);
CREATE INDEX idx_predictions_published ON public.predictions (is_published, generated_at DESC);
CREATE INDEX idx_predictions_fixture ON public.predictions (fixture_id, market);
CREATE INDEX idx_predictions_run ON public.predictions (prediction_run_id);
CREATE INDEX idx_prediction_results_outcome ON public.prediction_results (outcome, settled_at);
CREATE INDEX idx_odds_fixture_time ON public.odds_snapshots (fixture_id, captured_at DESC);
CREATE INDEX idx_team_statistics_lookup ON public.team_statistics (team_id, scope, as_of_date DESC);
CREATE INDEX idx_head_to_head_teams ON public.head_to_head (home_team_id, away_team_id, played_at DESC);
CREATE INDEX idx_audit_logs_created ON public.audit_logs (created_at DESC);
CREATE INDEX idx_sync_logs_provider_time ON public.provider_sync_logs (provider_id, started_at DESC);
CREATE INDEX idx_alerts_unresolved ON public.system_alerts (is_resolved, created_at DESC);

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'data_providers','countries','competitions','seasons','venues','teams','fixtures',
        'team_statistics','fixture_statistics','head_to_head','odds_snapshots',
        'provider_sync_logs','provider_payloads','model_versions','model_parameters',
        'prediction_runs','predictions','prediction_selections','prediction_features',
        'prediction_evaluations','model_backtests','match_results','prediction_results',
        'performance_snapshots','market_performance','league_performance','profiles',
        'user_roles','subscriptions','system_settings','automation_jobs',
        'automation_job_runs','audit_logs','system_alerts','accumulators',
        'accumulator_legs','booking_integrations','booking_requests','booking_codes'
    ] LOOP
        IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=t AND column_name='updated_at') THEN
            EXECUTE format('CREATE TRIGGER trg_%s_updated_at BEFORE UPDATE ON public.%I FOR EACH ROW EXECUTE FUNCTION public.gc_set_updated_at()', t, t);
        END IF;
    END LOOP;
END $$;
