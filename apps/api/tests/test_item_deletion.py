"""Deleting a saved item, through the app's own delete functions, on a disposable database.

Skipped unless CONTEXO_VERIFY_DATABASE (database owner DSN) and CONTEXO_VERIFY_ENDPOINT confirm a
disposable target that is not an application database. All data is synthetic and every test runs in a
transaction that is rolled back. Deletes run as contexo_api, so RLS applies. Extraction output is
inserted by hand: no model, worker or storage provider is called.
"""
from __future__ import annotations

import hashlib
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import AppError
from app.services import items, spaces
from app.services.extraction_identity import FINGERPRINT_ALGORITHM, input_fingerprint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

pytestmark = pytest.mark.skipif(not os.environ.get("CONTEXO_VERIFY_DATABASE"),
                                reason="CONTEXO_VERIFY_DATABASE is unset; a disposable database is required")


class Library:
    def __init__(self, conn):
        self.conn = conn
        self.user = self.new_user()

    def one(self, sql, *params):
        return self.conn.execute(sql, params).fetchone()

    def count(self, sql, *params):
        return self.one(f"SELECT count(*) AS n FROM {sql}", *params)["n"]

    def new_user(self):
        subject = f"delete-fixture-{uuid4()}"
        self.one("INSERT INTO app_users(auth_subject) VALUES(%s) RETURNING id", subject)
        return subject

    @contextmanager
    def acting(self, subject):
        """What the API does: the contexo_api role with that user's subject."""
        with self.conn.transaction():
            self.conn.execute("SELECT set_config('app.auth_subject',%s,true)", (subject,))
            self.conn.execute("SET LOCAL ROLE contexo_api")
            yield self.conn
            self.conn.execute("RESET ROLE")

    def delete(self, item, subject=None):
        subject = subject or self.user
        with self.acting(subject) as conn:
            items.delete_item_for_user(conn, item_id=item, user_id=subject)

    # ---- building ----

    def text_item(self, text="A synthetic note about trains."):
        return self.one("INSERT INTO saved_items(user_id,category_id,content_type,title,extracted_text) "
                        "VALUES(%s,(SELECT id FROM categories LIMIT 1),'text','fixture',%s) RETURNING id",
                        self.user, text)["id"]

    def uploaded_item(self, payload=b"synthetic file"):
        """An upload as routes/uploads.py records it. Identical bytes share one stored object."""
        digest = hashlib.sha256(payload).hexdigest()
        key = f"fixture/{self.user}/sha256/{digest}"
        with self.acting(self.user) as conn:
            conn.execute("SELECT set_config('app.skip_initial_content_version','true',true)")
            item = conn.execute("INSERT INTO saved_items(user_id,category_id,content_type,title,metadata) "
                                "VALUES(%s,'pdfs','pdf','fixture.pdf','{}') RETURNING id",
                                (self.user,)).fetchone()["id"]
            stored = {"ordinal": 0, "storage_provider": "neon_object_storage", "bucket": "fixture", "object_key": key,
                      "mime_type": "application/pdf", "byte_size": len(payload), "hash_algorithm": "sha256",
                      "content_hash": digest, "content_addressed": True}
            fingerprint = input_fingerprint(provenance_status="verified", source_url=None, provider=None,
                                            provider_version=None, content_type="pdf", objects=[stored])
            manifest = {"source_url": None, "provider": None, "provider_version": None, "content_type": "pdf",
                        "objects": [stored], "fingerprint_algorithm": FINGERPRINT_ALGORITHM,
                        "input_fingerprint": fingerprint}
            version = conn.execute(
                "SELECT record_verified_uploaded_input(%s,'neon_object_storage','fixture',%s,'application/pdf',%s,"
                "'sha256',%s,%s,%s,%s) AS id",
                (item, key, len(payload), digest, FINGERPRINT_ALGORITHM, fingerprint, Jsonb(manifest))).fetchone()["id"]
            conn.execute("INSERT INTO uploaded_assets(user_id,item_id,content_version_id,storage_key,mime_type,byte_size) "
                         "VALUES(%s,%s,%s,%s,'application/pdf',%s)", (self.user, item, version, key, len(payload)))
        return item

    def file_into(self, item, name):
        with self.acting(self.user) as conn:
            space = spaces.create_space(conn, self.user, name, None)["id"]
            spaces.add_items(conn, space, self.user, [item])
        return space

    def extract(self, item):
        """Stand in for the extraction worker: a completed job, attempt, provider evidence and result."""
        job = self.one("SELECT j.*, e.current_result_id FROM extraction_jobs j JOIN extraction_identities e "
                       "ON e.id=j.extraction_id WHERE j.item_id=%s", item)
        assert job, "filing the item should have queued an extraction job"
        self.conn.execute("UPDATE extraction_jobs SET status='completed' WHERE id=%s", (job["id"],))
        attempt = self.one("INSERT INTO extraction_job_attempts(owner_id,extraction_id,job_id,attempt_no,status) "
                           "VALUES(%s,%s,%s,1,'completed') RETURNING id",
                           job["owner_id"], job["extraction_id"], job["id"])["id"]
        self.conn.execute("INSERT INTO provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,provider,"
                          "request_record,request_at) VALUES(%s,%s,%s,%s,'fixture','{}',now())",
                          (job["owner_id"], job["extraction_id"], job["id"], attempt))
        result = self.one(
            "INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,job_id,"
            "attempt_id,provenance_status,outcome,extracted_text) VALUES(%s,%s,%s,%s,%s,%s,%s,'legacy_unverified',"
            "'completed','A synthetic note about trains.') RETURNING id", job["owner_id"], job["extraction_id"],
            job["input_binding_id"], item, job["content_version_id"], job["id"], attempt)["id"]
        self.conn.execute("UPDATE extraction_identities SET current_result_id=%s,status='completed' WHERE id=%s",
                          (result, job["extraction_id"]))
        self.conn.execute("UPDATE item_extraction_heads SET successful_extraction_id=%s,successful_binding_id=%s,"
                          "successful_result_id=%s WHERE item_id=%s",
                          (job["extraction_id"], job["input_binding_id"], result, item))
        self.conn.execute("UPDATE space_item_extraction_states SET status='completed' WHERE item_id=%s", (item,))
        return result

    def index(self, result):
        row = self.one("SELECT owner_id,extraction_id FROM extraction_results WHERE id=%s", result)
        chunk_set = self.one("INSERT INTO content_chunk_sets(owner_id,extraction_id,result_id,chunk_version) "
                             "VALUES(%s,%s,%s,'fixture') RETURNING id", row["owner_id"], row["extraction_id"], result)["id"]
        text = "A synthetic note about trains."
        chunk = self.one("INSERT INTO content_chunks(owner_id,chunk_set_id,ordinal,start_offset,end_offset,content,"
                         "content_sha256) VALUES(%s,%s,0,0,%s,%s,%s) RETURNING id", row["owner_id"], chunk_set,
                         len(text), text, hashlib.sha256(text.encode()).hexdigest())["id"]
        self.conn.execute("INSERT INTO chunk_embeddings(owner_id,chunk_id,provider,model,dimensions,embedding_version,"
                          "embedding) VALUES(%s,%s,'fixture','fixture',3,'1','[0.1,0.2,0.3]')", (row["owner_id"], chunk))

    def brain(self, result):
        row = self.one("SELECT owner_id,extraction_id FROM extraction_results WHERE id=%s", result)
        self.conn.execute("INSERT INTO brain_concept_jobs(owner_id,extraction_id,result_id,recipe_version,status) "
                          "VALUES(%s,%s,%s,'brain-v1','completed') ON CONFLICT(owner_id,result_id,recipe_version) "
                          "DO UPDATE SET status='completed'", (row["owner_id"], row["extraction_id"], result))
        concept = self.one("INSERT INTO brain_concepts(owner_id,name,normalized_name,description) "
                           "VALUES(%s,'trains',%s,'') RETURNING id", row["owner_id"], f"trains-{uuid4().hex}")["id"]
        self.conn.execute("INSERT INTO brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,"
                          "confidence,evidence) VALUES(%s,%s,%s,%s,'brain-v1',0.9,%s)",
                          (row["owner_id"], row["extraction_id"], result, concept,
                           Jsonb({"locator": {}, "offset": 0, "length": 6,
                                  "sha256": hashlib.sha256(b"trains").hexdigest()})))

    # ---- checking ----

    def left_behind(self, item):
        """Tables that still refer to the item after it was deleted."""
        tables = self.conn.execute(
            "SELECT c.table_name, c.column_name FROM information_schema.columns c JOIN information_schema.tables t "
            "USING (table_schema,table_name) WHERE c.table_schema='public' AND t.table_type='BASE TABLE' "
            "AND c.column_name IN ('item_id','source_item_id')").fetchall()
        found = {t["table_name"]: self.count(f"{t['table_name']} WHERE {t['column_name']}=%s", item) for t in tables}
        found["saved_items"] = self.count("saved_items WHERE id=%s", item)
        return {name: n for name, n in found.items() if n}


