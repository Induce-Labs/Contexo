BEGIN;

-- Deleting a saved item that had been extracted failed: provenance rows reference it and are immutable.
-- An anchor (ids only, no content) now outlives the item while a surviving item still needs that provenance,
-- and public.purge_saved_items removes everything that nothing else refers to.
-- Apply before deploying the matching code. Rollback: db/rollbacks/080_item_deletion.sql
-- (only while no shared extraction has outlived the item that produced it).

DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='contexo_item_purge_owner') THEN
    CREATE ROLE contexo_item_purge_owner NOLOGIN NOINHERIT NOBYPASSRLS;
  END IF;
END $$;
-- Lets the migrating role hand the purge function to this role, and lets the rollback drop it.
GRANT contexo_item_purge_owner TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;

-- 1. Anchors.
CREATE TABLE public.item_anchors(
  owner_id uuid NOT NULL,
  item_id uuid NOT NULL,
  -- Set once the item is gone but provenance is still needed. It holds no content.
  item_deleted boolean NOT NULL DEFAULT false,
  PRIMARY KEY(owner_id,item_id),
  UNIQUE(item_id)
);
ALTER TABLE public.item_anchors ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.item_anchors FROM PUBLIC;

CREATE FUNCTION public.create_item_anchor() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
  INSERT INTO item_anchors(owner_id,item_id) VALUES(NEW.owner_id,NEW.id)
    ON CONFLICT(owner_id,item_id) DO UPDATE SET item_deleted=false;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.create_item_anchor() FROM PUBLIC;
-- Named to run after the trigger that sets owner_id.
CREATE TRIGGER zz_item_anchor BEFORE INSERT ON public.saved_items
  FOR EACH ROW EXECUTE FUNCTION public.create_item_anchor();
LOCK TABLE public.saved_items IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO public.item_anchors(owner_id,item_id) SELECT owner_id,id FROM public.saved_items ON CONFLICT DO NOTHING;

-- 2. Provenance refers to the anchor instead of the item.
DO $$
DECLARE c record; cols text;
BEGIN
  FOR c IN SELECT conrelid::regclass::text AS tab, conname, pg_get_constraintdef(oid) AS def FROM pg_constraint
    WHERE contype='f' AND confrelid='public.saved_items'::regclass
      AND conrelid IN ('public.content_versions'::regclass,'public.extraction_input_bindings'::regclass,
                       'public.extraction_identities'::regclass)
  LOOP
    cols := substring(c.def from 'FOREIGN KEY \(([^)]*)\)');
    EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', c.tab, c.conname);
    EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I FOREIGN KEY (%s) REFERENCES public.item_anchors(%s) NOT VALID',
                   c.tab, c.conname, cols, CASE WHEN cols LIKE '%,%' THEN 'owner_id,item_id' ELSE 'item_id' END);
    EXECUTE format('ALTER TABLE %s VALIDATE CONSTRAINT %I', c.tab, c.conname);
  END LOOP;
END $$;

-- 3. Append-only rows may also be deleted by the purge role. There is no session flag a caller could set.
CREATE OR REPLACE FUNCTION public.reject_immutable_provenance_mutation() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,public AS $$
BEGIN
  IF TG_OP='DELETE' AND current_user='contexo_item_purge_owner' THEN RETURN OLD; END IF;
  IF TG_OP='DELETE' AND TG_TABLE_NAME='content_versions' THEN
    IF NOT EXISTS (SELECT 1 FROM public.saved_items i WHERE i.owner_id=OLD.owner_id AND i.id=OLD.item_id) THEN
      RETURN OLD;
    END IF;
  END IF;
  IF TG_OP='UPDATE' AND TG_TABLE_NAME='input_manifests' THEN
    IF OLD.finalized_at IS NULL AND NEW.finalized_at IS NOT NULL
       AND NEW.id=OLD.id AND NEW.owner_id=OLD.owner_id
       AND NEW.manifest_format=OLD.manifest_format AND NEW.canonical_manifest=OLD.canonical_manifest
       AND NEW.fingerprint_algorithm=OLD.fingerprint_algorithm AND NEW.input_fingerprint=OLD.input_fingerprint
       AND NEW.created_at=OLD.created_at THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION 'table %.% is immutable; use its controlled creation operation',TG_TABLE_SCHEMA,TG_TABLE_NAME;
