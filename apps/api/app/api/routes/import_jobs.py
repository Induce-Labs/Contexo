"""Persistent, user-owned import jobs executed by bounded background workers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Thread
import time
from uuid import uuid4

from fastapi import APIRouter, Depends
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.db import get_connection, get_worker_connection, reset_auth_subject, set_auth_subject
from app.core.errors import NotFoundError
from app.core.errors import AppError
from app.core.logging import get_logger
from app.services import coordinator

router = APIRouter(prefix='/import-jobs', tags=['imports'])
logger = get_logger(__name__)
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix='import-job')
_active: set[str] = set()
_lock = Lock()
# shortcut: in-process locks only serialize Drive jobs within one API process; move to a DB claim if the API runs multiple workers.
_item_locks: dict[str, Lock] = {}
# A running job heartbeats on every provider request; one silent for this long is treated as abandoned (e.g. server restart).
_STALE = "interval '3 minutes'"

class ImportCancelled(Exception):
    pass

class JobItem(BaseModel):
    id: str = Field(min_length=1, max_length=256)
    type: str = Field(pattern='^(page|database|file|folder)$')
    name: str = Field(default='', max_length=500)
    include_children: bool = True
    # Drive files only: the Drive folder they belong to, so they land in that imported folder.
    folder_id: str | None = Field(default=None, max_length=256)

class JobRequest(BaseModel):
    provider: str = Field(pattern='^(notion|google_drive)$')
    items: list[JobItem] = Field(min_length=1, max_length=50)

def enqueue(user_id: str, provider: str, items: list[dict]) -> str:
    """Queue an import job; the background worker picks it up."""
    job_id = uuid4()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('INSERT INTO import_jobs(id,user_id,provider,payload,progress) VALUES (%s,%s,%s,%s,%s)',
                    (job_id, user_id, provider, Jsonb(items),
                     Jsonb({'label': ', '.join((item.get('name') or item['type']) for item in items)[:200], 'done': 0, 'total': len(items), 'imported': 0, 'skipped': 0, 'failed': []})))
        conn.commit()
    return str(job_id)


@router.post('', status_code=202)
def create_job(payload: JobRequest, user: AuthenticatedUser = Depends(get_current_user)):
    valid = {'page', 'database'} if payload.provider == 'notion' else {'file', 'folder'}
    if any(item.type not in valid for item in payload.items):
        raise AppError('Invalid item type for this provider.', code='invalid_import', status_code=400)
    return {'id': enqueue(user.user_id, payload.provider, [item.model_dump(exclude_none=True) for item in payload.items])}

@router.get('')
def list_jobs(user: AuthenticatedUser = Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT id,provider,status,progress,cancel_requested,created_at,updated_at FROM import_jobs WHERE user_id=%s ORDER BY created_at DESC LIMIT 30', (user.user_id,))
        return {'items': cur.fetchall()}

@router.post('/{job_id}/cancel')
def cancel_job(job_id: str, user: AuthenticatedUser = Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        # A queued job has done nothing yet, so it is cancelled immediately; a running one stops at its next request.
        cur.execute("""UPDATE import_jobs SET cancel_requested=true,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,updated_at=now()
                       WHERE id::text=%s AND user_id=%s AND status IN ('queued','running') RETURNING id""", (job_id,user.user_id))
        if not cur.fetchone():
            raise NotFoundError('Active import not found.')
        conn.commit()
    return {'cancel_requested': True}


def _cancel_requested(job_id: str) -> bool:
    """Read the cancel flag and record a heartbeat in one round trip."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('UPDATE import_jobs SET updated_at=now() WHERE id=%s RETURNING cancel_requested', (job_id,))
        row = cur.fetchone()
        conn.commit()
    return bool(row and row['cancel_requested'])


def _cancel_checker(job_id: str):
    state = {'last': 0.0, 'cancelled': False}
    def check():
        # Sticky: once seen, every parallel fetch stops at its next request.
        if state['cancelled']:
            raise ImportCancelled()
        now = time.monotonic()
        if now - state['last'] < 1:
            return
        state['last'] = now
        if _cancel_requested(job_id):
            state['cancelled'] = True
            raise ImportCancelled()
    return check


