"""Which parts of a source reach the extraction model. Synthetic text only; no model, database or network."""
import hashlib
import json
import logging
from unittest.mock import Mock, patch

import pytest

from app.services import brain_worker
from app.services.brain_concepts import (
    MAX_INPUT_CHARS, MAX_PASSAGE_BYTES, SourcePassage, bounded_passages, concept_request, source_passages,
    validate_concepts,
)


def sentence(i):
    return f"Point {i:05d} explains how component {i} behaves under load and why that matters."


def paragraphs(chars, size):
    out, i, total = [], 0, 0
    while total < chars:
        text = ""
        while len(text) < size:
            text += sentence(i) + " "
            i += 1
        out.append(text.strip())
        total += len(out[-1])
    return out


def webpage(chars, size=400):
    text = "\n\n".join(f"## Section {n}\n\n{p}" for n, p in enumerate(paragraphs(chars, size)))
    return source_passages({"source": {"type": "webpage"},
                            "blocks": [{"kind": "paragraph", "origin": "extracted", "ordinal": 1, "text": text}]},
                           "", None, "webpage")


def pdf(chars, size=900):
    blocks = [{"kind": "paragraph", "origin": "extracted", "ordinal": n, "text": p, "structure": {"page": 1 + n // 3}}
              for n, p in enumerate(paragraphs(chars, size), 1)]
    return source_passages({"source": {"type": "document"}, "blocks": blocks}, "", None, "document")


def lines(count):
    blocks = [{"kind": "line", "origin": "ocr", "ordinal": n, "text": sentence(n)[:60]} for n in range(1, count + 1)]
    return source_passages({"source": {"type": "document"}, "blocks": blocks}, "", None, "document")


def unbroken(chars):
    return source_passages(None, " ".join(paragraphs(chars, 400)), None, "text")


SOURCES = {
    "short web page": lambda: webpage(3000), "web page 30k": lambda: webpage(30000),
    "web page 100k": lambda: webpage(100000), "short PDF": lambda: pdf(5000), "PDF 80k": lambda: pdf(80000),
    "800 lines": lambda: lines(800), "20,000 lines": lambda: lines(20000),
    "unbroken 100k": lambda: unbroken(100000), "very large 2M": lambda: webpage(2_000_000, 1500),
}


def size(passages):
    return sum(len(p.text) for p in passages)


@pytest.mark.parametrize("name", SOURCES)
def test_selection_is_bounded_ordered_and_traceable(name):
    passages = SOURCES[name]()
    selected = bounded_passages(passages)
    ordinals = [p.locator["passage_ordinal"] for p in selected]
    assert ordinals == sorted(set(ordinals))
    # The very same passages: text, page, headings and ordinal are untouched.
    assert all(p is passages[p.locator["passage_ordinal"]] for p in selected)
    assert size(selected) <= MAX_INPUT_CHARS
    body = concept_request("", selected)["messages"][1]["content"]
    assert len(body.encode()) <= MAX_PASSAGE_BYTES
    if size(passages) <= MAX_INPUT_CHARS:
        assert selected == passages
    else:
        assert size(selected) >= 0.8 * MAX_INPUT_CHARS  # whole passages only, so some space can stay unused
        assert ordinals[0] == 0 and ordinals[-1] == len(passages) - 1


@pytest.mark.parametrize("name", [n for n in SOURCES if not n.startswith(("short", "unbroken"))])
def test_every_tenth_of_a_long_source_is_read(name):
    passages = SOURCES[name]()
    chosen = {p.locator["passage_ordinal"] for p in bounded_passages(passages)}
    total, at, tenths = size(passages), 0, set()
    for i, passage in enumerate(passages):
        if i in chosen:
            tenths |= {min(9, at * 10 // total), min(9, (at + len(passage.text) - 1) * 10 // total)}
        at += len(passage.text)
    assert tenths == set(range(10))


def test_text_without_breaks_is_read_in_six_places():
    # Its passages are 4,000 characters each, so only six fit and whole tenths can be missed. A known limit.
    passages = SOURCES["unbroken 100k"]()
    ordinals = [p.locator["passage_ordinal"] for p in bounded_passages(passages)]
    assert len(ordinals) == 6 and ordinals[0] == 0 and ordinals[-1] == len(passages) - 1
    assert any(0.4 < i / len(passages) < 0.6 for i in ordinals)
    # No unread stretch is longer than the six evenly spaced passages left before.
    assert max(b - a - 1 for a, b in zip(ordinals, ordinals[1:])) <= 4


def test_a_section_the_six_passage_rule_skipped_now_reaches_the_model():
    passages = webpage(100000)
    old = {round(i * (len(passages) - 1) / 5) for i in range(6)}
    selected = bounded_passages(passages)
    new = {p.locator["passage_ordinal"] for p in selected}
    missed = sorted(new - old)
    assert len(missed) > 40
    target = next(passages[i] for i in missed if passages[i].locator["kind"] == "text"
                  and len(passages) * 0.4 < i < len(passages) * 0.6)
    assert target.text in json.loads(concept_request("", selected)["messages"][1]["content"])[selected.index(target)]["text"]
    # Evidence quoted from it resolves to the same place in the full source.
    quote = target.text[:60]
    [found] = validate_concepts({"concepts": [{"name": "component load", "description": "How a component behaves.",
                                               "confidence": 0.9, "passage": selected.index(target), "quote": quote}]},
                                selected)
    evidence = found["evidence"]
    source = passages[evidence["locator"]["passage_ordinal"]]
    assert source.text[evidence["offset"]:evidence["offset"] + evidence["length"]] == quote
    assert evidence["sha256"] == hashlib.sha256(quote.encode()).hexdigest()


def test_pdf_pages_survive_selection():
    pages = [p.locator["page"] for p in bounded_passages(pdf(80000))]
    assert pages == sorted(pages) and pages[0] == 1 and len(set(pages)) > 10


@pytest.mark.parametrize("text", ["a", "ab\n"])
def test_many_tiny_lines_stay_under_the_request_limit(text):
    passages = [SourcePassage(text, {"passage_ordinal": i}) for i in range(30000)]
    selected = bounded_passages(passages)
    assert selected[0] is passages[0] and selected[-1] is passages[-1]
    assert len(concept_request("", selected)["messages"][1]["content"].encode()) <= MAX_PASSAGE_BYTES


@pytest.mark.parametrize("chars,sampled", [(3000, False), (100000, True)])
def test_the_worker_reports_sampling_with_counts_only(chars, sampled, caplog):
    text = "\n\n".join(paragraphs(chars, 400))
    refused = ("off", None, None, None, None, None, None)
    queries = Mock(side_effect=[(None, text, {}, "text"), refused])
    with patch.object(brain_worker, "query", queries), patch.object(brain_worker, "send") as send, \
            caplog.at_level(logging.WARNING, logger=brain_worker.LOG.name):
        brain_worker.process("dsn", Mock(params=("job", 1, b"cap")), api_key="key")
    send.assert_not_called()
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("Brain source sampled: ") for m in messages) == sampled
    assert not any("Point 00000" in m for m in messages)


def test_empty_source():
    assert bounded_passages([]) == []
