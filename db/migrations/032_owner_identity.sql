BEGIN;

-- Introduce an internal owner key while preserving the Neon Auth subject text
-- consumed by the existing API. The exact subject is mapped, never cast to UUID.
CREATE TABLE app_users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_subject TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ
);

-- Historical ledger rows never stored file checksums. Keep recovered source
-- identity separate from execution identity and leave execution hashes NULL
-- when no deploy artifact proves which bytes ran.
CREATE TABLE schema_migration_artifacts (
    version TEXT PRIMARY KEY,
    source_file TEXT NOT NULL,
    source_sha256 CHAR(64) NOT NULL CHECK(length(source_sha256)=64),
    execution_sha256 CHAR(64) CHECK(execution_sha256 IS NULL OR length(execution_sha256)=64),
    provenance_status TEXT NOT NULL CHECK(provenance_status IN ('source_recovered_execution_unknown','applied_from_file')),
    source_revision TEXT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    execution_recorded_at TIMESTAMPTZ,
    CHECK ((provenance_status='source_recovered_execution_unknown' AND execution_sha256 IS NULL AND execution_recorded_at IS NULL)
        OR (provenance_status='applied_from_file' AND execution_sha256 IS NOT NULL AND execution_recorded_at IS NOT NULL))
);

INSERT INTO schema_migration_artifacts(version,source_file,source_sha256,provenance_status,source_revision)
VALUES
 ('029_import_suggestions','db/migrations/029_import_suggestions.sql','cc03a4242dcdbaf6ab9735aff2b791df29a018317dee4c08f325a8772dcf2a6d','source_recovered_execution_unknown','43deedf0684210216f7f606469ec84fcdec95bc3'),
 ('030_sync_baseline','db/migrations/030_sync_baseline.sql','e19ff265b4280c53938fc04627b2488b46ac3e7528aba935f5c906f4c313e058','source_recovered_execution_unknown','43deedf0684210216f7f606469ec84fcdec95bc3'),
 ('031_folder_items_picked','db/migrations/031_folder_items_picked.sql','c0533fe9d36f47dc6703a0620e31b9760d2922da9f2634b914d2f4f556f638bb','source_recovered_execution_unknown','43deedf0684210216f7f606469ec84fcdec95bc3');

INSERT INTO app_users (auth_subject)
SELECT DISTINCT subject
FROM (
    SELECT user_id AS subject FROM profiles
    UNION ALL SELECT user_id FROM saved_items
    UNION ALL SELECT user_id FROM folders
    UNION ALL SELECT user_id FROM uploaded_assets
    UNION ALL SELECT user_id FROM spaces
    UNION ALL SELECT user_id FROM connected_accounts
    UNION ALL SELECT user_id FROM imported_folders
    UNION ALL SELECT user_id FROM notion_imported_pages
    UNION ALL SELECT user_id FROM notion_oauth_states
    UNION ALL SELECT user_id FROM provider_oauth_states
    UNION ALL SELECT user_id FROM import_jobs
    UNION ALL SELECT user_id FROM import_suggestions
    UNION ALL SELECT user_id FROM item_extractions
) subjects
WHERE subject IS NOT NULL AND subject <> ''
ON CONFLICT (auth_subject) DO NOTHING;

-- Keep legacy user_id columns during the compatibility window. This trigger
-- fills owner_id for existing inserts and prevents callers from selecting an
-- owner different from the verified subject carried by the legacy row.
CREATE FUNCTION set_owner_id_from_subject() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    subject_value TEXT;
    resolved_owner UUID;
BEGIN
    subject_value := to_jsonb(NEW) ->> 'user_id';
    SELECT id INTO resolved_owner FROM public.app_users WHERE auth_subject = subject_value;
    IF resolved_owner IS NULL THEN
        RAISE EXCEPTION 'owner subject is not registered' USING ERRCODE = '23503';
    END IF;
    NEW := jsonb_populate_record(NEW, jsonb_build_object('owner_id', resolved_owner));
    RETURN NEW;
