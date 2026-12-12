from uuid import uuid4
from types import SimpleNamespace
from app.api.routes import notion
import httpx
from contextlib import contextmanager

def test_search_pages_and_databases(monkeypatch):
    page, db, source = (str(uuid4()) for _ in range(3))
    monkeypatch.setattr(notion, '_headers', lambda user: {})
    monkeypatch.setattr(notion, '_request', lambda *a, **k: {'results': [{'object':'page','id':page,'properties':{}}, {'object':'database','id':db,'title':[]}, {'object':'data_source','id':source,'parent':{'database_id':db},'title':[]}], 'has_more':False})
    result = notion.notion_items(query='', cursor=None, user=SimpleNamespace(user_id='user'))
    assert {(x['id'], x['type']) for x in result['items']} == {(page,'page'), (db,'database')}

def test_import_page_and_database(monkeypatch):
    page, db, source = (str(uuid4()) for _ in range(3))
    monkeypatch.setattr(notion, '_headers', lambda user: {'owner':user})
    monkeypatch.setattr(notion, '_request', lambda headers, method, path, **kw: {'title':[], 'data_sources':[{'id':source}]})
    monkeypatch.setattr(notion, '_pages', lambda headers, path, method='GET', body=None: [{'object':'page', 'id':page}])
    monkeypatch.setattr(notion, '_snapshot', lambda headers, item_id, parent, seen: ([{'id':item_id}], []))
    saved = []
    monkeypatch.setattr(notion, '_save', lambda owner, snapshots, warnings, database=None: saved.append((owner, snapshots, database)) or len(snapshots))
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
    monkeypatch.setattr(notion.httpx, 'request', request)
    headers = notion._DirectHeaders('old-token', user_id='owner', connection_id=uuid4())
    assert notion._request(headers, 'POST', 'search', body={}) == {'results': []}
    assert all(url == 'https://api.notion.com/v1/search' for url, _ in calls)
    assert calls[1][1]['Authorization'] == 'Bearer new-token'
    assert set(calls[1][1]) == {'Authorization', 'Notion-Version'}
