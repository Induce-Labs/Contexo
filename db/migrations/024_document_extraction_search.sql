BEGIN;

CREATE INDEX IF NOT EXISTS document_extraction_results_search_idx
  ON document_extraction_results USING GIN (to_tsvector('english', data::text));

INSERT INTO schema_migrations(version) VALUES ('024_document_extraction_search') ON CONFLICT(version) DO NOTHING;
COMMIT;
