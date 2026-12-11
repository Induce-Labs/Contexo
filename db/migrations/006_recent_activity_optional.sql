-- Background sync discovery is not a user action and must stay out of Recents.
BEGIN;

ALTER TABLE saved_items
    ALTER COLUMN activity_at DROP DEFAULT,
    ALTER COLUMN activity_at DROP NOT NULL;

INSERT INTO schema_migrations (version)
VALUES ('006_recent_activity_optional')
ON CONFLICT (version) DO NOTHING;

COMMIT;
