"""Build the knowledge base index (docs/plan-knowledge-base.md §4, §6, A3, A7).

Full rebuild every time into python/dm_runtime/kb/kb.sqlite (gitignored: it holds the game's line text), written to a
temporary file and swapped in atomically. Three inputs:

- the derived layer, computed from the dumps: guild membership, routines as `scheduled_at`, what containers hold at
  the start, which NPCs a quest involves; never hand-edited;
- the curated claims in python/dm/kb_claims, which must pass kb_schema.check before anything is built;
- the routine history from routines.py, stored per NPC so queries need not re-extract it.

A curated claim whose cited line is gone or changed since the last build, or whose placed object no longer resolves,
is marked needs_review, never deleted.

    python3 python/dm/kb_build.py          # build
    python3 python/dm/kb_build.py --check  # say whether the index is current
    python3 python/dm/kb_build.py --accept c:orlan.fears.gil_dmt  # a curator has read the changed line: clear the flag

Line drift is judged against accepted_lines.json beside the index (claim → line key → hash of the line as last
accepted), not against the previous build, so a flag stays until a curator accepts the changed line.
"""

import hashlib
import json
import math
import os
import pathlib
import re
import sqlite3
import sys
import tempfile
import time

import kb_schema
import routines
import voices

HERE = pathlib.Path(__file__).resolve().parent
KB_DIR = voices.RUNTIME_DIR / "kb"
DB_PATH = KB_DIR / "kb.sqlite"
MECHANICS = kb_schema.MECHANICS
CORPUS_FILES = ("functions.json", "dialogues.json", "lines.json", "npcs.json", "items.json", "quests.json", "world.jsonl")
EXTRACTOR_FILES = ("routines.py", "kb_build.py", "depmap.py", "map_data.py", "quest_mine.py")
SCHEMA_FILES = ("kb_schema.py", "kb_vocabulary.json", "kb_episodes.json")
SHEETS = ("places", "characters")
DRIFT = re.compile(r"does not exist|reference matches \d+ objects|is spoken by")  # the corpus moved, not the author
DISPLAY_NAMES = {"PC_HERO": "der Held"}  # the game names the hero "Ich"; authors write about "der Held"
PLACE_RADIUS = 1500  # cm around each waypoint of a hand-mapped place (A7)
SCHEMA = """
CREATE TABLE manifest (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE entities (id TEXT PRIMARY KEY, type TEXT, name TEXT, about TEXT, guild TEXT);
CREATE TABLE aliases (alias TEXT, entity TEXT);
CREATE TABLE claims (id TEXT PRIMARY KEY, layer TEXT, subject TEXT, predicate TEXT, object TEXT, text TEXT,
                     assertion TEXT, holder TEXT, status TEXT, review TEXT, episode TEXT, episode_status TEXT,
                     negated INTEGER, binding INTEGER, world TEXT, chapter_from INTEGER, chapter_to INTEGER,
                     minute_from INTEGER, minute_to INTEGER, valid TEXT, origin TEXT, json TEXT);
CREATE TABLE provenance (claim TEXT, kind TEXT, key TEXT, speaker TEXT, info TEXT, function TEXT, basis TEXT,
                         object INTEGER, json TEXT);
CREATE TABLE conditions (claim TEXT, guard_ref TEXT);
CREATE TABLE cited_lines (claim TEXT, key TEXT, hash TEXT);
CREATE TABLE objects (id INTEGER PRIMARY KEY, world TEXT, kind TEXT, name TEXT, instance TEXT, x REAL, y REAL, z REAL,
                      locked INTEGER, key TEXT, contents TEXT);
CREATE TABLE waypoints (world TEXT, name TEXT, x REAL, y REAL, z REAL, PRIMARY KEY (world, name));
CREATE TABLE zones (place TEXT, zone TEXT, world TEXT, wp TEXT);
CREATE TABLE place_objects (place TEXT, object INTEGER, distance REAL);
CREATE TABLE routine_history (npc TEXT PRIMARY KEY, json TEXT);
CREATE TABLE lines (key TEXT PRIMARY KEY, speaker TEXT, text TEXT);
CREATE INDEX claims_subject ON claims (subject);
CREATE INDEX claims_object ON claims (object);
CREATE INDEX provenance_claim ON provenance (claim);
CREATE INDEX provenance_key ON provenance (key);
CREATE INDEX aliases_alias ON aliases (alias);
CREATE INDEX objects_world ON objects (world, kind);
CREATE VIRTUAL TABLE claims_fts USING fts5 (id UNINDEXED, text, names, roles, evidence, tokenize = 'unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE entities_fts USING fts5 (id UNINDEXED, names, tokenize = 'unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE lines_fts USING fts5 (key UNINDEXED, text, tokenize = 'unicode61 remove_diacritics 2');
"""


