BEGIN;

-- Rollback of 080_item_deletion. Revert the application code first.
-- Possible only while every anchor still has its item: once a shared extraction has outlived the item that
-- produced it, the old foreign keys cannot hold. Restore from a restore point in that case.
-- The contexo_item_purge_owner role is left in place (roles are shared by every database on the server).

LOCK TABLE public.saved_items IN SHARE ROW EXCLUSIVE MODE;
DO $$ BEGIN
  IF EXISTS (SELECT FROM public.item_anchors a WHERE NOT EXISTS (SELECT FROM public.saved_items i WHERE i.id=a.item_id)) THEN
    RAISE EXCEPTION 'Deleted items are still referenced by shared extractions; 080 cannot be rolled back';
  END IF;
END $$;

DROP FUNCTION public.purge_saved_items(uuid[]);
DROP TRIGGER aa_guard_item_delete ON public.saved_items;
DROP TRIGGER zz_reap_item_anchor ON public.saved_items;
DROP TRIGGER zz_item_anchor ON public.saved_items;
DROP FUNCTION public.guard_item_delete();
DROP FUNCTION public.reap_item_anchor();
DROP FUNCTION public.create_item_anchor();
DROP TRIGGER keep_purged_provider_cost ON public.provider_execution_evidence;
DROP FUNCTION public.keep_purged_provider_cost();
DROP TRIGGER keep_cancelled_assignment ON public.extraction_jobs;
DROP TRIGGER keep_deleted_assignment ON public.extraction_jobs;

ALTER TABLE content_versions DROP CONSTRAINT content_versions_owner_id_item_id_fkey;
ALTER TABLE content_versions ADD CONSTRAINT content_versions_owner_id_item_id_fkey FOREIGN KEY (owner_id, item_id) REFERENCES saved_items(owner_id, id) ON DELETE CASCADE;
ALTER TABLE extraction_identities DROP CONSTRAINT item_extractions_owner_source_item_fk;
ALTER TABLE extraction_identities ADD CONSTRAINT item_extractions_owner_source_item_fk FOREIGN KEY (owner_id, source_item_id) REFERENCES saved_items(owner_id, id) ON DELETE CASCADE;
ALTER TABLE extraction_input_bindings DROP CONSTRAINT extraction_items_owner_item_fk;
ALTER TABLE extraction_input_bindings ADD CONSTRAINT extraction_items_owner_item_fk FOREIGN KEY (owner_id, item_id) REFERENCES saved_items(owner_id, id) ON DELETE CASCADE;
ALTER TABLE extraction_input_bindings DROP CONSTRAINT item_extraction_items_item_id_fkey;
ALTER TABLE extraction_input_bindings ADD CONSTRAINT item_extraction_items_item_id_fkey FOREIGN KEY (item_id) REFERENCES saved_items(id) ON DELETE CASCADE;

CREATE OR REPLACE FUNCTION public.reject_immutable_provenance_mutation()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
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

