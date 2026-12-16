"""Tests for kb_build.py and quote_guard.py on a small synthetic corpus (no game data needed).

The synthetic lines are our own words; nothing here quotes the game.
"""

import json
import pathlib
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import kb_build  # noqa: E402
import quote_guard  # noqa: E402

LINE = "Der Wirt zählt jeden Abend seine Münzen hinter dem Tresen."
WORLD = [
    {"world": "NEWWORLD.ZEN", "kind": "waypoint", "name": "NW_TAVERNE_IN_04", "x": 0, "y": 0, "z": 0},
    {"world": "NEWWORLD.ZEN", "kind": "container", "name": "CHEST_A", "x": 100, "y": 0, "z": 0, "locked": False,
     "key": "", "pick": "", "contents": "ItMi_Gold:5, ItFo_Water, ItMi_Gold:2"},
    {"world": "NEWWORLD.ZEN", "kind": "container", "name": "", "x": 90000, "y": 0, "z": 0, "locked": True,
     "key": "", "pick": "", "contents": ""},
]
HISTORY = {"BAU_970_ORLAN": {"id": "970", "start": "START", "events": [], "insertions": [],
                             "routines": {"START": [{"activity": "TA_STAND_DRINKING", "from": 480, "to": 480,
                                                     "wp": "NW_TAVERNE_IN_04"}]}}}


