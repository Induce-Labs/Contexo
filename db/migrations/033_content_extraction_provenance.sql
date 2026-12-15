BEGIN;

-- Version 1 represents the observed saved item. Historical bytes were not
-- retained in a verified manifest, so these rows intentionally remain
-- legacy_unverified.
CREATE TABLE input_manifests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL REFERENCES app_users(id) ON DELETE RESTRICT,
    manifest_format TEXT NOT NULL,
    canonical_manifest JSONB NOT NULL,
    fingerprint_algorithm TEXT,
    input_fingerprint TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finalized_at TIMESTAMPTZ,
    UNIQUE(owner_id,id),
    CHECK ((fingerprint_algorithm IS NULL) = (input_fingerprint IS NULL))
);
CREATE UNIQUE INDEX input_manifests_fingerprint_uq
    ON input_manifests(owner_id,fingerprint_algorithm,input_fingerprint)
    WHERE finalized_at IS NOT NULL AND input_fingerprint IS NOT NULL;

CREATE TABLE input_objects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    manifest_id UUID NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
    storage_provider TEXT NOT NULL,
    bucket TEXT NOT NULL,
    object_key TEXT NOT NULL,
    object_version TEXT,
    mime_type TEXT NOT NULL,
    byte_size BIGINT NOT NULL CHECK(byte_size >= 0),
    hash_algorithm TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(manifest_id,ordinal),
    UNIQUE(owner_id,id),
    FOREIGN KEY(owner_id,manifest_id) REFERENCES input_manifests(owner_id,id) ON DELETE RESTRICT
);
CREATE INDEX input_objects_manifest_idx ON input_objects(owner_id,manifest_id,ordinal);

CREATE TABLE content_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    item_id UUID NOT NULL,
    version_no INTEGER NOT NULL CHECK(version_no > 0),
    input_manifest_id UUID,
    provenance_status TEXT NOT NULL CHECK(provenance_status IN ('verified','provider_unverified','legacy_unverified')),
    source_url TEXT,
    provider TEXT,
    provider_version TEXT,
    content_type TEXT NOT NULL,
    mime_type TEXT,
    content_hash TEXT,
    fingerprint_algorithm TEXT,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    capture_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(owner_id,item_id,version_no),
    UNIQUE(owner_id,item_id,id),
    CHECK ((provenance_status = 'verified') = (input_manifest_id IS NOT NULL)),
    CHECK ((content_hash IS NULL) = (fingerprint_algorithm IS NULL)),
    FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE,
    FOREIGN KEY(owner_id,input_manifest_id) REFERENCES input_manifests(owner_id,id) ON DELETE RESTRICT
);
CREATE INDEX content_versions_item_latest_idx ON content_versions(owner_id,item_id,captured_at DESC,version_no DESC);

-- Preserve each current item as an explicitly unverified baseline. An URL,
-- filename or mutable object key is not evidence of the bytes a prior worker read.
INSERT INTO content_versions(owner_id,item_id,version_no,provenance_status,source_url,provider,provider_version,content_type,mime_type,captured_at,capture_metadata)
SELECT i.owner_id,i.id,1,'legacy_unverified',i.source_url,
       CASE WHEN n.item_id IS NOT NULL THEN 'notion' ELSE i.metadata->>'provider' END,n.source_version,
       i.content_type,a.mime_type,i.created_at,
       jsonb_build_object('migration','033_content_extraction_provenance','legacy_metadata',i.metadata,
                          'source_section',i.source_section)
FROM saved_items i
LEFT JOIN notion_imported_pages n ON n.item_id=i.id AND n.owner_id=i.owner_id
LEFT JOIN LATERAL (
    SELECT mime_type FROM uploaded_assets ua
    WHERE ua.item_id=i.id AND ua.owner_id=i.owner_id
    ORDER BY ua.created_at DESC LIMIT 1
) a ON true;

ALTER TABLE uploaded_assets ADD COLUMN content_version_id UUID;
UPDATE uploaded_assets a SET content_version_id=v.id
FROM content_versions v WHERE v.owner_id=a.owner_id AND v.item_id=a.item_id AND v.version_no=1;
CREATE INDEX uploaded_assets_version_idx ON uploaded_assets(owner_id,content_version_id);
ALTER TABLE uploaded_assets ADD CONSTRAINT uploaded_assets_owner_version_fk
    FOREIGN KEY(owner_id,item_id,content_version_id) REFERENCES content_versions(owner_id,item_id,id) ON DELETE SET NULL (content_version_id) NOT VALID;
