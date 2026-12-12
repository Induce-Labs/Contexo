BEGIN;
ALTER TABLE imported_folders DROP CONSTRAINT IF EXISTS imported_folders_provider_check;
ALTER TABLE imported_folders ADD CONSTRAINT imported_folders_provider_check CHECK (provider IN ('google_drive', 'onedrive', 'notion'));
CREATE TABLE IF NOT EXISTS notion_imported_pages (
    item_id UUID PRIMARY KEY REFERENCES saved_items(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    notion_id TEXT NOT NULL,
    parent_item_id UUID REFERENCES saved_items(id) ON DELETE SET NULL,
    blocks JSONB NOT NULL DEFAULT '[]'::jsonb,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    warning TEXT,
    UNIQUE (user_id, notion_id)
);
CREATE INDEX IF NOT EXISTS notion_imported_pages_parent_idx ON notion_imported_pages(user_id, parent_item_id);
INSERT INTO schema_migrations (version) VALUES ('012_notion_imports') ON CONFLICT (version) DO NOTHING;
COMMIT;
