BEGIN;

-- Telegram is a bot-based source: users link their numeric Telegram ID, then
-- add individual messages to a Space. Nothing is ingested without that step.
ALTER TABLE public.connected_accounts DROP CONSTRAINT connected_accounts_provider_check;
ALTER TABLE public.connected_accounts ADD CONSTRAINT connected_accounts_provider_check
  CHECK (provider IN ('google_drive', 'notion', 'dropbox', 'onedrive', 'telegram'));
-- One Telegram account can be linked to only one Contexo user at a time.
CREATE UNIQUE INDEX connected_accounts_telegram_active_idx ON public.connected_accounts(provider_account_id)
  WHERE provider = 'telegram' AND status = 'connected';

-- Single-use account-linking tokens; only the SHA-256 digest is stored.
CREATE TABLE public.telegram_link_tokens (
  token_digest bytea PRIMARY KEY CHECK (octet_length(token_digest) = 32),
  user_id text NOT NULL,
  owner_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL CHECK (expires_at <= created_at + interval '1 hour')
);
CREATE INDEX telegram_link_tokens_user_idx ON public.telegram_link_tokens(user_id);
CREATE TRIGGER telegram_link_tokens_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON public.telegram_link_tokens
  FOR EACH ROW EXECUTE FUNCTION public.set_owner_id_from_subject();

-- Telegram retries webhooks; each update_id is processed once.
CREATE TABLE public.telegram_updates (
  update_id bigint PRIMARY KEY,
  received_at timestamptz NOT NULL DEFAULT now()
);

-- A message the user sent the bot, waiting for an explicit Space choice.
-- The text is encrypted and wiped once the item is added or dismissed;
-- unselected candidates expire after 24 hours and are purged.
CREATE TABLE public.telegram_candidates (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id text NOT NULL,
  owner_id uuid NOT NULL REFERENCES public.app_users(id) ON DELETE CASCADE,
  telegram_user_id bigint NOT NULL,
  chat_id bigint NOT NULL,
  message_id bigint NOT NULL,
  message_date timestamptz,
  encrypted_payload text,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'added', 'dismissed', 'failed')),
  space_id uuid,
  item_id uuid,
  -- Consent record: the user confirmed this one message for this one Space.
  confirmed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  UNIQUE (owner_id, chat_id, message_id),
  CHECK (status IN ('pending', 'failed') OR encrypted_payload IS NULL)
);
CREATE INDEX telegram_candidates_expiry_idx ON public.telegram_candidates(expires_at) WHERE encrypted_payload IS NOT NULL;
CREATE TRIGGER telegram_candidates_owner_subject_trg BEFORE INSERT OR UPDATE OF user_id ON public.telegram_candidates
  FOR EACH ROW EXECUTE FUNCTION public.set_owner_id_from_subject();

ALTER TABLE public.telegram_link_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.telegram_candidates ENABLE ROW LEVEL SECURITY;
CREATE POLICY telegram_link_tokens_api_owner ON public.telegram_link_tokens TO contexo_api
  USING (owner_id = public.app_current_owner_id()) WITH CHECK (owner_id = public.app_current_owner_id());
CREATE POLICY telegram_candidates_api_owner ON public.telegram_candidates TO contexo_api
  USING (owner_id = public.app_current_owner_id()) WITH CHECK (owner_id = public.app_current_owner_id());
GRANT SELECT, INSERT, DELETE ON public.telegram_link_tokens TO contexo_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.telegram_candidates TO contexo_api;

-- Webhook requests carry no user JWT. After the webhook secret is verified,
-- these resolve the Contexo subject so the API can act as that user under RLS.
CREATE FUNCTION public.consume_telegram_link_token(p_digest bytea)
RETURNS TABLE(user_id text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  DELETE FROM public.telegram_link_tokens t
  WHERE t.token_digest = p_digest AND t.expires_at > clock_timestamp()
  RETURNING t.user_id;
$$;
CREATE FUNCTION public.resolve_telegram_subject(p_telegram_user_id text)
RETURNS TABLE(user_id text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
  SELECT c.user_id FROM public.connected_accounts c
  WHERE c.provider = 'telegram' AND c.status = 'connected' AND c.provider_account_id = p_telegram_user_id;
$$;
-- Returns true the first time an update_id is seen; also purges stale rows.
CREATE FUNCTION public.record_telegram_update(p_update_id bigint)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE inserted integer;
BEGIN
  DELETE FROM public.telegram_updates WHERE received_at < now() - interval '7 days';
  DELETE FROM public.telegram_candidates WHERE expires_at < now() AND status IN ('pending', 'failed');
  INSERT INTO public.telegram_updates(update_id) VALUES (p_update_id) ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS inserted = ROW_COUNT;
  RETURN inserted > 0;
END
$$;
REVOKE ALL ON FUNCTION public.consume_telegram_link_token(bytea), public.resolve_telegram_subject(text),
  public.record_telegram_update(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.consume_telegram_link_token(bytea), public.resolve_telegram_subject(text),
  public.record_telegram_update(bigint) TO contexo_api;

INSERT INTO public.schema_migrations(version) VALUES ('073_telegram');
COMMIT;
