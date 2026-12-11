-- Recents follows explicit user activity, not background item updates.
BEGIN;

ALTER TABLE saved_items
    ADD COLUMN IF NOT EXISTS activity_at TIMESTAMPTZ;

UPDATE saved_items
SET activity_at = created_at
WHERE activity_at IS NULL;

ALTER TABLE saved_items
    ALTER COLUMN activity_at SET DEFAULT now(),
    ALTER COLUMN activity_at SET NOT NULL;

CREATE INDEX IF NOT EXISTS saved_items_user_activity_at_idx
    ON saved_items (user_id, activity_at DESC, created_at DESC);

INSERT INTO schema_migrations (version)
VALUES ('005_recent_activity')
ON CONFLICT (version) DO NOTHING;

COMMIT;