END $$;

-- 4. A plain DELETE (code from before this migration, or an operator) is still refused when extraction
--    records exist. Otherwise it leaves no anchor behind.
CREATE FUNCTION public.guard_item_delete() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,public AS $$
BEGIN
  IF current_user<>'contexo_item_purge_owner' AND (
       EXISTS (SELECT FROM extraction_input_bindings WHERE owner_id=OLD.owner_id AND item_id=OLD.id)
       OR EXISTS (SELECT FROM extraction_identities WHERE owner_id=OLD.owner_id AND source_item_id=OLD.id)) THEN
    RAISE EXCEPTION 'item has extraction records; delete it through purge_saved_items' USING ERRCODE='23001';
  END IF;
  RETURN OLD;
END $$;
CREATE TRIGGER aa_guard_item_delete BEFORE DELETE ON public.saved_items
  FOR EACH ROW EXECUTE FUNCTION public.guard_item_delete();

CREATE FUNCTION public.reap_item_anchor() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
  IF NOT EXISTS (SELECT FROM extraction_input_bindings WHERE owner_id=OLD.owner_id AND item_id=OLD.id)
     AND NOT EXISTS (SELECT FROM extraction_identities WHERE owner_id=OLD.owner_id AND source_item_id=OLD.id) THEN
    DELETE FROM content_versions WHERE owner_id=OLD.owner_id AND item_id=OLD.id;
    DELETE FROM item_anchors WHERE owner_id=OLD.owner_id AND item_id=OLD.id;
  ELSE
    UPDATE item_anchors SET item_deleted=true WHERE owner_id=OLD.owner_id AND item_id=OLD.id;
  END IF;
  RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION public.reap_item_anchor() FROM PUBLIC;
CREATE TRIGGER zz_reap_item_anchor AFTER DELETE ON public.saved_items
  FOR EACH ROW EXECUTE FUNCTION public.reap_item_anchor();

-- 5. Cost records keep their owner after their extraction is removed (the foreign key sets extraction_id NULL).
CREATE OR REPLACE FUNCTION public.set_owner_id_from_parent()
 RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'public' AS $function$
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
        ELSE
          -- No parent to derive from; row-level security still limits which owner a caller can name.
          resolved_owner := NEW.owner_id;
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

-- Scoped processing keeps provider costs only inside evidence, so copy them out before evidence is purged.
CREATE FUNCTION public.keep_purged_provider_cost() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,public AS $$
BEGIN
  IF current_user='contexo_item_purge_owner' AND OLD.response_record ? 'output_hash_format'
     AND jsonb_typeof(OLD.response_record->'calls')='array' THEN
    INSERT INTO anyapi_requests(owner_id,sku,provider,cost_usd,succeeded,created_at)
    SELECT OLD.owner_id,coalesce(c->>'sku','unknown'),c->>'provider',(c->>'cost')::numeric,
           coalesce((c->>'succeeded')::boolean,true),coalesce((c->>'request_at')::timestamptz,OLD.request_at)
    FROM jsonb_array_elements(OLD.response_record->'calls') c;
  END IF;
  RETURN OLD;
END $$;
CREATE TRIGGER keep_purged_provider_cost BEFORE DELETE ON public.provider_execution_evidence
  FOR EACH ROW EXECUTE FUNCTION public.keep_purged_provider_cost();

