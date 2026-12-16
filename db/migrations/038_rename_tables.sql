BEGIN;

-- Rename existing relations without changing their columns or data.
ALTER TABLE public.folders RENAME TO collection_folders;
ALTER TABLE public.folder_items RENAME TO collection_folder_items;
ALTER TABLE public.space_folders RENAME TO space_imported_folders;
ALTER TABLE public.space_items RENAME TO space_saved_items;
ALTER TABLE public.imported_folders RENAME TO provider_imported_folders;
ALTER TABLE public.item_extractions RENAME TO extraction_identities;
ALTER TABLE public.item_extraction_items RENAME TO extraction_input_bindings;
ALTER TABLE public.item_extraction_jobs RENAME TO extraction_jobs;
ALTER TABLE public.space_item_extractions RENAME TO space_item_extraction_states;

-- Replace name-sensitive trigger and provenance functions.
CREATE OR REPLACE FUNCTION public.bind_extraction_item_to_latest_version()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF NEW.content_version_id IS NULL THEN
        SELECT e.owner_id,v.id INTO NEW.owner_id,NEW.content_version_id
        FROM public.extraction_identities e
        JOIN public.content_versions v ON v.owner_id=e.owner_id AND v.item_id=NEW.item_id
        WHERE e.id=NEW.extraction_id
        ORDER BY v.version_no DESC LIMIT 1;
        IF NEW.content_version_id IS NULL THEN
            RAISE EXCEPTION 'no content version exists for extraction input';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;


CREATE OR REPLACE FUNCTION public.bind_extraction_job_to_latest_input()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF NEW.input_binding_id IS NULL OR NEW.item_id IS NULL OR NEW.content_version_id IS NULL THEN
        SELECT x.owner_id,x.id,x.item_id,x.content_version_id
        INTO NEW.owner_id,NEW.input_binding_id,NEW.item_id,NEW.content_version_id
        FROM public.extraction_input_bindings x
        JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
        WHERE x.extraction_id=NEW.extraction_id
        ORDER BY v.version_no DESC LIMIT 1;
        IF NEW.input_binding_id IS NULL THEN
            RAISE EXCEPTION 'no item-version binding exists for extraction job';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$;