def digest(paths):
    h = hashlib.sha256()
    for path in paths:
        h.update(path.name.encode())
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    return h.hexdigest()[:16]


def line_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def claim_files(directory=kb_schema.CLAIMS_DIR):
    return sorted(directory.glob("*.jsonl"))


def game_fingerprint():
    """GOTHIC.DAT of the installation in dm_runtime/settings.json: routine extraction reads it directly."""
    settings = voices.RUNTIME_DIR / "settings.json"
    try:
        game = json.loads(settings.read_text(encoding="utf-8"))["game"]
        return digest([pathlib.Path(game) / "_work/Data/Scripts/_compiled/GOTHIC.DAT"])
    except (OSError, KeyError, ValueError):
        return "none"


def fingerprints(mechanics=MECHANICS, claims_dir=kb_schema.CLAIMS_DIR):
    """What the index was built from; a tool compares these with the manifest before answering (A7, freshness)."""
    return {
        "game": game_fingerprint(),
        "corpus": digest([mechanics / name for name in CORPUS_FILES]),
        "extractor": digest([HERE / name for name in EXTRACTOR_FILES]),
        "schema": digest([HERE / name for name in SCHEMA_FILES]),
        "claims": json.dumps({p.name: digest([p]) for p in claim_files(claims_dir)}, sort_keys=True),
        "sheets": digest(sorted(p for folder in SHEETS for p in (HERE / folder).glob("*.json"))),
    }


def staleness(db_path=DB_PATH, mechanics=MECHANICS, claims_dir=kb_schema.CLAIMS_DIR):
    """Reasons the index cannot be trusted; empty when it is current."""
    if not db_path.exists():
        return [f"no index at {db_path}: run python3 python/dm/kb_build.py"]
    with sqlite3.connect(db_path) as db:
        built = dict(db.execute("SELECT key, value FROM manifest"))
    now = dict(fingerprints(mechanics, claims_dir), accepted=accepted_digest(accepted_path(db_path)))
    return [f"{key} changed since the index was built: rebuild with python3 python/dm/kb_build.py"
            for key, value in now.items() if built.get(key) != value]


def accepted_path(db_path=DB_PATH):
    return db_path.parent / "accepted_lines.json"


def load_accepted(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def accepted_digest(path):
    return digest([path]) if path.exists() else "none"


def write_json_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def accept(claim_ids, db_path=DB_PATH, mechanics=MECHANICS, claims_dir=kb_schema.CLAIMS_DIR):
    """Record the current text of the lines these claims cite as reviewed; the next build clears their flags."""
    corpus = kb_schema.load_corpus(mechanics)
    path = accepted_path(db_path)
    accepted = load_accepted(path)
    unknown = set(claim_ids) - {c["id"] for c in kb_schema.load_claims(claims_dir)}
    if unknown:
        raise SystemExit(f"no such claims: {', '.join(sorted(unknown))}")
    for claim in kb_schema.load_claims(claims_dir):
        if claim["id"] in claim_ids:
            for entry in claim.get("provenance", []):
                if entry.get("kind") == "line" and entry.get("key") in corpus.lines:
                    accepted.setdefault(claim["id"], {})[entry["key"]] = line_hash(corpus.lines[entry["key"]])
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path, accepted)


# ---- the derived layer --------------------------------------------------------------------------------------------

def derived_claim(cid, subject, predicate, obj, text, provenance, valid=None, **extra):
    claim = {"id": cid, "subject": subject, "predicate": predicate, "object": obj, "text": text, "assertion": "fact",
             "holder": None, "provenance": provenance, "status": "active", "origin": "derived",
             "valid": valid or {"world": None, "chapters": None, "hours": None, "conditions": None}}
    claim.update(extra)
    return claim