-- 6. Scoped jobs cancelled or deleted while running, so provider calls already made can still be accounted for.
SET LOCAL ROLE contexo_lease_owner;
CREATE TABLE extraction_lease.purged_assignments(
  job_id uuid NOT NULL,
  generation bigint NOT NULL,
  login name NOT NULL,
  capability_digest bytea NOT NULL,
  owner_id uuid NOT NULL,
  purged_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY(job_id,generation)
);
REVOKE ALL ON extraction_lease.purged_assignments FROM PUBLIC;

CREATE FUNCTION extraction_lease.keep_lost_assignment() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  INSERT INTO extraction_lease.purged_assignments(job_id,generation,login,capability_digest,owner_id)
    VALUES(OLD.id,OLD.lease_generation,OLD.scoped_processor_login,OLD.scoped_capability_digest,OLD.owner_id)
    ON CONFLICT DO NOTHING;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION extraction_lease.keep_lost_assignment() FROM PUBLIC;

-- Records, once, the calls of the processor that held a lost assignment. False: no assignment of the caller's was lost.
CREATE FUNCTION extraction_lease.record_lost_calls(p_job uuid,p_generation bigint,p_capability bytea,p_evidence jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE purged_owner uuid;
BEGIN
  IF octet_length(p_capability) IS DISTINCT FROM 32 THEN RETURN false; END IF;
  DELETE FROM extraction_lease.purged_assignments t WHERE t.job_id=p_job AND t.generation=p_generation
    AND t.login=session_user
    AND t.capability_digest=extraction_lease.capability_hash(p_job,p_generation,session_user,p_capability)
    RETURNING t.owner_id INTO purged_owner;
  IF NOT FOUND THEN RETURN false; END IF;
  IF jsonb_typeof(p_evidence->'calls')='array' AND octet_length(p_evidence::text)<=65536 THEN
    INSERT INTO public.anyapi_requests(owner_id,sku,provider,cost_usd,succeeded,created_at)
    SELECT purged_owner,coalesce(c->>'sku','unknown'),c->>'provider',(c->>'cost')::numeric,
           coalesce((c->>'succeeded')::boolean,true),coalesce((c->>'request_at')::timestamptz,clock_timestamp())
    FROM jsonb_array_elements(p_evidence->'calls') c;
  END IF;
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION extraction_lease.record_lost_calls(uuid,bigint,bytea,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.record_lost_calls(uuid,bigint,bytea,jsonb) TO contexo_processor_scope;

CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text, p_evidence jsonb)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
DECLARE job public.extraction_jobs; attempt uuid; result_id uuid; evidence_id uuid;
  source_url text; started_at timestamptz; extracted_at timestamptz; partial_result boolean;
BEGIN
  -- The assignment was cancelled or deleted while it ran: record what the provider charged, store nothing else.
  IF extraction_lease.record_lost_calls(p_job,p_generation,p_capability,p_evidence) THEN
    RETURN NULL;
  END IF;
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
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id)
          AND NOT EXISTS (SELECT FROM public.item_anchors a WHERE a.item_id=r.item_id AND a.item_deleted));
  PERFORM extraction_lease.set_status(job,CASE WHEN partial_result THEN 'partially_completed' ELSE 'completed' END,
    'completed',CASE WHEN partial_result THEN 'partial_source_result' END);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

-- The variant without provider evidence gets the same rule.
CREATE OR REPLACE FUNCTION extraction_lease.finish_job(p_job uuid, p_generation bigint, p_capability bytea, p_result jsonb, p_text text DEFAULT NULL::text)
 RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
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
          AND (r.item_id,r.content_version_id)<>(job.item_id,job.content_version_id)
          AND NOT EXISTS (SELECT FROM public.item_anchors a WHERE a.item_id=r.item_id AND a.item_deleted));
  PERFORM extraction_lease.set_status(job,'completed','completed',NULL);
  UPDATE public.extraction_jobs SET status='completed',scoped_capability_digest=NULL,scoped_processor_login=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=job.id;
  RETURN result_id;
END
$function$;

