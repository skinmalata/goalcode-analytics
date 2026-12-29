INSERT INTO public.automation_jobs (name, job_type, enabled, schedule_cron, interval_minutes)
VALUES ('historical-results-backfill', 'historical', true, '0 3 * * *', 1440)
ON CONFLICT (name) DO UPDATE
SET job_type = EXCLUDED.job_type,
    enabled = true,
    schedule_cron = EXCLUDED.schedule_cron,
    interval_minutes = EXCLUDED.interval_minutes;

INSERT INTO public.automation_jobs (name, job_type, enabled, schedule_cron, interval_minutes)
VALUES ('48h-pool-strategy', 'strategy', true, '*/30 * * * *', 30)
ON CONFLICT (name) DO UPDATE
SET job_type = EXCLUDED.job_type,
    enabled = true,
    schedule_cron = EXCLUDED.schedule_cron,
    interval_minutes = EXCLUDED.interval_minutes;
