BEGIN;
CREATE TABLE IF NOT EXISTS space_item_extractions (
    space_id UUID NOT NULL,
    item_id UUID NOT NULL,
    extraction_id UUID REFERENCES item_extractions(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed')),
    data JSONB,
    extracted_text TEXT,
    last_error TEXT,
    extracted_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(space_id,item_id),
    FOREIGN KEY(space_id,item_id) REFERENCES space_items(space_id,item_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS space_item_extractions_status_idx ON space_item_extractions(space_id,status,updated_at DESC);
INSERT INTO space_item_extractions(space_id,item_id,extraction_id,status,data,extracted_text,last_error,extracted_at,updated_at)
SELECT si.space_id,si.item_id,e.id,e.status,e.data,e.extracted_text,e.last_error,e.refreshed_at,now()
FROM space_items si JOIN item_extraction_items x ON x.item_id=si.item_id
JOIN item_extractions e ON e.id=x.extraction_id
ON CONFLICT(space_id,item_id) DO NOTHING;
INSERT INTO schema_migrations(version) VALUES ('019_space_item_extractions') ON CONFLICT(version) DO NOTHING;
COMMIT;
