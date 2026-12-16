"""Where people go, as a history of routine events read from the game's scripts (docs/plan-knowledge-base.md, A1/A2).

    python3 python/dm/routines.py [NPC_INSTANCE ...]

map_data.py gives each person one routine per chapter. That is too sure of itself: a chapter script may switch a
routine only for a fire mage hero, a dialogue may switch it whenever the player asks, a world trigger may switch it
when the player walks into a cave. Here every such switch is an event with its source (startup, chapter, dialogue,
choice, function, trigger), the call path that leads to it and whether a guard stands in front of it. A query for a
world, chapter and minute then answers in groups: holds, default (with the events that may have changed it), possible,
unknown, not_applicable.

Reads the decompiled dumps in dm_runtime/mechanics (functions.json, dialogues.json, world.jsonl) and, for each person's
start routine, number and short alias, the instances in GOTHIC.DAT (dm_runtime/settings.json "game"). Raw guards stay
in what this returns at runtime; anything written to the repository carries only guard_refs (identifiers).
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import voices  # noqa: E402

MECHANICS = voices.RUNTIME_DIR / "mechanics"
WORLD_SCRIPTS = {  # world → its startup script and the prefix of the scripts run on entering it in each chapter
    "NEWWORLD.ZEN": ("STARTUP_NEWWORLD", "B_ENTER_NEWWORLD_KAPITEL_"),
    "OLDWORLD.ZEN": ("STARTUP_OLDWORLD", "B_ENTER_OLDWORLD_KAPITEL_"),
    "ADDONWORLD.ZEN": ("STARTUP_ADDONWORLD", "B_ENTER_ADDONWORLD_KAPITEL_"),
    "DRAGONISLAND.ZEN": ("STARTUP_DRAGONISLAND", None),
}
CHAPTERS = range(1, 7)
ROUTINE_OPS = {"B_STARTOTHERROUTINE", "NPC_EXCHANGEROUTINE"}
REMOVE_OPS = {"B_REMOVENPC", "B_KILLNPC"}
INSERT_OP = "WLD_INSERTNPC"
OPS = ROUTINE_OPS | REMOVE_OPS | {INSERT_OP}
CALL = re.compile(r"^([A-Z0-9_]+)\((.*)\)$", re.S)
LOCAL_NPC = re.compile(r"^([A-Z0-9_]+)\.([A-Z0-9_]+) = HLP_GETNPC\(([A-Z0-9_.]+)\)$")
PARAM = re.compile(r"^([A-Z0-9_]+)\.([A-Z0-9_]+) = \?$")
ONCE = re.compile(r"^\(?ENTER[A-Z]*_KAPITEL\d+ == FALSE\)?$")  # "run this chapter block once" is no condition
TA = re.compile(r'^(TA_[A-Z0-9_]+)\((\d+), (\d+), (\d+), (\d+), "([^"]+)"\)$')
IDENT = re.compile(r"[A-Z_][A-Z0-9_]*(?:\.[A-Z_][A-Z0-9_]*)?")
NOT_REFS = {"TRUE", "FALSE", "SELF", "OTHER", "NULL"}
MAX_DEPTH = 12
DEBUG_NPCS = {"SH", "SH_OLDWORLD"}  # the developers' StoryHelper: chapter-skip cheats no player meets


def split_args(text):
    """Top-level arguments of a call, respecting quotes and brackets."""
    args, depth, quoted, start = [], 0, False, 0
    for i, ch in enumerate(text):
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in "([":
            depth += 1
        elif not quoted and ch in ")]":
            depth -= 1
        elif not quoted and ch == "," and depth == 0:
            args.append(text[start:i].strip())
            start = i + 1
    if text.strip():
        args.append(text[start:].strip())
    return args


def params_of(name, body):
    """A script function's parameters in call order (the decompiler lists them last first)."""
    found = []
    for record in body:
        match = PARAM.match(record.get("set", ""))
        if not match or match[1] != name:
            break
        found.append(match[2])
    return list(reversed(found))


def bind(text, name, binding):
    for param, value in binding.items():
        text = text.replace(f"{name}.{param}", value)
    return text


def meaningful(guards):
    return [g for g in guards if not ONCE.match(g)]