def _run(job_id: str):
    from app.api.routes import cloud_imports, notion
    auth_token = None
    try:
        # Atomic claim instead of session advisory locks, which leak behind Neon's transaction pooler.
        with get_worker_connection() as conn, conn.cursor() as cur:
            cur.execute(f"""UPDATE import_jobs SET status='running',updated_at=now() WHERE id=%s
                            AND (status='queued' OR (status='running' AND updated_at < now() - {_STALE})) RETURNING *""", (job_id,))
            row = cur.fetchone()
            conn.commit()
        if not row:
            return
        # The trusted worker first claims the durable job, then executes its
        # provider operations through the tenant-scoped API connection.
        auth_token = set_auth_subject(row['user_id'])
        user = AuthenticatedUser(user_id=row['user_id'], email=None, name=None, claims={})
        pending = row['payload']
        if row['provider'] == 'google_drive':
            # Files picked on their own go into an imported folder named after their Drive folder.
            for entry in pending:
                if entry['type'] == 'file' and 'folder_id' not in entry:
                    try:
                        entry['folder_id'] = cloud_imports.drive_parent_folder(entry['id'], user)
                    except Exception:
                        entry['folder_id'] = None
                    entry['picked'] = bool(entry['folder_id'])
            pending.sort(key=lambda entry: (entry['type'] != 'folder', entry.get('folder_id') or ''))
        selected = [dict(item) for item in pending]  # what the user picked, before folders expand into files
        progress = row['progress']
        check_cancel = _cancel_checker(job_id)
        while pending:
            item = pending[0]
            batch = [item]
            if row['provider'] == 'google_drive' and item['type'] == 'file':
                for candidate in pending[1:4]:
                    if candidate['type'] != 'file' or candidate.get('folder_id') != item.get('folder_id') or candidate.get('picked') != item.get('picked'):
                        break
                    batch.append(candidate)
            try:
                check_cancel()
                if row['provider'] == 'notion':
                    # Overlapping Notion selections are serialized inside notion._save with a transaction-scoped lock.
                    token = notion.import_cancel_check.set(check_cancel)
                    last_progress = [0.0]
                    def show_progress(count):
                        now = time.monotonic()
                        if now - last_progress[0] < 2:
                            return
                        last_progress[0] = now
                        with get_connection() as conn, conn.cursor() as cur:
                            cur.execute("UPDATE import_jobs SET progress = progress || %s::jsonb, updated_at=now() WHERE id=%s", (Jsonb({'phase': 'fetching_notion', 'pages_fetched': count}), job_id))
                            conn.commit()
                    progress_token = notion.import_progress.set(show_progress)
                    try:
                        result = notion.notion_import(notion.ImportRequest(items=[{'id': item['id'], 'type': item['type'], 'include_children': item.get('include_children', True)}]), user)
                    finally:
                        notion.import_progress.reset(progress_token)
                        notion.import_cancel_check.reset(token)
                    entry = result['results'][0]
                    if not entry['ok']:
                        raise AppError(entry.get('error', 'Import failed.'), code='import_failed', status_code=502)
                    progress['imported'] += entry.get('count', 0)
                    progress['skipped'] += entry.get('refreshed', 0)
                    progress.setdefault('warnings', []).extend(entry.get('warnings', []))
                    progress.pop('phase', None)
                else:
                    keys = sorted({f"{user.user_id}:{entry['id']}" for entry in batch})
                    with _lock:
                        locks = [_item_locks.setdefault(key, Lock()) for key in keys]
                    for held in locks:
                        held.acquire()
                    try:
                        if item['type'] == 'folder':
                            token = cloud_imports.import_cancel_check.set(check_cancel)
                            try:
                                expanded = cloud_imports.expand_drive_folders(cloud_imports.ExpandDriveFolders(folder_ids=[item['id']]), user)
                            finally:
                                cloud_imports.import_cancel_check.reset(token)
                            files = [{'id': child['id'], 'type': 'file', 'folder_id': item['id'], 'name': child.get('name','')} for child in expanded['items']]
                            if not files:
                                cloud_imports.import_drive_files(cloud_imports.ImportDriveFiles(file_ids=[], folder_id=item['id']), user)
                            pending[1:1] = files
                            progress['total'] += len(files)
                        else:
                            result = cloud_imports.import_drive_files(cloud_imports.ImportDriveFiles(file_ids=[entry['id'] for entry in batch], folder_id=item.get('folder_id'), picked_individually=bool(item.get('picked'))), user)
                            progress['imported'] += result['imported']
                            progress['skipped'] += result['skipped']
                            progress['failed'].extend(result['failed'])
                    finally:
                        for held in reversed(locks):
                            held.release()
            except ImportCancelled:
                break
            except Exception as exc:
                logger.warning('import_job_item_failed', provider=row['provider'], error_type=type(exc).__name__)
                reason = exc.message if isinstance(exc, AppError) else 'Could not import this item. Please retry.'
                progress['failed'].extend({'id': entry['id'], 'reason': reason[:300]} for entry in batch)
            coordinator.nudge()  # this batch may have created extraction jobs
            del pending[:len(batch)]
            progress['done'] += len(batch)
            with get_connection() as conn, conn.cursor() as cur:
                cur.execute('UPDATE import_jobs SET payload=%s,progress=%s,updated_at=now() WHERE id=%s', (Jsonb(pending),Jsonb(progress),job_id))
                conn.commit()
        with get_connection() as conn, conn.cursor() as cur:
            cur.execute("UPDATE import_jobs SET status=CASE WHEN cancel_requested THEN 'cancelled' WHEN jsonb_array_length(progress->'failed') > 0 THEN 'completed_with_errors' ELSE 'completed' END,updated_at=now() WHERE id=%s", (job_id,))
            conn.commit()
        try:  # sync starting point: what was skipped in this import is never suggested later
            from app.services import sync_suggestions
            sync_suggestions.baseline_after_import(row['user_id'], row['provider'], selected)
        except Exception:
            logger.warning('sync_baseline_after_import_failed', provider=row['provider'])
    except Exception:
        logger.exception('import_job_worker_failed', job_id=job_id)
    finally:
        if auth_token is not None:
            reset_auth_subject(auth_token)
        with _lock:
            _active.discard(job_id)


