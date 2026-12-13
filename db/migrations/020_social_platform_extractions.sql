BEGIN;
ALTER TABLE item_extractions DROP CONSTRAINT IF EXISTS item_extractions_extraction_type_check;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_extraction_type_check
 CHECK (extraction_type IN ('webpage','social_profile','social_post'));
INSERT INTO schema_migrations(version) VALUES ('020_social_platform_extractions') ON CONFLICT(version) DO NOTHING;
COMMIT;
