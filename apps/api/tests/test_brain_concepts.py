import hashlib
from unittest.mock import Mock,patch

import httpx

from app.services.brain_concepts import (
    SHADOW_RECIPE_VERSION, SourcePassage, bounded_passages, classify, normalize_name, source_passages, validate_concepts,
)
from app.services import brain_worker


def test_normalization_conservative():
    assert normalize_name('  CUSTOMER   Acquisition! ')=='customer acquisition'
    assert normalize_name('Acquiring Customers')=='customer acquisition'
    assert normalize_name('SEO')=='search engine optimization'
    assert normalize_name('Customer Retention')!='customer acquisition'
    assert normalize_name('C++')!='c'


def test_legacy_webpage_and_document_classification():
    passages=source_passages(None,None,{'data':{'markdown':'Customer acquisition is the process of attracting new customers.'}},'webpage')
    assert classify(passages,'webpage')=='usable'
    assert passages[0].locator['passage_ordinal']==0
    pdf=source_passages(None,None,{'content':[{'type':'paragraph','origin':'ocr','page':3,'text':'Product positioning establishes a distinct market identity.'}]},'document')
    assert pdf[0].locator['page']==3
    assert classify(pdf,'document')=='usable'
    assert classify([], 'image')=='needs_reprocessing'
    assert classify([], 'text')=='no_text'


def test_social_transcript_recovers_evidence():
    source={'data':{'caption':'Introducing our marketing strategy','id':'post1'},'transcript':{'segments':[{'text':'Organic marketing helps companies earn customer trust over time.','start':5}]}}
    passages=source_passages(None,None,source,'social_post')
    assert any('Organic marketing' in p.text and p.locator['origin']=='transcribed' and p.locator['start']==5 for p in passages)


def test_validate_requires_verbatim_evidence_and_deduplicates():
    quote='Customer acquisition is the process of attracting new customers.'
    passages=[SourcePassage(quote,{'page':2})]
    candidate={'name':'Customer Acquisition','description':'Attracting customers','confidence':.91,'passage':0,'quote':quote}
    raw={'concepts':[candidate,{**candidate,'name':'acquiring customers','confidence':.80},{**candidate,'name':'Customer Retention','quote':'Missing evidence here'},{**candidate,'name':'Article'},{**candidate,'name':'Marketing','confidence':.2}]}
    result=validate_concepts(raw,passages)
    assert len(result)==1 and result[0]['normalized_name']=='customer acquisition'
    assert result[0]['evidence']=={'locator':{'page':2},'offset':0,'length':len(quote),'sha256':hashlib.sha256(quote.encode()).hexdigest()}


def test_document_sampling_includes_tail():
    passages=[SourcePassage('x'*4000,{'page':i}) for i in range(12)]
    selected=bounded_passages(passages)
    assert len(selected)==6 and selected[0]==passages[0] and selected[-1]==passages[-1]


def test_worker_skips_unusable_input_without_provider():
    assignment=Mock(params=('job',1,b'cap'))
    with patch.object(brain_worker,'query',side_effect=[(None,'',{},'image'),None]) as db,patch.object(brain_worker,'send') as provider:
        brain_worker.process('dsn',assignment,api_key='key')
    provider.assert_not_called()
    assert db.call_args.args[2][-2]=='needs_reprocessing'


def test_worker_records_cost_then_stores_one_atomic_result():
    assignment=Mock(params=('job',1,b'cap'),capability=b'cap')
    authorized=('authorized','spend','model',2000,0.15,0.6,True)
    answer={'choices':[{'message':{'content':'{"concepts": []}'}}]}
    rows=[(None,'Customer acquisition is a critical marketing activity.',{},'text'),authorized,None,None]
    with patch.object(brain_worker,'query',side_effect=rows) as db,patch.object(brain_worker,'send',return_value=('billed',0.001,10,5,answer,None)) as provider:
        brain_worker.process('dsn',assignment,api_key='key')
    body=provider.call_args.args[1]
    assert body['provider']=={'data_collection':'deny','zdr':True,'max_price':{'prompt':0.15,'completion':0.6,'request':0}}
    assert [c.args[1].split('extraction_lease.')[1].split('(')[0] for c in db.call_args_list]==['brain_input','brain_authorize','brain_settle','finish_brain']


def test_worker_sends_nothing_when_not_authorized():
    assignment=Mock(params=('job',1,b'cap'),capability=b'cap')
    rows=[(None,'Customer acquisition is a critical marketing activity.',{},'text'),('user_limit',None,None,None,None,None,None)]
    with patch.object(brain_worker,'query',side_effect=rows),patch.object(brain_worker,'send') as provider:
        brain_worker.process('dsn',assignment,api_key='key')
    provider.assert_not_called()