def parse_contents(text):
    out = {}
    for part in filter(None, (p.strip() for p in (text or "").split(","))):
        name, _, count = part.partition(":")
        name = name.strip().upper()
        out[name] = out.get(name, 0) + (int(count) if count.strip().isdigit() else 1)
    return out.items()


def derive(npcs, history, quests, objects, names, waypoints=None):
    """Conservative derived claims (§4.1). No 'present', no 'sells' or 'gives'."""
    claims = []
    for npc, fields in npcs.items():
        guild = fields.get("guild")
        if guild and guild != "GIL_NONE":
            claims.append(derived_claim(f"c:d:member_of:{npc}", f"npc:{npc}", "member_of", f"faction:{guild}",
                                        f"{names.get(npc, npc)} gehört zur Gilde {guild}.",
                                        [{"kind": "script", "function": npc}]))
    for npc, person in history.items():
        inserted = sorted({i["world"] for i in person["insertions"] if i["world"]})
        for routine, entries in person["routines"].items():
            function = f"RTN_{routine}_{person['id']}"
            for n, entry in enumerate(entries):
                start, end = entry["from"], entry["to"]
                # inserted only by a dialogue or trigger: the world is the one that has the waypoint
                worlds = inserted or sorted(w for w, wps in (waypoints or {}).items() if entry["wp"] in wps) or [None]
                for world in worlds:
                    claims.append(derived_claim(
                        f"c:d:scheduled_at:{npc}:{routine}:{n}:{world or 'any'}", f"npc:{npc}", "scheduled_at",
                        f"wp:{world or '?'}/{entry['wp']}",
                        f"{names.get(npc, npc)} hat im Tagesablauf {routine} von {start // 60:02d}:{start % 60:02d} "
                        f"bis {end // 60:02d}:{end % 60:02d} {entry['activity']} an {entry['wp']}.",
                        [{"kind": "script", "function": function}],
                        {"world": world, "chapters": None, "hours": [start, end],
                         "conditions": {"guard_refs": [routine], "checks": []}},
                        routine=routine, activity=entry["activity"], start=routine == person["start"]))
    for obj in objects:
        if obj["kind"] != "container":
            continue
        for item, count in parse_contents(obj.get("contents")):
            claims.append(derived_claim(
                f"c:d:initially_contains:{obj['id']}:{item}", f"ref:{obj['id']}", "initially_contains", f"item:{item}",
                f"Ein Behälter in {obj['world']} enthält zu Beginn {count}× {item}.",
                [{"kind": "placement", "object": obj["id"]}], {"world": obj["world"], "chapters": None, "hours": None,
                                                              "conditions": None}, count=count))
    by_variable = {}  # several log titles can share one quest variable
    for quest in quests.values():
        variables = quest.get("variables") or []
        if variables:
            npcs_of, dialogues = by_variable.setdefault(variables[0], (set(), []))
            npcs_of.update(quest.get("npcs") or [])
            dialogues += [d for d in quest.get("dialogues") or [] if d not in dialogues]
    for variable, (npcs_of, dialogues) in sorted(by_variable.items()):
        for npc in sorted(npcs_of):
            claims.append(derived_claim(
                f"c:d:associated_with_quest:{npc}:{variable}", f"npc:{npc}", "associated_with_quest",
                f"quest:{variable}", f"{names.get(npc, npc)} kommt im Auftrag {variable} vor.",
                [{"kind": "info", "id": d} for d in dialogues[:5]]))
    return claims


# ---- placed objects and places ------------------------------------------------------------------------------------

def resolve_ref(ref, objects):
    """The object ids a curated reference names: same world and kind, matching name or instance, within 50 cm (A3)."""
    out = []
    for obj in objects:
        if obj["world"] != ref.get("world") or obj["kind"] != ref.get("kind"):
            continue
        if ref.get("name") and obj.get("name", "").upper() != ref["name"].upper():
            continue
        if ref.get("instance") and obj.get("instance", "").upper() != ref["instance"].upper():
            continue
        if math.dist((obj["x"], obj["y"], obj["z"]), ref["pos"]) <= kb_schema.REF_TOLERANCE:
            out.append(obj["id"])
    return out