SET LOCAL ROLE contexo_lease_owner;
CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text, p_evidence jsonb)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid; evidence_id uuid;
  source_url text; started_at timestamptz; extracted_at timestamptz; partial_result boolean;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>2000000
     OR octet_length(p_text)>2000000 THEN
    RAISE EXCEPTION 'Invalid extraction result' USING ERRCODE='22023';
  END IF;
  partial_result:=coalesce(p_result#>>'{extraction,status}'='partially_completed',false);
  UPDATE public.extraction_job_attempts a SET status=CASE WHEN partial_result THEN 'partial' ELSE 'completed' END,
    lease_token=NULL,lease_expires_at=NULL,finished_at=clock_timestamp(),
    error_code=CASE WHEN partial_result THEN 'partial_source_result' END
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running'
    RETURNING a.id,a.started_at,a.finished_at INTO STRICT attempt,started_at,extracted_at;
  IF p_evidence IS NOT NULL THEN
    IF jsonb_typeof(p_evidence) IS DISTINCT FROM 'object' OR octet_length(p_evidence::text)>65536 THEN
      RAISE EXCEPTION 'Invalid provider evidence' USING ERRCODE='22023';
    END IF;
    SELECT coalesce(v.source_url,e.source_url) INTO STRICT source_url
      FROM public.content_versions v
      JOIN public.extraction_identities e ON (e.owner_id,e.id)=(v.owner_id,job.extraction_id)
      WHERE (v.owner_id,v.item_id,v.id)=(job.owner_id,job.item_id,job.content_version_id);
    INSERT INTO public.provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,provider,
      request_record,response_record,request_at,response_at)
      VALUES(job.owner_id,job.extraction_id,job.id,attempt,'AnyAPI',jsonb_build_object('source_url',source_url),
        p_evidence || jsonb_build_object('output_sha256',encode(sha256(convert_to(p_result::text,'UTF8')),'hex'),
          'output_hash_format','postgres-jsonb-text-utf8-v1'),started_at,extracted_at)
      RETURNING id INTO evidence_id;
  END IF;
  INSERT INTO public.extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
    job_id,attempt_id,provenance_status,provider_evidence_id,outcome,data,extracted_text)
    VALUES(job.owner_id,job.extraction_id,job.input_binding_id,job.item_id,job.content_version_id,
      job.id,attempt,CASE WHEN evidence_id IS NULL THEN 'legacy_unverified' ELSE 'provider_unverified' END,
      evidence_id,CASE WHEN partial_result THEN 'partial' ELSE 'completed' END,p_result,p_text) RETURNING id INTO result_id;
  UPDATE public.item_extraction_heads h SET successful_extraction_id=job.extraction_id,
    successful_binding_id=job.input_binding_id,successful_result_id=result_id,updated_at=clock_timestamp()
    WHERE (h.owner_id,h.item_id,h.desired_binding_id)=(job.owner_id,job.item_id,job.input_binding_id);
  UPDATE public.extraction_identities e SET current_result_id=result_id,refreshed_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE h.successful_result_id=result_id)
      AND NOT EXISTS (SELECT FROM public.extraction_results r WHERE r.id=e.current_result_id
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id));
  PERFORM extraction_lease.set_status(job,CASE WHEN partial_result THEN 'partially_completed' ELSE 'completed' END,
    'completed',CASE WHEN partial_result THEN 'partial_source_result' END);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text DEFAULT NULL::text)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid;
BEGIN
  job := extraction_lease.lock_assignment(p_job,p_generation,p_capability);
  IF jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>2000000
     OR octet_length(p_text)>2000000 THEN
    RAISE EXCEPTION 'Invalid extraction result' USING ERRCODE='22023';
  END IF;
  UPDATE public.extraction_job_attempts a SET status='completed',lease_token=NULL,lease_expires_at=NULL,finished_at=clock_timestamp()
    WHERE a.job_id=job.id AND a.attempt_no=job.attempts AND a.status='running' RETURNING a.id INTO STRICT attempt;
  INSERT INTO public.extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
    job_id,attempt_id,provenance_status,outcome,data,extracted_text)
    VALUES(job.owner_id,job.extraction_id,job.input_binding_id,job.item_id,job.content_version_id,
      job.id,attempt,'legacy_unverified','completed',p_result,p_text) RETURNING id INTO result_id;
  UPDATE public.item_extraction_heads h SET successful_extraction_id=job.extraction_id,
    successful_binding_id=job.input_binding_id,successful_result_id=result_id,updated_at=clock_timestamp()
    WHERE (h.owner_id,h.item_id,h.desired_binding_id)=(job.owner_id,job.item_id,job.input_binding_id);
  UPDATE public.extraction_identities e SET current_result_id=result_id,refreshed_at=clock_timestamp()
    WHERE (e.owner_id,e.id)=(job.owner_id,job.extraction_id)
      AND EXISTS (SELECT FROM public.item_extraction_heads h WHERE h.successful_result_id=result_id)
      AND NOT EXISTS (SELECT FROM public.extraction_results r WHERE r.id=e.current_result_id
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id));
  PERFORM extraction_lease.set_status(job,'completed','completed',NULL);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

