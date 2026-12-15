from contextlib import contextmanager
from types import SimpleNamespace

from app.api.routes import cloud_imports, import_jobs


class FakeCursor:
    def __init__(self, state): self.state = state; self.result = None
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params=()):
        if "SET status='running'" in sql:
            self.state['status'] = 'running'; self.result = self.state.copy()
        elif 'RETURNING cancel_requested' in sql: self.result = {'cancel_requested': self.state['cancel_requested']}
        elif 'SET payload=' in sql:
            self.state['payload'] = params[0].obj.copy()
            self.state['progress'] = params[1].obj.copy()
        elif 'SET status=CASE' in sql:
            self.state['status'] = 'cancelled' if self.state['cancel_requested'] else 'completed'
    def fetchone(self): return self.result

class FakeConnection:
    def __init__(self, state): self.state = state
    def cursor(self): return FakeCursor(self.state)
    def commit(self): pass


def test_worker_saves_progress_for_drive_folder(monkeypatch):
    state = {'user_id': 'owner', 'status': 'queued', 'provider': 'google_drive', 'cancel_requested': False,
             'payload': [{'id': 'folder', 'type': 'folder'}],
             'progress': {'done': 0, 'total': 1, 'imported': 0, 'skipped': 0, 'failed': []}}
    @contextmanager
    def connection(): yield FakeConnection(state)
    monkeypatch.setattr(import_jobs, 'get_connection', connection)
    monkeypatch.setattr(import_jobs, 'get_worker_connection', connection)
    monkeypatch.setattr(cloud_imports, 'expand_drive_folders', lambda payload, user: {'items': [{'id': 'one'}, {'id': 'two'}]})
    seen = []
    def save(payload, user):
        seen.append((payload.file_ids, payload.folder_id, user.user_id))
        return {'imported': len(payload.file_ids), 'skipped': 0, 'failed': []}
    monkeypatch.setattr(cloud_imports, 'import_drive_files', save)
    import_jobs._run('job')
    assert seen == [(['one', 'two'], 'folder', 'owner')]
    assert state['status'] == 'completed'
    assert state['progress']['done'] == state['progress']['total'] == 3
    assert state['progress']['imported'] == 2


def test_cancelled_job_does_not_import(monkeypatch):
    state = {'user_id': 'owner', 'status': 'queued', 'provider': 'google_drive', 'cancel_requested': True,
             'payload': [{'id': 'one', 'type': 'file'}],
             'progress': {'done': 0, 'total': 1, 'imported': 0, 'skipped': 0, 'failed': []}}
    @contextmanager
    def connection(): yield FakeConnection(state)
    monkeypatch.setattr(import_jobs, 'get_connection', connection)
    monkeypatch.setattr(import_jobs, 'get_worker_connection', connection)
    monkeypatch.setattr(cloud_imports, 'import_drive_files', lambda *args: (_ for _ in ()).throw(AssertionError('cancelled job imported')))
    import_jobs._run('job')
    assert state['status'] == 'cancelled'
    assert state['progress']['done'] == 0


def test_cancel_check_is_sticky_and_throttled(monkeypatch):
    calls = []
    monkeypatch.setattr(import_jobs, '_cancel_requested', lambda job_id: calls.append(job_id) or len(calls) > 1)
    check = import_jobs._cancel_checker('job')
    check(); check()  # second call is throttled, no DB read
    assert calls == ['job']
    monkeypatch.setattr(import_jobs.time, 'monotonic', lambda: 10**9)
    import pytest
    with pytest.raises(import_jobs.ImportCancelled): check()
    with pytest.raises(import_jobs.ImportCancelled): check()  # sticky without another DB read
    assert len(calls) == 2




def test_notion_job_counts_refreshed_pages_as_already_saved(monkeypatch):
    from app.api.routes import notion
    state = {'user_id': 'owner', 'status': 'queued', 'provider': 'notion', 'cancel_requested': False,
             'payload': [{'id': 'page', 'type': 'page'}],
             'progress': {'done': 0, 'total': 1, 'imported': 0, 'skipped': 0, 'failed': []}}
    @contextmanager
    def connection(): yield FakeConnection(state)
    monkeypatch.setattr(import_jobs, 'get_connection', connection)
    monkeypatch.setattr(import_jobs, 'get_worker_connection', connection)
    monkeypatch.setattr(notion, 'notion_import', lambda payload, user: {'results': [{'ok': True, 'count': 1, 'refreshed': 1, 'warnings': []}]})
    import_jobs._run('job')
    assert state['progress']['imported'] == 1 and state['progress']['skipped'] == 1


def test_picked_drive_files_go_into_their_folder(monkeypatch):
    state = {'user_id': 'owner', 'status': 'queued', 'provider': 'google_drive', 'cancel_requested': False,
             'payload': [{'id': 'img1', 'type': 'file'}, {'id': 'loose', 'type': 'file'}],
             'progress': {'done': 0, 'total': 2, 'imported': 0, 'skipped': 0, 'failed': []}}
    @contextmanager
    def connection(): yield FakeConnection(state)
    monkeypatch.setattr(import_jobs, 'get_connection', connection)
    monkeypatch.setattr(import_jobs, 'get_worker_connection', connection)
    monkeypatch.setattr(cloud_imports, 'drive_parent_folder', lambda file_id, user: 'folder1' if file_id == 'img1' else None)
    seen = []
    monkeypatch.setattr(cloud_imports, 'import_drive_files', lambda payload, user: seen.append((payload.file_ids, payload.folder_id)) or {'imported': 1, 'skipped': 0, 'failed': []})
    from app.services import sync_suggestions
    monkeypatch.setattr(sync_suggestions, 'baseline_after_import', lambda *a: None)
    import_jobs._run('job')
    assert sorted(seen, key=str) == sorted([(['img1'], 'folder1'), (['loose'], None)], key=str)
