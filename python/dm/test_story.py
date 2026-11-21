"""Story and dialogue graph tests against a fake game. Run: python3 python/dm/test_story.py"""

import pathlib
import sys
import tempfile
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


class Npc:
    dead = False
    count = 0

    def __init__(self, instance):
        self.instance = instance
        Npc.count += 1
        self.id = Npc.count   # each NPC object its own, as the game's world index tells them apart


class Handle:
    def __init__(self, world, key):
        self.world, self.key = world, key

    def remove(self):
        self.world.placed.remove(self.key)


class World:
    day, time, generation = 1, (20, 0), 1

    def __init__(self):
        self.npcs = {"NOV_A": Npc("NOV_A"), "NOV_B": Npc("NOV_B"), "PARLAN": Npc("PARLAN")}
        self.placed = []
        self.fail_place = None

    def take_perceptions(self):
        taken, self.perceived = getattr(self, "perceived", []), []
        return taken

    def instance_kind(self, name):
        name = name.upper()
        if name in ("NOV_A", "NOV_B", "PARLAN", "GHOST"):
            return "npc"
        return "item" if name.startswith("IT") else None

    def has_waypoint(self, name):
        return name.startswith("WP_")

    def find_npc(self, name):
        return self.npcs.get(name.upper())

    def remove_npc(self, npc):
        if self.fail_place == "remove":
            raise RuntimeError("engine refused")
        del self.npcs[npc.instance]

    def spawn(self, instance):
        npc = Npc(instance.upper())
        npc.set_position = lambda *p: setattr(npc, "at", p)
        npc.stand_here = lambda: None
        self.npcs[instance.upper()] = npc
        return npc

    def place_item(self, instance, waypoint, count=1, position=None):
        self.placed.append((instance, waypoint))
        return Handle(self, (instance, waypoint))


class Dialog:
    def __init__(self):
        self.bound = []
        self.reset()

    def reset(self):
        self.who, self.opened, self.open, self.lines = None, False, False, []
        self.choices, self.selection, self.is_busy = [], None, False
        self.topics, self.chosen_topic, self.ended_topics = {}, None, 0

    def set_topics(self, npc, topics): self.topics[npc.instance] = list(topics)

    def take_topic(self):
        value, self.chosen_topic = self.chosen_topic, None
        return value

    def end_topic(self):
        self.ended_topics += 1
        return True

    def bind(self, npc): self.bound.append(npc.instance)
    def unbind(self, npc=None): self.bound.remove(npc.instance)
    def partner(self): return self.who
    def is_open(self): return self.open
    def busy(self): return self.is_busy
    def set_choices(self, c): self.choices = c
    def close(self): self.open, self.who = False, None

    def just_opened(self):
        value, self.opened = self.opened, False
        return value

    def say(self, text, **kw):
        self.lines.append(text)
        return True

    def poll_selection(self):
        value, self.selection = self.selection, None
        return value


fake = types.ModuleType("gothic")
fake.world, fake.dialog = World(), Dialog()
fake.player = types.SimpleNamespace(position=(0, 0, 0), busy=False, guild=0)
fake.daedalus = types.SimpleNamespace(get=lambda name, i=0: -1)
sys.modules["gothic"] = fake

from dm import graph as graphs  # noqa: E402
from dm import story as st  # noqa: E402

st.SAVES_DIR = pathlib.Path(tempfile.mkdtemp())
st.SAFE_TO_REMOVE.add("NOV_A")
st.ATTACHABLE.update(["NOV_A", "NOV_B", "GHOST"])

GOOD = {"start": "a", "nodes": {
    "a": {"line": "Hallo.", "sets": "met", "choices": [
        {"text": "Mehr", "goto": "b"}, {"text": "Tschüss", "ends": True}]},
    "b": {"line": "Größe.", "choices": [{"text": "Zurück", "goto": "a"}]}}}


def test_conditional_choices():
    graph = {"start": "a", "nodes": {"a": {"line": "Hallo.", "choices": [
        {"text": "Wissend", "requires": ["known"], "ends": True},
        {"text": "Unwissend", "unless": "known", "ends": True},
        {"text": "Tschüss", "ends": True}]}}}
    assert graphs.validate(graph) is None
    bad = {"start": "a", "nodes": {"a": {"line": "x", "choices": [
        {"text": "y", "requires": ["k"], "ends": True}]}}}
    assert "only conditional" in graphs.validate(bad)

    flags = {}
    fake.dialog.reset()
    d = fake.dialog
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None, lambda: flags)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(3):
        player.on_tick()
    assert d.choices == ["Unwissend", "Tschüss"]
    flags["known"] = True
    d.reset()
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(3):
        player.on_tick()
    assert d.choices == ["Wissend", "Tschüss"]
    d.selection = 0
    for _ in range(4):
        player.on_tick()
    assert d.lines[-1] == "Wissend"


def test_gamble():
    # A choice decided by chance when it is chosen: won and lost both lead somewhere, and both count as reachable.
    graph = {"start": "a", "nodes": {
        "a": {"line": "Würfeln?", "choices": [{"text": "Los.", "goto": "won", "repeat": True,
                                                 "chance": {"percent": 40, "else": "lost"}},
                                                {"text": "Nein.", "ends": True}]},
        "won": {"line": "Gewonnen.", "returns": "a", "choices": []},
        "lost": {"line": "Verloren.", "returns": "a", "choices": []}}}
    assert graphs.validate(graph) is None
    bad = {"start": "a", "nodes": {"a": {"line": "x", "choices": [
        {"text": "y", "goto": "a", "chance": {"percent": 100, "else": "a"}}, {"text": "z", "ends": True}]}}}
    assert "percent" in graphs.validate(bad)
    nowhere = {"start": "a", "nodes": {"a": {"line": "x", "choices": [
        {"text": "y", "goto": "a", "chance": {"percent": 50, "else": "q"}}, {"text": "z", "ends": True}]}}}
    assert "else" in graphs.validate(nowhere)
    original = graphs.random.random
    for roll, heard in ((0.1, "Gewonnen."), (0.9, "Verloren.")):
        graphs.random.random = lambda: roll
        d = fake.dialog
        d.reset()
        player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None)
        d.who, d.opened, d.open = Npc("NOV_B"), True, True
        for _ in range(3):
            player.on_tick()
        d.selection = 0
        for _ in range(6):
            player.on_tick()
        assert heard in d.lines, (roll, d.lines)
    graphs.random.random = original
    # Dice for all to see: the eyes match the outcome, and a loaded throw always wins.
    for _ in range(50):
        mine, theirs = graphs.dice_eyes(True)
        assert mine > theirs
        mine, theirs = graphs.dice_eyes(False)
        assert mine <= theirs
        assert graphs.dice_eyes(True, 6)[0] == 6 and graphs.dice_eyes(True, 6)[1] < 6
    thrown = {"start": "a", "nodes": {
        "a": {"line": "Würfeln?", "choices": [{"text": "Mit meinem Glückswürfel.", "goto": "won", "dice": {"hero": 6}},
                                               {"text": "Nein.", "ends": True}]},
        "won": {"line": "Schon wieder eine Sechs?", "returns": "a", "choices": []}}}
    assert graphs.validate(thrown) is None
    assert "1 to 6" in graphs.validate({"start": "a", "nodes": {"a": {"line": "x", "choices": [
        {"text": "y", "goto": "a", "dice": {"hero": 7}}, {"text": "z", "ends": True}]}}})
    shown = []
    fake.print_screen = lambda text, x=-1, y=-1, **kw: shown.append(text)
    seconds, graphs.DICE_SECONDS = graphs.DICE_SECONDS, 0
    d = fake.dialog
    d.reset()
    player = graphs.Player(lambda: {"NOV_B": thrown}, lambda n: None)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(3):
        player.on_tick()
    d.selection = 0
    for _ in range(8):
        player.on_tick()
    graphs.DICE_SECONDS = seconds
    del fake.print_screen
    assert shown and shown[0].startswith("Du: 6") and "Schon wieder eine Sechs?" in d.lines, (shown, d.lines)


def test_returns_to_menu():
    graph = {"start": "a", "nodes": {
        "a": {"line": "Menü.", "choices": [{"text": "Frage", "goto": "b"}, {"text": "Tschüss", "ends": True}]},
        "b": {"line": "Antwort.", "returns": "a", "choices": []}}}
    assert graphs.validate(graph) is None
    assert "returns nowhere" in graphs.validate({"start": "a", "nodes": {"a": {"line": "x", "returns": "z", "choices": []}}})
    d = fake.dialog
    d.reset()
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(3):
        player.on_tick()
    d.selection = 0
    for _ in range(7):
        player.on_tick()
    assert d.lines == ["Menü.", "Frage", "Antwort."], d.lines
    assert d.choices == ["Frage", "Tschüss"]
    # A line that leads back to the menu is still said; only "Zurück." is not.
    back = {"start": "a", "nodes": {
        "a": {"line": "Menü.", "choices": [{"text": "Frage", "goto": "b"}, {"text": "Tschüss", "ends": True}]},
        "b": {"line": "Antwort.", "choices": [{"text": "Verstehe.", "goto": "a"}, {"text": "Zurück.", "goto": "a"}]}}}
    for pick, said in ((0, "Verstehe."), (1, None)):
        d.reset()
        player = graphs.Player(lambda: {"NOV_B": back}, lambda n: None)
        d.who, d.opened, d.open = Npc("NOV_B"), True, True
        for _ in range(3):
            player.on_tick()
        d.selection = 0
        for _ in range(6):
            player.on_tick()
        d.selection = pick
        for _ in range(6):
            player.on_tick()
        assert (said in d.lines) if said else ("Zurück." not in d.lines), (pick, d.lines)


def test_handed_over_but_nothing_to_play():
    # The game handed a conversation over (a trip) and the special dialogue broke or no longer applies: it is closed,
    # never left open and empty.
    d = fake.dialog
    d.reset()
    def broken(npc):
        raise TypeError("a bug")
    player = graphs.Player(lambda: {}, lambda n: None, get_special=broken)
    d.who, d.opened, d.open = Npc("VALENTINO"), True, True
    player.on_tick()
    assert not d.open and player.stage == "idle"


def test_owed_aftercare_survives_a_save():
    # The talk Abuyin owes is kept in the story's log, so a save and load (a restart) keeps it.
    import importlib
    trip = importlib.import_module("dm.trip")
    s = st.Story()
    s.player_flag("trip:aftercare:north")
    s.save("slot_aftercare")
    t = st.Story()
    t.load("slot_aftercare")
    assert t.state["flags"].get("trip:aftercare:north")
    real = st._story
    st._story = t
    try:
        assert trip._pending_aftercare() == "north"
    finally:
        st._story = real


