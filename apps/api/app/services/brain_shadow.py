"""Shadow write path for typed Brain concepts. No worker loop, model call or deployment grant.

`extract` is supplied by the caller and returns candidates in the shape the shadow evaluators emit:
{kind, name, confidence, evidence: [span]} or {..., contributors: [{name, evidence: [span]}]}.
Every span is checked against the selected source before anything is written; one bad span rejects the batch.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re

import psycopg
from psycopg.types.json import Jsonb

from app.services.brain_concepts import MAX_CONCEPTS, MIN_CONFIDENCE, classify, normalize_name, source_passages
from app.services.scoped_extraction import Assignment

LOG = logging.getLogger(__name__)
RECIPE = "brain-v2-shadow"
# Change this when source_passages changes how it splits or locates text.
RESOLVER = "source-passages-v1"


def _verify_span(span, by_ordinal) -> str:
    if not isinstance(span, dict) or not isinstance(span.get("locator"), dict):
        raise ValueError("Evidence span has no locator")
    passage = by_ordinal.get(span["locator"].get("passage_ordinal"))
    offset, length = span.get("offset"), span.get("length")
    if passage is None or passage.locator != span["locator"] or type(offset) is not int or type(length) is not int:
        raise ValueError("Evidence does not resolve to the selected source")
    if offset < 0 or length < 1 or offset + length > len(passage.text):
        raise ValueError("Evidence offsets are out of range")
    quote = passage.text[offset:offset + length]
    if hashlib.sha256(quote.encode()).hexdigest() != span.get("sha256"):
        raise ValueError("Evidence digest does not match the source")
    return quote


def _names(label: str, quotes: list[str]) -> bool:
    words = r"\s+".join(map(re.escape, label.split()))
    return any(re.search(rf"(?<!\w){words}(?!\w)", quote.replace("’", "'"), re.IGNORECASE) for quote in quotes)


def build_output(candidates, passages) -> list[dict]:
    """Validated rows for finish_brain_shadow. Raises ValueError rather than dropping anything."""
    if not isinstance(candidates, list) or len(candidates) > MAX_CONCEPTS:
        raise ValueError("Invalid candidate list")
    by_ordinal = {p.locator.get("passage_ordinal"): p for p in passages}
    rows, seen = [], set()
    for candidate in candidates:
        if not isinstance(candidate, dict):
            raise ValueError("Invalid candidate")
        kind, name, confidence = (candidate.get(k) for k in ("kind", "name", "confidence"))
        if kind not in ("concept", "entity") or not isinstance(name, str) or not 1 <= len(name.strip()) <= 160:
            raise ValueError("Invalid candidate type or name")
        if type(confidence) not in (int, float) or not math.isfinite(confidence) or not MIN_CONFIDENCE <= confidence <= 1:
            raise ValueError("Invalid candidate confidence")
        normalized = normalize_name(name)
        if not 1 <= len(normalized) <= 160 or (kind, normalized) in seen:
            raise ValueError("Empty or duplicate identity")
        seen.add((kind, normalized))
        contributors = candidate.get("contributors") or [{"name": name, "evidence": candidate.get("evidence")}]
        verified = []
        for contributor in contributors:
            label = contributor.get("name") if isinstance(contributor, dict) else None
            spans = contributor.get("evidence") if isinstance(contributor, dict) else None
            if not isinstance(label, str) or not label.strip() or not isinstance(spans, list) or not spans:
                raise ValueError("Contributor has no label or evidence")
            if not _names(label.strip().replace("’", "'"), [_verify_span(span, by_ordinal) for span in spans]):
                raise ValueError("Evidence never names its contributor")
            verified.append({"label": label.strip(),
                             "spans": [{k: span[k] for k in ("locator", "offset", "length", "sha256")} for span in spans]})
        rows.append({"kind": kind, "name": name.strip(), "normalized_name": normalized, "confidence": confidence,
                     "evidence": {"version": 2, "resolver": RESOLVER, "contributors": verified}})
    return rows


# `run(statement, params)` executes one statement in its own transaction and returns the first row.
def claim(run):
    row = run("select * from extraction_lease.claim_brain_shadow()", ())
    return Assignment(row[0], row[1], bytes(row[2])) if row else None


def process(run, assignment, *, extract, model: str) -> str:
    """Returns completed, skipped, failed or stale."""
    params = assignment.params
    try:
        document, text, legacy_data, kind = run("select * from extraction_lease.brain_input(%s,%s,%s)", params)
        passages = source_passages(document, text, legacy_data, kind)
        classification = classify(passages, kind)
        if classification != "usable":
            run("select extraction_lease.fail_brain(%s,%s,%s,%s,%s)", (*params, classification, 0))
            return "skipped"
        rows = build_output(extract(passages), passages)
        run("select extraction_lease.finish_brain_shadow(%s,%s,%s,%s,%s)", (*params, model, Jsonb(rows)))
        return "completed"
    except psycopg.errors.InsufficientPrivilege:
        return "stale"
    except Exception as exc:
        LOG.warning("Shadow Brain processing failed (%s)", type(exc).__name__)
        invalid = (ValueError, KeyError, IndexError, TypeError, psycopg.errors.InvalidParameterValue)
        try:
            run("select extraction_lease.fail_brain(%s,%s,%s,%s,%s)",
                (*params, "invalid_output" if isinstance(exc, invalid) else "provider_failed", 0))
        except psycopg.errors.InsufficientPrivilege:
            return "stale"
        return "failed"
