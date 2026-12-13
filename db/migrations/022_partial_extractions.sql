BEGIN;
ALTER TABLE item_extractions DROP CONSTRAINT IF EXISTS item_extractions_status_check;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_status_check CHECK(status IN ('pending','running','completed','partially_completed','failed'));
ALTER TABLE space_item_extractions DROP CONSTRAINT IF EXISTS space_item_extractions_status_check;
ALTER TABLE space_item_extractions ADD CONSTRAINT space_item_extractions_status_check CHECK(status IN ('pending','running','completed','partially_completed','failed'));
INSERT INTO schema_migrations(version) VALUES ('022_partial_extractions') ON CONFLICT(version) DO NOTHING;
COMMIT;