-- Indexing can still be retried for a shared result whose producing item was deleted: its job names a survivor.
CREATE OR REPLACE FUNCTION extraction_lease.requeue_hierarchical_derivation(p_result uuid)
 RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path TO 'pg_catalog', 'pg_temp' AS $function$
BEGIN
  INSERT INTO public.content_derivation_jobs(owner_id,extraction_id,result_id,item_id)
  SELECT r.owner_id,r.extraction_id,r.id,coalesce(j.item_id,r.item_id)
  FROM public.extraction_results r
  LEFT JOIN public.content_derivation_jobs j ON (j.owner_id,j.result_id)=(r.owner_id,r.id)
  WHERE r.id=p_result AND r.owner_id=public.app_current_owner_id()
    AND EXISTS(SELECT FROM public.space_saved_items m WHERE (m.owner_id,m.item_id)=(r.owner_id,coalesce(j.item_id,r.item_id)))
  ON CONFLICT(owner_id,result_id) DO UPDATE SET status='pending',stage='chunking',chunk_set_id=NULL,
    attempts=0,last_error=NULL,available_at=clock_timestamp(),updated_at=clock_timestamp()
    WHERE content_derivation_jobs.status IN ('completed','skipped','cancelled','dead');
  RETURN FOUND;
END
$function$;
RESET ROLE;
-- Cancelled because the item left its last Space (050), or deleted. Finishing and failing report for themselves.
CREATE TRIGGER keep_cancelled_assignment BEFORE UPDATE OF status ON public.extraction_jobs
  FOR EACH ROW WHEN (OLD.processing_mode='scoped' AND OLD.status='running' AND OLD.scoped_processor_login IS NOT NULL
    AND OLD.scoped_capability_digest IS NOT NULL AND NEW.status='dead' AND NEW.last_error='no_space_membership')
  EXECUTE FUNCTION extraction_lease.keep_lost_assignment();
CREATE TRIGGER keep_deleted_assignment BEFORE DELETE ON public.extraction_jobs
  FOR EACH ROW WHEN (OLD.processing_mode='scoped' AND OLD.status='running' AND OLD.scoped_processor_login IS NOT NULL
    AND OLD.scoped_capability_digest IS NOT NULL)
  EXECUTE FUNCTION extraction_lease.keep_lost_assignment();
-- Finishing reads only whether an item is gone.
GRANT SELECT ON public.item_anchors TO contexo_lease_owner;
CREATE POLICY anchor_lease_read ON public.item_anchors FOR SELECT TO contexo_lease_owner USING (true);

-- 7. Exactly what the purge role may touch, and only for the acting user's rows.
GRANT USAGE,CREATE ON SCHEMA public TO contexo_item_purge_owner;  -- CREATE is revoked below.
GRANT EXECUTE ON FUNCTION public.app_current_owner_id() TO contexo_item_purge_owner;
GRANT SELECT,DELETE ON
  public.saved_items,public.item_anchors,public.space_saved_items,public.space_item_enrichments,
  public.item_extraction_heads,public.content_versions,public.input_manifests,public.input_objects,
  public.extraction_identities,public.extraction_input_bindings,public.extraction_jobs,
  public.extraction_job_attempts,public.provider_execution_evidence,public.extraction_results,
  public.content_derivation_jobs,public.content_chunk_sets,public.content_chunks,public.chunk_embeddings,
  public.brain_concept_jobs,public.brain_result_concepts,public.brain_concepts,public.brain_identity_decisions
  TO contexo_item_purge_owner;
GRANT SELECT ON public.space_item_extraction_states TO contexo_item_purge_owner;
GRANT INSERT ON public.extraction_jobs,public.anyapi_requests TO contexo_item_purge_owner;
-- UPDATE is also what allows SELECT ... FOR UPDATE.
GRANT UPDATE(status,updated_at) ON public.extraction_jobs TO contexo_item_purge_owner;
GRANT UPDATE(item_id,status,processor_login,capability_digest,lease_expires_at,attempts,updated_at)
  ON public.content_derivation_jobs TO contexo_item_purge_owner;
