BEGIN;
-- Sync starting point: what a folder / database / page held when it was imported is the baseline.
-- Items the user didn't pick then are deliberate skips; only items added afterwards are suggested.
ALTER TABLE imported_folders ADD COLUMN IF NOT EXISTS sync_baselined BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE notion_imported_pages ADD COLUMN IF NOT EXISTS sync_baselined BOOLEAN NOT NULL DEFAULT false;
-- Page trees checked so far only reported subpages added after import (e.g. WG under SHEEMA): keep them.
UPDATE notion_imported_pages SET sync_baselined = true
 WHERE item_id IN (SELECT parent_item_id FROM import_suggestions WHERE parent_item_id IS NOT NULL);
INSERT INTO schema_migrations (version) VALUES ('030_sync_baseline') ON CONFLICT (version) DO NOTHING;
COMMIT;
