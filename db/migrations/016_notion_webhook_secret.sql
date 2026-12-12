BEGIN;
CREATE TABLE IF NOT EXISTS notion_webhook_secret (
    id BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
    encrypted_payload TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO schema_migrations(version) VALUES ('016_notion_webhook_secret') ON CONFLICT (version) DO NOTHING;
COMMIT;