END;
$$;

-- Association owner IDs are derived from a parent, then composite FKs ensure
-- that all other endpoints belong to that same owner.
CREATE FUNCTION set_owner_id_from_parent() RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    resolved_owner UUID;
BEGIN
    CASE TG_TABLE_NAME
      WHEN 'folder_items' THEN SELECT owner_id INTO resolved_owner FROM public.folders WHERE id = NEW.folder_id;
      WHEN 'space_items' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'space_folders' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'imported_folder_items' THEN SELECT owner_id INTO resolved_owner FROM public.imported_folders WHERE id = NEW.folder_id;
      WHEN 'item_extraction_items' THEN SELECT owner_id INTO resolved_owner FROM public.item_extractions WHERE id = NEW.extraction_id;
      WHEN 'item_extraction_jobs' THEN SELECT owner_id INTO resolved_owner FROM public.item_extractions WHERE id = NEW.extraction_id;
      WHEN 'connected_account_secrets' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'sync_selections' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'sync_states' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'provider_sync_roots' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'provider_sync_jobs' THEN SELECT owner_id INTO resolved_owner FROM public.provider_sync_roots WHERE id = NEW.root_id;
      WHEN 'provider_synced_items' THEN SELECT owner_id INTO resolved_owner FROM public.provider_sync_roots WHERE id = NEW.root_id;
      WHEN 'space_item_extractions' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'document_extraction_results' THEN SELECT owner_id INTO resolved_owner FROM public.item_extractions WHERE id = NEW.extraction_id;
      WHEN 'anyapi_requests' THEN
        IF NEW.extraction_id IS NOT NULL THEN
          SELECT owner_id INTO resolved_owner FROM public.item_extractions WHERE id = NEW.extraction_id;
        END IF;
      ELSE RAISE EXCEPTION 'no owner derivation for table %', TG_TABLE_NAME USING ERRCODE = '22023';
    END CASE;
    IF resolved_owner IS NULL AND TG_TABLE_NAME <> 'anyapi_requests' THEN
        RAISE EXCEPTION 'owner parent is missing for table %', TG_TABLE_NAME USING ERRCODE = '23503';
    END IF;
    NEW := jsonb_populate_record(NEW, jsonb_build_object('owner_id', resolved_owner));
    RETURN NEW;
END;
$$;

ALTER TABLE profiles ADD COLUMN owner_id UUID;
ALTER TABLE saved_items ADD COLUMN owner_id UUID;
ALTER TABLE folders ADD COLUMN owner_id UUID;
ALTER TABLE uploaded_assets ADD COLUMN owner_id UUID;
ALTER TABLE spaces ADD COLUMN owner_id UUID;
ALTER TABLE connected_accounts ADD COLUMN owner_id UUID;
ALTER TABLE imported_folders ADD COLUMN owner_id UUID;
ALTER TABLE notion_imported_pages ADD COLUMN owner_id UUID;
ALTER TABLE notion_oauth_states ADD COLUMN owner_id UUID;
ALTER TABLE provider_oauth_states ADD COLUMN owner_id UUID;
ALTER TABLE import_jobs ADD COLUMN owner_id UUID;
ALTER TABLE import_suggestions ADD COLUMN owner_id UUID;
ALTER TABLE item_extractions ADD COLUMN owner_id UUID;
ALTER TABLE folder_items ADD COLUMN owner_id UUID;
ALTER TABLE space_items ADD COLUMN owner_id UUID;
ALTER TABLE space_folders ADD COLUMN owner_id UUID;
ALTER TABLE imported_folder_items ADD COLUMN owner_id UUID;
ALTER TABLE item_extraction_items ADD COLUMN owner_id UUID;
ALTER TABLE item_extraction_jobs ADD COLUMN owner_id UUID;
ALTER TABLE connected_account_secrets ADD COLUMN owner_id UUID;
ALTER TABLE sync_selections ADD COLUMN owner_id UUID;
ALTER TABLE sync_states ADD COLUMN owner_id UUID;
ALTER TABLE provider_sync_roots ADD COLUMN owner_id UUID;
ALTER TABLE provider_sync_jobs ADD COLUMN owner_id UUID;
ALTER TABLE provider_synced_items ADD COLUMN owner_id UUID;
ALTER TABLE space_item_extractions ADD COLUMN owner_id UUID;
ALTER TABLE document_extraction_results ADD COLUMN owner_id UUID;
ALTER TABLE anyapi_requests ADD COLUMN owner_id UUID;

