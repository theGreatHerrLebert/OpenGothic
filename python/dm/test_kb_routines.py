"""Routine fixtures for the knowledge base (docs/plan-knowledge-base.md, A1/A2/A5). Run: python3 python/dm/test_kb_routines.py

Two parts. First the fixtures themselves are checked against the game's dumps in dm_runtime/mechanics, when they are
there: every dialogue, choice and function they name exists, every routine they name exists for that NPC, and the
schedules they spell out match the routine bodies. That keeps the hand-worked gold answers honest. Then, once
routines.py exists, its output must match every case; until then that part is skipped and says so.
"""

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import voices  # noqa: E402

FIXTURES = json.loads((HERE / "kb_fixtures" / "routines.json").read_text(encoding="utf-8"))
MECHANICS = voices.RUNTIME_DIR / "mechanics"
TA = re.compile(r'^(TA_[A-Z0-9_]+)\((\d+), (\d+), (\d+), (\d+), "([^"]+)"\)$')
GROUPS = {"holds", "default", "possible", "unknown", "not_applicable"}

# a function reached twice through different guards must give two events (A1: no shared "seen" set)
SYNTHETIC_CALLS = {
    "B_ENTER_X_KAPITEL_2": [{"do": "B_HELPER()", "if": ["(A == 1)"]}, {"do": "B_HELPER()", "if": ["(B == 1)"]}],
    "B_HELPER": [{"do": 'B_STARTOTHERROUTINE(SOMEONE, "Elsewhere")'}],
}

for case in FIXTURES["cases"]:
    assert case["npc"] and case["world"].endswith(".ZEN"), case["id"]
    for query in case.get("queries", []):
        assert query["group"] in GROUPS, (case["id"], query)
        assert 0 <= query["minute"] < 1440 and 1 <= query["chapter"] <= 6, (case["id"], query)


def choices_of(node):
    """Every choice of a dialogue, nested ones included: a choice can add further choices."""
    found = set()
    for name, choice in (node.get("choices") or {}).items():
        found |= {name} | choices_of(choice)
    return found


def corpus_checks():
    functions = json.loads((MECHANICS / "functions.json").read_text(encoding="utf-8"))
    dialogues = {d["id"]: d for d in json.loads((MECHANICS / "dialogues.json").read_text(encoding="utf-8"))}
    npcs = json.loads((MECHANICS / "npcs.json").read_text(encoding="utf-8"))
    waypoints = set()
    with open(MECHANICS / "world.jsonl", encoding="utf-8") as lines:
        for line in lines:
            entry = json.loads(line)
            if entry["kind"] == "waypoint":
                waypoints.add((entry["world"].upper(), entry["name"].upper()))
    npc_ids = {}
    for name, body in functions.items():
        if name.startswith("RTN_"):
            npc_ids.setdefault(name.rsplit("_", 1)[1], set()).add(name)

    for case in FIXTURES["cases"]:
        assert case["npc"] in npcs, case["id"]
        number = case["npc"].split("_")[1]
        own = npc_ids.get(number, set())
        for routine, entries in case.get("routines", {}).items():
            body = functions.get(f"RTN_{routine}_{number}")
            assert body, (case["id"], routine)
            parsed = [TA.match(r["do"]).groups() for r in body if TA.match(r.get("do", ""))]
            got = [[a, int(h1) * 60 + int(m1), int(h2) * 60 + int(m2), wp.upper()] for a, h1, m1, h2, m2, wp in parsed]
            assert got == entries, (case["id"], routine, got)
        for event in case.get("events", []):
            if "routine" in event:
                assert f"RTN_{event['routine']}_{number}" in own, (case["id"], event["routine"])
            source = event["source"]
            if source["kind"] in ("dialogue", "choice"):
                info = dialogues.get(source["id"])
                assert info, (case["id"], source)
                if source["kind"] == "choice":
                    assert source["choice"] in choices_of(info.get("information") or {}), (case["id"], source)
            else:
                assert source["id"] in functions, (case["id"], source)
            for step in event.get("path", [])[1:]:
                assert step in functions, (case["id"], step)
        for unused in case.get("never_used", []):
            assert f"RTN_{unused}_{number}" in own, (case["id"], unused)
        for query in case.get("queries", []):
            for wp in [query.get("wp")] + list(query.get("possible", {}).values()):
                if wp:
                    assert (case["world"], wp) in waypoints, (case["id"], wp)
        for insertion in case.get("insertions", []):
            assert (case["world"], insertion["wp"]) in waypoints, (case["id"], insertion)


