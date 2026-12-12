BEGIN;
-- Preserve existing item IDs and all unrelated metadata. A conflicting target
-- is deliberately left untouched for manual reconciliation.
UPDATE saved_items
SET metadata=(metadata - 'nango_drive_file_id') || jsonb_build_object('google_drive_file_id', metadata->'nango_drive_file_id')
WHERE metadata ? 'nango_drive_file_id'
  AND (NOT (metadata ? 'google_drive_file_id') OR metadata->'google_drive_file_id'=metadata->'nango_drive_file_id');

UPDATE saved_items
SET metadata=(metadata - 'nango_onedrive_file_id') || jsonb_build_object('onedrive_file_id', metadata->'nango_onedrive_file_id')
WHERE metadata ? 'nango_onedrive_file_id'
  AND (NOT (metadata ? 'onedrive_file_id') OR metadata->'onedrive_file_id'=metadata->'nango_onedrive_file_id');

INSERT INTO schema_migrations(version) VALUES ('017_direct_import_identifiers') ON CONFLICT (version) DO NOTHING;
COMMIT;
