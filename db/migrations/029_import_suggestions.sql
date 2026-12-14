BEGIN;
-- Sync suggestions: new or updated files/pages found in an imported Drive folder or Notion database/page.
-- Nothing is imported until the user chooses; ignored and user-removed items are remembered here.
CREATE TABLE IF NOT EXISTS import_suggestions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('notion', 'google_drive')),
    change TEXT NOT NULL CHECK (change IN ('new', 'updated')),
    external_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('page', 'file')),
    title TEXT NOT NULL DEFAULT '',
    -- Where it belongs: an imported folder/database, or the top-level Notion page it sits under.
    folder_id UUID REFERENCES imported_folders(id) ON DELETE CASCADE,
    parent_item_id UUID REFERENCES saved_items(id) ON DELETE CASCADE,
    -- For "updated": the Contexo item whose saved copy is out of date.
    item_id UUID REFERENCES saved_items(id) ON DELETE CASCADE,
    source_version TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'imported', 'ignored')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, provider, external_id, change)
);
CREATE INDEX IF NOT EXISTS import_suggestions_pending_idx ON import_suggestions (user_id, status) WHERE status = 'pending';

-- Notion's last-edited marker for each saved page, so edits made in Notion can be spotted.
ALTER TABLE notion_imported_pages ADD COLUMN IF NOT EXISTS source_version TEXT;

INSERT INTO schema_migrations (version) VALUES ('029_import_suggestions') ON CONFLICT (version) DO NOTHING;
COMMIT;
