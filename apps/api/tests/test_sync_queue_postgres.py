"""Opt-in PostgreSQL integration checks, rolled back after every test."""

import os
from uuid import uuid4

import pytest
from postgres_disposable import disposable_connection

from app.services import sync_queue


@pytest.fixture
def test_subject():
    return f"queue-test-{uuid4()}"


@pytest.fixture
def database(test_subject):
    if os.environ.get("CONTEXO_TEST_SYNC_QUEUE") != "1":
        pytest.skip("Set CONTEXO_TEST_SYNC_QUEUE=1 to run rollback-only PostgreSQL tests")
    with disposable_connection('CONTEXO_TEST_SYNC_QUEUE_DATABASE') as conn:
        with conn.cursor() as cur:
            cur.execute('SELECT EXISTS (SELECT 1 FROM provider_sync_jobs) AS occupied')
            if cur.fetchone()['occupied']:
                pytest.fail('The disposable queue database must start with an empty queue', pytrace=False)
            cur.execute("SELECT set_config('app.auth_subject', %s, true)", (test_subject,))
            cur.execute("SELECT register_current_app_user()")
        yield conn


def test_queue_deduplicates_and_reclaims_with_fencing(database, test_subject):
    user_id = test_subject
    with database.cursor() as cur:
        cur.execute("INSERT INTO connected_accounts(user_id,provider,status) VALUES (%s,'google_drive','connected') RETURNING id", (user_id,))
        account_id = cur.fetchone()["id"]
        cur.execute("INSERT INTO provider_sync_roots(connected_account_id,root_external_id) VALUES (%s,'root') RETURNING id", (account_id,))
        root_id = cur.fetchone()["id"]
    assert sync_queue.enqueue(database, root_id=root_id, user_id=user_id)
    assert not sync_queue.enqueue(database, root_id=root_id, user_id=user_id)
    first = sync_queue.claim(database)
    assert first and first["root_id"] == root_id
    assert sync_queue.enqueue(database, root_id=root_id, user_id=user_id)
    assert sync_queue.claim(database) is None
    with database.cursor() as cur:
        cur.execute("UPDATE provider_sync_jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (first["id"],))
    reclaimed = sync_queue.claim(database)
    assert reclaimed["id"] == first["id"]
    assert reclaimed["lease_token"] != first["lease_token"]
    assert not sync_queue.complete(database, job_id=first["id"], lease_token=first["lease_token"])
    assert sync_queue.lock_lease(database, job_id=reclaimed["id"], lease_token=reclaimed["lease_token"])
    assert sync_queue.complete(database, job_id=reclaimed["id"], lease_token=reclaimed["lease_token"])
    second = sync_queue.claim(database)
    assert second and second["id"] != first["id"]
    assert sync_queue.fail(database, job_id=second["id"], lease_token=second["lease_token"])
    with database.cursor() as cur:
        cur.execute("SELECT status,attempts,last_error FROM provider_sync_jobs WHERE id=%s", (second["id"],))
        assert cur.fetchone() == {"status": "pending", "attempts": 1, "last_error": "sync_failed"}


def test_queue_refuses_another_users_root(database, test_subject):
    with database.cursor() as cur:
        cur.execute("INSERT INTO connected_accounts(user_id,provider,status) VALUES (%s,'notion','connected') RETURNING id", (test_subject,))
        account_id = cur.fetchone()["id"]
        cur.execute("INSERT INTO provider_sync_roots(connected_account_id,root_external_id) VALUES (%s,'root') RETURNING id", (account_id,))
        root_id = cur.fetchone()["id"]
    assert not sync_queue.enqueue(database, root_id=root_id, user_id="another-user")
