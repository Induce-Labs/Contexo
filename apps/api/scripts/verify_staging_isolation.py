"""Verify staging API gates and scoped routing using restricted disposable Neon credentials."""
from datetime import datetime, timezone
import os
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def run():
    for name in ('STAGING_TEST_ADMIN', 'DATABASE_API_URL'):
        cfg = conninfo_to_dict(os.environ[name])
        assert cfg['host'].replace('-pooler.', '.').split('.')[0] == 'ep-frosty-river-bix72k6g'
    subject = str(uuid4())
    outsider = str(uuid4())
    with psycopg.connect(os.environ['STAGING_TEST_ADMIN'], row_factory=dict_row, autocommit=True) as admin:
        inherited = admin.execute("""SELECT s.id AS space_id,i.id AS item_id,s.user_id
            FROM spaces s JOIN space_saved_items m ON m.space_id=s.id JOIN saved_items i ON i.id=m.item_id
            JOIN uploaded_assets a ON a.item_id=i.id LIMIT 1""").fetchone()
        assert inherited
        evidence = admin.execute("SELECT id FROM content_chunks WHERE kind='child' LIMIT 1").fetchone()
        assert evidence
        os.environ.update(ENVIRONMENT='staging', RLS_ENABLED='true', MCP_ENABLED='true', MCP_PUBLIC_URL='',
                          EXTRACTION_EVENTS_DATABASE_URL='', STAGING_TEST_SUBJECTS=f'{subject},{inherited["user_id"]}',
                          STAGING_OWNER_CREATED_AFTER=datetime.now(timezone.utc).isoformat())

        from app import main
        from app.core import auth
        from app.core.db import get_connection, reset_auth_subject, set_auth_subject

        def identity(value):
            return auth.AuthenticatedUser(user_id=value, email=None, name=None, claims={})

        with patch.object(auth, 'verify_access_token', side_effect=identity), \
             patch.object(main, 'start_worker') as imports, patch.object(main, 'start_background_sync') as sync, \
             patch('app.services.extraction_worker.run_once') as legacy:
            with TestClient(main.create_app()) as client:
                headers = {'Authorization': f'Bearer {subject}'}
                inherited_headers = {'Authorization': f'Bearer {inherited["user_id"]}'}
                assert client.get('/api/v1/spaces', headers={'Authorization': f'Bearer {outsider}'}).status_code == 403
                assert client.get('/api/v1/spaces', headers=inherited_headers).status_code == 403
                assert client.get('/api/v1/spaces', headers=headers).json() == {'items': []}
                space, item = inherited['space_id'], inherited['item_id']
                for path in (f'/items/{item}', f'/items/{item}/file-url', f'/spaces/{space}',
                             f'/retrieval/sources/{item}?space_ids={space}',
                             f'/retrieval/evidence/{evidence["id"]}/context?space_ids={space}'):
                    assert client.get('/api/v1' + path, headers=headers).status_code == 404, path
                assert client.post('/api/v1/retrieval/search', headers=headers,
                                   json={'query':'fixture','space_ids':[str(space)]}).status_code == 404
                assert client.post('/api/v1/mcp-tokens', headers=headers,
                                   json={'label':'denied','space_ids':[str(space)]}).status_code == 404
                for path in ('/import-jobs', '/sync/updates', '/connections'):
                    assert client.get('/api/v1' + path, headers=headers).status_code == 404
                new_space = client.post('/api/v1/spaces', headers=headers, json={'name':'Staging isolation fixture'})
                assert new_space.status_code == 201
                saved = client.post('/api/v1/items', headers=headers, json={'title':'Staging isolation fixture',
                                    'extracted_text':'Initial synthetic text.', 'has_selected_text':True})
                assert saved.status_code == 201
                new_item = saved.json()['id']
                new_space_id = new_space.json()['id']
                member = f'/api/v1/spaces/{new_space_id}/items'
                assert admin.execute('SELECT count(*) AS n FROM extraction_jobs WHERE item_id=%s',(new_item,)).fetchone()['n'] == 0
                try:
                    for _ in range(2):
                        assert client.post(member, headers=headers, json={'item_ids':[new_item]}).status_code == 204
                    jobs = admin.execute('SELECT processing_mode FROM extraction_jobs WHERE item_id=%s',(new_item,)).fetchall()
                    assert jobs == [{'processing_mode':'scoped'}], jobs
                    refresh = f'{member}/{new_item}/extraction/refresh'
                    assert client.post(refresh, headers=headers).status_code == 202
                    assert admin.execute('SELECT count(*) AS n FROM extraction_jobs WHERE item_id=%s', (new_item,)).fetchone()['n'] == 1
                    ctx = set_auth_subject(subject)
                    try:
                        with get_connection() as conn:
                            conn.execute("UPDATE saved_items SET extracted_text='Revised synthetic text.' WHERE id=%s", (new_item,))
                    finally:
                        reset_auth_subject(ctx)
                    versions = admin.execute('SELECT DISTINCT content_version_id,processing_mode FROM extraction_jobs WHERE item_id=%s',(new_item,)).fetchall()
                    assert len(versions) == 2 and all(row['processing_mode']=='scoped' for row in versions), versions
                    with patch('app.services.mcp_tokens.resolve', return_value={'subject':outsider}):
                        reply = client.post('/knowledge/mcp', headers={'Authorization':'Bearer test',
                                            'Accept':'application/json, text/event-stream'},
                                            json={'jsonrpc':'2.0','method':'tools/list','id':1})
                        assert reply.status_code == 401
                    granted = client.post('/api/v1/mcp-tokens', headers=headers,
                                          json={'label':'synthetic test','space_ids':[new_space_id]})
                    assert granted.status_code == 201
                    token = granted.json()
                    try:
                        mcp_headers = {'Authorization': 'Bearer '+token['token'], 'Accept':'application/json, text/event-stream'}
                        for tool, arguments in (
                            ('search_space_knowledge', {'query':'fixture','space_ids':[str(space)]}),
                            ('get_evidence_context', {'evidence_id':str(evidence['id']),'space_ids':[new_space_id]}),
                            ('get_source_details', {'item_id':str(item),'space_ids':[new_space_id]}),
                        ):
                            reply = client.post('/knowledge/mcp', headers=mcp_headers, json={'jsonrpc':'2.0',
                                                'method':'tools/call','id':1,'params':{'name':tool,'arguments':arguments}})
                            assert reply.status_code == 200 and reply.json()['result']['isError'], tool
                    finally:
                        assert client.delete(f'/api/v1/mcp-tokens/{token["id"]}',headers=headers).status_code==204
                finally:
                    assert client.delete(f'{member}/{new_item}', headers=headers).status_code == 204
                    assert client.delete(f'/api/v1/spaces/{new_space_id}', headers=headers).status_code == 204
            imports.assert_not_called()
            sync.assert_not_called()
            legacy.assert_not_called()
    print('PASS: staging startup, provider route exclusion, pre-cutoff owner denial, inherited REST and retrieval denial, MCP grant denial, scoped enqueue and duplicate membership protection')


if __name__ == '__main__':
    run()
