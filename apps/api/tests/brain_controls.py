"""Synthetic operator and user choices, for throwaway databases only."""


def reset(admin):
    """Back to how migration 081 leaves things: everything off and nothing spent."""
    admin.execute("UPDATE brain_settings SET processing_enabled=false,policy_version='brain-consent-1',model=NULL,"
                  "input_usd_per_mtok=NULL,output_usd_per_mtok=NULL,max_input_bytes=120000,max_output_tokens=2000,"
                  "require_zdr=true,user_daily_limit_usd=0,global_daily_limit_usd=0")
    admin.execute("DELETE FROM brain_spend")
    admin.execute("DELETE FROM brain_user_controls")


def switch_on(admin, *, user_limit=100, global_limit=100):
    admin.execute("UPDATE brain_settings SET processing_enabled=true,model='synthetic/model',input_usd_per_mtok=1,"
                  "output_usd_per_mtok=1,user_daily_limit_usd=%s,global_daily_limit_usd=%s", (user_limit, global_limit))


def allow(admin, owner_id):
    admin.execute("INSERT INTO brain_user_controls(owner_id,eligible) VALUES(%s,true) "
                  "ON CONFLICT(owner_id) DO UPDATE SET eligible=true", (owner_id,))


def consent(admin, owner_id, granted=True):
    admin.execute("INSERT INTO brain_consents(owner_id,granted,policy_version) "
                  "SELECT %s,%s,policy_version FROM brain_settings ON CONFLICT(owner_id) DO UPDATE "
                  "SET granted=EXCLUDED.granted,policy_version=EXCLUDED.policy_version", (owner_id, granted))
