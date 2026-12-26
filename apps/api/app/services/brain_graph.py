"""Read-only unified Brain graph: one graph per user, Spaces as regions.

Every view is built from brain_visible() (migration 076), so graph, search, counts, details and evidence
share one visibility rule. `allowed` is the caller's authorized Space set, chosen on the server
(None means all of the owner's Spaces). Request filters only ever narrow what is already visible.
Nothing here writes, enqueues work or calls a model.
"""
from __future__ import annotations

import base64
import hashlib
from datetime import datetime
from uuid import UUID

from app.core.errors import AppError, NotFoundError
from app.services.brain_concepts import source_passages

# No typed recipe is approved for serving, so only brain-v1 associations are read. Fixtures pass their own.
TYPED_RECIPE: str | None = None
ITEM_PAGE = 300  # unfiled items per page
SPACE_PAGE = 25  # items per Space in the overview
NODE_BUDGET = 1200


def _owner(conn, user_id):
    row = conn.execute("SELECT id FROM app_users WHERE auth_subject=%s", (user_id,)).fetchone()
    return row["id"] if row else None


def _shown(spelling):
    """Which of a concept's spellings to display: one that is not all capitals, then alphabetical."""
    label, _ = spelling
    return label.isupper(), label


def _time(value):
    return value.isoformat() if isinstance(value, datetime) else value


class _Union:
    """Groups identities joined by `same`, never putting a `different` pair in one group."""

    def __init__(self, ids, different):
        self.parent = {i: i for i in ids}
        self.members = {i: {i} for i in ids}
        self.different = different

    def find(self, i):
        while self.parent[i] != i:
            i = self.parent[i]
        return i

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a == b or any(frozenset((x, y)) in self.different for x in self.members[a] for y in self.members[b]):
            return
        keep, drop = sorted((a, b), key=str)
        self.parent[drop] = keep
        self.members[keep] |= self.members.pop(drop)


