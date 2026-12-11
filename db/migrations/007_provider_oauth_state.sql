-- One-time OAuth state is user-bound, short-lived, and deleted on callback.
BEGIN;
CREATE TABLE IF NOT EXISTS provider_oauth_states (
    state_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('google_drive', 'onedrive')),
    encrypted_payload TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS provider_oauth_states_expiry_idx ON provider_oauth_states (expires_at);
INSERT INTO schema_migrations (version) VALUES ('007_provider_oauth_state') ON CONFLICT (version) DO NOTHING;
COMMIT;