def mechanics(folder, line=LINE):
    files = {"functions.json": {}, "items.json": {"ITMI_GOLD": {}, "ITFO_WATER": {}},
             "quests.json": {"Ein Auftrag": {"variables": ["MIS_X"], "dialogues": ["DIA_ORLAN_X"],
                                             "npcs": ["BAU_970_ORLAN"]},
                             "Noch ein Eintrag": {"variables": ["MIS_X"], "dialogues": [], "npcs": ["BAU_970_ORLAN"]}},
             "npcs.json": {"BAU_970_ORLAN": {"name": "Orlan", "guild": "GIL_BAU"},
                           "PC_HERO": {"name": "Ich", "guild": "GIL_NONE"}},
             "dialogues.json": [{"id": "DIA_ORLAN_X", "npc": "BAU_970_ORLAN", "condition": {}, "information": {}}],
             "lines.json": {"DIA_ORLAN_X_05_01": line}}
    for name, data in files.items():
        (folder / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (folder / "world.jsonl").write_text("".join(json.dumps(r) + "\n" for r in WORLD), encoding="utf-8")


def claim_file(folder, text="Orlan zählt abends sein Geld.", extra=None):
    claims = [{"id": "c:orlan.is.counter", "subject": "npc:BAU_970_ORLAN", "predicate": "is",
               "object": {"value": "zählt sein Geld"}, "text": text, "assertion": "fact", "holder": None,
               "provenance": [{"kind": "line", "key": "DIA_ORLAN_X_05_01", "speaker": "npc:BAU_970_ORLAN"}],
               "valid": {"world": "NEWWORLD.ZEN", "chapters": None, "hours": None, "conditions": None},
               "status": "active", "origin": "test"},
              {"id": "c:orlan.owns.chest", "subject": "npc:BAU_970_ORLAN", "predicate": "owns",
               "object": {"world": "NEWWORLD.ZEN", "kind": "container", "name": "CHEST_A", "pos": [110, 0, 0]},
               "text": "Orlan gehört die Truhe am Tresen.", "assertion": "fact", "holder": None,
               "provenance": [{"kind": "placement", "ref": {"world": "NEWWORLD.ZEN", "kind": "container",
                                                            "name": "CHEST_A", "pos": [110, 0, 0]}}],
               "valid": {"world": "NEWWORLD.ZEN", "chapters": None, "hours": None, "conditions": None},
               "status": "active", "origin": "test"}] + (extra or [])
    (folder / "test.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in claims),
                                       encoding="utf-8")


def rows(db_path, sql, *args):
    with sqlite3.connect(db_path) as db:
        return db.execute(sql, args).fetchall()


with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    mech, claims, db_path = tmp / "mechanics", tmp / "claims", tmp / "kb" / "kb.sqlite"
    mech.mkdir()
    claims.mkdir()
    mechanics(mech)
    claim_file(claims)
    quiet = lambda *a: None  # noqa: E731

    # a fresh build: everything active, the chest resolved, derived rows present, the index current
    assert kb_build.staleness(db_path, mech, claims), "a missing index is stale"
    kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)
    assert kb_build.staleness(db_path, mech, claims) == [], kb_build.staleness(db_path, mech, claims)
    assert rows(db_path, "SELECT count(*) FROM claims WHERE status = 'needs_review'") == [(0,)]
    (chest,), = rows(db_path, "SELECT object FROM claims WHERE id = 'c:orlan.owns.chest'")
    assert chest == "ref:0", chest  # object ids count placed objects only, dump-scoped (A3)
    assert rows(db_path, "SELECT name FROM entities WHERE id = 'npc:PC_HERO'") == [("der Held",)], "not the game's Ich"
    assert ("held",) in rows(db_path, "SELECT alias FROM aliases WHERE entity = 'npc:PC_HERO'")
    derived = dict(rows(db_path, "SELECT predicate, count(*) FROM claims WHERE layer = 'derived' GROUP BY 1"))
    assert derived == {"member_of": 1, "scheduled_at": 1, "initially_contains": 2, "associated_with_quest": 1}, derived
    assert rows(db_path, "SELECT json FROM claims WHERE id = 'c:d:initially_contains:0:ITMI_GOLD'")[0][0].count(
        '"count": 7'), "repeated items in a container are summed"
    (sched,), = rows(db_path, "SELECT object FROM claims WHERE predicate = 'scheduled_at'")
    assert sched == "wp:NEWWORLD.ZEN/NW_TAVERNE_IN_04", "a world-less NPC takes the world that has the waypoint"
    assert rows(db_path, "SELECT id FROM claims_fts WHERE claims_fts MATCH 'geld'") == [("c:orlan.is.counter",)]
    assert rows(db_path, "SELECT count(*) FROM claims_fts WHERE id LIKE 'c:d:%'") == [(0,)], "derived rows are not ranked"
    assert rows(db_path, "SELECT entity FROM aliases WHERE alias = 'orlan'") == [("npc:BAU_970_ORLAN",)]

    # a changed claim file makes the index stale
    claim_file(claims, text="Orlan zählt jeden Abend sein Geld.")
    assert any("claims changed" in r for r in kb_build.staleness(db_path, mech, claims))

    # a cited line that changed since it was accepted flags the claim for review, it is not deleted,
    # and the flag survives further builds until a curator accepts the new line
    mechanics(mech, line=LINE.replace("Münzen", "Taler"))
    assert any("corpus changed" in r for r in kb_build.staleness(db_path, mech, claims))
    for _ in range(2):
        kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)
        (status, review, stored), = rows(db_path, "SELECT status, review, json FROM claims WHERE id = 'c:orlan.is.counter'")
        assert status == "needs_review" and "changed since it was accepted" in review, (status, review)
        assert json.loads(stored)["status"] == "needs_review", "the stored JSON agrees with the column"
    assert kb_build.staleness(db_path, mech, claims) == []
    kb_build.accept({"c:orlan.is.counter"}, db_path, mech, claims)
    assert any("accepted changed" in r for r in kb_build.staleness(db_path, mech, claims))
    kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)
    assert rows(db_path, "SELECT status FROM claims WHERE id = 'c:orlan.is.counter'") == [("active",)]
    try:
        kb_build.accept({"c:nobody"}, db_path, mech, claims)
        raise AssertionError("accepting an unknown claim must fail")
    except SystemExit:
        pass

    # a reference that no longer resolves, as object or as subject, flags the claim and the build goes on
    chest_ref = {"world": "NEWWORLD.ZEN", "kind": "container", "name": "CHEST_A", "pos": [110, 0, 0]}
    holds = {"id": "c:chest.contains.gold", "subject": chest_ref, "predicate": "is", "object": {"value": "voll Gold"},
             "text": "In der Truhe liegt Gold.", "assertion": "fact", "holder": None,
             "provenance": [{"kind": "placement", "ref": chest_ref}],
             "valid": {"world": "NEWWORLD.ZEN", "chapters": None, "hours": None, "conditions": None},
             "status": "active", "origin": "test"}
    claim_file(claims, extra=[holds])
    WORLD[1]["x"] = 5000
    mechanics(mech, line=LINE.replace("Münzen", "Taler"))
    kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)
    for cid in ("c:orlan.owns.chest", "c:chest.contains.gold"):
        (status, review), = rows(db_path, "SELECT status, review FROM claims WHERE id = ?", cid)
        assert status == "needs_review" and "matches 0 objects" in review, (cid, status, review)
    WORLD[1]["x"] = 100
    mechanics(mech, line=LINE.replace("Münzen", "Taler"))
    claim_file(claims)

    # inputs that change while the build runs are not published under the old fingerprints
    before = db_path.stat().st_mtime_ns
    def meddle(*_):
        claim_file(claims, text="Orlan zählt sein Geld am Abend.")
    try:
        kb_build.build(db_path, mech, claims, history=HISTORY, log=meddle)
        raise AssertionError("a build whose inputs changed must not publish")
    except SystemExit as stop:
        assert "changed while building" in str(stop), stop
    assert db_path.stat().st_mtime_ns == before
    assert not list(db_path.parent.glob("*.tmp")), "no temporary files left behind"
    claim_file(claims)
    kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)

    # claims that fail the checker build nothing and leave the old index in place
    before = db_path.stat().st_mtime_ns
    bad = {"id": "c:bad", "subject": "npc:NOBODY", "predicate": "is", "object": {"value": "x"}, "text": "Niemand.",
           "assertion": "fact", "holder": None, "provenance": [], "valid": None, "status": "active", "origin": "t"}
    claim_file(claims, extra=[bad])
    try:
        kb_build.build(db_path, mech, claims, history=HISTORY, log=quiet)
        raise AssertionError("a failing claim must stop the build")
    except SystemExit as stop:
        assert "nothing built" in str(stop), stop
    assert db_path.stat().st_mtime_ns == before and not list(db_path.parent.glob("*.tmp"))

    # the quote guard finds six words in a row from a line, in claims and in sheets, and names only the key
    claim_file(claims, text="Er zählt jeden Abend seine Münzen hinter dem Tresen, sagt man.")
    sheets = tmp / "sheets"
    (sheets / "characters").mkdir(parents=True)
    (sheets / "places").mkdir()
    (sheets / "characters" / "orlan.json").write_text(json.dumps(
        {"core": "Ruhig.", "beliefs": [{"believes": "Der Wirt zählt jeden Abend seine Münzen hinter dem Tresen."}],
         "evidence": [{"key": "DIA_ORLAN_X_05_01"}]}, ensure_ascii=False), encoding="utf-8")
    hits = quote_guard.scan({"DIA_ORLAN_X_05_01": LINE}, claims, sheets)
    assert [w.split()[-1] for w, _ in hits] == ["text", "beliefs[0].believes"], hits
    assert all(keys == ["DIA_ORLAN_X_05_01"] for _, keys in hits)
    claim_file(claims)
    (sheets / "characters" / "orlan.json").write_text('{"core": "Zählt abends sein Geld."}', encoding="utf-8")
    assert quote_guard.scan({"DIA_ORLAN_X_05_01": LINE}, claims, sheets) == []

print("ok")