@pytest.fixture
def library():
    from verify_brain_persistence import target
    with psycopg.connect(target(), row_factory=dict_row, autocommit=True) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute("GRANT contexo_api TO CURRENT_USER WITH SET TRUE")  # rolled back too
            yield Library(conn)


def test_item_without_extraction(library):
    item = library.text_item(text=None)
    library.delete(item)
    assert library.left_behind(item) == {}


def test_item_queued_for_extraction_with_no_result(library):
    item = library.text_item()
    library.file_into(item, "Travel")
    library.delete(item)
    assert library.left_behind(item) == {}


def test_item_with_extraction_result_and_no_brain_records(library):
    item = library.text_item()
    library.file_into(item, "Travel")
    result = library.extract(item)
    library.conn.execute("DELETE FROM brain_concept_jobs WHERE result_id=%s", (result,))
    assert library.count("brain_result_concepts WHERE result_id=%s", result) == 0
    library.delete(item)
    assert library.left_behind(item) == {}


def test_item_with_chunks_and_embeddings(library):
    item = library.text_item()
    library.file_into(item, "Travel")
    library.index(library.extract(item))
    owner = library.one("SELECT owner_id FROM saved_items WHERE id=%s", item)["owner_id"]
    library.delete(item)
    assert library.left_behind(item) == {}
    for table in ("content_chunk_sets", "content_chunks", "chunk_embeddings"):
        assert library.count(f"{table} WHERE owner_id=%s", owner) == 0, table


