from uuid import uuid4
from types import SimpleNamespace
from app.api.routes import notion
import httpx
from contextlib import contextmanager

def test_search_pages_and_databases(monkeypatch):
    page, db, source = (str(uuid4()) for _ in range(3))
    monkeypatch.setattr(notion, '_headers', lambda user: {})
    monkeypatch.setattr(notion, '_mark_imported', lambda user, items: items)
    monkeypatch.setattr(notion, '_request', lambda *a, **k: {'results': [{'object':'page','id':page,'properties':{}}, {'object':'database','id':db,'title':[]}, {'object':'data_source','id':source,'parent':{'database_id':db},'title':[]}], 'has_more':False})
    result = notion.notion_items(query='', cursor=None, user=SimpleNamespace(user_id='user'))
    assert {(x['id'], x['type']) for x in result['items']} == {(page,'page'), (db,'database')}

def test_import_page_and_database(monkeypatch):
    page, db, source = (str(uuid4()) for _ in range(3))
    monkeypatch.setattr(notion, '_headers', lambda user: {'owner':user})
    monkeypatch.setattr(notion, '_request', lambda headers, method, path, **kw: {'title':[], 'data_sources':[{'id':source}]})
    monkeypatch.setattr(notion, '_pages', lambda headers, path, method='GET', body=None: [{'object':'page', 'id':page}])
    monkeypatch.setattr(notion, '_snapshot', lambda headers, item_id, parent, seen, **k: ([{'id':item_id}], []))
    monkeypatch.setattr(notion, '_walk', lambda headers, roots, seen, strict_roots, **k: ([{'id': root[0]} for root in roots], []))
    saved = []
    monkeypatch.setattr(notion, '_save', lambda owner, snapshots, warnings, database=None, **k: saved.append((owner, snapshots, database)) or (len(snapshots), 0))
    result = notion.notion_import(notion.ImportRequest(items=[{'id':page,'type':'page'}, {'id':db,'type':'database'}]), user=SimpleNamespace(user_id='user'))
    assert all(r['ok'] and r['count'] == 1 for r in result['results'])
    assert saved[0][0] == 'user' and saved[0][2] is None
    assert saved[1][0] == 'user' and saved[1][2]['id'] == db


def test_direct_request_refreshes_once_and_sends_only_provider_headers(monkeypatch):
    class Conn:
        def commit(self): pass
    @contextmanager
    def connection():
        yield Conn()
    monkeypatch.setattr(notion, 'get_connection', connection)
    monkeypatch.setattr(notion.notion_oauth, 'refresh', lambda conn, **kw: 'new-token')
    calls = []
    def request(method, url, **kwargs):
        calls.append((url, kwargs['headers']))
        status = 401 if len(calls) == 1 else 200
        return httpx.Response(status, json={'results': []}, request=httpx.Request(method, url))
    monkeypatch.setattr(notion._http_client, 'request', request)
    headers = notion._DirectHeaders('old-token', user_id='owner', connection_id=uuid4())
    assert notion._request(headers, 'POST', 'search', body={}) == {'results': []}
    assert all(url == 'https://api.notion.com/v1/search' for url, _ in calls)
    assert calls[1][1]['Authorization'] == 'Bearer new-token'
    assert set(calls[1][1]) == {'Authorization', 'Notion-Version'}


def test_snapshot_fetches_sibling_pages_concurrently_and_keeps_hierarchy(monkeypatch):
    from threading import Barrier
    root, first, second = [str(uuid4()) for _ in range(3)]
    barrier = Barrier(2, timeout=3)
    requested = []
    def request(headers, method, path, **kwargs):
        requested.append(path)
        return {'id': path.split('/')[-1], 'properties': {}, 'url': None}
    def pages(headers, path, method='GET', body=None):
        if root in path:
            return [{'id': first, 'type': 'child_page', 'child_page': {'title': 'First'}}, {'id': second, 'type': 'child_page', 'child_page': {}}]
        if first in path or second in path: barrier.wait()
        return []
    monkeypatch.setattr(notion, '_request', request)
    monkeypatch.setattr(notion, '_pages', pages)
    progress = []
    token = notion.import_progress.set(progress.append)
    try:
        snapshots, warnings = notion._snapshot({}, root, None, set())
    finally:
        notion.import_progress.reset(token)
    assert [page['id'] for page in snapshots] == [root, first, second]
    assert [page['parent'] for page in snapshots] == [None, root, root]
    assert progress == [1, 2, 3] and warnings == []
    # Child pages reuse the child_page block instead of re-fetching the page.
    assert requested == [f'pages/{notion._id(root)}'] and snapshots[1]['title'] == 'First'


