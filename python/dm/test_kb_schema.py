"""Claim checker tests (kb_schema.py). Run: python3 python/dm/test_kb_schema.py"""

import copy
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import kb_schema as kb  # noqa: E402

CORPUS = kb.Corpus(
    npcs={"BAU_970_ORLAN", "BAU_973_RUKHAR", "BAU_942_RANDOLPH", "VLK_4303_ADDON_EROL", "PC_HERO"},
    lines={"DIA_X_15_00": "Gib mir den Schlüssel.", "DIA_X_05_01": "Den Schlüssel zur alten Höhle gebe ich nur einem Magier des Wassers heraus.",
           "DIA_Y_06_02": "Der kippt mir doch was ins Bier, das weiß ich genau."},
    infos={"DIA_X", "DIA_Y"}, info_npcs={"DIA_X": "BAU_970_ORLAN", "DIA_Y": "BAU_942_RANDOLPH"},
    functions={"B_SOMETHING"}, items={"ITKE_ORLAN_TELEPORTSTATION"}, quests={"MIS_RUKHAR_WETTKAMPF"},
    waypoints={"NEWWORLD.ZEN": {"NW_TAVERNE_IN_04": (0, 0, 0)}},
    objects=[{"world": "NEWWORLD.ZEN", "kind": "container", "name": "CHEST_RUKHAR", "x": 100, "y": 0, "z": 0},
             {"world": "NEWWORLD.ZEN", "kind": "door", "x": 500, "y": 0, "z": 0},
             {"world": "NEWWORLD.ZEN", "kind": "door", "x": 520, "y": 0, "z": 0}],
    places={"taverne_kreuzung": {"innen", "vor dem Haus"}})

FACT = {"id": "c:orlan.guards.teleport_key", "subject": "npc:BAU_970_ORLAN", "predicate": "guards",
        "object": "item:ITKE_ORLAN_TELEPORTSTATION", "text": "Orlan verwahrt den Schlüssel zur Höhle des Teleportsteins.",
        "assertion": "fact", "holder": None,
        "provenance": [{"kind": "line", "key": "DIA_X_05_01", "speaker": "npc:BAU_970_ORLAN"}],
        "valid": {"world": "NEWWORLD.ZEN", "chapters": [1, 6], "hours": None, "conditions": None},
        "status": "active", "origin": "test"}


def claim(**changes):
    out = copy.deepcopy(FACT)
    out.update(changes)
    return out


def errors(*claims, curated=True):
    return kb.check(list(claims), CORPUS, curated=curated)[0]


def fails(fragment, *claims, curated=True):
    found = errors(*claims, curated=curated)
    assert any(fragment in e for e in found), (fragment, found)


assert errors(FACT) == [], errors(FACT)

# a fact needs line, info, script or placement provenance; an interpretation never makes one
fails("a fact needs", claim(provenance=[{"kind": "interpretation", "basis": ["DIA_X_05_01"]}]))
fails("a fact needs", claim(provenance=[{"kind": "outside", "basis": []}]))
assert errors(claim(provenance=[{"kind": "info", "id": "DIA_X"}])) == []

# reports and beliefs name their holder; a report's holder says the line
REPORT = claim(id="c:randolph.suspects.rukhar", subject="npc:BAU_942_RANDOLPH", predicate="suspects",
               object="npc:BAU_973_RUKHAR", text="Randolph glaubt, Rukhar mische ihm etwas ins Bier.",
               assertion="reported", holder="npc:BAU_942_RANDOLPH",
               provenance=[{"kind": "line", "key": "DIA_Y_06_02", "speaker": "npc:BAU_942_RANDOLPH"}])
assert errors(REPORT) == [], errors(REPORT)
fails("names its holder", claim(**dict(REPORT, holder=None)))
fails("holder is the one who says", claim(**dict(REPORT, holder="npc:BAU_970_ORLAN")))
fails("needs the line", claim(**dict(REPORT, provenance=[{"kind": "info", "id": "DIA_X"}])))
fails("names its holder", claim(**dict(REPORT, assertion="belief", holder=None)))
# every line names its speaker, and the key says who that is: the info's NPC, or the hero for voice 15
fails("names its speaker", claim(**dict(REPORT, provenance=[{"kind": "line", "key": "DIA_Y_06_02"}])))
fails("is spoken by npc:BAU_942_RANDOLPH", claim(**dict(REPORT, holder="npc:BAU_970_ORLAN", provenance=[
    {"kind": "line", "key": "DIA_Y_06_02", "speaker": "npc:BAU_970_ORLAN"}])))