def events_from(bodies, entry, chapter=None, kind="chapter", world=None, self_npc=None, source=None):
    """Every routine, insert and remove operation reachable from one body, with the guards and call path in front of
    it. A function reached twice through different guards gives two events: cycles are tracked per path."""
    source = source or {"kind": kind, "id": entry}
    out = []

    def walk(name, records, guards, path, binding):
        if len(path) > MAX_DEPTH:
            return
        binding = dict(binding)
        for record in records:
            local = LOCAL_NPC.match(record.get("set", ""))
            if local and local[1] == name:  # FN.VAR = HLP_GETNPC(INSTANCE): a local name for a person
                binding[local[2]] = bind(local[3], name, binding)
                continue
            text = bind(record.get("do", ""), name, binding) if binding else record.get("do", "")
            match = CALL.match(text)
            if not match:
                continue
            callee, args = match[1], split_args(match[2])
            here = guards + [bind(g, name, binding) for g in record.get("if", [])]
            if callee in OPS:
                out.append({"op": callee, "args": args, "guards": here, "path": list(path), "source": source,
                            "chapter": chapter, "world": world, "self": self_npc})
            elif callee in bodies and callee not in path and not is_root_script(callee):
                body = bodies[callee]
                params = params_of(callee, body)
                walk(callee, body, here, path + [callee], dict(zip(params, args)))

    walk(entry, bodies.get(entry, []), [], [entry], {})
    return [normalize(e) for e in out]


def normalize(event):
    """An event as stored: who it is about is resolved later; routine names in upper case."""
    op, args = event.pop("op"), event.pop("args")
    if op in ROUTINE_OPS:
        event.update(op="routine", subject=args[0] if args else "?",
                     routine=args[1].strip('"').upper() if len(args) > 1 else "?")
    elif op in REMOVE_OPS:
        event.update(op="remove", subject=args[0] if args else "?")
    else:
        event.update(op="insert", subject=args[0] if args else "?", wp=args[1].strip('"').upper() if len(args) > 1 else "?")
    event["guards"] = meaningful(event["guards"])
    event["guarded"] = bool(event["guards"])
    return event


def is_root_script(name):
    return any(name == startup or (prefix and name.startswith(prefix)) for startup, prefix in WORLD_SCRIPTS.values())


def choice_bodies(node, out):
    for name, choice in (node.get("choices") or {}).items():
        out.append((name, choice.get("effects", [])))
        choice_bodies(choice, out)
    return out


def guard_refs(guards, functions):
    """The identifiers a guard reads, without engine functions, keywords and the like: safe to keep in git."""
    refs = []
    for guard in guards:
        for match in IDENT.finditer(re.sub(r'"[^"]*"', "", guard)):
            token, after = match[0], guard[match.end():match.end() + 1]
            if token in NOT_REFS or token.startswith(("LOG_", "AIV_")) or (after == "(" and token not in functions):
                continue
            if token not in refs:
                refs.append(token)
    return refs


def collapse_guard_pairs(events):
    """The same operation in both branches of an if/else is no condition: X and !X around it cancel. Only neighbours
    merge (events of one person, in script order): with another switch between them the order would matter."""
    kept = []
    for event in events:
        last = kept[-1] if kept else None
        if last and _same_op(last, event) and last["guards"] and event["guards"] and \
                last["guards"][:-1] == event["guards"][:-1] and \
                (last["guards"][-1] == "!" + event["guards"][-1] or event["guards"][-1] == "!" + last["guards"][-1]):
            kept[-1] = dict(last, guards=last["guards"][:-1], guarded=bool(last["guards"][:-1]))
        else:
            kept.append(event)
    return kept


def _same_op(a, b):
    keys = ("op", "npc", "routine", "wp", "chapter", "world")
    return all(a.get(k) == b.get(k) for k in keys) and a["source"] == b["source"] and a["path"] == b["path"]


