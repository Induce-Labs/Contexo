"""The unified Brain graph's scenarios S1-S14 on a real disposable database, with synthetic data.

Skipped unless CONTEXO_VERIFY_DATABASE (database owner DSN) and CONTEXO_VERIFY_ENDPOINT confirm a
disposable target that is not an application database. Nothing is committed: fixtures, role grant and
reads all live in one transaction that is rolled back. Reads run as contexo_api, so RLS applies.
No model is called and no worker runs.
"""
from __future__ import annotations

import hashlib
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import AppError, NotFoundError
from app.services import brain_graph
from app.services.brain_graph_read import LazyGraph
from app.services.brain_concepts import normalize_name, source_passages

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

pytestmark = pytest.mark.skipif(not os.environ.get("CONTEXO_VERIFY_DATABASE"),
                                reason="CONTEXO_VERIFY_DATABASE is unset; a disposable database is required")

TYPED = "brain-fixture"
TEXTS = {
    "I1": "Indonesia trip notes: the island of Java has volcanoes and coffee farms.",
    "I2": "JVM tuning guide: Java performance depends on garbage collection settings.",
    "I3": "Memory management essay: garbage collection trades pauses for safety.",
    "I4": "Programming on the road: writing Java on trains with a small laptop.",
    "I5": "Unfiled note: a reminder to learn more Java before spring.",
    "I6": "Private account note: Java services need garbage collection tuning.",
    "I7": "Old bookmark: an introduction to Java for absolute beginners.",
}


