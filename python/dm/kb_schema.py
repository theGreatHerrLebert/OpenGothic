"""Claims of the knowledge base and the checker that keeps them honest (docs/plan-knowledge-base.md §1-§2, A3, A4).

    python3 python/dm/kb_schema.py [claims directory]      # default python/dm/kb_claims

A claim is one assertion: subject, predicate, object, our own one-sentence text, what kind of statement it is
(assertion), whose it is (holder), where it comes from (provenance) and when it holds (valid). check() returns
(errors, warnings) like knowledge.check; errors make a claim file invalid.

The rules that matter most:
- a fact needs line, info, script or placement provenance; an interpretation never makes a fact;
- reported and belief claims name their holder; a report's holder is the one who said it;
- an interpretation's basis may cite keys and fact, reported or belief claims, never a hypothesis or an invention,
  so summaries of summaries cannot become evidence;
- curated claims point at placed objects by world, kind, instance or name and position, never by a dump line number,
  and carry guard identifiers, never raw script guards;
- claim text is our own words: it may not share six words in a row with a spoken line.

The corpus (dm_runtime/mechanics and the place sheets) is needed for existence checks; without it those are skipped
and a warning says so.
"""

import json
import math
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import voices  # noqa: E402

VOCABULARY = json.loads((HERE / "kb_vocabulary.json").read_text(encoding="utf-8"))
EPISODES = json.loads((HERE / "kb_episodes.json").read_text(encoding="utf-8"))["episodes"]
EPISODE_STATUSES = {"trial", "pinned", "dropped"}
CLAIMS_DIR = HERE / "kb_claims"
MECHANICS = voices.RUNTIME_DIR / "mechanics"
PLACES = HERE / "places"
CLAIM_ID = re.compile(r"^c:[a-z0-9_.:-]+$")
REF_KINDS = {"container", "door", "item", "mob"}
REF_TOLERANCE = 50  # cm
SHINGLE = 6
FIELDS = ("id", "subject", "predicate", "object", "text", "assertion", "holder", "provenance", "valid", "status",
          "origin")


class Corpus:
    """What claims may refer to. Built from the dumps by load_corpus(); tests build small ones by hand."""

    def __init__(self, npcs=(), lines=None, infos=(), functions=(), items=(), quests=(), waypoints=None,
                 objects=(), places=None, info_npcs=None):
        self.npcs, self.infos, self.functions = set(npcs), set(infos), set(functions)
        self.info_npcs = dict(info_npcs or {})  # dialogue info or choice → the NPC it belongs to
        self.items, self.quests = set(items), set(quests)
        self.lines = dict(lines or {})
        self.waypoints = waypoints or {}  # world → {name: (x, y, z)}
        self.objects = list(objects)      # world.jsonl rows of placed things
        self.places = places or {}        # place id → set of zone names
        self._shingles = None

    def shingles(self):
        if self._shingles is None:
            self._shingles = set()
            for text in self.lines.values():
                self._shingles |= _shingles(text)
        return self._shingles


def _words(text):
    return re.findall(r"\w+", text.lower())


def _shingles(text):
    tokens = _words(text)
    return {" ".join(tokens[i:i + SHINGLE]) for i in range(len(tokens) - SHINGLE + 1)}


def load_corpus(mechanics=MECHANICS, places=PLACES):
    if not (mechanics / "lines.json").exists():
        return None

    def read(name):
        return json.loads((mechanics / name).read_text(encoding="utf-8"))

    infos, info_npcs = set(), {}

    def walk_choices(node, npc):
        for name, choice in (node.get("choices") or {}).items():
            infos.add(name)
            info_npcs[name] = npc
            walk_choices(choice, npc)
    for info in read("dialogues.json"):
        infos.add(info["id"])
        info_npcs[info["id"]] = info.get("npc")
        walk_choices(info.get("information") or {}, info.get("npc"))
    quests = {v for quest in read("quests.json").values() for v in quest.get("variables", [])}
    waypoints, objects = {}, []
    with open(mechanics / "world.jsonl", encoding="utf-8") as dump:
        for row in map(json.loads, dump):
            if row["kind"] == "waypoint":
                waypoints.setdefault(row["world"].upper(), {})[row["name"].upper()] = (row["x"], row["y"], row["z"])
            elif row["kind"] in ("container", "door", "item", "mob"):
                objects.append(row)
    sheets = {}
    for path in places.glob("*.json"):
        if not path.name.endswith(".relations.json"):
            sheet = json.loads(path.read_text(encoding="utf-8"))
            sheets[sheet["id"]] = set(sheet.get("waypoints", {}))
    return Corpus(npcs=read("npcs.json"), lines=read("lines.json"), infos=infos, functions=read("functions.json"),
                  items=read("items.json"), quests=quests, waypoints=waypoints, objects=objects, places=sheets, info_npcs=info_npcs)


