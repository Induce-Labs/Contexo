BEGIN;

CREATE TABLE IF NOT EXISTS spaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS spaces_user_updated_idx ON spaces (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS space_items (
    space_id UUID NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    item_id UUID NOT NULL REFERENCES saved_items(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (space_id, item_id)
);
CREATE INDEX IF NOT EXISTS space_items_item_idx ON space_items (item_id);
CREATE INDEX IF NOT EXISTS space_items_added_idx ON space_items (space_id, added_at DESC);

INSERT INTO schema_migrations (version) VALUES ('008_spaces') ON CONFLICT (version) DO NOTHING;
COMMIT;