def test_topic_while_he_smokes():
    # A topic open only while he smokes stays in the menu once he talks (the talk state replaces his smoking), and
    # can be chosen then; his other conditions still count.
    s = st.Story()
    s.state.setdefault("topics", {})["t"] = {"npc": "NOV_B", "title": "Feierabend?", "graph": {}, "requires": [], "unless": ["told"],
                              "checks": [{"type": "npc_state", "npc": "NOV_B", "state": "ZS_SMOKE_WATERPIPE"}]}
    smoking = {"on": True}
    real = st.checks.all_hold
    st.checks.all_hold = lambda cs: all(not (c.get("type") == "npc_state") or smoking["on"] for c in (cs or []))
    d = fake.dialog
    d.reset()
    s.topics_generation = fake.world.generation
    s._tick_topics()
    assert d.topics["NOV_B"] == [("t", "Feierabend?")]
    d.who, d.open = Npc("NOV_B"), True       # he talks now: no longer smoking
    smoking["on"] = False
    s._tick_topics()
    assert d.topics["NOV_B"] == [("t", "Feierabend?")]       # the open menu keeps it
    assert s.topic("t") is not None                          # and it can be chosen
    s.state["flags"]["told"] = True
    assert s.topic("t") is None                              # his other conditions still count
    d.reset()
    s.state["flags"]["told"] = False
    s._tick_topics()
    assert d.topics["NOV_B"] == []                           # after the talk, not smoking: gone
    d.who, d.open = Npc("NOV_B"), True                       # talking to him when he was not smoking: still gone
    s._tick_topics()
    assert d.topics["NOV_B"] == [] and s.topic("t") is None
    st.checks.all_hold = real


def test_return_to_a_split_menu():
    # A menu broken into sentences: coming back to it shows its choices without speaking it again.
    from dm import split_lines
    graph = {"start": "a", "nodes": {
        "a": {"line": "Das ist der erste lange Satz hier. Das ist der zweite lange Satz dort.",
              "choices": [{"text": "Frage", "goto": "b"}, {"text": "Tschüss", "ends": True}]},
        "b": {"line": "Antwort.", "returns": "a", "choices": []}}}
    split_lines.split_graph(graph)
    d = fake.dialog
    d.reset()
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(6):
        player.on_tick()
    assert d.lines == ["Das ist der erste lange Satz hier.", "Das ist der zweite lange Satz dort."], d.lines
    assert d.choices == ["Frage", "Tschüss"]
    d.selection = 0
    for _ in range(8):
        player.on_tick()
    assert d.lines[2:] == ["Frage", "Antwort."], d.lines        # and back to the menu, nothing said again
    assert d.choices == ["Frage", "Tschüss"] and player.stage == "choose"   # the menu again (no flag store here)


def test_questions_are_asked_once():
    graph = {"start": "a", "nodes": {
        "a": {"line": "Menü.", "choices": [
            {"text": "Frage", "goto": "b"}, {"text": "Immer", "goto": "c", "repeat": True},
            {"text": "Tschüss", "ends": True}]},
        "b": {"line": "Antwort.", "returns": "a", "choices": []},
        "c": {"line": "Wieder.", "returns": "a", "choices": []}}}
    flags = {}
    d = fake.dialog
    d.reset()
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: flags.update({n: True}), lambda: flags)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    for _ in range(3):
        player.on_tick()
    d.selection = 0
    for _ in range(7):
        player.on_tick()
    assert d.choices == ["Immer", "Tschüss"], d.choices
    d.selection = 0
    for _ in range(7):
        player.on_tick()
    assert d.choices == ["Immer", "Tschüss"], d.choices


def test_variant_line():
    graph = {"start": "a", "nodes": {"a": {"line": "Normal.", "variants": [{"when": "mage", "line": "Meister!"}],
             "choices": [{"text": "Tschüss", "ends": True}]}}}
    flags = {"mage": True}
    d = fake.dialog
    d.reset()
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None, lambda: flags)
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    player.on_tick()
    player.on_tick()
    assert d.lines == ["Meister!"], d.lines


def test_variant_unless():
    # A variant that says what did not happen is skipped while a flag that makes it false is set.
    graph = {"start": "a", "nodes": {"a": {"line": "Hallo.", "variants": [
        {"when": "paid", "unless": "told", "line": "Und Jost weiß nichts."}, {"when": "paid", "line": "Bezahlt."}],
        "choices": [{"text": "Tschüss", "ends": True}]}}}
    for flags, heard in (({"paid": True}, "Und Jost weiß nichts."), ({"paid": True, "told": True}, "Bezahlt.")):
        d = fake.dialog
        d.reset()
        player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None, lambda: flags)
        d.who, d.opened, d.open = Npc("NOV_B"), True, True
        for _ in range(3):
            player.on_tick()
        assert d.lines[0] == heard, (flags, d.lines)


def test_again_line():
    graph = {"start": "a", "nodes": {"a": {"line": "Erstes Mal.", "again": "Du schon wieder.",
             "sets": "met", "choices": [{"text": "Tschüss", "ends": True}]}}}
    flags = {}
    d = fake.dialog
    player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: flags.update({n: True}), lambda: flags)
    for expected in ("Erstes Mal.", "Du schon wieder."):
        d.reset()
        d.who, d.opened, d.open = Npc("NOV_B"), True, True
        for _ in range(2):
            player.on_tick()
        assert d.lines == [expected], d.lines


def test_conditions_as_a_flag_or_a_list():
    graph = {"start": "a", "nodes": {"a": {"line": "Hallo.", "choices": [
        {"text": "Offen", "unless": ["told", "caught"], "ends": True},
        {"text": "Wissend", "requires": "known", "ends": True},
        {"text": "Tschüss", "ends": True}]}}}
    assert graphs.validate(graph) is None
    for name, value in (("unless", {"told": True}), ("requires", 3), ("unless", ["told", 1])):
        bad = {"start": "a", "nodes": {"a": {"line": "x", "choices": [
            {"text": "y", name: value, "ends": True}, {"text": "z", "ends": True}]}}}
        assert name in graphs.validate(bad), (name, value)

    flags = {}
    d = fake.dialog

    def offered():
        d.reset()
        player = graphs.Player(lambda: {"NOV_B": graph}, lambda n: None, lambda: flags)
        d.who, d.opened, d.open = Npc("NOV_B"), True, True
        for _ in range(3):
            player.on_tick()
        return d.choices

    assert offered() == ["Offen", "Tschüss"]
    flags["caught"] = True                      # any one of the list bars it
    assert offered() == ["Tschüss"]
    flags["known"] = True                       # a single flag as a string, not read letter by letter
    assert offered() == ["Wissend", "Tschüss"]


def test_a_bug_in_one_stage_does_not_starve_the_tick():
    fake.world.__init__()
    fake.dialog.__init__()
    fake.player = types.SimpleNamespace(position=(0, 0, 0), busy=False, guild=0)
    saved = fake.world.place_item, st._story, st._player
    real_traceback, st.traceback = st.traceback, types.SimpleNamespace(print_exc=lambda: None)   # quiet, it is meant
    try:
        # A rule whose effect raises something no plan foresees fails once and is not tried again.
        def wrong_type(*a, **k):
            raise TypeError("count: expected int")
        fake.world.place_item = wrong_type
        s = st._story = st.Story()
        s.generation = fake.world.generation
        s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "bad", "when": [],
                                             "ops": [{"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"}]}]})
        s.queue.append({"reason": "queued", "ops": [{"op": "set_flag", "name": "later", "value": True}]})
        s.on_tick()
        s.on_tick()
        assert s.state["rules"]["bad"]["failed"] and sum(1 for r in s.results if not r["ok"]) == 1
        assert s.state["flags"].get("later")    # the queue behind the broken rule still ran

        # A stage that raises is reported once, and the conversation is driven all the same.
        driven = []
        st._player = types.SimpleNamespace(on_tick=lambda: driven.append(1))
        s._tick_topics = lambda: {}["missing"]
        st._reported.clear()
        before = len(s.results)
        st._tick(16)
        st._tick(16)
        assert driven == [1, 1]
        assert len(s.results) == before + 1 and "KeyError" in s.results[-1]["error"]
    finally:
        fake.world.place_item, st._story, st._player = saved
        st._reported.clear()
        st.traceback = real_traceback


def test_placed_item_is_checked_and_never_left_half_made():
    fake.world.__init__()
    s = st.Story()
    place = {"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"}
    for bad, word in ((dict(place, quest={"lines": ["a"]}), "description"), (dict(place, quest="x"), "description"),
                      (dict(place, quest={"description": "d", "lines": "a"}), "lines"),
                      (dict(place, count="2"), "count"), (dict(place, count=0), "count"),
                      (dict(place, position=[1, 2]), "position"),
                      ({"op": "give_item", "instance": "ITGOLD", "count": 1.5}, "count")):
        try:
            s.validate([bad])
            raise AssertionError(f"accepted: {bad}")
        except st.PlanError as err:
            assert word in str(err), (word, err)
    s.validate([dict(place, count=2, position=[1, 2.5, 3], quest={"description": "d", "lines": ["a"]})])

    # The engine refuses the quest text after the item lies there: the item goes again.
    saved = fake.world.place_item
    try:
        def refuse(*a):
            raise RuntimeError("engine refused")

        def place_item(instance, waypoint, count=1, position=None):
            handle = saved(instance, waypoint, count, position)
            handle.make_quest = refuse
            return handle
        fake.world.place_item = place_item
        try:
            s.apply_plan({"reason": "r", "ops": [dict(place, quest={"description": "d"})]})
            raise AssertionError("applied")
        except RuntimeError:
            pass
        assert fake.world.placed == [] and s.log == []
    finally:
        fake.world.place_item = saved


