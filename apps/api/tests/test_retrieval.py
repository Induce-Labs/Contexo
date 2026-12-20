from uuid import uuid4
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.core.errors import NotFoundError
from app.services import retrieval
from app.services.retrieval import (
    RetrievalConfig, SearchQuery, SearchRequest, _locator, _rank, _safe_url, _scope,
    search_granted_spaces,
)


def test_rank_fuses_signals_and_breaks_ties_deterministically():
    first,second,third=uuid4(),uuid4(),uuid4()
    lexical=[{"chunk_id":first},{"chunk_id":second}]
    semantic=[{"chunk_id":third},{"chunk_id":second}]
    order,signals=_rank(lexical,semantic,RetrievalConfig())
    assert order==[second,*sorted([first,third],key=str)]
    assert signals[second]==["lexical","semantic"]
    weighted,_=_rank(lexical,semantic,RetrievalConfig(semantic_weight=10))
    assert weighted.index(third)<weighted.index(first)


@pytest.mark.parametrize("args",[
    {"query":"   "},{"limit":21},{"space_ids":[]},{"date_from":"2025-12-01","date_to":"2025-11-01"},
    {"owner_id":"not-a-client-supplied-scope"},
])
def test_search_contract_rejects_invalid_scope_or_budget(args):
    with pytest.raises(ValidationError):
        SearchRequest(**({"query":"test","space_ids":[uuid4()]}|args))


def test_grant_search_can_scope_more_than_ten_spaces_without_bypassing_owner_check():
    spaces = [uuid4() for _ in range(11)]
    conn = Mock()
    rows = conn.execute.return_value.fetchall
    rows.return_value = [{"id": space,"name":"Test"} for space in spaces]
    assert _scope(conn,"owner",spaces,allow_all=True)["spaces"] == spaces
    assert conn.execute.call_args.args[1] == ("owner",spaces)
    rows.return_value.pop()
    with pytest.raises(NotFoundError):
        _scope(conn,"owner",spaces,allow_all=True)
    with pytest.raises(ValidationError):
        SearchRequest(query="test",space_ids=spaces)


def test_grant_search_without_spaces_returns_no_evidence_without_querying():
    conn = Mock()
    result = search_granted_spaces(conn,"owner",[],SearchQuery(query="anything"),None,RetrievalConfig())
    assert result["status"] == "no_evidence"
    assert result["coverage"]["spaces_requested"] == 0
    conn.execute.assert_not_called()


def test_semantic_search_excludes_lexical_candidates(monkeypatch):
    space, lexical, semantic = uuid4(), uuid4(), uuid4()
    conn = Mock()
    conn.execute.side_effect = [
        Mock(**{"fetchall.return_value": [{"id": space, "name": "Test"}]}),
        Mock(**{"fetchone.return_value": {"has_candidates": True, "lexical_ids": [lexical]}}),
        Mock(**{"fetchall.return_value": [{"chunk_id": semantic, "meets_threshold": True}]}),
        Mock(**{"fetchall.return_value": [{"chunk_id": semantic, "item_id": semantic,
            "content_sha256": "semantic", "space_ids": [space]}]}),
    ]
    monkeypatch.setattr(retrieval,"EmbeddingConfig",Mock(**{"from_settings.return_value":
        Mock(provider="test",model="test",dimensions=1,version="test")}))
    monkeypatch.setattr(retrieval,"_query_vector",lambda *args: [1.0])
    monkeypatch.setattr(retrieval,"_evidence",lambda row: {"item_id": row["item_id"],
        "passage": "test", "passage_truncated": False})
    result = search_granted_spaces(conn,"owner",[space],SearchQuery(query="test",search_mode="semantic"),None,RetrievalConfig())
    assert result["retrieval_mode"] == "semantic"
    assert [entry["item_id"] for entry in result["evidence"]] == [semantic]
    assert result["evidence"][0]["match_signals"] == ["semantic"]


def test_semantic_search_reports_unavailable_without_embeddings(monkeypatch):
    space = uuid4()
    conn = Mock()
    conn.execute.side_effect = [
        Mock(**{"fetchall.return_value": [{"id": space, "name": "Test"}]}),
        Mock(**{"fetchone.return_value": {"has_candidates": True, "lexical_ids": [uuid4()]}}),
    ]
    monkeypatch.setattr(retrieval,"EmbeddingConfig",Mock())
    monkeypatch.setattr(retrieval,"_query_vector",lambda *args: None)
    result = search_granted_spaces(conn,"owner",[space],SearchQuery(query="test",search_mode="semantic"),None,RetrievalConfig())
    assert result["status"] == "unavailable"
    assert result["evidence"] == []


@pytest.mark.parametrize("results,valid",[
    ([{"index":1,"relevance_score":0.8},{"index":0,"relevance_score":0.1}],True),
    ([{"index":1,"relevance_score":0.8},{"index":1,"relevance_score":0.1}],False),
    ([{"index":2,"relevance_score":0.8},{"index":0,"relevance_score":0.1}],False),
    ([{"index":1,"relevance_score":float("nan")},{"index":0,"relevance_score":0.1}],False),
])
def test_reranker_validates_response_indices_and_scores(monkeypatch,results,valid):
    first,second=uuid4(),uuid4()
    client=Mock()
    client.__enter__=Mock(return_value=client)
    client.__exit__=Mock(return_value=None)
    client.post.return_value.json.return_value={"results":results}
    monkeypatch.setattr(retrieval.httpx,"Client",Mock(return_value=client))
    settings=Mock(openrouter_api_key="test",retrieval_rerank_model="cohere/rerank-5-pro")
    scores=retrieval._rerank("question",[first,second],{
        first:{"passage":"one"},second:{"passage":"two"}},settings)
    assert scores==({first:0.1,second:0.8} if valid else None)
    assert client.post.call_args.kwargs["json"]["documents"]==["one","two"]