def test_page_only_import_skips_subpages(monkeypatch):
    root, child = str(uuid4()), str(uuid4())
    requested = []
    monkeypatch.setattr(notion, '_request', lambda headers, method, path, **kw: requested.append(path) or {'properties': {}, 'url': None})
    monkeypatch.setattr(notion, '_pages', lambda headers, path, method='GET', body=None: [{'id': child, 'type': 'child_page', 'child_page': {'title': 'Sub'}}] if root in path else [])
    snapshots, _ = notion._snapshot({}, root, None, set(), include_children=False)
    assert [page['id'] for page in snapshots] == [root]
    assert snapshots[0]['blocks'][0]['notion_id'] == child  # link kept; viewer hides it until imported


def test_children_lists_subpages_inside_columns_and_database_rows(monkeypatch):
    page, column, sub, db_child, db, row = (str(uuid4()) for _ in range(6))
    monkeypatch.setattr(notion, '_headers', lambda user: {})
    monkeypatch.setattr(notion, '_mark_imported', lambda user, items: items)
    def pages(headers, path, method='GET', body=None):
        if page in path: return [{'id': column, 'type': 'column_list', 'column_list': {}, 'has_children': True}, {'id': db_child, 'type': 'child_database', 'child_database': {'title': 'Tasks'}}]
        if column in path: return [{'id': sub, 'type': 'child_page', 'child_page': {'title': 'Inside column'}}]
        if 'query' in path: return [{'object': 'page', 'id': row, 'properties': {'Name': {'type': 'title', 'title': [{'plain_text': 'Row'}]}}}]
        return []
    monkeypatch.setattr(notion, '_pages', pages)
    monkeypatch.setattr(notion, '_request', lambda *a, **k: {'data_sources': [{'id': str(uuid4())}]})
    user = SimpleNamespace(user_id='u')
    assert [(i['title'], i['type']) for i in notion.notion_children(id=page, type='page', user=user)['items']] == [('Inside column', 'page'), ('Tasks', 'database')]
    assert [i['title'] for i in notion.notion_children(id=db, type='database', user=user)['items']] == ['Row']


def test_single_database_entry_goes_into_database_folder(monkeypatch):
    page, db = str(uuid4()), str(uuid4())
    monkeypatch.setattr(notion, '_headers', lambda user: {})
    monkeypatch.setattr(notion, '_mark_imported', lambda user, items: items)
    monkeypatch.setattr(notion, '_snapshot', lambda headers, item_id, parent, seen, **k: ([{'id': item_id, 'database_id': db}], []))
    monkeypatch.setattr(notion, '_request', lambda headers, method, path, **kw: {'title': [{'plain_text': 'Class Notes'}]})
    saved = []
    monkeypatch.setattr(notion, '_save', lambda owner, snapshots, warnings, database=None, **k: saved.append(database) or (1, 0))
    notion.notion_import(notion.ImportRequest(items=[{'id': page, 'type': 'page'}]), user=SimpleNamespace(user_id='u'))
    assert saved == [{'id': db, 'title': 'Class Notes', 'partial': True}]



def test_already_imported_pages_are_flagged(monkeypatch):
    seen, fresh = str(uuid4()), str(uuid4())
    class Cur:
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def execute(self, sql, params): self.params = params
        def fetchall(self): return [{'id': seen}]
    class Conn:
        def cursor(self): return Cur()
    @contextmanager
    def connection(): yield Conn()
    monkeypatch.setattr(notion, 'get_connection', connection)
    items = notion._mark_imported('u', [{'id': seen}, {'id': fresh}])
    assert [i['imported'] for i in items] == [True, False]


def test_single_subpage_is_placed_under_its_parent(monkeypatch):
    child, parent, grandparent = (str(uuid4()) for _ in range(3))
    imported = {grandparent}
    monkeypatch.setattr(notion, '_is_imported', lambda user, notion_id: notion_id in imported)
    monkeypatch.setattr(notion, '_snapshot', lambda headers, page_id, p, seen, **k: ([{'id': page_id, 'parent': None, 'parent_page_id': grandparent}], []))
    saved = []
    monkeypatch.setattr(notion, '_save', lambda user, pages, warnings, database=None, **k: saved.append([(p['id'], p['parent']) for p in pages]) or (len(pages), 0))
    snapshots = [{'id': child, 'parent': None, 'parent_page_id': parent}]
    notion._place_under_parent({}, 'u', snapshots)
    # The missing parent is saved page-only under the already-imported grandparent; the child links under the parent.
    assert saved == [[(parent, grandparent)]]
    assert snapshots[0]['parent'] == parent


def test_subpage_with_unshared_parent_stays_standalone(monkeypatch):
    child = str(uuid4())
    monkeypatch.setattr(notion, '_is_imported', lambda user, notion_id: False)
    def unshared(*a, **k): raise notion.AppError('nope', code='notion_request_failed', status_code=502)
    monkeypatch.setattr(notion, '_snapshot', unshared)
    snapshots = [{'id': child, 'parent': None, 'parent_page_id': str(uuid4())}]
    notion._place_under_parent({}, 'u', snapshots)
    assert snapshots[0]['parent'] is None