ALTER TABLE uploaded_assets VALIDATE CONSTRAINT uploaded_assets_owner_version_fk;

-- Extraction identities carry a deterministic recipe/fingerprint contract.
-- Existing rows receive unknown legacy values and cannot be reused.
ALTER TABLE item_extractions ADD COLUMN recipe_key TEXT NOT NULL DEFAULT 'legacy:unknown';
ALTER TABLE item_extractions ADD COLUMN recipe_manifest JSONB NOT NULL DEFAULT '{"legacy":true,"configuration":"unknown"}'::jsonb;
ALTER TABLE item_extractions ADD COLUMN fingerprint_algorithm TEXT;
ALTER TABLE item_extractions ADD COLUMN input_fingerprint TEXT;
ALTER TABLE item_extractions ADD COLUMN reuse_eligible BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE item_extractions ADD COLUMN provenance_status TEXT NOT NULL DEFAULT 'legacy_unverified'
    CHECK(provenance_status IN ('verified','provider_unverified','legacy_unverified'));
ALTER TABLE item_extractions ADD COLUMN current_result_id UUID;
ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_identity_contract_ck
    CHECK ((fingerprint_algorithm IS NULL) = (input_fingerprint IS NULL)
       AND (NOT reuse_eligible OR (provenance_status='verified' AND fingerprint_algorithm IS NOT NULL AND input_fingerprint IS NOT NULL)));
CREATE UNIQUE INDEX item_extractions_reusable_identity_uq
    ON item_extractions(owner_id,extraction_type,recipe_key,fingerprint_algorithm,input_fingerprint)
    WHERE reuse_eligible AND provenance_status='verified' AND input_fingerprint IS NOT NULL;

-- Turn item_extraction_items into an explicit, version-specific input binding.
ALTER TABLE item_extraction_items ADD COLUMN id UUID NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE item_extraction_items ADD COLUMN content_version_id UUID;
UPDATE item_extraction_items x SET content_version_id=v.id
FROM content_versions v WHERE v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.version_no=1;

-- Compatibility for the API revision that predates explicit version bindings.
CREATE FUNCTION bind_extraction_item_to_latest_version() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF NEW.content_version_id IS NULL THEN
        SELECT e.owner_id,v.id INTO NEW.owner_id,NEW.content_version_id
        FROM public.item_extractions e
        JOIN public.content_versions v ON v.owner_id=e.owner_id AND v.item_id=NEW.item_id
        WHERE e.id=NEW.extraction_id
        ORDER BY v.version_no DESC LIMIT 1;
        IF NEW.content_version_id IS NULL THEN
            RAISE EXCEPTION 'no content version exists for extraction input';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER item_extraction_items_bind_version_trg BEFORE INSERT ON item_extraction_items
    FOR EACH ROW EXECUTE FUNCTION bind_extraction_item_to_latest_version();
ALTER TABLE item_extraction_items ALTER COLUMN content_version_id SET NOT NULL;
ALTER TABLE item_extraction_items ADD CONSTRAINT item_extraction_items_id_uq UNIQUE(id);
ALTER TABLE item_extraction_items ADD CONSTRAINT item_extraction_items_binding_uq
    UNIQUE(owner_id,extraction_id,item_id,content_version_id);
ALTER TABLE item_extraction_items ADD CONSTRAINT item_extraction_items_owner_id_uq UNIQUE(owner_id,id);
ALTER TABLE item_extraction_items ADD CONSTRAINT item_extraction_items_owner_id_extraction_uq
    UNIQUE(owner_id,id,extraction_id);
