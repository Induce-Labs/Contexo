from app.services.hierarchical_chunking import ChunkConfig,build_chunks,tokens


LIMITS = ChunkConfig(parent=250,child=100,overlap=12)


def test_webpage_preserves_heading_paths_and_bounds():
    sentence = "A paragraph about an experiment retains its full sentence and context. "
    markdown = "# Research\n\n## Methods\n\n" + (sentence*8+"\n\n")*6 + "## Results\n\nA short finding."
    rows = build_chunks({},markdown,LIMITS)
    assert rows == build_chunks({},markdown,LIMITS)
    assert ChunkConfig().version != LIMITS.version
    assert any(r["kind"]=="parent" for r in rows)
    assert any(r["locator"]["headings"]==["Research","Methods"] for r in rows)
    assert rows[-1]["locator"]["headings"]==["Research","Results"]
    for row in rows:
        assert row["token_count"]==tokens(row["text"])
        assert row["token_count"]<=(LIMITS.child if row["kind"]=="child" else LIMITS.parent)
        if row.get("parent_ordinal") is not None:
            parent = rows[row["parent_ordinal"]]
            assert parent["kind"]=="parent"
            assert parent["text"][row["start_offset"]:row["end_offset"]]==row["text"]


def test_adjacent_paragraphs_code_and_list_item_stay_together():
    text = "First paragraph.\n\nRelated paragraph.\n\n- List item\n  continuation.\n\n```python\n# not a heading\nprint(1)\n```"
    chunks = build_chunks({},text,LIMITS)
    assert len(chunks)==1
    assert "First paragraph.\n\nRelated paragraph." in chunks[0]["text"]
    assert "- List item\n  continuation." in chunks[0]["text"]
    assert "```python\n# not a heading\nprint(1)\n```" in chunks[0]["text"]


def test_pdf_pages_and_ocr_block_references_are_kept():
    document={"source":{"type":"document"},"blocks":[
        {"ordinal":1,"kind":"heading","origin":"extracted","text":"First page","structure":{"page":1}},
        {"ordinal":2,"kind":"paragraph","origin":"extracted","text":"Page one text","structure":{"page":1}},
        {"ordinal":3,"kind":"paragraph","origin":"ocr","text":"Page two text","structure":{"page":2,"ocr_block":4,"bbox":[1,2,3,4]}},
    ]}
    first,second=build_chunks(document,None,LIMITS)
    assert first["locator"]["page"]==1 and "Page two" not in first["text"]
    assert second["locator"]["page"]==2
    assert second["locator"]["blocks"][0]["ocr_block"]==4
    assert second["locator"]["blocks"][0]["bbox"]==[1,2,3,4]
    assert second["locator"]["blocks"][0]["origin"]=="ocr"


def test_large_table_repeats_headers_and_splits_by_row():
    lines=["| Name | Value |","| --- | --- |",*(f"| entry {n} | value {n} |" for n in range(35))]
    children=[r for r in build_chunks({},"\n".join(lines),LIMITS) if r["kind"]=="child"]
    assert len(children)>1
    assert all(row["text"].startswith("| Name | Value |\n| --- | --- |") for row in children)
    assert [line for row in children for line in row["text"].splitlines()[2:]]==lines[2:]


def test_social_posts_and_reel_transcript_keep_separate_source_locators():
    profile={"id":"42","name":"Research Lab"}
    document={"source":{"type":"social_profile","metadata":{"profile":profile,"bio":"About our work"}},"blocks":[
        {"ordinal":1,"kind":"post","origin":"extracted","text":"First post","structure":{"id":"p1","url":"https://example.com/1"}},
        {"ordinal":2,"kind":"post","origin":"extracted","text":"Second post","structure":{"id":"p2","url":"https://example.com/2"},
         "transcript":{"value":{"data":{"segments":[{"text":"A narrated segment","start":0,"end":5}]}}}},
    ]}
    bio,first,second=build_chunks(document,None,LIMITS)
    assert bio["locator"]["profile"]==profile and "About our work" in bio["text"]
    assert first["locator"]["post_id"]=="p1" and first["text"]=="First post"
    assert second["locator"]["post_url"]=="https://example.com/2"
    assert second["locator"]["blocks"][1]["start"]==0
    assert second["locator"]["blocks"][1]["origin"]=="transcribed"


def test_oversized_unicode_sentence_is_bounded_and_overlapped():
    text="你我他の語📚"*250
    children=[r for r in build_chunks({},text,LIMITS) if r["kind"]=="child"]
    assert len(children)>2
    assert all(r["token_count"]<=LIMITS.child and "�" not in r["text"] for r in children)
    assert children[0]["text"][-4:] in children[1]["text"][:24]


def test_profile_without_posts_retains_identity_locator():
    profile={"id":"42","name":"Research Lab"}
    source={"type":"social_profile","metadata":{"profile":profile,"bio":"About us"}}
    [chunk]=build_chunks({"source":source,"blocks":[]},"Research Lab\nAbout us")
    assert chunk["locator"]["profile"]==profile
    assert chunk["text"]=="Research Lab\nAbout us"
