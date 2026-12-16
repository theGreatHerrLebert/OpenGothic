"""Questions to the knowledge base index (docs/plan-knowledge-base.md §7, A2, A7, A9).

Three tools, served by mcp_server.py and scored by kb_eval.py:

- kb_place: who is scheduled at a place or waypoint at a chapter and minute, grouped as in A2 (scheduled = holds or
  default, possible, unknown), and the containers, doors and items there. SQL and the routine history, no ranking.
- kb_search: curated claims ranked by full-text search. German compounds and inflections are met by prefix stems and
  compound splits; a result must cover half the query's words or nothing is returned (abstain rather than near misses).
  With kinds, it looks up entities by name and says when a name is ambiguous.
- kb_gaps: what a place still lacks: NPCs scheduled there without curated claims, claims resting only on invention or
  hypothesis, nearby waypoints not mapped to a zone.

Every tool refuses to answer from a stale index. Claims of trial episodes are returned only when asked for by name
(A9); dropped episodes never. A claim flagged needs_review is returned, but never as a fact. Line text is returned
only with with_text.
"""

import json
import math
import re
import sqlite3
import unicodedata

import kb_build
import kb_schema
import routines

PLACE_RADIUS = kb_build.PLACE_RADIUS
WP_RADIUS = 500        # cm, default around a single waypoint
OBJECT_KINDS = ("container", "door")
COVERAGE_FLOOR = 0.5   # a search result must match at least half the query's words
ROLE_WEIGHT = 0.5      # a word found only in a sheet role counts half: the role is about the person, not the claim
ASSERTION_ORDER = {"fact": 0, "reported": 1, "belief": 2, "established": 3, "hypothesis": 4, "invention": 5,
                   "needs_review": 6}  # tie-break at equal coverage
PERSON_VARIANT = re.compile(r"^([A-Z]+_\d+_[A-Z0-9_]+?)_(DI|NW|OW|ADW)$")  # the same person in another world
STOPWORDS = set("""der die das den dem des ein eine einer eines einem einen und oder aber im in am an auf aus bei mit
nach von vor zu zum zur für über unter um ist sind war hat haben wird wer was wen wem wo wie welche welcher welches
sich sein seine seiner ihr ihre er sie es nicht kein keine noch schon auch nur dass ob als so da dort hier""".split())


class Stale(Exception):
    pass


def fold(text):
    """Lower case without diacritics, as the FTS tokenizer folds (remove_diacritics 2)."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def words(text):
    return re.findall(r"\w+", fold(text or ""))


def stem(term):
    """A prefix that still matches the word's inflections and compounds it starts."""
    return term if len(term) <= 5 else term[:max(5, math.ceil(len(term) * 0.7))]


def open_index(db_path=kb_build.DB_PATH, check=True):
    reasons = kb_build.staleness(db_path) if check else []
    if reasons:
        raise Stale("; ".join(reasons))
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _answer(fn):
    """Tools return an error object instead of raising, so an author sees why nothing came back."""
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Stale as stale:
            return {"error": f"the knowledge base index is stale: {stale}"}
    wrapped.__name__, wrapped.__doc__ = fn.__name__, fn.__doc__
    return wrapped


def _page(rows, limit, cursor):
    start = int(cursor or 0)
    page = rows[start:start + limit]
    return page, (str(start + limit) if start + limit < len(rows) else None)


# ---- kb_place -----------------------------------------------------------------------------------------------------

def _resolve_place(db, place):
    """(world, waypoint names, centre points for objects, radius default) for zone:, place: or wp: ids."""
    kind, _, name = place.partition(":")
    if kind in ("zone", "place"):
        place_id, _, zone = name.partition("/")
        sql, args = "SELECT world, wp FROM zones WHERE place = ?", [place_id]
        if kind == "zone":
            sql, args = sql + " AND zone = ?", args + [zone]
        rows = db.execute(sql, args).fetchall()
        if not rows:
            raise ValueError(f"no such {kind}: {name}")
        return rows[0]["world"], {r["wp"] for r in rows}, PLACE_RADIUS
    if kind == "wp":
        world, _, wp = name.partition("/")
        return world.upper(), {wp.upper()}, WP_RADIUS
    raise ValueError(f"place must be zone:, place: or wp:, not {place}")