class Graph:
    """The caller's visible graph, assembled in memory from one consistent read."""

    def __init__(self, conn, user_id, *, allowed=None, typed_recipe=TYPED_RECIPE):
        self.conn, self.owner = conn, _owner(conn, user_id)
        self.allowed = None if allowed is None else [UUID(str(s)) for s in allowed]
        self.spaces = conn.execute(
            "SELECT id,name FROM spaces WHERE owner_id=%s AND (%s::uuid[] IS NULL OR id=ANY(%s::uuid[])) "
            "ORDER BY created_at,id", (self.owner, self.allowed, self.allowed)).fetchall()
        self._read(typed_recipe)

    def _read(self, typed_recipe):
        """The whole visible graph. `brain_graph_read.LazyGraph` reads only what a view asks for."""
        self.rows = self.conn.execute("SELECT * FROM public.brain_visible(%s,%s::uuid[],%s)",
                                      (self.owner, self.allowed, typed_recipe)).fetchall()
        kinds = {r["identity_id"]: r["kind"] for r in self.rows if r["identity_id"] and r["kind"] != "untyped"}
        decisions = self.conn.execute(
            "SELECT left_id,right_id,decision FROM brain_identity_decisions WHERE owner_id=%s AND revoked_at IS NULL "
            "ORDER BY created_at,id", (self.owner,)).fetchall() if kinds else []
        self._build(kinds, decisions)

    # A view states what it needs before answering. The full graph already has everything.
    def load(self, **needed):
        pass

    def load_all(self):
        pass

    def _build(self, kinds, decisions, stats=()):
        visible = [d for d in decisions if d["left_id"] in kinds and d["right_id"] in kinds]
        self.different = {frozenset((d["left_id"], d["right_id"])) for d in visible if d["decision"] == "different"}
        union = _Union(kinds, self.different)
        for d in visible:
            if d["decision"] == "same" and kinds[d["left_id"]] == kinds[d["right_id"]]:
                union.join(d["left_id"], d["right_id"])
        self.union, self.kinds = union, kinds

        self.items, self.nodes, self.mentions = {}, {}, {}
        self.added = {}  # when each item was added to each Space
        spelled = {}  # typed identity -> (label, normalized name)
        for r in self.rows:
            item_id = f"item:{r['item_id']}"
            item = self.items.setdefault(item_id, {
                "id": item_id, "type": "item", "item_id": str(r["item_id"]), "label": r["title"],
                "content_type": r["content_type"], "source_domain": r["source_domain"], "space_ids": set(),
                "added_at": r["added_at"]})
            item["space_ids"].add(str(r["space_id"]))
            self.added[item_id, str(r["space_id"])] = r["added_at"]
            item["added_at"] = max(item["added_at"], r["added_at"])
            if not r["identity_id"]:
                continue
            if r["kind"] == "untyped":
                # One topic per association: untyped names are never shared.
                node_id, kind, group = f"topic:{r['result_id']}:{r['identity_id']}", "topic", {r["identity_id"]}
                label = r["label"]
            else:
                root = union.find(r["identity_id"])
                group = union.members[root]
                node_id, kind = f"{r['kind']}:{root}", r["kind"]
                label = None
            node = self.nodes.setdefault(node_id, {
                "id": node_id, "type": kind, "label": label or r["label"], "identity_ids": group,
                "normalized_name": r["normalized_name"], "space_ids": set(), "item_ids": set()})
            if kind != "topic":
                found = (r["label"], r["normalized_name"])
                spelled[r["identity_id"]] = min(found, spelled.get(r["identity_id"], found), key=_shown)
            node["space_ids"].add(str(r["space_id"]))
            node["item_ids"].add(item_id)
            edge = self.mentions.setdefault((item_id, node_id), {
                "id": f"mentions:{item_id}:{node_id}", "source": item_id, "target": node_id, "type": "mentions",
                "space_ids": set(), "confidence": float(r["confidence"])})
            edge["space_ids"].add(str(r["space_id"]))
            edge["confidence"] = max(edge["confidence"], float(r["confidence"]))

        # A partial read learns a concept's other items and Spaces from `stats`.
        for stat in stats:
            identity = stat["identity_id"]
            root = union.find(identity)
            node = self.nodes.setdefault(f"{stat['kind']}:{root}", {
                "id": f"{stat['kind']}:{root}", "type": stat["kind"], "label": stat["labels"][0],
                "identity_ids": union.members[root], "normalized_name": stat["normalized_name"],
                "space_ids": set(), "item_ids": set()})
            node["space_ids"] |= stat["space_ids"]
            node["item_ids"] |= stat["item_ids"]
            for label in stat["labels"]:
                found = (label, stat["normalized_name"])
                spelled[identity] = min(found, spelled.get(identity, found), key=_shown)
        # A merged concept is named after its first identity, whatever order the database returned rows in.
        for node in self.nodes.values():
            if node["type"] != "topic":
                first = min(node["identity_ids"], key=str)
                if first in spelled:
                    node["label"], node["normalized_name"] = spelled[first]

    # ---- shared response shape -------------------------------------------------

    def unfiled_query(self):
        # A client restricted to some Spaces never sees items outside them.
        if self.allowed is not None:
            return None
        return ("FROM saved_items i WHERE i.owner_id=%s AND NOT EXISTS("
                "SELECT 1 FROM space_saved_items m WHERE m.owner_id=i.owner_id AND m.item_id=i.id)")

    def counts(self):
        unfiled = self.unfiled_query()
        kinds = [n["type"] for n in self.nodes.values()]
        return {"spaces": len(self.spaces), "items": len(self.items),
                "unfiled": self.conn.execute("SELECT count(*) AS total " + unfiled, (self.owner,)).fetchone()["total"]
                if unfiled else 0,
                "concepts": kinds.count("concept"), "entities": kinds.count("entity"), "topics": kinds.count("topic")}

    def space_total(self, sid):
        return sum(sid in i["space_ids"] for i in self.items.values())

    def overview_page(self, sids, *, content_type, kind, cursor, share):
        """Newest item ids per Space, and each Space's (next cursor, more, matching items)."""
        items, _ = self.matching(space_ids=sids, content_type=content_type, kind=kind) if sids else ([], [])
        members = {sid: [] for sid in sids}
        for item in items:
            for sid in item["space_ids"]:
                if sid in members:  # ordered by when it joined this Space, not another one
                    members[sid].append({"id": item["id"], "added_at": self.added[item["id"], sid]})
        pages, chosen = {}, set()
        for sid, found in members.items():
            page, cursor_after = _page(self.ordered_items(found), cursor, share)
            chosen.update(i["id"] for i in page)
            pages[sid] = (cursor_after, cursor_after is not None, len(found))
        return [i["id"] for i in self.ordered_items(items) if i["id"] in chosen], pages

    def space_nodes(self):
        out = []
        for s in self.spaces:
            sid = str(s["id"])
            out.append({"id": f"space:{sid}", "type": "space", "space_id": sid, "label": s["name"],
                        "item_count": self.space_total(sid)})
        return out

    @staticmethod
    def public(node):
        out = {k: v for k, v in node.items() if k not in ("identity_ids", "item_ids", "normalized_name")}
        out["space_ids"] = sorted(node["space_ids"])
        if "added_at" in out:
            out["added_at"] = _time(out["added_at"])
        if "item_ids" in node:
            out["item_count"] = len(node["item_ids"])
        return out

    def response(self, item_ids=(), node_ids=(), *, cursor=None, truncated=False, extra_nodes=()):
        item_ids = [i for i in item_ids if i in self.items]
        node_ids = [n for n in node_ids if n in self.nodes]
        keep = set(item_ids) | set(node_ids)
        edges = [{**e, "space_ids": sorted(e["space_ids"])}
                 for (a, b), e in self.mentions.items() if a in keep and b in keep]
        edges += [{"id": f"in_space:{i}:{s}", "source": i, "target": f"space:{s}", "type": "in_space"}
                  for i in item_ids for s in sorted(self.items[i]["space_ids"])]
        nodes = self.space_nodes()
        nodes += [self.public(self.items[i]) for i in item_ids]
        nodes += [self.public(self.nodes[n]) for n in node_ids]
        nodes += list(extra_nodes)
        return {"nodes": nodes, "edges": sorted(edges, key=lambda e: e["id"]), "cursor": cursor,
                "truncated": truncated, "counts": self.counts()}

    def ranked_nodes(self, item_ids):
        """Concept, entity and topic nodes touching these items, most widely shared first."""
        wanted = set(item_ids)
        return [n["id"] for n in sorted(
            (n for n in self.nodes.values() if n["item_ids"] & wanted),
            key=lambda n: (-len(n["space_ids"]), -len(n["item_ids"]), n["label"].casefold(), n["id"]))]

    def ordered_items(self, items=None):
        return sorted(self.items.values() if items is None else items,
                      key=lambda i: (-i["added_at"].timestamp(), i["id"]))

    def matching(self, *, space_ids=None, content_type=None, kind=None, q=None):
        """Item and node ids that satisfy the filters, within what is already visible."""
        wanted = {str(s) for s in space_ids} if space_ids else None
        needle = q.casefold().strip() if q else None

        def in_spaces(x):
            return wanted is None or bool(x["space_ids"] & wanted)

        items = [i for i in self.items.values() if in_spaces(i)
                 and (not content_type or i["content_type"] == content_type)]
        allowed_items = {i["id"] for i in items}
        nodes = [n for n in self.nodes.values() if in_spaces(n) and n["item_ids"] & allowed_items
                 and (not kind or n["type"] == kind)]
        if kind and kind != "item":
            linked = set().union(*(n["item_ids"] for n in nodes)) if nodes else set()
            items = [i for i in items if i["id"] in linked]
        if needle:
            items = [i for i in items if needle in f"{i['label']} {i['source_domain'] or ''}".casefold()]
            nodes = [n for n in nodes if needle in n["label"].casefold()]
        if kind == "item":
            nodes = []
        return items, nodes