fails("is spoken by npc:PC_HERO", claim(provenance=[{"kind": "line", "key": "DIA_X_15_00", "speaker": "npc:BAU_970_ORLAN"}]))
assert errors(claim(provenance=[{"kind": "line", "key": "DIA_X_15_00", "speaker": "npc:PC_HERO"}])) == []
# without the corpus, required fields are still required; only existence goes unchecked
for empty in ({"kind": "info"}, {"kind": "script"}, {"kind": "line", "speaker": "npc:BAU_970_ORLAN"}):
    errs = kb.check([claim(provenance=[empty])])[0]
    assert any("needs" in e for e in errs), (empty, errs)
fails("has no holder", claim(holder="npc:BAU_970_ORLAN"))

# hypotheses rest on facts, reports or keys, never on hypotheses or inventions
INVENTION = claim(id="c:erol.knows.orlan", subject="npc:VLK_4303_ADDON_EROL", predicate="knows",
                  object="npc:BAU_970_ORLAN", text="Erol kennt den Wirt persönlich.", assertion="invention",
                  provenance=[], episode="tavernenalltag")
HYPOTHESIS = claim(id="c:orlan.serves.water_mages", predicate="serves", object="faction:GIL_KDW",
                   text="Orlan dient den Wassermagiern.", assertion="hypothesis",
                   provenance=[{"kind": "interpretation", "basis": ["c:orlan.guards.teleport_key"]}])
assert errors(FACT, INVENTION, HYPOTHESIS) == [], errors(FACT, INVENTION, HYPOTHESIS)
leaning = claim(**dict(HYPOTHESIS, provenance=[{"kind": "interpretation", "basis": ["c:erol.knows.orlan"]}]))
fails("may not rest on them", INVENTION, leaning)
fails("not a known claim", claim(**dict(HYPOTHESIS, provenance=[{"kind": "interpretation", "basis": ["c:nowhere"]}])))
fails("must list its basis", claim(**dict(HYPOTHESIS, provenance=[{"kind": "interpretation", "basis": []}])))
fails("says what it is read from", claim(**dict(HYPOTHESIS, provenance=[{"kind": "line", "key": "DIA_X_05_01"}])))
assert errors(claim(**dict(HYPOTHESIS, provenance=[{"kind": "outside", "basis": []}]))) == []
fails("has no basis in the corpus", claim(**dict(HYPOTHESIS, provenance=[{"kind": "outside", "basis": ["DIA_X_05_01"]}])))
assert any("an invention cites game keys" in w for w in
           kb.check([claim(**dict(INVENTION, provenance=[{"kind": "line", "key": "DIA_X_05_01"}]))], CORPUS)[1])

# inventions are tried out in episodes before they become lore (plan A9)
EPISODES = {"trial_one": {"status": "trial"}, "gone": {"status": "dropped"}}
assert kb.check([claim(**dict(INVENTION, episode="trial_one"))], CORPUS, episodes=EPISODES)[0] == []
loose = {k: v for k, v in INVENTION.items() if k != "episode"}
fails("belongs to an episode", claim(**loose))
fails("is not in kb_episodes.json", claim(**dict(INVENTION, episode="nowhere")))
dropped = kb.check([claim(**dict(INVENTION, episode="gone"))], CORPUS, episodes=EPISODES)[0]
assert any("was dropped" in e for e in dropped), dropped
assert kb.check([claim(**dict(INVENTION, episode="gone", status="retracted"))], CORPUS, episodes=EPISODES)[0] == []
assert any("status must be" in e for e in kb.check([], CORPUS, episodes={"x": {"status": "maybe"}})[0])

# placed objects by reference with position, exactly one match; never by dump line
CHEST = {"world": "NEWWORLD.ZEN", "kind": "container", "name": "CHEST_RUKHAR", "pos": [110, 0, 0]}
OWNS = claim(id="c:rukhar.owns.chest", subject="npc:BAU_973_RUKHAR", predicate="owns", object=CHEST,
             text="Die Truhe neben Rukhars Platz gehört ihm.")
assert errors(OWNS) == [], errors(OWNS)
fails("by dump line", claim(**dict(OWNS, object="container:NEWWORLD.ZEN/1879")))
fails("matches 0 objects", claim(**dict(OWNS, object=dict(CHEST, pos=[400, 0, 0]))))
fails("matches 2 objects", claim(**dict(OWNS, object={"world": "NEWWORLD.ZEN", "kind": "door", "pos": [510, 0, 0]})))
fails("needs the world", claim(**dict(OWNS, object=dict(CHEST, world="NEWWORLD"))))