def _history(db):
    return {r["npc"]: json.loads(r["json"]) for r in db.execute("SELECT npc, json FROM routine_history")}


def _wps(person, routine, minute):
    entries = person["routines"].get(routine, [])
    if minute is None:
        return {e["wp"] for e in entries}
    return {e["wp"] for e in entries if routines.active(e, minute)}


def _activities(person, routine, minute, wps):
    """What the routine has them do at these waypoints (at the minute, or at any time without one)."""
    return sorted({e["activity"] for e in person["routines"].get(routine, [])
                   if e["wp"] in wps and (minute is None or routines.active(e, minute))})


def _event(e):
    return {"op": e["op"], "routine": e.get("routine"), "source": e["source"], "guard_refs": e.get("guard_refs", [])}


def people_at(history, world, wps, chapters, minute):
    """Rows keyed by what distinguishes an answer (NPC, group, routine, waypoints), so chapters with different
    answers stay apart instead of borrowing the first chapter's routine."""
    scheduled, possible, unknown = {}, {}, {}
    for npc, person in history.items():
        for chapter in chapters:
            answer = routines.query(history, npc, world, chapter, minute)
            group = answer["group"]
            if group == "not_applicable":
                continue
            routine = answer.get("routine")
            if routine is None:  # a creature: its bodies stay where they were put
                for body in answer.get("bodies", []):
                    if body["wp"] in wps:
                        target = scheduled if body["group"] == "holds" else unknown
                        target.setdefault((npc, body["group"], body["wp"]), {
                            "npc": npc, "group": body["group"], "routine": None, "wps": [body["wp"]],
                            "chapters": []})["chapters"].append(chapter)
                continue
            here = _wps(person, routine, minute) & wps
            if here:
                target = unknown if group == "unknown" else scheduled
                unless = [_event(e) for e in answer.get("unless", [])]
                key = (npc, group, routine, tuple(sorted(here)), json.dumps(unless, sort_keys=True))
                row = target.setdefault(key, {"npc": npc, "group": group, "routine": routine,
                                              "activities": _activities(person, routine, minute, here),
                                              "wps": sorted(here), "unless": unless, "chapters": []})
                row["chapters"].append(chapter)
            for other in (answer.get("possible") or {}):
                there = _wps(person, other, minute) & wps
                if there:
                    via = [_event(e) for e in answer.get("unless", []) if e.get("routine") == other]
                    row = possible.setdefault((npc, other, tuple(sorted(there))), {
                        "npc": npc, "routine": other, "wps": sorted(there), "via": via, "chapters": [],
                        "activities": _activities(person, other, minute, there)})
                    row["chapters"].append(chapter)
    return list(scheduled.values()), list(possible.values()), list(unknown.values())


def objects_near(db, world, wps, radius, distance="3d", kinds=OBJECT_KINDS):
    points = [(r["x"], r["y"], r["z"]) for r in db.execute(
        f"SELECT x, y, z FROM waypoints WHERE world = ? AND name IN ({','.join('?' * len(wps))})", [world, *wps])]
    out = []
    marks = ",".join("?" * len(kinds))
    for row in db.execute(f"SELECT * FROM objects WHERE world = ? AND kind IN ({marks})", [world, *kinds]):
        pos = (row["x"], row["y"], row["z"])
        if distance == "horizontal":
            d = min((math.dist((pos[0], pos[2]), (p[0], p[2])) for p in points), default=math.inf)
        else:
            d = min((math.dist(pos, p) for p in points), default=math.inf)
        if d <= radius:
            out.append({"kind": row["kind"], "name": row["name"] or None, "instance": row["instance"],
                        "pos": [round(c) for c in pos], "distance": round(d), "locked": bool(row["locked"]),
                        "key": row["key"] or None, "contents": row["contents"] or None, "ref": f"ref:{row['id']}"})
    return sorted(out, key=lambda o: o["distance"])


