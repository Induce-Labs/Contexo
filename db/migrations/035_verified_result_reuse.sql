BEGIN;

-- An extraction identity may bind multiple saved-item versions only when
-- every binding has the same owner-scoped verified fingerprint and recipe.
-- source_item_id remains the identity's origin item for audit compatibility.
ALTER TABLE item_extraction_items DROP CONSTRAINT extraction_inputs_owner_identity_fk;
ALTER TABLE item_extraction_items ADD CONSTRAINT extraction_inputs_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_items VALIDATE CONSTRAINT extraction_inputs_owner_identity_fk;
ALTER TABLE item_extraction_jobs DROP CONSTRAINT extraction_jobs_owner_identity_fk;
ALTER TABLE item_extraction_jobs ADD CONSTRAINT extraction_jobs_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE CASCADE NOT VALID;
ALTER TABLE item_extraction_jobs VALIDATE CONSTRAINT extraction_jobs_owner_identity_fk;
ALTER TABLE item_extraction_jobs ALTER COLUMN input_binding_id SET NOT NULL;
ALTER TABLE item_extraction_jobs ALTER COLUMN item_id SET NOT NULL;
ALTER TABLE item_extraction_jobs ALTER COLUMN content_version_id SET NOT NULL;
ALTER TABLE extraction_results DROP CONSTRAINT extraction_results_owner_identity_fk;
ALTER TABLE extraction_results ADD CONSTRAINT extraction_results_owner_identity_fk
    FOREIGN KEY(owner_id,extraction_id) REFERENCES item_extractions(owner_id,id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE extraction_results VALIDATE CONSTRAINT extraction_results_owner_identity_fk;

DROP INDEX item_extractions_source_item_recipe_uq;
CREATE UNIQUE INDEX item_extractions_unverified_item_recipe_uq
    ON item_extractions(owner_id,source_item_id,extraction_type,recipe_key,source_key)
    WHERE NOT reuse_eligible;

ALTER TABLE item_extraction_heads
    DROP CONSTRAINT item_extraction_heads_owner_id_successful_extraction_id_su_fkey;
ALTER TABLE item_extraction_heads ADD CONSTRAINT extraction_heads_successful_result_fk
    FOREIGN KEY(owner_id,successful_extraction_id,successful_result_id)
    REFERENCES extraction_results(owner_id,extraction_id,id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE item_extraction_heads VALIDATE CONSTRAINT extraction_heads_successful_result_fk;

CREATE FUNCTION validate_extraction_result_reuse() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
DECLARE identity_row RECORD;
DECLARE target_binding RECORD;
DECLARE source_binding RECORD;
BEGIN
    SELECT e.reuse_eligible,e.provenance_status,e.fingerprint_algorithm,e.input_fingerprint
    INTO identity_row
    FROM public.item_extractions e
    WHERE e.owner_id=NEW.owner_id AND e.id=NEW.extraction_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'extraction identity does not exist'; END IF;

    SELECT x.id,x.item_id,x.content_version_id,v.provenance_status,m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO target_binding
    FROM public.item_extraction_items x
    JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE x.owner_id=NEW.owner_id AND x.id=NEW.input_binding_id
      AND x.extraction_id=NEW.extraction_id AND x.item_id=NEW.item_id
      AND x.content_version_id=NEW.content_version_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'result input binding does not match the content version'; END IF;

    IF NEW.provenance_status='verified' THEN
        IF identity_row.provenance_status<>'verified'
           OR target_binding.provenance_status<>'verified'
           OR target_binding.finalized_at IS NULL
           OR target_binding.fingerprint_algorithm IS DISTINCT FROM identity_row.fingerprint_algorithm
           OR target_binding.input_fingerprint IS DISTINCT FROM identity_row.input_fingerprint THEN
            RAISE EXCEPTION 'verified result requires the exact verified input bound to its extraction identity';
        END IF;
    END IF;

    IF identity_row.reuse_eligible AND
       (target_binding.provenance_status<>'verified' OR target_binding.finalized_at IS NULL
        OR target_binding.fingerprint_algorithm IS DISTINCT FROM identity_row.fingerprint_algorithm
        OR target_binding.input_fingerprint IS DISTINCT FROM identity_row.input_fingerprint) THEN
        RAISE EXCEPTION 'reusable extraction identity cannot bind an unverified or different input';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER extraction_results_reuse_guard
    BEFORE INSERT ON extraction_results
    FOR EACH ROW EXECUTE FUNCTION validate_extraction_result_reuse();

CREATE FUNCTION validate_extraction_head_result() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
DECLARE target RECORD;
DECLARE source RECORD;
DECLARE identity_row RECORD;
BEGIN
    IF NEW.desired_binding_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.item_extraction_items x
        WHERE x.owner_id=NEW.owner_id AND x.id=NEW.desired_binding_id AND x.item_id=NEW.item_id
    ) THEN
        RAISE EXCEPTION 'desired extraction binding belongs to another item';
    END IF;
    IF NEW.successful_result_id IS NULL THEN RETURN NEW; END IF;

    SELECT x.id,x.item_id,x.extraction_id,x.content_version_id,v.provenance_status,
           m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO target
    FROM public.item_extraction_items x
    JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE x.owner_id=NEW.owner_id AND x.id=NEW.successful_binding_id
      AND x.extraction_id=NEW.successful_extraction_id AND x.item_id=NEW.item_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'successful extraction binding belongs to another item'; END IF;

    SELECT r.id,r.input_binding_id,r.provenance_status,x.item_id,x.content_version_id,
           v.provenance_status AS source_provenance,m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO source
    FROM public.extraction_results r
    JOIN public.item_extraction_items x ON x.owner_id=r.owner_id AND x.id=r.input_binding_id
    JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE r.owner_id=NEW.owner_id AND r.extraction_id=NEW.successful_extraction_id AND r.id=NEW.successful_result_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'successful result does not belong to the selected extraction identity'; END IF;

    IF source.input_binding_id=target.id AND source.item_id=NEW.item_id THEN RETURN NEW; END IF;

    SELECT e.reuse_eligible,e.provenance_status,e.fingerprint_algorithm,e.input_fingerprint
    INTO identity_row FROM public.item_extractions e
    WHERE e.owner_id=NEW.owner_id AND e.id=NEW.successful_extraction_id;
    IF NOT identity_row.reuse_eligible OR identity_row.provenance_status<>'verified'
       OR source.provenance_status<>'verified' OR source.source_provenance<>'verified'
       OR source.finalized_at IS NULL OR target.provenance_status<>'verified'
       OR target.finalized_at IS NULL
       OR source.fingerprint_algorithm IS DISTINCT FROM target.fingerprint_algorithm
       OR source.input_fingerprint IS DISTINCT FROM target.input_fingerprint
       OR source.fingerprint_algorithm IS DISTINCT FROM identity_row.fingerprint_algorithm
       OR source.input_fingerprint IS DISTINCT FROM identity_row.input_fingerprint THEN
        RAISE EXCEPTION 'cross-item extraction result reuse requires the same verified input fingerprint and recipe';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER extraction_heads_result_guard
    BEFORE INSERT OR UPDATE OF desired_binding_id,successful_extraction_id,successful_binding_id,successful_result_id
    ON item_extraction_heads FOR EACH ROW EXECUTE FUNCTION validate_extraction_head_result();

CREATE FUNCTION validate_extraction_item_binding() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
DECLARE identity_row RECORD;
DECLARE version_row RECORD;
BEGIN
    SELECT reuse_eligible,provenance_status,fingerprint_algorithm,input_fingerprint
    INTO identity_row FROM public.item_extractions
    WHERE owner_id=NEW.owner_id AND id=NEW.extraction_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'extraction identity does not exist'; END IF;
    SELECT v.provenance_status,m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO version_row
    FROM public.content_versions v
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE v.owner_id=NEW.owner_id AND v.item_id=NEW.item_id AND v.id=NEW.content_version_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'content version does not belong to input item'; END IF;
    IF identity_row.reuse_eligible AND
       (identity_row.provenance_status<>'verified' OR version_row.provenance_status<>'verified'
        OR version_row.finalized_at IS NULL
        OR version_row.fingerprint_algorithm IS DISTINCT FROM identity_row.fingerprint_algorithm
        OR version_row.input_fingerprint IS DISTINCT FROM identity_row.input_fingerprint) THEN
        RAISE EXCEPTION 'reusable extraction identity requires a matching verified manifest';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER extraction_item_binding_identity_guard
    BEFORE INSERT OR UPDATE ON item_extraction_items
    FOR EACH ROW EXECUTE FUNCTION validate_extraction_item_binding();

-- Only the authenticated API may finalize a byte capture. The object key is
-- content-addressed, and workers still verify the digest after every read.
CREATE OR REPLACE FUNCTION reject_immutable_provenance_mutation() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF TG_OP='DELETE' AND TG_TABLE_NAME='content_versions' THEN
        IF NOT EXISTS (SELECT 1 FROM public.saved_items i WHERE i.owner_id=OLD.owner_id AND i.id=OLD.item_id) THEN
            RETURN OLD;
        END IF;
    END IF;
    IF TG_OP='UPDATE' AND TG_TABLE_NAME='input_manifests' THEN
        IF OLD.finalized_at IS NULL AND NEW.finalized_at IS NOT NULL
           AND NEW.id=OLD.id AND NEW.owner_id=OLD.owner_id
           AND NEW.manifest_format=OLD.manifest_format
           AND NEW.canonical_manifest=OLD.canonical_manifest
           AND NEW.fingerprint_algorithm=OLD.fingerprint_algorithm
           AND NEW.input_fingerprint=OLD.input_fingerprint
           AND NEW.created_at=OLD.created_at THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'table %.% is immutable; use its controlled creation operation',TG_TABLE_SCHEMA,TG_TABLE_NAME;
END;
$$;

CREATE FUNCTION prevent_append_to_finalized_input_manifest() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.input_manifests m
               WHERE m.owner_id=NEW.owner_id AND m.id=NEW.manifest_id AND m.finalized_at IS NOT NULL) THEN
        RAISE EXCEPTION 'finalized input manifest cannot accept more objects';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER input_objects_finalized_guard BEFORE INSERT ON input_objects
    FOR EACH ROW EXECUTE FUNCTION prevent_append_to_finalized_input_manifest();

