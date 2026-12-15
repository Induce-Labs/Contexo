BEGIN;

-- API and worker use separate Neon credentials. Roles are intentionally
-- created without passwords, which must be provisioned out of band.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='contexo_api') THEN
        CREATE ROLE contexo_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='contexo_worker') THEN
        CREATE ROLE contexo_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
    END IF;
END $$;
ALTER FUNCTION set_owner_id_from_subject() SECURITY DEFINER;
ALTER FUNCTION set_owner_id_from_subject() SET search_path=pg_catalog,public;
ALTER FUNCTION set_owner_id_from_parent() SECURITY DEFINER;
ALTER FUNCTION set_owner_id_from_parent() SET search_path=pg_catalog,public;

CREATE FUNCTION app_current_owner_id() RETURNS UUID
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
    SELECT id FROM public.app_users
    WHERE auth_subject = NULLIF(current_setting('app.auth_subject', true),'')
$$;
REVOKE ALL ON FUNCTION app_current_owner_id() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app_current_owner_id() TO contexo_api;

CREATE FUNCTION register_current_app_user() RETURNS UUID
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE subject_value TEXT;
DECLARE user_uuid UUID;
BEGIN
    subject_value := NULLIF(current_setting('app.auth_subject',true),'');
    IF subject_value IS NULL THEN
        RAISE EXCEPTION 'authenticated Neon Auth subject is required';
    END IF;
    INSERT INTO public.app_users(auth_subject) VALUES(subject_value)
    ON CONFLICT(auth_subject) DO UPDATE SET auth_subject=EXCLUDED.auth_subject
    RETURNING id INTO user_uuid;
    RETURN user_uuid;
END;
$$;
REVOKE ALL ON FUNCTION register_current_app_user() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION register_current_app_user() TO contexo_api,contexo_worker;

-- Install the same owner policy on every row carrying the normalized owner FK.
DO $$
DECLARE t RECORD;
BEGIN
    FOR t IN
        SELECT DISTINCT table_name
        FROM information_schema.columns
        WHERE table_schema='public' AND column_name='owner_id'
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',t.table_name);
        EXECUTE format('CREATE POLICY contexo_api_owner_policy ON public.%I TO contexo_api USING (owner_id=public.app_current_owner_id()) WITH CHECK (owner_id=public.app_current_owner_id())',t.table_name);
        EXECUTE format('GRANT SELECT,INSERT,UPDATE,DELETE ON public.%I TO contexo_api',t.table_name);
    END LOOP;
END $$;

ALTER TABLE app_users ENABLE ROW LEVEL SECURITY;
CREATE POLICY app_users_self_read ON app_users TO contexo_api
    USING (auth_subject=NULLIF(current_setting('app.auth_subject',true),''));
GRANT SELECT ON app_users TO contexo_api;
GRANT USAGE ON SCHEMA public TO contexo_api,contexo_worker;

-- A worker sees the durable queue across tenants. Its SQL privileges remain
-- limited to extraction inputs, progress, attempts and immutable results.
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'item_extraction_jobs','item_extractions','item_extraction_items','saved_items',
        'uploaded_assets','content_versions','input_manifests','input_objects',
        'spaces','space_items','space_item_extractions','item_extraction_heads','connected_accounts',
        'connected_account_secrets','sync_states','sync_selections','provider_sync_roots',
        'provider_sync_jobs','provider_synced_items','import_jobs'
    ] LOOP
        EXECUTE format('CREATE POLICY contexo_worker_queue_policy ON public.%I TO contexo_worker USING (true) WITH CHECK (true)',t);
        EXECUTE format('GRANT SELECT ON public.%I TO contexo_worker',t);
    END LOOP;
    GRANT UPDATE ON item_extraction_jobs,item_extractions,space_item_extractions TO contexo_worker;
    GRANT INSERT,UPDATE ON item_extraction_heads TO contexo_worker;
    GRANT UPDATE ON connected_accounts,connected_account_secrets TO contexo_worker;
    GRANT SELECT,UPDATE ON provider_sync_roots,import_jobs TO contexo_worker;
    GRANT SELECT,INSERT,UPDATE ON provider_sync_jobs TO contexo_worker;
    GRANT SELECT ON provider_synced_items,sync_selections TO contexo_worker;
    GRANT SELECT,INSERT,UPDATE,DELETE ON provider_synced_items,sync_states TO contexo_worker;
    GRANT INSERT,UPDATE ON saved_items TO contexo_worker;
    GRANT INSERT ON extraction_job_attempts,provider_execution_evidence,extraction_results,anyapi_requests TO contexo_worker;
    GRANT UPDATE ON extraction_job_attempts TO contexo_worker;