@_answer
def kb_place(place, chapter=None, minute=None, world=None, radius=None, distance="3d", limit=100, cursor=None,
             with_items=False, db_path=kb_build.DB_PATH, check=True):
    """Who is scheduled at a place (zone:, place: or wp: id) in a chapter at a minute of the day, who might be there
    (per person, each routine with the events that lead to it), who is unknown, and the containers and doors nearby;
    lying items only with with_items. A missing chapter or minute widens the answer."""
    db = open_index(db_path, check)
    try:
        home, wps, default_radius = _resolve_place(db, place)
    except ValueError as error:
        return {"error": str(error)}
    if world and world.upper() != home:
        return {"place": place, "world": world.upper(), "not_applicable": True,
                "why": f"{place} lies in {home}, not {world.upper()}"}
    chapters = [chapter] if chapter else list(routines.CHAPTERS)
    scheduled, possible, unknown = people_at(_history(db), home, wps, chapters, minute)
    names = {r["id"][4:]: r["name"] for r in db.execute("SELECT id, name FROM entities WHERE type = 'npc'")}
    for row in scheduled + possible + unknown:
        row["name"] = names.get(row["npc"])
    near = objects_near(db, home, wps, radius or default_radius, distance)
    grouped = {}
    for row in sorted(possible, key=lambda r: (r["npc"], r["routine"])):
        person = grouped.setdefault(row["npc"], {"npc": row["npc"], "name": row["name"], "routines": []})
        person["routines"].append({k: v for k, v in row.items() if k not in ("npc", "name")})
    sections = {"scheduled": sorted(scheduled, key=lambda r: r["npc"]), "possible": list(grouped.values()),
                "unknown": sorted(unknown, key=lambda r: r["npc"]), "objects": near}
    if with_items:
        sections["items"] = objects_near(db, home, wps, radius or default_radius, distance, kinds=("item",))
    out = {"place": place, "world": home, "chapter": chapter, "minute": minute, "radius": radius or default_radius,
           "distance": distance, "next_cursor": None,
           "note": "scheduled means a routine sends them here for an activity, not that they stand here: walking, "
                   "fighting and talking move people. possible lists routines some event may switch to (via)."}
    for name, rows in sections.items():
        out[name], more = _page(rows, limit, cursor)
        out[f"{name}_total"] = len(rows)
        out["next_cursor"] = out["next_cursor"] or more
    return out


# ---- kb_search ----------------------------------------------------------------------------------------------------

def query_terms(query):
    return [w for w in words(query) if w not in STOPWORDS and len(w) > 1]


def _variants(term, vocabulary):
    """Prefixes that stand for a term: its stem, and for a compound its parts, when each part starts a known word."""
    out = [stem(term)]
    for cut in range(4, len(term) - 3):
        left, right = term[:cut], term[cut:]
        if any(w.startswith(left) for w in vocabulary) and any(w.startswith(stem(right)) for w in vocabulary):
            out.append((left, stem(right)))
    return out


def _covers(variant, tokens):
    if isinstance(variant, tuple):
        return all(any(t.startswith(part) for t in tokens) for part in variant)
    return any(t.startswith(variant) for t in tokens)


def _claim_out(row, db, with_text):
    claim = json.loads(row["json"])
    prov = []
    for p in db.execute("SELECT kind, key, speaker, info, function, basis, object FROM provenance WHERE claim = ?",
                        [row["id"]]):
        entry = {k: p[k] for k in ("kind", "key", "speaker", "info", "function", "object") if p[k] is not None}
        if p["basis"]:
            entry["basis"] = json.loads(p["basis"])
        if with_text and p["key"]:
            line = db.execute("SELECT text FROM lines WHERE key = ?", [p["key"]]).fetchone()
            entry["text"] = line["text"] if line else None
        prov.append(entry)
    out = {"id": row["id"], "subject": row["subject"], "predicate": row["predicate"],
           "object": claim.get("object") if not str(row["object"]).startswith("ref:") else row["object"],
           "text": row["text"], "assertion": row["assertion"], "holder": row["holder"], "status": row["status"],
           "episode": row["episode"], "valid": json.loads(row["valid"]), "provenance": prov}
    if claim.get("negated"):
        out["negated"] = True
    if claim.get("contradicts"):
        out["contradicts"] = claim["contradicts"]
    if row["status"] == "needs_review":  # returned, marked, never as a fact (A7)
        out["assertion"], out["claimed_assertion"], out["review"] = "needs_review", row["assertion"], row["review"]
    return out


