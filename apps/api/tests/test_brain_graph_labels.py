"""A merged concept is shown under one fixed name, whatever order the database returns rows in. No database."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from app.services import brain_graph


def _id(number):
    return UUID(int=number)


SPACE, FIRST, SECOND = _id(100), _id(1), _id(2)


def _row(item, identity, label):
    return {"space_id": SPACE, "item_id": _id(item), "title": f"item {item}", "content_type": "text",
            "source_domain": None, "added_at": datetime(2026, 1, 1, tzinfo=timezone.utc), "result_id": _id(item + 50),
            "identity_id": identity, "kind": "concept", "label": label, "normalized_name": label.casefold(),
            "confidence": 0.9}


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=None):
        if "app_users" in sql:
            found = [{"id": _id(9)}]
        elif "FROM spaces" in sql:
            found = [{"id": SPACE, "name": "Space"}]
        elif "brain_visible" in sql:
            found = self.rows
        elif "brain_identity_decisions" in sql:
            found = [{"left_id": FIRST, "right_id": SECOND, "decision": "same"}]
        else:
            found = [{"total": 0}]

        class Cursor:
            def fetchall(_):
                return found

            def fetchone(_):
                return found[0]

        return Cursor()


def test_a_merged_concept_keeps_one_name_in_any_row_order():
    rows = [_row(10, FIRST, "COFFEE"), _row(11, SECOND, "Java"), _row(12, FIRST, "coffee"), _row(13, FIRST, "Coffee")]
    for order in (rows, rows[::-1], rows[1:] + rows[:1]):
        graph = brain_graph.Graph(_Conn(order), "someone")
        node = graph.nodes[f"concept:{FIRST}"]
        # Not the all-capitals spelling, and never the name of the identity merged into it.
        assert (node["label"], node["normalized_name"]) == ("Coffee", "coffee")
        assert len(node["item_ids"]) == 4
