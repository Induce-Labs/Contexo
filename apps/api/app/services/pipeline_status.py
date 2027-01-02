"""What to show for a Collection member, derived from the stored extraction and indexing records.

Nothing new is stored: the values combine the membership state, its queued job and the indexing job.
"""
from __future__ import annotations


def extraction_status(state: str | None, *, retry_scheduled: bool = False, extractable: bool = True,
                      no_text: bool = False) -> str:
    if state is None:
        return "not_started" if extractable else "nothing_to_extract"
    if retry_scheduled and state in {"failed", "pending"}:
        return "retrying"
    if state == "completed" and no_text:
        return "nothing_to_extract"
    return state


def indexing_status(status: str | None, attempts: int | None) -> str | None:
    return "retrying" if status == "pending" and attempts else status


def extractable(content_type: str, *, has_url: bool, has_saved_text: bool, has_file: bool) -> bool:
    """Mirrors the items that spaces.add_items skips."""
    return has_saved_text if content_type == "text" else has_url or has_file


def source_status(searchable: bool, partial: bool, extraction: list[str], indexing: list[str]) -> str:
    """One value for a source that may belong to several Collections."""
    if searchable:
        return "partially_extracted" if partial else "indexed"
    for value in ("retrying",):
        if value in extraction or value in indexing:
            return value
    if "running" in extraction or "running" in indexing:
        return "processing"
    if "pending" in extraction or "pending" in indexing:
        return "queued"
    if "failed" in extraction:
        return "extraction_failed"
    if "dead" in indexing:
        return "indexing_failed"
    if "nothing_to_extract" in extraction or "skipped" in indexing:
        return "nothing_to_extract"
    return "not_started"