def _applies(row, world, chapter, minute):
    if world and row["world"] and row["world"] != world.upper():
        return False
    if chapter and row["chapter_from"] and not row["chapter_from"] <= chapter <= (row["chapter_to"] or 6):
        return False
    if minute is not None and row["minute_from"] is not None:
        return routines.active({"from": row["minute_from"], "to": row["minute_to"]}, minute)
    return True


def person_of(entity):
    """The id a person is known by in every world: VLK_449_LARES for VLK_449_LARES_DI."""
    prefix, _, name = entity.partition(":")
    match = PERSON_VARIANT.match(name)
    return f"{prefix}:{match[1]}" if prefix == "npc" and match else entity


def _entities(db, query, kinds, limit, cursor):
    name = fold(query.strip())
    marks = ",".join("?" * len(kinds))
    rows = db.execute(f"SELECT e.* FROM aliases a JOIN entities e ON e.id = a.entity WHERE a.alias = ? "
                      f"AND e.type IN ({marks})", [name, *kinds]).fetchall()
    if not rows:
        match = " OR ".join(f'"{stem(t)}"*' for t in query_terms(query)) or '""'
        rows = db.execute(f"SELECT e.* FROM entities_fts f JOIN entities e ON e.id = f.id WHERE entities_fts MATCH ? "
                          f"AND e.type IN ({marks}) ORDER BY bm25(entities_fts) LIMIT 200", [match, *kinds]).fetchall()

    def weight(row):  # entities the curated layer knows about come first
        return -db.execute("SELECT count(*) FROM claims WHERE layer = 'curated' AND (subject = ? OR object = ?)",
                           [row["id"], row["id"]]).fetchone()[0]
    found = []
    by_person = {}  # LARES and LARES_DI are one man in two worlds, not an ambiguous name
    for r in sorted(rows, key=lambda r: (person_of(r["id"]), r["id"] != person_of(r["id"]), r["id"])):
        key = (person_of(r["id"]), r["name"])
        if key in by_person:  # the base id comes first; a variant adds its id and its claims
            by_person[key]["variants"].append(r["id"])
            by_person[key]["curated_claims"] += -weight(r)
            continue
        by_person[key] = {"id": r["id"], "type": r["type"], "name": r["name"], "about": r["about"],
                          "guild": r["guild"], "curated_claims": -weight(r), "variants": []}
        found.append(by_person[key])
    found.sort(key=lambda e: (-e["curated_claims"], e["id"]))
    page, more = _page(found, limit, cursor)
    if len(found) > 1:
        return {"query": query, "ambiguous": True, "candidates": page, "total": len(found), "next_cursor": more}
    return {"query": query, "entities": page, "total": len(found), "next_cursor": more}


