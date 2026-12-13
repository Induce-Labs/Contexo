BEGIN;
-- Imported folders (Drive/Notion) can be added to a Space as a whole.
CREATE TABLE IF NOT EXISTS space_folders (
    space_id UUID NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    folder_id UUID NOT NULL REFERENCES imported_folders(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (space_id, folder_id)
);
CREATE INDEX IF NOT EXISTS space_folders_folder_idx ON space_folders (folder_id);
INSERT INTO schema_migrations (version) VALUES ('024_space_folders') ON CONFLICT (version) DO NOTHING;
COMMIT;