ALTER TABLE item_extraction_items ADD CONSTRAINT item_extraction_items_owner_version_fk
    FOREIGN KEY(owner_id,item_id,content_version_id) REFERENCES content_versions(owner_id,item_id,id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE item_extraction_items VALIDATE CONSTRAINT item_extraction_items_owner_version_fk;
CREATE INDEX item_extraction_items_owner_item_version_idx ON item_extraction_items(owner_id,item_id,content_version_id);

-- Every job is now bound to a saved item and version. All existing extraction
-- identities had one item binding at the captured baseline.
ALTER TABLE item_extraction_jobs ADD COLUMN input_binding_id UUID;
ALTER TABLE item_extraction_jobs ADD COLUMN item_id UUID;
ALTER TABLE item_extraction_jobs ADD COLUMN content_version_id UUID;
UPDATE item_extraction_jobs j SET input_binding_id=x.id,item_id=x.item_id,content_version_id=x.content_version_id
FROM item_extraction_items x WHERE x.owner_id=j.owner_id AND x.extraction_id=j.extraction_id;
CREATE FUNCTION bind_extraction_job_to_latest_input() RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,public
AS $$
BEGIN
    IF NEW.input_binding_id IS NULL OR NEW.item_id IS NULL OR NEW.content_version_id IS NULL THEN
        SELECT x.owner_id,x.id,x.item_id,x.content_version_id
        INTO NEW.owner_id,NEW.input_binding_id,NEW.item_id,NEW.content_version_id
        FROM public.item_extraction_items x
        JOIN public.content_versions v ON v.owner_id=x.owner_id AND v.item_id=x.item_id AND v.id=x.content_version_id
        WHERE x.extraction_id=NEW.extraction_id
        ORDER BY v.version_no DESC LIMIT 1;
        IF NEW.input_binding_id IS NULL THEN
            RAISE EXCEPTION 'no item-version binding exists for extraction job';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER item_extraction_jobs_bind_input_trg BEFORE INSERT ON item_extraction_jobs
    FOR EACH ROW EXECUTE FUNCTION bind_extraction_job_to_latest_input();
-- Nullable during the compatibility release so the prior worker can keep
-- running. New application code must always populate all three. A later
-- enforcement migration makes them NOT NULL after old workers are retired.
ALTER TABLE item_extraction_jobs ADD CONSTRAINT item_extraction_jobs_binding_fk
    FOREIGN KEY(owner_id,input_binding_id,extraction_id) REFERENCES item_extraction_items(owner_id,id,extraction_id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE item_extraction_jobs ADD CONSTRAINT item_extraction_jobs_version_fk
    FOREIGN KEY(owner_id,extraction_id,item_id,content_version_id) REFERENCES item_extraction_items(owner_id,extraction_id,item_id,content_version_id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE item_extraction_jobs VALIDATE CONSTRAINT item_extraction_jobs_binding_fk;
ALTER TABLE item_extraction_jobs VALIDATE CONSTRAINT item_extraction_jobs_version_fk;
CREATE INDEX item_extraction_jobs_input_idx ON item_extraction_jobs(owner_id,item_id,content_version_id,created_at DESC);

-- Attempts are created from this migration forward. The existing attempts
-- counter is retained as an aggregate because historical lease executions and
-- timestamps cannot be reconstructed faithfully.
CREATE TABLE extraction_job_attempts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    extraction_id UUID NOT NULL,
    job_id UUID NOT NULL,
    attempt_no INTEGER NOT NULL CHECK(attempt_no > 0),
    status TEXT NOT NULL CHECK(status IN ('running','completed','partial','failed','cancelled','abandoned')),
    lease_token UUID,
    lease_expires_at TIMESTAMPTZ,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    error_code TEXT,
    error_detail TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(job_id,attempt_no),
    UNIQUE(owner_id,extraction_id,job_id,id),
    FOREIGN KEY(owner_id,extraction_id,job_id) REFERENCES item_extraction_jobs(owner_id,extraction_id,id) ON DELETE CASCADE,
    CHECK ((status='running' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)
        OR (status<>'running' AND lease_token IS NULL AND lease_expires_at IS NULL))
);
CREATE UNIQUE INDEX extraction_attempt_one_running_idx ON extraction_job_attempts(job_id) WHERE status='running';
CREATE INDEX extraction_attempt_owner_job_idx ON extraction_job_attempts(owner_id,job_id,attempt_no DESC);

CREATE TABLE provider_execution_evidence (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    extraction_id UUID NOT NULL,
    job_id UUID NOT NULL,
    attempt_id UUID NOT NULL,
    request_evidence_id UUID,
    provider TEXT NOT NULL,
    request_record JSONB NOT NULL,
    response_record JSONB,
    request_at TIMESTAMPTZ NOT NULL,
    response_at TIMESTAMPTZ,
    attestation JSONB,
    redaction_info JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(owner_id,extraction_id,job_id,attempt_id,id),
    FOREIGN KEY(owner_id,extraction_id,job_id,attempt_id)
        REFERENCES extraction_job_attempts(owner_id,extraction_id,job_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,extraction_id,job_id,attempt_id,request_evidence_id)
        REFERENCES provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,id) ON DELETE RESTRICT
);
CREATE INDEX provider_evidence_attempt_idx ON provider_execution_evidence(owner_id,job_id,attempt_id,created_at);

CREATE TABLE extraction_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    extraction_id UUID NOT NULL,
    input_binding_id UUID NOT NULL,
    item_id UUID NOT NULL,
    content_version_id UUID NOT NULL,
    job_id UUID,
    attempt_id UUID,
    legacy_extraction_id UUID UNIQUE,
    provenance_status TEXT NOT NULL CHECK(provenance_status IN ('verified','provider_unverified','legacy_unverified')),
    provider_evidence_id UUID,
    outcome TEXT NOT NULL CHECK(outcome IN ('completed','partial')),
    data JSONB NOT NULL DEFAULT '{}'::jsonb,
    extracted_text TEXT,
    filename TEXT,
    mime_type TEXT,
    provider_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    legacy_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(owner_id,extraction_id,id),
    UNIQUE(owner_id,extraction_id,id,input_binding_id),
    FOREIGN KEY(owner_id,extraction_id,item_id,content_version_id)
        REFERENCES item_extraction_items(owner_id,extraction_id,item_id,content_version_id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,input_binding_id,extraction_id)
        REFERENCES item_extraction_items(owner_id,id,extraction_id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,extraction_id,job_id) REFERENCES item_extraction_jobs(owner_id,extraction_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,extraction_id,job_id,attempt_id)
        REFERENCES extraction_job_attempts(owner_id,extraction_id,job_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,extraction_id,job_id,attempt_id,provider_evidence_id)
        REFERENCES provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,id) ON DELETE RESTRICT,
    CHECK ((job_id IS NULL) = (attempt_id IS NULL)),
    CHECK ((provenance_status='provider_unverified') = (provider_evidence_id IS NOT NULL)),
    CHECK ((provenance_status='legacy_unverified') OR job_id IS NOT NULL)
);
CREATE INDEX extraction_results_owner_input_idx ON extraction_results(owner_id,item_id,content_version_id,created_at DESC);
CREATE INDEX extraction_results_extraction_idx ON extraction_results(owner_id,extraction_id,created_at DESC);