@_answer
def kb_search(query, world=None, chapter=None, minute=None, kinds=None, assertion=None, episodes=None, limit=20,
              cursor=None, with_text=False, db_path=kb_build.DB_PATH, check=True):
    """Curated claims matching a German query, best first, with assertion, holder and provenance keys; nothing when no
    claim covers half the query's words. kinds (npc, faction, item, …) searches entities by name instead and reports
    ambiguous names. Trial episodes only when named in episodes; line text only with with_text."""
    db = open_index(db_path, check)
    if kinds:
        return _entities(db, query, list(kinds), limit, cursor)
    terms = query_terms(query)
    if not terms:
        return {"query": query, "results": [], "abstained": "no searchable words"}
    vocabulary = {w for r in db.execute("SELECT text, names, roles, evidence FROM claims_fts")
                  for w in words(" ".join(r))}
    variants = {t: _variants(t, vocabulary) for t in terms}
    prefixes = {v if isinstance(v, str) else p for vs in variants.values() for v in vs
                for p in ([v] if isinstance(v, str) else v)}
    match = " OR ".join(f'"{p}"*' for p in sorted(prefixes))
    assertions = {assertion} if isinstance(assertion, str) else set(assertion or [])
    named = set(episodes or [])
    hits, hidden = [], {}
    for row in db.execute("SELECT c.*, bm25(claims_fts, 0, 1.0, 1.0, 0.3, 0.5) AS rank, f.text AS ftext, "
                          "f.names AS fnames, f.roles AS froles, f.evidence AS fevidence FROM claims_fts f "
                          "JOIN claims c ON c.id = f.id WHERE claims_fts MATCH ? ORDER BY rank", [match]):
        if row["status"] == "retracted" or row["episode_status"] == "dropped":
            continue  # trial episodes are not skipped here: they are counted below when not named
        if not _applies(row, world, chapter, minute):
            continue
        effective = "needs_review" if row["status"] == "needs_review" else row["assertion"]
        if assertions and effective not in assertions:  # filter on what the caller is shown
            continue
        tokens = set(words(" ".join((row["ftext"], row["fnames"], row["fevidence"]))))
        role_tokens = set(words(row["froles"]))
        covered, weight = [], 0.0
        for t in terms:
            if any(_covers(v, tokens) for v in variants[t]):
                covered.append(t)
                weight += 1
            elif any(_covers(v, role_tokens) or _covers(v, tokens | role_tokens) for v in variants[t]):
                covered.append(t)  # in the role alone, or a compound split across claim and role
                weight += ROLE_WEIGHT
        coverage = weight / len(terms)
        if coverage < COVERAGE_FLOOR:
            continue
        if not _visible(row, named):
            hidden[row["episode"]] = hidden.get(row["episode"], 0) + 1
            continue
        effective = "needs_review" if row["status"] == "needs_review" else row["assertion"]
        hits.append((-coverage, ASSERTION_ORDER.get(effective, 9), row["rank"], row, covered))
    hits.sort(key=lambda h: h[:3])
    page, more = _page(hits, limit, cursor)
    results = []
    for neg_cov, _, _, row, covered in page:
        out = _claim_out(row, db, with_text)
        out["coverage"], out["matched"] = round(-neg_cov, 2), covered
        results.append(out)
    answer = {"query": query, "results": results, "total": len(hits), "next_cursor": more}
    if not hits:
        answer["abstained"] = f"no claim covers {int(COVERAGE_FLOOR * 100)}% of the query's words"
    if hidden:
        answer["in_trial_episodes"] = {k: f"{v} matching claims; pass episodes=[\"{k}\"] to see them"
                                       for k, v in sorted(hidden.items())}
    return answer


# ---- kb_entity ----------------------------------------------------------------------------------------------------

def _compact(row, db, with_text, side):
    """A claim as kb_entity shows it: the other side's id and name, and only the validity that restricts it."""
    claim = json.loads(row["json"])
    other = row["object"] if side == "subject" else row["subject"]
    if isinstance(claim.get("object"), dict) and side == "subject" and not str(row["object"]).startswith("ref:"):
        other = claim["object"]
    out = {"id": row["id"], "predicate": row["predicate"], ("object" if side == "subject" else "subject"): other,
           "text": row["text"], "assertion": row["assertion"]}
    if isinstance(other, str):
        name = db.execute("SELECT name FROM entities WHERE id = ?", [other]).fetchone()
        if name and name["name"]:
            out["name"] = name["name"]
    if row["holder"]:
        out["holder"] = row["holder"]
    valid = json.loads(row["valid"])
    narrowed = {k: valid[k] for k in ("world", "chapters", "hours", "conditions") if valid.get(k)}
    if narrowed:
        out["valid"] = narrowed
    if row["episode"]:
        out["episode"] = row["episode"]
    for flag in ("negated", "contradicts"):
        if claim.get(flag):
            out[flag] = claim[flag]
    if row["status"] == "needs_review":
        out["assertion"], out["claimed_assertion"], out["review"] = "needs_review", row["assertion"], row["review"]
    keys = [p["key"] for p in db.execute("SELECT key FROM provenance WHERE claim = ? AND key IS NOT NULL", [row["id"]])]
    if keys:
        out["keys"] = keys
    if with_text and keys:
        out["lines"] = {k: (db.execute("SELECT text FROM lines WHERE key = ?", [k]).fetchone() or [None])[0]
                        for k in keys}
    return out


def _order(rows):
    return sorted(rows, key=lambda r: (ASSERTION_ORDER.get("needs_review" if r["status"] == "needs_review"
                                                         else r["assertion"], 9), r["predicate"], r["id"]))