def place_members(sheet, world, waypoints, objects):
    """{object id: distance to the nearest waypoint of the place} within PLACE_RADIUS (A7, 3D)."""
    points = [waypoints[wp.upper()] for zone in sheet.get("waypoints", {}).values() for wp in zone
              if wp.upper() in waypoints]
    members = {}
    for obj in objects:
        if obj["world"] != world:
            continue
        best = min((math.dist((obj["x"], obj["y"], obj["z"]), p) for p in points), default=math.inf)
        if best <= PLACE_RADIUS:
            members[obj["id"]] = best
    return members


# ---- build --------------------------------------------------------------------------------------------------------

def names_for(entity, entities):
    """Name and id; for factions, groups and topics also their description (it names them, in German)."""
    if isinstance(entity, dict):
        return entity.get("value") or entity.get("name") or ""
    row = entities.get(entity)
    about = row["about"] if row and row["type"] != "npc" else None
    return " ".join(filter(None, [row and row["name"], about, entity.split(":", 1)[-1]])) if entity else ""


def roles_for(entity, entities):
    """An NPC's role from the character sheet: searched, but weaker than what the claim itself says."""
    row = entities.get(entity) if isinstance(entity, str) else None
    return (row["about"] or "") if row and row["type"] == "npc" else ""


def build(db_path=DB_PATH, mechanics=MECHANICS, claims_dir=kb_schema.CLAIMS_DIR, history=None, log=print):
    started = time.time()
    inputs = fingerprints(mechanics, claims_dir)  # taken before reading, compared again before publishing
    corpus = kb_schema.load_corpus(mechanics)
    if corpus is None:
        raise SystemExit(f"no dumps in {mechanics}: run the extractors first (docs/rule-kit.md)")
    curated = kb_schema.load_claims(claims_dir)
    errors, warnings = kb_schema.check(curated, corpus)
    drift = {}  # claim id → issues caused by a changed corpus: those claims are flagged, the build goes on
    for error in [e for e in errors if DRIFT.search(e)]:
        cid, _, issue = error.partition(": ")
        if any(c["id"] == cid for c in curated):
            drift.setdefault(cid, []).append(issue)
            errors.remove(error)
    if errors:
        raise SystemExit("claims do not pass the checker, nothing built:\n  " + "\n  ".join(errors))
    for warning in warnings:
        log("warning:", warning)

    read = lambda name: json.loads((mechanics / name).read_text(encoding="utf-8"))  # noqa: E731
    npcs, quests = read("npcs.json"), read("quests.json")
    history = history if history is not None else routines.extract_from_dumps(mechanics)
    vocabulary, episodes = kb_schema.VOCABULARY, kb_schema.EPISODES
    objects = [dict(row, id=n) for n, row in enumerate(corpus.objects)]
    accepted = load_accepted(accepted_path(db_path))

    entities = {}

    def entity(eid, etype, name=None, about=None, guild=None):
        entities.setdefault(eid, {"id": eid, "type": etype, "name": name, "about": about, "guild": guild})
    roles = {}  # the character sheets' roles, in our words, so "Wirt" finds Orlan
    for path in sorted((HERE / "characters").glob("*.json")):
        sheet = json.loads(path.read_text(encoding="utf-8"))
        if sheet.get("npc"):
            roles[sheet["npc"]] = sheet.get("role")
    for npc, fields in npcs.items():
        name = DISPLAY_NAMES.get(npc, fields.get("name"))
        entity(f"npc:{npc}", "npc", name, roles.get(npc), fields.get("guild"))
    for guild, about in vocabulary.get("factions", {}).items():
        entity(f"faction:{guild}", "faction", guild, about)
    for group, about in vocabulary.get("groups", {}).items():
        entity(f"group:{group}", "group", group, about)
    for topic, about in vocabulary.get("topics", {}).items():
        entity(f"topic:{topic}", "topic", topic, about)
    for item in corpus.items:
        entity(f"item:{item}", "item", item)
    for quest in corpus.quests:
        entity(f"quest:{quest}", "quest", quest)
    sheets = []
    for path in sorted((HERE / "places").glob("*.json")):
        if path.name.endswith(".relations.json"):
            continue
        sheet = json.loads(path.read_text(encoding="utf-8"))
        sheets.append(sheet)
        entity(f"place:{sheet['id']}", "place", sheet.get("place") or sheet["id"])
        for zone in sheet.get("waypoints", {}):
            entity(f"zone:{sheet['id']}/{zone}", "zone", zone, sheet.get("place"))

    names = {npc: DISPLAY_NAMES.get(npc, fields.get("name")) for npc, fields in npcs.items() if fields.get("name")}
    claims = [dict(c, layer="curated") for c in curated] + \
             [dict(c, layer="derived") for c in derive(npcs, history, quests, objects, names, corpus.waypoints)]

    db_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=db_path.parent, prefix="kb.", suffix=".tmp")  # one per build: builds may overlap
    os.close(fd)
    tmp = pathlib.Path(tmp)
    db = sqlite3.connect(tmp)
    try:
        manifest = _fill(db, corpus, claims, curated, entities, objects, sheets, history, accepted, episodes, inputs,
                         db_path, started, log, drift)
        db.close()
        if fingerprints(mechanics, claims_dir) != inputs:
            raise SystemExit("inputs changed while building; nothing published, build again")
        path = accepted_path(db_path)
        write_json_atomic(path, accepted)
        if accepted_digest(path) != manifest["accepted"]:
            raise SystemExit("accepted_lines.json changed while building; nothing published, build again")
        os.replace(tmp, db_path)
    except BaseException:
        db.close()
        tmp.unlink(missing_ok=True)
        raise


