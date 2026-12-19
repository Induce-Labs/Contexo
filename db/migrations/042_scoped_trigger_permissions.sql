BEGIN;
GRANT SELECT ON public.input_manifests TO contexo_lease_owner;
CREATE POLICY scoped_lease_access ON public.input_manifests FOR SELECT TO contexo_lease_owner USING (true);
REVOKE EXECUTE ON FUNCTION public.attach_asset_to_latest_content_version(),
  public.bind_new_content_version_for_extraction(), public.prevent_append_to_finalized_input_manifest(),
  public.record_saved_item_content_version(), public.record_uploaded_asset_content_version(),
  public.reject_immutable_provenance_mutation(), public.set_owner_id_from_parent(),
  public.set_owner_id_from_subject() FROM PUBLIC;
INSERT INTO public.schema_migrations(version) VALUES ('042_scoped_trigger_permissions');
COMMIT;