-- Preserve each currently stored extraction payload once, mark it unverified,
-- and retain its exact item/version binding. No historical attempt is invented.
INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,
                              legacy_extraction_id,provenance_status,outcome,data,extracted_text,filename,mime_type,
                              legacy_metadata,created_at)
SELECT e.owner_id,e.id,x.id,x.item_id,x.content_version_id,e.id,'legacy_unverified',
       CASE WHEN e.status='partially_completed' THEN 'partial' ELSE 'completed' END,
       COALESCE(d.data,e.data,'{}'::jsonb),e.extracted_text,d.filename,d.mime_type,
       jsonb_build_object('migration','033_content_extraction_provenance','legacy_status',e.status,
                          'legacy_refreshed_at',e.refreshed_at),
       COALESCE(e.refreshed_at,d.updated_at,e.updated_at)
FROM item_extractions e
JOIN item_extraction_items x ON x.owner_id=e.owner_id AND x.extraction_id=e.id
LEFT JOIN document_extraction_results d ON d.owner_id=e.owner_id AND d.extraction_id=e.id
WHERE e.data IS NOT NULL OR e.extracted_text IS NOT NULL OR d.data IS NOT NULL;

ALTER TABLE item_extractions ADD CONSTRAINT item_extractions_current_result_fk
    FOREIGN KEY(owner_id,id,current_result_id) REFERENCES extraction_results(owner_id,extraction_id,id) ON DELETE RESTRICT NOT VALID;
UPDATE item_extractions e SET current_result_id=r.id
FROM extraction_results r WHERE r.legacy_extraction_id=e.id;
ALTER TABLE item_extractions VALIDATE CONSTRAINT item_extractions_current_result_fk;

-- Item-level head tracks the desired version separately from the last accepted
-- result. Space rows follow it unless explicitly pinned in a later cutover.
CREATE TABLE item_extraction_heads (
    owner_id UUID NOT NULL,
    item_id UUID NOT NULL,
    extraction_type TEXT NOT NULL,
    recipe_family TEXT NOT NULL,
    desired_binding_id UUID,
    successful_extraction_id UUID,
    successful_binding_id UUID,
    successful_result_id UUID,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(owner_id,item_id,extraction_type,recipe_family),
    FOREIGN KEY(owner_id,item_id) REFERENCES saved_items(owner_id,id) ON DELETE CASCADE,
    FOREIGN KEY(owner_id,desired_binding_id) REFERENCES item_extraction_items(owner_id,id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,successful_binding_id,successful_extraction_id)
        REFERENCES item_extraction_items(owner_id,id,extraction_id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,successful_extraction_id,successful_result_id,successful_binding_id)
        REFERENCES extraction_results(owner_id,extraction_id,id,input_binding_id) ON DELETE RESTRICT,
    CHECK ((successful_extraction_id IS NULL AND successful_binding_id IS NULL AND successful_result_id IS NULL)
        OR (successful_extraction_id IS NOT NULL AND successful_binding_id IS NOT NULL AND successful_result_id IS NOT NULL))
);
CREATE INDEX item_extraction_heads_item_idx ON item_extraction_heads(owner_id,item_id,extraction_type);