def _resolve_entity(db, name):
    """(entity row, ids that are the same entity) or an answer to return (unknown or ambiguous)."""
    if ":" in name:
        row = db.execute("SELECT * FROM entities WHERE id = ?", [name]).fetchone()
        if not row:
            return {"error": f"no entity {name}"}, None
        base = person_of(row["id"])
        if base != row["id"]:
            row = db.execute("SELECT * FROM entities WHERE id = ?", [base]).fetchone() or row
    else:
        types = ["npc", "faction", "group", "topic", "item", "place", "zone", "quest"]
        found = _entities(db, name, types, 50, None)
        if found.get("ambiguous"):
            return found, None
        if not found.get("entities"):
            return {"error": f"no entity named {name}", "query": name}, None
        row = db.execute("SELECT * FROM entities WHERE id = ?", [found["entities"][0]["id"]]).fetchone()
    ids = [row["id"]] + [r["id"] for r in db.execute("SELECT id FROM entities WHERE type = ? AND name IS ?",
                                                     [row["type"], row["name"]])
                         if r["id"] != row["id"] and person_of(r["id"]) == row["id"]]
    return row, ids


@_answer
def kb_entity(name, world=None, chapter=None, episodes=None, with_text=False, db_path=kb_build.DB_PATH, check=True):
    """Everything the knowledge base holds about one person, faction, group, topic, item or place, grouped: who it is,
    what is true of it (by relation, facts first), what others feel or say about it, what it says and believes, its
    secrets and who knows of them. Trial episodes only when named; line text only with with_text."""
    db = open_index(db_path, check)
    row, ids = _resolve_entity(db, name)
    if ids is None:
        return row
    named, hidden = set(episodes or []), {}  # episode → ids of claims kept back (a claim can match two groups)
    marks = ",".join("?" * len(ids))

    def curated(where, args):
        out = []
        for r in db.execute(f"SELECT * FROM claims WHERE layer = 'curated' AND {where}", args):
            if r["status"] == "retracted" or r["episode_status"] == "dropped" or not _applies(r, world, chapter, None):
                continue
            if not _visible(r, named):
                hidden.setdefault(r["episode"], set()).add(r["id"])
                continue
            out.append(r)
        return out

    def claim_object(r):  # the object as written, unless the build resolved a placed object to a ref
        obj = json.loads(r["json"]).get("object")
        return r["object"] if str(r["object"]).startswith("ref:") or isinstance(obj, str) else obj

    subject_rows = curated(f"subject IN ({marks})", ids)
    object_rows = curated(f"object IN ({marks}) AND subject NOT IN ({marks})", ids + ids)
    held_rows = curated(f"holder IN ({marks}) AND subject NOT IN ({marks}) AND object NOT IN ({marks})", ids * 3)
    secrets = [r for r in subject_rows if r["predicate"] == "hides"]
    facts = {}
    for r in _order([r for r in subject_rows if r["predicate"] != "hides"]):
        facts.setdefault(r["predicate"], []).append(_compact(r, db, with_text, "subject"))

    # who knows of it: knows_about claims on topics whose description names this entity (a heuristic, so labelled)
    who_knows = []
    if row["name"]:
        topics = [t["id"] for t in db.execute("SELECT id, about FROM entities WHERE type = 'topic'")
                  if t["about"] and row["name"].lower() in t["about"].lower()]
        if topics:
            tmarks = ",".join("?" * len(topics))
            who_knows = [dict(_compact(r, db, with_text, "object"), topic=r["object"])
                         for r in _order(curated(f"predicate = 'knows_about' AND object IN ({tmarks})", topics))]

    out = {"id": row["id"], "type": row["type"], "name": row["name"], "role": row["about"], "variants": ids[1:]}
    if row["type"] == "npc":
        npc = row["id"][4:]
        out["guild"] = row["guild"]
        person = db.execute("SELECT json FROM routine_history WHERE npc = ?", [npc]).fetchone()
        if person:
            person = json.loads(person["json"])
            out["routines"] = {"start": person["start"], "all": sorted(person["routines"]),
                               "worlds": sorted({i["world"] for i in person["insertions"] if i["world"]}),
                               "inserted": bool(person["insertions"])}
        out["quests"] = sorted(r["object"][6:] for r in db.execute(
            f"SELECT object FROM claims WHERE predicate = 'associated_with_quest' AND subject IN ({marks})", ids))
    elif row["type"] == "item":
        out["in_containers_at_start"] = db.execute(
            "SELECT count(*) FROM claims WHERE predicate = 'initially_contains' AND object = ?", [row["id"]]).fetchone()[0]
    elif row["type"] == "faction":
        out["members"] = db.execute("SELECT count(*) FROM claims WHERE predicate = 'member_of' AND layer = 'derived' "
                                    "AND object = ?", [row["id"]]).fetchone()[0]
    out.update({
        "facts_and_traits": facts,
        "secrets": [_compact(r, db, with_text, "subject") for r in _order(secrets)],
        "who_knows_its_secrets": who_knows,
        "what_others_hold": [_compact(r, db, with_text, "object") for r in _order(object_rows)],
        "what_it_says_or_believes": [dict(_compact(r, db, with_text, "object"), object=claim_object(r))
                                     for r in _order(held_rows)],
    })
    if hidden:
        out["in_trial_episodes"] = {k: f"{len(v)} claims; pass episodes=[\"{k}\"] to see them"
                                    for k, v in sorted(hidden.items())}
    out["note"] = ("who_knows_its_secrets lists knows_about claims on topics whose description names this entity. "
                   "Routines say where they are sent, not where they stand; use kb_place for an hour.")
    return out