def test_scene_that_does_not_open_is_given_up_by_the_clock():
    fake.world.__init__()
    fake.dialog.__init__()
    w, d = fake.world, fake.dialog
    fake.player = types.SimpleNamespace(position=(0, 0, 0), busy=False, guild=0)
    started, clock = [], [100.0]
    for n in w.npcs.values():
        n.position, n.alive = (100, 0, 0), True
        n.can_see_player = lambda: True
        n.start_dialog = lambda who=n: started.append(who.instance)    # asked to talk, but the dialogue never opens
    real = st.time
    st.time = types.SimpleNamespace(monotonic=lambda: clock[0])
    try:
        for frames in (30, 2000):               # a slow machine and a fast one wait the same seconds
            s = st.Story()
            s.generation = w.generation
            s.apply_plan({"reason": "r", "ops": [{"op": "add_scene", "id": "s", "npc": "PARLAN", "graph": GOOD}]})
            del started[:]
            s._tick_scenes()
            assert started == ["PARLAN"]
            for _ in range(frames):             # frames go by, the clock hardly moves
                s._tick_scenes()
            assert s.active_scene is not None
            clock[0] += st.SCENE_OPEN_S + 0.1
            s._tick_scenes()
            assert s.active_scene is None
            s._tick_scenes()
            assert started == ["PARLAN"]        # not at once again
            clock[0] += st.SCENE_RETRY_S + 0.1
            s._tick_scenes()
            assert started == ["PARLAN", "PARLAN"]
    finally:
        st.time = real


def test_a_load_starts_clean():
    s = st.Story()
    s.weapon_drawn, s.narrator_quiet_until = True, 1e9
    s.state_held["topic"] = 1
    s.scene_retry["s"] = 1e9
    s.reset()
    assert s.weapon_drawn is None and s.narrator_quiet_until == 0.0 and s.state_held == {} and s.scene_retry == {}


def test_scene_and_rule():
    fake.world.__init__()
    fake.dialog.__init__()
    w, d = fake.world, fake.dialog
    fake.player = types.SimpleNamespace(position=(0, 0, 0), given=[], busy=False, guild=1,
                                        give_item=lambda i, c=1: fake.player.given.append((i, c)))
    started = []
    for n in w.npcs.values():
        n.position, n.alive, n.sees = (9000, 0, 0), True, True
        n.can_see_player = lambda who=n: who.sees
        n.start_dialog = lambda who=n: (started.append(who.instance), setattr(d, "open", True), setattr(d, "who", who))
    s = st.Story()
    s.generation = w.generation
    s.apply_plan({"reason": "r", "ops": [
        {"op": "add_scene", "id": "s", "npc": "PARLAN", "graph": GOOD, "requires": ["ready"]},
        {"op": "add_rule", "id": "pay", "when": ["met"], "ops": [{"op": "give_item", "instance": "ITGOLD", "count": 5}]},
    ]})
    s.on_tick()
    assert started == []                 # condition not met
    s.state["flags"]["ready"] = True
    s.on_tick()
    assert started == []                 # too far away
    w.npcs["PARLAN"].position = (100, 0, 0)
    fake.player.guild = 5
    fake.daedalus = types.SimpleNamespace(get=lambda name, i=0: 5)
    s.state["scenes"]["s"]["not_guilds"] = ["GIL_KDF"]
    s.on_tick()
    assert started == []                 # too important
    s.state["scenes"]["s"]["not_guilds"] = []
    fake.daedalus = types.SimpleNamespace(get=lambda name, i=0: -1)
    w.npcs["PARLAN"].sees = False
    s.on_tick()
    assert started == []                 # through a wall
    w.npcs["PARLAN"].sees = True
    fake.player.busy = True
    s.on_tick()
    assert started == []                 # in bed
    fake.player.busy = False
    s.on_tick()
    assert started == ["PARLAN"] and d.bound == ["PARLAN"]
    assert "PARLAN" in s.graphs_now()

    s.state["flags"]["met"] = True
    s.on_tick()
    assert fake.player.given == []       # rules wait until the conversation ends
    d.open, d.who = False, None
    s.on_tick()
    assert d.bound == [] and s.state["scenes"]["s"]["done"]
    assert "PARLAN" not in s.graphs_now()
    s.on_tick()
    assert fake.player.given == [("ITGOLD", 5)] and s.state["rules"]["pay"]["fired"]
    s.on_tick()
    assert fake.player.given == [("ITGOLD", 5)] and started == ["PARLAN"]  # both happen once

    # a night rule waits for dark and for the player to be away
    s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "night", "when": [], "after_night_of": 1,
                  "unseen_by_near": "PARLAN", "ops": [{"op": "give_item", "instance": "ITNIGHT"}]}]})
    w.time = (12, 0)
    w.npcs["PARLAN"].position = (100, 0, 0)
    s.on_tick()
    assert ("ITNIGHT", 1) not in fake.player.given
    w.day = 2                            # slept through it: morning of the next day
    s.on_tick()
    assert ("ITNIGHT", 1) not in fake.player.given   # the player is still close by
    w.npcs["PARLAN"].position = (9000, 0, 0)
    s.on_tick()
    assert ("ITNIGHT", 1) in fake.player.given
    w.time = (20, 0)
    w.day = 1


def rejected(story, ops, fragment):
    try:
        story.validate(ops)
    except st.PlanError as err:
        assert fragment in str(err), err
        return
    raise AssertionError(f"accepted: {ops}")


def test_graph_validation():
    assert graphs.validate(GOOD) is None
    assert "start" in graphs.validate({"start": "x", "nodes": {}})
    assert "nowhere" in graphs.validate({"start": "a", "nodes": {
        "a": {"line": "x", "choices": [{"text": "y", "goto": "z"}]}}})
    assert "never end" in graphs.validate({"start": "a", "nodes": {
        "a": {"line": "x", "choices": [{"text": "y", "goto": "b"}]},
        "b": {"line": "x", "choices": [{"text": "y", "goto": "a"}]}}})


def test_rule_contents_are_checked_when_submitted():
    s = st.Story()
    rule = {"op": "add_rule", "id": "r", "when": ["x"], "ops": [{"op": "place_item", "instance": "ITX", "waypoint": "BAD"}]}
    rejected(s, [rule], "no such waypoint")
    bad_graph = {"op": "add_rule", "id": "r", "when": ["x"], "ops": [
        {"op": "attach_dialogue_graph", "npc": "NOV_B", "graph": {"start": "a", "nodes": {}}}]}
    rejected(s, [bad_graph], "bad dialogue graph")
    rejected(s, [{"op": "attach_dialogue_graph", "npc": "PARLAN", "graph": GOOD}], "cannot be taken over")


def test_validation():
    s = st.Story()
    rejected(s, [], "empty")
    rejected(s, [{"op": "bogus"}], "unknown")
    rejected(s, [{"op": "remove_npc", "instance": "PARLAN"}], "safe list")
    rejected(s, [{"op": "remove_npc", "instance": "NOPE"}], "not an NPC")
    rejected(s, [{"op": "remove_npc", "instance": "GHOST"}], "safe list")
    rejected(s, [{"op": "place_item", "instance": "ITX", "waypoint": "BAD"}], "waypoint")
    rejected(s, [{"op": "place_item", "instance": "NOV_A", "waypoint": "WP_1"}], "not an item")
    rejected(s, [{"op": "commit_fact", "id": "a", "text": "x", "known_by": ["NOPE"]}], "not an NPC")
    rejected(s, [{"op": "commit_fact", "id": "a", "text": "x"},
                 {"op": "commit_fact", "id": "a", "text": "y"}], "already committed")
    rejected(s, [{"op": "remove_npc", "instance": "NOV_A"},
                 {"op": "attach_dialogue_graph", "npc": "NOV_A", "graph": GOOD}], "removed")
    assert s.log == [] and s.state == st.empty_state()


def test_apply_and_rollback():
    fake.world.__init__()
    s = st.Story()
    s.apply_plan({"reason": "r", "ops": [
        {"op": "commit_fact", "id": "f", "text": "Geheimnis", "known_by": ["PARLAN"]},
        {"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"},
        {"op": "remove_npc", "instance": "NOV_A"},
    ]})
    assert fake.world.placed == [("ITCLUE", "WP_1")]
    assert "NOV_A" not in fake.world.npcs
    assert s.state["facts"]["f"]["known_by"] == ["PARLAN"]
    assert s.state["removed"] == ["NOV_A"]

    # removal fails after the item is placed: the item comes back out
    fake.world.__init__()
    fake.world.fail_place = "remove"
    s = st.Story()
    try:
        s.apply_plan({"reason": "r", "ops": [
            {"op": "remove_npc", "instance": "NOV_A"},
            {"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"},
        ]})
        raise AssertionError("expected failure")
    except RuntimeError:
        pass
    assert fake.world.placed == []
    assert s.log == [] and s.state == st.empty_state()


def test_return_npc():
    fake.world.__init__()
    fake.dialog.__init__()
    s = st.Story()
    rejected(s, [{"op": "return_npc", "instance": "NOV_A", "position": [1, 2, 3]}], "not removed")
    s.apply_plan({"reason": "gone", "ops": [{"op": "remove_npc", "instance": "NOV_A"}]})
    s.apply_plan({"reason": "back", "ops": [
        {"op": "return_npc", "instance": "NOV_A", "position": [1, 2, 3]},
        {"op": "attach_dialogue_graph", "npc": "NOV_A", "graph": GOOD},
    ]})
    assert fake.world.npcs["NOV_A"].at == (1, 2, 3)
    assert s.state["removed"] == [] and "NOV_A" in s.state["graphs"]
    assert fake.dialog.bound == ["NOV_A"]


def test_queue_waits_for_safe_point():
    fake.world.__init__()
    fake.dialog.reset()
    s = st.Story()
    s.generation = fake.world.generation
    s.submit("r", [{"op": "set_flag", "name": "a", "value": 1}])
    fake.dialog.who = Npc("PARLAN")
    s.on_tick()
    assert s.log == []
    fake.dialog.who = None
    s.on_tick()
    assert s.state["flags"] == {"a": 1} and s.results[-1]["ok"]


def test_save_load_does_not_reapply_world():
    fake.world.__init__()
    fake.dialog.__init__()
    s = st.Story()
    s.apply_plan({"reason": "Märchen", "ops": [
        {"op": "commit_fact", "id": "f", "text": "Größe"},
        {"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"},
        {"op": "attach_dialogue_graph", "npc": "NOV_B", "graph": GOOD},
    ]})
    s.save("slot1.sav")
    saved_state = s.state

    fake.world.placed.clear()
    other = st.Story()
    other.load("slot1.sav")
    assert other.state == saved_state
    assert fake.world.placed == []

    # handles are gone after loading, so graphs bind again on the new generation
    fake.dialog.bound.clear()
    other.on_tick()
    assert fake.dialog.bound == ["NOV_B"]

    other.load("never_saved.sav")
    assert other.state == st.empty_state()