# vocabulary, types and ids
fails("not in kb_vocabulary.json", claim(predicate="adores"))
fails("subject of 'guards' must be", claim(subject="topic:wettsaufen"))
fails("only made by the build", claim(predicate="scheduled_at", object="wp:NEWWORLD.ZEN/NW_TAVERNE_IN_04"))
assert errors(claim(predicate="scheduled_at", object="wp:NEWWORLD.ZEN/NW_TAVERNE_IN_04"), curated=False) == []
fails("waypoint", claim(predicate="scheduled_at", object="wp:NEWWORLD/NW_TAVERNE_IN_04"), curated=False)
fails("group 'bauernbund'", claim(predicate="serves", object="group:bauernbund"))
assert errors(claim(predicate="serves", object="group:ring_des_wassers")) == []
fails("zone", claim(predicate="located_in", subject=CHEST, object="zone:taverne_kreuzung/keller"))
assert errors(claim(predicate="located_in", subject=CHEST, object="zone:taverne_kreuzung/innen")) == []
fails("NPC 'BAU_999_NOBODY'", claim(subject="npc:BAU_999_NOBODY"))
fails("line key 'DIA_GONE_05_01'", claim(provenance=[{"kind": "line", "key": "DIA_GONE_05_01"}]))
fails("id used twice", FACT, claim())
fails("id must look like", claim(id="Orlan key"))
fails("missing", {k: v for k, v in FACT.items() if k != "valid"})
fails("quest variable", claim(predicate="knows_about", object="quest:MIS_NOTHING"))

# time, guards and text
fails("raw script guards", claim(valid={"world": "NEWWORLD.ZEN", "conditions": {"raw": ["(KAPITEL >= 3)"]}}))
assert errors(claim(valid={"world": "NEWWORLD.ZEN", "conditions": {"guard_refs": ["KAPITEL"], "checks": []}})) == []
fails("valid.chapters", claim(valid={"chapters": [3, 2]}))
fails("valid.hours", claim(valid={"hours": [[1320, 1440]]}))
assert errors(claim(valid={"hours": [[1320, 480]]})) == []  # across midnight
fails("one sentence", claim(text="Orlan hat den Schlüssel. Er gibt ihn nicht her."))
fails("6 words in a row", claim(text="Er sagt, den Schlüssel zur alten Höhle gebe ich nur her."))
fails("status", claim(status="maybe"))

# what play settles (plan A8): a report of what was said, and an established decision, both binding in a timeline
PLAY = {"kind": "play", "story": "story_9", "node": "orlan_myxir", "save": "slot3", "game_time": "day 4 21:10"}
SAID = claim(id="c:orlan.knows.myxir.said", predicate="knows", object="npc:BAU_973_RUKHAR", negated=True, binding=True,
             text="Orlan sagt, er habe von ihm nur gehört.", assertion="reported", holder="npc:BAU_970_ORLAN",
             provenance=[dict(PLAY, speaker="npc:BAU_970_ORLAN"), {"kind": "line", "key": "DIA_X_05_01",
                                                                   "speaker": "npc:BAU_970_ORLAN"}])
SETTLED = claim(id="c:orlan.knows.myxir", predicate="knows", object="npc:BAU_973_RUKHAR", negated=True, binding=True,
                text="Orlan ist ihm nie begegnet.", assertion="established", provenance=[PLAY])
assert errors(SAID, SETTLED) == [], errors(SAID, SETTLED)
fails("which play settled it", claim(**dict(SETTLED, provenance=[{"kind": "interpretation", "basis": ["DIA_X_05_01"]}])))
fails("a play entry names its save", claim(**dict(SETTLED, provenance=[{"kind": "play", "story": "s", "node": "n"}])))
fails("never facts", claim(provenance=[FACT["provenance"][0], PLAY]))
fails("negated is true or false", claim(negated="yes"))
fails("only claims settled in play are binding", claim(binding=True))
fails("a fact needs", claim(provenance=[PLAY]))  # play is never game evidence

# without the corpus, existence is not checked and a warning says so
errs, warns = kb.check([claim(subject="npc:BAU_999_NOBODY")])
assert errs == [] and any("no corpus" in w for w in warns), (errs, warns)

# the real corpus loads, and a claim against it checks
real = kb.load_corpus()
if real is not None:
    live = claim(object="topic:teleportsteine", provenance=[
        {"kind": "line", "key": "DIA_ADDON_ORLAN_TELEPORTSTEIN_05_02", "speaker": "npc:BAU_970_ORLAN"}])
    found = kb.check([live], real)[0]
    assert found == [], found
    assert kb.check(kb.load_claims(), real)[0] == []  # the committed claim files are clean
print("ok")