UPDATE profiles t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE saved_items t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE folders t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE uploaded_assets t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE spaces t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE connected_accounts t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE imported_folders t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE notion_imported_pages t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE notion_oauth_states t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE provider_oauth_states t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE import_jobs t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE import_suggestions t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE item_extractions t SET owner_id = u.id FROM app_users u WHERE u.auth_subject = t.user_id;
UPDATE folder_items t SET owner_id = f.owner_id FROM folders f WHERE f.id = t.folder_id;
UPDATE space_items t SET owner_id = s.owner_id FROM spaces s WHERE s.id = t.space_id;
UPDATE space_folders t SET owner_id = s.owner_id FROM spaces s WHERE s.id = t.space_id;
UPDATE imported_folder_items t SET owner_id = f.owner_id FROM imported_folders f WHERE f.id = t.folder_id;
UPDATE item_extraction_items t SET owner_id = e.owner_id FROM item_extractions e WHERE e.id = t.extraction_id;
UPDATE item_extraction_jobs t SET owner_id = e.owner_id FROM item_extractions e WHERE e.id = t.extraction_id;
UPDATE connected_account_secrets t SET owner_id = a.owner_id FROM connected_accounts a WHERE a.id = t.connected_account_id;
UPDATE sync_selections t SET owner_id = a.owner_id FROM connected_accounts a WHERE a.id = t.connected_account_id;
UPDATE sync_states t SET owner_id = a.owner_id FROM connected_accounts a WHERE a.id = t.connected_account_id;
UPDATE provider_sync_roots t SET owner_id = a.owner_id FROM connected_accounts a WHERE a.id = t.connected_account_id;
UPDATE provider_sync_jobs t SET owner_id = r.owner_id FROM provider_sync_roots r WHERE r.id = t.root_id;
UPDATE provider_synced_items t SET owner_id = r.owner_id FROM provider_sync_roots r WHERE r.id = t.root_id;
UPDATE space_item_extractions t SET owner_id = s.owner_id FROM spaces s WHERE s.id = t.space_id;
UPDATE document_extraction_results t SET owner_id = e.owner_id FROM item_extractions e WHERE e.id = t.extraction_id;
UPDATE anyapi_requests t SET owner_id = e.owner_id FROM item_extractions e WHERE e.id = t.extraction_id;

CREATE TRIGGER profiles_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON profiles FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER saved_items_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON saved_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER folders_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON folders FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER uploaded_assets_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON uploaded_assets FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER spaces_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON spaces FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER connected_accounts_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON connected_accounts FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER imported_folders_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON imported_folders FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER notion_imported_pages_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON notion_imported_pages FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER notion_oauth_states_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON notion_oauth_states FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER provider_oauth_states_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON provider_oauth_states FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER import_jobs_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON import_jobs FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER import_suggestions_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON import_suggestions FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();
CREATE TRIGGER item_extractions_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON item_extractions FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_subject();

