BEGIN;
CREATE TABLE IF NOT EXISTS notion_oauth_states (
    state_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS notion_oauth_states_expiry_idx ON notion_oauth_states(expires_at);
INSERT INTO schema_migrations(version) VALUES ('014_notion_oauth_state') ON CONFLICT (version) DO NOTHING;
COMMIT;