GRANT UPDATE(status) ON public.brain_concept_jobs TO contexo_item_purge_owner;
GRANT UPDATE(current_result_id,status,stage,last_error,updated_at) ON public.extraction_identities TO contexo_item_purge_owner;
GRANT UPDATE(status,stage,last_error,updated_at) ON public.space_item_extraction_states TO contexo_item_purge_owner;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['saved_items','item_anchors','space_saved_items','space_item_extraction_states',
    'space_item_enrichments','item_extraction_heads','content_versions','input_manifests','input_objects',
    'extraction_identities','extraction_input_bindings','extraction_jobs','extraction_job_attempts',
    'provider_execution_evidence','extraction_results','content_derivation_jobs','content_chunk_sets','content_chunks',
    'chunk_embeddings','brain_concept_jobs','brain_result_concepts','brain_concepts','brain_identity_decisions']
  LOOP
    EXECUTE format('CREATE POLICY item_purge ON public.%I TO contexo_item_purge_owner '
                   'USING (owner_id=public.app_current_owner_id()) WITH CHECK (owner_id=public.app_current_owner_id())', t);
  END LOOP;
END $$;
CREATE POLICY item_purge_cost ON public.anyapi_requests FOR INSERT TO contexo_item_purge_owner
  WITH CHECK (owner_id=public.app_current_owner_id() AND extraction_id IS NULL);
GRANT INSERT ON public.anyapi_requests TO contexo_lease_owner;
CREATE POLICY purged_assignment_cost ON public.anyapi_requests FOR INSERT TO contexo_lease_owner
  WITH CHECK (extraction_id IS NULL);

-- 8. The purge.
CREATE FUNCTION public.purge_saved_items(p_items uuid[]) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
  me uuid := public.app_current_owner_id();
  ids uuid[]; aff uuid[]; gone uuid[]; keep uuid[]; dead uuid[]; concepts uuid[]; manifests uuid[];
  e uuid; s record; old_job record; n integer;