CREATE OR REPLACE FUNCTION record_verified_uploaded_input(
    p_item_id UUID,p_storage_provider TEXT,p_bucket TEXT,p_object_key TEXT,
    p_mime_type TEXT,p_byte_size BIGINT,p_hash_algorithm TEXT,p_content_hash TEXT,
    p_fingerprint_algorithm TEXT,p_input_fingerprint TEXT,p_canonical_manifest JSONB
) RETURNS UUID
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE owner_uuid UUID;
DECLARE source_row RECORD;
DECLARE manifest_uuid UUID;
DECLARE version_uuid UUID;
DECLARE version_number INTEGER;
DECLARE object_manifest JSONB;
BEGIN
    owner_uuid := public.app_current_owner_id();
    IF owner_uuid IS NULL THEN RAISE EXCEPTION 'authenticated owner is required'; END IF;
    IF p_hash_algorithm<>'sha256' OR p_fingerprint_algorithm<>'sha256-canonical-json-v1'
       OR p_content_hash !~ '^[0-9a-f]{64}$' OR p_input_fingerprint !~ '^[0-9a-f]{64}$'
       OR p_byte_size<=0 OR p_storage_provider='' OR p_bucket='' OR p_mime_type=''
       OR position('/sha256/'||p_content_hash IN p_object_key)=0 THEN
        RAISE EXCEPTION 'invalid verified input object manifest';
    END IF;
    SELECT source_url,content_type,metadata INTO source_row
    FROM public.saved_items WHERE owner_id=owner_uuid AND id=p_item_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'saved item is not owned by the authenticated user'; END IF;
    object_manifest := p_canonical_manifest->'objects'->0;
    IF p_canonical_manifest->>'source_url' IS DISTINCT FROM source_row.source_url
       OR p_canonical_manifest->>'provider' IS DISTINCT FROM source_row.metadata->>'provider'
       OR p_canonical_manifest->>'provider_version' IS DISTINCT FROM source_row.metadata->>'provider_version'
       OR p_canonical_manifest->>'content_type' IS DISTINCT FROM source_row.content_type
       OR p_canonical_manifest->>'fingerprint_algorithm' IS DISTINCT FROM p_fingerprint_algorithm
       OR p_canonical_manifest->>'input_fingerprint' IS DISTINCT FROM p_input_fingerprint
       OR jsonb_array_length(COALESCE(p_canonical_manifest->'objects','[]'::jsonb))<>1
       OR object_manifest->>'storage_provider' IS DISTINCT FROM p_storage_provider
       OR object_manifest->>'bucket' IS DISTINCT FROM p_bucket
       OR object_manifest->>'object_key' IS DISTINCT FROM p_object_key
       OR object_manifest->>'mime_type' IS DISTINCT FROM p_mime_type
       OR (object_manifest->>'byte_size')::BIGINT IS DISTINCT FROM p_byte_size
       OR object_manifest->>'hash_algorithm' IS DISTINCT FROM p_hash_algorithm
       OR object_manifest->>'content_hash' IS DISTINCT FROM p_content_hash
       OR object_manifest->>'content_addressed' IS DISTINCT FROM 'true' THEN
        RAISE EXCEPTION 'input manifest fields do not match the saved item or immutable object reference';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(owner_uuid::text||':'||p_fingerprint_algorithm||':'||p_input_fingerprint,0));
    SELECT id INTO manifest_uuid FROM public.input_manifests
    WHERE owner_id=owner_uuid AND fingerprint_algorithm=p_fingerprint_algorithm
      AND input_fingerprint=p_input_fingerprint AND finalized_at IS NOT NULL;
    IF manifest_uuid IS NULL THEN
        INSERT INTO public.input_manifests(owner_id,manifest_format,canonical_manifest,
                    fingerprint_algorithm,input_fingerprint,finalized_at)
        VALUES(owner_uuid,'contexo-input-manifest-v1',p_canonical_manifest,p_fingerprint_algorithm,
               p_input_fingerprint,NULL) RETURNING id INTO manifest_uuid;
        INSERT INTO public.input_objects(owner_id,manifest_id,ordinal,storage_provider,bucket,object_key,
                    mime_type,byte_size,hash_algorithm,content_hash)
        VALUES(owner_uuid,manifest_uuid,0,p_storage_provider,p_bucket,p_object_key,p_mime_type,
               p_byte_size,p_hash_algorithm,p_content_hash);
        UPDATE public.input_manifests SET finalized_at=now()
        WHERE owner_id=owner_uuid AND id=manifest_uuid;
    ELSIF NOT EXISTS (
        SELECT 1 FROM public.input_objects o WHERE o.owner_id=owner_uuid AND o.manifest_id=manifest_uuid
          AND o.ordinal=0 AND o.storage_provider=p_storage_provider AND o.bucket=p_bucket
          AND o.object_key=p_object_key AND o.mime_type=p_mime_type AND o.byte_size=p_byte_size
          AND o.hash_algorithm=p_hash_algorithm AND o.content_hash=p_content_hash
    ) THEN
        RAISE EXCEPTION 'existing input fingerprint points at a different immutable object';
    END IF;

    SELECT COALESCE(max(version_no),0)+1 INTO version_number
    FROM public.content_versions WHERE owner_id=owner_uuid AND item_id=p_item_id;
    INSERT INTO public.content_versions(owner_id,item_id,version_no,input_manifest_id,provenance_status,
               source_url,provider,provider_version,content_type,mime_type,content_hash,fingerprint_algorithm,captured_at,
               capture_metadata)
    VALUES(owner_uuid,p_item_id,version_number,manifest_uuid,'verified',source_row.source_url,
           source_row.metadata->>'provider',source_row.metadata->>'provider_version',source_row.content_type,
           p_mime_type,p_content_hash,p_hash_algorithm,now(),
           jsonb_build_object('capture','server_received_upload','immutable_object',true))
    RETURNING id INTO version_uuid;
    RETURN version_uuid;
