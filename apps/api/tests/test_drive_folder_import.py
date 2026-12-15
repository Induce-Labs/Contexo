from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.api.routes import cloud_imports
from app.core.errors import AppError


@contextmanager
def connection():
    yield object()


def test_folder_import_requires_read_access(monkeypatch):
    monkeypatch.setattr(cloud_imports, '_direct_account', lambda *_: {'id': 'account'})
    monkeypatch.setattr(cloud_imports, 'get_connection', connection)
    monkeypatch.setattr(cloud_imports.connections_service, 'get_provider_credentials_for_user', lambda *a, **kw: {'scope': 'https://www.googleapis.com/auth/drive.file'})
    with pytest.raises(AppError) as error:
        cloud_imports.expand_drive_folders(cloud_imports.ExpandDriveFolders(folder_ids=['folder']), SimpleNamespace(user_id='user'))
    assert error.value.code == 'drive_folder_permission_required'


def test_folder_import_lists_nested_files(monkeypatch):
    monkeypatch.setattr(cloud_imports, '_direct_account', lambda *_: {'id': 'account'})
    monkeypatch.setattr(cloud_imports, 'get_connection', connection)
    monkeypatch.setattr(cloud_imports.connections_service, 'get_provider_credentials_for_user', lambda *a, **kw: {'scope': 'https://www.googleapis.com/auth/drive.readonly'})
    monkeypatch.setattr(cloud_imports, '_drive_headers', lambda *_: {})
    def drive(path, headers, params):
        if path.startswith('files/'):
            return {'id': path.split('/')[1], 'mimeType': 'application/vnd.google-apps.folder'}
        if "'root' in parents" in params['q']:
            return {'files': [{'id': 'sub', 'mimeType': 'application/vnd.google-apps.folder'}]}
        return {'files': [{'id': 'file', 'name': 'Document', 'mimeType': 'application/pdf'}]}
    monkeypatch.setattr(cloud_imports, '_drive_json', drive)
    result = cloud_imports.expand_drive_folders(cloud_imports.ExpandDriveFolders(folder_ids=['root']), SimpleNamespace(user_id='user'))
    assert result['items'] == [{'id': 'file', 'name': 'Document', 'mime_type': 'application/pdf', 'size': None}]


def test_import_processes_files_concurrently(monkeypatch):
    from threading import Barrier
    barrier = Barrier(2, timeout=3)
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): barrier.wait()
        def fetchone(self): return {'id': 'saved'}
    class Conn:
        def cursor(self): return Cursor()
    @contextmanager
    def db():
        yield Conn()
    monkeypatch.setattr(cloud_imports, '_drive_headers', lambda *_: {})
    monkeypatch.setattr(cloud_imports, 'get_connection', db)
    result = cloud_imports.import_drive_files(cloud_imports.ImportDriveFiles(file_ids=['first', 'second']), SimpleNamespace(user_id='user'))
    assert result == {'imported': 0, 'skipped': 2, 'failed': []}