CREATE OR REPLACE FUNCTION extraction_lease.requeue_hierarchical_derivation(p_result uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
BEGIN
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,r.item_id
  FROM public.extraction_results r WHERE r.id=p_result AND r.owner_id=public.app_current_owner_id()
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(r.owner_id,r.item_id))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',stage='chunking',chunk_set_id=NULL,
    attempts=0,last_error=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE content_derivation_jobs.status IN ('completed','skipped','cancelled','dead');
  RETURN FOUND;
END
$function$;

DROP TABLE extraction_lease.purged_assignments;
DROP FUNCTION extraction_lease.record_lost_calls(uuid,bigint,bytea,jsonb);
DROP FUNCTION extraction_lease.keep_lost_assignment();
RESET ROLE;

DROP POLICY item_purge_cost ON public.anyapi_requests;
DROP POLICY purged_assignment_cost ON public.anyapi_requests;
REVOKE INSERT ON public.anyapi_requests FROM contexo_lease_owner;
DROP POLICY item_purge ON public.saved_items;
DROP POLICY item_purge ON public.item_anchors;
DROP POLICY item_purge ON public.space_saved_items;
DROP POLICY item_purge ON public.space_item_extraction_states;
DROP POLICY item_purge ON public.space_item_enrichments;
DROP POLICY item_purge ON public.item_extraction_heads;
DROP POLICY item_purge ON public.content_versions;
DROP POLICY item_purge ON public.input_manifests;
DROP POLICY item_purge ON public.input_objects;
DROP POLICY item_purge ON public.extraction_identities;
DROP POLICY item_purge ON public.extraction_input_bindings;
DROP POLICY item_purge ON public.extraction_jobs;
DROP POLICY item_purge ON public.extraction_job_attempts;
DROP POLICY item_purge ON public.provider_execution_evidence;
DROP POLICY item_purge ON public.extraction_results;
DROP POLICY item_purge ON public.content_derivation_jobs;
DROP POLICY item_purge ON public.content_chunk_sets;
DROP POLICY item_purge ON public.content_chunks;
DROP POLICY item_purge ON public.chunk_embeddings;
DROP POLICY item_purge ON public.brain_concept_jobs;
DROP POLICY item_purge ON public.brain_result_concepts;
DROP POLICY item_purge ON public.brain_concepts;
DROP POLICY item_purge ON public.brain_identity_decisions;
REVOKE ALL ON public.anyapi_requests,
  public.saved_items,
  public.space_saved_items,
  public.space_item_extraction_states,
  public.space_item_enrichments,
  public.item_extraction_heads,
  public.content_versions,
  public.input_manifests,
  public.input_objects,
  public.extraction_identities,
  public.extraction_input_bindings,
  public.extraction_jobs,
  public.extraction_job_attempts,
  public.provider_execution_evidence,
  public.extraction_results,
  public.content_derivation_jobs,
  public.content_chunk_sets,
  public.content_chunks,
  public.chunk_embeddings,
  public.brain_concept_jobs,
  public.brain_result_concepts,
  public.brain_concepts,
  public.brain_identity_decisions
  FROM contexo_item_purge_owner;
REVOKE EXECUTE ON FUNCTION public.app_current_owner_id() FROM contexo_item_purge_owner;
REVOKE USAGE ON SCHEMA public FROM contexo_item_purge_owner;
DROP TABLE public.item_anchors;

DELETE FROM public.schema_migrations WHERE version='080_item_deletion';
DO $$ BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='080_item_deletion';
  END IF;
END $$;
COMMIT;
