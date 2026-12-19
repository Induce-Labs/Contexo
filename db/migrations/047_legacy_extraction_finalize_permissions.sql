BEGIN;
-- INSERT ... RETURNING, the version fence and head validation need these columns.
GRANT SELECT(id) ON public.provider_execution_evidence TO contexo_worker;
GRANT SELECT(id, owner_id, item_id, content_version_id, extraction_id, input_binding_id, provenance_status)
ON public.extraction_results TO contexo_worker;

CREATE POLICY legacy_read_own_queue_evidence ON public.provider_execution_evidence
AS RESTRICTIVE FOR SELECT TO contexo_worker
USING (EXISTS (SELECT FROM public.extraction_jobs AS job WHERE job.id = job_id AND job.processing_mode = 'legacy'));

CREATE POLICY legacy_read_own_queue_results ON public.extraction_results
AS RESTRICTIVE FOR SELECT TO contexo_worker
USING (job_id IS NULL OR EXISTS (
  SELECT FROM public.extraction_jobs AS job WHERE job.id = job_id AND job.processing_mode = 'legacy'
));

INSERT INTO public.schema_migrations(version) VALUES ('047_legacy_extraction_finalize_permissions');
COMMIT;
