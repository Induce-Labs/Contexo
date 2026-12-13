BEGIN;
CREATE TABLE IF NOT EXISTS import_jobs (
    id uuid PRIMARY KEY,
    user_id text NOT NULL,
    provider text NOT NULL CHECK (provider IN ('notion', 'google_drive')),
    status text NOT NULL DEFAULT 'queued',
    payload jsonb NOT NULL,
    progress jsonb NOT NULL DEFAULT '{}'::jsonb,
    cancel_requested boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS import_jobs_owner_created ON import_jobs(user_id, created_at DESC);
INSERT INTO schema_migrations(version) VALUES ('023_import_jobs') ON CONFLICT (version) DO NOTHING;
COMMIT;
