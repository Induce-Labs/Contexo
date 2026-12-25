"""The unified Brain graph, reading only what one view needs.

`LazyGraph` answers the same views as `brain_graph.Graph`. Each view says what it needs and one statement
evaluates brain_visible() once, chooses inside PostgreSQL and returns:

- every visible row of the chosen items, so a shared item keeps all its Spaces;
- the graph-wide totals and every visible typed identity, so counts and merges match the full graph;
- the Spaces and other items of each concept or entity on screen.

brain_visible() under RLS stays the only access rule. Space ids, node ids and cursors from a request only
narrow its rows.
"""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from app.services import brain_graph

NONE = "SELECT NULL::uuid AS item_id WHERE false"


def _uuid(value):
    try:
        return UUID(str(value))
    except ValueError:
        return None


class LazyGraph(brain_graph.Graph):
    def _read(self, typed_recipe):
        self.recipe, self.rows, self.meta, self.whole = typed_recipe, [], None, False

    # ---- what each view needs ---------------------------------------------------

    def load(self, *, space=None, limit=None, node=None, only_item=None, similar=False):
        """Nothing (totals only), the newest items of one Space, or one node and its items."""
        params, chosen, target = {}, NONE, None
        if space is not None:
            # One more than shown, so the view can tell there are more. Ordered as `ordered_items` orders.
            params = {"space": _uuid(space), "limit": limit + 1}
            chosen = ("SELECT item_id FROM v WHERE item_id IN (SELECT item_id FROM v WHERE space_id=%(space)s) "
                      "GROUP BY item_id ORDER BY max(added_at) DESC,item_id LIMIT %(limit)s")
        elif node is not None:
            kind, _, rest = node.partition(":")
            if kind == "item":
                params = {"item": _uuid(rest)}
                chosen = "SELECT DISTINCT item_id FROM v WHERE item_id=%(item)s"
            elif kind == "topic":
                result, _, identity = rest.partition(":")
                params = {"result": _uuid(result), "identity": _uuid(identity)}
                chosen = ("SELECT DISTINCT item_id FROM v WHERE result_id=%(result)s AND identity_id=%(identity)s "
                          "AND kind='untyped'")
            elif kind in ("concept", "entity"):
                target = _uuid(rest)  # an id that is not a UUID selects nothing
                if target:
                    params = {"target": target}
                    chosen = ("SELECT DISTINCT item_id FROM v WHERE kind<>'untyped' AND identity_id IN "
                              "(SELECT id FROM component)")
        if only_item is not None:  # Evidence needs the one item, not every item of the node.
            params["only"] = _uuid(only_item)
            chosen = "SELECT DISTINCT item_id FROM v WHERE item_id=%(only)s"
        self._run(chosen, params, target=target, similar=similar and target is not None)

    def load_all(self):
        """Search still matches in Python, so it reads the whole visible graph exactly as `Graph` does."""
        brain_graph.Graph._read(self, self.recipe)
        self.whole = True

    def overview_page(self, sids, *, content_type, kind, cursor, share):
        params = {"wanted": [UUID(s) for s in sids], "share": share, "probe": share + 1}
        where = ["space_id=ANY(%(wanted)s::uuid[])"]
        if content_type:
            where.append("content_type=%(content_type)s")
            params["content_type"] = content_type
        if kind == "topic":  # Kept only if the topic itself is in a wanted Space.
            where.append("item_id IN (SELECT item_id FROM v WHERE kind='untyped' AND (result_id,identity_id) IN "
                         "(SELECT result_id,identity_id FROM v WHERE space_id=ANY(%(wanted)s::uuid[])))")
        elif kind in ("concept", "entity"):
            where.append("item_id IN (SELECT item_id FROM v WHERE kind=%(kind)s"
                         + (" AND identity_id=ANY(%(identities)s::uuid[])" if len(sids) < len(self.spaces) else "") + ")")
            params["kind"] = kind
            if len(sids) < len(self.spaces):
                params["identities"] = self._groups_in(kind, params["wanted"])
        after = ""
        if cursor and sids:
            brain_graph._after(cursor)  # rejects a malformed cursor
            added, item_id = brain_graph.base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
            at = datetime.fromisoformat(added)
            # PostgreSQL text cannot hold NUL; cutting there leaves the comparison unchanged.
            params["at"], params["after"] = at if at.tzinfo else at.astimezone(), item_id.split("\0", 1)[0]
            after = (" WHERE added_at<%(at)s OR (added_at=%(at)s AND ('item:'||item_id::text) COLLATE \"C\">%(after)s)")
        extra = (",matched AS (SELECT DISTINCT space_id,item_id,added_at FROM v WHERE " + " AND ".join(where) + ")"
                 ",ranked AS (SELECT *,row_number() OVER (PARTITION BY space_id ORDER BY added_at DESC,item_id) AS n "
                 "FROM matched" + after + ")")
        pages = ("(SELECT json_object_agg(space_id,p) FROM (SELECT t.space_id,json_build_object('match',t.total,"
                 "'more',coalesce(r.more,false),'at',l.added_at,'item',l.item_id) AS p "
                 "FROM (SELECT space_id,count(*) AS total FROM matched GROUP BY space_id) t "
                 "LEFT JOIN (SELECT space_id,bool_or(n=%(probe)s) AS more FROM ranked GROUP BY space_id) r USING (space_id) "
                 "LEFT JOIN ranked l ON l.space_id=t.space_id AND l.n=%(share)s) x)")
        self._run("SELECT DISTINCT item_id FROM ranked WHERE n<=%(share)s", params, extra=extra, pages=pages)
        found = self.meta["pages"] or {}
        out = {}
        for sid in sids:
            page = found.get(sid) or {"match": 0, "more": False}
            cursor_after = None
            if page["more"]:
                cursor_after = brain_graph._encode({"added_at": datetime.fromisoformat(page["at"]),
                                                    "id": f"item:{page['item']}"})
            out[sid] = (cursor_after, page["more"], page["match"])
        return [i["id"] for i in self.ordered_items()], out

    def _groups_in(self, kind, wanted):
        """Identities of merged groups seen in a wanted Space. Only a Space filter with a concept or entity
        filter needs this extra read: a group counts if any of its identities is there."""
        found = self.conn.execute(
            "SELECT identity_id,bool_or(space_id=ANY(%s::uuid[])) AS here FROM "
            "public.brain_visible(%s,%s::uuid[],%s) WHERE kind=%s GROUP BY identity_id",
            (wanted, self.owner, self.allowed, self.recipe, kind)).fetchall()
        kinds = {r["identity_id"]: kind for r in found}
        decisions = self.conn.execute(
            "SELECT left_id,right_id,decision FROM brain_identity_decisions WHERE owner_id=%s AND revoked_at IS NULL "
            "ORDER BY created_at,id", (self.owner,)).fetchall() if kinds else []
        self._build(kinds, decisions)  # no rows yet, so this only forms the groups
        here = {self.union.find(r["identity_id"]) for r in found if r["here"]}
        return [i for i in kinds if self.union.find(i) in here]

    # ---- the one statement ------------------------------------------------------

    def _run(self, chosen, params, *, extra="", pages="NULL", target=None, similar=False):
        if self.meta is not None:
            raise RuntimeError("A LazyGraph serves one view")
        params = {**params, "owner": self.owner, "allowed": self.allowed, "recipe": self.recipe}
        cte = ("WITH RECURSIVE v AS MATERIALIZED (SELECT * FROM public.brain_visible("
               "%(owner)s,%(allowed)s::uuid[],%(recipe)s))"
               ",same AS (SELECT left_id,right_id FROM brain_identity_decisions "
               "WHERE owner_id=%(owner)s AND revoked_at IS NULL AND decision='same')")
        seeds = "SELECT identity_id AS id FROM v WHERE item_id IN (SELECT item_id FROM chosen) AND kind<>'untyped'"
        # Identities reachable through `same` decisions: a superset of the merged group, which is then
        # formed in Python from visible identities only.
        step = ("SELECT CASE WHEN s.left_id=c.id THEN s.right_id ELSE s.left_id END FROM {0} c "
                "JOIN same s ON c.id IN (s.left_id,s.right_id)")
        if target:
            cte += ",component(id) AS (SELECT %(target)s::uuid UNION " + step.format("component") + ")"
        cte += extra + ",chosen AS (" + chosen + ")"
        if similar:  # Groups with the same name may be offered as "possibly the same".
            seeds += (" UNION SELECT identity_id FROM v WHERE (kind,normalized_name) IN "
                      "(SELECT kind,normalized_name FROM v WHERE identity_id IN (SELECT id FROM component) "
                      "AND kind<>'untyped')")
        cte += ",closure(id) AS (" + seeds + " UNION " + step.format("closure") + ")"
        unfiled = self.unfiled_query()
        total_unfiled = "0" if unfiled is None else "(SELECT count(*) " + unfiled.replace("%s", "%(owner)s") + ")"
        meta = (
            "SELECT json_build_object("
            "'items',(SELECT count(DISTINCT item_id) FROM v),"
            "'topics',(SELECT count(*) FROM (SELECT DISTINCT result_id,identity_id FROM v WHERE kind='untyped') t),"
            "'unfiled'," + total_unfiled + ","
            "'spaces',(SELECT json_object_agg(space_id,c) FROM "
            "(SELECT space_id,count(DISTINCT item_id) AS c FROM v GROUP BY space_id) s),"
            "'typed',(SELECT json_agg(json_build_array(identity_id,kind)) FROM "
            "(SELECT DISTINCT identity_id,kind FROM v WHERE kind<>'untyped') t),"
            "'decisions',(SELECT json_agg(json_build_array(left_id,right_id,decision) ORDER BY created_at,id) "
            "FROM brain_identity_decisions WHERE owner_id=%(owner)s AND revoked_at IS NULL),"
            "'stats',(SELECT json_agg(s) FROM (SELECT identity_id AS id,kind,min(normalized_name) AS name,"
            "array_agg(DISTINCT label) AS labels,array_agg(DISTINCT space_id) AS spaces,"
            # Items already returned are counted from their rows; the rest only need to be told apart.
            "array_agg(DISTINCT n) FILTER (WHERE item_id NOT IN (SELECT item_id FROM chosen)) AS others "
            "FROM (SELECT *,dense_rank() OVER (ORDER BY item_id) AS n FROM v) x "
            "WHERE kind<>'untyped' AND identity_id IN (SELECT id FROM closure) GROUP BY identity_id,kind) s),"
            "'pages'," + pages + ") AS meta")
        found = self.conn.execute(
            cte + " SELECT r.*,NULL::json AS meta FROM v r WHERE r.item_id IN (SELECT item_id FROM chosen) "
            "UNION ALL SELECT r.*,m.meta FROM (" + meta + ") m LEFT JOIN v r ON false", params).fetchall()
        self.rows, self.meta = [], None
        for row in found:
            row = dict(row)
            extra_meta = row.pop("meta")
            if extra_meta is None:
                self.rows.append(row)
            else:
                self.meta = extra_meta
        kinds = {UUID(i): kind for i, kind in self.meta["typed"] or []}
        decisions = [{"left_id": UUID(a), "right_id": UUID(b), "decision": d} for a, b, d in self.meta["decisions"] or []]
        stats = [{"identity_id": UUID(s["id"]), "kind": s["kind"], "normalized_name": s["name"], "labels": s["labels"],
                  "space_ids": set(s["spaces"]), "item_ids": {f"other:{n}" for n in s["others"] or []}}
                 for s in self.meta["stats"] or []]
        self._build(kinds, decisions, stats)

    # ---- totals the full graph would have counted --------------------------------

    def counts(self):
        if self.whole:
            return super().counts()
        roots = {self.union.find(i): kind for i, kind in self.kinds.items()}
        kinds = list(roots.values())
        return {"spaces": len(self.spaces), "items": self.meta["items"], "unfiled": self.meta["unfiled"],
                "concepts": kinds.count("concept"), "entities": kinds.count("entity"), "topics": self.meta["topics"]}

    def space_total(self, sid):
        if self.whole:
            return super().space_total(sid)
        return (self.meta["spaces"] or {}).get(sid, 0)