END;
$$;
REVOKE ALL ON FUNCTION record_verified_uploaded_input(UUID,TEXT,TEXT,TEXT,TEXT,BIGINT,TEXT,TEXT,TEXT,TEXT,JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION record_verified_uploaded_input(UUID,TEXT,TEXT,TEXT,TEXT,BIGINT,TEXT,TEXT,TEXT,TEXT,JSONB) TO contexo_api;

CREATE OR REPLACE FUNCTION record_uploaded_asset_content_version() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE next_version INTEGER;
DECLARE new_version UUID;
DECLARE source_record RECORD;
BEGIN
    IF NEW.item_id IS NULL OR NEW.content_version_id IS NOT NULL THEN RETURN NEW; END IF;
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

-- When a saved item gets a new version, only identities already bound to that
-- item are carried forward. A shared identity may have bindings for other
-- saved items and must not cause work to be enqueued for them.
CREATE OR REPLACE FUNCTION bind_new_content_version_for_extraction() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public
AS $$
DECLARE binding RECORD;
DECLARE target_extraction_id UUID;
DECLARE can_reuse BOOLEAN;
DECLARE selected_result UUID;
DECLARE user_subject TEXT;
DECLARE new_fingerprint_algorithm TEXT;
DECLARE new_input_fingerprint TEXT;
DECLARE new_provenance TEXT;
BEGIN
    FOR binding IN
        SELECT DISTINCT e.id AS extraction_id,e.extraction_type,e.recipe_key,e.recipe_manifest,
               e.source_key,e.source_url,e.reuse_eligible,e.fingerprint_algorithm,e.input_fingerprint,
               e.current_result_id
        FROM public.item_extractions e
        JOIN public.item_extraction_items old_binding
          ON old_binding.owner_id=e.owner_id AND old_binding.extraction_id=e.id
        WHERE e.owner_id=NEW.owner_id AND old_binding.item_id=NEW.item_id
    LOOP
        target_extraction_id := binding.extraction_id;
        can_reuse := false;
        selected_result := NULL;
        IF binding.reuse_eligible THEN
            SELECT EXISTS (
                SELECT 1 FROM public.input_manifests m
                WHERE m.owner_id=NEW.owner_id AND m.id=NEW.input_manifest_id
                  AND NEW.provenance_status='verified' AND m.finalized_at IS NOT NULL
                  AND m.fingerprint_algorithm=binding.fingerprint_algorithm
                  AND m.input_fingerprint=binding.input_fingerprint
            ) INTO can_reuse;
            IF NOT can_reuse THEN
                SELECT u.auth_subject INTO STRICT user_subject FROM public.app_users u WHERE u.id=NEW.owner_id;
                SELECT m.fingerprint_algorithm,m.input_fingerprint
                INTO new_fingerprint_algorithm,new_input_fingerprint
                FROM public.input_manifests m
                WHERE m.owner_id=NEW.owner_id AND m.id=NEW.input_manifest_id
                  AND NEW.provenance_status='verified' AND m.finalized_at IS NOT NULL;
                new_provenance := CASE WHEN new_fingerprint_algorithm IS NOT NULL THEN 'verified' ELSE NEW.provenance_status END;
                INSERT INTO public.item_extractions
                    (user_id,source_item_id,source_key,source_url,extraction_type,recipe_key,recipe_manifest,
                     fingerprint_algorithm,input_fingerprint,provenance_status,reuse_eligible)
                VALUES(user_subject,NEW.item_id,'version:'||NEW.item_id::text||':'||NEW.id::text,
                       NEW.source_url,binding.extraction_type,binding.recipe_key,binding.recipe_manifest,
                       new_fingerprint_algorithm,new_input_fingerprint,new_provenance,false)
                ON CONFLICT DO NOTHING;
                SELECT e.id INTO target_extraction_id FROM public.item_extractions e
                WHERE e.owner_id=NEW.owner_id AND e.source_item_id=NEW.item_id
                  AND e.source_key='version:'||NEW.item_id::text||':'||NEW.id::text
                  AND e.extraction_type=binding.extraction_type AND e.recipe_key=binding.recipe_key;
            ELSE
                selected_result := binding.current_result_id;
            END IF;
        ELSE
            SELECT u.auth_subject INTO STRICT user_subject FROM public.app_users u WHERE u.id=NEW.owner_id;
            SELECT m.fingerprint_algorithm,m.input_fingerprint
            INTO new_fingerprint_algorithm,new_input_fingerprint
            FROM public.input_manifests m
            WHERE m.owner_id=NEW.owner_id AND m.id=NEW.input_manifest_id
              AND NEW.provenance_status='verified' AND m.finalized_at IS NOT NULL;
            new_provenance := CASE WHEN new_fingerprint_algorithm IS NOT NULL THEN 'verified' ELSE NEW.provenance_status END;
            INSERT INTO public.item_extractions
                (user_id,source_item_id,source_key,source_url,extraction_type,recipe_key,recipe_manifest,
                 fingerprint_algorithm,input_fingerprint,provenance_status,reuse_eligible)
            VALUES(user_subject,NEW.item_id,'version:'||NEW.item_id::text||':'||NEW.id::text,
                   NEW.source_url,binding.extraction_type,binding.recipe_key,binding.recipe_manifest,
                   new_fingerprint_algorithm,new_input_fingerprint,new_provenance,false)
            ON CONFLICT DO NOTHING;
            SELECT e.id INTO target_extraction_id FROM public.item_extractions e
            WHERE e.owner_id=NEW.owner_id AND e.source_item_id=NEW.item_id
              AND e.source_key='version:'||NEW.item_id::text||':'||NEW.id::text
              AND e.extraction_type=binding.extraction_type AND e.recipe_key=binding.recipe_key;
        END IF;
        INSERT INTO public.item_extraction_items(owner_id,extraction_id,item_id,content_version_id)
        VALUES(NEW.owner_id,target_extraction_id,NEW.item_id,NEW.id)
        ON CONFLICT DO NOTHING;
        IF can_reuse AND selected_result IS NOT NULL THEN
            INSERT INTO public.item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,
                desired_binding_id,successful_extraction_id,successful_binding_id,successful_result_id)
            SELECT NEW.owner_id,NEW.item_id,binding.extraction_type,binding.extraction_type,x.id,
                   target_extraction_id,x.id,selected_result
            FROM public.item_extraction_items x
            WHERE x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
              AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
            ON CONFLICT(owner_id,item_id,extraction_type,recipe_family) DO UPDATE
            SET desired_binding_id=EXCLUDED.desired_binding_id,
                successful_extraction_id=EXCLUDED.successful_extraction_id,
                successful_binding_id=EXCLUDED.successful_binding_id,
                successful_result_id=EXCLUDED.successful_result_id,updated_at=now();
        END IF;
        IF NOT can_reuse OR selected_result IS NULL THEN
            UPDATE public.item_extractions SET status='pending',last_error=NULL,stage='queued',updated_at=now()
            WHERE id=target_extraction_id;
        END IF;
        INSERT INTO public.item_extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id)
        SELECT target_extraction_id,x.id,x.item_id,x.content_version_id
        FROM public.item_extraction_items x
        WHERE (NOT can_reuse OR selected_result IS NULL)
          AND x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
          AND NOT EXISTS(SELECT 1 FROM public.item_extraction_jobs j
                         WHERE j.owner_id=NEW.owner_id AND j.input_binding_id=x.id
                           AND j.status IN ('pending','running'));
        INSERT INTO public.item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,desired_binding_id)
        SELECT NEW.owner_id,NEW.item_id,binding.extraction_type,binding.extraction_type,x.id
        FROM public.item_extraction_items x
        WHERE NOT (can_reuse AND selected_result IS NOT NULL)
          AND x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
        ON CONFLICT(owner_id,item_id,extraction_type,recipe_family)
        DO UPDATE SET desired_binding_id=EXCLUDED.desired_binding_id,updated_at=now();
        UPDATE public.space_item_extractions SET extraction_id=target_extraction_id,
               status=CASE WHEN can_reuse AND selected_result IS NOT NULL THEN 'completed' ELSE 'pending' END,
               stage=CASE WHEN can_reuse AND selected_result IS NOT NULL THEN 'completed' ELSE 'queued' END,
               data=NULL,extracted_text=NULL,updated_at=now()
        WHERE owner_id=NEW.owner_id AND item_id=NEW.item_id AND extraction_id=binding.extraction_id
          AND selection_mode='follow_latest';
    END LOOP;
    RETURN NEW;
END;
$$;

CREATE UNIQUE INDEX extraction_results_one_per_job_uq
    ON extraction_results(owner_id,job_id) WHERE job_id IS NOT NULL;

INSERT INTO schema_migrations(version) VALUES ('035_verified_result_reuse') ON CONFLICT(version) DO NOTHING;
COMMIT;
