-- Native provider sync state. Existing imports and legacy mappings are retained.
BEGIN;

CREATE TABLE IF NOT EXISTS provider_sync_roots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    connected_account_id UUID NOT NULL REFERENCES connected_accounts(id) ON DELETE CASCADE,
    root_external_id TEXT NOT NULL,
    cursor TEXT,
    subscription_id TEXT,
    subscription_expires_at TIMESTAMPTZ,
    last_synced_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'active', 'paused', 'needs_reconnect', 'error')),
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (connected_account_id, root_external_id),
    UNIQUE (id, connected_account_id)
);

CREATE TABLE IF NOT EXISTS provider_synced_items (
    root_id UUID NOT NULL REFERENCES provider_sync_roots(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    item_id UUID REFERENCES saved_items(id) ON DELETE SET NULL,
    parent_external_id TEXT,
    external_version TEXT,
    modified_at TIMESTAMPTZ,
    removed_at TIMESTAMPTZ,
    recover_until TIMESTAMPTZ,
    PRIMARY KEY (root_id, external_id),
    CHECK ((removed_at IS NULL AND recover_until IS NULL) OR
           (removed_at IS NOT NULL AND recover_until IS NOT NULL AND recover_until >= removed_at))
);
CREATE INDEX IF NOT EXISTS provider_synced_items_item_idx ON provider_synced_items(item_id);
CREATE INDEX IF NOT EXISTS provider_synced_items_recovery_idx ON provider_synced_items(recover_until) WHERE removed_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS provider_sync_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    connected_account_id UUID NOT NULL REFERENCES connected_accounts(id) ON DELETE CASCADE,
    root_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'dead')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_token UUID,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (root_id, connected_account_id) REFERENCES provider_sync_roots(id, connected_account_id) ON DELETE CASCADE,
    CHECK ((status = 'running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR
           (status <> 'running' AND lease_token IS NULL AND lease_expires_at IS NULL))
);
CREATE INDEX IF NOT EXISTS provider_sync_jobs_ready_idx ON provider_sync_jobs(available_at, created_at) WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS provider_sync_jobs_running_account_idx ON provider_sync_jobs(connected_account_id) WHERE status = 'running';
CREATE UNIQUE INDEX IF NOT EXISTS provider_sync_jobs_pending_root_idx ON provider_sync_jobs(root_id) WHERE status = 'pending';

INSERT INTO schema_migrations(version) VALUES ('013_provider_sync_foundation') ON CONFLICT (version) DO NOTHING;
COMMIT;
