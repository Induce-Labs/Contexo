BEGIN;
CREATE TABLE IF NOT EXISTS imported_folders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('google_drive', 'onedrive')),
    external_id TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, provider, external_id)
);
CREATE TABLE IF NOT EXISTS imported_folder_items (
    folder_id UUID NOT NULL REFERENCES imported_folders(id) ON DELETE CASCADE,
    item_id UUID NOT NULL REFERENCES saved_items(id) ON DELETE CASCADE,
    PRIMARY KEY (folder_id, item_id)
);
CREATE INDEX IF NOT EXISTS imported_folders_user_updated_idx ON imported_folders(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS imported_folder_items_item_idx ON imported_folder_items(item_id);
INSERT INTO schema_migrations (version) VALUES ('011_imported_folders') ON CONFLICT (version) DO NOTHING;
COMMIT;