def entity_type(value):
    """'npc', 'faction', … for an entity id, 'ref' for a placed-object reference, 'value' for a literal, else None."""
    if isinstance(value, dict):
        return "value" if set(value) == {"value"} else "ref"
    if not isinstance(value, str) or ":" not in value:
        return None
    return value.split(":", 1)[0]


def entity_issues(value, corpus):
    """Why an entity id or reference is not valid, or [] when it is."""
    kind = entity_type(value)
    if kind is None:
        return [f"'{value}' is not an entity id (type:name) or a reference"]
    if kind == "value":
        return [] if isinstance(value["value"], (str, int, float, bool)) else ["a literal must be a plain value"]
    if kind == "ref":
        return ref_issues(value, corpus)
    if kind in ("placed", "container", "door"):
        return [f"'{value}' names a placed object by dump line; curated claims use a reference with its position"]
    name = value.split(":", 1)[1]
    if kind == "group":
        return [] if name in VOCABULARY["groups"] else [f"group '{name}' is not in kb_vocabulary.json"]
    if kind == "topic":
        return [] if name in VOCABULARY["topics"] else [f"topic '{name}' is not in kb_vocabulary.json"]
    if kind == "faction":
        return [] if re.match(r"^GIL_[A-Z_]+$", name) else [f"faction '{name}' is not a guild constant"]
    if kind not in ("npc", "item", "wp", "place", "zone", "quest"):
        return [f"unknown entity type '{kind}'"]
    if corpus is None:
        return []
    if kind == "npc" and name not in corpus.npcs:
        return [f"NPC '{name}' does not exist"]
    if kind == "item" and name not in corpus.items:
        return [f"item '{name}' does not exist"]
    if kind == "quest" and name not in corpus.quests:
        return [f"quest variable '{name}' does not exist"]
    if kind == "wp":
        world, _, point = name.partition("/")
        if point not in corpus.waypoints.get(world, {}):
            return [f"waypoint '{name}' does not exist (world/NAME, world as in the dump, e.g. NEWWORLD.ZEN)"]
    if kind == "place" and name not in corpus.places:
        return [f"place '{name}' has no place sheet"]
    if kind == "zone":
        place, _, zone = name.partition("/")
        if zone not in corpus.places.get(place, set()):
            return [f"zone '{name}' is not a zone of a place sheet"]
    return []


def ref_issues(ref, corpus):
    """A placed object is named by world, kind, instance or name, and position; exactly one must match (A3)."""
    issues = []
    if ref.get("kind") not in REF_KINDS:
        issues.append(f"reference kind must be one of {sorted(REF_KINDS)}")
    pos = ref.get("pos")
    if not (isinstance(pos, list) and len(pos) == 3 and all(isinstance(c, (int, float)) for c in pos)):
        issues.append("reference needs pos [x, y, z] in cm")
    if not ref.get("world", "").endswith(".ZEN"):
        issues.append("reference needs the world as in the dump, e.g. NEWWORLD.ZEN")
    if issues or corpus is None:
        return issues
    matches = [o for o in corpus.objects
               if o["world"].upper() == ref["world"] and o["kind"] == ref["kind"]
               and (not ref.get("instance") or (o.get("instance") or "").upper() == ref["instance"].upper())
               and (not ref.get("name") or (o.get("name") or "").upper() == ref["name"].upper())
               and math.dist((o["x"], o["y"], o["z"]), pos) <= REF_TOLERANCE]
    if len(matches) != 1:
        return [f"reference matches {len(matches)} objects within {REF_TOLERANCE} cm, not one"]
    return []


HERO_VOICE = "15"
LINE_KEY = re.compile(r"^(.+)_(\d\d)_\d+$")


def line_speaker(key, corpus):
    """Who speaks a dialogue line, from its key: the info it belongs to names the NPC, and voice 15 is the hero.
    None when the key is no dialogue line (ambient lines, svm) or the corpus is missing."""
    match = LINE_KEY.match(key)
    if corpus is None or not match or match[1] not in corpus.info_npcs:
        return None
    if match[2] == HERO_VOICE:
        return "npc:PC_HERO"
    npc = corpus.info_npcs[match[1]]
    return f"npc:{npc}" if npc else None


