"""The knowledge base eval set stays consistent with the game. Run: python3 python/dm/test_kb_eval.py

Checks kb_eval.json, not the knowledge base: every NPC, guild, key, routine, zone, waypoint and object position it names
exists in the dumps, gold sets do not contradict themselves, and no question copies six or more words of a spoken line.
Scoring the knowledge base against it is kb_eval.py's job, once the index exists.
"""

import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import voices  # noqa: E402

EVAL = json.loads((HERE / "kb_eval.json").read_text(encoding="utf-8"))
PLACE = json.loads((HERE / "places" / f"{EVAL['place']}.json").read_text(encoding="utf-8"))
MECHANICS = voices.RUNTIME_DIR / "mechanics"
KINDS = {"structured", "boundary", "lookup", "assertion", "negative", "deferred"}

ids = [q["id"] for q in EVAL["questions"]]
assert len(ids) == len(set(ids)), "question ids repeat"
for q in EVAL["questions"]:
    assert q["kind"] in KINDS and q["question"], q["id"]
    if q["kind"] != "deferred":
        assert q["tool"] in ("kb_place", "kb_search") and "gold" in q, q["id"]
    place = q.get("args", {}).get("place", "")
    if place.startswith("zone:"):
        assert place.split("/", 1)[1] in PLACE["waypoints"], (q["id"], place)
    gold = q.get("gold", {})
    scheduled, unknown = set(gold.get("scheduled", [])), set(gold.get("unknown", []))
    absent = {a for a in gold.get("absent", []) if isinstance(a, str)}
    absent_pairs = {tuple(a) for a in gold.get("absent", []) if isinstance(a, list)}
    assert not (scheduled & absent) and not (unknown & absent) and not (scheduled & unknown), q["id"]
    assert not ({tuple(p) for p in gold.get("possible", [])} & absent_pairs), q["id"]


def npc_number(instance):
    match = re.match(r"^[A-Z]+_(\d+)_", instance)
    return match and match[1]


def words(text):
    return re.findall(r"\w+", text.lower())


if (MECHANICS / "lines.json").exists():
    npcs = json.loads((MECHANICS / "npcs.json").read_text(encoding="utf-8"))
    lines = json.loads((MECHANICS / "lines.json").read_text(encoding="utf-8"))
    functions = json.loads((MECHANICS / "functions.json").read_text(encoding="utf-8"))
    waypoints, objects = {}, []
    with open(MECHANICS / "world.jsonl", encoding="utf-8") as dump:
        for row in map(json.loads, dump):
            if row["world"] != EVAL["world"]:
                continue
            if row["kind"] == "waypoint":
                waypoints[row["name"].upper()] = (row["x"], row["y"], row["z"])
            elif row["kind"] in ("container", "door"):
                objects.append(row)

    def entity_exists(name):
        return name in npcs or name.startswith("GIL_")

    shingles = set()
    for text in lines.values():
        tokens = words(text)
        shingles |= {" ".join(tokens[i:i + 6]) for i in range(len(tokens) - 5)}

    for q in EVAL["questions"]:
        tokens = words(q["question"])
        copied = [" ".join(tokens[i:i + 6]) for i in range(len(tokens) - 5) if " ".join(tokens[i:i + 6]) in shingles]
        assert not copied, (q["id"], "quotes a spoken line")
        gold = q.get("gold", {})
        people = gold.get("scheduled", []) + gold.get("unknown", []) + gold.get("scheduled_includes", []) + \
            gold.get("entities", []) + gold.get("ambiguous", []) + \
            [a for a in gold.get("absent", []) if isinstance(a, str)]
        for name in people + [n for n in (gold.get("holder"), gold.get("no_scheduled_at")) if n]:
            assert entity_exists(name), (q["id"], name)
        for npc, routine in gold.get("possible", []) + [a for a in gold.get("absent", []) if isinstance(a, list)]:
            assert entity_exists(npc) and f"RTN_{routine}_{npc_number(npc)}" in functions, (q["id"], npc, routine)
        for key in gold.get("keys", []):
            assert key in lines, (q["id"], key)
        if "relation" in gold:
            subject, _, target = gold["relation"]
            assert entity_exists(subject) and entity_exists(target), (q["id"], gold["relation"])
        place = q.get("args", {}).get("place", "")
        if place.startswith("wp:"):
            assert place.split("/", 1)[1] in waypoints, (q["id"], place)
        for kind, pos in gold.get("objects", []):
            assert any(o["kind"] == kind and math.dist((o["x"], o["y"], o["z"]), pos) < 50 for o in objects), (q["id"], pos)
        if "objects" in gold:  # the gold set is exactly what lies within the radius
            centre = waypoints[place.split("/", 1)[1]]
            inside = [o for o in objects if math.dist((o["x"], o["y"], o["z"]), centre) <= q["args"]["radius"]]
            assert len(inside) == len(gold["objects"]), (q["id"], len(inside))
    for zone in PLACE["waypoints"].values():
        for wp in zone:
            assert wp in waypoints, wp
else:
    print("dm_runtime/mechanics missing: eval not checked against the game")
print("ok")