CREATE OR REPLACE FUNCTION public.bind_new_content_version_for_extraction()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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
        FROM public.extraction_identities e
        JOIN public.extraction_input_bindings old_binding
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
                INSERT INTO public.extraction_identities
                    (user_id,source_item_id,source_key,source_url,extraction_type,recipe_key,recipe_manifest,
                     fingerprint_algorithm,input_fingerprint,provenance_status,reuse_eligible)
                VALUES(user_subject,NEW.item_id,'version:'||NEW.item_id::text||':'||NEW.id::text,
                       NEW.source_url,binding.extraction_type,binding.recipe_key,binding.recipe_manifest,
                       new_fingerprint_algorithm,new_input_fingerprint,new_provenance,false)
                ON CONFLICT DO NOTHING;
                SELECT e.id INTO target_extraction_id FROM public.extraction_identities e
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
            INSERT INTO public.extraction_identities
                (user_id,source_item_id,source_key,source_url,extraction_type,recipe_key,recipe_manifest,
                 fingerprint_algorithm,input_fingerprint,provenance_status,reuse_eligible)
            VALUES(user_subject,NEW.item_id,'version:'||NEW.item_id::text||':'||NEW.id::text,
                   NEW.source_url,binding.extraction_type,binding.recipe_key,binding.recipe_manifest,
                   new_fingerprint_algorithm,new_input_fingerprint,new_provenance,false)
            ON CONFLICT DO NOTHING;
            SELECT e.id INTO target_extraction_id FROM public.extraction_identities e
            WHERE e.owner_id=NEW.owner_id AND e.source_item_id=NEW.item_id
              AND e.source_key='version:'||NEW.item_id::text||':'||NEW.id::text
              AND e.extraction_type=binding.extraction_type AND e.recipe_key=binding.recipe_key;
        END IF;
        INSERT INTO public.extraction_input_bindings(owner_id,extraction_id,item_id,content_version_id)
        VALUES(NEW.owner_id,target_extraction_id,NEW.item_id,NEW.id)
        ON CONFLICT DO NOTHING;
        IF can_reuse AND selected_result IS NOT NULL THEN
            INSERT INTO public.item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,
                desired_binding_id,successful_extraction_id,successful_binding_id,successful_result_id)
            SELECT NEW.owner_id,NEW.item_id,binding.extraction_type,binding.extraction_type,x.id,
                   target_extraction_id,x.id,selected_result
            FROM public.extraction_input_bindings x
            WHERE x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
              AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
            ON CONFLICT(owner_id,item_id,extraction_type,recipe_family) DO UPDATE
            SET desired_binding_id=EXCLUDED.desired_binding_id,
                successful_extraction_id=EXCLUDED.successful_extraction_id,
                successful_binding_id=EXCLUDED.successful_binding_id,
                successful_result_id=EXCLUDED.successful_result_id,updated_at=now();
        END IF;
        IF NOT can_reuse OR selected_result IS NULL THEN
            UPDATE public.extraction_identities SET status='pending',last_error=NULL,stage='queued',updated_at=now()
            WHERE id=target_extraction_id;
        END IF;
        INSERT INTO public.extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id)
        SELECT target_extraction_id,x.id,x.item_id,x.content_version_id
        FROM public.extraction_input_bindings x
        WHERE (NOT can_reuse OR selected_result IS NULL)
          AND x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
          AND NOT EXISTS(SELECT 1 FROM public.extraction_jobs j
                         WHERE j.owner_id=NEW.owner_id AND j.input_binding_id=x.id
                           AND j.status IN ('pending','running'));
        INSERT INTO public.item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,desired_binding_id)
        SELECT NEW.owner_id,NEW.item_id,binding.extraction_type,binding.extraction_type,x.id
        FROM public.extraction_input_bindings x
        WHERE NOT (can_reuse AND selected_result IS NOT NULL)
          AND x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
        ON CONFLICT(owner_id,item_id,extraction_type,recipe_family)
        DO UPDATE SET desired_binding_id=EXCLUDED.desired_binding_id,updated_at=now();
        UPDATE public.space_item_extraction_states SET extraction_id=target_extraction_id,
               status=CASE WHEN can_reuse AND selected_result IS NOT NULL THEN 'completed' ELSE 'pending' END,
               stage=CASE WHEN can_reuse AND selected_result IS NOT NULL THEN 'completed' ELSE 'queued' END,
               data=NULL,extracted_text=NULL,updated_at=now()
        WHERE owner_id=NEW.owner_id AND item_id=NEW.item_id AND extraction_id=binding.extraction_id
          AND selection_mode='follow_latest';
    END LOOP;
    RETURN NEW;
END;
$function$;


CREATE OR REPLACE FUNCTION public.set_owner_id_from_parent()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    resolved_owner UUID;
BEGIN
    CASE TG_TABLE_NAME
      WHEN 'collection_folder_items' THEN SELECT owner_id INTO resolved_owner FROM public.collection_folders WHERE id = NEW.folder_id;
      WHEN 'space_saved_items' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'space_imported_folders' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'imported_folder_items' THEN SELECT owner_id INTO resolved_owner FROM public.provider_imported_folders WHERE id = NEW.folder_id;
      WHEN 'extraction_input_bindings' THEN SELECT owner_id INTO resolved_owner FROM public.extraction_identities WHERE id = NEW.extraction_id;
      WHEN 'extraction_jobs' THEN SELECT owner_id INTO resolved_owner FROM public.extraction_identities WHERE id = NEW.extraction_id;
      WHEN 'connected_account_secrets' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'sync_selections' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'sync_states' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'provider_sync_roots' THEN SELECT owner_id INTO resolved_owner FROM public.connected_accounts WHERE id = NEW.connected_account_id;
      WHEN 'provider_sync_jobs' THEN SELECT owner_id INTO resolved_owner FROM public.provider_sync_roots WHERE id = NEW.root_id;
      WHEN 'provider_synced_items' THEN SELECT owner_id INTO resolved_owner FROM public.provider_sync_roots WHERE id = NEW.root_id;
      WHEN 'space_item_extraction_states' THEN SELECT owner_id INTO resolved_owner FROM public.spaces WHERE id = NEW.space_id;
      WHEN 'document_extraction_results' THEN SELECT owner_id INTO resolved_owner FROM public.extraction_identities WHERE id = NEW.extraction_id;
      WHEN 'anyapi_requests' THEN
        IF NEW.extraction_id IS NOT NULL THEN
          SELECT owner_id INTO resolved_owner FROM public.extraction_identities WHERE id = NEW.extraction_id;
        END IF;
      ELSE RAISE EXCEPTION 'no owner derivation for table %', TG_TABLE_NAME USING ERRCODE = '22023';
    END CASE;
    IF resolved_owner IS NULL AND TG_TABLE_NAME <> 'anyapi_requests' THEN
        RAISE EXCEPTION 'owner parent is missing for table %', TG_TABLE_NAME USING ERRCODE = '23503';
    END IF;
    NEW := jsonb_populate_record(NEW, jsonb_build_object('owner_id', resolved_owner));
    RETURN NEW;