def _provenance_issues(entry, claim, by_id, corpus):
    kind = entry.get("kind")
    if kind not in VOCABULARY["provenance_kinds"]:
        return [f"provenance kind '{kind}' is unknown"]
    issues = []
    if kind == "line":
        if not entry.get("key"):
            issues.append("a line needs its key")
        elif corpus is not None and entry["key"] not in corpus.lines:
            issues.append(f"line key '{entry['key']}' does not exist")
        if entity_type(entry.get("speaker")) != "npc":
            issues.append("a line names its speaker, an npc:")
        else:
            issues += entity_issues(entry["speaker"], corpus)
            expected = line_speaker(entry.get("key") or "", corpus)
            if expected and entry["speaker"] != expected:
                issues.append(f"line '{entry['key']}' is spoken by {expected}, not {entry['speaker']}")
    elif kind == "info":
        if not entry.get("id"):
            issues.append("an info entry needs the dialogue info's id")
        elif corpus is not None and entry["id"] not in corpus.infos:
            issues.append(f"dialogue info '{entry['id']}' does not exist")
    elif kind == "script":
        if not entry.get("function"):
            issues.append("a script entry needs the function's name")
        elif corpus is not None and entry["function"] not in corpus.functions:
            issues.append(f"script function '{entry['function']}' does not exist")
    elif kind == "placement":
        issues += ref_issues(entry.get("ref") or {}, corpus)
    elif kind == "interpretation":
        basis = entry.get("basis") or []
        if not basis:
            issues.append("an interpretation must list its basis")
        for item in basis:
            if item.startswith("c:"):
                cited = by_id.get(item)
                if cited is None:
                    issues.append(f"basis '{item}' is not a known claim")
                elif cited["assertion"] in ("hypothesis", "invention"):
                    issues.append(f"basis '{item}' is a {cited['assertion']}: interpretations may not rest on them")
            elif corpus is not None and item not in corpus.lines and item not in corpus.infos:
                issues.append(f"basis key '{item}' does not exist")
    elif kind == "outside":
        if entry.get("basis"):
            issues.append("outside lore has no basis in the corpus; leave basis empty")
    elif kind == "play":
        missing = [f for f in ("story", "node", "save") if not entry.get(f)]
        if missing:
            issues.append(f"a play entry names its {', '.join(missing)}")
    return issues


def _valid_issues(valid):
    if valid is None:
        return []
    if not isinstance(valid, dict):
        return ["valid must be an object or null"]
    issues = []
    world = valid.get("world")
    if world is not None and not str(world).endswith(".ZEN"):
        issues.append("valid.world must be a world as in the dump, e.g. NEWWORLD.ZEN")
    chapters = valid.get("chapters")
    if chapters is not None and not (isinstance(chapters, list) and len(chapters) == 2
                                     and 1 <= chapters[0] <= chapters[1] <= 6):
        issues.append("valid.chapters must be [first, last] within 1-6")
    for window in valid.get("hours") or []:
        if not (isinstance(window, list) and len(window) == 2 and all(0 <= m < 1440 for m in window)):
            issues.append("valid.hours are [from, to] windows in minutes 0-1439")
    conditions = valid.get("conditions") or {}
    if "raw" in conditions:
        issues.append("raw script guards stay in dm_runtime; claims carry guard_refs and checks")
    return issues


