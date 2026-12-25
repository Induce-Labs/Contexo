"""Verify migration 074 on a disposable database. Every write is rolled back.

Set CONTEXO_VERIFY_DATABASE to the disposable DSN (the database owner role) and
CONTEXO_VERIFY_ENDPOINT to the first label of its host, to confirm the target.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb

ENV = Path(__file__).resolve().parents[1] / ".env"
SPAN = {"locator": {"kind": "paragraph"}, "offset": 0, "length": 4, "sha256": "a" * 64}


def endpoint(dsn: str) -> str:
    return conninfo_to_dict(dsn).get("host", "").split(".")[0].replace("-pooler", "")


def target() -> str:
    dsn = os.environ.get("CONTEXO_VERIFY_DATABASE", "")
    app = {endpoint(v) for k, v in dotenv_values(ENV).items() if v and k.startswith("DATABASE_")}
    if not dsn or endpoint(dsn) != os.environ.get("CONTEXO_VERIFY_ENDPOINT") or endpoint(dsn) in app:
        sys.exit("Refusing: set a confirmed disposable target that is not an application database")
    return dsn


failures: list[str] = []


def check(conn, name: str, sql: str, params=(), *, rejected: bool = False, setup=()) -> None:
    error = None
    try:
        with conn.transaction(force_rollback=True):
            for statement, values in setup:
                conn.execute(statement, values)
            conn.execute(sql, params)
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
    except (psycopg.errors.IntegrityError, psycopg.errors.RaiseException) as exc:
        error = exc.diag.constraint_name or type(exc).__name__
    ok = bool(error) == rejected
    if not ok:
        failures.append(name)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{error}]" if error else ""))


def main() -> None:
    with psycopg.connect(target(), autocommit=True) as conn, conn.transaction(force_rollback=True):
        one = lambda sql, *p: conn.execute(sql, p).fetchone()
        owner, other_owner = (r[0] for r in conn.execute(
            "SELECT owner_id FROM brain_concepts GROUP BY owner_id UNION ALL "
            "SELECT id FROM app_users WHERE id NOT IN (SELECT owner_id FROM brain_concepts) LIMIT 2").fetchall())

        # Typed identity
        insert = "INSERT INTO brain_concepts(owner_id,kind,name,normalized_name,description) VALUES(%s,%s,'Zed','zz verify','')"
        same = [(insert, (owner, "untyped")), (insert, (owner, "concept"))]
        check(conn, "same label coexists across kinds", insert, (owner, "entity"), setup=same)
        # From 077 only untyped names are unique: typed identities are joined by decisions, never by name.
        named = bool(one("SELECT 1 FROM schema_migrations WHERE version='077_brain_identity_writers'"))
        check(conn, "duplicate untyped name rejected", insert, (owner, "untyped"), setup=same, rejected=True)
        check(conn, "duplicate typed name follows 077", insert, (owner, "concept"), setup=same, rejected=not named)
        check(conn, "unknown kind rejected", insert, (owner, "topic"), rejected=True)
        check(conn, "same label allowed for another owner", insert, (other_owner, "concept"), setup=same)

        # Cross-owner link
        link = one("SELECT owner_id,extraction_id,result_id,concept_id FROM brain_result_concepts LIMIT 1")
        foreign = one("INSERT INTO brain_concepts(owner_id,name,normalized_name,description) VALUES(%s,'X','zz foreign','') RETURNING id",
                      other_owner if other_owner != link[0] else owner)[0]
        add = ("INSERT INTO brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,confidence,evidence)"
               " VALUES(%s,%s,%s,%s,'zz-verify',0.9,%s)")
        check(conn, "association to another owner's concept rejected", add, (*link[:3], foreign, Jsonb(SPAN)), rejected=True)

        # Evidence envelope
        v2 = {"version": 2, "resolver": "r1", "contributors": [{"label": "Zed", "spans": [SPAN]}]}
        for name, evidence, bad in (
                ("legacy evidence accepted", SPAN, False), ("version 2 evidence accepted", v2, False),
                ("empty evidence rejected", {}, True),
                ("empty contributors rejected", {**v2, "contributors": []}, True),
                ("malformed digest rejected", {**SPAN, "sha256": "nope"}, True),
                ("fractional offset rejected", {**SPAN, "offset": 0.5}, True),
                ("unknown version rejected", {**v2, "version": 3}, True)):
            check(conn, name, add, (*link, Jsonb(evidence)), rejected=bad)

        # Pin integrity
        s = one("""SELECT s.space_id,s.item_id,r.extraction_id,r.content_version_id,r.id
                   FROM space_item_extraction_states s JOIN extraction_results r
                     ON (r.owner_id,r.item_id,r.extraction_id)=(s.owner_id,s.item_id,s.extraction_id) LIMIT 1""")
        space, item, extraction, version, result = s
        other = one("""SELECT extraction_id,content_version_id,id,owner_id FROM extraction_results
                       WHERE item_id<>%s ORDER BY (owner_id=(SELECT owner_id FROM space_saved_items
                       WHERE space_id=%s AND item_id=%s)) DESC LIMIT 1""", item, space, item)
        pin = ("UPDATE space_item_extraction_states SET selection_mode=%s,extraction_id=%s,pinned_extraction_id=%s,"
               "pinned_content_version_id=%s,pinned_result_id=%s WHERE space_id=%s AND item_id=%s")
        good = ("pinned", extraction, extraction, version, result, space, item)
        check(conn, "valid pin accepted", pin, good)
        check(conn, "unpin accepted", pin, ("follow_latest", extraction, None, None, None, space, item), setup=[(pin, good)])
        check(conn, "pinned without a result rejected", pin, ("pinned", extraction, None, None, None, space, item), rejected=True)
        check(conn, "stray pin while following latest rejected", pin, ("follow_latest", *good[1:]), rejected=True)
        check(conn, "pin of another item's result rejected", pin,
              ("pinned", other[0], other[0], other[1], other[2], space, item), rejected=True)
        check(conn, "pin with wrong content version rejected", pin,
              ("pinned", extraction, extraction, other[1], result, space, item), rejected=True)
        check(conn, "effective extraction differing from pin rejected", pin,
              ("pinned", other[0], extraction, version, result, space, item), rejected=True)
        foreign_extraction = one("""SELECT id FROM extraction_identities WHERE owner_id<>
            (SELECT owner_id FROM space_saved_items WHERE space_id=%s AND item_id=%s) LIMIT 1""", space, item)[0]
        check(conn, "another owner's extraction rejected", pin,
              ("follow_latest", foreign_extraction, None, None, None, space, item), rejected=True)

        # V1 worker write path still resolves existing identities
        with conn.transaction(force_rollback=True):
            # Claiming needs consent, eligibility and a budget (081). All of it is rolled back.
            conn.execute("""UPDATE brain_settings SET processing_enabled=true,model='verify',input_usd_per_mtok=1,
                            output_usd_per_mtok=1,user_daily_limit_usd=1,global_daily_limit_usd=1""")
            conn.execute("""INSERT INTO brain_consents(owner_id,granted,policy_version)
                            SELECT DISTINCT j.owner_id,true,s.policy_version FROM brain_concept_jobs j,brain_settings s
                            ON CONFLICT(owner_id) DO UPDATE SET granted=true""")
            conn.execute("""INSERT INTO brain_user_controls(owner_id,eligible)
                            SELECT DISTINCT owner_id,true FROM brain_concept_jobs
                            ON CONFLICT(owner_id) DO UPDATE SET eligible=true""")
            conn.execute("""UPDATE brain_concept_jobs j SET consent_id=c.grant_id FROM brain_consents c
                            WHERE c.owner_id=j.owner_id AND j.status='pending'""")
            job = one("SELECT job_id,generation,capability FROM extraction_lease.claim_brain()")
            job_owner = one("SELECT owner_id FROM brain_concept_jobs WHERE id=%s", job[0])[0]
            # An identity that already exists for this owner must be reused, not duplicated.
            existing = one("""INSERT INTO brain_concepts(owner_id,name,normalized_name,description)
                              VALUES(%s,'Zed','zz v1','') RETURNING id""", job_owner)[0]
            count = lambda: one("SELECT count(*) FROM brain_concepts")[0]
            before = count()
            payload = [{"name": "Zed", "normalized_name": "zz v1", "description": "", "confidence": 0.7, "evidence": SPAN}]
            reservation = one("SELECT spend_id FROM extraction_lease.brain_authorize(%s,%s,%s,1000)", *job)[0]
            conn.execute("SELECT extraction_lease.brain_settle(%s,%s,'billed',0,0,0)", (reservation, job[2]))
            conn.execute("SELECT extraction_lease.finish_brain(%s,%s,%s,'verify',%s)", (*job, json.dumps(payload)))
            status = one("SELECT status FROM brain_concept_jobs WHERE id=%s", job[0])[0]
            linked = one("SELECT concept_id FROM brain_result_concepts WHERE concept_id=%s AND owner_id=%s", existing, job_owner)
            ok = status == "completed" and count() == before and linked is not None
            print(("PASS " if ok else "FAIL ") + "V1 claim and finish reuses the existing identity")
            if not ok:
                failures.append("V1 finish")

    print(f"{len(failures)} failure(s)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