class World:
    def __init__(self, conn):
        self.conn = conn
        self.items, self.spaces, self.results, self.ids, self.users = {}, {}, {}, {}, {}

    def one(self, sql, *params):
        return self.conn.execute(sql, params).fetchone()

    def user(self, key):
        subject = f"fixture-{key}-{uuid4()}"
        self.users[key] = subject
        self.one("INSERT INTO app_users(auth_subject) VALUES(%s) RETURNING id", subject)
        return subject

    def space(self, key, account, name):
        self.spaces[key] = str(self.one("INSERT INTO spaces(user_id,name) VALUES(%s,%s) RETURNING id",
                                        self.users[account], name)["id"])

    def item(self, key, account, title):
        category = self.one("SELECT id FROM categories LIMIT 1")
        row = self.one("INSERT INTO saved_items(user_id,category_id,content_type,title,extracted_text,source_url) "
                       "VALUES(%s,%s,'text',%s,%s,%s) RETURNING id,owner_id",
                       self.users[account], category["id"] if category else "general", title, TEXTS[key],
                       f"https://example.test/{key}")
        self.items[key] = {"id": row["id"], "owner": row["owner_id"], "account": account}
        self.result(key, key, TEXTS[key])

    def result(self, key, item_key, text):
        """A selectable legacy result. `key` names it; several may belong to one item."""
        item = self.items[item_key]
        extraction = self.results.get(item_key, {}).get("extraction") or self.one(
            "INSERT INTO extraction_identities(user_id,source_key,extraction_type,source_item_id,status) "
            "VALUES(%s,%s,'text',%s,'completed') RETURNING id",
            self.users[item["account"]], f"fixture:{uuid4()}", item["id"])["id"]
        version = self.one("SELECT id FROM content_versions WHERE owner_id=%s AND item_id=%s "
                           "ORDER BY version_no DESC LIMIT 1", item["owner"], item["id"])["id"]
        binding = self.one("SELECT id FROM extraction_input_bindings WHERE owner_id=%s AND extraction_id=%s "
                           "AND item_id=%s", item["owner"], extraction, item["id"])
        if binding is None:
            binding = self.one("INSERT INTO extraction_input_bindings(owner_id,extraction_id,item_id,content_version_id) "
                               "VALUES(%s,%s,%s,%s) RETURNING id", item["owner"], extraction, item["id"], version)
        result = self.one(
            "INSERT INTO extraction_results(owner_id,extraction_id,input_binding_id,item_id,content_version_id,"
            "provenance_status,outcome,extracted_text) VALUES(%s,%s,%s,%s,%s,'legacy_unverified','completed',%s) "
            "RETURNING id", item["owner"], extraction, binding["id"], item["id"], version, text)["id"]
        self.one("UPDATE extraction_identities SET current_result_id=%s WHERE id=%s RETURNING id", result, extraction)
        self.results[key] = {"id": result, "extraction": extraction, "version": version, "text": text,
                             "owner": item["owner"]}
        return result

    def file(self, space, item_key):
        item = self.items[item_key]
        self.one("INSERT INTO space_saved_items(space_id,item_id) VALUES(%s,%s) RETURNING item_id",
                 self.spaces[space], item["id"])
        self.one("INSERT INTO space_item_extraction_states(space_id,item_id,owner_id,extraction_id,status) "
                 "VALUES(%s,%s,%s,%s,'completed') ON CONFLICT(space_id,item_id) DO UPDATE SET "
                 "extraction_id=excluded.extraction_id,status='completed' RETURNING item_id",
                 self.spaces[space], item["id"], item["owner"], self.results[item_key]["extraction"])

    def mention(self, result_key, kind, name, *, key=None, recipe=None, digest=None):
        result = self.results[result_key]
        recipe = recipe or ("brain-v1" if kind == "untyped" else TYPED)
        if kind == "untyped":  # The V1 writer reuses one row per name.
            self.conn.execute("INSERT INTO brain_concepts(owner_id,name,normalized_name,description) "
                              "VALUES(%s,%s,%s,'') ON CONFLICT DO NOTHING", (result["owner"], name, normalize_name(name)))
            identity = self.one("SELECT id FROM brain_concepts WHERE owner_id=%s AND kind='untyped' AND normalized_name=%s",
                                result["owner"], normalize_name(name))["id"]
        else:
            identity = self.one("INSERT INTO brain_concepts(owner_id,kind,name,normalized_name,description) "
                                "VALUES(%s,%s,%s,%s,'') RETURNING id",
                                result["owner"], kind, name, normalize_name(name))["id"]
        self.conn.execute("INSERT INTO brain_concept_jobs(owner_id,extraction_id,result_id,recipe_version,status) "
                          "VALUES(%s,%s,%s,%s,'completed') ON CONFLICT(owner_id,result_id,recipe_version) "
                          "DO UPDATE SET status='completed'",
                          (result["owner"], result["extraction"], result["id"], recipe))
        passage = source_passages(None, result["text"], {}, "text")[0]
        offset = passage.text.casefold().index(name.casefold())
        quote = passage.text[offset:offset + len(name)]
        span = {"locator": passage.locator, "offset": offset, "length": len(quote),
                "sha256": digest or hashlib.sha256(quote.encode()).hexdigest()}
        envelope = span if kind == "untyped" else {"version": 2, "resolver": "fixture",
                                                   "contributors": [{"label": name, "spans": [span]}]}
        self.conn.execute("INSERT INTO brain_result_concepts(owner_id,extraction_id,result_id,concept_id,recipe_version,"
                          "confidence,evidence) VALUES(%s,%s,%s,%s,%s,0.9,%s)",
                          (result["owner"], result["extraction"], result["id"], identity, recipe, Jsonb(envelope)))
        self.ids[key or f"{result_key}:{kind}:{name}"] = identity
        return identity

    def decide(self, a, b, decision):
        left, right = sorted((self.ids[a], self.ids[b]), key=str)
        owner = self.one("SELECT owner_id FROM brain_concepts WHERE id=%s", left)["owner_id"]
        return self.one("INSERT INTO brain_identity_decisions(owner_id,left_id,right_id,decision,decided_by) "
                        "VALUES(%s,%s,%s,%s,'fixture') RETURNING id", owner, left, right, decision)["id"]

    # ---- reading ----

    @contextmanager
    def reading(self, account):
        """The API's view: contexo_api role, that user's subject, writes refused."""
        with self.conn.transaction(force_rollback=True):
            self.conn.execute("SELECT set_config('app.auth_subject',%s,true)", (self.users[account],))
            self.conn.execute("SET LOCAL ROLE contexo_api")
            self.conn.execute("SET LOCAL transaction_read_only = on")
            yield self.conn

    @contextmanager
    def graph(self, account="A", allowed=None, typed=TYPED):
        with self.reading(account) as conn:
            yield brain_graph.Graph(conn, self.users[account], typed_recipe=typed,
                                    allowed=None if allowed is None else [self.spaces[s] for s in allowed])

    @contextmanager
    def change(self):
        with self.conn.transaction(force_rollback=True):
            yield

    def iid(self, key):
        return f"item:{self.items[key]['id']}"


def build(w):
    w.user("A"), w.user("B")
    for key, account, name in (("travel", "A", "Travel"), ("eng", "A", "Engineering"),
                               ("reading", "A", "Reading"), ("private", "B", "Private")):
        w.space(key, account, name)
    for key in ("I1", "I2", "I3", "I4", "I5", "I7"):
        w.item(key, "A", key)
    w.item("I6", "B", "I6")
    for space, key in (("travel", "I1"), ("eng", "I2"), ("reading", "I3"), ("travel", "I4"),
                       ("reading", "I4"), ("eng", "I7"), ("private", "I6")):
        w.file(space, key)
    w.mention("I1", "entity", "Java", key="island")
    w.mention("I2", "entity", "Java", key="lang2")
    w.mention("I2", "concept", "garbage collection", key="gc2")
    w.mention("I3", "concept", "garbage collection", key="gc3")
    w.mention("I4", "entity", "Java", key="lang4")
    w.mention("I5", "entity", "Java", key="lang5")
    w.mention("I6", "entity", "Java", key="lang6")
    w.mention("I6", "concept", "garbage collection", key="gc6")
    # On its own source: a source with completed typed output shows that instead of V1.
    w.mention("I7", "untyped", "Java", key="topic")
    w.decide("gc2", "gc3", "same")
    w.decide("lang2", "lang4", "same")
    w.decide("island", "lang2", "different")


