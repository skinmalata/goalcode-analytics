-- DEVELOPMENT SEED DATA ONLY.
-- Contains reference configuration (providers, model version, jobs, settings, manual booking integration).
-- No fabricated fixtures, statistics, predictions or graded results are inserted.

INSERT INTO public.data_providers (name, slug, base_url, api_key_env_var, is_active, rate_limit_per_minute, freshness_threshold_minutes, capabilities)
VALUES
    ('API-Football', 'api-football', 'https://v3.football.api-sports.io', 'API_FOOTBALL_KEY', false, 30, 180,
     '{"countries":true,"competitions":true,"seasons":true,"teams":true,"fixtures":true,"fixture_statistics":true,"historical_results":true,"h2h":true,"standings":true,"odds":true}'::jsonb),
    ('Sportmonks', 'sportmonks', 'https://api.sportmonks.com/v3/football', 'SPORTMONKS_API_KEY', false, 60, 180,
     '{"countries":true,"competitions":true,"seasons":true,"teams":true,"fixtures":true,"fixture_statistics":true,"historical_results":true,"h2h":false,"standings":true,"odds":true}'::jsonb),
    ('Football-Data.org', 'football-data-org', 'https://api.football-data.org/v4', 'FOOTBALL_DATA_API_KEY', false, 10, 180,
     '{"countries":false,"competitions":true,"seasons":true,"teams":true,"fixtures":true,"fixture_statistics":false,"historical_results":true,"h2h":false,"standings":true,"odds":false}'::jsonb)
ON CONFLICT (slug) DO NOTHING;

INSERT INTO public.model_versions (name, version, description, algorithm, is_active, is_calibrated, config)
VALUES ('Poisson / Dixon-Coles baseline', 'poisson-dc-1.0.0',
        'Expected-goals driven Poisson score matrix with Dixon-Coles low-score correction and separate distribution models for corners and cards.',
        'poisson_dixon_coles', true, false,
        '{"rho":-0.13,"home_advantage":0.22,"min_sample_matches":5,"decay_half_life_days":90,"publishing_threshold":0.20,"target_odds_min":3.0,"target_odds_max":5.0}'::jsonb)
ON CONFLICT (version) DO NOTHING;

INSERT INTO public.automation_jobs (name, job_type, enabled, schedule_cron, interval_minutes)
VALUES
    ('fixture-ingestion', 'ingestion', false, '*/30 * * * *', 30),
    ('prediction-generation', 'predictions', false, '*/15 * * * *', 15),
    ('results-grading', 'grading', false, '*/30 * * * *', 30),
    ('historical-results-backfill', 'historical', false, '0 3 * * 0', 10080),
    ('48h-pool-strategy', 'strategy', false, '*/30 * * * *', 30)
ON CONFLICT (name) DO NOTHING;

INSERT INTO public.system_settings (key, value, description, is_secret)
VALUES
    ('emergency_pause', 'false'::jsonb, 'Global emergency pause for all automated jobs', false),
    ('auto_publish_predictions', 'false'::jsonb, 'Automatically publish predictions meeting thresholds', false),
    ('prediction_min_probability', '0.20'::jsonb, 'Minimum calibrated probability to publish a selection', false),
    ('prediction_max_selections_per_fixture', '6'::jsonb, 'Maximum published selections per fixture', false),
    ('target_odds_min', '3.0'::jsonb, 'Minimum fair odds for evidence-gated selections', false),
    ('target_odds_max', '5.0'::jsonb, 'Maximum fair odds for evidence-gated selections', false),
    ('evidence_min_h2h_sample', '3'::jsonb, 'Minimum head-to-head meetings required for statistical evidence', false),
    ('evidence_min_form_sample', '8'::jsonb, 'Minimum recent-form matches required for statistical evidence', false),
    ('evidence_significance', '0.05'::jsonb, 'One-sided binomial significance level for evidence gate', false),
    ('provider_credentials_configured', 'false'::jsonb, 'Indicates whether server-side provider keys are configured', false)
ON CONFLICT (key) DO NOTHING;

INSERT INTO public.booking_integrations (name, slug, mode, is_active, is_verified, config, docs_url)
VALUES ('SportyBet manual slip', 'sportybet-manual', 'manual', true, true,
        '{"notice":"GoalCode does not generate or verify SportyBet booking codes. Create the slip on SportyBet and optionally record the external code here."}'::jsonb,
        NULL)
ON CONFLICT (slug) DO NOTHING;
