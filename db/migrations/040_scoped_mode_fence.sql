BEGIN;
-- Scoped mode stays disabled until every legacy worker has the mode predicate.
ALTER TABLE public.extraction_jobs ADD COLUMN processing_mode text NOT NULL DEFAULT 'legacy';
ALTER TABLE public.extraction_jobs ADD CONSTRAINT extraction_jobs_mode_inactive CHECK (processing_mode = 'legacy');
INSERT INTO public.schema_migrations(version) VALUES ('040_scoped_mode_fence') ON CONFLICT(version) DO NOTHING;
COMMIT;
