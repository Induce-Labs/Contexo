BEGIN;
CREATE TABLE IF NOT EXISTS item_extractions (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), user_id TEXT NOT NULL,
 source_key TEXT NOT NULL, source_url TEXT NOT NULL,
 extraction_type TEXT NOT NULL CHECK (extraction_type IN ('webpage','social_profile','social_post')),
 status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed')),
 data JSONB, extracted_text TEXT, last_error TEXT, refreshed_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(user_id,source_key,extraction_type)
);
CREATE TABLE IF NOT EXISTS item_extraction_jobs (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), extraction_id UUID NOT NULL REFERENCES item_extractions(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','dead')),
 attempts INTEGER NOT NULL DEFAULT 0, available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 lease_token UUID, lease_expires_at TIMESTAMPTZ, last_error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS item_extraction_items (
 extraction_id UUID NOT NULL REFERENCES item_extractions(id) ON DELETE CASCADE,
 item_id UUID NOT NULL REFERENCES saved_items(id) ON DELETE CASCADE,
 PRIMARY KEY(extraction_id,item_id)
);
CREATE INDEX IF NOT EXISTS item_extraction_items_item_idx ON item_extraction_items(item_id);
CREATE UNIQUE INDEX IF NOT EXISTS item_extraction_jobs_pending_idx ON item_extraction_jobs(extraction_id) WHERE status='pending';
CREATE INDEX IF NOT EXISTS item_extraction_jobs_ready_idx ON item_extraction_jobs(available_at,created_at) WHERE status='pending';
CREATE TABLE IF NOT EXISTS anyapi_requests (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(), extraction_id UUID REFERENCES item_extractions(id) ON DELETE SET NULL,
 sku TEXT NOT NULL, provider TEXT, cost_usd NUMERIC(12,6), succeeded BOOLEAN NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('018_space_extractions') ON CONFLICT(version) DO NOTHING;
COMMIT;
