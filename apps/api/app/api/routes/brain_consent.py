"""A user's own choice about Brain processing. Served whether or not the graph is switched on."""
from __future__ import annotations

from contextlib import contextmanager

import psycopg
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection
from app.core.errors import AppError, ConflictError, NotFoundError

router = APIRouter(prefix="/brain/consent", tags=["brain"])


class ConsentChange(BaseModel):
    granted: bool
    # The policy the user was shown.
    policy_version: str = Field(min_length=1, max_length=60)


@contextmanager
def _connection():
    try:
        with get_connection() as conn:
            yield conn
    except psycopg.errors.UndefinedTable:
        raise AppError("Brain processing is not available yet", code="brain_unavailable", status_code=503)


def _owner(conn, subject):
    row = conn.execute("SELECT id FROM app_users WHERE auth_subject=%s", (subject,)).fetchone()
    if row is None:
        raise NotFoundError("Not found")
    return row["id"]


# Job states and reason codes as the user sees them. Cancelled jobs are not shown.
STATES = {"pending": "waiting", "running": "processing", "completed": "done", "skipped": "skipped", "dead": "stopped"}


def _status(conn, owner):
    row = conn.execute(
        "SELECT s.policy_version,s.processing_enabled,s.model,s.require_zdr,c.granted,c.policy_version AS accepted,"
        "c.updated_at,coalesce(u.eligible,false) AS eligible FROM brain_settings s "
        "LEFT JOIN brain_consents c ON c.owner_id=%s LEFT JOIN brain_user_controls u ON u.owner_id=%s",
        (owner, owner)).fetchone()
    granted, current = bool(row["granted"]), row["accepted"] == row["policy_version"]
    counts = dict.fromkeys(STATES.values(), 0)
    reasons: dict[str, int] = {}
    for job in conn.execute(
            "SELECT status,last_error,count(*) AS n FROM brain_concept_jobs "
            "WHERE owner_id=%s AND recipe_version='brain-v1' GROUP BY status,last_error", (owner,)).fetchall():
        if job["status"] not in STATES:
            continue
        counts[STATES[job["status"]]] += job["n"]
        if job["last_error"]:
            reasons[job["last_error"]] = reasons.get(job["last_error"], 0) + job["n"]
    return {"granted": granted and current, "policy_version": row["policy_version"],
            "needs_renewal": granted and not current,
            "consented_at": row["updated_at"].isoformat() if granted and current else None,
            "processing_enabled": row["processing_enabled"], "eligible": row["eligible"],
            "provider": "OpenRouter", "model": row["model"], "zero_retention_required": row["require_zdr"],
            "items": counts, "reasons": reasons}


@router.get("")
def read(user: AuthenticatedUser = Depends(get_current_user)):
    with _connection() as conn:
        return _status(conn, _owner(conn, user.user_id))


@router.put("")
def change(payload: ConsentChange, user: AuthenticatedUser = Depends(get_current_user)):
    with _connection() as conn:
        owner = _owner(conn, user.user_id)
        # Withdrawal is accepted whatever policy the caller last saw.
        current = _status(conn, owner)["policy_version"]
        if payload.granted and payload.policy_version != current:
            raise ConflictError("The Brain policy has changed; review it before agreeing")
        conn.execute(
            "INSERT INTO brain_consents(owner_id,granted,policy_version) VALUES(%s,%s,%s) "
            "ON CONFLICT(owner_id) DO UPDATE SET granted=EXCLUDED.granted,policy_version=EXCLUDED.policy_version",
            (owner, payload.granted, current))
        return _status(conn, owner)