# ---- kb_gaps ------------------------------------------------------------------------------------------------------

def _visible(row, named):
    """Episode rules of A9: dropped never, trial only when named."""
    if row["status"] == "retracted" or row["episode_status"] == "dropped":
        return False
    return row["episode_status"] != "trial" or row["episode"] in named


@_answer
def kb_gaps(place, episodes=None, db_path=kb_build.DB_PATH, check=True):
    """What a place still lacks: NPCs whose routines send them there without curated claims about them, claims about
    its people that rest only on invention or hypothesis, nearby waypoints in no zone, zone waypoints the world lacks."""
    db = open_index(db_path, check)
    try:
        world, wps, _ = _resolve_place(db, place)
    except ValueError as error:
        return {"error": str(error)}
    history = _history(db)
    people = {}  # reachable only: the same history kb_place answers from, every chapter and hour
    for group in people_at(history, world, wps, list(routines.CHAPTERS), None):
        for row in group:
            people.setdefault(f"npc:{row['npc']}", set()).add(row["routine"] or "(body)")
    curated = {r[0] for r in db.execute("SELECT subject FROM claims WHERE layer = 'curated' UNION "
                                        "SELECT object FROM claims WHERE layer = 'curated'")}
    no_claims = [{"npc": npc, "routines": sorted(rs)} for npc, rs in sorted(people.items()) if npc not in curated]
    named, weak, hidden = set(episodes or []), [], {}
    for r in db.execute("SELECT * FROM claims WHERE layer = 'curated' AND assertion IN ('invention', 'hypothesis') "
                        "ORDER BY id"):
        if r["subject"] not in people and r["object"] not in people:
            continue
        if _visible(r, named):
            weak.append({"id": r["id"], "assertion": r["assertion"], "episode": r["episode"], "text": r["text"]})
        elif r["episode_status"] == "trial":
            hidden[r["episode"]] = hidden.get(r["episode"], 0) + 1
    known = {r["name"]: (r["x"], r["y"], r["z"]) for r in db.execute("SELECT * FROM waypoints WHERE world = ?",
                                                                      [world])}
    zoned = {r["wp"] for r in db.execute("SELECT wp FROM zones WHERE world = ?", [world])}
    points = [known[wp] for wp in wps if wp in known]
    unmapped = sorted(name for name, pos in known.items() if name not in zoned and
                      any(math.dist(pos, p) <= PLACE_RADIUS for p in points))
    out = {"place": place, "world": world, "people_without_claims": no_claims, "weak_claims": weak,
           "waypoints_in_no_zone": unmapped, "zone_waypoints_missing": sorted(wps - set(known))}
    if hidden:
        out["weak_claims_in_trial_episodes"] = hidden
    return out
