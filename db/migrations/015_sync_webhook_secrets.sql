BEGIN;
-- Store digests, not webhook authentication secrets.
ALTER TABLE provider_sync_roots ADD COLUMN IF NOT EXISTS subscription_secret_hash TEXT;
ALTER TABLE provider_sync_roots ADD COLUMN IF NOT EXISTS subscription_resource_id TEXT;
CREATE INDEX IF NOT EXISTS provider_sync_roots_subscription_idx
    ON provider_sync_roots(subscription_id) WHERE subscription_id IS NOT NULL;
INSERT INTO schema_migrations(version) VALUES ('015_sync_webhook_secrets') ON CONFLICT (version) DO NOTHING;
COMMIT;
