from unittest.mock import Mock
import httpx

import pytest

from app.services.content_derivation import (
    EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, _request_embeddings, _text_spans,
)
from app.services.embeddings import EmbeddingConfig,PartialEmbeddingBatch,request_embeddings,retry_after_seconds


def test_spans_have_stable_offsets_and_preserve_source():
    text = ("A" * 80 + "\n" + "B" * 90 + "\n") * 3
    spans = list(_text_spans(text,100))
    assert spans == list(_text_spans(text,100))
    assert all(end-start <= 100 and text[start:end] == content for start,end,content in spans)
    assert "".join(content for _,_,content in spans) == text


@pytest.mark.parametrize("model",[EMBEDDING_MODEL,"text-embedding-3-small"])
def test_openrouter_accepts_model_alias_and_orders_vectors(model):
    client = Mock()
    first = [0.1] * EMBEDDING_DIMENSIONS
    second = [0.2] * EMBEDDING_DIMENSIONS
    client.post.return_value.json.return_value = {
        "model":model,"data":[{"index":1,"embedding":second},{"index":0,"embedding":first}],
    }
    assert _request_embeddings(client,"test-key",["first","second"]) == [first,second]


@pytest.mark.parametrize("vector",[[0.1], [float("nan")] * EMBEDDING_DIMENSIONS])
def test_invalid_embedding_vector_is_rejected(vector):
    client = Mock()
    client.post.return_value.json.return_value = {
        "model":EMBEDDING_MODEL,"data":[{"index":0,"embedding":vector}],
    }
    with pytest.raises(PartialEmbeddingBatch) as error:
        _request_embeddings(client,"test-key",["test"])
    assert error.value.vectors=={}


def test_configured_endpoint_and_partial_batch_keep_valid_vector_only():
    client=Mock()
    client.post.return_value.json.return_value={
        "model":"text-embedding-3-large",
        "data":[{"index":0,"embedding":[1,2]},{"index":1,"embedding":[1]},
                {"index":2,"embedding":[1,1]},{"index":2,"embedding":[3,3]}],
    }
    config=EmbeddingConfig("openai","text-embedding-3-large",2,"test")
    with pytest.raises(PartialEmbeddingBatch) as error:
        request_embeddings(client,"test-key",["one","two","three"],config)
    assert error.value.vectors=={0:[1,2]}
    assert client.post.call_args.args==("https://api.openai.com/v1/embeddings",)
    assert client.post.call_args.kwargs["json"]["dimensions"]==2


@pytest.mark.parametrize("header,seconds",[("120",120),("999999",3600),("invalid",0)])
def test_retry_after_is_safe_and_bounded(header,seconds):
    assert retry_after_seconds(httpx.Response(429,headers={"Retry-After":header}))==seconds