@pytest.fixture(scope="module")
def world():
    from verify_brain_persistence import target
    with psycopg.connect(target(), row_factory=dict_row, autocommit=True) as conn:
        with conn.transaction(force_rollback=True):
            # Rolled back with everything else; lets this session act as the API role.
            conn.execute("GRANT contexo_api TO CURRENT_USER WITH SET TRUE")
            w = World(conn)
            build(w)
            yield w


def nodes(graph, kind=None, label=None):
    return [n for n in graph.nodes.values()
            if (kind is None or n["type"] == kind) and (label is None or n["label"].casefold() == label.casefold())]


def spaces_of(w, node):
    return {k for k, v in w.spaces.items() if v in node["space_ids"]}


def test_s1_shared_concept_spans_two_spaces(world):
    with world.graph() as g:
        [gc] = nodes(g, "concept", "garbage collection")
        assert gc["item_ids"] == {world.iid("I2"), world.iid("I3")}
        assert spaces_of(world, gc) == {"eng", "reading"}


def test_s2_item_in_two_spaces_appears_once(world):
    with world.graph() as g:
        response = brain_graph.overview(g)
        matches = [n for n in response["nodes"] if n["id"] == world.iid("I4")]
        assert len(matches) == 1
        assert set(matches[0]["space_ids"]) == {world.spaces["travel"], world.spaces["reading"]}
        assert len([e for e in response["edges"] if e["type"] == "in_space" and e["source"] == world.iid("I4")]) == 2


def test_s3_same_name_different_things_stay_apart(world):
    with world.graph() as g:
        java = nodes(g, "entity", "Java")
        assert sorted(sorted(n["item_ids"]) for n in java) == sorted(
            [[world.iid("I1")], sorted([world.iid("I2"), world.iid("I4")])])
        assert not [e for e in g.mentions.values() if e["source"] == world.iid("I1") and e["target"].startswith("concept:")]
        island = next(n for n in java if n["item_ids"] == {world.iid("I1")})
        assert brain_graph.details(g, island["id"])["possibly_same"] == []  # decided `different`


def test_s4_name_alone_never_merges(world):
    with world.change():
        world.conn.execute("UPDATE brain_identity_decisions SET revoked_at=now() WHERE decision='same' AND decided_by='fixture'")
        with world.graph() as g:
            gc = nodes(g, "concept", "garbage collection")
            assert len(gc) == 2
            assert [p["id"] for p in brain_graph.details(g, gc[0]["id"])["possibly_same"]] == [gc[1]["id"]]
            assert not {e["source"] for e in g.mentions.values() if e["target"] == gc[0]["id"]} & {
                e["source"] for e in g.mentions.values() if e["target"] == gc[1]["id"]}


def test_s5_undo_and_redo_leave_associations_unchanged(world):
    def associations():
        return world.one("SELECT md5(string_agg(a::text,'' ORDER BY a::text)) AS h FROM brain_result_concepts a")["h"]

    before = associations()
    with world.change():
        world.conn.execute("UPDATE brain_identity_decisions SET revoked_at=now() WHERE left_id=ANY(%s) AND right_id=ANY(%s)",
                           ([world.ids["gc2"], world.ids["gc3"]],) * 2)
        with world.graph() as g:
            assert len(nodes(g, "concept", "garbage collection")) == 2
        world.decide("gc2", "gc3", "same")
        with world.graph() as g:
            assert len(nodes(g, "concept", "garbage collection")) == 1
        assert associations() == before


def test_s6_a_same_chain_cannot_join_a_different_pair(world):
    with world.change():
        world.decide("island", "lang4", "same")
        with world.graph() as g:
            assert len(nodes(g, "entity", "Java")) == 2
            island = next(n for n in nodes(g, "entity", "Java") if world.iid("I1") in n["item_ids"])
            assert not island["item_ids"] & {world.iid("I2")}


def test_s7_untyped_topics_are_never_shared(world):
    with world.graph() as g:
        [topic] = nodes(g, "topic")
        assert topic["item_ids"] == {world.iid("I7")}
    with world.change():  # The V1 writer gives a second source the same stored row.
        world.mention("I3", "untyped", "garbage collection", key="t3")
        world.mention("I7", "untyped", "beginners", key="t7")
        world.result("I1b", "I1", "A second Java bookmark about beginners and their tools.")
        world.mention("I1b", "untyped", "beginners", key="t1")
        assert world.ids["t1"] == world.ids["t7"]
        with world.graph() as g:
            beginners = nodes(g, "topic", "beginners")
            assert len(beginners) == 2 and all(len(n["item_ids"]) == 1 for n in beginners)
    with world.graph(typed=None) as g:  # What the live app serves: V1 only.
        assert {n["type"] for n in g.nodes.values()} == {"topic"}


