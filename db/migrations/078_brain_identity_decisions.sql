BEGIN;

-- Recorded same/different decisions between identities. The API may only read them.
-- Requires 074. Rollback: db/rollbacks/078_brain_identity_decisions.sql

CREATE TABLE public.brain_identity_decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL,
  left_id uuid NOT NULL,
  right_id uuid NOT NULL,
  decision text NOT NULL CHECK(decision IN ('same','different')),
  decided_by text NOT NULL CHECK(decided_by IN ('user','resolver','fixture')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  revoked_at timestamptz,
  CHECK(left_id<right_id),
  FOREIGN KEY(owner_id,left_id) REFERENCES public.brain_concepts(owner_id,id) ON DELETE RESTRICT,
  FOREIGN KEY(owner_id,right_id) REFERENCES public.brain_concepts(owner_id,id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX brain_identity_decisions_active_key ON public.brain_identity_decisions(owner_id,left_id,right_id)
  WHERE revoked_at IS NULL;
ALTER TABLE public.brain_identity_decisions ENABLE ROW LEVEL SECURITY;
CREATE POLICY brain_identity_decisions_owner ON public.brain_identity_decisions FOR SELECT TO contexo_api
  USING(owner_id=public.app_current_owner_id());
REVOKE ALL ON public.brain_identity_decisions FROM PUBLIC;
GRANT SELECT ON public.brain_identity_decisions TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('078_brain_identity_decisions');
COMMIT;