def test_player():
    fake.dialog.reset()
    flags = []
    player = graphs.Player(lambda: {"NOV_B": GOOD}, flags.append)
    d = fake.dialog

    def pump(picks=None):
        if picks is not None:
            d.selection = picks
        for _ in range(8):
            player.on_tick()

    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    pump()
    assert d.lines == ["Hallo."] and [x for x in flags if not x.startswith("asked:")] == ["met"]
    assert d.choices == ["Mehr", "Tschüss"]

    # the hero speaks the chosen line, then the NPC answers
    pump(0)
    assert d.lines == ["Hallo.", "Mehr", "Größe."]
    assert d.choices == ["Zurück"]

    # stepping back is silent and shows the earlier choices
    pump(0)
    assert d.lines == ["Hallo.", "Mehr", "Größe."] and [x for x in flags if not x.startswith("asked:")] == ["met"]
    assert d.choices == ["Mehr", "Tschüss"]

    # asking again gets the answer again
    pump(0)
    assert d.lines[-2:] == ["Mehr", "Größe."] and len(d.lines) == 5

    # the hero says the closing line before the conversation ends
    pump(0)
    pump(1)
    assert d.lines[-1] == "Tschüss" and not d.is_open()

    # a line refused while the UI is busy is retried
    d.reset()
    d.who, d.opened, d.open = Npc("NOV_B"), True, True
    real_say, attempts = d.say, []
    d.say = lambda text, **kw: attempts.append(text) or len(attempts) > 1
    player.on_tick()
    player.on_tick()
    assert len(attempts) == 2
    d.say = real_say


def test_drawing_a_weapon_is_perceived():
    fake.world.__init__()
    fake.dialog.__init__()
    watcher = types.SimpleNamespace(instance="PARLAN", alive=True, can_see_player=lambda: True)
    fake.world.npcs_near = lambda radius: [watcher]
    fake.player = types.SimpleNamespace(position=(0, 0, 0), given=[], busy=False, guild=0, weapon="melee",
                                        give_item=lambda i, c=1: fake.player.given.append((i, c)))
    s = st.Story()
    s.generation = fake.world.generation
    s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "armed", "when": [],
                                          "on": {"event": "drew_weapon", "seen_by": "PARLAN"},
                                          "ops": [{"op": "give_item", "instance": "ITREWARD"}]}]})
    s.on_tick()
    assert fake.player.given == []       # already drawn when the story began: not an event
    fake.player.weapon = "none"
    s.on_tick()
    fake.player.weapon = "magic"
    s.on_tick()
    assert fake.player.given == [("ITREWARD", 1)]
    del fake.world.npcs_near


def test_narration_waits_for_quiet():
    fake.world.__init__()
    fake.dialog.__init__()
    played, state = [], {"busy": True}
    fake.dialog.narrating = lambda: state["busy"]
    fake.dialog.narrate = lambda text, ms=0, wav="": played.append(text) or True
    fake.player = types.SimpleNamespace(position=(0, 0, 0), given=[], busy=False, guild=0)
    s = st.Story()
    s.generation = fake.world.generation
    rejected(s, [{"op": "narrate", "text": "  "}], "needs text")
    s.apply_plan({"reason": "r", "ops": [{"op": "narrate", "text": "Es war ein ruhiger Morgen.", "voice": "10"},
                                         {"op": "narrate", "text": "Zu ruhig."}]})
    s.on_tick()
    assert played == []                              # another line is still running
    state["busy"] = False
    s.on_tick()
    s.on_tick()
    assert played == ["Es war ein ruhiger Morgen."]  # the second waits for the quiet gap
    s.narrator_quiet_until = 0
    s.on_tick()
    assert played == ["Es war ein ruhiger Morgen.", "Zu ruhig."]
    s.apply_plan({"reason": "r", "ops": [{"op": "narrate", "text": "Aus einem anderen Spielstand."}]})
    s.reset()                                        # loading another save drops what was queued
    s.generation = fake.world.generation
    s.narrator_quiet_until = 0
    s.on_tick()
    assert played == ["Es war ein ruhiger Morgen.", "Zu ruhig."]
    del fake.dialog.narrating, fake.dialog.narrate


def test_rule_that_answers_every_deed():
    fake.world.__init__()
    fake.dialog.__init__()
    w = fake.world
    fake.player = types.SimpleNamespace(position=(0, 0, 0), given=[], busy=False, guild=0,
                                        give_item=lambda i, c=1: fake.player.given.append((i, c)))
    s = st.Story()
    s.generation = w.generation
    took = {"event": "took_item", "item": "ITGOLD"}
    s.apply_plan({"reason": "r", "ops": [
        {"op": "add_rule", "id": "by_day", "when": [], "unless": "night", "on": took, "again": True,
         "ops": [{"op": "give_item", "instance": "ITSNOW"}]},
        {"op": "add_rule", "id": "by_night", "when": ["night"], "on": took, "again": True,
         "ops": [{"op": "give_item", "instance": "ITTHUNDER"}]}]})
    deed = dict(kind="took_item", actor="PLAYER", target="", item="ITGOLD", spell=-1, seen_by=[])
    for _ in range(3):
        w.perceived = [deed]
        s.on_tick()
        s.on_tick()                      # no deed in between: nothing more
    assert fake.player.given == [("ITSNOW", 1)] * 3
    # The other rule never heard those deeds: when its hour comes it answers only what happens then.
    s.state["flags"]["night"] = True
    s.on_tick()
    assert fake.player.given == [("ITSNOW", 1)] * 3
    w.perceived = [deed]
    s.on_tick()
    assert fake.player.given[-1] == ("ITTHUNDER", 1) and len(fake.player.given) == 4
    # A save keeps it waiting, not spent.
    s.save("again")
    t = st.Story()
    t.load("again")
    t.generation = w.generation
    assert not t.state["rules"]["by_night"]["fired"] and not t.state["rules"]["by_night"]["perceived"]
    w.perceived = [deed]
    t.on_tick()
    assert len(fake.player.given) == 5
    rejected(s, [{"op": "add_rule", "id": "x", "when": [], "again": True, "ops": []}], "needs a deed")
    rejected(s, [{"op": "add_rule", "id": "x", "when": [], "on": took, "again": "yes", "ops": []}], "true or false")


def test_rule_fires_on_perception():
    fake.world.__init__()
    fake.dialog.__init__()
    w = fake.world
    fake.player = types.SimpleNamespace(position=(0, 0, 0), given=[], busy=False, guild=0,
                                        give_item=lambda i, c=1: fake.player.given.append((i, c)))
    fake.daedalus = types.SimpleNamespace(get=lambda name, i=0: -1)
    s = st.Story()
    s.generation = w.generation
    s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "seen", "when": ["active"],
                                          "on": {"event": "took_item", "item": "ITGOLD", "unseen": True},
                                          "ops": [{"op": "give_item", "instance": "ITREWARD"}]}]})
    theft = dict(kind="took_item", actor="PLAYER", target="", item="ITGOLD", spell=-1, seen_by=[])
    w.perceived = [theft]
    s.on_tick()
    assert fake.player.given == []       # the story was not listening yet
    s.state["flags"]["active"] = True
    s.on_tick()
    assert fake.player.given == []       # nothing has happened since it began to listen
    w.perceived = [{**theft, "seen_by": ["PARLAN"]}]
    s.on_tick()
    assert fake.player.given == []       # somebody saw it
    w.perceived = [theft]
    s.on_tick()
    assert fake.player.given == [("ITREWARD", 1)]
    w.perceived = [theft]
    s.on_tick()
    assert fake.player.given == [("ITREWARD", 1)]  # once only
    for bad in ({"event": "nope"}, {"event": "hit", "target": "ITGOLD"}):
        rejected(s, [{"op": "add_rule", "id": "x", "when": [], "on": bad, "ops": []}], "bad check")


def test_trip_operation():
    s = st.Story()
    s.validate([{"op": "trip", "profile": "kriegsgesang"}])
    s.validate([{"op": "trip", "profile": "kriegsgesang", "thoughts": [[0.3, "Bodo?"], [0.8, "Bodo hat Flügel."]]}])
    rejected(s, [{"op": "trip", "profile": "nope"}], "unknown trip")
    rejected(s, [{"op": "trip"}], "profile")
    for bad in ([[1.5, "zu viel"]], [[0.5, ""]], [["0.5", "x"]], [[True, "x"]], [[0.5]], [[0.1, "x"]] * 9, "text"):
        rejected(s, [{"op": "trip", "profile": "kriegsgesang", "thoughts": bad}], "thought")
    # A trip can wait in a rule, and its contents are checked when the rule is submitted.
    rejected(s, [{"op": "add_rule", "id": "r", "when": ["x"], "ops": [{"op": "trip", "profile": "nope"}]}], "unknown trip")


