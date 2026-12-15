BEGIN;

-- The immutable canonical result rows were created in 033. Clear only exact
-- payload copies after verifying their legacy extraction identity. Any
-- missing or divergent legacy payload is retained for manual reconciliation.
UPDATE item_extractions e
SET data=NULL,extracted_text=NULL,updated_at=now()
FROM extraction_results r
WHERE r.legacy_extraction_id=e.id
  AND e.data IS NOT DISTINCT FROM r.data
  AND e.extracted_text IS NOT DISTINCT FROM r.extracted_text
  AND (e.data IS NOT NULL OR e.extracted_text IS NOT NULL);

-- Keep this legacy table and its metadata during the compatibility window,
-- while removing only JSONB copies already preserved in extraction_results.
ALTER TABLE document_extraction_results ALTER COLUMN data DROP NOT NULL;
UPDATE document_extraction_results d
SET data=NULL
FROM extraction_results r
WHERE r.legacy_extraction_id=d.extraction_id
  AND d.data IS NOT DISTINCT FROM r.data;

INSERT INTO schema_migrations(version) VALUES ('036_clear_legacy_extraction_payloads')
ON CONFLICT(version) DO NOTHING;
COMMIT;