WITH unique_item_recipes AS (
    SELECT x.owner_id,x.item_id,x.id AS binding_id,e.id AS extraction_id,e.extraction_type,
           e.current_result_id,
           count(*) OVER (PARTITION BY x.owner_id,x.item_id,e.extraction_type) AS identities_for_type
    FROM item_extraction_items x
    JOIN item_extractions e ON e.owner_id=x.owner_id AND e.id=x.extraction_id
)
INSERT INTO item_extraction_heads(owner_id,item_id,extraction_type,recipe_family,desired_binding_id,
                                  successful_extraction_id,successful_binding_id,successful_result_id,updated_at)
SELECT owner_id,item_id,extraction_type,extraction_type,binding_id,
       CASE WHEN current_result_id IS NULL THEN NULL ELSE extraction_id END,
       CASE WHEN current_result_id IS NULL THEN NULL ELSE binding_id END,
       current_result_id,now()
FROM unique_item_recipes
WHERE identities_for_type=1;

ALTER TABLE space_item_extractions ADD COLUMN extraction_type TEXT;
ALTER TABLE space_item_extractions ADD COLUMN recipe_family TEXT;
ALTER TABLE space_item_extractions ADD COLUMN selection_mode TEXT NOT NULL DEFAULT 'follow_latest'
    CHECK(selection_mode IN ('follow_latest','pinned'));
ALTER TABLE space_item_extractions ADD COLUMN pinned_extraction_id UUID;
ALTER TABLE space_item_extractions ADD COLUMN pinned_content_version_id UUID;
ALTER TABLE space_item_extractions ADD COLUMN pinned_result_id UUID;
UPDATE space_item_extractions sx SET extraction_type=e.extraction_type,recipe_family=e.extraction_type
FROM item_extractions e WHERE e.owner_id=sx.owner_id AND e.id=sx.extraction_id;
CREATE INDEX space_item_extractions_owner_selection_idx
    ON space_item_extractions(owner_id,space_id,item_id,extraction_type,recipe_family);

CREATE TABLE space_item_enrichments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL,
    space_id UUID NOT NULL,
    item_id UUID NOT NULL,
    extraction_id UUID NOT NULL,
    input_binding_id UUID NOT NULL,
    content_version_id UUID NOT NULL,
    result_id UUID NOT NULL,
    enrichment_type TEXT NOT NULL,
    recipe_key TEXT NOT NULL,
    recipe_manifest JSONB NOT NULL,
    context_fingerprint TEXT NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE(owner_id,space_id,item_id,result_id,enrichment_type,recipe_key,context_fingerprint),
    FOREIGN KEY(owner_id,space_id,item_id) REFERENCES space_items(owner_id,space_id,item_id) ON DELETE CASCADE,
    FOREIGN KEY(owner_id,extraction_id,item_id,content_version_id)
        REFERENCES item_extraction_items(owner_id,extraction_id,item_id,content_version_id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,input_binding_id,extraction_id)
        REFERENCES item_extraction_items(owner_id,id,extraction_id) ON DELETE RESTRICT,
    FOREIGN KEY(owner_id,extraction_id,result_id,input_binding_id)
        REFERENCES extraction_results(owner_id,extraction_id,id,input_binding_id) ON DELETE RESTRICT
);
CREATE INDEX space_item_enrichments_space_item_idx ON space_item_enrichments(owner_id,space_id,item_id,created_at DESC);

ALTER TABLE extraction_job_attempts ADD CONSTRAINT extraction_attempts_owner_fk
    FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT;
ALTER TABLE provider_execution_evidence ADD CONSTRAINT provider_evidence_owner_fk
    FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT;
ALTER TABLE extraction_results ADD CONSTRAINT extraction_results_owner_fk
    FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT;
ALTER TABLE item_extraction_heads ADD CONSTRAINT extraction_heads_owner_fk
    FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT;
ALTER TABLE space_item_enrichments ADD CONSTRAINT space_enrichments_owner_fk
    FOREIGN KEY(owner_id) REFERENCES app_users(id) ON DELETE RESTRICT;

INSERT INTO schema_migrations(version) VALUES ('033_content_extraction_provenance') ON CONFLICT(version) DO NOTHING;
COMMIT;
