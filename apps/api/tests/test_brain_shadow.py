"""Exact-evidence validation for the typed shadow write path. No database or model."""
import hashlib

import pytest

from app.services.brain_concepts import SourcePassage
from app.services.brain_shadow import build_output

TEXT = "The service worker caches requests. A service worker runs in the background."
PASSAGES = [SourcePassage(TEXT, {"kind": "paragraph", "passage_ordinal": 0})]
QUOTE = "The service worker caches requests."


def span(quote=QUOTE):
    return {"locator": PASSAGES[0].locator, "offset": TEXT.index(quote), "length": len(quote),
            "sha256": hashlib.sha256(quote.encode()).hexdigest()}


def candidate(**changes):
    return {"kind": "concept", "name": "Service Worker", "confidence": 0.9, "evidence": [span()], **changes}


def test_single_and_multiple_contributors_keep_their_order():
    second = "A service worker runs in the background."
    rows = build_output([candidate(contributors=[{"name": "service worker", "evidence": [span()]},
                                                 {"name": "Service Worker", "evidence": [span(second)]}])], PASSAGES)
    assert rows[0]["normalized_name"] == "service worker"
    assert [c["label"] for c in rows[0]["evidence"]["contributors"]] == ["service worker", "Service Worker"]
    assert "description" not in rows[0]
    assert build_output([candidate()], PASSAGES)[0]["evidence"]["version"] == 2


def test_no_subjects_is_a_valid_result():
    assert build_output([], PASSAGES) == []


@pytest.mark.parametrize("bad", [
    candidate(kind="topic"), candidate(confidence=0.69), candidate(confidence=float("nan")), candidate(name="  "),
    candidate(evidence=[]), candidate(name="Unmentioned Thing"), candidate(evidence=[{**span(), "sha256": "0" * 64}]),
    candidate(evidence=[{**span(), "offset": 1}]), candidate(evidence=[{**span(), "length": 10_000}]),
    candidate(evidence=[{**span(), "locator": {"kind": "paragraph", "passage_ordinal": 7}}]),
    candidate(evidence=[span(), {**span(), "sha256": "0" * 64}]),
])
def test_one_bad_candidate_rejects_the_whole_batch(bad):
    good = candidate(kind="entity")
    with pytest.raises(ValueError):
        build_output([good, bad], PASSAGES)


def test_duplicate_identity_and_oversized_batch_are_rejected():
    with pytest.raises(ValueError):
        build_output([candidate(), candidate()], PASSAGES)
    with pytest.raises(ValueError):
        build_output([candidate()] * 9, PASSAGES)
