from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.services.retrieval import RetrievalConfig, SearchRequest, _locator, _rank, _safe_url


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


def test_source_locator_serializes_only_bounded_citation_fields():
    value=_locator({"start":0,"page":2,"post_url":"https://example.com/post","raw_html":"do not expose",
                    "headings":["A"*400]*20,"profile":{"name":"Ada","credentials":"do not expose"}})
    assert value["start"]==0 and value["page"]==2
    assert value["post_url"]=="https://example.com/post" and value["profile"]=={"name":"Ada"}
    assert len(value["headings"])==6 and len(value["headings"][0])==160
    assert "raw_html" not in value
    assert _safe_url("javascript:alert(1)") is None
    assert _safe_url("https://username:secret@example.com/") is None