def check(claims, corpus=None, curated=True, episodes=None):
    """(errors, warnings) for a list of claims. curated=False for claims the build derives (they may use
    derived_only predicates)."""
    errors, warnings = [], []
    episodes = EPISODES if episodes is None else episodes
    for name, episode in episodes.items():
        if episode.get("status") not in EPISODE_STATUSES:
            errors.append(f"episode {name}: status must be one of {sorted(EPISODE_STATUSES)}")
    if corpus is None:
        warnings.append("no corpus: ids, keys and references were not checked against the game")
    by_id = {}
    for claim in claims:
        if claim.get("id") in by_id:
            errors.append(f"{claim.get('id')}: id used twice")
        by_id[claim.get("id")] = claim
    for claim in claims:
        name = claim.get("id", "?")

        def err(message):
            errors.append(f"{name}: {message}")
        missing = [f for f in FIELDS if f not in claim]
        if missing:
            err(f"missing {', '.join(missing)}")
            continue
        if not CLAIM_ID.match(name):
            err("id must look like c:lower_case.words")
        predicate = VOCABULARY["predicates"].get(claim["predicate"])
        if predicate is None:
            err(f"predicate '{claim['predicate']}' is not in kb_vocabulary.json")
        elif curated and predicate.get("derived_only"):
            err(f"'{claim['predicate']}' is only made by the build from the scripts, never by hand")
        for role in ("subject", "object"):
            for issue in entity_issues(claim[role], corpus):
                err(f"{role}: {issue}")
            if predicate and entity_type(claim[role]) not in predicate[role]:
                err(f"{role} of '{claim['predicate']}' must be {' or '.join(predicate[role])}")
        assertion = claim["assertion"]
        if assertion not in VOCABULARY["assertions"]:
            err(f"assertion '{assertion}' is unknown")
            continue
        holder = claim["holder"]
        if assertion in ("reported", "belief"):
            if entity_type(holder) != "npc":
                err(f"a {assertion} claim names its holder, an npc:")
            else:
                for issue in entity_issues(holder, corpus):
                    err(f"holder: {issue}")
        elif holder is not None:
            err(f"a {assertion} claim has no holder (only reported and belief do)")
        provenance = claim["provenance"]
        if not isinstance(provenance, list):
            err("provenance must be a list")
            continue
        for entry in provenance:
            for issue in _provenance_issues(entry, claim, by_id, corpus):
                err(f"provenance: {issue}")
        kinds = {entry.get("kind") for entry in provenance}
        if assertion == "fact" and not kinds & set(VOCABULARY["fact_provenance"]):
            err("a fact needs line, info, script or placement provenance; an interpretation never makes one")
        if assertion == "reported":
            speakers = {entry.get("speaker") for entry in provenance if entry.get("kind") == "line"}
            if "line" not in kinds:
                err("a report needs the line that reports it")
            elif holder not in speakers:
                err("a report's holder is the one who says the line")
        if assertion == "hypothesis" and not kinds & {"interpretation", "outside"}:
            err("a hypothesis says what it is read from: interpretation or outside provenance")
        if assertion == "established" and "play" not in kinds:
            err("an established claim says which play settled it (play provenance)")
        if assertion != "established" and assertion != "reported" and "play" in kinds:
            err("play settles reports and established claims, never facts, beliefs or hypotheses")
        for flag in ("negated", "binding"):
            if flag in claim and not isinstance(claim[flag], bool):
                err(f"{flag} is true or false")
        if claim.get("binding") and "play" not in kinds:
            err("only claims settled in play are binding")
        episode = claim.get("episode")
        if assertion == "invention" and not episode:
            err("an invention belongs to an episode, where we try it out before pinning it down")
        if episode is not None:
            if episode not in episodes:
                err(f"episode '{episode}' is not in kb_episodes.json")
            elif episodes[episode].get("status") == "dropped" and claim["status"] != "retracted":
                err(f"episode '{episode}' was dropped: its claims are retracted")
        if assertion == "invention" and kinds & set(VOCABULARY["fact_provenance"]) - {"placement"}:
            warnings.append(f"{name}: an invention cites game keys; check it is not really a fact or a report")
        if claim.get("contradicts") and claim["contradicts"] not in by_id:
            err(f"contradicts '{claim['contradicts']}', which is not a known claim")
        for issue in _valid_issues(claim["valid"]):
            err(issue)
        if claim["status"] not in VOCABULARY["statuses"]:
            err(f"status '{claim['status']}' is unknown")
        text = claim["text"]
        if not isinstance(text, str) or not text.strip():
            err("text is empty")
        else:
            if len(re.findall(r"[.!?](?:\s+[A-ZÄÖÜ]|$)", text.strip())) > 1:
                err("text is one sentence")
            if corpus is not None and _shingles(text) & corpus.shingles():
                err(f"text shares {SHINGLE} words in a row with a spoken line: our own words only")
    return errors, warnings


def load_claims(directory=CLAIMS_DIR):
    claims = []
    for path in sorted(pathlib.Path(directory).glob("*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                claim = json.loads(line)
                claim.setdefault("origin", f"{path.name}:{number}")
                claims.append(claim)
    return claims


if __name__ == "__main__":
    directory = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else CLAIMS_DIR
    errors, warnings = check(load_claims(directory), load_corpus())
    for warning in warnings:
        print("warning:", warning)
    for error in errors:
        print("error:", error)
    print(f"{len(errors)} errors, {len(warnings)} warnings")
    sys.exit(1 if errors else 0)