def test_hidden_sources_cannot_change_a_restricted_topic(world):
    """I7 (Engineering) first stored the topic as "Java"; a Travel-only caller must not be able to tell."""
    def seen():
        with world.graph(allowed=["travel"], typed=None) as g:
            [topic] = nodes(g, "topic", "java")
            travel = brain_graph.overview(g, space_ids=[world.spaces["travel"]])
            return (travel, brain_graph.search(g, q="java"), brain_graph.details(g, topic["id"]),
                    brain_graph.evidence(g, world.items["I4"]["id"], topic["id"]))

    with world.change():
        world.mention("I4", "untyped", "java", key="visible")
        assert world.ids["visible"] == world.ids["topic"]  # one stored row, shared with the hidden source
        with_hidden_source = seen()
        world.conn.execute("DELETE FROM brain_result_concepts WHERE result_id=%s", (world.results["I7"]["id"],))
        assert seen() == with_hidden_source
        [label] = [n["label"] for n in with_hidden_source[0]["nodes"] if n["type"] == "topic"]
        assert label == "java"  # never the hidden writer's spelling


def test_only_topic_labels_are_lowercased(world):
    with world.change():
        world.mention("I3", "concept", "Memory", key="cased")
        world.mention("I4", "untyped", "Programming", key="cased-topic")
        with world.graph() as g:
            assert [n["label"] for n in g.nodes.values() if world.ids["cased"] in n["identity_ids"]] == ["Memory"]
            assert {n["label"] for n in nodes(g, "entity")} == {"Java"}
        with world.graph(typed=None) as g:
            assert {n["label"] for n in g.nodes.values()} == {"java", "programming"}


def test_typed_output_replaces_v1_for_the_same_source(world):
    with world.change():
        world.mention("I2", "untyped", "tuning", key="v1-on-typed")
        with world.graph() as g:
            assert not nodes(g, "topic", "tuning")
        with world.graph(typed=None) as g:
            assert nodes(g, "topic", "tuning")


def test_s8_unfiled_items_have_no_concepts(world):
    with world.graph() as g:
        assert world.iid("I5") not in g.items
        assert not any(world.iid("I5") in n["item_ids"] for n in g.nodes.values())
        response = brain_graph.unfiled(g)
        [node] = [n for n in response["nodes"] if n["type"] == "item"]
        assert node["id"] == world.iid("I5") and node["unfiled"] and node["space_ids"] == []
        assert response["edges"] == [] and response["counts"]["unfiled"] == 1
        detail = brain_graph.details(g, world.iid("I5"))
        assert detail["connected"] == [] and detail["spaces"] == []
        with pytest.raises(NotFoundError):
            brain_graph.evidence(g, world.items["I5"]["id"], nodes(g, "entity")[0]["id"])


def test_s9_accounts_see_nothing_of_each_other(world):
    with world.graph("A") as g:
        a_ids = set(g.items) | set(g.nodes)
        assert world.iid("I6") not in a_ids
    with world.graph("B") as g:
        assert set(g.items) == {world.iid("I6")} and g.counts()["unfiled"] == 0
        assert not set(g.nodes) & a_ids
        for node_id in a_ids | {f"space:{world.spaces['travel']}", world.iid("I5")}:
            for view in (brain_graph.details, brain_graph.neighbors):
                if view is brain_graph.details and node_id.startswith("space:"):
                    continue
                with pytest.raises(NotFoundError):
                    view(g, node_id)
        assert not brain_graph.search(g, q="Indonesia")["counts"]["spaces"] > 1
    # Even code that passes another account's Space ids gets nothing, and RLS backs that up.
    with world.graph("B", allowed=["travel", "eng"]) as g:
        assert not g.items and not g.spaces
    with world.reading("B") as conn:
        owner_a = world.items["I1"]["owner"]
        assert conn.execute("SELECT count(*) AS n FROM public.brain_visible(%s,NULL,%s)", (owner_a, TYPED)).fetchone()["n"] == 0


def test_s10_restricted_client_sees_only_its_spaces(world):
    with world.graph(allowed=["travel"]) as g:
        response = brain_graph.overview(g)
        assert set(g.items) == {world.iid("I1"), world.iid("I4")}
        assert response["counts"] == {"spaces": 1, "items": 2, "unfiled": 0, "concepts": 0, "entities": 2, "topics": 0}
        assert all(set(n["space_ids"]) <= {world.spaces["travel"]} for n in response["nodes"] if "space_ids" in n)
        assert brain_graph.unfiled(g)["counts"]["unfiled"] == 0
        assert not brain_graph.search(g, q="garbage", space_ids=[world.spaces["eng"]])["edges"]
        with pytest.raises(NotFoundError):
            brain_graph.details(g, world.iid("I2"))
        with pytest.raises(NotFoundError):
            brain_graph.neighbors(g, f"space:{world.spaces['eng']}")


