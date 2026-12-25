from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.errors import NotFoundError
from app.services import brain


def test_membership_nodes_do_not_require_extraction(monkeypatch):
    space, item = uuid4(), uuid4()
    monkeypatch.setattr(brain, '_space', lambda *args: {'name': 'Research'})
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = {'total': 2}
    conn.execute.return_value.fetchall.return_value = [{'id': item, 'label': 'PDF', 'processing_status': 'not_started'}]
    result = brain.graph(conn, space, 'owner', limit=1, q='PDF')
    assert result['nodes'][0]['id'] == f'item:{item}'
    assert result['nodes'][0]['processing_status'] == 'not_started'
    assert result['edges'] == []
    assert result['metadata']['next_offset'] == 1
    statement, params = conn.execute.call_args.args
    assert 'LEFT JOIN space_item_extraction_states' in statement
    assert 's.id=%s AND s.user_id=%s' in statement
    assert params == (space, 'owner', 'PDF', 1, 0)


def test_missing_space_short_circuits_graph(monkeypatch):
    def deny(*args):
        raise NotFoundError('Space not found')
    monkeypatch.setattr(brain, '_space', deny)
    conn = Mock()
    with pytest.raises(NotFoundError):
        brain.graph(conn, uuid4(), 'owner', limit=10)
    conn.execute.assert_not_called()


def test_details_require_space_membership(monkeypatch):
    monkeypatch.setattr(brain, '_space', lambda *args: {'name': 'Research'})
    conn = Mock()
    conn.execute.return_value.fetchone.return_value = None
    space, item = uuid4(), uuid4()
    with pytest.raises(NotFoundError):
        brain.details(conn, space, 'owner', f'item:{item}')
    sql, params = conn.execute.call_args.args
    assert 'JOIN space_saved_items' in sql
    assert 'i.id=%s' in sql
    assert params == (space, 'owner', item)
