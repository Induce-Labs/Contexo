from unittest.mock import patch,Mock
import httpx
import pytest

from app.services.extraction_worker import _extract, _text, _call, saved_text_result, AnyAPIRequestError
from app.services.source_adapters import social_source
from app.services.spaces import _extraction_type


def test_saved_text_keeps_captured_context_and_never_classifies_as_url():
    value = saved_text_result({"text":"Pasted text","title":"Research","source_url":"https://example.com",
                               "source_section":"Selected paragraph","context":{"note":"User note"}})
    assert _text(value)=="Pasted text"
    assert value["source"]["context"]["note"]=="User note"
    assert _extraction_type("text","https://example.com")=="text"


def test_webpage_metadata_and_clean_markdown():
    response={"output":{"found":True,"data":{"url":"https://example.com/final","title":"Article",
        "statusCode":200,"contentType":"text/html","markdown":"# Heading\n- List\n[Link](https://example.com)",
        "html":'<head><link rel="canonical" href="/canonical"><meta name="author" content="Ada"><meta property="article:published_time" content="2020-01-01"></head>'}}}
    with patch("app.services.extraction_worker._run",return_value=response) as provider:
        result,_=_extract("webpage","https://example.com/old","test")
    assert result["source"]["canonical_url"]=="https://example.com/canonical"
    assert result["source"]["original_url"]=="https://example.com/old"
    assert result["source"]["author"]=="Ada" and result["source"]["published_at"]=="2020-01-01"
    assert "html" not in result["data"]
    assert _text(result).startswith("# Heading\n- List")
    assert provider.call_args.args[-1]["onlyMainContent"] is True
    assert provider.call_args.args[-1]["blockAds"] is True


@pytest.mark.parametrize("page,error",[
    ({"statusCode":429},"source_http_429"),
    ({"statusCode":404},"source_http_404"),
    ({"statusCode":200,"contentType":"image/png"},"unsupported_source_content_type"),
    ({"statusCode":200,"markdown":""},"source_content_unavailable"),
])
def test_webpage_errors_are_explicit(page,error):
    with patch("app.services.extraction_worker._run",return_value={"output":{"found":True,"data":page}}):
        with pytest.raises(AnyAPIRequestError) as exc:
            _extract("webpage","https://example.com","test")
    assert exc.value.code==error


@pytest.mark.parametrize("url,platform",[
    ("https://www.linkedin.com/in/example","linkedin"),
    ("https://x.com/example","x"),
    ("https://www.instagram.com/example","instagram"),
])
def test_social_profile_posts_link_to_author_and_keep_metrics(url,platform):
    payload={"profile":{"data":{"id":"person","handle":"example","displayName":"Example","bio":"Profile bio"}},
             "posts":{"data":[{"id":"post","url":url+"/post","text":"post body","createdUtc":123,"likesCount":0,"replyCount":5}]}}
    source=social_source(payload,url,True)
    assert source["platform"]==platform
    post=source["posts"][0]
    assert post["author"]["id"]=="person" and post["published_at"]==123
    assert post["metrics"]=={"likes":0,"comments":5}
    assert "post body" in _text({"normalized_social":source})


def test_provider_specific_author_and_engagement_shapes():
    linkedin = social_source({"data":{"author":"Ada","authorUrl":"https://linkedin.com/in/ada",
        "engagement":{"reactions":12,"comments":3,"reposts":2}}},"https://linkedin.com/posts/ada",False)
    assert linkedin["posts"][0]["author"]["name"]=="Ada"
    assert linkedin["posts"][0]["metrics"]=={"likes":12,"comments":3,"shares":2}
    instagram = social_source({"data":{"owner":"example","userId":"123","displayName":"Example",
        "comments":4,"displayedViews":22,"likes":7,"saves":1}},"https://instagram.com/p/abc",False)
    assert instagram["posts"][0]["author"]["id"]=="123"
    assert instagram["posts"][0]["metrics"]=={"likes":7,"comments":4,"views":22,"bookmarks":1}


def test_webpage_article_json_ld_metadata():
    from app.services.source_adapters import webpage_source
    output={"data":{"url":"https://example.com/article","html":'''<script type="application/ld+json">
        {"@graph":[{"@type":"Article","author":[{"name":"Ada"},{"name":"Grace"}],"datePublished":"2023-01-01"}]}
        </script>'''}}
    metadata=webpage_source(output,"https://example.com/article")
    assert metadata["author"]=="Ada, Grace"
    assert metadata["published_at"]=="2023-01-01"


@pytest.mark.parametrize("error,code",[
    (httpx.ReadTimeout("timeout"),"provider_timeout"),
    (httpx.ConnectError("connection"),"provider_connection_failed"),
])
def test_provider_transport_failure_codes(error,code):
    client=Mock()
    client.post.side_effect=error
    with pytest.raises(AnyAPIRequestError) as exc:
        _call(client,"test","web.scrape",{"url":"https://example.com"})
    assert exc.value.code==code