def _fill(db, corpus, claims, curated, entities, objects, sheets, history, accepted, episodes, inputs, db_path,
          started, log, drift):
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO entities VALUES (:id, :type, :name, :about, :guild)", entities.values())
    for e in entities.values():
        names = {e["name"]} | ({"held", "helden"} if e["id"] == "npc:PC_HERO" else set())
        for alias in names - {None}:  # names only: a role or description is searched, not matched exactly
            db.execute("INSERT INTO aliases VALUES (?, ?)", (alias.lower(), e["id"]))
        db.execute("INSERT INTO entities_fts VALUES (?, ?)",
                   (e["id"], " ".join(filter(None, [e["name"], e["about"], e["id"].split(":", 1)[1]]))))
    db.executemany("INSERT INTO objects VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   [(o["id"], o["world"], o["kind"], o.get("name"), o.get("instance"), o["x"], o["y"], o["z"],
                     int(bool(o.get("locked"))), o.get("key"), o.get("contents")) for o in objects])
    db.executemany("INSERT INTO waypoints VALUES (?,?,?,?,?)",
                   [(w, n, *p) for w, wps in corpus.waypoints.items() for n, p in wps.items()])
    for sheet in sheets:
        world = (sheet.get("world") or "NEWWORLD.ZEN").upper()
        for zone, wps in sheet.get("waypoints", {}).items():
            db.executemany("INSERT INTO zones VALUES (?,?,?,?)", [(sheet["id"], zone, world, wp.upper()) for wp in wps])
        members = place_members(sheet, world, corpus.waypoints.get(world, {}), objects)
        db.executemany("INSERT INTO place_objects VALUES (?,?,?)",
                       [(sheet["id"], oid, d) for oid, d in members.items()])
    db.executemany("INSERT INTO routine_history VALUES (?, ?)",
                   [(npc, json.dumps(person, ensure_ascii=False)) for npc, person in history.items()])
    db.executemany("INSERT INTO lines VALUES (?,?,?)",
                   [(k, kb_schema.line_speaker(k, corpus), t) for k, t in corpus.lines.items()])
    db.executemany("INSERT INTO lines_fts VALUES (?,?)", corpus.lines.items())

    flagged = 0
    for claim in claims:
        status, review = claim.get("status", "active"), list(drift.get(claim["id"], []))
        for entry in claim.get("provenance", []):
            obj_ids = []
            if entry.get("kind") == "line":
                key = entry.get("key")
                text = corpus.lines.get(key)
                if text is not None:
                    h = line_hash(text)
                    seen = accepted.setdefault(claim["id"], {})
                    if key not in seen:
                        seen[key] = h  # first sight: the line as the curator read it when accepting the claim
                    elif seen[key] != h:
                        review.append(f"cited line {key} changed since it was accepted (kb_build.py --accept)")
                    db.execute("INSERT INTO cited_lines VALUES (?,?,?)", (claim["id"], key, h))
            elif entry.get("kind") == "placement" and "ref" in entry:
                obj_ids = resolve_ref(entry["ref"], objects)  # a miss is already in drift, from the checker
            elif entry.get("kind") == "placement" and "object" in entry:
                obj_ids = [entry["object"]]
            db.execute("INSERT INTO provenance VALUES (?,?,?,?,?,?,?,?,?)",
                       (claim["id"], entry.get("kind"), entry.get("key"), entry.get("speaker"),
                        entry.get("id"), entry.get("function"), json.dumps(entry.get("basis")) if "basis" in entry else None,
                        obj_ids[0] if len(obj_ids) == 1 else None, json.dumps(entry, ensure_ascii=False)))
        for side in ("subject", "object"):
            ref = claim.get(side)
            if isinstance(ref, dict) and set(ref) != {"value"}:
                found = resolve_ref(ref, objects)
                if len(found) == 1:
                    claim[side] = f"ref:{found[0]}"
        review = list(dict.fromkeys(review))
        if review and status == "active":
            status = "needs_review"
            flagged += 1
        if review:  # the stored JSON says the same as the columns
            claim["status"], claim["needs_review"] = status, review
        valid = claim.get("valid") or {}
        chapters, hours = valid.get("chapters") or [None, None], valid.get("hours") or [None, None]
        for ref in ((valid.get("conditions") or {}).get("guard_refs") or []):
            db.execute("INSERT INTO conditions VALUES (?, ?)", (claim["id"], ref))
        episode = claim.get("episode")
        as_text = lambda v: v if isinstance(v, str) or v is None else json.dumps(v, ensure_ascii=False)  # noqa: E731
        db.execute("INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            claim["id"], claim["layer"], as_text(claim["subject"]), claim["predicate"], as_text(claim.get("object")),
            claim["text"],
            claim["assertion"], claim.get("holder"), status, "; ".join(review) or None, episode,
            episodes.get(episode, {}).get("status") if episode else None,
            int(bool(claim.get("negated"))), int(bool(claim.get("binding"))), valid.get("world"),
            chapters[0], chapters[-1], hours[0], hours[-1], json.dumps(valid, ensure_ascii=False),
            claim.get("origin"), json.dumps(claim, ensure_ascii=False)))
        if claim["layer"] == "curated":  # derived rows are reached by SQL filters, not ranked text (A7)
            predicate = kb_schema.VOCABULARY["predicates"].get(claim["predicate"], {})
            evidence = " ".join(corpus.lines.get(p.get("key"), "") for p in claim.get("provenance", [])
                                if p.get("kind") == "line")  # the cited lines, local only: results return keys (§6)
            sides = ("subject", "object", "holder")
            db.execute("INSERT INTO claims_fts VALUES (?,?,?,?,?)", (
                claim["id"], claim["text"], " ".join([predicate.get("de", "")] + [
                    names_for(claim.get(s), entities) for s in sides]),
                " ".join(roles_for(claim.get(s), entities) for s in sides), evidence))

    accepted_text = json.dumps(accepted, ensure_ascii=False, indent=1, sort_keys=True)
    manifest = dict(inputs, accepted=hashlib.sha256(b"accepted_lines.json" + accepted_text.encode()).hexdigest()[:16],
                    built=time.strftime("%Y-%m-%dT%H:%M:%S"),
                    curated=str(len(curated)), derived=str(len(claims) - len(curated)), needs_review=str(flagged))
    db.executemany("INSERT INTO manifest VALUES (?, ?)", manifest.items())
    db.commit()
    log(f"built {db_path} in {time.time() - started:.1f} s: {len(curated)} curated and {len(claims) - len(curated)} "
        f"derived claims, {len(entities)} entities, {len(objects)} objects; {flagged} need review")
    return manifest


if __name__ == "__main__":
    if "--check" in sys.argv:
        reasons = staleness()
        print("\n".join(reasons) or "index is current")
        sys.exit(1 if reasons else 0)
    if "--accept" in sys.argv:
        accept(set(sys.argv[sys.argv.index("--accept") + 1:]))
    build()