# ---- views ---------------------------------------------------------------------

def _encode(item):
    return base64.urlsafe_b64encode(f"{item['added_at'].isoformat()}|{item['id']}".encode()).decode()


def _after(cursor):
    try:
        added, item_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return (-datetime.fromisoformat(added).timestamp(), item_id)
    except (ValueError, UnicodeError):
        raise AppError("Invalid cursor.", code="invalid_cursor", status_code=422) from None


def _page(ordered, cursor, limit):
    if cursor:
        key = _after(cursor)
        ordered = [i for i in ordered if (-i["added_at"].timestamp(), i["id"]) > key]
    page = ordered[:limit]
    return page, (_encode(page[-1]) if len(ordered) > limit else None)


def overview(graph, *, space_ids=None, content_type=None, kind=None, cursor=None, limit=SPACE_PAGE):
    """The newest items of every Space. Each Space node carries how many match and a cursor for the rest.

    Asking for one Space pages through it and adds the subjects those items mention. Otherwise subjects are
    left out unless a `kind` filter asks for them.
    """
    wanted = {str(s) for s in space_ids or []}
    one = next(iter(wanted)) if len(wanted) == 1 else None
    if cursor and not one:
        raise AppError("A cursor pages one Space.", code="invalid_cursor", status_code=422)
    sids = [str(s["id"]) for s in graph.spaces if not wanted or str(s["id"]) in wanted]
    # With very many Spaces the share shrinks so the first view stays drawable; every Space keeps at least one.
    share = limit if one else min(limit, max(1, NODE_BUDGET // max(len(sids), 1)))
    ids, pages = graph.overview_page(sids, content_type=content_type, kind=kind, cursor=cursor, share=share)
    ranked = []
    if one or kind not in (None, "item"):
        allowed = {n["id"] for n in graph.matching(space_ids=space_ids, content_type=content_type, kind=kind)[1]}
        ranked = [n for n in graph.ranked_nodes(ids) if n in allowed]
    budget = max(NODE_BUDGET - len(ids), 0)
    out = graph.response(ids, ranked[:budget], cursor=pages[one][0] if one in pages else None,
                         truncated=any(more for _, more, _ in pages.values()) or len(ranked) > budget)
    for node in out["nodes"]:
        if node["type"] == "space" and node["space_id"] in pages:
            node["cursor"], _, node["match_count"] = pages[node["space_id"]]
    return out


def search(graph, *, q, space_ids=None, content_type=None, kind=None, limit=30):
    graph.load_all()
    items, nodes = graph.matching(space_ids=space_ids, content_type=content_type, kind=kind, q=q)
    items = graph.ordered_items(items)
    nodes.sort(key=lambda n: (n["label"].casefold(), n["id"]))
    return graph.response([i["id"] for i in items[:limit]], [n["id"] for n in nodes[:limit]],
                          truncated=len(items) > limit or len(nodes) > limit)


def unfiled(graph, *, cursor=None, limit=ITEM_PAGE, q=None, content_type=None):
    """Item-only nodes for items in no Space. No concepts and no evidence are ever attached."""
    graph.load()
    base = graph.unfiled_query()
    if base is None:
        return graph.response()
    params = [graph.owner]
    if q:
        base += " AND strpos(lower(concat_ws(' ',i.title,i.source_domain)),lower(%s))>0"
        params.append(q)
    if content_type:
        base += " AND i.content_type=%s"
        params.append(content_type)
    if cursor:
        key = _after(cursor)
        base += " AND (i.created_at,'item:'||i.id::text) < (to_timestamp(%s),%s)"
        params += [-key[0], key[1]]
    rows = graph.conn.execute(
        "SELECT i.id,left(coalesce(nullif(i.title,''),i.source_domain,'Saved item'),350) AS label,"
        "i.content_type,i.source_domain,i.created_at " + base + " ORDER BY i.created_at DESC,i.id DESC LIMIT %s",
        (*params, limit + 1)).fetchall()
    page = rows[:limit]
    nodes = [{"id": f"item:{r['id']}", "type": "item", "item_id": str(r["id"]), "label": r["label"],
              "content_type": r["content_type"], "source_domain": r["source_domain"], "space_ids": [],
              "added_at": _time(r["created_at"]), "unfiled": True} for r in page]
    more = len(rows) > limit
    next_cursor = _encode({"added_at": page[-1]["created_at"], "id": f"item:{page[-1]['id']}"}) if more else None
    return graph.response(cursor=next_cursor, truncated=more, extra_nodes=nodes)


def _require(graph, node_id):
    node = graph.items.get(node_id) or graph.nodes.get(node_id)
    if node is None:
        raise NotFoundError("Brain node not found")
    return node


def neighbors(graph, node_id, *, limit=100):
    if node_id.startswith("space:"):
        sid = node_id.removeprefix("space:")
        if sid not in {str(s["id"]) for s in graph.spaces}:
            raise NotFoundError("Brain node not found")
        graph.load(space=sid, limit=limit)
        items = [i["id"] for i in graph.ordered_items() if sid in i["space_ids"]]
        return graph.response(items[:limit], graph.ranked_nodes(items[:limit])[:limit], truncated=len(items) > limit)
    graph.load(node=node_id)
    _require(graph, node_id)
    if node_id in graph.items:
        nodes = graph.ranked_nodes([node_id])
        return graph.response([node_id], nodes[:limit], truncated=len(nodes) > limit)
    items = [i["id"] for i in graph.ordered_items() if i["id"] in graph.nodes[node_id]["item_ids"]]
    return graph.response(items[:limit], [node_id], truncated=len(items) > limit)


def details(graph, node_id):
    """An item, concept, entity or topic with its connections grouped by the visible Spaces."""
    graph.load(node=node_id, similar=True)
    if node_id.startswith("item:") and node_id not in graph.items:
        return _unfiled_details(graph, node_id)
    node = _require(graph, node_id)
    names = {str(s["id"]): s["name"] for s in graph.spaces}
    out = {**graph.public(node), "spaces": [{"id": s, "name": names[s]} for s in sorted(node["space_ids"], key=lambda s: (names[s].casefold(), s))]}
    if node_id in graph.items:
        out["connected"] = [graph.public(graph.nodes[n]) for n in graph.ranked_nodes([node_id])]
        # Text and source link come only from what each visible Space has selected, never from the saved item.
        out["selections"] = _selections(graph, node_id, names)
        out["has_file"] = _item_fields(graph, node_id)["has_file"]
        out["possibly_same"] = []
        return out
    out["connected"] = [graph.public(graph.items[i]) for i in sorted(node["item_ids"])]
    out["possibly_same"] = [] if node["type"] == "topic" else [
        graph.public(other) for other in sorted(graph.nodes.values(), key=lambda n: (n["label"].casefold(), n["id"]))
        if other["id"] != node_id and other["type"] == node["type"]
        and other["normalized_name"] == node["normalized_name"]
        and not any(frozenset((a, b)) in graph.different
                    for a in node["identity_ids"] for b in other["identity_ids"])]
    return out


def _item_fields(graph, node_id):
    row = graph.conn.execute(
        "SELECT i.source_url,left(i.extracted_text,500) AS description,"
        "EXISTS(SELECT 1 FROM uploaded_assets a WHERE (a.owner_id,a.item_id)=(i.owner_id,i.id)) AS has_file "
        "FROM saved_items i WHERE i.owner_id=%s AND i.id=%s",
        (graph.owner, UUID(node_id.removeprefix("item:")))).fetchone()
    return dict(row)


def _selections(graph, node_id, names):
    """One entry per selected result, with the visible Spaces using it; Spaces with none share an empty entry."""
    item_id = node_id.removeprefix("item:")
    by_result = {}
    for r in graph.rows:
        if str(r["item_id"]) == item_id:
            by_result.setdefault(r["result_id"], set()).add(str(r["space_id"]))
    found = [i for i in by_result if i is not None]
    results = {row["id"]: row for row in graph.conn.execute(
        "SELECT r.id,r.normalized_content,r.extracted_text,r.data,e.extraction_type,r.provenance_status,v.source_url "
        "FROM extraction_results r "
        "JOIN extraction_identities e ON (e.owner_id,e.id)=(r.owner_id,r.extraction_id) "
        "LEFT JOIN content_versions v ON (v.owner_id,v.id)=(r.owner_id,r.content_version_id) "
        "WHERE r.owner_id=%s AND r.id=ANY(%s::uuid[])", (graph.owner, found)).fetchall()} if found else {}
    out = []
    for result_id, spaces in sorted(by_result.items(), key=lambda kv: min((names[s].casefold(), s) for s in kv[1])):
        row = results.get(result_id)
        text = " ".join(p.text.strip() for p in _passages(row)) if row else ""
        if len(text) > 500:
            text = text[:500].rstrip() + "…"
        out.append({"spaces": [{"id": s, "name": names[s]} for s in sorted(spaces, key=lambda s: (names[s].casefold(), s))], "text": text or None,
                    "source_url": row["source_url"] if row else None,
                    "provenance_status": row["provenance_status"] if row else None})
    return out


def _passages(row):
    document = row["normalized_content"]
    return source_passages(document, row["extracted_text"], None if document is not None else row["data"],
                           row["extraction_type"])


def _unfiled_details(graph, node_id):
    base = graph.unfiled_query()
    try:
        item_id = UUID(node_id.removeprefix("item:"))
    except ValueError:
        raise NotFoundError("Brain node not found") from None
    row = graph.conn.execute(
        "SELECT i.id,left(coalesce(nullif(i.title,''),i.source_domain,'Saved item'),350) AS label,"
        "i.content_type,i.source_domain " + base + " AND i.id=%s", (graph.owner, item_id)).fetchone() if base else None
    if row is None:
        raise NotFoundError("Brain node not found")
    return {"id": node_id, "type": "item", "item_id": str(row["id"]), "label": row["label"],
            "content_type": row["content_type"], "source_domain": row["source_domain"], "space_ids": [],
            "spaces": [], "connected": [], "possibly_same": [], "unfiled": True, **_item_fields(graph, node_id)}


def _verified_quote(span, by_ordinal):
    try:
        passage = by_ordinal[span["locator"]["passage_ordinal"]]
        offset, length = span["offset"], span["length"]
        if passage.locator != span["locator"] or offset < 0 or length < 1 or offset + length > len(passage.text):
            return None
        quote = passage.text[offset:offset + length]
        return quote if hashlib.sha256(quote.encode()).hexdigest() == span["sha256"] else None
    except (KeyError, TypeError):
        return None


def evidence(graph, item_id, node_id):
    """Exact quotes for one visible item and node, re-checked against the selected source."""
    item_node = f"item:{item_id}"
    graph.load(node=node_id, only_item=item_id)
    if (item_node, node_id) not in graph.mentions:
        raise NotFoundError("Brain evidence not found")
    node = graph.nodes[node_id]
    names = {str(s["id"]): s["name"] for s in graph.spaces}
    supports = {}
    for r in graph.rows:
        if str(r["item_id"]) != str(item_id) or r["identity_id"] not in node["identity_ids"]:
            continue
        if node["type"] == "topic" and f"topic:{r['result_id']}:{r['identity_id']}" != node_id:
            continue
        key = (r["result_id"], r["identity_id"], r["recipe_version"])
        supports.setdefault(key, {"spaces": set()})["spaces"].add(str(r["space_id"]))

    ordered = sorted(supports.items(), key=lambda kv: str(kv[0]))
    stored = {(row["result_id"], row["concept_id"], row["recipe_version"]): row for row in graph.conn.execute(
        "SELECT a.result_id,a.concept_id,a.recipe_version,a.evidence,r.normalized_content,r.extracted_text,r.data,"
        "e.extraction_type,r.provenance_status,v.source_url FROM brain_result_concepts a "
        "JOIN extraction_results r ON (r.owner_id,r.id)=(a.owner_id,a.result_id) "
        "JOIN extraction_identities e ON (e.owner_id,e.id)=(r.owner_id,r.extraction_id) "
        "LEFT JOIN content_versions v ON (v.owner_id,v.id)=(r.owner_id,r.content_version_id) "
        "WHERE a.owner_id=%s AND (a.result_id,a.concept_id,a.recipe_version) IN "
        "(SELECT * FROM unnest(%s::uuid[],%s::uuid[],%s::text[]))",
        (graph.owner, *(list(column) for column in zip(*(key for key, _ in ordered))))).fetchall()} if ordered else {}
    out = []
    for (result_id, identity_id, recipe), support in ordered:
        row = stored.get((result_id, identity_id, recipe))
        if row is None:
            continue
        by_ordinal = {p.locator.get("passage_ordinal"): p for p in _passages(row)}
        envelope = row["evidence"]
        spans = ([s for c in envelope["contributors"] for s in c["spans"]] if "version" in envelope else [envelope])
        quotes = [_verified_quote(s, by_ordinal) for s in spans]
        verified = bool(quotes) and all(q is not None for q in quotes)
        out.append({"result_id": str(result_id),
                    "spaces": [{"id": s, "name": names[s]} for s in sorted(support["spaces"])],
                    # Any mismatch shows no text at all.
                    "verified": verified,
                    "quotes": [{"text": q, "position": {k: v for k, v in s["locator"].items() if k != "profile"},
                                "offset": s["offset"]} for q, s in zip(quotes, spans)] if verified else [],
                    "provenance_status": row["provenance_status"], "source_url": row["source_url"]})
    return {"item": graph.public(graph.items[item_node]), "node": graph.public(node), "evidence": out}
