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
    CHECK (job_type IN ('ingestion', 'predictions', 'grading', 'strategy', 'historical'));