def test_provider_failures_are_classified_for_billing():
    def outcome(error=None,status=200,body=None):
        def handler(request):
            if error:
                raise error
            return httpx.Response(status,json=body)
        client=httpx.Client(transport=httpx.MockTransport(handler))
        with patch.object(brain_worker.httpx,'Client',return_value=client):
            return brain_worker.send('key',{})[:2]
    assert outcome(httpx.ConnectError('down'))==('not_sent',None)
    assert outcome(status=429,body={})==('not_sent',None)
    assert outcome(status=500,body={})==('unknown',None)
    assert outcome(httpx.ReadTimeout('slow'))==('unknown',None)
    assert outcome(body={'error':{'message':'no'}})==('unknown',None)
    assert outcome(body={'choices':[{}],'usage':{'cost':0.002}})==('billed',0.002)
    assert outcome(body={'choices':[{}]})==('billed',None)


def test_confidence_boundary_accepts_seventy_percent():
    quote = "Customer acquisition attracts new buyers."
    candidate = {"name": "Customer acquisition", "description": "Attracting buyers",
                 "confidence": .7, "passage": 0, "quote": quote}
    results = validate_concepts({"concepts": [candidate]}, [SourcePassage(quote, {})])
    assert len(results) == 1 and results[0]["confidence"] == .7


def test_v2_rejects_incidental_and_requires_semantic_description():
    from app.services.brain_concepts import EVALUATION_RECIPE_VERSION
    passage = SourcePassage("Service workers run event-driven browser tasks independently. Tuesday at 9 AM. Normal behavior. Settings.", {})
    candidate = {"name": "Service worker", "kind": "concept", "description": "A browser component that handles event-driven tasks.",
                 "confidence": .9, "passage": 0, "quote": "Service workers run event-driven browser tasks independently."}
    raw = {"concepts": [candidate, {**candidate, "name": "Tuesday"}, {**candidate, "name": "9 AM"},
                        {**candidate, "name": "Normal behavior"}, {**candidate, "name": "Settings"},
                        {**candidate, "name": "Browser task", "description": "Browser task"},
                        {**candidate, "kind": "incidental", "name": "Event-driven task"}]}
    output = validate_concepts(raw, [passage], recipe_version=EVALUATION_RECIPE_VERSION)
    assert [(c["normalized_name"], c["kind"]) for c in output] == [("service worker", "concept")]


def test_v2_retains_substantive_entities_and_related_distinct_concepts():
    from app.services.brain_concepts import EVALUATION_RECIPE_VERSION
    passage = SourcePassage("Black Tuesday refers to the historic stock market crash. Authentication verifies identity. Authorization controls access to resources.", {})
    common = {"confidence": .95, "passage": 0}
    raw = {"concepts": [
        {**common, "kind": "entity", "name": "Black Tuesday", "description": "A historical event involving a major market crash.", "quote": "Black Tuesday refers to the historic stock market crash."},
        {**common, "kind": "concept", "name": "Authentication", "description": "The process of verifying a person's identity.", "quote": "Authentication verifies identity."},
        {**common, "kind": "concept", "name": "Authorization", "description": "The mechanism that determines access to protected resources.", "quote": "Authorization controls access to resources."},
    ]}
    output = validate_concepts(raw, [passage], recipe_version=EVALUATION_RECIPE_VERSION)
    assert {c["normalized_name"] for c in output} == {"black tuesday", "authentication", "authorization"}


def test_current_recipe_remains_v1_for_existing_worker_jobs():
    from app.services.brain_concepts import RECIPE_VERSION, EVALUATION_RECIPE_VERSION, extract
    assert RECIPE_VERSION == "brain-v1" and EVALUATION_RECIPE_VERSION == "brain-v2"
    client = Mock()
    client.post.return_value.json.return_value = {"choices": [{"message": {"content": '{"concepts": []}'}}]}
    assert extract(client, "test", "test", []) == []
    baseline = client.post.call_args.kwargs["json"]["messages"][0]["content"]
    assert extract(client, "test", "test", [], recipe_version=EVALUATION_RECIPE_VERSION) == []
    assert client.post.call_args.kwargs["json"]["messages"][0]["content"] != baseline
def test_shadow_description_is_the_validated_source_quote():
    quote = "Docker packages applications and their dependencies into portable containers."
    raw = {"concepts": [{"name": "Docker", "kind": "entity", "confidence": .9, "passage": 0,
                         "description": "Docker automatically makes every application secure.", "quote": quote}]}
    accepted = validate_concepts(raw, [SourcePassage(quote, {"passage_ordinal": 0})],
                                 recipe_version=SHADOW_RECIPE_VERSION)
    assert accepted[0]["description"] == quote
    assert accepted[0]["kind"] == "entity"
    raw["concepts"][0]["quote"] = quote[:-1]
    assert validate_concepts(raw, [SourcePassage(quote, {})], recipe_version=SHADOW_RECIPE_VERSION) == []


def test_acquisition_discipline_does_not_merge_with_strategy():
    assert normalize_name("Acquiring customers") == normalize_name("Customer acquisition")
    assert normalize_name("Customer acquisition strategy") != normalize_name("Customer acquisition")