def test_item_with_a_model_of_its_own():
    # A look can be a shape the game does not have: an OBJ with its PNG from dm_runtime/assets/models.
    from dm import looks
    saved_assets, saved_define = looks.ASSETS, getattr(fake.world, "define_item", None)
    with tempfile.TemporaryDirectory() as d:
        looks.ASSETS = pathlib.Path(d)
        looks.models_dir().mkdir()
        (looks.models_dir() / "blume.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        (looks.models_dir() / "blume.png").write_bytes(b"png")
        registered, defined = [], []
        fake.resources = types.SimpleNamespace(register_texture=lambda n, p: registered.append(n),
                                               register_mesh_file=lambda a, p, t, s: registered.append(a) or True)
        fake.world.define_item = lambda *a: defined.append(a)
        s = st.Story()
        op = {"op": "define_item", "item": "Blume", "like": "ITPL_A", "name": "Blume",
              "look": {"model": "blume.obj", "texture": "blume.png"}}
        s.validate([op])
        s.apply_plan({"reason": "r", "ops": [op]})
        assert defined and defined[0][6] == registered[-1] and registered[-1].startswith("DM_"), (defined, registered)
        assert s.state["items"]["BLUME"]["look"]["model"] == "blume.obj"    # kept, so a load defines it again
        defined.clear()
        s.rebind()
        assert defined and defined[0][6] == registered[-1]
        s.validate([dict(op, item="Blume2", look={"model": "blume.obj"})])          # its MTL's images, or white
        s.validate([dict(op, item="Blume3", look={"model": "blume.obj", "scale": 100})])
        for look, fragment in (({"model": "blume.3ds"}, "obj"), ({"model": "../blume.obj"}, "obj"),
                               ({"model": "blume.obj", "texture": "blume.tga"}, "png"),
                               ({"model": "blume.obj", "scale": 0}, "scale"),
                               ({"model": "blume.obj", "scale": True}, "scale"),
                               ({"model": "fehlt.obj"}, "not in"),
                               ({"model": "blume.obj", "texture": "fehlt.png"}, "not in")):
            rejected(s, [dict(op, item="Y", look=look)], fragment)
        # a model the engine cannot load leaves the base item's look
        fake.resources.register_mesh_file = lambda *a: False
        defined.clear()
        s.rebind()
        assert defined and defined[0][6] == ""
    looks.ASSETS = saved_assets
    if saved_define is None:
        del fake.world.define_item
    else:
        fake.world.define_item = saved_define
    del fake.resources


def test_story_books():
    # A book of the story's own: read from its pages, never the carrier's script; set again after a load.
    saved_define = getattr(fake.world, "define_item", None)
    docs = []
    fake.world.define_item = lambda *a: None
    fake.world.set_document = lambda carrier, pages, style: docs.append((carrier, list(pages), style))
    s = st.Story()
    op = {"op": "define_item", "item": "Wetterbuch", "like": "ITPL_A", "name": "Vom Himmel",
          "pages": ["Erste Seite.", "Zweite Seite."]}
    s.validate([op])
    s.apply_plan({"reason": "r", "ops": [op]})
    assert docs and docs[-1][1] == ["Erste Seite.", "Zweite Seite."] and docs[-1][2] == "book", docs
    docs.clear()
    s.rebind()
    assert docs and docs[-1][1][0] == "Erste Seite.", docs
    rejected(s, [dict(op, item="B2", pages=[])], "pages")
    rejected(s, [dict(op, item="B3", pages=["x" * 700])], "too long")
    rejected(s, [dict(op, item="B4", pages=["\n".join(["Zeile"] * 20)])], "too long")
    rejected(s, [dict(op, item="B5", pages=["a"] * 17)], "pages")
    rejected(s, [dict(op, item="B6", style="scroll")], "style")
    rejected(s, [{"op": "define_item", "item": "B7", "like": "ITPL_A", "name": "x", "style": "book"}], "style")
    s.validate([dict(op, item="B8", style="letter")])
    del fake.world.set_document
    if saved_define is None:
        del fake.world.define_item
    else:
        fake.world.define_item = saved_define


class Hero:
    """The hero's pockets, for items that are used up."""
    def __init__(self, **pockets):
        self.pockets, self.animations = dict(pockets), []
        self.position, self.busy, self.guild = (100.0, 500.0, 200.0), False, 0

    @property
    def items(self):
        return [{"instance": k, "count": v, "equipped": False} for k, v in self.pockets.items() if v]

    def give_item(self, instance, count=1):
        self.pockets[instance.upper()] = self.pockets.get(instance.upper(), 0) + count

    def remove_item(self, instance, count=1):
        self.pockets[instance.upper()] = max(0, self.pockets.get(instance.upper(), 0) - count)

    def play_animation(self, name):
        self.animations.append(name)


def test_items_with_a_use():
    # A story item that does something when used: validated, made inert in the engine, its use taken by the story.
    saved = {k: getattr(fake.world, k, None) for k in ("define_item", "set_use", "has_effect", "play_effect")}
    saved_player, saved_time = fake.player, (fake.world.day, fake.world.time)
    defined, uses, effects, calls = [], [], [], []
    fake.world.define_item = lambda *a: defined.append(a)
    fake.world.set_use = lambda carrier, on: uses.append((carrier, on))
    fake.world.has_effect = lambda name: name.upper() in ("SPELLFX_ICECUBE", "SPELLFX_LIGHT")
    fake.world.play_effect = lambda *a: effects.append(a) or True
    fake.weather = types.SimpleNamespace(set=lambda *a: calls.append(("set",) + a),
                                         cover=lambda *a: calls.append(("cover",) + a),
                                         heat=lambda *a: calls.append(("heat",) + a),
                                         fog=lambda *a: calls.append(("fog",) + a))
    fake.world.day, fake.world.time = 3, (10, 0)
    scroll = {"op": "define_item", "item": "Eissturm", "like": "ITSC_ICECUBE", "name": "Spruchrolle Eissturm",
              "use": {"consume": True, "effect": "SPELLFX_ICECUBE", "animation": "T_PRACTICEMAGIC2",
                      "weather": {"kind": "crystal", "intensity": 0.8, "fade": 10, "wind": [6, 2], "hours": 1.2}}}
    s = st.Story()
    s.validate([scroll])
    s.validate([dict(scroll, item="X", use={"consume": True, "every_hours": 2})])   # a stack, rate-limited
    s.validate([dict(scroll, item="X", use={})])                                      # a ritual tool: only a deed
    for use, fragment in (({"consume": "yes"}, "consume"), ({"effect": "SPELLFX_NOPE"}, "no visual effect"),
                          ({"effect": "LIGHT"}, "SPELLFX_"), ({"animation": "T_DANCE"}, "animation"),
                          ({"weather": {"kind": "crystal"}}, "hours"), ({"weather": {"kind": "lava", "hours": 1}}, "kind"),
                          ({"weather": {"kind": "rain", "intensity": 3, "hours": 1}}, "intensity"),
                          ({"every_hours": 0}, "every_hours"), ({"every_hours": 241}, "every_hours"),
                          ({"every_hours": True}, "every_hours"), ({"explode": True}, "has no"), ("yes", "object")):
        rejected(s, [dict(scroll, item="Y", use=use)], fragment)
    rejected(s, [dict(scroll, item="Y", pages=["Seite."])], "exclude")
    s.apply_plan({"reason": "r", "ops": [scroll]})
    carrier = s.state["items"]["EISSTURM"]["carrier"]
    assert defined[-1][0] == carrier and defined[-1][-1] is True and len(defined[-1]) == 9, defined   # made inert
    assert uses == [(carrier, True)], uses
    # fixed once defined: a redefinition may not take its use away, nor give a plain item one
    rejected(s, [{k: v for k, v in scroll.items() if k != "use"}], "cannot be added")
    s.apply_plan({"reason": "r", "ops": [{"op": "define_item", "item": "Stein", "like": "ITMI_A", "name": "Stein"}]})
    assert uses[-1] == (s.state["items"]["STEIN"]["carrier"], False) and len(defined[-1]) == 8, (uses, defined)
    rejected(s, [dict(scroll, item="Stein")], "cannot be added")
    s.validate([dict(scroll, name="Eissturmrolle")])   # renamed, still with a use: fine
    # after a load the engine has forgotten its use: set again
    uses.clear()
    s.rebind()
    assert (carrier, True) in uses, uses
    # a rule waits for the use where it happens
    s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "storm", "when": [],
                                          "on": {"event": "used_item", "item": "Eissturm", "near": [100, 200, 5]},
                                          "ops": [{"op": "set_flag", "name": "stormed", "value": True}]}]})
    used = {"kind": "used_item", "actor": "PLAYER", "target": "", "item": carrier, "spell": -1, "seen_by": [],
            "object": "", "position": (100.0, 500.0, 200.0)}
    # Lost: the hero no longer has one. Nothing happens, it costs nothing, and no rule hears of it.
    hero = fake.player = Hero()
    st.recent.clear()
    entries = len(s.log)
    fake.world.perceived = [dict(used)]
    s._take_perceptions()
    assert len(s.log) == entries and not s.state.get("item_uses") and not st.recent and not calls and not effects
    assert not s.state["rules"]["storm"]["perceived"]
    # Used: one taken, logged, the weather laid over the sky, the look of it at the hero, then the rule hears it.
    hero.give_item(carrier, 2)
    fake.world.perceived = [dict(used)]
    s._take_perceptions()
    assert hero.pockets[carrier] == 1, hero.pockets
    op = s.log[-2]["ops"][0]
    assert op == {"op": "item_used", "item": carrier, "at": 3 * 24 + 10}, s.log[-2:]
    overlay = s.state["item_weather"]
    assert overlay["kind"] == "crystal" and overlay["until"] == 3 * 24 + 10 + 1.2 and overlay["wind"] == [6, 2], overlay
    assert ("set", "crystal", 0.8, 10, (6, 2)) in calls, calls
    assert effects == [("SPELLFX_ICECUBE", 100.0, 500.0, 200.0, st.USE_EFFECT_SECONDS)], effects
    assert hero.animations == ["T_PRACTICEMAGIC2"] and len(st.recent) == 1
    assert s.state["rules"]["storm"]["perceived"]
    s._tick_rules()
    assert s.state["flags"].get("stormed")
    # A story's own weather set while the overlay lasts stays underneath: kept, not shown.
    calls.clear()
    s.apply_plan({"reason": "r", "ops": [{"op": "weather", "kind": "rain", "intensity": 0.5, "hours": 6}]})
    assert not calls and s.state["weather"]["kind"] == "rain" and s.state["item_weather"]["kind"] == "crystal"
    # A load restores both: the story's weather, and the overlay over it.
    s.save("uses.sav")
    other = st.Story()
    other.load("uses.sav")
    assert other.state["item_uses"] == s.state["item_uses"] and other.state["item_weather"] == overlay
    calls.clear()
    other.rebind()
    sets = [c for c in calls if c[0] == "set"]
    assert sets == [("set", "rain", 0.5, 0, (0, 0)), ("set", "crystal", 0.8, 0, (6, 2))], calls
    # ... and once the overlay's hours ran out, a load sets only the story's.
    fake.world.time = (11, 30)
    calls.clear()
    other.rebind()
    assert [c for c in calls if c[0] == "set"] == [("set", "rain", 0.5, 0, (0, 0))], calls
    fake.world.time = (10, 0)

    # A keepsake with a cooldown: kept, works once a game day.
    calls.clear()
    effects.clear()
    drum = {"op": "define_item", "item": "Trommel", "like": "ITMI_A", "name": "Orktrommel",
            "use": {"every_hours": 24, "weather": {"kind": "rain", "intensity": 1.0, "hours": 0.5, "fog": 0.4}}}
    s.apply_plan({"reason": "r", "ops": [drum]})
    drum_carrier = s.state["items"]["TROMMEL"]["carrier"]
    hero.give_item(drum_carrier)
    beat = dict(used, item=drum_carrier, position=(0.0, 1000.0, 0.0))
    fake.world.perceived = [dict(beat)]
    s._take_perceptions()
    assert hero.pockets[drum_carrier] == 1 and s.state["item_uses"][drum_carrier] == 3 * 24 + 10
    assert s.log[-1]["ops"][0]["fog_base"] == 700.0 and s.state["item_weather"]["fog_base"] == 700.0, s.log[-1]
    entries, heard = len(s.log), len(st.recent)
    fake.world.time = (22, 0)
    fake.world.perceived = [dict(beat)]
    s._take_perceptions()                         # on cooldown: nothing, and nobody hears of it
    assert len(s.log) == entries and len(st.recent) == heard
    # Another item's weather over the drum's fog, without fog of its own: the drum's fog thins away.
    calls.clear()
    fake.world.time = (10, 15)
    hero.give_item(carrier)
    fake.world.perceived = [dict(used)]
    s._take_perceptions()
    assert ("fog", 0.0, 25, 700.0, 300.0) in calls and s.state["item_weather"]["kind"] == "crystal", calls
    entries = len(s.log)
    fake.world.day, fake.world.time = 4, (10, 0)
    fake.world.perceived = [dict(beat)]
    s._take_perceptions()                         # a day later it works again
    assert len(s.log) == entries + 1 and s.state["item_uses"][drum_carrier] == 4 * 24 + 10

    # Used up and rate-limited: a use on cooldown takes nothing.
    stack = {"op": "define_item", "item": "Funken", "like": "ITSC_ICECUBE", "name": "Funkenrolle",
             "use": {"consume": True, "every_hours": 2, "effect": "SPELLFX_LIGHT"}}
    s.apply_plan({"reason": "r", "ops": [stack]})
    stack_carrier = s.state["items"]["FUNKEN"]["carrier"]
    hero.give_item(stack_carrier, 3)
    spark = dict(used, item=stack_carrier)
    fake.world.perceived = [dict(spark)]
    s._take_perceptions()
    assert hero.pockets[stack_carrier] == 2
    fake.world.time = (11, 0)
    fake.world.perceived = [dict(spark)]
    s._take_perceptions()
    assert hero.pockets[stack_carrier] == 2       # on cooldown: kept
    fake.world.time = (12, 0)
    fake.world.perceived = [dict(spark)]
    s._take_perceptions()
    assert hero.pockets[stack_carrier] == 1
    # the cosmetic part may fail: the use has taken effect all the same
    fake.world.play_effect = lambda *a: (_ for _ in ()).throw(RuntimeError("no world"))
    fake.world.time = (14, 0)
    fake.world.perceived = [dict(spark)]
    s._take_perceptions()
    assert hero.pockets[stack_carrier] == 0 and s.state["item_uses"][stack_carrier] == 4 * 24 + 14
    # item_used is the game master's own: an author cannot use it for an item without a use
    rejected(s, [{"op": "item_used", "item": "ITMI_A", "at": 1}], "not a story item")

    del fake.weather
    fake.player = saved_player
    fake.world.day, fake.world.time = saved_time
    for k, v in saved.items():
        if v is None:
            delattr(fake.world, k)
        else:
            setattr(fake.world, k, v)