def extractor_checks(routines):
    events = routines.events_from(SYNTHETIC_CALLS, entry="B_ENTER_X_KAPITEL_2", chapter=2)
    assert len([e for e in events if e["routine"] == "ELSEWHERE"]) == 2, events

    # an if/else around the same switch is no condition, but only for neighbours: "A if C; B; A if !C" keeps order
    def switch(routine, guards):
        return {"op": "routine", "npc": "N", "routine": routine, "source": {"kind": "chapter", "id": "S"}, "path": ["S"],
                "chapter": 1, "world": "W", "guards": guards, "guarded": bool(guards)}
    pair = routines.collapse_guard_pairs([switch("A", ["(C)"]), switch("A", ["!(C)"])])
    assert [(e["routine"], e["guarded"]) for e in pair] == [("A", False)], pair
    apart = routines.collapse_guard_pairs([switch("A", ["(C)"]), switch("B", []), switch("A", ["!(C)"])])
    assert [(e["routine"], e["guarded"]) for e in apart] == [("A", True), ("B", False), ("A", True)], apart

    data = routines.extract_from_dumps(MECHANICS)
    for case in FIXTURES["cases"]:
        got = data[case["npc"]]
        want = [e for e in case.get("events", [])]
        have = got["events"]

        def key(e):
            return (e.get("routine"), e.get("op", "routine"), e["source"]["id"], e["source"].get("choice"),
                    e.get("guarded"))
        missing = [key(e) for e in want if key(e) not in {key(h) for h in have}]
        assert not missing, (case["id"], missing)
        if case.get("complete"):
            extra = [key(h) for h in have if key(h) not in {key(e) for e in want}]
            assert not extra, (case["id"], extra)
        if "insertions" in case:
            assert [(i["wp"], i["chapter"]) for i in got["insertions"] if i["world"] == case["world"]] == \
                [(i["wp"], i["chapter"]) for i in case["insertions"]], case["id"]
        for query in case.get("queries", []):
            answer = routines.query(data, case["npc"], query.get("world", case["world"]), query["chapter"],
                                    query["minute"])
            assert answer["group"] == query["group"], (case["id"], query, answer)
            for field in ("routine", "wp"):
                if field in query:
                    assert answer[field] == query[field], (case["id"], query, answer)
            if "unless" in query:
                ids = {u["source"].get("choice") or u["source"]["id"] for u in answer["unless"]}
                expected = set(query["unless"])
                assert expected <= ids and (not case.get("complete") or ids == expected), (case["id"], ids)
            if "bodies" in query:
                assert [b["wp"] for b in answer["bodies"]] == query["bodies"], (case["id"], answer["bodies"])
            if "no_unless_from" in query:
                dialogues = json.loads((MECHANICS / "dialogues.json").read_text(encoding="utf-8"))
                owners = {d["id"]: d.get("npc") for d in dialogues}
                assert not [u for u in answer["unless"] if owners.get(u["source"]["id"]) in query["no_unless_from"]], case["id"]
            if "possible" in query:
                assert answer["possible"] == query["possible"], (case["id"], answer["possible"])


if (MECHANICS / "functions.json").exists():
    corpus_checks()
else:
    print("dm_runtime/mechanics missing: fixtures not checked against the game")

try:
    import routines as extractor  # noqa: E402
except ImportError:
    print("routines.py not built yet: extractor checks skipped")
else:
    extractor_checks(extractor)
print("ok")