def test_item_in_several_spaces(library):
    item = library.text_item()
    first, second = library.file_into(item, "Travel"), library.file_into(item, "Reading")
    library.extract(item)
    library.delete(item)
    assert library.left_behind(item) == {}
    assert library.count("spaces WHERE id=ANY(%s)", [first, second]) == 2


def test_item_with_brain_associations(library):
    item = library.text_item()
    library.file_into(item, "Travel")
    result = library.extract(item)
    library.index(result)
    library.brain(result)
    library.delete(item)
    assert library.left_behind(item) == {}
    assert library.count("brain_result_concepts WHERE result_id=%s", result) == 0
    assert library.count("brain_concept_jobs WHERE result_id=%s", result) == 0


def test_uploaded_file_without_extraction(library):
    item = library.uploaded_item()
    library.delete(item)
    assert library.left_behind(item) == {}


def _shared(library):
    """Two uploads of the same bytes, both filed, sharing one extraction and one stored file."""
    first, second = library.uploaded_item(), library.uploaded_item()
    library.file_into(first, "Travel")
    result = library.extract(first)
    space = library.file_into(second, "Reading")
    shared = library.count("extraction_input_bindings WHERE extraction_id="
                           "(SELECT extraction_id FROM extraction_results WHERE id=%s)", result)
    assert shared == 2, "the two uploads should share one extraction identity"
    return first, second, result, space


def test_deleting_the_item_that_reused_a_shared_extraction(library):
    first, second, result, _ = _shared(library)
    library.delete(second)
    assert library.left_behind(second) == {}
    assert library.count("extraction_results WHERE id=%s", result) == 1
    assert library.count("saved_items WHERE id=%s", first) == 1


def test_deleting_the_item_that_produced_a_shared_extraction(library):
    first, second, result, space = _shared(library)
    library.delete(first)
    # The result still names the item that produced it, so its provenance rows stay behind an anchor.
    assert library.left_behind(first).keys() == {"item_anchors", "content_versions", "extraction_identities",
                                                 "extraction_input_bindings", "extraction_jobs", "extraction_results"}
    assert library.count("extraction_results WHERE id=%s", result) == 1
    # The other item keeps readable text in its Space.
    text = library.one("SELECT r.extracted_text FROM space_item_extraction_states s "
                       "JOIN extraction_identities e ON e.id=s.extraction_id "
                       "JOIN extraction_results r ON r.id=e.current_result_id "
                       "WHERE s.space_id=%s AND s.item_id=%s", space, second)
    assert text and text["extracted_text"]
    library.delete(second)
    assert library.left_behind(first) == {} and library.left_behind(second) == {}


def test_repeated_delete_is_refused(library):
    item = library.text_item(text=None)
    library.delete(item)
    with pytest.raises(AppError):
        library.delete(item)


def test_another_user_cannot_delete(library):
    item = library.text_item()
    library.file_into(item, "Travel")
    library.extract(item)
    stranger = library.new_user()
    with pytest.raises(AppError):
        library.delete(item, stranger)
    with library.acting(stranger) as conn:
        assert items.delete_items_for_user(conn, item_ids=[item], user_id=stranger) == 0
    assert library.count("saved_items WHERE id=%s", item) == 1
    assert library.count("extraction_results WHERE item_id=%s", item) == 1
    assert library.count("space_saved_items WHERE item_id=%s", item) == 1
