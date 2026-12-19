"""Rollback-only normalization checks against the disposable integration fixtures."""
import os

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
import pytest


@pytest.fixture
def disposable():
    dsn = os.environ.get("CONTEXO_TEST_NORMALIZED_DATABASE")
    if not dsn:
        pytest.skip("Disposable Phase 3 database not configured")
    config = conninfo_to_dict(dsn)
    config["host"] = config["host"].replace("-pooler.", ".")
    assert config["host"].split(".")[0] == "ep-frosty-river-bix72k6g"
    with psycopg.connect(**config, row_factory=dict_row) as conn:
        try:
            yield conn
        finally:
            conn.rollback()


@pytest.mark.parametrize(("title","kind","origin"), [
    ("Phase 2 webpage","webpage","extracted"),
    ("native.pdf","document","extracted"),
    ("scan.pdf","document","ocr"),
    ("report.docx","document","extracted"),
    ("label.png","image","ocr"),
    ("Phase 2 pasted text","text","captured"),
    ("Phase 2 Instagram","social_profile","extracted"),
    ("Phase 2 x post","social_post","extracted"),
])
def test_normalized_result_preserves_source_contract(disposable,title,kind,origin):
    conn = disposable
    original = conn.execute("""SELECT r.*,v.input_manifest_id,e.recipe_key,m.input_fingerprint,
            i.source_url
        FROM extraction_results r JOIN saved_items i ON i.id=r.item_id
        JOIN extraction_identities e ON e.id=r.extraction_id
        JOIN content_versions v ON v.id=r.content_version_id
        LEFT JOIN input_manifests m ON m.id=v.input_manifest_id
        WHERE i.title=%s AND e.extraction_type=%s ORDER BY r.created_at DESC LIMIT 1""",
        (title,kind)).fetchone()
    assert original, f"Missing disposable Phase 2 fixture {title}"
    result = conn.execute("""INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,
            item_id,content_version_id,provenance_status,outcome,data,extracted_text,normalized_content)
        SELECT owner_id,extraction_id,input_binding_id,item_id,content_version_id,
            'legacy_unverified',outcome,data,extracted_text,'{"owner_id":"untrusted"}'::jsonb
        FROM extraction_results WHERE id=%s RETURNING *""",(original["id"],)).fetchone()
    normalized = result["normalized_content"]
    assert normalized["version"] == 1
    for key in ("owner_id","item_id","content_version_id","input_binding_id"):
        assert normalized[key] == str(original[key])
    assert normalized["result_id"] == str(result["id"])
    assert normalized["source"]["type"] == kind
    assert normalized["source"]["title"]
    assert normalized["source"]["original_url"] == original["source_url"]
    assert normalized["provenance"]["recipe_key"] == original["recipe_key"]
    assert normalized["provenance"]["completed_at"]
    assert normalized["provenance"]["input_fingerprint"] == original["input_fingerprint"]
    blocks = normalized["blocks"]
    assert any(block["origin"] == origin for block in blocks)
    assert [block["ordinal"] for block in blocks] == list(range(1,len(blocks)+1))
    if kind in {"document","image"}:
        assert normalized["source"]["file_manifest_id"] == str(original["input_manifest_id"])
        assert normalized["source"]["filename"] == title
        if title.endswith(".pdf"):
            assert blocks[0]["structure"]["page"] == 1
    if kind.startswith("social_"):
        assert blocks[0]["structure"]["url"]
        assert blocks[0]["structure"]["published_at"]
    assert result["data"] == original["data"]
    assert result["extracted_text"] == original["extracted_text"]
    assert conn.execute("SELECT data FROM extraction_results WHERE id=%s",(original["id"],)).fetchone()["data"] == original["data"]


def test_normalized_content_stays_separate_from_generated_enrichment(disposable):
    row = disposable.execute("""SELECT
        to_regclass('public.space_item_enrichments') IS NOT NULL AS separate_enrichments,
        has_function_privilege('public','public.attach_normalized_extraction_content()','execute') AS public_execute,
        has_column_privilege('contexo_api','public.extraction_results','normalized_content','update') AS api_update
        """).fetchone()
    assert row == {"separate_enrichments":True,"public_execute":False,"api_update":False}