CREATE TRIGGER folder_items_owner_parent_trg BEFORE INSERT OR UPDATE OF folder_id,item_id ON folder_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER space_items_owner_parent_trg BEFORE INSERT OR UPDATE OF space_id,item_id ON space_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER space_folders_owner_parent_trg BEFORE INSERT OR UPDATE OF space_id,folder_id ON space_folders FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER imported_folder_items_owner_parent_trg BEFORE INSERT OR UPDATE OF folder_id,item_id ON imported_folder_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER item_extraction_items_owner_parent_trg BEFORE INSERT OR UPDATE OF extraction_id,item_id ON item_extraction_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER item_extraction_jobs_owner_parent_trg BEFORE INSERT OR UPDATE OF extraction_id ON item_extraction_jobs FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER connected_account_secrets_owner_parent_trg BEFORE INSERT OR UPDATE OF connected_account_id ON connected_account_secrets FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER sync_selections_owner_parent_trg BEFORE INSERT OR UPDATE OF connected_account_id ON sync_selections FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER sync_states_owner_parent_trg BEFORE INSERT OR UPDATE OF connected_account_id,selection_id,item_id ON sync_states FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER provider_sync_roots_owner_parent_trg BEFORE INSERT OR UPDATE OF connected_account_id ON provider_sync_roots FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER provider_sync_jobs_owner_parent_trg BEFORE INSERT OR UPDATE OF connected_account_id,root_id ON provider_sync_jobs FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER provider_synced_items_owner_parent_trg BEFORE INSERT OR UPDATE OF root_id,item_id ON provider_synced_items FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER space_item_extractions_owner_parent_trg BEFORE INSERT OR UPDATE OF space_id,item_id ON space_item_extractions FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER document_extraction_results_owner_parent_trg BEFORE INSERT OR UPDATE OF extraction_id ON document_extraction_results FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();
CREATE TRIGGER anyapi_requests_owner_parent_trg BEFORE INSERT OR UPDATE OF extraction_id ON anyapi_requests FOR EACH ROW EXECUTE FUNCTION set_owner_id_from_parent();

ALTER TABLE profiles ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE saved_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE folders ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE uploaded_assets ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE spaces ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE connected_accounts ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE imported_folders ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE notion_imported_pages ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE notion_oauth_states ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE provider_oauth_states ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE import_jobs ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE import_suggestions ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE item_extractions ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE folder_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE space_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE space_folders ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE imported_folder_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE item_extraction_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE item_extraction_jobs ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE connected_account_secrets ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE sync_selections ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE sync_states ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE provider_sync_roots ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE provider_sync_jobs ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE provider_synced_items ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE space_item_extractions ALTER COLUMN owner_id SET NOT NULL;
ALTER TABLE document_extraction_results ALTER COLUMN owner_id SET NOT NULL;

CREATE UNIQUE INDEX profiles_owner_id_uq ON profiles(owner_id);
CREATE UNIQUE INDEX saved_items_owner_id_id_uq ON saved_items(owner_id,id);
CREATE UNIQUE INDEX folders_owner_id_id_uq ON folders(owner_id,id);
CREATE UNIQUE INDEX spaces_owner_id_id_uq ON spaces(owner_id,id);
CREATE UNIQUE INDEX connected_accounts_owner_id_id_uq ON connected_accounts(owner_id,id);
CREATE UNIQUE INDEX imported_folders_owner_id_id_uq ON imported_folders(owner_id,id);
CREATE UNIQUE INDEX item_extractions_owner_id_id_uq ON item_extractions(owner_id,id);
CREATE UNIQUE INDEX uploaded_assets_owner_id_id_uq ON uploaded_assets(owner_id,id);
CREATE UNIQUE INDEX import_jobs_owner_id_id_uq ON import_jobs(owner_id,id);
CREATE UNIQUE INDEX import_suggestions_owner_id_id_uq ON import_suggestions(owner_id,id);
CREATE UNIQUE INDEX notion_pages_owner_item_uq ON notion_imported_pages(owner_id,item_id);
CREATE UNIQUE INDEX sync_selections_owner_account_id_uq ON sync_selections(owner_id,connected_account_id,id);
CREATE UNIQUE INDEX space_items_owner_space_item_uq ON space_items(owner_id,space_id,item_id);
CREATE UNIQUE INDEX provider_roots_owner_account_id_uq ON provider_sync_roots(owner_id,connected_account_id,id);
CREATE UNIQUE INDEX provider_roots_owner_id_uq ON provider_sync_roots(owner_id,id);
CREATE UNIQUE INDEX extraction_jobs_owner_extraction_id_uq ON item_extraction_jobs(owner_id,extraction_id,id);
CREATE UNIQUE INDEX space_item_extractions_owner_space_item_uq ON space_item_extractions(owner_id,space_id,item_id);
CREATE UNIQUE INDEX document_extractions_owner_id_uq ON document_extraction_results(owner_id,extraction_id);

