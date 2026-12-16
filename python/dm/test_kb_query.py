"""Tests for kb_query.py on a small synthetic index (no game data needed; our own words only)."""

import json
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import kb_build  # noqa: E402
import kb_query as q  # noqa: E402

NW = "NEWWORLD.ZEN"
LINES = {"DIA_ORLAN_X_05_01": "Im Keller lagert mein bester Schnaps, das bleibt unter uns.",
         "DIA_ORLAN_X_05_02": "Die Gäste kommen seltener, seit die Kuttenträger umgehen."}
WORLD = [
    {"world": NW, "kind": "waypoint", "name": "NW_TAVERNE_IN_04", "x": 0, "y": 0, "z": 0},
    {"world": NW, "kind": "waypoint", "name": "NW_TAVERNE", "x": 3000, "y": 0, "z": 0},
    {"world": NW, "kind": "waypoint", "name": "NW_NEAR_TAVERN", "x": 200, "y": 0, "z": 300},
    {"world": NW, "kind": "container", "name": "CHEST_A", "x": 100, "y": 0, "z": 0, "locked": False, "key": "",
     "pick": "", "contents": "ItMi_Gold:5"},
    {"world": NW, "kind": "door", "name": "", "x": 2900, "y": 0, "z": 0, "locked": True, "key": "", "pick": ""},
    {"world": NW, "kind": "item", "name": "ITFO_WATER", "instance": "ITFO_WATER", "x": 50, "y": 0, "z": 0},
]
INSERT = {"world": NW, "chapter": 1, "guarded": False, "wp": "NW_TAVERNE_IN_04", "source": {"kind": "startup",
                                                                                             "id": "STARTUP_NW"}}
HISTORY = {
    "BAU_970_ORLAN": {"id": "970", "start": "START", "insertions": [INSERT], "events": [
        {"op": "routine", "routine": "OUTSIDE", "source": {"kind": "dialogue", "id": "DIA_ORLAN_X"}, "guarded": False,
         "world": None, "chapter": None, "guard_refs": ["SOME_FLAG"]}],
        "routines": {"START": [{"activity": "TA_STAND_DRINKING", "from": 480, "to": 1320, "wp": "NW_TAVERNE_IN_04"},
                               {"activity": "TA_SLEEP", "from": 1320, "to": 480, "wp": "NW_TAVERNE"}],
                     "OUTSIDE": [{"activity": "TA_SIT_BENCH", "from": 0, "to": 0, "wp": "NW_TAVERNE"}]}},
    "BAU_971_BAUER": {"id": "971", "start": "START", "insertions": [dict(INSERT, guarded=True)], "events": [],
                      "routines": {"START": [{"activity": "TA_SIT_CHAIR", "from": 0, "to": 0,
                                              "wp": "NW_TAVERNE_IN_04"}]}},
}


def claim(cid, text, **extra):
    base = {"id": cid, "subject": "npc:BAU_970_ORLAN", "predicate": "is", "object": {"value": "x"}, "text": text,
            "assertion": "fact", "holder": None,
            "provenance": [{"kind": "line", "key": "DIA_ORLAN_X_05_01", "speaker": "npc:BAU_970_ORLAN"}],
            "valid": {"world": NW, "chapters": None, "hours": None, "conditions": None}, "status": "active",
            "origin": "test"}
    base.update(extra)
    return base


CLAIMS = [
    claim("c:orlan.hides.schnaps", "Orlan verwahrt Wacholderschnaps im Keller und spricht nicht darüber.",
          predicate="hides", object="topic:wettsaufen"),
    claim("c:orlan.fears.kutten", "Orlan merkt, dass weniger Gäste kommen, seit Männer in Kutten umgehen.",
          provenance=[{"kind": "line", "key": "DIA_ORLAN_X_05_02", "speaker": "npc:BAU_970_ORLAN"}],
          valid={"world": NW, "chapters": [3, 6], "hours": None, "conditions": None}),
    claim("c:bauer.knows.orlan", "Der Bauer am Tisch kennt den Wirt seit Jahren.", subject="npc:BAU_971_BAUER",
          predicate="knows", object="npc:BAU_970_ORLAN", assertion="invention", provenance=[],
          episode="tavernenalltag"),
    claim("c:lares_di.is.captain", "Lares steuert das Schiff zur Insel.", subject="npc:VLK_449_LARES_DI",
          provenance=[{"kind": "line", "key": "DIA_ORLAN_X_05_01", "speaker": "npc:BAU_970_ORLAN"}],
          assertion="reported", holder="npc:BAU_970_ORLAN"),
    claim("c:lares.knows_about.orlans_ring", "Lares weiß, dass der Wirt zum Bund gehört.", subject="npc:VLK_449_LARES",
          predicate="knows_about", object="topic:orlans_ring"),
    claim("c:bauer.fears.orlan", "Der Bauer hat Angst vor dem Wirt.", subject="npc:BAU_971_BAUER", predicate="fears",
          object="npc:BAU_970_ORLAN", provenance=[{"kind": "interpretation", "basis": ["DIA_ORLAN_X_05_02"]}],
          assertion="hypothesis"),
]