def test_carrier_pool():
    # Carriers the game hands out itself are out; the new ones are at the end, the old order kept.
    gone = {"ITFO_XPSTEW", "ITFO_ADDON_FIRESTEW", "ITFO_CORAGONSBEER", "ITRI_ADDON_STR_01"}
    pool = st.ITEM_CARRIERS
    assert not gone & set(pool) and len(set(pool)) == len(pool) == 32, pool
    assert pool[:14] == ["ITKE_KEY_01", "ITKE_KEY_02", "ITKE_KEY_03", "ITMI_IECELLOBOW", "ITMI_IEDRUMSTICK",
                         "ITWR_ADDON_BOOKLP2", "ITWR_ADDON_BOOKLP3", "ITWR_ADDON_BOOKLP5", "ITWR_ADDON_BOOKLP8",
                         "ITWR_ADDON_BOOKXP250", "ITWR_ADDON_BOOKXP500", "ITWR_ADDON_BOOKXP1000", "ITMI_PANFULL",
                         "ITWR_ADDON_PIRATES_01"]
    added = {"ITMI_PACKET", "ITMI_GOLDPLATE_MIS", "ITMI_STONEOFKNOWLEGDE_MIS", "ITFO_ADDON_KROKOFLEISCH_MISSION",
             "ITWR_ADDON_AXTANLEITUNG", "ITWR_ADDON_PIRATENTOD", "ITWR_VATRAS_KDFEMPFEHLUNG_ADDON", "STANDARDBRIEF",
             "STANDARDBUCH", "ITSC_PALLIGHTHEAL", "ITSC_SUMMONMUD", "ITRU_TELEPORT_3", "ITPO_STORY"} | {
             f"ITWR_ADDON_RUNEMAKING_KDW_CIRC{n}" for n in range(2, 7)}
    assert len(added) == 18 and set(pool[14:]) == added, set(pool[14:]) ^ added


def test_items_of_our_own():
    # An item of the story's own gets a carrier nothing in the game uses, and every mention of it becomes that carrier.
    s = st.Story()
    plan = [{"op": "define_item", "item": "Mondaloe", "like": "ITPL_SAGITTA_HERB_MIS", "name": "Mondaloe",
             "rows": [["Blüht nur im Mondlicht", 0]]},
            {"op": "place_item", "instance": "MONDALOE", "waypoint": "WP_HUT"},
            {"op": "add_rule", "id": "r", "when": ["x"], "on": {"event": "took_item", "item": "MONDALOE"},
             "checks": [{"type": "has_item", "item": "MONDALOE"}], "ops": []}]
    resolved = s.resolve_items(plan)
    carrier = resolved[0]["carrier"]
    assert carrier == st.ITEM_CARRIERS[0] and resolved[0]["item"] == "Mondaloe"     # its own id stays
    assert resolved[1]["instance"] == carrier and resolved[2]["on"]["item"] == carrier
    assert resolved[2]["checks"][0]["item"] == carrier and plan[1]["instance"] == "MONDALOE"   # the plan is untouched
    s.validate(plan)
    defined = []
    fake.world.define_item = lambda *a: defined.append(a)
    s.apply_plan({"reason": "r", "ops": plan})
    assert s.state["items"]["MONDALOE"]["carrier"] == carrier, s.state.get("items")
    assert defined and defined[0][:3] == (carrier, "ITPL_SAGITTA_HERB_MIS", "Mondaloe"), defined
    rejected(s, [{"op": "define_item", "item": "X", "like": "ITPL_A", "name": "X", "look": {"tint": [1, 1]}}], "tint")
    rejected(s, [{"op": "define_item", "item": "X", "like": "ITPL_A", "name": "X", "damage": 11}], "damage")
    # a later plan of the same game names the item and gets the same carrier; a second item gets the next one
    again = s.resolve_items([{"op": "give_item", "instance": "Mondaloe"},
                             {"op": "define_item", "item": "Nachtkerze", "like": "ITPL_SAGITTA_HERB_MIS", "name": "N"}])
    assert again[0]["instance"] == carrier and again[1]["carrier"] == st.ITEM_CARRIERS[1]
    # after a load the engine has forgotten it: the story defines it again
    defined.clear()
    s.rebind()
    assert defined and defined[0][0] == carrier
    rejected(s, [{"op": "define_item", "item": "Y", "like": "ITPL_A", "name": "Y", "carrier": "ITPL_A"}], "carrier")
    rejected(s, [{"op": "define_item", "item": "Y", "like": "ITPL_A", "name": "Y", "carrier": carrier}], "carrier")
    rejected(s, [{"op": "define_item", "item": "Mondaloe", "like": "ITPL_A", "name": "M",
                  "carrier": st.ITEM_CARRIERS[3]}], "already has")
    order = []
    fake.world.define_item = lambda *a: order.append("define")
    real_give = st.OPS["give_item"]
    st.OPS["give_item"] = (real_give[0], real_give[1], lambda args: order.append("give"))
    s2 = st.Story()
    s2.apply_plan({"reason": "r", "ops": [{"op": "give_item", "instance": "Z"},
                                          {"op": "define_item", "item": "Z", "like": "ITPL_A", "name": "Z"}]})
    assert order == ["define", "give"]                   # defined first, so what is given is the story's own
    st.OPS["give_item"] = real_give
    rejected(s, [{"op": "define_item", "item": "X", "like": "NOV_A", "name": "X"}], "not an item")
    rejected(s, [{"op": "define_item", "item": "X", "like": "ITPL_A", "name": ""}], "name")
    rejected(s, [{"op": "define_item", "item": "X", "like": "ITPL_A", "name": "X", "rows": [["a", "b"]]}], "rows")
    del fake.world.define_item


def test_give_xp():
    s = st.Story()
    s.validate([{"op": "give_xp", "amount": 150}])
    s.validate([{"op": "add_rule", "id": "r", "when": ["x"], "ops": [{"op": "give_xp", "amount": 200}]}])
    for bad in (0, 301, "150", 1.5, True):
        rejected(s, [{"op": "give_xp", "amount": bad}], "give_xp")
    rejected(s, [{"op": "give_xp"}], "amount")
    called = []
    fake.daedalus.call = lambda name, *args: called.append((name, *args))
    st._world_xp({"amount": 150})
    assert called == [("B_GIVEPLAYERXP", 150)]
    del fake.daedalus.call


def test_attack():
    # A brawl of the game's own, at the hero or between two of the story's people, never mid-conversation.
    s = st.Story()
    s.validate([{"op": "attack", "npc": "NOV_A"}])
    s.validate([{"op": "attack", "npc": "NOV_A", "target": "NOV_B"}])
    s.validate([{"op": "attack", "npc": "PARLAN", "target": "NOV_A"}])   # anyone may brawl, scripted dialogue or not
    rejected(s, [{"op": "attack", "npc": "NOV_A", "target": "NOV_A"}], "himself")
    called = []
    fake.daedalus.call = lambda name, *args, **kw: called.append((name, *args))
    st._world_attack({"npc": "NOV_A", "target": "NOV_B"})
    assert called == [("B_ATTACK", fake.world.npcs["NOV_A"], fake.world.npcs["NOV_B"], -1, 1)], called
    st._world_attack({"npc": "NOV_A"})
    assert called[-1][2] is fake.player
    del fake.daedalus.call
    fake.dialog.who = fake.world.npcs["NOV_A"]
    try:
        st._ready_attack({"npc": "NOV_A"}, [])
        raise AssertionError("attacked mid-conversation")
    except st.NotReady:
        pass
    fake.dialog.who = None
    st._ready_attack({"npc": "NOV_A", "target": "NOV_B"}, [])