ALTER TABLE profiles ADD CONSTRAINT profiles_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE saved_items ADD CONSTRAINT saved_items_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE folders ADD CONSTRAINT folders_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE uploaded_assets ADD CONSTRAINT uploaded_assets_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE spaces ADD CONSTRAINT spaces_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE connected_accounts ADD CONSTRAINT connected_accounts_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE imported_folders ADD CONSTRAINT imported_folders_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE notion_imported_pages ADD CONSTRAINT notion_pages_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE notion_oauth_states ADD CONSTRAINT notion_oauth_states_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE provider_oauth_states ADD CONSTRAINT provider_oauth_states_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE import_jobs ADD CONSTRAINT import_jobs_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE import_suggestions ADD CONSTRAINT import_suggestions_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE anyapi_requests ADD CONSTRAINT anyapi_requests_owner_fk FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT NOT VALID;

ALTER TABLE folder_items ADD CONSTRAINT folder_items_owner_folder_fk FOREIGN KEY(owner_id,folder_id) REFERENCES folders(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE folder_items ADD CONSTRAINT folder_items_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE space_items ADD CONSTRAINT space_items_owner_space_fk FOREIGN KEY(owner_id,space_id) REFERENCES spaces(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE space_items ADD CONSTRAINT space_items_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE space_folders ADD CONSTRAINT space_folders_owner_space_fk FOREIGN KEY(owner_id,space_id) REFERENCES spaces(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE space_folders ADD CONSTRAINT space_folders_owner_folder_fk FOREIGN KEY(owner_id,folder_id) REFERENCES imported_folders(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE imported_folder_items ADD CONSTRAINT imported_folder_items_owner_folder_fk FOREIGN KEY(owner_id,folder_id) REFERENCES imported_folders(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE imported_folder_items ADD CONSTRAINT imported_folder_items_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_items ADD CONSTRAINT extraction_items_owner_extraction_fk FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_items ADD CONSTRAINT extraction_items_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_jobs ADD CONSTRAINT extraction_jobs_owner_extraction_fk FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE connected_account_secrets ADD CONSTRAINT account_secrets_owner_account_fk FOREIGN KEY(owner_id,connected_account_id) REFERENCES connected_accounts(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE sync_selections ADD CONSTRAINT sync_selections_owner_account_fk FOREIGN KEY(owner_id,connected_account_id) REFERENCES connected_accounts(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE sync_states ADD CONSTRAINT sync_states_owner_account_fk FOREIGN KEY(owner_id,connected_account_id) REFERENCES connected_accounts(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE sync_states ADD CONSTRAINT sync_states_owner_selection_fk FOREIGN KEY(owner_id,connected_account_id,selection_id) REFERENCES sync_selections(owner_id,connected_account_id,id) ON DELETE SET NULL (selection_id) NOT VALID;
ALTER TABLE sync_states ADD CONSTRAINT sync_states_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE SET NULL (item_id) NOT VALID;
ALTER TABLE provider_sync_roots ADD CONSTRAINT provider_roots_owner_account_fk FOREIGN KEY(owner_id,connected_account_id) REFERENCES connected_accounts(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE provider_sync_jobs ADD CONSTRAINT provider_jobs_owner_root_fk FOREIGN KEY(owner_id,connected_account_id,root_id) REFERENCES provider_sync_roots(owner_id,connected_account_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE provider_synced_items ADD CONSTRAINT provider_items_owner_root_fk FOREIGN KEY(owner_id,root_id) REFERENCES provider_sync_roots(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE provider_synced_items ADD CONSTRAINT provider_items_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE SET NULL (item_id) NOT VALID;
ALTER TABLE space_item_extractions ADD CONSTRAINT space_extractions_owner_membership_fk FOREIGN KEY(owner_id,space_id,item_id) REFERENCES space_items(owner_id,space_id,item_id) ON DELETE CASCADE NOT VALID;
ALTER TABLE document_extraction_results ADD CONSTRAINT document_results_owner_extraction_fk FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE anyapi_requests ADD CONSTRAINT anyapi_owner_extraction_fk FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE SET NULL (extraction_id) NOT VALID;
ALTER TABLE uploaded_assets ADD CONSTRAINT uploaded_assets_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE SET NULL (item_id) NOT VALID;
ALTER TABLE notion_imported_pages ADD CONSTRAINT notion_pages_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE notion_imported_pages ADD CONSTRAINT notion_pages_owner_parent_fk FOREIGN KEY(owner_id,parent_item_id) REFERENCES saved_items(owner_id,id) ON DELETE SET NULL (parent_item_id) NOT VALID;
ALTER TABLE import_suggestions ADD CONSTRAINT suggestions_owner_folder_fk FOREIGN KEY(owner_id,folder_id) REFERENCES imported_folders(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE import_suggestions ADD CONSTRAINT suggestions_owner_parent_fk FOREIGN KEY(owner_id,parent_item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE import_suggestions ADD CONSTRAINT suggestions_owner_item_fk FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;

ALTER TABLE folders ADD CONSTRAINT folders_owner_parent_fk FOREIGN KEY(owner_id,parent_folder_id) REFERENCES folders(owner_id,id) ON DELETE CASCADE NOT VALID;

ALTER TABLE profiles VALIDATE CONSTRAINT profiles_owner_fk;
ALTER TABLE saved_items VALIDATE CONSTRAINT saved_items_owner_fk;
ALTER TABLE folders VALIDATE CONSTRAINT folders_owner_fk;
ALTER TABLE uploaded_assets VALIDATE CONSTRAINT uploaded_assets_owner_fk;
ALTER TABLE spaces VALIDATE CONSTRAINT spaces_owner_fk;
ALTER TABLE connected_accounts VALIDATE CONSTRAINT connected_accounts_owner_fk;
ALTER TABLE imported_folders VALIDATE CONSTRAINT imported_folders_owner_fk;
ALTER TABLE notion_imported_pages VALIDATE CONSTRAINT notion_pages_owner_fk;
ALTER TABLE notion_oauth_states VALIDATE CONSTRAINT notion_oauth_states_owner_fk;
ALTER TABLE provider_oauth_states VALIDATE CONSTRAINT provider_oauth_states_owner_fk;
ALTER TABLE import_jobs VALIDATE CONSTRAINT import_jobs_owner_fk;
ALTER TABLE import_suggestions VALIDATE CONSTRAINT import_suggestions_owner_fk;
ALTER TABLE item_extractions VALIDATE CONSTRAINT item_extractions_owner_fk;
ALTER TABLE anyapi_requests VALIDATE CONSTRAINT anyapi_requests_owner_fk;
ALTER TABLE folder_items VALIDATE CONSTRAINT folder_items_owner_folder_fk;
ALTER TABLE folder_items VALIDATE CONSTRAINT folder_items_owner_item_fk;
ALTER TABLE space_items VALIDATE CONSTRAINT space_items_owner_space_fk;
ALTER TABLE space_items VALIDATE CONSTRAINT space_items_owner_item_fk;
ALTER TABLE space_folders VALIDATE CONSTRAINT space_folders_owner_space_fk;
ALTER TABLE space_folders VALIDATE CONSTRAINT space_folders_owner_folder_fk;
ALTER TABLE imported_folder_items VALIDATE CONSTRAINT imported_folder_items_owner_folder_fk;
ALTER TABLE imported_folder_items VALIDATE CONSTRAINT imported_folder_items_owner_item_fk;
ALTER TABLE item_extraction_items VALIDATE CONSTRAINT extraction_items_owner_extraction_fk;
ALTER TABLE item_extraction_items VALIDATE CONSTRAINT extraction_items_owner_item_fk;
ALTER TABLE item_extraction_jobs VALIDATE CONSTRAINT extraction_jobs_owner_extraction_fk;
ALTER TABLE connected_account_secrets VALIDATE CONSTRAINT account_secrets_owner_account_fk;
ALTER TABLE sync_selections VALIDATE CONSTRAINT sync_selections_owner_account_fk;
ALTER TABLE sync_states VALIDATE CONSTRAINT sync_states_owner_account_fk;
ALTER TABLE sync_states VALIDATE CONSTRAINT sync_states_owner_selection_fk;
ALTER TABLE sync_states VALIDATE CONSTRAINT sync_states_owner_item_fk;
ALTER TABLE provider_sync_roots VALIDATE CONSTRAINT provider_roots_owner_account_fk;
ALTER TABLE provider_sync_jobs VALIDATE CONSTRAINT provider_jobs_owner_root_fk;
ALTER TABLE provider_synced_items VALIDATE CONSTRAINT provider_items_owner_root_fk;
ALTER TABLE provider_synced_items VALIDATE CONSTRAINT provider_items_owner_item_fk;
ALTER TABLE space_item_extractions VALIDATE CONSTRAINT space_extractions_owner_membership_fk;
ALTER TABLE document_extraction_results VALIDATE CONSTRAINT document_results_owner_extraction_fk;
ALTER TABLE anyapi_requests VALIDATE CONSTRAINT anyapi_owner_extraction_fk;
ALTER TABLE uploaded_assets VALIDATE CONSTRAINT uploaded_assets_owner_item_fk;
ALTER TABLE notion_imported_pages VALIDATE CONSTRAINT notion_pages_owner_item_fk;
ALTER TABLE notion_imported_pages VALIDATE CONSTRAINT notion_pages_owner_parent_fk;
ALTER TABLE import_suggestions VALIDATE CONSTRAINT suggestions_owner_folder_fk;
ALTER TABLE import_suggestions VALIDATE CONSTRAINT suggestions_owner_parent_fk;
ALTER TABLE import_suggestions VALIDATE CONSTRAINT suggestions_owner_item_fk;
ALTER TABLE folders VALIDATE CONSTRAINT folders_owner_parent_fk;

CREATE INDEX saved_items_owner_category_activity_idx ON saved_items(owner_id,category_id,activity_at DESC);
CREATE INDEX saved_items_owner_created_idx ON saved_items(owner_id,created_at DESC);
CREATE INDEX spaces_owner_updated_idx ON spaces(owner_id,updated_at DESC);
CREATE INDEX folders_owner_parent_idx ON folders(owner_id,parent_folder_id);
CREATE INDEX folder_items_owner_item_idx ON folder_items(owner_id,item_id);
CREATE INDEX space_items_owner_item_idx ON space_items(owner_id,item_id);
CREATE INDEX imported_folder_items_owner_item_idx ON imported_folder_items(owner_id,item_id);
CREATE INDEX uploaded_assets_owner_item_idx ON uploaded_assets(owner_id,item_id);
CREATE INDEX import_suggestions_owner_status_idx ON import_suggestions(owner_id,status,updated_at DESC);

INSERT INTO schema_migrations(version) VALUES ('032_owner_identity') ON CONFLICT(version) DO NOTHING;
COMMIT;