END $$;
CREATE POLICY contexo_worker_attempts_policy ON extraction_job_attempts TO contexo_worker USING (true) WITH CHECK (true);
CREATE POLICY contexo_worker_evidence_policy ON provider_execution_evidence TO contexo_worker USING (true) WITH CHECK (true);
CREATE POLICY contexo_worker_results_policy ON extraction_results TO contexo_worker USING (true) WITH CHECK (true);
CREATE POLICY contexo_worker_requests_policy ON anyapi_requests TO contexo_worker USING (true) WITH CHECK (true);
GRANT SELECT,UPDATE ON extraction_job_attempts TO contexo_worker;
GRANT INSERT ON provider_execution_evidence,extraction_results,anyapi_requests TO contexo_worker;
-- Provider callbacks are authenticated outside PostgreSQL and need only the
-- webhook bootstrap secret. It is a singleton, not tenant-owned.
GRANT SELECT,INSERT ON notion_webhook_secret TO contexo_worker;
REVOKE INSERT,UPDATE,DELETE ON input_manifests,input_objects,content_versions,
    extraction_results,provider_execution_evidence FROM contexo_api;

-- A new item or a meaningful source/content update receives a new baseline
-- version. Legacy source bytes are intentionally not labeled verified.
CREATE FUNCTION record_saved_item_content_version() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE next_version INTEGER;
BEGIN
    IF TG_OP='UPDATE' AND
       NEW.source_url IS NOT DISTINCT FROM OLD.source_url AND
       NEW.content_type IS NOT DISTINCT FROM OLD.content_type AND
       NEW.extracted_text IS NOT DISTINCT FROM OLD.extracted_text AND
       NEW.indexed_text IS NOT DISTINCT FROM OLD.indexed_text AND
       NEW.metadata IS NOT DISTINCT FROM OLD.metadata THEN
        RETURN NEW;
    END IF;
    SELECT COALESCE(max(version_no),0)+1 INTO next_version
    FROM public.content_versions WHERE owner_id=NEW.owner_id AND item_id=NEW.id;
    INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,
                source_url,provider,content_type,captured_at,capture_metadata)
    VALUES(NEW.owner_id,NEW.id,next_version,'legacy_unverified',NEW.source_url,
           NEW.metadata->>'provider',NEW.content_type,now(),
           jsonb_build_object('capture','saved_item_write','version_source','database_trigger'));
    RETURN NEW;
END;
$$;
CREATE TRIGGER saved_items_content_version_insert AFTER INSERT ON saved_items
    FOR EACH ROW EXECUTE FUNCTION record_saved_item_content_version();
CREATE TRIGGER saved_items_content_version_update AFTER UPDATE OF source_url,content_type,extracted_text,indexed_text,metadata ON saved_items
    FOR EACH ROW EXECUTE FUNCTION record_saved_item_content_version();

CREATE FUNCTION attach_asset_to_latest_content_version() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF NEW.item_id IS NOT NULL AND NEW.content_version_id IS NULL THEN
        SELECT id INTO NEW.content_version_id FROM public.content_versions
        WHERE owner_id=NEW.owner_id AND item_id=NEW.item_id
        ORDER BY version_no DESC LIMIT 1;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER uploaded_assets_version_insert BEFORE INSERT OR UPDATE OF item_id,owner_id ON uploaded_assets
    FOR EACH ROW EXECUTE FUNCTION attach_asset_to_latest_content_version();