BEGIN
  SELECT array_agg(id ORDER BY id) INTO ids FROM saved_items WHERE owner_id=me AND id=ANY(p_items);
  IF ids IS NULL THEN RETURN 0; END IF;
  -- The same per-item lock that Space membership changes take.
  PERFORM pg_advisory_xact_lock(hashtextextended(x::text,0)) FROM unnest(ids) x;
  SELECT coalesce(array_agg(DISTINCT x),'{}') INTO aff FROM (
    SELECT extraction_id AS x FROM extraction_input_bindings WHERE owner_id=me AND item_id=ANY(ids)
    UNION SELECT id FROM extraction_identities WHERE owner_id=me AND source_item_id=ANY(ids)) q;
  -- Lock order: extraction jobs, derivation jobs, Brain jobs, identities. Workers lock their job first too.
  PERFORM 1 FROM extraction_jobs WHERE owner_id=me AND extraction_id=ANY(aff) ORDER BY id FOR UPDATE;
  PERFORM 1 FROM content_derivation_jobs WHERE owner_id=me AND extraction_id=ANY(aff) ORDER BY id FOR UPDATE;
  PERFORM 1 FROM brain_concept_jobs WHERE owner_id=me AND extraction_id=ANY(aff) ORDER BY id FOR UPDATE;
  PERFORM 1 FROM extraction_identities WHERE owner_id=me AND id=ANY(aff) ORDER BY id FOR UPDATE;
  SELECT count(*) INTO n FROM saved_items WHERE owner_id=me AND id=ANY(ids);
  -- Read before the items go: deleting an item with no extraction removes its versions at once.
  SELECT coalesce(array_agg(DISTINCT input_manifest_id),'{}') INTO manifests FROM content_versions
    WHERE owner_id=me AND input_manifest_id IS NOT NULL AND (item_id=ANY(ids) OR item_id IN (
      SELECT item_id FROM extraction_input_bindings WHERE owner_id=me AND extraction_id=ANY(aff)));
  DELETE FROM space_saved_items WHERE owner_id=me AND item_id=ANY(ids);
  DELETE FROM space_item_enrichments WHERE owner_id=me AND item_id=ANY(ids);
  DELETE FROM item_extraction_heads WHERE owner_id=me AND item_id=ANY(ids);
  DELETE FROM saved_items WHERE owner_id=me AND id=ANY(ids);
  -- "gone": deleted items, now or earlier, that these identities still mention.
  SELECT coalesce(array_agg(DISTINCT a.item_id),'{}') INTO gone FROM item_anchors a
    WHERE a.owner_id=me AND NOT EXISTS (SELECT FROM saved_items i WHERE i.id=a.item_id)
      AND (a.item_id=ANY(ids)
        OR EXISTS (SELECT FROM extraction_input_bindings b WHERE b.item_id=a.item_id AND b.extraction_id=ANY(aff))
        OR EXISTS (SELECT FROM extraction_identities x WHERE x.source_item_id=a.item_id AND x.id=ANY(aff)));
  SELECT coalesce(array_agg(x),'{}') INTO dead FROM unnest(aff) x WHERE NOT EXISTS
    (SELECT FROM extraction_input_bindings b JOIN saved_items i ON i.id=b.item_id
     WHERE b.owner_id=me AND b.extraction_id=x);
  -- Results a surviving item can still read.
  SELECT coalesce(array_agg(DISTINCT r),'{}') INTO keep FROM (
    SELECT current_result_id AS r FROM extraction_identities WHERE owner_id=me AND id=ANY(aff) AND NOT id=ANY(dead)
    UNION SELECT successful_result_id FROM item_extraction_heads WHERE owner_id=me AND successful_extraction_id=ANY(aff)
    UNION SELECT pinned_result_id FROM space_item_extraction_states WHERE owner_id=me AND extraction_id=ANY(aff)) q
    WHERE r IS NOT NULL;

  -- Work that belonged to a deleted item moves to a surviving one. No extracted data is copied.
  FOREACH e IN ARRAY aff LOOP
    CONTINUE WHEN e=ANY(dead);
    SELECT b.id AS binding_id,b.item_id,b.content_version_id,
           EXISTS(SELECT FROM space_saved_items m WHERE m.item_id=b.item_id) AS filed
      INTO s FROM extraction_input_bindings b JOIN saved_items i ON i.id=b.item_id
      WHERE b.owner_id=me AND b.extraction_id=e ORDER BY filed DESC, b.item_id LIMIT 1;
    UPDATE content_derivation_jobs SET item_id=s.item_id,updated_at=clock_timestamp()
      WHERE owner_id=me AND extraction_id=e AND item_id=ANY(gone) AND result_id=ANY(keep);
    IF s.filed THEN
      -- "cancelled" is what removing the memberships just did to unfinished indexing.
      UPDATE content_derivation_jobs SET status='pending',processor_login=NULL,capability_digest=NULL,
        lease_expires_at=NULL,attempts=0,updated_at=clock_timestamp()
        WHERE owner_id=me AND extraction_id=e AND item_id=s.item_id AND result_id=ANY(keep)
          AND status IN ('pending','running','cancelled');
    END IF;
    SELECT processing_mode INTO old_job FROM extraction_jobs
      WHERE owner_id=me AND extraction_id=e AND item_id=ANY(gone) AND status IN ('pending','running') LIMIT 1;
    IF FOUND THEN
      -- Removed here rather than below so the replacement is not blocked by the one-active-job rule.
      DELETE FROM provider_execution_evidence p USING extraction_jobs j WHERE p.job_id=j.id AND j.owner_id=me AND j.extraction_id=e
        AND j.item_id=ANY(gone) AND j.status IN ('pending','running') AND p.request_evidence_id IS NOT NULL;
      DELETE FROM provider_execution_evidence p USING extraction_jobs j WHERE p.job_id=j.id AND j.owner_id=me AND j.extraction_id=e
        AND j.item_id=ANY(gone) AND j.status IN ('pending','running');
      DELETE FROM extraction_job_attempts a USING extraction_jobs j WHERE a.job_id=j.id AND j.owner_id=me AND j.extraction_id=e
        AND j.item_id=ANY(gone) AND j.status IN ('pending','running');
      DELETE FROM extraction_jobs WHERE owner_id=me AND extraction_id=e AND item_id=ANY(gone)
        AND status IN ('pending','running');
      IF s.filed THEN
        INSERT INTO extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,processing_mode)
          VALUES(e,s.binding_id,s.item_id,s.content_version_id,old_job.processing_mode) ON CONFLICT DO NOTHING;
        UPDATE extraction_identities SET status='pending',stage='queued',last_error=NULL,updated_at=clock_timestamp()
          WHERE owner_id=me AND id=e;
        UPDATE space_item_extraction_states SET status='pending',stage='queued',last_error=NULL,updated_at=clock_timestamp()
          WHERE owner_id=me AND extraction_id=e;
      END IF;
    END IF;
  END LOOP;

  -- Brain output describes one item's own result, so it goes with that item even when the result is kept.
  SELECT coalesce(array_agg(DISTINCT c.concept_id),'{}') INTO concepts FROM brain_result_concepts c
    JOIN extraction_results r ON r.id=c.result_id WHERE r.owner_id=me AND r.item_id=ANY(gone);
  DELETE FROM brain_result_concepts c USING extraction_results r
    WHERE r.id=c.result_id AND r.owner_id=me AND r.item_id=ANY(gone);
  DELETE FROM brain_concept_jobs c USING extraction_results r
    WHERE r.id=c.result_id AND r.owner_id=me AND r.item_id=ANY(gone);
  DELETE FROM content_derivation_jobs d USING extraction_results r
    WHERE r.id=d.result_id AND r.owner_id=me AND r.item_id=ANY(gone) AND NOT r.id=ANY(keep);
  DELETE FROM chunk_embeddings x USING content_chunks c, content_chunk_sets cs, extraction_results r
    WHERE x.chunk_id=c.id AND c.chunk_set_id=cs.id AND cs.result_id=r.id AND r.owner_id=me AND r.item_id=ANY(gone)
      AND NOT r.id=ANY(keep);
  DELETE FROM content_chunks c USING content_chunk_sets cs, extraction_results r
    WHERE c.chunk_set_id=cs.id AND cs.result_id=r.id AND r.owner_id=me AND r.item_id=ANY(gone) AND NOT r.id=ANY(keep);
  DELETE FROM content_chunk_sets cs USING extraction_results r
    WHERE cs.result_id=r.id AND r.owner_id=me AND r.item_id=ANY(gone) AND NOT r.id=ANY(keep);
  UPDATE extraction_identities SET current_result_id=NULL WHERE owner_id=me AND id=ANY(dead);
  DELETE FROM extraction_results WHERE owner_id=me AND item_id=ANY(gone) AND NOT id=ANY(keep);

  -- Jobs, evidence, bindings and versions stay only while a kept result points at them.
  DELETE FROM provider_execution_evidence p USING extraction_jobs j WHERE p.job_id=j.id AND j.owner_id=me
    AND j.item_id=ANY(gone) AND p.request_evidence_id IS NOT NULL
    AND NOT EXISTS(SELECT FROM extraction_results r WHERE r.job_id=j.id);
  DELETE FROM provider_execution_evidence p USING extraction_jobs j WHERE p.job_id=j.id AND j.owner_id=me
    AND j.item_id=ANY(gone) AND NOT EXISTS(SELECT FROM extraction_results r WHERE r.job_id=j.id);
  DELETE FROM extraction_job_attempts a USING extraction_jobs j WHERE a.job_id=j.id AND j.owner_id=me
    AND j.item_id=ANY(gone) AND NOT EXISTS(SELECT FROM extraction_results r WHERE r.job_id=j.id);
  DELETE FROM extraction_jobs j WHERE j.owner_id=me AND j.item_id=ANY(gone)
    AND NOT EXISTS(SELECT FROM extraction_results r WHERE r.job_id=j.id);
  DELETE FROM extraction_input_bindings b WHERE b.owner_id=me AND b.item_id=ANY(gone)
    AND NOT EXISTS(SELECT FROM extraction_results r WHERE r.input_binding_id=b.id)
    AND NOT EXISTS(SELECT FROM extraction_jobs j WHERE j.input_binding_id=b.id);
  DELETE FROM content_versions v WHERE v.owner_id=me AND v.item_id=ANY(gone)
    AND NOT EXISTS(SELECT FROM extraction_input_bindings b WHERE b.item_id=v.item_id AND b.content_version_id=v.id);
  DELETE FROM extraction_identities WHERE owner_id=me AND id=ANY(dead);
  DELETE FROM item_anchors a WHERE a.owner_id=me AND a.item_id=ANY(gone)
    AND NOT EXISTS(SELECT FROM content_versions v WHERE v.item_id=a.item_id)
    AND NOT EXISTS(SELECT FROM extraction_input_bindings b WHERE b.item_id=a.item_id)
    AND NOT EXISTS(SELECT FROM extraction_identities x WHERE x.source_item_id=a.item_id);
  -- Same lock the upload function takes, so a manifest is not removed under a matching upload.
  PERFORM pg_advisory_xact_lock(hashtextextended(me::text||':'||fingerprint_algorithm||':'||input_fingerprint,0))
    FROM input_manifests WHERE owner_id=me AND id=ANY(manifests) ORDER BY input_fingerprint;
  DELETE FROM input_objects o WHERE o.owner_id=me AND o.manifest_id=ANY(manifests)
    AND NOT EXISTS(SELECT FROM content_versions v WHERE v.input_manifest_id=o.manifest_id);
  DELETE FROM input_manifests m WHERE m.owner_id=me AND m.id=ANY(manifests)
    AND NOT EXISTS(SELECT FROM content_versions v WHERE v.input_manifest_id=m.id);
  DELETE FROM brain_identity_decisions d WHERE d.owner_id=me AND EXISTS(SELECT FROM unnest(concepts) c
    WHERE c IN (d.left_id,d.right_id) AND NOT EXISTS(SELECT FROM brain_result_concepts a WHERE a.concept_id=c));
  DELETE FROM brain_concepts b WHERE b.owner_id=me AND b.id=ANY(concepts)
    AND NOT EXISTS(SELECT FROM brain_result_concepts a WHERE a.concept_id=b.id);
  RETURN n;
END $$;
ALTER FUNCTION public.purge_saved_items(uuid[]) OWNER TO contexo_item_purge_owner;
REVOKE CREATE ON SCHEMA public FROM contexo_item_purge_owner;
-- Run as the new owner: from the migrating role these statements only warn and change nothing.
SET LOCAL ROLE contexo_item_purge_owner;
REVOKE ALL ON FUNCTION public.purge_saved_items(uuid[]) FROM PUBLIC;
-- SESSION_USER is the database owner, which the API connects as when RLS_ENABLED is false.
GRANT EXECUTE ON FUNCTION public.purge_saved_items(uuid[]) TO contexo_api, SESSION_USER;
RESET ROLE;
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_proc p, aclexplode(p.proacl) a
             WHERE p.oid='public.purge_saved_items(uuid[])'::regprocedure AND a.grantee=0) THEN
    RAISE EXCEPTION 'purge_saved_items must not be executable by PUBLIC';
  END IF;
END $$;

INSERT INTO public.schema_migrations(version) VALUES ('080_item_deletion');
COMMIT;
