ALTER TABLE public.fixtures ADD COLUMN IF NOT EXISTS sport text NOT NULL DEFAULT 'football';
CREATE INDEX IF NOT EXISTS ix_fixtures_sport_kickoff ON public.fixtures (sport, kickoff_at);

CREATE TABLE IF NOT EXISTS public.basketball_competitions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    name text NOT NULL,
    country text,
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE IF NOT EXISTS public.basketball_teams (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    name text NOT NULL,
    short_name text,
    logo_url text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);

CREATE TABLE IF NOT EXISTS public.basketball_fixtures (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id uuid NOT NULL REFERENCES public.data_providers(id) ON DELETE CASCADE,
    external_id text NOT NULL,
    competition_id uuid NOT NULL REFERENCES public.basketball_competitions(id) ON DELETE CASCADE,
    home_team_id uuid NOT NULL REFERENCES public.basketball_teams(id) ON DELETE CASCADE,
    away_team_id uuid NOT NULL REFERENCES public.basketball_teams(id) ON DELETE CASCADE,
    kickoff_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'scheduled',
    home_score integer,
    away_score integer,
    statistics_last_synced_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, external_id)
);
CREATE INDEX IF NOT EXISTS ix_basketball_fixtures_kickoff ON public.basketball_fixtures (kickoff_at);

CREATE TABLE IF NOT EXISTS public.basketball_head_to_head (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    home_team_id uuid NOT NULL REFERENCES public.basketball_teams(id) ON DELETE CASCADE,
    away_team_id uuid NOT NULL REFERENCES public.basketball_teams(id) ON DELETE CASCADE,
    played_at timestamptz NOT NULL,
    home_score integer NOT NULL,
    away_score integer NOT NULL,
    status text NOT NULL DEFAULT 'finished',
    source_provider_id uuid REFERENCES public.data_providers(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (home_team_id, away_team_id, played_at)
);

CREATE TABLE IF NOT EXISTS public.basketball_predictions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fixture_id uuid NOT NULL REFERENCES public.basketball_fixtures(id) ON DELETE CASCADE,
    model_version_id text NOT NULL,
    market text NOT NULL,
    selection text NOT NULL,
    raw_probability double precision NOT NULL,
    calibrated_probability double precision NOT NULL,
    fair_odds double precision NOT NULL,
    selection_family text,
    is_statistically_supported boolean NOT NULL DEFAULT false,
    evidence_sources jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence_detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    confidence_label text NOT NULL DEFAULT 'low',
    confidence_score double precision NOT NULL DEFAULT 0,
    is_published boolean NOT NULL DEFAULT false,
    generated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (fixture_id, market, model_version_id)
);
CREATE INDEX IF NOT EXISTS ix_basketball_predictions_evidence ON public.basketball_predictions (is_statistically_supported, fair_odds);

CREATE TABLE IF NOT EXISTS public.strategy_guards (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    sport text NOT NULL UNIQUE,
    is_active boolean NOT NULL DEFAULT true,
    halted_reason text,
    pool_hours_max integer NOT NULL DEFAULT 48,
    max_picks_per_day integer NOT NULL DEFAULT 10,
    max_picks_per_fixture integer NOT NULL DEFAULT 2,
    target_odds_min double precision NOT NULL DEFAULT 3.0,
    target_odds_max double precision NOT NULL DEFAULT 5.0,
    max_p_value double precision NOT NULL DEFAULT 0.05,
    min_wilson_lower double precision NOT NULL DEFAULT 0.2,
    min_freshness_minutes integer NOT NULL DEFAULT 180,
    max_rolling_drawdown double precision NOT NULL DEFAULT 0.15,
    min_qualified_matches integer NOT NULL DEFAULT 3,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.strategy_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    sport text NOT NULL DEFAULT 'all',
    pool_hours integer NOT NULL DEFAULT 48,
    pool_size integer NOT NULL DEFAULT 0,
    candidates_checked integer NOT NULL DEFAULT 0,
    picks_selected integer NOT NULL DEFAULT 0,
    guards_active boolean NOT NULL DEFAULT true,
    halted_reason text,
    rejection_ledger jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.strategy_picks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    strategy_run_id uuid NOT NULL REFERENCES public.strategy_runs(id) ON DELETE CASCADE,
    sport text NOT NULL,
    fixture_id text NOT NULL,
    market text NOT NULL,
    selection text NOT NULL,
    fair_odds double precision NOT NULL,
    selection_family text,
    evidence_sources jsonb NOT NULL DEFAULT '[]'::jsonb,
    evidence_detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    rank integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.basketball_competitions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.basketball_teams ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.basketball_fixtures ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.basketball_head_to_head ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.basketball_predictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.strategy_guards ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.strategy_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.strategy_picks ENABLE ROW LEVEL SECURITY;

CREATE POLICY "basketball_public_read" ON public.basketball_competitions FOR SELECT USING (true);
CREATE POLICY "basketball_public_read" ON public.basketball_teams FOR SELECT USING (true);
CREATE POLICY "basketball_public_read" ON public.basketball_fixtures FOR SELECT USING (true);
CREATE POLICY "basketball_public_read" ON public.basketball_head_to_head FOR SELECT USING (true);
CREATE POLICY "basketball_public_read" ON public.basketball_predictions FOR SELECT USING (is_published = true);
CREATE POLICY "basketball_public_read" ON public.strategy_picks FOR SELECT USING (true);
CREATE POLICY "basketball_public_read" ON public.strategy_runs FOR SELECT USING (true);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'automation_jobs_job_type_check'
    ) THEN
        ALTER TABLE public.automation_jobs DROP CONSTRAINT automation_jobs_job_type_check;
    END IF;
END $$;

ALTER TABLE public.automation_jobs
    ADD CONSTRAINT automation_jobs_job_type_check
    CHECK (job_type IN ('ingestion', 'predictions', 'grading', 'strategy'));
