BEGIN;
ALTER TABLE saved_items DROP CONSTRAINT IF EXISTS saved_items_content_type_check;
ALTER TABLE saved_items ADD CONSTRAINT saved_items_content_type_check CHECK (content_type IN ('link', 'image', 'text', 'pdf', 'file'));
INSERT INTO schema_migrations (version) VALUES ('009_uploaded_file_type') ON CONFLICT (version) DO NOTHING;
COMMIT;