def test_s11_each_space_uses_its_own_selected_result(world):
    old = world.results["I4"]
    with world.change():
        world.result("I4-new", "I4", "Programming on the road: now writing Rust on trains instead.")
        world.mention("I4-new", "entity", "Rust", key="rust")
        world.conn.execute(
            "UPDATE space_item_extraction_states SET selection_mode='pinned',pinned_extraction_id=%s,"
            "pinned_content_version_id=%s,pinned_result_id=%s WHERE space_id=%s AND item_id=%s",
            (old["extraction"], old["version"], old["id"], world.spaces["reading"], world.items["I4"]["id"]))
        with world.graph() as g:
            [rust] = nodes(g, "entity", "Rust")
            java = next(n for n in nodes(g, "entity", "Java") if world.iid("I4") in n["item_ids"])
            assert spaces_of(world, rust) == {"travel"}
            assert world.spaces["travel"] not in g.mentions[(world.iid("I4"), java["id"])]["space_ids"]
            old_quote = brain_graph.evidence(g, world.items["I4"]["id"], java["id"])["evidence"]
            assert [s["name"] for e in old_quote for s in e["spaces"]] == ["Reading"]
        with world.graph(allowed=["travel"]) as g:
            assert not [n for n in nodes(g, "entity", "Java") if world.iid("I4") in n["item_ids"]]


def test_item_details_come_from_each_spaces_selected_result(world):
    old, item = world.results["I4"], world.items["I4"]["id"]

    def shown(allowed=None):
        with world.graph(allowed=allowed) as g:
            detail = brain_graph.details(g, world.iid("I4"))
        assert "description" not in detail and "source_url" not in detail
        return {tuple(sorted(s["name"] for s in e["spaces"])): e["text"] for e in detail["selections"]}

    with world.change():
        world.result("I4-new", "I4", "A newer extraction of the road notes.")
        world.conn.execute(
            "UPDATE space_item_extraction_states SET selection_mode='pinned',pinned_extraction_id=%s,"
            "pinned_content_version_id=%s,pinned_result_id=%s WHERE space_id=%s AND item_id=%s",
            (old["extraction"], old["version"], old["id"], world.spaces["reading"], item))
        newer = "A newer extraction of the road notes."
        assert shown() == {("Reading",): TEXTS["I4"], ("Travel",): newer}
        assert shown(["reading"]) == {("Reading",): TEXTS["I4"]}
        assert shown(["travel"]) == {("Travel",): newer}
        with world.change():
            world.result("I4-long", "I4", "word " * 200)
            cut = shown(["travel"])[("Travel",)]
            assert cut.endswith("word…") and len(cut) <= 501
        with world.graph() as g:  # Blocks and their Spaces are ordered by name, not by internal id.
            detail = brain_graph.details(g, world.iid("I4"))
            assert [x["name"] for x in detail["spaces"]] == ["Reading", "Travel"]
            listed = [[x["name"] for x in e["spaces"]] for e in detail["selections"]]
            assert listed == [["Reading"], ["Travel"]]
        # Editing the saved item clears the current result until it is extracted again. The pin keeps its
        # text; the following Space borrows neither the pin nor the saved item.
        world.conn.execute("UPDATE saved_items SET extracted_text='Edited on the saved item only.' WHERE id=%s", (item,))
        assert shown() == {("Reading",): TEXTS["I4"], ("Travel",): None}
    with world.graph() as g:  # An unfiled item has no Space result, so it keeps its own fields.
        assert brain_graph.details(g, world.iid("I5"))["description"] == TEXTS["I5"]


def test_s12_removal_takes_effect_on_the_next_read(world):
    with world.change():
        world.conn.execute("DELETE FROM space_saved_items WHERE space_id=%s AND item_id=%s",
                           (world.spaces["reading"], world.items["I3"]["id"]))
        with world.graph() as g:
            [gc] = nodes(g, "concept", "garbage collection")
            assert spaces_of(world, gc) == {"eng"} and world.iid("I3") not in g.items
        assert world.one("SELECT count(*) AS n FROM brain_result_concepts WHERE result_id=%s",
                         world.results["I3"]["id"])["n"] == 1  # history is kept


def test_s13_tampered_evidence_shows_no_quote(world):
    with world.graph() as g:
        [gc] = nodes(g, "concept", "garbage collection")
        found = brain_graph.evidence(g, world.items["I3"]["id"], gc["id"])["evidence"]
        assert found[0]["verified"] and found[0]["quotes"][0]["text"].casefold() == "garbage collection"
        assert found[0]["source_url"] is None or found[0]["source_url"].endswith("/I3")
    with world.change():
        world.mention("I3", "concept", "safety", key="bad", digest="0" * 64)
        with world.graph() as g:
            [bad] = nodes(g, "concept", "safety")
            [entry] = brain_graph.evidence(g, world.items["I3"]["id"], bad["id"])["evidence"]
            assert entry["verified"] is False and entry["quotes"] == []


def test_s14_a_hidden_identity_cannot_bridge_two_visible_ones(world):
    with world.change():
        world.mention("I1", "concept", "coffee", key="x")
        world.mention("I2", "concept", "settings", key="hidden")
        world.mention("I3", "concept", "pauses", key="y")
        world.decide("x", "hidden", "same")
        world.decide("hidden", "y", "same")
        with world.graph() as g:
            assert any({world.ids["x"], world.ids["y"]} <= n["identity_ids"] for n in g.nodes.values())
        with world.graph(allowed=["travel", "reading"]) as g:
            joined = [n for n in g.nodes.values() if {world.ids["x"], world.ids["y"]} <= n["identity_ids"]]
            assert joined == [] and not nodes(g, "concept", "settings")


