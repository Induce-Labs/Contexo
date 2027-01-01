"""Two saves, or two first visits to a folder, at the same moment.

Needs the throwaway database described in test_item_deletion_workers.py.
"""
from __future__ import annotations

import threading
import time
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from app.core.errors import ConflictError
from app.services import folders, items
from test_item_deletion_workers import env, isolated, pytestmark, user  # noqa: F401  (fixtures)


@pytest.fixture()
def connect(user):  # noqa: F811
    from verify_brain_persistence import target
    opened = []

    def open_connection():
        conn = psycopg.connect(target(), row_factory=dict_row)
        conn.execute("SELECT set_config('app.auth_subject', %s, false)", (user.subject,))
        conn.execute("SET lock_timeout = '3s'")
        conn.commit()
        opened.append(conn)
        return conn

    yield open_connection
    for conn in opened:
        conn.close()


def while_open(first, second, action):
    """Run action on second while first has not committed. Returns whether it waited, and its outcome."""
    outcome = []

    def run():
        try:
            outcome.append(action(second))
            second.commit()
        except Exception as error:
            outcome.append(error)

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.5)
    waited = thread.is_alive()
    first.commit()
    thread.join(10)
    return waited, outcome[0]


@pytest.mark.parametrize("kind", ["link", "text"])
def test_same_content_saved_twice_at_once_is_one_item(user, connect, kind):  # noqa: F811
    marker = uuid4().hex
    content = ({"source_url": f"https://example.test/{marker}"} if kind == "link" else
               {"source_url": None, "extracted_text": f"Synthetic note {marker}", "content_type_hint": "text"})

    def save(conn):
        return items.create_item_for_user(conn, user_id=user.subject, title="Synthetic", **content)

    first, second = connect(), connect()
    save(first)
    waited, outcome = while_open(first, second, save)
    assert waited and isinstance(outcome, ConflictError), outcome


def test_open_save_does_not_block_a_different_one(user, connect):  # noqa: F811
    first, second = connect(), connect()
    items.create_item_for_user(first, user_id=user.subject, title="Imported", source_url=f"https://example.test/{uuid4().hex}")
    items.create_item_for_user(second, user_id=user.subject, title="Saved", source_url=f"https://example.test/{uuid4().hex}")
    second.commit()
    first.commit()


def test_two_first_visits_create_one_general_folder(user, connect):  # noqa: F811
    def visit(conn):
        return folders.ensure_texts_general_folder_for_user(conn, user_id=user.subject)

    first, second = connect(), connect()
    created = visit(first)
    waited, outcome = while_open(first, second, visit)
    assert waited and outcome["id"] == created["id"], outcome
