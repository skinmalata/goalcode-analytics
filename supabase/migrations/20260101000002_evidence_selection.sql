ALTER TABLE public.predictions
    ADD COLUMN IF NOT EXISTS selection_family text,
    ADD COLUMN IF NOT EXISTS is_statistically_supported boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS evidence_sources jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS evidence_detail jsonb NOT NULL DEFAULT '{}'::jsonb;

CREATE INDEX IF NOT EXISTS ix_predictions_evidence_supported
    ON public.predictions (is_statistically_supported, fair_odds)
    WHERE is_published = true;