END;
$function$;


CREATE OR REPLACE FUNCTION public.validate_extraction_head_result()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE target RECORD;
DECLARE source RECORD;
DECLARE identity_row RECORD;
BEGIN
    IF NEW.desired_binding_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.extraction_input_bindings x
        WHERE x.owner_id=NEW.owner_id AND x.id=NEW.desired_binding_id AND x.item_id=NEW.item_id
    ) THEN
        RAISE EXCEPTION 'desired extraction binding belongs to another item';
    END IF;
    IF NEW.successful_result_id IS NULL THEN RETURN NEW; END IF;

    SELECT x.id,x.item_id,x.extraction_id,x.content_version_id,v.provenance_status,
           m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO target
    FROM public.extraction_input_bindings x
    JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE x.owner_id=NEW.owner_id AND x.id=NEW.successful_binding_id
      AND x.extraction_id=NEW.successful_extraction_id AND x.item_id=NEW.item_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'successful extraction binding belongs to another item'; END IF;

    SELECT r.id,r.input_binding_id,r.provenance_status,x.item_id,x.content_version_id,
           v.provenance_status AS source_provenance,m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO source
    FROM public.extraction_results r
    JOIN public.extraction_input_bindings x ON x.owner_id=r.owner_id AND x.id=r.input_binding_id
    JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
    LEFT JOIN public.input_manifests m ON m.owner_id=v.owner_id AND m.id=v.input_manifest_id
    WHERE r.owner_id=NEW.owner_id AND r.extraction_id=NEW.successful_extraction_id AND r.id=NEW.successful_result_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'successful result does not belong to the selected extraction identity'; END IF;

    IF source.input_binding_id=target.id AND source.item_id=NEW.item_id THEN RETURN NEW; END IF;

    SELECT e.reuse_eligible,e.provenance_status,e.fingerprint_algorithm,e.input_fingerprint
    INTO identity_row FROM public.extraction_identities e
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
$function$;


CREATE OR REPLACE FUNCTION public.validate_extraction_item_binding()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE identity_row RECORD;
DECLARE version_row RECORD;
BEGIN
    SELECT reuse_eligible,provenance_status,fingerprint_algorithm,input_fingerprint
    INTO identity_row FROM public.extraction_identities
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
$function$;


CREATE OR REPLACE FUNCTION public.validate_extraction_result_reuse()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE identity_row RECORD;
DECLARE target_binding RECORD;
DECLARE source_binding RECORD;
BEGIN
    SELECT e.reuse_eligible,e.provenance_status,e.fingerprint_algorithm,e.input_fingerprint
    INTO identity_row
    FROM public.extraction_identities e
    WHERE e.owner_id=NEW.owner_id AND e.id=NEW.extraction_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'extraction identity does not exist'; END IF;

    SELECT x.id,x.item_id,x.content_version_id,v.provenance_status,m.fingerprint_algorithm,m.input_fingerprint,m.finalized_at
    INTO target_binding
    FROM public.extraction_input_bindings x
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
$function$;

INSERT INTO schema_migrations(version) VALUES ('038_rename_tables')
ON CONFLICT(version) DO NOTHING;
COMMIT;

