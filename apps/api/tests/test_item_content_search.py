"""Finding saved files and pages by what they say, on a disposable database with synthetic data.

Skipped unless CONTEXO_VERIFY_DATABASE (database owner DSN) and CONTEXO_VERIFY_ENDPOINT confirm a
disposable target that is not an application database. Every test is rolled back. Reads run as
contexo_api, so RLS applies. Extraction output is inserted by hand: no model or worker is called.
"""
from __future__ import annotations

import hashlib
import os

import pytest
from psycopg.types.json import Jsonb

from app.services import item_content, items, spaces
from test_item_deletion import library  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not os.environ.get("CONTEXO_VERIFY_DATABASE"),
                                reason="CONTEXO_VERIFY_DATABASE is unset; a disposable database is required")


def read_text(library, item, space, text, *, data=None):
    """A new result for this item in this Space, pinned so that each Space shows its own."""
    job = library.one("SELECT j.* FROM extraction_jobs j WHERE j.item_id=%s ORDER BY j.created_at LIMIT 1", item)
    library.conn.execute("UPDATE extraction_jobs SET status='completed' WHERE id=%s", (job["id"],))
    if library.count("extraction_results WHERE job_id=%s", job["id"]):  # a job yields one result; reading again is a new job
        job = library.one("INSERT INTO extraction_jobs(extraction_id,input_binding_id,item_id,content_version_id,owner_id,"
                          "processing_mode,status) SELECT extraction_id,input_binding_id,item_id,content_version_id,"
                          "owner_id,processing_mode,'completed' FROM extraction_jobs WHERE id=%s RETURNING *", job["id"])
    attempt = library.one("INSERT INTO extraction_job_attempts(owner_id,extraction_id,job_id,attempt_no,status) "
                          "VALUES(%s,%s,%s,1,'completed') RETURNING id",
                          job["owner_id"], job["extraction_id"], job["id"])["id"]
    library.conn.execute("INSERT INTO provider_execution_evidence(owner_id,extraction_id,job_id,attempt_id,provider,"
                         "request_record,request_at) VALUES(%s,%s,%s,%s,'fixture','{}',now())",
                         (job["owner_id"], job["extraction_id"], job["id"], attempt))
    result = library.one(
        "INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,job_id,"
        "attempt_id,provenance_status,outcome,extracted_text,data) VALUES(%s,%s,%s,%s,%s,%s,%s,'legacy_unverified',"
        "'completed',%s,%s) RETURNING id", job["owner_id"], job["extraction_id"], job["input_binding_id"], item,
        job["content_version_id"], job["id"], attempt, text, Jsonb(data or {}))["id"]
    library.conn.execute("UPDATE extraction_identities SET current_result_id=%s,status='completed' WHERE id=%s",
                         (result, job["extraction_id"]))
    library.conn.execute("UPDATE space_item_extraction_states SET status='completed',extraction_id=%s,pinned_extraction_id=%s,"
                         "pinned_result_id=%s,pinned_content_version_id=%s,selection_mode='pinned' WHERE space_id=%s AND item_id=%s",
                         (job["extraction_id"], job["extraction_id"], result, job["content_version_id"], space, item))
    return result


def chunk(library, result, *texts):
    row = library.one("SELECT owner_id,extraction_id FROM extraction_results WHERE id=%s", result)
    chunk_set = library.one("INSERT INTO content_chunk_sets(owner_id,extraction_id,result_id,chunk_version) "
                            "VALUES(%s,%s,%s,'fixture') RETURNING id",
                            row["owner_id"], row["extraction_id"], result)["id"]
    for ordinal, text in enumerate(texts):
        library.one("INSERT INTO content_chunks(owner_id,chunk_set_id,ordinal,start_offset,end_offset,content,"
                    "content_sha256) VALUES(%s,%s,%s,0,%s,%s,%s) RETURNING id", row["owner_id"], chunk_set, ordinal,
                    len(text), text, hashlib.sha256(text.encode()).hexdigest())


