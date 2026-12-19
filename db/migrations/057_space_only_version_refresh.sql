BEGIN;

-- Preserve Space-only ingestion and the existing worker mode when a capture is revised.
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
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.item_id::text,0));
    IF NOT EXISTS (SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(NEW.owner_id,NEW.item_id)) THEN
        RETURN NEW;
    END IF;
    FOR binding IN
        SELECT DISTINCT e.id AS extraction_id,e.extraction_type,e.recipe_key,e.recipe_manifest,
               e.source_key,e.source_url,e.reuse_eligible,e.fingerprint_algorithm,e.input_fingerprint,
               e.current_result_id
        FROM public.extraction_identities e
        JOIN public.extraction_input_bindings old_binding
          ON old_binding.owner_id=e.owner_id AND old_binding.extraction_id=e.id
        WHERE e.owner_id=NEW.owner_id AND old_binding.item_id=NEW.item_id
          AND EXISTS (SELECT FROM public.space_item_extraction_states s
            WHERE (s.owner_id,s.item_id,s.extraction_id)=(NEW.owner_id,NEW.item_id,e.id)
              AND s.selection_mode='follow_latest')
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
        INSERT INTO public.extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,processing_mode)
        SELECT target_extraction_id,x.id,x.item_id,x.content_version_id,
               coalesce((SELECT j.processing_mode FROM public.extraction_jobs j
                          WHERE j.owner_id=NEW.owner_id AND j.extraction_id=binding.extraction_id
                          ORDER BY j.created_at DESC,j.id DESC LIMIT 1),'legacy')
        FROM public.extraction_input_bindings x
        WHERE (NOT can_reuse OR selected_result IS NULL)
          AND x.owner_id=NEW.owner_id AND x.extraction_id=target_extraction_id
          AND x.item_id=NEW.item_id AND x.content_version_id=NEW.id
          AND NOT EXISTS(SELECT 1 FROM public.extraction_jobs j
                         WHERE j.owner_id=NEW.owner_id AND j.extraction_id=target_extraction_id
                           AND j.status IN ('pending','running'))
        ON CONFLICT DO NOTHING;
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
REVOKE EXECUTE ON FUNCTION public.bind_new_content_version_for_extraction() FROM PUBLIC;
INSERT INTO public.schema_migrations(version) VALUES ('057_space_only_version_refresh');
COMMIT;

