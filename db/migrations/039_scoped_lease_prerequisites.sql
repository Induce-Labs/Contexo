BEGIN;

-- Additive fields only. No job can be placed into scoped mode until the
-- claim functions and a legacy-worker mode fence have been deployed together.
ALTER TABLE public.extraction_jobs
    ADD COLUMN IF NOT EXISTS lease_generation bigint NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS scoped_capability_digest bytea,
    ADD COLUMN IF NOT EXISTS scoped_processor_login name;

ALTER TABLE public.extraction_jobs
    ADD CONSTRAINT extraction_jobs_scoped_capability_inactive
    CHECK (scoped_capability_digest IS NULL AND scoped_processor_login IS NULL);

INSERT INTO public.schema_migrations(version)
VALUES ('039_scoped_lease_prerequisites') ON CONFLICT(version) DO NOTHING;
COMMIT;