def web_item(library, url="https://example.test/page"):
    return library.one("INSERT INTO saved_items(user_id,category_id,content_type,title,source_url) "
                       "VALUES(%s,(SELECT id FROM categories LIMIT 1),'link','fixture page',%s) RETURNING id",
                       library.user, url)["id"]


def found(library, query, user=None):
    user = user or library.user
    with library.acting(user) as conn:
        return [row["id"] for row in items.search_items_for_user(conn, user_id=user, query=query, limit=50, offset=0)]


def detail(library, item):
    with library.acting(library.user) as conn:
        return item_content.item_detail(conn, item_id=item, user_id=library.user)


def test_uploaded_pdf_without_a_url_is_found_by_its_passages(library):
    item = library.uploaded_item()
    space = library.file_into(item, "Reports")
    chunk(library, read_text(library, item, space, "Intro. The ledger mentions marmalade."),
          "Intro.", "The ledger mentions marmalade.")
    assert found(library, "marmalade") == [item]
    assert found(library, "zeppelin") == []
    seen = detail(library, item)
    assert seen["has_file"] and seen["spaces"][0]["name"] == "Reports"
    assert "marmalade" in seen["documents"][0]["text"]


def test_text_is_found_before_passages_exist(library):
    item = library.uploaded_item()
    space = library.file_into(item, "Reports")
    read_text(library, item, space, "Quarterly forecasting of marmalade exports.")
    assert found(library, "forecast marmalade") == [item]


@pytest.mark.parametrize("data", [{"data": {"markdown": "# Guide\nAbout marmalade."}}, {"markdown": "About marmalade."}])
def test_webpage_markdown_is_found(library, data):
    item = web_item(library)
    space = library.file_into(item, "Reading")
    read_text(library, item, space, "", data=data)
    assert found(library, "marmalade") == [item]


def test_each_space_shows_its_own_result_and_an_item_appears_once(library):
    item = library.uploaded_item()
    first, second = library.file_into(item, "Alpha"), library.file_into(item, "Beta")
    read_text(library, item, first, "Alpha reading mentions marmalade.")
    read_text(library, item, second, "Beta reading mentions zeppelin and marmalade.")
    assert found(library, "marmalade") == [item]
    assert found(library, "zeppelin") == [item]
    assert [d["space_names"] for d in detail(library, item)["documents"]] == [["Alpha"], ["Beta"]]


def test_a_superseded_result_is_not_searched(library):
    item = library.uploaded_item()
    space = library.file_into(item, "Alpha")
    read_text(library, item, space, "Old wording about marmalade.")
    read_text(library, item, space, "New wording about zeppelins.")
    assert found(library, "marmalade") == []


def test_content_leaves_search_with_the_last_space(library):
    item = library.uploaded_item()
    space = library.file_into(item, "Alpha")
    read_text(library, item, space, "About marmalade.")
    with library.acting(library.user) as conn:
        spaces.remove_item(conn, space, item, library.user)
    assert found(library, "marmalade") == []


def test_another_account_finds_nothing(library):
    item = library.uploaded_item()
    space = library.file_into(item, "Alpha")
    chunk(library, read_text(library, item, space, "About marmalade."), "About marmalade.")
    stranger = library.new_user()
    assert found(library, "marmalade", stranger) == []
    with library.acting(stranger) as conn:
        seen = item_content.MATCHING_ITEMS
        assert conn.execute(seen, {"user": library.user, "query": "marmalade"}).fetchall() == []


@pytest.mark.parametrize("query, text", [
    ("hoping", "We hope for rain."), ("happiness", "A happy marmot."), ("policies", "The travel policy changed."),
    ("running shoes", "Shoes for a long run."), ("100%_done", "Marked 100%_done yesterday."),
    ("marmalade or zeppelin", "Only a zeppelin."), ("CAF\u00c9", "Meet at the caf\u00e9."),
])
def test_word_forms_and_symbols_still_match(library, query, text):
    """The quick text comparison made before parsing must not drop a real match."""
    item = library.uploaded_item()
    space = library.file_into(item, "Alpha")
    chunk(library, read_text(library, item, space, text), "Unrelated opening.", text)
    assert found(library, query) == [item]
    assert found(library, "unmentioned") == []