def test_filters_search_and_pagination(world):
    with world.graph() as g:
        assert set(i["id"] for i in g.matching(space_ids=[world.spaces["eng"]])[0]) == {world.iid("I2"), world.iid("I7")}
        only = brain_graph.overview(g, kind="concept")
        assert {n["type"] for n in only["nodes"]} == {"space", "item", "concept"}
        assert brain_graph.overview(g, content_type="pdf")["counts"]["items"] == len(g.items)
        assert not [n for n in brain_graph.overview(g, content_type="pdf")["nodes"] if n["type"] == "item"]
        hit = brain_graph.search(g, q="GARBAGE")
        assert [n["type"] for n in hit["nodes"] if n["type"] != "space"] == ["concept"]
        for space in g.spaces:
            sid, seen, cursor = str(space["id"]), [], None
            for _ in range(10):
                page = brain_graph.overview(g, space_ids=[sid], limit=1, cursor=cursor)
                seen += [n["id"] for n in page["nodes"] if n["type"] == "item"]
                cursor = page["cursor"]
                if not cursor:
                    break
            assert sorted(seen) == sorted(i["id"] for i in g.items.values() if sid in i["space_ids"])
        with pytest.raises(AppError):
            brain_graph.overview(g, cursor="anything")


def test_overview_gives_every_space_its_newest_items_without_subjects(world):
    with world.change():
        # I3 joined Engineering first and Reading much later: each Space orders it by its own date.
        for space, item, age in (("eng", "I2", 3), ("eng", "I7", 2), ("eng", "I3", 9), ("reading", "I3", 1), ("reading", "I4", 5)):
            world.conn.execute("INSERT INTO space_saved_items(space_id,item_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                               (world.spaces[space], world.items[item]["id"]))
            world.conn.execute("UPDATE space_saved_items SET added_at=now()-%s*interval '1 day' WHERE space_id=%s AND item_id=%s",
                               (age, world.spaces[space], world.items[item]["id"]))
        with world.graph() as g:
            first = brain_graph.overview(g, limit=1)
            spaces = {n["space_id"]: n for n in first["nodes"] if n["type"] == "space"}
            shown = {n["id"] for n in first["nodes"] if n["type"] == "item"}
            assert {n["type"] for n in first["nodes"]} == {"space", "item"}
            assert {e["type"] for e in first["edges"]} == {"in_space"} and first["truncated"] and first["cursor"] is None
            assert world.iid("I7") in shown and world.iid("I3") in shown  # newest in Engineering, newest in Reading
            assert all(any(sid in n["space_ids"] for n in first["nodes"] if n["type"] == "item") for sid in spaces)
            assert all(n["match_count"] == n["item_count"] and n["cursor"] for n in spaces.values())
            [shared] = [n for n in first["nodes"] if n["id"] == world.iid("I3")]
            assert set(shared["space_ids"]) == {world.spaces["eng"], world.spaces["reading"]}
            eng = brain_graph.overview(g, space_ids=[world.spaces["eng"]], limit=10)
            assert "concept" in {n["type"] for n in eng["nodes"]} and any(e["type"] == "mentions" for e in eng["edges"])
        with world.graph(allowed=["travel"]) as g:
            restricted = brain_graph.overview(g)
            assert [n["space_id"] for n in restricted["nodes"] if n["type"] == "space"] == [world.spaces["travel"]]




# ---- the narrow reader answers exactly as the full graph does -----------------


@contextmanager
def hard_cases(w):
    """Adds what makes narrow reads hard: shared and tied items, an empty Space, pins, merges across Spaces."""
    spaces, results, ids = dict(w.spaces), dict(w.results), dict(w.ids)
    with w.change():
        w.space("empty", "A", "Empty")
        w.file("reading", "I2")  # I2 is now in two Spaces
        old = w.results["I4"]
        w.result("I4-new", "I4", "Programming on the road: writing Rust on trains instead.")
        w.conn.execute(
            "UPDATE space_item_extraction_states SET selection_mode='pinned',pinned_extraction_id=%s,"
            "pinned_content_version_id=%s,pinned_result_id=%s WHERE space_id=%s AND item_id=%s",
            (old["extraction"], old["version"], old["id"], w.spaces["reading"], w.items["I4"]["id"]))
        w.mention("I4-new", "entity", "Rust", key="rust")
        # A merged concept whose two spellings are seen through different Spaces' results.
        w.mention("I1", "concept", "coffee", key="coffee")
        w.mention("I4", "concept", "trains", key="trains")  # only Reading's pinned result has it
        w.decide("coffee", "trains", "same")
        w.mention("I1", "concept", "Java", key="java-a")
        w.mention("I3", "concept", "memory", key="memory-a")  # same name twice, not decided
        w.mention("I2", "concept", "Java", key="java-b")
        w.mention("I3", "concept", "safety", key="safety")
        w.mention("I2", "concept", "settings", key="settings")
        w.decide("coffee", "settings", "same")
        w.decide("settings", "safety", "same")
        w.decide("coffee", "safety", "different")
        w.mention("I3", "untyped", "safety", key="topic-a")
        w.mention("I7", "untyped", "beginners", key="topic-b")
        # Ties: several items joined at the same instant.
        w.conn.execute("UPDATE space_saved_items SET added_at=date_trunc('day',now()) WHERE space_id=ANY(%s::uuid[])",
                       ([w.spaces["eng"], w.spaces["reading"]],))
        try:
            yield
        finally:
            for target, kept in ((w.spaces, spaces), (w.results, results), (w.ids, ids)):
                target.clear()
                target.update(kept)


def answer(view, graph, *args, **kwargs):
    try:
        return view(graph, *args, **kwargs)
    except (NotFoundError, AppError) as error:
        return type(error).__name__, str(error)


def test_narrow_reads_match_the_full_graph(world):
    w = world
    with hard_cases(w):
        ids, spaces = set(), list(w.spaces.values())
        for account in ("A", "B"):
            for typed in (TYPED, None):
                with w.graph(account, typed=typed) as g:
                    ids |= set(g.items) | set(g.nodes)
        ids |= {w.iid("I5"), "item:nonsense", "concept:nonsense", "topic:x:y", f"item:{uuid4()}", f"entity:{uuid4()}",
                w.iid("I2").upper(), "space:nonsense", f"space:{uuid4()}"} | {f"space:{s}" for s in spaces}
        cursors = [None, "nonsense"]
        compared = 0
        for account, allowed, typed in (("A", None, TYPED), ("A", None, None), ("A", ["travel"], TYPED),
                                        ("A", ["travel", "eng"], TYPED), ("A", [], TYPED), ("B", None, TYPED),
                                        ("B", ["travel"], TYPED)):
            allowed_ids = None if allowed is None else [w.spaces[s] for s in allowed]
            with w.reading(account) as conn:
                subject = w.users[account]
                full = brain_graph.Graph(conn, subject, typed_recipe=typed, allowed=allowed_ids)

                def same(view, *args, **kwargs):
                    nonlocal compared
                    lazy = LazyGraph(conn, subject, typed_recipe=typed, allowed=allowed_ids)
                    expected = answer(view, full, *args, **kwargs)
                    assert answer(view, lazy, *args, **kwargs) == expected, (account, allowed, typed, view.__name__, args, kwargs)
                    compared += 1
                    return expected

                wide = account == "A" and allowed is None and typed == TYPED  # everything is tried here once
                both = [w.spaces["travel"], w.spaces["reading"]]
                same(brain_graph.overview)
                for wanted in [None, *([s] for s in spaces), both] if wide else [None, [w.spaces["travel"]], both]:
                    for kind in (None, "item", "concept", "entity", "topic") if wide else (None, "concept", "topic"):
                        same(brain_graph.overview, space_ids=wanted, kind=kind)
                same(brain_graph.overview, content_type="text", limit=2)
                same(brain_graph.overview, content_type="pdf")
                for space in spaces if wide else []:  # every page boundary, including between tied items
                    for cursor in cursors:
                        same(brain_graph.overview, space_ids=[space], cursor=cursor, limit=1)
                    page = same(brain_graph.overview, space_ids=[space], limit=1)
                    for _ in range(8):
                        if not isinstance(page, dict) or not page["cursor"]:
                            break
                        page = same(brain_graph.overview, space_ids=[space], cursor=page["cursor"], limit=1)
                same(brain_graph.unfiled)
                same(brain_graph.unfiled, q="java", content_type="text", limit=1)
                for q in ("java", "coffee", "I3"):
                    same(brain_graph.search, q=q)
                for node_id in sorted(ids) if wide else sorted(set(full.items) | set(full.nodes) | {w.iid("I2"), w.iid("I5")}):
                    same(brain_graph.details, node_id)
                    same(brain_graph.neighbors, node_id)
                    if wide:
                        same(brain_graph.neighbors, node_id, limit=1)
                for source, target in sorted(full.mentions):
                    same(brain_graph.evidence, source.removeprefix("item:"), target)
                for key in ("I1", "I4", "I6") if wide else ():  # pairs that are hidden or not connected
                    for target in sorted(i for i in ids if i.startswith(("concept:", "entity:", "topic:"))):
                        same(brain_graph.evidence, w.items[key]["id"], target)
        assert compared > 400


def test_narrow_reads_give_ids_no_access(world):
    w = world
    with hard_cases(w):
        with w.graph("A") as g:
            theirs = sorted(set(g.items) | set(g.nodes))
            pairs = sorted(g.mentions)
        spaces = [w.spaces[k] for k in ("travel", "eng", "reading")]
        with w.reading("B") as conn:
            def lazy(**kwargs):
                return LazyGraph(conn, w.users["B"], typed_recipe=TYPED, **kwargs)

            for node_id in [*theirs, w.iid("I5"), *(f"space:{s}" for s in spaces)]:
                for view in (brain_graph.details, brain_graph.neighbors):
                    with pytest.raises(NotFoundError):
                        view(lazy(), node_id)
            for source, target in pairs:
                with pytest.raises(NotFoundError):
                    brain_graph.evidence(lazy(), source.removeprefix("item:"), target)
            own = brain_graph.overview(lazy(), space_ids=spaces)
            # B sees only its own empty-handed Space node: nothing of A is selected by naming A's Spaces.
            assert [n["label"] for n in own["nodes"]] == ["Private"] and own["counts"]["items"] == 1
            # Even with the other account's Space ids as the authorized set.
            stolen = brain_graph.overview(lazy(allowed=spaces))
            assert stolen["nodes"] == [] and stolen["counts"]["items"] == 0 and stolen["counts"]["unfiled"] == 0
        with w.reading("A") as conn:  # A restricted caller cannot reach outside its Space by naming things.
            def travel():
                return LazyGraph(conn, w.users["A"], typed_recipe=TYPED, allowed=[w.spaces["travel"]])

            out = brain_graph.overview(travel(), space_ids=[w.spaces["eng"]])
            assert not [n for n in out["nodes"] if n["type"] != "space"] and out["counts"]["items"] == 2
            for node_id in (w.iid("I2"), w.iid("I5"), f"space:{w.spaces['eng']}"):
                with pytest.raises(NotFoundError):
                    brain_graph.details(travel(), node_id) if not node_id.startswith("space:") \
                        else brain_graph.neighbors(travel(), node_id)


def test_narrow_reads_use_a_fixed_number_of_statements(world):
    w = world

    class Counting:
        def __init__(self, conn):
            self.conn, self.count = conn, 0

        def execute(self, sql, params=None):
            self.count += 1
            return self.conn.execute(sql, params)

    with hard_cases(w):
        with w.graph("A") as g:
            merged = next(n["id"] for n in g.nodes.values() if w.ids["coffee"] in n["identity_ids"])
        with w.reading("A") as conn:
            def statements(view, *args, **kwargs):
                counting = Counting(conn)
                view(LazyGraph(counting, w.users["A"], typed_recipe=TYPED), *args, **kwargs)
                return counting.count

            assert statements(brain_graph.overview) == 3  # owner, Spaces, the view
            # Search is the original read: owner, Spaces, visible graph, decisions, unfiled count.
            assert statements(brain_graph.search, q="java") == 5
            assert statements(brain_graph.overview, space_ids=[w.spaces["eng"]]) == 3
            assert statements(brain_graph.details, merged) == 3
            assert statements(brain_graph.evidence, w.items["I4"]["id"], merged) == 4  # and every source at once


def test_routes_are_off_by_default_and_read_only_when_on(world, monkeypatch):
    from fastapi.testclient import TestClient

    from app.api.routes import brain as routes
    from app.core.auth import AuthenticatedUser, get_current_user
    from app.core.config import get_settings
    from app.main import app

    current = {"account": "A"}
    used = []

    def settings():
        return tuple(world.one("SELECT current_setting('plan_cache_mode') AS plan, "
                               "current_setting('transaction_read_only') AS read_only").values())

    @contextmanager
    def connection():
        with world.conn.transaction(force_rollback=True):
            world.conn.execute("SELECT set_config('app.auth_subject',%s,true)", (world.users[current["account"]],))
            world.conn.execute("SET LOCAL ROLE contexo_api")
            yield world.conn
            used.append(settings())

    monkeypatch.setattr(routes, "get_connection", connection)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=world.users[current["account"]], email=None, name=None, claims={})
    try:
        client = TestClient(app)
        base = "/api/v1/brain"
        monkeypatch.setattr(get_settings(), "brain_unified_graph", False)
        assert client.get(f"{base}/overview").status_code == 404
        monkeypatch.setattr(get_settings(), "brain_unified_graph", True)
        overview = client.get(f"{base}/overview")
        assert overview.status_code == 200, overview.text
        assert used == [("force_custom_plan", "on")] and settings() == ("auto", "off")  # ends with the request
        # Typed fixtures are not served live: only items and the V1 topic.
        assert {n["type"] for n in overview.json()["nodes"]} == {"space", "item"}
        expanded = client.get(f"{base}/overview?space_id={world.spaces['eng']}").json()["nodes"]
        assert {n["type"] for n in expanded} == {"space", "item", "topic"}
        topic = next(n["id"] for n in expanded if n["type"] == "topic")
        evidence = client.get(f"{base}/evidence/{world.items['I7']['id']}/{topic}")
        assert evidence.status_code == 200 and evidence.json()["evidence"][0]["verified"]
        for path in ("search?q=Java", "unfiled", f"nodes/{topic}", f"nodes/{topic}/neighbors"):
            assert client.get(f"{base}/{path}").status_code == 200, path
        assert client.get(f"{base}/overview?cursor=nonsense").status_code == 422
        current["account"] = "B"
        for path in (f"nodes/{topic}", f"nodes/{topic}/neighbors", f"evidence/{world.items['I7']['id']}/{topic}"):
            assert client.get(f"{base}/{path}").status_code == 404, path
    finally:
        app.dependency_overrides.clear()
