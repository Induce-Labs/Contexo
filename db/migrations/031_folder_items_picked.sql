BEGIN;
-- A Drive file picked on its own (not via a whole-folder import) sits in its folder in Collection
-- but still shows as a single card in Recents, like Notion subpages imported on their own.
ALTER TABLE imported_folder_items ADD COLUMN IF NOT EXISTS picked_individually BOOLEAN NOT NULL DEFAULT false;
INSERT INTO schema_migrations (version) VALUES ('031_folder_items_picked') ON CONFLICT (version) DO NOTHING;
COMMIT;