@pytest.mark.parametrize("scores,include_exact,expected,status",[
    ((0.01,0.85),False,["relevant"],"ok"),
    ((0.01,0.1),False,[],"no_evidence"),
    ((0.01,0.1),True,["relevant"],"ok"),
])
def test_rerank_filters_unrelated_keyword_results(monkeypatch,scores,include_exact,expected,status):
    space, relevant, irrelevant=uuid4(),uuid4(),uuid4()
    conn=Mock()
    conn.execute.side_effect=[
        Mock(**{"fetchall.return_value":[{"id":space,"name":"Test"}]}),
        Mock(**{"fetchone.return_value":{"has_candidates":True,"lexical_ids":[irrelevant,relevant],
            "lexical_exact_ids":[relevant] if include_exact else []}}),
        Mock(**{"fetchall.return_value":[
            {"chunk_id":irrelevant,"item_id":irrelevant,"content_sha256":"irrelevant","space_ids":[space]},
            {"chunk_id":relevant,"item_id":relevant,"content_sha256":"relevant","space_ids":[space]},
        ]}),
    ]
    monkeypatch.setattr(retrieval,"EmbeddingConfig",Mock())
    monkeypatch.setattr(retrieval,"_query_vector",lambda *args:None)
    monkeypatch.setattr(retrieval,"_rerank",lambda *args:{irrelevant:scores[0],relevant:scores[1]})
    monkeypatch.setattr(retrieval,"_evidence",lambda row:{"item_id":row["item_id"],
        "passage":"test","passage_truncated":False})
    settings=Mock(retrieval_rerank_enabled=True,retrieval_rerank_threshold=0.35,
                  retrieval_rerank_model="cohere/rerank-5-pro")
    result=search_granted_spaces(conn,"owner",[space],SearchQuery(query="test"),settings,RetrievalConfig())
    assert result["reranker"]["status"]=="completed"
    assert result["status"]==status
    assert [entry["item_id"] for entry in result["evidence"]]==[relevant for _ in expected]
    if expected:
        assert result["evidence"][0]["rerank_score"]==scores[1]


def test_grant_search_prioritizes_a_related_passage_from_a_missing_space(monkeypatch):
    first, second = uuid4(), uuid4()
    anchor, same_space, related = uuid4(), uuid4(), uuid4()
    conn = Mock()
    conn.execute.side_effect = [
        Mock(**{"fetchall.return_value": [{"id": first, "name": "First"}, {"id": second, "name": "Second"}]}),
        Mock(**{"fetchone.return_value": {"has_candidates": True, "lexical_ids": [anchor, same_space]}}),
        Mock(**{"fetchall.return_value": []}),
        Mock(**{"fetchall.return_value": [
            {"chunk_id": anchor, "item_id": anchor, "content_sha256": "anchor", "space_ids": [first]},
            {"chunk_id": same_space, "item_id": same_space, "content_sha256": "same", "space_ids": [first]},
        ]}),
        Mock(**{"fetchall.return_value": [
            {"chunk_id": related, "item_id": related, "content_sha256": "related", "space_ids": [second]},
        ]}),
    ]
    config = Mock(provider="test",model="test",dimensions=1,version="test")
    monkeypatch.setattr(retrieval,"EmbeddingConfig",Mock(**{"from_settings.return_value": config}))
    monkeypatch.setattr(retrieval,"_query_vector",lambda *args: [1.0])
    monkeypatch.setattr(retrieval,"_evidence",lambda row: {"item_id": row["item_id"],
                                                        "passage": "test", "passage_truncated": False})
    find_related = Mock(return_value=[{"chunk_id": related}])
    monkeypatch.setattr(retrieval,"_related_chunks",find_related)

    result = search_granted_spaces(conn,"owner",[first,second],SearchQuery(query="test",limit=2),None,RetrievalConfig())

    assert find_related.call_args.args[-2:] == (anchor,[second])
    assert [entry["item_id"] for entry in result["evidence"]] == [anchor,related]
    assert result["evidence"][1]["match_signals"] == ["related_source"]
    assert [entry["sources"] for entry in result["coverage"]["by_space"]] == [1,1]


def test_source_locator_serializes_only_bounded_citation_fields():
    value=_locator({"start":0,"page":2,"post_url":"https://example.com/post","raw_html":"do not expose",
                    "headings":["A"*400]*20,"profile":{"name":"Ada","credentials":"do not expose"}})
    assert value["start"]==0 and value["page"]==2
    assert value["post_url"]=="https://example.com/post" and value["profile"]=={"name":"Ada"}
    assert len(value["headings"])==6 and len(value["headings"][0])==160
    assert "raw_html" not in value
    assert _safe_url("javascript:alert(1)") is None
    assert _safe_url("https://username:secret@example.com/") is None