-- Uploaded bytes receive a new version when an asset is first attached. The
-- storage object is still legacy_unverified until an immutable manifest is
-- captured by a controlled ingest operation.
CREATE FUNCTION record_uploaded_asset_content_version() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE next_version INTEGER;
DECLARE new_version UUID;
DECLARE source_record RECORD;
BEGIN
    IF NEW.item_id IS NULL THEN RETURN NEW; END IF;
    SELECT i.source_url,i.content_type,i.metadata INTO source_record
    FROM public.saved_items i WHERE i.owner_id=NEW.owner_id AND i.id=NEW.item_id;
    IF NOT FOUND THEN RETURN NEW; END IF;
    SELECT COALESCE(max(version_no),0)+1 INTO next_version
    FROM public.content_versions WHERE owner_id=NEW.owner_id AND item_id=NEW.item_id;
    INSERT INTO public.content_versions(owner_id,item_id,version_no,provenance_status,
                source_url,provider,content_type,mime_type,captured_at,capture_metadata)
    VALUES(NEW.owner_id,NEW.item_id,next_version,'legacy_unverified',source_record.source_url,
           source_record.metadata->>'provider',source_record.content_type,NEW.mime_type,now(),
           jsonb_build_object('capture','uploaded_asset','asset_id',NEW.id,
                              'storage_key',NEW.storage_key,'storage_bucket',NEW.metadata->>'storage_bucket'))
    RETURNING id INTO new_version;
    UPDATE public.uploaded_assets SET content_version_id=new_version WHERE id=NEW.id;
    RETURN NEW;
END;
$$;
CREATE TRIGGER uploaded_assets_content_version_insert AFTER INSERT ON uploaded_assets
    FOR EACH ROW EXECUTE FUNCTION record_uploaded_asset_content_version();

-- An extraction identity belongs to one saved item. This prevents the legacy
-- URL/type key from silently sharing an unverified provider result across two
-- separate Collection items. Verified reuse remains fingerprint + recipe based.
ALTER TABLE item_extractions ADD COLUMN source_item_id UUID;
UPDATE item_extractions e SET source_item_id=x.item_id
FROM item_extraction_items x WHERE x.owner_id=e.owner_id AND x.extraction_id=e.id;
ALTER TABLE item_extractions ALTER COLUMN source_item_id SET NOT NULL;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_owner_source_item_fk
    FOREIGN KEY(owner_id,source_item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extractions VALIDATE CONSTRAINT item_extractions_owner_source_item_fk;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_owner_id_source_item_uq UNIQUE(owner_id,id,source_item_id);
ALTER TABLE item_extractions DROP CONSTRAINT IF EXISTS item_extractions_user_id_source_key_extraction_type_key;
CREATE UNIQUE INDEX item_extractions_source_item_recipe_uq
    ON item_extractions(owner_id,source_item_id,extraction_type,recipe_key);
ALTER TABLE item_extraction_items ADD CONSTRAINT extraction_inputs_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id,item_id) REFERENCES item_extractions(owner_id,id,source_item_id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_items VALIDATE CONSTRAINT extraction_inputs_owner_identity_fk;
ALTER TABLE item_extraction_jobs ADD CONSTRAINT extraction_jobs_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id,item_id) REFERENCES item_extractions(owner_id,id,source_item_id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_jobs VALIDATE CONSTRAINT extraction_jobs_owner_identity_fk;
ALTER TABLE extraction_results ADD CONSTRAINT extraction_results_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id,item_id) REFERENCES item_extractions(owner_id,id,source_item_id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE extraction_results VALIDATE CONSTRAINT extraction_results_owner_identity_fk;

-- Each binding is a distinct item-version input. Prior jobs/results retain
-- their old binding while future source changes append another one.
ALTER TABLE item_extraction_items DROP CONSTRAINT item_extraction_items_pkey;
ALTER TABLE item_extraction_items ADD PRIMARY KEY(owner_id,extraction_id,item_id,content_version_id);

CREATE FUNCTION bind_new_content_version_for_extraction() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE binding RECORD;
BEGIN
    FOR binding IN
        SELECT e.id AS extraction_id,e.extraction_type,e.recipe_key
        FROM public.item_extractions e
        WHERE e.owner_id=NEW.owner_id AND e.source_item_id=NEW.item_id
    LOOP
        INSERT INTO public.item_extraction_items(owner_id,extraction_id,item_id,content_version_id)
        VALUES(NEW.owner_id,binding.extraction_id,NEW.item_id,NEW.id)
        ON CONFLICT DO NOTHING;
        UPDATE public.item_extractions SET status='pending',last_error=NULL,stage='queued',updated_at=now()
        WHERE id=binding.extraction_id;
        INSERT INTO public.item_extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id)
        SELECT binding.extraction_id,x.id,x.item_id,x.content_version_id
        FROM public.item_extraction_items x
        WHERE x.owner_id=NEW.owner_id AND x.extraction_id=binding.extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
          AND NOT EXISTS(SELECT 1 FROM public.item_extraction_jobs j
                         WHERE j.owner_id=NEW.owner_id AND j.input_binding_id=x.id
                           AND j.status IN ('pending','running'));
        INSERT INTO public.item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,desired_binding_id)
        SELECT NEW.owner_id,NEW.item_id,binding.extraction_type,binding.extraction_type,x.id
        FROM public.item_extraction_items x
        WHERE x.owner_id=NEW.owner_id AND x.extraction_id=binding.extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
        ON CONFLICT(owner_id,item_id,extraction_type,recipe_family)
        DO UPDATE SET desired_binding_id=EXCLUDED.desired_binding_id,updated_at=now();
        UPDATE public.space_item_extractions SET status='pending',stage='queued',updated_at=now()
        WHERE owner_id=NEW.owner_id AND item_id=NEW.item_id AND extraction_id=binding.extraction_id;
    END LOOP;
    RETURN NEW;