def load_instances(game=None, program=None):
    """Every NPC instance (people and creatures) with its number and start routine, and the short aliases scripts use,
    read from GOTHIC.DAT. Creatures have no routine but can be inserted, more than once."""
    import depmap as dm
    import map_data
    import quest_mine as qm
    if program is None:
        if game is None:
            game = json.loads((voices.RUNTIME_DIR / "settings.json").read_text(encoding="utf-8"))["game"]
        program = qm.Program((pathlib.Path(game) / "_work/Data/Scripts/_compiled/GOTHIC.DAT").read_bytes())
    npcs = {}
    for symbol in program.symbols:
        if symbol["kind"] != dm.T_INSTANCE or not symbol["address"] or \
                dm.root_class(program.symbols, symbol) != "C_NPC":
            continue
        fields = {}
        for record in program.run(symbol):
            match = re.match(r"^C_NPC\.(NAME|GUILD|ID|DAILY_ROUTINE) = (.+)$", record.get("set", ""))
            if match:
                fields[match[1].lower()] = match[2].strip('"')
        routine_number = re.search(r"_(\d+)$", fields.get("daily_routine", ""))
        if routine_number and not fields.get("id", "").isdigit():
            fields["id"] = routine_number[1]  # the decompiler prints a number equal to a symbol index as its name
        npcs[symbol["name"]] = fields
    return npcs, map_data.read_aliases(program)


def extract(functions, dialogues, npcs, aliases, waypoints=None):
    """{instance: {"id", "start", "routines", "events", "insertions"}} for every person with a daily routine."""
    def instance_of(name, self_npc):
        name = name.strip()
        if name == "SELF" and self_npc:
            return self_npc
        name = aliases.get(name, name)
        return name if name in npcs else None

    raw = []
    for world, (startup, prefix) in WORLD_SCRIPTS.items():
        raw += events_from(functions, startup, chapter=1, kind="startup", world=world)
        for chapter in CHAPTERS if prefix else ():
            raw += events_from(functions, f"{prefix}{chapter}", chapter=chapter, kind="chapter", world=world)
    for info in dialogues:
        effects = (info.get("information") or {}).get("effects", [])
        bodies = dict(functions, **{info["id"]: effects})
        raw += events_from(bodies, info["id"], kind="dialogue", self_npc=info.get("npc"))
        for choice, records in choice_bodies(info.get("information") or {}, []):
            bodies = dict(functions, **{choice: records})
            raw += events_from(bodies, choice, self_npc=info.get("npc"),
                               source={"kind": "choice", "id": info["id"], "choice": choice})
    called = set()
    for name, body in functions.items():
        for record in body if isinstance(body, list) else []:
            match = CALL.match(record.get("do", ""))
            if match:
                called.add(match[1])
    for info in dialogues:  # dialogue bodies call functions too
        for _, records in [(None, (info.get("information") or {}).get("effects", []))] + \
                choice_bodies(info.get("information") or {}, []):
            for record in records:
                match = CALL.match(record.get("do", ""))
                if match:
                    called.add(match[1])
    for name, body in functions.items():  # uncalled functions are started by the world: triggers, states, items
        if name in called or is_root_script(name) or name.startswith(("RTN_", "DIA_", "B_ENTER_")) or name in OPS:
            continue
        raw += events_from(functions, name, kind="trigger")

    people = {}
    for instance, fields in npcs.items():
        number = fields.get("id", "")
        start = fields.get("daily_routine", "").upper()
        own = {n[len("RTN_"):-len(number) - 1]: functions[n] for n in functions
               if number and n.startswith("RTN_") and n.endswith(f"_{number}")}
        people[instance] = {"id": number, "start": start[len("RTN_"):-len(number) - 1] if start.startswith("RTN_") else start,
                            "routines": {name: schedule(body, waypoints) for name, body in own.items()},
                            "events": [], "insertions": []}
    debug = {info["id"] for info in dialogues if info.get("npc") in DEBUG_NPCS}
    for event in raw:
        if event["source"]["id"] in debug:
            event["debug"] = True
        npc = instance_of(event.pop("subject"), event.pop("self"))
        if not npc:
            continue
        event["npc"] = npc
        if event["op"] == "insert":
            people[npc]["insertions"].append(event)
        else:
            people[npc]["events"].append(event)
    for person in people.values():
        person["events"] = _mark_exclusive(collapse_guard_pairs(person["events"]))
        for event in person["events"] + person["insertions"]:
            event["guard_refs"] = guard_refs(event["guards"], functions)
            if event["op"] == "routine" and event["routine"] not in person["routines"] and event["routine"] != "TOT":
                event["dangling"] = True  # the script switches to a routine nobody wrote
        person["insertions"] = sorted(person["insertions"], key=lambda e: (e["chapter"] or 99))
    return people


