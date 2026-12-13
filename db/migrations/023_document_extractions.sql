BEGIN;

ALTER TABLE item_extractions ALTER COLUMN source_url DROP NOT NULL;
ALTER TABLE item_extractions DROP CONSTRAINT IF EXISTS item_extractions_extraction_type_check;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_extraction_type_check
  CHECK (extraction_type IN ('webpage','social_profile','social_post','document'));

ALTER TABLE item_extractions ADD COLUMN IF NOT EXISTS pages_total INTEGER NOT NULL DEFAULT 0;
ALTER TABLE item_extractions ADD COLUMN IF NOT EXISTS pages_completed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE space_item_extractions ADD COLUMN IF NOT EXISTS pages_total INTEGER NOT NULL DEFAULT 0;
ALTER TABLE space_item_extractions ADD COLUMN IF NOT EXISTS pages_completed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE item_extractions ADD COLUMN IF NOT EXISTS duration_ms INTEGER;
ALTER TABLE space_item_extractions ADD COLUMN IF NOT EXISTS duration_ms INTEGER;

-- One normalized document payload per saved item extraction, shared across Spaces.
CREATE TABLE IF NOT EXISTS document_extraction_results (
  extraction_id UUID PRIMARY KEY REFERENCES item_extractions(id) ON DELETE CASCADE,
  filename TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  data JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO schema_migrations(version) VALUES ('023_document_extractions') ON CONFLICT(version) DO NOTHING;
COMMIT;