def test_npc_item():
    # An item someone really carries, put in his pockets and taken out again if the plan fails.
    s = st.Story()
    s.validate([{"op": "npc_item", "npc": "NOV_A", "instance": "ITMI_COIN"}])
    s.validate([{"op": "npc_item", "npc": "PARLAN", "instance": "ITMI_COIN", "count": 3}])
    rejected(s, [{"op": "npc_item", "npc": "NOV_A", "instance": "NOV_B"}], "not an item")
    rejected(s, [{"op": "npc_item", "npc": "NOV_A", "instance": "ITMI_COIN", "count": 0}], "count")
    npc = fake.world.npcs["NOV_A"]
    carried = []
    npc.add_item = lambda item, count=1: carried.append((item, count))
    npc.remove_item = lambda item, count=1: carried.remove((item, count))
    undo = st._world_npc_item({"npc": "NOV_A", "instance": "ITMI_COIN"})
    assert carried == [("ITMI_COIN", 1)]
    undo()
    assert carried == []
    s.apply_plan({"reason": "t", "ops": [{"op": "npc_item", "npc": "NOV_A", "instance": "ITMI_COIN"}]})   # the whole path
    assert carried == [("ITMI_COIN", 1)], carried
    del npc.add_item, npc.remove_item


def test_refuse_talk():
    # Someone who will not talk to the hero: bound so the game hands his conversations over, one line of refusal,
    # until the flag lifts it or the story ends, and let go again unless a story conversation keeps him.
    s = st.Story()
    s.validate([{"op": "refuse_talk", "id": "snitch", "npc": "PARLAN", "voice": "05", "line": "Verschwinde."}])
    rejected(s, [{"op": "refuse_talk", "id": "snitch", "npc": "PARLAN", "line": "Verschwinde."}], "voice")
    rejected(s, [{"op": "refuse_talk", "id": "x", "npc": "PARLAN", "voice": "05", "line": "Weg.", "days": 0}], "days")
    s.apply_plan({"reason": "t", "ops": [{"op": "refuse_talk", "id": "dated", "npc": "PARLAN", "voice": "05",
                                          "line": "Weg.", "days": 2}]})
    assert s.state["refusals"]["dated"]["since"] == fake.world.day and s.log[-1]["ops"][0]["since"] == fake.world.day
    state = st.empty_state()
    st._fold_refuse({"id": "snitch", "npc": "PARLAN", "voice": "05", "line": "Verschwinde.", "unless": "forgiven"}, state)
    refusal = st._refusing(state, "parlan")
    assert refusal and st._refusal_graph(refusal)["nodes"]["a"]["line"] == "Verschwinde."
    fake.dialog.bound = []
    st._refusal_bound.clear()
    st._keep_refusals(state)
    assert fake.dialog.bound == ["PARLAN"]
    fake.dialog.bound.remove("PARLAN")      # a scene or detach let him go
    fake.dialog.bind = lambda npc: npc.instance in fake.dialog.bound or fake.dialog.bound.append(npc.instance)
    st._keep_refusals(state)
    assert fake.dialog.bound == ["PARLAN"]
    del fake.dialog.bind
    st._fold_retire({"id": "snitch"}, state)
    assert st._refusing(state, "PARLAN") is None and st.ended(state, "snitch")
    state["retired"].remove("snitch")
    # Days: the grudge cools, he grumbles once, then talks as before.
    st._fold_refuse({"id": "cool", "npc": "NOV_A", "voice": "05", "line": "Weg.", "days": 2, "since": 1,
                     "after": "Na gut."}, state)
    fake.world.day = 2
    assert st._refusing(state, "NOV_A") is not None and st._grumbling(state, "NOV_A")[1] is None
    fake.world.day = 3
    assert st._refusing(state, "NOV_A") is None
    rid, cooled = st._grumbling(state, "NOV_A")
    graph = st._grumble_graph(rid, cooled)
    assert graph["nodes"]["a"]["line"] == "Na gut." and graph["nodes"]["a"]["sets"] == "cool:grumbled"
    state["flags"]["cool:grumbled"] = True
    assert st._grumbling(state, "NOV_A") == (None, None)
    fake.world.day = 1
    del state["refusals"]["cool"]
    state["flags"]["forgiven"] = True
    assert st._refusing(state, "PARLAN") is None
    st._keep_refusals(state)
    assert fake.dialog.bound == []


def test_weather():
    # Weather a story sets, kept in the log and set again at once after a load.
    s = st.Story()
    s.validate([{"op": "weather", "kind": "snow", "intensity": 0.7, "wind": [2, 0], "cover": 0.5}])
    rejected(s, [{"op": "weather", "kind": "sleet"}], "kind")
    rejected(s, [{"op": "weather", "kind": "rain", "intensity": 2}], "intensity")
    rejected(s, [{"op": "weather", "kind": "rain", "wind": [99, 0]}], "wind")
    calls = []
    fake.weather = types.SimpleNamespace(set=lambda *a: calls.append(("set",) + a),
                                         cover=lambda *a: calls.append(("cover",) + a))
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "snow", "intensity": 0.7, "fade": 30, "cover": 0.5}]})
    assert calls == [("set", "snow", 0.7, 30, (0, 0)), ("cover", 0.5, 600)], calls
    assert s.state["weather"]["kind"] == "snow"
    rejected(s, [{"op": "weather", "kind": "rain", "intensity": None}], "intensity")
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "rain", "intensity": 0.3}]})
    assert s.state["weather"]["cover"] == 0.5   # the snow lying stays when a later op leaves cover out
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "rain", "intensity": 0.4, "hours": 6}]})
    assert s.state["weather"]["until"] == fake.world.day * 24 + fake.world.time[0] + 6, s.state["weather"]
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "snow", "intensity": 0.7}]})
    assert s.state["weather"]["until"] is None
    calls.clear()
    s.rebind()
    assert calls[0] == ("set", "snow", 0.7, 0, (0, 0)) and calls[1] == ("cover", 0.5, 0), calls
    # Heat and ground fog: validated, kept when a later op leaves them out, set again at once after a load.
    rejected(s, [{"op": "weather", "kind": "clear", "heat": 2}], "heat")
    rejected(s, [{"op": "weather", "kind": "clear", "fog": 0.5, "fog_height": 1}], "fog_height")
    fake.weather.heat = lambda *a: calls.append(("heat",) + a)
    fake.weather.fog = lambda *a: calls.append(("fog",) + a)
    calls.clear()
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "clear", "intensity": 0, "heat": 0.8,
                                          "fog": 0.5, "fog_base": 1200}]})
    assert ("heat", 0.8, 120) in calls and ("fog", 0.5, 25, 1200, 60, (1.0, 1.0, 1.0)) in calls, calls
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "clear", "intensity": 0}]})
    assert s.state["weather"]["heat"] == 0.8 and s.state["weather"]["fog_base"] == 1200, s.state["weather"]
    calls.clear()
    s.rebind()
    assert ("heat", 0.8, 0) in calls and ("fog", 0.5, 25, 1200, 0, (1.0, 1.0, 1.0)) in calls, calls
    # Magical weather: its kinds pass, a fog's colour is checked, kept with the fog and set again after a load.
    rejected(s, [{"op": "weather", "kind": "lava"}], "kind")
    rejected(s, [{"op": "weather", "kind": "motes", "fog": 0.5, "fog_tint": [0.7, 2, 1]}], "fog_tint")
    rejected(s, [{"op": "weather", "kind": "motes", "fog": 0.5, "fog_tint": [0.7, 1]}], "fog_tint")
    rejected(s, [{"op": "weather", "kind": "motes", "fog_tint": [0.7, 0.4, 1]}], "fog_tint")   # a colour needs its fog
    calls.clear()
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "motes", "intensity": 0.6, "fog": 0.5,
                                          "fog_base": 1200, "fog_tint": [0.7, 0.4, 1.0]}]})
    assert ("set", "motes", 0.6, 10, (0, 0)) in calls and ("fog", 0.5, 25, 1200, 60, (0.7, 0.4, 1.0)) in calls, calls
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "fire", "intensity": 0.9}]})
    assert s.state["weather"]["fog_tint"] == [0.7, 0.4, 1.0], s.state["weather"]   # the mist stays violet
    calls.clear()
    s.rebind()
    assert ("set", "fire", 0.9, 0, (0, 0)) in calls and ("fog", 0.5, 25, 1200, 0, (0.7, 0.4, 1.0)) in calls, calls
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "clear", "intensity": 0, "fog": 0.3}]})
    assert s.state["weather"]["fog_tint"] is None, s.state["weather"]                # new fog without a colour: grey
    # Fog laid without a base lies under the hero then; the log keeps that height for a load.
    where = fake.player.position
    fake.player.position = (0.0, 5000.0, 0.0)
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "clear", "intensity": 0, "fog": 0.4}]})
    assert s.state["weather"]["fog_base"] == 4700.0 and s.log[-1]["ops"][0]["fog_base"] == 4700.0, s.log[-1]
    # Weather whose hours ran out is not set again on a load.
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "rain", "intensity": 0.4, "hours": 1}]})
    s.state["weather"]["until"] = 0
    # a later op does not take over the heat of timed weather
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "clear", "intensity": 0, "heat": 0.9, "hours": 1}]})
    s.apply_plan({"reason": "t", "ops": [{"op": "weather", "kind": "rain", "intensity": 0.4, "hours": 1}]})
    assert s.state["weather"]["heat"] == 0.0 and ("heat", 0.0, 120) in calls, s.state["weather"]
    s.state["weather"]["until"] = 0
    calls.clear()
    s.rebind()
    assert not any(c[0] in ("set", "heat", "fog") for c in calls), calls
    fake.player.position = where
    del fake.weather


def test_waited_for_pipe_is_reserved():
    # A pipe a rule waits for the hero to smoke is kept for him while the rule's conditions hold, then given back.
    calls = []
    fake.world.reserve_object = lambda scheme, x, z, on=True: calls.append((scheme, x, z, on)) or ("BJARNE" if on else "")
    fake.world.find_npc = lambda name: types.SimpleNamespace(position=(0, 0, 0))   # Abuyin, right there
    st._narration.clear()
    s = st.Story()
    s.state["rules"]["smoke"] = {"on": {"event": "used_object", "object": "SMOKE", "near": [6741, 2972, 1.5]},
                                 "when": ["pipe_ready"], "checks": [], "fired": False, "ops": []}
    s._tick_reservations()
    assert calls == []                                   # not filled yet: the pipe is everyone's
    s.state["flags"]["pipe_ready"] = True
    s._tick_reservations()
    assert calls == [("SMOKE", 6741.0, 2972.0, True)]    # filled: kept for the hero, the smoker gets up
    assert st._narration[-1]["voice"] == "13"            # and Abuyin tells him why
    s._tick_reservations()
    assert len(calls) == 1                               # once
    assert s.evicted == {("SMOKE", 6741.0, 2972.0): "BJARNE"}   # he waits on a bench, his routine held
    s.state["rules"]["smoke"]["fired"] = True
    s._tick_reservations()
    assert calls[-1] == ("SMOKE", 6741.0, 2972.0, False) and s.reserved == {} and s.evicted == {}   # given back
    del fake.world.reserve_object, fake.world.find_npc
    st._narration.clear()