def _mark_exclusive(events):
    for a in events:
        rivals = [b.get("routine") for b in events if b is not a and b["source"] == a["source"] and b["op"] == a["op"]
                  and b.get("routine") != a.get("routine") and a["guards"] and b["guards"]
                  and a["guards"][:-1] == b["guards"][:-1] and ("!" + a["guards"][-1] == b["guards"][-1]
                                                               or "!" + b["guards"][-1] == a["guards"][-1])]
        if rivals:
            a["exclusive_with"] = rivals
    return events


def schedule(records, waypoints=None):
    entries = []
    for record in records:
        match = TA.match(record.get("do", ""))
        if match:
            activity, h1, m1, h2, m2, wp = match.groups()
            entries.append({"activity": activity, "from": int(h1) * 60 + int(m1), "to": int(h2) * 60 + int(m2),
                            "wp": wp.upper()})
    return entries


def active(entry, minute):
    start, end = entry["from"], entry["to"]
    if start == end:
        return True
    return start <= minute < end if start < end else (minute >= start or minute < end)


def where(person, routine, minute):
    if minute is None:  # no time of day: no single place (the caller widens to every entry)
        return None
    for entry in person["routines"].get(routine, []):
        if active(entry, minute):
            return entry["wp"]
    return None


def query(data, npc, world, chapter, minute):
    """Where one person's routine puts them, as one of the groups in the plan (A2)."""
    person = data[npc]
    ins = [i for i in person["insertions"] if i["world"] in (world, None) and (i["chapter"] or 1) <= chapter]
    if not ins:
        return {"group": "not_applicable", "why": "never inserted in this world by this chapter"}
    sure = [i for i in ins if not i["guarded"] and i["world"] == world]
    bodies = [{"wp": i["wp"], "chapter": i["chapter"], "source": i["source"]["id"],
               "group": "holds" if not i["guarded"] and i["world"] == world else "unknown"} for i in ins]
    if not person["start"]:  # a creature: no routine, each inserted body stays where it was put
        return {"group": "holds" if sure else "unknown", "routine": None, "wp": None, "bodies": bodies,
                "unless": [e for e in person["events"] if e["op"] == "remove" and not e.get("debug")], "possible": {}}
    routine, unless = person["start"], []
    chapter_events = sorted((e for e in person["events"] if e["source"]["kind"] in ("startup", "chapter")
                             and e["world"] == world and (e["chapter"] or 1) <= chapter), key=lambda e: e["chapter"])
    for event in chapter_events:
        if event["guarded"]:
            unless.append(event)
        elif event["op"] == "remove":
            return {"group": "not_applicable", "why": f"removed by {event['source']['id']}"}
        else:
            routine, unless = event["routine"], []  # a sure switch ends what earlier guarded ones might have done
    for event in person["events"]:
        if event["source"]["kind"] in ("startup", "chapter") or event.get("debug"):
            continue
        if event["op"] == "remove" or event.get("routine") != routine:
            unless.append(event)
    if not sure:
        return {"group": "unknown", "why": "inserted only under a condition", "routine": routine,
                "wp": where(person, routine, minute), "unless": unless, "bodies": bodies}
    possible = {}
    for event in unless:
        if event["op"] == "routine" and event["routine"] != routine:
            possible[event["routine"]] = where(person, event["routine"], minute)
    group = "default" if unless else "holds"
    return {"group": group, "routine": routine, "wp": where(person, routine, minute), "unless": unless,
            "possible": possible, "bodies": bodies}


def extract_from_dumps(mechanics=MECHANICS, game=None, program=None):
    functions = json.loads((mechanics / "functions.json").read_text(encoding="utf-8"))
    dialogues = json.loads((mechanics / "dialogues.json").read_text(encoding="utf-8"))
    npcs, aliases = load_instances(game, program)
    return extract(functions, dialogues, npcs, aliases)


if __name__ == "__main__":
    data = extract_from_dumps()
    for name in sys.argv[1:] or ["BAU_970_ORLAN"]:
        person = data[name]
        print(name, "start", person["start"], "routines", sorted(person["routines"]))
        for event in person["events"]:
            print("  ", event["op"], event.get("routine", ""), event["source"], "path", event["path"],
                  "guarded" if event["guarded"] else "", event["guard_refs"])
        for insertion in person["insertions"]:
            print("   insert", insertion["world"], insertion["wp"], insertion["chapter"], insertion["guarded"])