def write(folder, mech, claims=CLAIMS, lines=LINES):
    files = {"functions.json": {}, "items.json": {"ITMI_GOLD": {}, "ITFO_WATER": {}}, "quests.json": {},
             "npcs.json": {"BAU_970_ORLAN": {"name": "Orlan", "guild": "GIL_BAU"},
                           "BAU_971_BAUER": {"name": "Bauer", "guild": "GIL_BAU"},
                           "BAU_972_BAUER": {"name": "Bauer", "guild": "GIL_BAU"},
                           "VLK_449_LARES": {"name": "Lares", "guild": "GIL_NONE"},
                           "VLK_449_LARES_DI": {"name": "Lares", "guild": "GIL_NONE"}},
             "dialogues.json": [{"id": "DIA_ORLAN_X", "npc": "BAU_970_ORLAN", "condition": {}, "information": {}}],
             "lines.json": lines}
    for name, data in files.items():
        (mech / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (mech / "world.jsonl").write_text("".join(json.dumps(r) + "\n" for r in WORLD), encoding="utf-8")
    (folder / "test.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in claims),
                                       encoding="utf-8")


# pure helpers
assert q.fold("Gäste Schlüssel") == "gaste schlussel"
assert q.stem("verschwand") == "verschw" and q.stem("kater") == "kater"
assert ("wett", "geld") in q._variants("wettgeld", {"wette", "geld"}), q._variants("wettgeld", {"wette", "geld"})
assert q._covers(("wett", "geld"), {"wette", "geld"}) and not q._covers(("wett", "geld"), {"wette"})
assert q.query_terms("Wer ist der Wirt der Taverne?") == ["wirt", "taverne"]

# the scorer: forbidden entries in any group, and a holder alone is no lookup hit
import kb_eval  # noqa: E402
gold_absent = {"gold": {"absent": ["VLK_4006_BOTE", ["BAU_952_VINO", "FLEE"]]}}
assert not kb_eval.score_structured(gold_absent, {"unknown": [{"npc": "VLK_4006_BOTE", "routine": "REST"}]})[0]
assert kb_eval.score_structured(gold_absent, {"possible": [{"npc": "VLK_4006_BOTE", "routines": [{"routine": "REST"}]}]})[0], \
    "a bare id may still be possible"
assert not kb_eval.score_structured(gold_absent, {"possible": [{"npc": "BAU_952_VINO", "routines": [{"routine": "FLEE"}]}]})[0]
assert not kb_eval.score_structured(gold_absent, {"unknown": [{"npc": "BAU_952_VINO", "routine": "FLEE"}]})[0]
assert kb_eval.score_structured(gold_absent, {"unknown": [{"npc": "BAU_952_VINO", "routine": "START"}]})[0]
report = {"subject": "npc:X", "object": "npc:Y", "holder": "npc:GOLD", "provenance": [{"key": "K"}]}
assert kb_eval.score_lookup({"gold": {"entities": ["GOLD"], "keys": ["K"]}}, {"results": [report]}) == (False, None)

with tempfile.TemporaryDirectory() as tmp:
    tmp = pathlib.Path(tmp)
    mech, claims, db = tmp / "mech", tmp / "claims", tmp / "kb" / "kb.sqlite"
    mech.mkdir()
    claims.mkdir()
    write(claims, mech)
    kb_build.build(db, mech, claims, history=HISTORY, log=lambda *a: None)
    real_staleness = kb_build.staleness
    kb_build.staleness = lambda path: real_staleness(path, mech, claims)
    try:
        # kb_place: the routine at the hour, the guarded insertion as unknown, a possible switch, objects and items
        day = q.kb_place("zone:taverne_kreuzung/innen", chapter=1, minute=600, db_path=db)
        assert [r["npc"] for r in day["scheduled"]] == ["BAU_970_ORLAN"], day
        assert day["scheduled"][0]["activities"] == ["TA_STAND_DRINKING"]
        assert day["scheduled"][0]["group"] == "default" and day["scheduled"][0]["unless"][0]["guard_refs"] == ["SOME_FLAG"]
        assert [r["npc"] for r in day["unknown"]] == ["BAU_971_BAUER"], day["unknown"]
        assert [o["kind"] for o in day["objects"]] == ["container"] and "items" not in day, "items only when asked"
        with_items = q.kb_place("zone:taverne_kreuzung/innen", chapter=1, minute=600, with_items=True, db_path=db)
        assert [i["kind"] for i in with_items["items"]] == ["item"]
        night = q.kb_place("zone:taverne_kreuzung/vor dem Haus", chapter=1, minute=1400, db_path=db)
        assert [r["npc"] for r in night["scheduled"]] == ["BAU_970_ORLAN"], night
        assert [(p["npc"], [r["routine"] for r in p["routines"]]) for p in night["possible"]] == \
            [("BAU_970_ORLAN", ["OUTSIDE"])], \
            "another routine to the same place is still a possible switch, with another activity"
        noon_out = q.kb_place("zone:taverne_kreuzung/vor dem Haus", chapter=1, minute=600, db_path=db)
        assert [(p["npc"], p["name"]) for p in noon_out["possible"]] == [("BAU_970_ORLAN", "Orlan")]
        assert noon_out["possible"][0]["routines"][0]["via"][0]["source"]["id"] == "DIA_ORLAN_X"
        wide = q.kb_place("zone:taverne_kreuzung/vor dem Haus", db_path=db)
        assert wide["chapter"] is None and [(r["npc"], r["activities"]) for r in wide["scheduled"]] == \
            [("BAU_970_ORLAN", ["TA_SLEEP"])], "no minute widens the answer; the activity is the one at this place"
        assert wide["scheduled"][0]["chapters"] == [1, 2, 3, 4, 5, 6]
        assert q.kb_place("zone:taverne_kreuzung/innen", world="OLDWORLD.ZEN", db_path=db)["not_applicable"]
        near = q.kb_place(f"wp:{NW}/NW_TAVERNE_IN_04", radius=150, db_path=db)
        assert [o["name"] for o in near["objects"]] == ["CHEST_A"] and near["objects"][0]["ref"] == "ref:0"
        far = q.kb_place(f"wp:{NW}/NW_TAVERNE_IN_04", radius=3000, distance="horizontal", db_path=db)
        assert [o["kind"] for o in far["objects"]] == ["container", "door"]
        paged = q.kb_place(f"wp:{NW}/NW_TAVERNE_IN_04", radius=3000, limit=1, db_path=db)
        assert len(paged["objects"]) == 1 and paged["next_cursor"] == "1" and paged["objects_total"] == 2
        assert "error" in q.kb_place("zone:nowhere/x", db_path=db)

        # kb_search: compounds by prefix, a chapter filter, abstaining, trial episodes hidden unless named
        hit = q.kb_search("Wacholder Keller", db_path=db)
        assert hit["results"][0]["id"] == "c:orlan.hides.schnaps", hit
        assert hit["results"][0]["provenance"][0] == {"kind": "line", "key": "DIA_ORLAN_X_05_01",
                                                      "speaker": "npc:BAU_970_ORLAN"}, "keys, no text by default"
        assert "text" in q.kb_search("Wacholder Keller", with_text=True, db_path=db)["results"][0]["provenance"][0]
        assert q.kb_search("Gäste Kutten", db_path=db)["results"][0]["id"] == "c:orlan.fears.kutten"
        assert q.kb_search("Gäste Kutten", chapter=1, db_path=db)["results"] == [], "valid only from chapter 3"
        none = q.kb_search("Schmied Schwerter Amboss Keller", db_path=db)
        assert none["results"] == [] and none["abstained"], none
        hidden = q.kb_search("Bauer kennt Wirt", db_path=db)
        assert "c:bauer.knows.orlan" not in [r["id"] for r in hidden["results"]], hidden
        assert "tavernenalltag" in hidden["in_trial_episodes"], hidden
        shown = q.kb_search("Bauer kennt Wirt", episodes=["tavernenalltag"], db_path=db)
        assert shown["results"][0]["assertion"] == "invention" and shown["results"][0]["episode"] == "tavernenalltag"
        assert q.kb_search("Wacholder Keller", assertion="invention", db_path=db)["results"] == []
        assert q.kb_search("Wacholder Keller", assertion="fact", db_path=db)["results"]

        # names: one match, or ambiguous with the candidates the curated layer knows first
        assert q.kb_search("Orlan", kinds=["npc"], db_path=db)["entities"][0]["id"] == "npc:BAU_970_ORLAN"
        lares = q.kb_search("Lares", kinds=["npc"], db_path=db)
        assert "ambiguous" not in lares and lares["entities"][0]["id"] == "npc:VLK_449_LARES", lares
        assert lares["entities"][0]["variants"] == ["npc:VLK_449_LARES_DI"]
        assert lares["entities"][0]["curated_claims"] == 2, "both variants count for the person"
        assert q.person_of("npc:VLK_449_LARES_DI") == "npc:VLK_449_LARES"
        assert q.person_of("npc:STONEGUARDIAN_DEAD1") == "npc:STONEGUARDIAN_DEAD1", "creature bodies stay apart"
        farmers = q.kb_search("Bauer", kinds=["npc"], db_path=db)
        assert farmers["ambiguous"] and [c["id"] for c in farmers["candidates"]] == ["npc:BAU_971_BAUER",
                                                                                      "npc:BAU_972_BAUER"]

        # a word found only in a sheet role counts half; at equal coverage a fact comes before a hypothesis
        role = q.kb_search("Tresen Keller", db_path=db)["results"]
        assert role and role[0]["id"] == "c:orlan.hides.schnaps" and role[0]["coverage"] == 0.75, role
        split = q.kb_search("Tresenkeller", db_path=db)["results"]  # "Tresen" in the role, "Keller" in the text
        assert split and split[0]["id"] == "c:orlan.hides.schnaps" and split[0]["coverage"] == 0.5, split
        ties = q.kb_search("Orlan", episodes=["tavernenalltag"], db_path=db)["results"]
        assert [r["assertion"] for r in ties] == sorted((r["assertion"] for r in ties),
                                                        key=lambda a: q.ASSERTION_ORDER[a]), ties

        # kb_entity: grouped, facts first, secrets and who knows them, others' views, what it says
        orlan = q.kb_entity("Orlan", db_path=db)
        assert orlan["id"] == "npc:BAU_970_ORLAN" and orlan["routines"]["start"] == "START", orlan
        assert [c["id"] for c in orlan["secrets"]] == ["c:orlan.hides.schnaps"]
        assert sorted(orlan["facts_and_traits"]) == ["is"], orlan["facts_and_traits"]
        assert [w["id"] for w in orlan["who_knows_its_secrets"]] == ["c:lares.knows_about.orlans_ring"]
        assert [c["id"] for c in orlan["what_others_hold"]] == ["c:bauer.fears.orlan"], "the trial claim is hidden"
        assert orlan["what_others_hold"][0]["name"] == "Bauer" and orlan["in_trial_episodes"]
        assert [c["id"] for c in orlan["what_it_says_or_believes"]] == ["c:lares_di.is.captain"], "Orlan's report"
        assert "lines" not in orlan["secrets"][0] and orlan["secrets"][0]["keys"] == ["DIA_ORLAN_X_05_01"]
        assert "lines" in q.kb_entity("Orlan", with_text=True, db_path=db)["secrets"][0]
        named = q.kb_entity("Orlan", episodes=["tavernenalltag"], db_path=db)
        assert [c["id"] for c in named["what_others_hold"]] == ["c:bauer.fears.orlan", "c:bauer.knows.orlan"], \
            "a hypothesis before an invention"
        early = q.kb_entity("Orlan", chapter=1, db_path=db)
        assert "c:orlan.fears.kutten" not in json.dumps(early) and "c:orlan.fears.kutten" in json.dumps(orlan)
        lares = q.kb_entity("npc:VLK_449_LARES_DI", db_path=db)
        assert lares["id"] == "npc:VLK_449_LARES" and lares["variants"] == ["npc:VLK_449_LARES_DI"]
        assert [c["id"] for c in lares["facts_and_traits"]["is"]] == ["c:lares_di.is.captain"], "variant claims count"
        assert [c["id"] for c in lares["what_it_says_or_believes"]] == []
        assert q.kb_entity("Bauer", db_path=db)["ambiguous"]
        assert "error" in q.kb_entity("Niemand", db_path=db) and "error" in q.kb_entity("npc:NOBODY", db_path=db)
        holder = q.kb_entity("npc:BAU_970_ORLAN", db_path=db)
        assert holder["what_it_says_or_believes"][0]["subject"] == "npc:VLK_449_LARES_DI", "an id resolves the same"
        assert holder["what_it_says_or_believes"][0]["object"] == {"value": "x"}, "a literal object, not its JSON text"
        assert orlan["secrets"][0]["valid"]["world"] == NW, "the world restriction is kept"
        assert orlan["in_trial_episodes"] == {"tavernenalltag": "1 claims; pass episodes=[\"tavernenalltag\"] to see them"}

        # kb_gaps: people without claims, weak claims, nearby waypoints in no zone
        gaps = q.kb_gaps("place:taverne_kreuzung", db_path=db)
        assert gaps["people_without_claims"] == [], gaps  # Orlan and the farmer both have curated claims
        assert [w["id"] for w in gaps["weak_claims"]] == ["c:bauer.fears.orlan"], gaps
        assert gaps["weak_claims_in_trial_episodes"] == {"tavernenalltag": 1}, gaps
        named = q.kb_gaps("place:taverne_kreuzung", episodes=["tavernenalltag"], db_path=db)
        assert [w["id"] for w in named["weak_claims"]] == ["c:bauer.fears.orlan", "c:bauer.knows.orlan"]
        assert gaps["waypoints_in_no_zone"] == ["NW_NEAR_TAVERN"]
        assert "NW_TAVERNE_CROSS" in gaps["zone_waypoints_missing"]

        # a claim flagged for review comes back marked, never as a fact
        write(claims, mech, lines=dict(LINES, DIA_ORLAN_X_05_01="Im Keller steht nur noch Wasser."))
        kb_build.build(db, mech, claims, history=HISTORY, log=lambda *a: None)
        flagged = q.kb_search("Wacholder Keller", db_path=db)["results"][0]
        assert flagged["assertion"] == "needs_review" and flagged["claimed_assertion"] == "fact", flagged
        assert q.kb_search("Wacholder Keller", assertion="fact", db_path=db)["results"] == [], "filter what is shown"
        assert q.kb_search("Wacholder Keller", assertion="needs_review", db_path=db)["results"][0]["id"] == \
            "c:orlan.hides.schnaps"

        # a stale index answers with an error, not with old data
        write(claims, mech, claims=CLAIMS[:2])
        stale = q.kb_search("Wacholder Keller", db_path=db)
        assert "stale" in stale["error"], stale
        assert "stale" in q.kb_place("zone:taverne_kreuzung/innen", db_path=db)["error"]

        # the scorer fails gates on tool errors and never counts a stale answer as a pass
        import kb_eval
        questions = [{"id": "l", "kind": "lookup", "tool": "kb_search", "args": {"query": "Wacholder Keller"},
                      "gold": {"entities": ["BAU_970_ORLAN"], "keys": ["DIA_ORLAN_X_05_01"]}},
                     {"id": "s", "kind": "structured", "tool": "kb_place",
                      "args": {"place": "zone:taverne_kreuzung/innen"}, "gold": {"scheduled": []}},
                     {"id": "n", "kind": "negative", "tool": "kb_search", "args": {"query": "Amboss"},
                      "gold": {"abstain": True}}]
        gates, recall, _ = kb_eval.run(questions, out=lambda *a: None, db_path=db)
        assert not any(gates.values()) or gates == {"structured": False, "lookup": False, "negative": False,
                                                   "assertion": True}, gates
        assert recall == 0.0
    finally:
        kb_build.staleness = real_staleness

print("ok")
