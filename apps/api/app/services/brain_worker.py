"""Run the isolated, lease-scoped Brain concept job consumer."""
from __future__ import annotations
import argparse
import json
import logging
import math
from threading import Event
import time

import httpx
import psycopg
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.services.brain_concepts import bounded_passages, classify, concept_request, read_concepts, source_passages
from app.services.embeddings import retry_after_seconds
from app.services.scoped_extraction import Assignment, query

LOG = logging.getLogger(__name__)


def claim(dsn):
    row=query(dsn,"select * from extraction_lease.claim_brain()")
    return Assignment(row[0],row[1],bytes(row[2])) if row else None


PROVIDER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Added to the measured request size for the fields filled in after authorization.
REQUEST_MARGIN_BYTES = 1000
# Refused before any model ran. The provider's documentation does not say whether failures are billed, so
# every other failure is treated as possibly billed.
REJECTED_STATUSES = {400, 401, 402, 403, 404, 413, 422, 429}


def _number(value, kind):
    return kind(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def send(api_key, body):
    """One provider call. Returns (outcome, cost, input tokens, output tokens, response body, error)."""
    try:
        with httpx.Client(timeout=60, trust_env=False) as client:
            response = client.post(PROVIDER_URL, headers={"Authorization": f"Bearer {api_key}"}, json=body)
            response.raise_for_status()
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        return "not_sent", None, None, None, None, exc
    except httpx.HTTPStatusError as exc:
        outcome = "not_sent" if exc.response.status_code in REJECTED_STATUSES else "unknown"
        return outcome, None, None, None, None, exc
    except Exception as exc:
        return "unknown", None, None, None, None, exc
    try:
        answer = response.json()
        usage = answer.get("usage") or {}
        if not answer.get("choices") and not usage:
            raise ValueError("Provider returned neither output nor usage")
    except (ValueError, AttributeError) as exc:
        return "unknown", None, None, None, None, exc
    return ("billed", _number(usage.get("cost"), float), _number(usage.get("prompt_tokens"), int),
            _number(usage.get("completion_tokens"), int), answer, None)


def settle(dsn, spend, capability, outcome, cost, input_tokens, output_tokens):
    """Records what a call cost. The report is idempotent, so a lost connection is retried."""
    for attempt in range(3):
        try:
            query(dsn, "select extraction_lease.brain_settle(%s,%s,%s,%s::numeric,%s,%s)",
                  (spend, capability, outcome, cost, input_tokens, output_tokens))
            return
        except psycopg.OperationalError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def process(dsn, assignment, *, api_key):
    params=assignment.params
    try:
        document,text,legacy_data,kind=query(dsn,"select * from extraction_lease.brain_input(%s,%s,%s)",params)
        passages=source_passages(document,text,legacy_data,kind)
        classification=classify(passages,kind)
        if classification!="usable":
            query(dsn,"select extraction_lease.fail_brain(%s,%s,%s,%s,%s)",(*params,classification,0))
            return
        total=sum(len(p.text) for p in passages)
        passages=bounded_passages(passages)
        read=sum(len(p.text) for p in passages)
        if read<total:
            LOG.warning("Brain source sampled: %d of %d characters",read,total)
        size=len(json.dumps(concept_request("",passages),ensure_ascii=False).encode())+REQUEST_MARGIN_BYTES
        # Consent, switches, eligibility and budget are all rechecked here, immediately before the call.
        decision,spend,model,max_tokens,input_price,output_price,zdr=query(
            dsn,"select * from extraction_lease.brain_authorize(%s,%s,%s,%s)",(*params,size))
        if decision!="authorized":
            LOG.warning("Brain call not authorized (%s)",decision)
            return
        body=concept_request(model,passages,max_tokens=max_tokens)
        body["provider"]={"data_collection":"deny","zdr":zdr,
                          "max_price":{"prompt":float(input_price),"completion":float(output_price),"request":0}}
        outcome,cost,input_tokens,output_tokens,answer,error=send(api_key,body)
        # Recorded before the output is looked at, and needs no job: cancellation cannot lose a cost.
        settle(dsn,spend,assignment.capability,outcome,cost,input_tokens,output_tokens)
        if error is not None:
            raise error
        concepts=read_concepts(answer,passages)
        query(dsn,"select extraction_lease.finish_brain(%s,%s,%s,%s,%s)",(*params,model,Jsonb(concepts)))
    except psycopg.errors.InsufficientPrivilege:
        return
    except Exception as exc:
        LOG.warning("Brain extraction failed (%s)",type(exc).__name__)
        reason="invalid_output" if isinstance(exc,(ValueError,KeyError,IndexError,TypeError,psycopg.errors.InvalidParameterValue)) else "provider_failed"
        delay=retry_after_seconds(exc.response) if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==429 else 0
        try:
            query(dsn,"select extraction_lease.fail_brain(%s,%s,%s,%s,%s)",(*params,reason,delay))
        except psycopg.errors.InsufficientPrivilege:
            pass


def run_once(dsn,api_key):
    assignment=claim(dsn)
    if assignment is None:
        return False
    process(dsn,assignment,api_key=api_key)
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    args=parser.parse_args()
    settings=get_settings()
    if not settings.brain_provider_calls_enabled:
        parser.error("BRAIN_PROVIDER_CALLS_ENABLED is off; the Brain worker does not claim jobs")
    if not settings.derivation_database_url or not settings.openrouter_api_key:
        parser.error("DERIVATION_DATABASE_URL and OPENROUTER_API_KEY are required")
    if args.once:
        run_once(settings.derivation_database_url,settings.openrouter_api_key)
        return
    stop=Event()
    while True:
        try:
            worked=run_once(settings.derivation_database_url,settings.openrouter_api_key)
        except psycopg.Error as exc:
            LOG.warning("Brain worker iteration failed (%s)",type(exc).__name__)
            worked=False
        stop.wait(.25 if worked else 3)


if __name__ == "__main__":
    main()
