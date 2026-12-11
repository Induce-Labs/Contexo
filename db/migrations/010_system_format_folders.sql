BEGIN;
ALTER TABLE folders ADD COLUMN IF NOT EXISTS system_format TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS folders_user_system_format_idx ON folders(user_id, system_format) WHERE system_format IS NOT NULL;
INSERT INTO schema_migrations(version) VALUES ('010_system_format_folders') ON CONFLICT (version) DO NOTHING;
COMMIT;