END;
$$;
CREATE TRIGGER content_versions_bind_extraction_input AFTER INSERT ON content_versions
    FOR EACH ROW EXECUTE FUNCTION bind_new_content_version_for_extraction();

-- Verified versions require finalized manifests with at least one immutable
-- input object. Provider request evidence does not satisfy this invariant.
CREATE FUNCTION enforce_content_version_manifest() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF NEW.provenance_status='verified' THEN
        IF NEW.input_manifest_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM public.input_manifests m WHERE m.owner_id=NEW.owner_id
              AND m.id=NEW.input_manifest_id AND m.finalized_at IS NOT NULL
              AND m.input_fingerprint IS NOT NULL
        ) OR NOT EXISTS (
            SELECT 1 FROM public.input_objects o WHERE o.owner_id=NEW.owner_id
              AND o.manifest_id=NEW.input_manifest_id
        ) THEN
            RAISE EXCEPTION 'verified content version requires a finalized, fingerprinted manifest and input object';
        END IF;
    ELSIF NEW.input_manifest_id IS NOT NULL THEN
        RAISE EXCEPTION 'unverified content versions cannot reference an immutable input manifest';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER content_versions_manifest_guard BEFORE INSERT OR UPDATE ON content_versions
    FOR EACH ROW EXECUTE FUNCTION enforce_content_version_manifest();

-- Immutable provenance and result records are append-only. Saved-item deletion
-- may cascade its version rows. Referenced manifests and results remain.
CREATE FUNCTION reject_immutable_provenance_mutation() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF TG_OP='DELETE' AND TG_TABLE_NAME='content_versions'
       AND NOT EXISTS (SELECT 1 FROM public.saved_items i WHERE i.owner_id=OLD.owner_id AND i.id=OLD.item_id) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'table %.% is immutable; use its controlled creation operation',TG_TABLE_SCHEMA,TG_TABLE_NAME;
END;
$$;
CREATE TRIGGER input_manifests_immutable BEFORE UPDATE OR DELETE ON input_manifests FOR EACH ROW EXECUTE FUNCTION reject_immutable_provenance_mutation();
CREATE TRIGGER input_objects_immutable BEFORE UPDATE OR DELETE ON input_objects FOR EACH ROW EXECUTE FUNCTION reject_immutable_provenance_mutation();
CREATE TRIGGER content_versions_immutable BEFORE UPDATE OR DELETE ON content_versions FOR EACH ROW EXECUTE FUNCTION reject_immutable_provenance_mutation();
CREATE TRIGGER extraction_results_immutable BEFORE UPDATE OR DELETE ON extraction_results FOR EACH ROW EXECUTE FUNCTION reject_immutable_provenance_mutation();
CREATE TRIGGER provider_evidence_immutable BEFORE UPDATE OR DELETE ON provider_execution_evidence FOR EACH ROW EXECUTE FUNCTION reject_immutable_provenance_mutation();

-- The canonical extraction payload was backfilled into extraction_results by
-- 033. Remove the Space-level copy only when it exactly matches that result.
-- Any divergent historical Space payload is preserved for manual enrichment
-- review instead of being discarded.
UPDATE space_item_extractions sx
SET data=NULL,extracted_text=NULL
FROM extraction_results r
WHERE r.owner_id=sx.owner_id AND r.extraction_id=sx.extraction_id
  AND r.data IS NOT DISTINCT FROM sx.data
  AND r.extracted_text IS NOT DISTINCT FROM sx.extracted_text
  AND (sx.data IS NOT NULL OR sx.extracted_text IS NOT NULL);

INSERT INTO schema_migrations(version) VALUES ('034_rls_immutable_content') ON CONFLICT(version) DO NOTHING;
COMMIT;