def test_topics_extend_an_npc():
    fake.world.__init__()
    fake.dialog.__init__()
    s = st.Story()
    graph = {"start": "a", "nodes": {"a": {"line": "Aus dem Norden? Ja, davon hab ich gehört.",
                                           "choices": [{"text": "Danke.", "ends": True}], "sets": ["legend_heard"]}}}
    topic = {"op": "add_topic", "id": "legend", "npc": "PARLAN", "title": "Kennst du die Kriegsmischung?",
             "graph": graph, "unless": ["legend_heard"]}
    rejected(s, [{**topic, "npc": "NOBODY"}], "NOBODY")
    rejected(s, [{**topic, "title": " "}], "title")
    rejected(s, [{**topic, "graph": {"start": "x", "nodes": {}}}], "graph")
    s.submit("Legende", [topic])
    s.on_tick()   # applies the plan
    s.on_tick()   # shows its topic
    # The engine shows the topic in the NPC's own menu, beside his scripted ones.
    assert fake.dialog.topics["PARLAN"] == [("legend", "Kennst du die Kriegsmischung?")]
    rejected(s, [topic], "already added")
    # Chosen: the story plays it, and at its end hands the conversation back instead of closing it.
    player = graphs.Player(lambda: s.graphs_now(), s.player_flag, lambda: s.state["flags"],
                           lambda key: s.state["topics"].get(key))
    fake.dialog.who = fake.world.npcs["PARLAN"]
    fake.dialog.open = True
    fake.dialog.chosen_topic = "legend"
    for _ in range(12):
        player.on_tick()
        if player.stage == "choose":
            fake.dialog.selection = 0
    assert fake.dialog.ended_topics == 1 and fake.dialog.open and player.topic is None
    assert "Aus dem Norden? Ja, davon hab ich gehört." in fake.dialog.lines
    # The hero says the topic's title first, as with the game's own topics.
    lines = fake.dialog.lines
    assert lines.index("Kennst du die Kriegsmischung?") < lines.index("Aus dem Norden? Ja, davon hab ich gehört.")
    # Its own flag hides it: the menu loses the topic once it has been heard.
    s.on_tick()
    assert fake.dialog.topics["PARLAN"] == []
    # A topic whose conditions no longer hold cannot be played, even if an old menu still offered it.
    assert s.topic("legend") is None
    # A conversation closed in the middle of a topic leaves no topic mode behind.
    s.state["flags"]["legend_heard"] = False
    fake.dialog.open, fake.dialog.chosen_topic = True, "legend"
    player.on_tick()
    assert player.topic == "legend"
    fake.dialog.open = False
    player.on_tick()
    assert player.topic is None and player.stage == "idle"
    # An NPC removed and spawned again as the same instance gets the topics anew.
    s.on_tick()
    old_parlan = fake.world.npcs["PARLAN"]
    fake.world.npcs["PARLAN"] = Npc("PARLAN")
    fake.dialog.topics.clear()
    s.on_tick()
    assert fake.world.npcs["PARLAN"] is not old_parlan and "PARLAN" in fake.dialog.topics   # sent to the new one
    # Invalid conditions on a topic are refused when it is submitted.
    rejected(st.Story(), [{**topic, "id": "x", "checks": [{"type": "nope"}]}], "unknown check")
    s.state["flags"]["legend_heard"] = True
    s.on_tick()
    # After a world change the engine has forgotten the topics, and the story sets them again.
    s.state["flags"]["legend_heard"] = False
    fake.dialog.topics.clear()
    fake.world.generation += 1
    s.on_tick()
    assert fake.dialog.topics["PARLAN"] == [("legend", "Kennst du die Kriegsmischung?")]


def test_plans_are_all_or_nothing_where_the_game_allows():
    from dm import handover, trip
    fake.world.__init__()
    world_calls = []
    saved = handover.give, handover.take, fake.world.place_item, trip.running
    handover.give = lambda item, count=1: world_calls.append(("give", item))
    handover.take = lambda item, count=1: world_calls.append(("take", item))
    fake.daedalus.call = lambda name, *args: world_calls.append(("xp", *args))
    fake.journal = lambda *a: world_calls.append(("journal",))
    try:
        # An undoable effect fails: what ran before it is undone, and nothing that cannot be undone has run yet.
        def broken_place(*a, **k):
            raise RuntimeError("engine refused")
        fake.world.place_item = broken_place
        s = st.Story()
        try:
            s.apply_plan({"reason": "r", "ops": [{"op": "give_xp", "amount": 50}, {"op": "give_item", "instance": "ITMI_GOLD"},
                                                 {"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"}]})
            raise AssertionError("expected failure")
        except RuntimeError as err:
            assert not isinstance(err, st.PartlyApplied)
        assert world_calls == [("give", "ITMI_GOLD"), ("take", "ITMI_GOLD")] and s.log == []
        fake.world.place_item = saved[2]

        # An effect that cannot be undone fails after another one happened: the log keeps exactly what happened.
        world_calls.clear()
        def broken_journal(*a):
            raise RuntimeError("no such topic")
        fake.journal = broken_journal
        s = st.Story()
        try:
            s.apply_plan({"reason": "r", "ops": [{"op": "give_xp", "amount": 50}, {"op": "set_flag", "name": "x", "value": True},
                                                 {"op": "journal", "topic": "T", "entry": "e"}, {"op": "give_item", "instance": "ITMI_GOLD"}]})
            raise AssertionError("expected failure")
        except st.PartlyApplied:
            pass
        assert world_calls == [("give", "ITMI_GOLD"), ("xp", 50)]
        assert [o["op"] for o in s.log[0]["ops"]] == ["give_xp", "set_flag", "give_item"] and s.state["flags"]["x"]

        # Not ready: nothing happens, and a rule waits instead of failing.
        world_calls.clear()
        trip.running = lambda: True
        s = st.Story()
        try:
            s.apply_plan({"reason": "r", "ops": [{"op": "give_item", "instance": "ITMI_GOLD"}, {"op": "trip", "profile": "kriegsgesang"}]})
            raise AssertionError("expected NotReady")
        except st.NotReady:
            pass
        assert world_calls == [] and s.log == []
        s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "later", "when": [], "ops": [{"op": "trip", "profile": "kriegsgesang"}]}]})
        s._tick_rules()
        assert not s.state["rules"]["later"]["fired"] and not s.state["rules"]["later"].get("failed")
        assert s.queue == [] and all(r["ok"] for r in s.results)

        # Someone to send away must be in the world, unless the plan brings him.
        try:
            s.apply_plan({"reason": "r", "ops": [{"op": "send_npc", "instance": "GHOST", "waypoint": "WP_1"}]})
            raise AssertionError("expected NotReady")
        except (st.NotReady, st.PlanError):
            pass

        # A rule waiting for someone who is not in the world waits; it does not fail for good.
        s = st.Story()
        s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "away", "when": [],
                                             "ops": [{"op": "rename_npc", "instance": "NOV_B", "display_name": "X"}]}]})
        gone = fake.world.npcs.pop("NOV_B")
        gone.display_name = "Novize"
        s._tick_rules()
        assert not s.state["rules"]["away"].get("failed") and not s.state["rules"]["away"]["fired"]
        fake.world.npcs["NOV_B"] = gone
        s._tick_rules()
        assert s.state["rules"]["away"]["fired"] and gone.display_name == "X"

        # Replacing someone's dialogue keeps detach before attach, so he is bound at the end.
        fake.dialog.bound.clear()
        s = st.Story()
        s.apply_plan({"reason": "r", "ops": [{"op": "attach_dialogue_graph", "npc": "NOV_B", "graph": GOOD}]})
        s.apply_plan({"reason": "r", "ops": [{"op": "detach_dialogue_graph", "npc": "NOV_B"},
                                             {"op": "attach_dialogue_graph", "npc": "NOV_B", "graph": GOOD}]})
        assert fake.dialog.bound == ["NOV_B"] and "NOV_B" in s.state["graphs"]

        # A broken rule fails once, and the failure survives a save and load.
        fake.world.place_item = broken_place
        s = st.Story()
        s.apply_plan({"reason": "r", "ops": [{"op": "add_rule", "id": "bad", "when": [],
                                             "ops": [{"op": "place_item", "instance": "ITCLUE", "waypoint": "WP_1"}]}]})
        s._tick_rules()
        s._tick_rules()
        assert sum(1 for r in s.results if not r["ok"]) == 1 and s.state["rules"]["bad"]["failed"]
        s.save("atomic")
        t = st.Story()
        t.load("atomic")
        assert t.state["rules"]["bad"]["failed"]
        t._tick_rules()
        assert t.results == []
    finally:
        handover.give, handover.take, fake.world.place_item, trip.running = saved
        del fake.daedalus.call, fake.journal


for test in (test_items_with_a_use, test_carrier_pool, test_story_books, test_plans_are_all_or_nothing_where_the_game_allows, test_owed_aftercare_survives_a_save, test_topic_while_he_smokes, test_return_to_a_split_menu, test_items_of_our_own, test_item_with_a_model_of_its_own, test_give_xp, test_attack, test_npc_item, test_weather, test_refuse_talk, test_waited_for_pipe_is_reserved, test_handed_over_but_nothing_to_play, test_topics_extend_an_npc, test_trip_operation, test_rule_contents_are_checked_when_submitted, test_graph_validation, test_validation, test_apply_and_rollback, test_return_npc, test_conditional_choices, test_gamble, test_returns_to_menu, test_questions_are_asked_once, test_variant_line, test_variant_unless, test_again_line, test_conditions_as_a_flag_or_a_list, test_a_bug_in_one_stage_does_not_starve_the_tick, test_placed_item_is_checked_and_never_left_half_made, test_scene_that_does_not_open_is_given_up_by_the_clock, test_a_load_starts_clean, test_scene_and_rule, test_rule_that_answers_every_deed, test_rule_fires_on_perception, test_narration_waits_for_quiet, test_drawing_a_weapon_is_perceived,
             test_queue_waits_for_safe_point, test_save_load_does_not_reapply_world,
             test_player):
    test()
print("story tests passed")
