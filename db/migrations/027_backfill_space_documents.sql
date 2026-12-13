BEGIN;

-- Queue pre-existing uploaded files already in Spaces. New uploads still wait until
-- a user adds them to a Space, so Collection save remains extraction-free.
INSERT INTO item_extractions(user_id,source_key,source_url,extraction_type)
SELECT DISTINCT i.user_id,'file:'||i.id::text,NULL,'document'
FROM space_items si
JOIN saved_items i ON i.id=si.item_id
JOIN uploaded_assets a ON a.item_id=i.id AND a.user_id=i.user_id
WHERE i.source_url IS NULL
ON CONFLICT(user_id,source_key,extraction_type) DO NOTHING;

INSERT INTO item_extraction_items(extraction_id,item_id)
SELECT e.id,i.id
FROM space_items si
JOIN saved_items i ON i.id=si.item_id
JOIN uploaded_assets a ON a.item_id=i.id AND a.user_id=i.user_id
JOIN item_extractions e ON e.user_id=i.user_id AND e.source_key='file:'||i.id::text AND e.extraction_type='document'
WHERE i.source_url IS NULL
ON CONFLICT DO NOTHING;

INSERT INTO item_extraction_jobs(extraction_id)
SELECT e.id
FROM item_extractions e
JOIN item_extraction_items x ON x.extraction_id=e.id
JOIN space_items si ON si.item_id=x.item_id
WHERE e.extraction_type='document' AND e.status IN ('pending','failed')
  AND NOT EXISTS (SELECT 1 FROM item_extraction_jobs j WHERE j.extraction_id=e.id AND j.status IN ('pending','running'))
ON CONFLICT DO NOTHING;

INSERT INTO space_item_extractions(space_id,item_id,extraction_id,status,data,extracted_text,last_error,extracted_at,stage,pages_total,pages_completed)
SELECT si.space_id,i.id,e.id,e.status,NULL,e.extracted_text,e.last_error,e.refreshed_at,e.stage,e.pages_total,e.pages_completed
FROM space_items si
JOIN saved_items i ON i.id=si.item_id
JOIN item_extractions e ON e.user_id=i.user_id AND e.source_key='file:'||i.id::text AND e.extraction_type='document'
WHERE i.source_url IS NULL
ON CONFLICT(space_id,item_id) DO NOTHING;

INSERT INTO schema_migrations(version) VALUES ('027_backfill_space_documents') ON CONFLICT(version) DO NOTHING;
COMMIT;
