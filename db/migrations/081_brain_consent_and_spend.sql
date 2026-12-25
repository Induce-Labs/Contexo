BEGIN;

-- Brain V1 consent and cost controls. Nothing is processed until a user opts in, an operator marks them
-- eligible, processing is switched on and a budget is set: every one of these is off or zero by default.
-- Only content extracted after the current consent is ever queued, so nothing that already exists is
-- processed, including by re-filing it. No existing row is changed.
-- Requires 074-080. Rollback: db/rollbacks/081_brain_consent_and_spend.sql

-- 1. One row of operator settings. The kill switch is processing_enabled.
CREATE TABLE public.brain_settings(
  singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
  processing_enabled boolean NOT NULL DEFAULT false,
  policy_version text NOT NULL DEFAULT 'brain-consent-1',
  model text,
  -- Also sent to the provider as the highest price it may charge.
  input_usd_per_mtok numeric CHECK(input_usd_per_mtok>0),
  output_usd_per_mtok numeric CHECK(output_usd_per_mtok>0),
  max_input_bytes integer NOT NULL DEFAULT 120000 CHECK(max_input_bytes>0),
  max_output_tokens integer NOT NULL DEFAULT 2000 CHECK(max_output_tokens>0),
  require_zdr boolean NOT NULL DEFAULT true,
  user_daily_limit_usd numeric NOT NULL DEFAULT 0 CHECK(user_daily_limit_usd>=0),
  global_daily_limit_usd numeric NOT NULL DEFAULT 0 CHECK(global_daily_limit_usd>=0),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO public.brain_settings DEFAULT VALUES;

-- 2. Operator-controlled eligibility. Users cannot write this.
CREATE TABLE public.brain_user_controls(
  owner_id uuid PRIMARY KEY REFERENCES public.app_users(id) ON DELETE CASCADE,
  eligible boolean NOT NULL DEFAULT false,
  daily_limit_usd numeric CHECK(daily_limit_usd>=0)
);

-- 3. The user's own choice. grant_id changes with every change, so work queued under an earlier choice is void.
CREATE TABLE public.brain_consents(
  owner_id uuid PRIMARY KEY REFERENCES public.app_users(id) ON DELETE CASCADE,
  granted boolean NOT NULL,
  policy_version text NOT NULL,
  grant_id uuid NOT NULL DEFAULT gen_random_uuid(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE public.brain_concept_jobs ADD COLUMN consent_id uuid;

-- 4. Spending. No reference to jobs, results or items: a cost outlives all of them.
CREATE TABLE public.brain_spend(
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  job_id uuid NOT NULL,
  generation bigint NOT NULL,
  result_id uuid NOT NULL,
  recipe_version text NOT NULL,
  model text NOT NULL,
  login name NOT NULL,
  capability_digest bytea NOT NULL,
  reserved_usd numeric NOT NULL CHECK(reserved_usd>=0),
  cost_usd numeric CHECK(cost_usd>=0),
  input_tokens integer,
  output_tokens integer,
  -- reserved: authorized, outcome not reported. unconfirmed: may have been billed; blocks a retry.
  status text NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','settled','released','unconfirmed')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  settled_at timestamptz,
  UNIQUE(job_id,generation)
);
CREATE INDEX brain_spend_owner_day_idx ON public.brain_spend(owner_id,created_at);
CREATE INDEX brain_spend_day_idx ON public.brain_spend(created_at);
CREATE INDEX brain_spend_work_idx ON public.brain_spend(owner_id,result_id,recipe_version);

-- 5. Append-only record of consent changes, settings changes and spending decisions. Ids and numbers only.
CREATE TABLE public.brain_audit(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  actor name NOT NULL DEFAULT session_user,
  owner_id uuid,
  job_id uuid,
  event text NOT NULL,
  detail jsonb
);
CREATE INDEX brain_audit_owner_idx ON public.brain_audit(owner_id,at);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['brain_settings','brain_user_controls','brain_consents','brain_spend','brain_audit'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', t);
    EXECUTE format('CREATE POLICY brain_lease ON public.%I TO contexo_lease_owner USING(true) WITH CHECK(true)', t);
  END LOOP;
END $$;
GRANT SELECT ON public.brain_settings,public.brain_user_controls,public.brain_consents TO contexo_lease_owner;
-- Every budget decision writes this column, which puts them in one line.
GRANT UPDATE(updated_at) ON public.brain_settings TO contexo_lease_owner;
GRANT SELECT,INSERT,UPDATE ON public.brain_spend TO contexo_lease_owner;
GRANT INSERT ON public.brain_audit TO contexo_lease_owner;

GRANT SELECT(policy_version,processing_enabled,model,require_zdr) ON public.brain_settings TO contexo_api;
CREATE POLICY brain_settings_read ON public.brain_settings FOR SELECT TO contexo_api USING(true);
GRANT SELECT,INSERT(owner_id,granted,policy_version),UPDATE(granted,policy_version) ON public.brain_consents TO contexo_api;
CREATE POLICY brain_consents_own ON public.brain_consents TO contexo_api
  USING(owner_id=public.app_current_owner_id()) WITH CHECK(owner_id=public.app_current_owner_id());

GRANT SELECT(owner_id,eligible) ON public.brain_user_controls TO contexo_api;
CREATE POLICY brain_user_controls_own ON public.brain_user_controls FOR SELECT TO contexo_api
  USING(owner_id=public.app_current_owner_id());
GRANT SELECT(last_error) ON public.brain_concept_jobs TO contexo_api;

CREATE FUNCTION public.reject_brain_audit_change() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'brain_audit is append-only';
END $$;
CREATE TRIGGER brain_audit_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON public.brain_audit
  FOR EACH STATEMENT EXECUTE FUNCTION public.reject_brain_audit_change();

SET LOCAL ROLE contexo_lease_owner;
CREATE FUNCTION extraction_lease.brain_log(p_owner uuid,p_job uuid,p_event text,p_detail jsonb)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.brain_audit(owner_id,job_id,event,detail) VALUES(p_owner,p_job,p_event,p_detail)
$$;

-- The id of the owner's consent if it is in force for the current policy, otherwise null.
CREATE FUNCTION extraction_lease.brain_consent_id(p_owner uuid)
RETURNS uuid LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT c.grant_id FROM public.brain_consents c JOIN public.brain_settings s ON s.policy_version=c.policy_version
  WHERE c.owner_id=p_owner AND c.granted
$$;

-- Consent covers only what was extracted after it was given.
CREATE FUNCTION extraction_lease.brain_covers(p_owner uuid,p_result uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT EXISTS(SELECT FROM public.brain_consents c
    JOIN public.brain_settings s ON s.policy_version=c.policy_version
    JOIN public.extraction_results r ON r.owner_id=c.owner_id AND r.id=p_result
    WHERE c.owner_id=p_owner AND c.granted AND r.created_at>=c.updated_at)
$$;

CREATE FUNCTION extraction_lease.brain_consent_stamp() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  IF TG_OP='INSERT' OR (OLD.granted,OLD.policy_version) IS DISTINCT FROM (NEW.granted,NEW.policy_version) THEN
    NEW.grant_id := pg_catalog.gen_random_uuid();
    NEW.updated_at := clock_timestamp();
  ELSE
    NEW.grant_id := OLD.grant_id;
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION extraction_lease.brain_consent_changed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE cancelled integer := 0;
BEGIN
  IF TG_OP='UPDATE' AND OLD.grant_id=NEW.grant_id THEN RETURN NULL; END IF;
  IF NOT NEW.granted THEN
    UPDATE public.brain_concept_jobs SET status='cancelled',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='consent_withdrawn',updated_at=clock_timestamp()
    WHERE owner_id=NEW.owner_id AND status IN ('pending','running');
    GET DIAGNOSTICS cancelled = ROW_COUNT;
  END IF;
  PERFORM extraction_lease.brain_log(NEW.owner_id,NULL,
    CASE WHEN NEW.granted THEN 'consent_granted' ELSE 'consent_withdrawn' END,
    jsonb_build_object('policy_version',NEW.policy_version,'jobs_cancelled',cancelled));
  RETURN NULL;
END $$;

CREATE FUNCTION extraction_lease.brain_config_changed() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM extraction_lease.brain_log((to_jsonb(NEW)->>'owner_id')::uuid,NULL,TG_TABLE_NAME||'_changed',to_jsonb(NEW));
  RETURN NULL;
END $$;

-- 6. Jobs are created only under consent.
CREATE OR REPLACE FUNCTION extraction_lease.reconcile_brain(p_owner uuid,p_extraction uuid)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,pg_temp AS $$
  INSERT INTO public.brain_concept_jobs(owner_id,extraction_id,result_id,consent_id)
  SELECT r.owner_id,r.extraction_id,r.id,extraction_lease.brain_consent_id(r.owner_id) FROM public.extraction_results r
  WHERE (r.owner_id,r.extraction_id)=(p_owner,p_extraction)
    AND extraction_lease.brain_selected(r.owner_id,r.id)
    AND extraction_lease.brain_covers(r.owner_id,r.id)
  ON CONFLICT(owner_id,result_id,recipe_version) DO UPDATE SET status='pending',attempts=0,
    consent_id=EXCLUDED.consent_id,available_at=clock_timestamp(),last_error=NULL,updated_at=clock_timestamp()
  WHERE brain_concept_jobs.status='cancelled';
  -- Other recipes are never created here; a cancelled one reopens when its result is selected again.
  UPDATE public.brain_concept_jobs j SET status='pending',attempts=0,available_at=clock_timestamp(),
    consent_id=extraction_lease.brain_consent_id(j.owner_id),last_error=NULL,updated_at=clock_timestamp()
  WHERE (j.owner_id,j.extraction_id)=(p_owner,p_extraction) AND j.status='cancelled'
    AND extraction_lease.brain_selected(j.owner_id,j.result_id)
    AND extraction_lease.brain_covers(j.owner_id,j.result_id);
  UPDATE public.brain_concept_jobs j SET status='cancelled',processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error='not_selected',updated_at=clock_timestamp()
  WHERE (j.owner_id,j.extraction_id)=(p_owner,p_extraction) AND j.status IN ('pending','running')
    AND NOT extraction_lease.brain_selected(j.owner_id,j.result_id)
$$;

CREATE OR REPLACE FUNCTION extraction_lease.enqueue_brain_shadow(p_owner uuid,p_result uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE added integer;
BEGIN
  -- One explicitly named result at a time. There is no backfill.
  INSERT INTO public.brain_concept_jobs(owner_id,extraction_id,result_id,recipe_version,consent_id)
  SELECT r.owner_id,r.extraction_id,r.id,'brain-v2-shadow',extraction_lease.brain_consent_id(r.owner_id)
  FROM public.extraction_results r
  WHERE (r.owner_id,r.id)=(p_owner,p_result) AND extraction_lease.brain_selected(r.owner_id,r.id)
    AND extraction_lease.brain_covers(r.owner_id,r.id)
  ON CONFLICT(owner_id,result_id,recipe_version) DO NOTHING;
  GET DIAGNOSTICS added = ROW_COUNT;
  RETURN added=1;
END
$$;

-- 7. Every step that reads or writes for a job rechecks consent.
CREATE OR REPLACE FUNCTION extraction_lease.lock_brain(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS public.brain_concept_jobs LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  SELECT d.* INTO j FROM public.brain_concept_jobs d WHERE d.id=p_job AND d.status='running'
    AND d.processor_login=session_user AND d.generation=p_generation AND octet_length(p_capability)=32
    AND d.capability_digest=extraction_lease.capability_hash(p_job,p_generation,session_user,p_capability)
    FOR UPDATE;
  IF NOT FOUND OR j.lease_expires_at<=clock_timestamp() OR NOT extraction_lease.brain_selected(j.owner_id,j.result_id)
     OR j.consent_id IS NULL OR j.consent_id IS DISTINCT FROM extraction_lease.brain_consent_id(j.owner_id) THEN
    RAISE EXCEPTION 'Invalid or expired Brain assignment' USING ERRCODE='42501';
  END IF;
  RETURN j;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_brain()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  -- Kill switch: nothing is claimed and nothing changes.
  IF NOT EXISTS (SELECT FROM public.brain_settings s WHERE s.processing_enabled AND s.model IS NOT NULL
      AND s.input_usd_per_mtok IS NOT NULL AND s.output_usd_per_mtok IS NOT NULL) THEN RETURN; END IF;
  SELECT d.* INTO j FROM public.brain_concept_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND d.recipe_version='brain-v1' AND extraction_lease.brain_selected(d.owner_id,d.result_id)
    AND d.consent_id=extraction_lease.brain_consent_id(d.owner_id)
    AND EXISTS (SELECT FROM public.brain_user_controls u WHERE u.owner_id=d.owner_id AND u.eligible)
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=3 THEN
    UPDATE public.brain_concept_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.brain_concept_jobs SET status='running',attempts=j.attempts+1,generation=claim_brain.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_brain.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '3 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

CREATE OR REPLACE FUNCTION extraction_lease.claim_brain_shadow()
RETURNS TABLE(job_id uuid,generation bigint,capability bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs;
BEGIN
  IF NOT EXISTS (SELECT FROM public.brain_settings s WHERE s.processing_enabled) THEN RETURN; END IF;
  SELECT d.* INTO j FROM public.brain_concept_jobs d
  WHERE ((d.status='pending' AND d.available_at<=clock_timestamp()) OR
    (d.status='running' AND d.lease_expires_at<=clock_timestamp()))
    AND d.recipe_version='brain-v2-shadow' AND extraction_lease.brain_selected(d.owner_id,d.result_id)
    AND d.consent_id=extraction_lease.brain_consent_id(d.owner_id)
    AND EXISTS (SELECT FROM public.brain_user_controls u WHERE u.owner_id=d.owner_id AND u.eligible)
  ORDER BY d.created_at,d.id FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  IF j.attempts>=3 THEN
    UPDATE public.brain_concept_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error='retry_limit',updated_at=clock_timestamp() WHERE id=j.id;
    RETURN;
  END IF;
  job_id:=j.id; generation:=j.generation+1; capability:=public.gen_random_bytes(32);
  UPDATE public.brain_concept_jobs SET status='running',attempts=j.attempts+1,generation=claim_brain_shadow.generation,
    processor_login=session_user,capability_digest=extraction_lease.capability_hash(j.id,claim_brain_shadow.generation,session_user,capability),
    lease_expires_at=clock_timestamp()+interval '3 minutes',updated_at=clock_timestamp() WHERE id=j.id;
  RETURN NEXT;
END
$$;

-- 8. The last gate before a provider call: every control again, then a reservation at the worst-case cost.
CREATE FUNCTION extraction_lease.brain_authorize(p_job uuid,p_generation bigint,p_capability bytea,p_request_bytes integer)
RETURNS TABLE(decision text,spend_id uuid,model text,max_output_tokens integer,input_price numeric,output_price numeric,require_zdr boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
#variable_conflict use_column
DECLARE j public.brain_concept_jobs; cfg public.brain_settings; who public.brain_user_controls;
  day_start timestamptz := date_trunc('day',clock_timestamp(),'UTC'); estimate numeric; mine numeric; everyone numeric;
  reason text; dead_reason text; retry_at timestamptz; new_id uuid;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF j.recipe_version<>'brain-v1' THEN
    RAISE EXCEPTION 'Recipe does not match this writer' USING ERRCODE='22023';
  END IF;
  -- Concurrent workers queue here, so each one sees the reservations made before it.
  -- A write rather than a row lock: under a stricter isolation level a stale snapshot fails instead of overspending.
  UPDATE public.brain_settings SET updated_at=clock_timestamp() WHERE singleton RETURNING * INTO STRICT cfg;
  SELECT u.* INTO who FROM public.brain_user_controls u WHERE u.owner_id=j.owner_id;
  IF EXISTS (SELECT FROM public.brain_spend b WHERE b.job_id=j.id AND b.generation=j.generation) THEN
    RAISE EXCEPTION 'This attempt was already authorized' USING ERRCODE='42501';
  END IF;

  IF NOT cfg.processing_enabled THEN reason:='kill_switch';
  ELSIF cfg.model IS NULL OR cfg.input_usd_per_mtok IS NULL OR cfg.output_usd_per_mtok IS NULL THEN reason:='not_configured';
  ELSIF who.eligible IS NOT TRUE THEN reason:='not_eligible';
  END IF;
  IF reason IS NOT NULL THEN retry_at:=clock_timestamp()+interval '5 minutes';
  ELSIF p_request_bytes IS NULL OR p_request_bytes<1 OR p_request_bytes>cfg.max_input_bytes THEN dead_reason:='request_too_large';
  ELSIF EXISTS (SELECT FROM public.brain_spend b WHERE b.owner_id=j.owner_id AND b.result_id=j.result_id
      AND b.recipe_version=j.recipe_version AND b.status IN ('reserved','unconfirmed')) THEN
    -- An earlier attempt may have been billed. Paying again needs an operator's decision.
    UPDATE public.brain_spend SET status='unconfirmed' WHERE owner_id=j.owner_id AND result_id=j.result_id
      AND recipe_version=j.recipe_version AND status='reserved';
    dead_reason:='billing_unconfirmed';
  ELSIF EXISTS (SELECT FROM public.brain_spend b WHERE b.owner_id=j.owner_id AND b.result_id=j.result_id
      AND b.recipe_version=j.recipe_version AND b.status='settled') THEN
    -- One result is paid for once, whether or not its output could be used.
    dead_reason:='already_paid';
  ELSE
    -- One byte of text is at most one token, and the provider may not charge more than these prices.
    estimate:=(p_request_bytes*cfg.input_usd_per_mtok+cfg.max_output_tokens*cfg.output_usd_per_mtok)/1000000;
    SELECT coalesce(sum(CASE b.status WHEN 'released' THEN 0 ELSE coalesce(b.cost_usd,b.reserved_usd) END)
             FILTER (WHERE b.owner_id=j.owner_id),0),
           coalesce(sum(CASE b.status WHEN 'released' THEN 0 ELSE coalesce(b.cost_usd,b.reserved_usd) END),0)
      INTO mine,everyone FROM public.brain_spend b WHERE b.created_at>=day_start;
    IF mine+estimate>coalesce(who.daily_limit_usd,cfg.user_daily_limit_usd) THEN reason:='user_limit';
    ELSIF everyone+estimate>cfg.global_daily_limit_usd THEN reason:='global_limit';
    END IF;
    IF reason IS NOT NULL THEN retry_at:=day_start+interval '1 day'; END IF;
  END IF;

  IF dead_reason IS NOT NULL THEN
    UPDATE public.brain_concept_jobs SET status='dead',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,last_error=dead_reason,updated_at=clock_timestamp() WHERE id=j.id;
    PERFORM extraction_lease.brain_log(j.owner_id,j.id,'refused',jsonb_build_object('reason',dead_reason));
    decision:=dead_reason; RETURN NEXT; RETURN;
  END IF;
  IF reason IS NOT NULL THEN
    -- Waiting is not a failed attempt.
    UPDATE public.brain_concept_jobs SET status='pending',processor_login=NULL,capability_digest=NULL,
      lease_expires_at=NULL,attempts=greatest(attempts-1,0),available_at=retry_at,last_error=reason,
      updated_at=clock_timestamp() WHERE id=j.id;
    PERFORM extraction_lease.brain_log(j.owner_id,j.id,'deferred',
      jsonb_build_object('reason',reason,'estimate_usd',estimate,'spent_user_usd',mine,'spent_all_usd',everyone));
    decision:=reason; RETURN NEXT; RETURN;
  END IF;

  INSERT INTO public.brain_spend(owner_id,job_id,generation,result_id,recipe_version,model,login,capability_digest,reserved_usd)
    VALUES(j.owner_id,j.id,j.generation,j.result_id,j.recipe_version,cfg.model,session_user,j.capability_digest,estimate)
    RETURNING id INTO new_id;
  PERFORM extraction_lease.brain_log(j.owner_id,j.id,'authorized',
    jsonb_build_object('spend_id',new_id,'estimate_usd',estimate,'spent_user_usd',mine,'spent_all_usd',everyone));
  RETURN QUERY SELECT 'authorized'::text,new_id,cfg.model,cfg.max_output_tokens,
    cfg.input_usd_per_mtok,cfg.output_usd_per_mtok,cfg.require_zdr;
END
$$;

-- 9. Reports what one authorized call cost. It needs no job, so a cancelled or deleted job changes nothing.
CREATE FUNCTION extraction_lease.brain_settle(p_spend uuid,p_capability bytea,p_outcome text,p_cost numeric,p_input integer,p_output integer)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE b public.brain_spend;
BEGIN
  -- numeric accepts NaN and Infinity, either of which would poison every later budget sum.
  IF p_outcome IS NULL OR p_outcome NOT IN ('billed','not_sent','unknown') OR p_cost<0
     OR p_cost IN ('NaN'::numeric,'Infinity'::numeric) THEN
    RAISE EXCEPTION 'Invalid cost report' USING ERRCODE='22023';
  END IF;
  SELECT s.* INTO b FROM public.brain_spend s WHERE s.id=p_spend AND s.login=session_user
    AND octet_length(p_capability)=32
    AND s.capability_digest=extraction_lease.capability_hash(s.job_id,s.generation,session_user,p_capability)
    FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'Not this worker''s reservation' USING ERRCODE='42501';
  END IF;
  IF b.settled_at IS NOT NULL THEN RETURN false; END IF;
  UPDATE public.brain_spend SET
    status=CASE p_outcome WHEN 'billed' THEN 'settled' WHEN 'not_sent' THEN 'released' ELSE 'unconfirmed' END,
    -- An unknown amount stays counted at the reservation.
    cost_usd=CASE p_outcome WHEN 'billed' THEN coalesce(p_cost,reserved_usd) WHEN 'not_sent' THEN 0 END,
    input_tokens=p_input,output_tokens=p_output,
    settled_at=CASE WHEN p_outcome<>'unknown' THEN clock_timestamp() END
  WHERE id=b.id;
  PERFORM extraction_lease.brain_log(b.owner_id,b.job_id,'cost_'||p_outcome,
    jsonb_build_object('spend_id',b.id,'reserved_usd',b.reserved_usd,'cost_usd',p_cost,'input_tokens',p_input,'output_tokens',p_output));
  RETURN true;
END
$$;

-- 10. Output is stored only for an attempt whose cost was recorded.
CREATE OR REPLACE FUNCTION extraction_lease.finish_brain(p_job uuid,p_generation bigint,p_capability bytea,p_model text,p_concepts jsonb)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.brain_concept_jobs; c record; cid uuid;
BEGIN
  j:=extraction_lease.lock_brain(p_job,p_generation,p_capability);
  IF j.recipe_version<>'brain-v1' THEN
    RAISE EXCEPTION 'Recipe does not match this writer' USING ERRCODE='22023';
  END IF;
  IF NOT EXISTS (SELECT FROM public.brain_spend b WHERE b.job_id=j.id AND b.generation=j.generation AND b.status='settled') THEN
    RAISE EXCEPTION 'No recorded cost for this attempt' USING ERRCODE='42501';
  END IF;
  IF jsonb_typeof(p_concepts) IS DISTINCT FROM 'array' OR jsonb_array_length(p_concepts)>8 OR length(p_model) NOT BETWEEN 1 AND 160 THEN
    RAISE EXCEPTION 'Invalid concept output' USING ERRCODE='22023';
  END IF;
  -- Stable lock order prevents concurrent result jobs deadlocking on shared concepts.
  FOR c IN SELECT * FROM jsonb_to_recordset(p_concepts) AS x(name text,normalized_name text,description text,confidence real,evidence jsonb)
    ORDER BY normalized_name LOOP
    IF c.confidence IS NULL OR c.confidence<0.7::real OR c.confidence>1::real OR jsonb_typeof(c.evidence) IS DISTINCT FROM 'object' THEN
      RAISE EXCEPTION 'Invalid concept evidence' USING ERRCODE='22023';
    END IF;
    INSERT INTO public.brain_concepts(owner_id,kind,name,normalized_name,description)
      VALUES(j.owner_id,'untyped',c.name,c.normalized_name,c.description) ON CONFLICT(owner_id,normalized_name) WHERE kind='untyped' DO NOTHING;
    SELECT id INTO STRICT cid FROM public.brain_concepts WHERE owner_id=j.owner_id AND kind='untyped' AND normalized_name=c.normalized_name;
    INSERT INTO public.brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)
      VALUES(j.owner_id,j.extraction_id,j.result_id,cid,j.recipe_version,c.confidence,c.evidence) ON CONFLICT DO NOTHING;
  END LOOP;
  UPDATE public.brain_concept_jobs SET status='completed',model=p_model,processor_login=NULL,capability_digest=NULL,
    lease_expires_at=NULL,last_error=NULL,updated_at=clock_timestamp() WHERE id=j.id;
END
$$;

REVOKE ALL ON FUNCTION extraction_lease.brain_log(uuid,uuid,text,jsonb),extraction_lease.brain_consent_id(uuid),extraction_lease.brain_covers(uuid,uuid),
  extraction_lease.brain_consent_stamp(),extraction_lease.brain_consent_changed(),extraction_lease.brain_config_changed(),
  extraction_lease.brain_authorize(uuid,bigint,bytea,integer),
  extraction_lease.brain_settle(uuid,bytea,text,numeric,integer,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION extraction_lease.brain_authorize(uuid,bigint,bytea,integer),
  extraction_lease.brain_settle(uuid,bytea,text,numeric,integer,integer)
  TO contexo_derivation_scope,contexo_brain_development_scope;
-- 081's rollback revokes claiming.
GRANT EXECUTE ON FUNCTION extraction_lease.claim_brain() TO contexo_derivation_scope,contexo_brain_development_scope;
-- The migrating role creates the triggers below.
GRANT EXECUTE ON FUNCTION extraction_lease.brain_consent_stamp(),extraction_lease.brain_consent_changed(),
  extraction_lease.brain_config_changed() TO SESSION_USER;
RESET ROLE;

CREATE TRIGGER brain_consent_stamp BEFORE INSERT OR UPDATE ON public.brain_consents
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_consent_stamp();
CREATE TRIGGER brain_consent_changed AFTER INSERT OR UPDATE ON public.brain_consents
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_consent_changed();
CREATE TRIGGER brain_settings_audit AFTER INSERT OR UPDATE OF processing_enabled,policy_version,model,
    input_usd_per_mtok,output_usd_per_mtok,max_input_bytes,max_output_tokens,require_zdr,
    user_daily_limit_usd,global_daily_limit_usd ON public.brain_settings
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_config_changed();
CREATE TRIGGER brain_controls_audit AFTER INSERT OR UPDATE ON public.brain_user_controls
  FOR EACH ROW EXECUTE FUNCTION extraction_lease.brain_config_changed();

INSERT INTO public.schema_migrations(version) VALUES ('081_brain_consent_and_spend');
COMMIT;