def _scan(stop: Event):
    while not stop.wait(2):
        try:
            with get_worker_connection() as conn, conn.cursor() as cur:
                cur.execute(f"SELECT id FROM import_jobs WHERE status='queued' OR (status='running' AND updated_at < now() - {_STALE}) ORDER BY created_at LIMIT 100")
                ids = [str(row['id']) for row in cur.fetchall()]
            for job_id in ids:
                with _lock:
                    if job_id in _active:
                        continue
                    _active.add(job_id)
                _executor.submit(_run, job_id)
        except Exception:
            logger.warning('import_job_scan_failed')


def scan_once() -> float | None:
    """Event mode's replacement for _scan. Returns seconds until a re-check is needed, if any."""
    with get_worker_connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT id, status='queued' OR updated_at < now() - {_STALE} AS ready FROM import_jobs WHERE status IN ('queued','running') ORDER BY created_at LIMIT 100")
        rows = cur.fetchall()
    waiting = False
    for row in rows:
        job_id = str(row['id'])
        with _lock:
            if job_id in _active:
                continue
            if not row['ready']:
                waiting = True  # running elsewhere or orphaned; it turns stale later
                continue
            _active.add(job_id)
        _executor.submit(_run, job_id)
    return 180.0 if waiting else None


def start_worker():
    stop = Event()
    Thread(target=_scan, args=(stop,), name='import-job-scanner', daemon=True).start()
    return stop


def stop_worker(stop: Event):
    stop.set()
