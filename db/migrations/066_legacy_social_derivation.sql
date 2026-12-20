BEGIN;

SET LOCAL ROLE contexo_lease_owner;

CREATE OR REPLACE FUNCTION extraction_lease.hierarchical_derivation_input(p_job uuid,p_generation bigint,p_capability bytea)
RETURNS TABLE(stage text,source_text text,document jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE j public.content_derivation_jobs;
BEGIN
  j:=extraction_lease.lock_derivation(p_job,p_generation,p_capability);
  RETURN QUERY SELECT j.stage,
    CASE WHEN j.chunk_set_id IS NULL THEN coalesce(nullif(r.extracted_text,''),r.data#>>'{data,markdown}',r.data->>'markdown') END,
    CASE WHEN j.chunk_set_id IS NULL THEN coalesce(r.normalized_content,
      jsonb_build_object('source',jsonb_build_object('type',e.extraction_type,'metadata',
        coalesce((r.data->'normalized_social')-'posts'::text,
          CASE WHEN e.extraction_type='social_profile' THEN jsonb_build_object(
            'profile',jsonb_strip_nulls(jsonb_build_object(
              'id',r.data#>'{profile,data,id}',
              'name',coalesce(r.data#>>'{profile,data,displayName}',r.data#>>'{profile,data,name}',r.data#>>'{profile,data,fullName}'),
              'handle',coalesce(r.data#>>'{profile,data,username}',r.data#>>'{profile,data,handle}'))),
            'bio',coalesce(r.data#>>'{profile,data,bio}',r.data#>>'{profile,data,about}',r.data#>>'{profile,data,description}',r.data#>>'{profile,data,headline}'))
          END,'{}'::jsonb)),
        'blocks',CASE WHEN jsonb_typeof(r.data->'content')='array' THEN (
          SELECT jsonb_agg(jsonb_build_object('ordinal',n,'kind',coalesce(b->>'type','paragraph'),
            'origin',coalesce(b->>'origin','extracted'),'text',b->>'text','structure',b-'text'::text) ORDER BY n)
          FROM jsonb_array_elements(r.data->'content') WITH ORDINALITY AS x(b,n))
        WHEN jsonb_typeof(r.data#>'{normalized_social,posts}')='array' THEN (
          SELECT jsonb_agg(jsonb_build_object('ordinal',n,'kind','post','origin','extracted','text',b->>'text',
            'structure',b-'text'::text-'transcript'::text,
            'transcript',jsonb_build_object('value',b->'transcript')) ORDER BY n)
          FROM jsonb_array_elements(r.data#>'{normalized_social,posts}') WITH ORDINALITY AS x(b,n))
        WHEN e.extraction_type IN ('social_profile','social_post') THEN (
          SELECT jsonb_agg(jsonb_build_object('ordinal',n,'kind','post','origin','extracted',
            'text',coalesce(b->>'text',b->>'fullText',b->>'caption',b->>'description',
              b#>>'{content,text}',b#>>'{commentary,text}',b->>'altText'),
            'structure',jsonb_strip_nulls(jsonb_build_object('id',coalesce(b->>'id',b->>'shortcode'),
              'url',coalesce(b->>'url',b->>'postUrl',b->>'tweetUrl',b->>'publicationUrl',
                CASE WHEN e.extraction_type='social_post' THEN e.source_url
                     WHEN b->>'shortcode' IS NOT NULL THEN 'https://www.instagram.com/p/'||(b->>'shortcode')||'/' END),
              'published_at',coalesce(b->'publishedAt',b->'postedAt',b->'createdAt',b->'createdUtc'))),
            'transcript',jsonb_build_object('value',coalesce(b->'transcript',
              CASE WHEN e.extraction_type='social_post' THEN r.data->'transcript' END))) ORDER BY n)
          FROM jsonb_array_elements(CASE
            WHEN e.extraction_type='social_profile' AND jsonb_typeof(r.data#>'{posts,data}')='array'
              THEN r.data#>'{posts,data}'
            WHEN e.extraction_type='social_post' AND jsonb_typeof(r.data->'data')='object'
              THEN jsonb_build_array(r.data->'data')
            ELSE '[]'::jsonb END) WITH ORDINALITY AS x(b,n))
        END)) END
  FROM public.extraction_results r JOIN public.extraction_identities e
    ON (e.owner_id,e.id)=(r.owner_id,r.extraction_id)
  WHERE (r.owner_id,r.id)=(j.owner_id,j.result_id);
END
$$;

RESET ROLE;
INSERT INTO public.schema_migrations(version) VALUES ('066_legacy_social_derivation');
COMMIT;
