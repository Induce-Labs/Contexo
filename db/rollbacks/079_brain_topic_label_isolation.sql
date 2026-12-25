BEGIN;

-- Restores the 076 function, including its capitalisation leak to restricted callers.
CREATE OR REPLACE FUNCTION public.brain_visible(p_owner uuid,p_spaces uuid[],p_typed_recipe text)
RETURNS TABLE(space_id uuid,item_id uuid,title text,content_type text,source_domain text,added_at timestamptz,
  processing_status text,result_id uuid,extraction_id uuid,identity_id uuid,kind text,label text,normalized_name text,
  recipe_version text,confidence real)
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT s.id,i.id,left(coalesce(nullif(i.title,''),i.source_domain,'Saved item'),350),i.content_type,i.source_domain,
    m.added_at,coalesce(x.status,'not_started'),r.id,r.extraction_id,c.id,c.kind,
    CASE WHEN c.id IS NULL THEN NULL
      -- Typed labels come from this association's own evidence, never from another source's spelling.
      WHEN c.kind<>'untyped' THEN coalesce(a.evidence->'contributors'->0->>'label',c.normalized_name)
      WHEN EXISTS(SELECT FROM public.brain_result_concepts o WHERE o.owner_id=a.owner_id AND o.concept_id=a.concept_id
                  AND o.result_id<>a.result_id) THEN c.normalized_name
      ELSE c.name END,
    c.normalized_name,a.recipe_version,a.confidence
  FROM public.spaces s
  JOIN public.space_saved_items m ON (m.owner_id,m.space_id)=(s.owner_id,s.id)
  JOIN public.saved_items i ON (i.owner_id,i.id)=(m.owner_id,m.item_id)
  LEFT JOIN public.space_item_extraction_states x ON (x.owner_id,x.space_id,x.item_id)=(m.owner_id,m.space_id,m.item_id)
  LEFT JOIN public.extraction_identities e ON (e.owner_id,e.id)=(x.owner_id,x.extraction_id)
  -- The selected result: the pin, else the current one. It must be this item's own; a bad pin never falls back.
  LEFT JOIN public.extraction_results r ON (r.owner_id,r.extraction_id,r.item_id)=(x.owner_id,x.extraction_id,m.item_id)
    AND r.id=CASE x.selection_mode WHEN 'pinned' THEN x.pinned_result_id ELSE e.current_result_id END
  -- One recipe per result: the typed one once completed, otherwise V1.
  LEFT JOIN LATERAL (
    SELECT j.recipe_version FROM public.brain_concept_jobs j
    WHERE j.owner_id=r.owner_id AND j.extraction_id=r.extraction_id AND j.result_id=r.id AND j.status='completed'
      AND (j.recipe_version='brain-v1' OR j.recipe_version=p_typed_recipe)
    ORDER BY (j.recipe_version=p_typed_recipe) DESC NULLS LAST LIMIT 1) served ON true
  LEFT JOIN public.brain_result_concepts a ON a.owner_id=r.owner_id AND a.extraction_id=r.extraction_id
    AND a.result_id=r.id AND a.recipe_version=served.recipe_version
  LEFT JOIN public.brain_concepts c ON (c.owner_id,c.id)=(a.owner_id,a.concept_id)
  WHERE s.owner_id=p_owner AND (p_spaces IS NULL OR s.id=ANY(p_spaces))
$$;

DELETE FROM public.schema_migrations WHERE version='079_brain_topic_label_isolation';
DO $$
BEGIN
  IF to_regclass('public.schema_migration_artifacts') IS NOT NULL THEN
    DELETE FROM public.schema_migration_artifacts WHERE version='079_brain_topic_label_isolation';
  END IF;
END
$$;
COMMIT;
