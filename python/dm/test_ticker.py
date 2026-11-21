"""The shared tick against a fake game. Run: python3 python/dm/test_ticker.py"""

import pathlib
import sys
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
fake = types.ModuleType("gothic")
fake._tick_callbacks = []
fake.on_tick = fake._tick_callbacks.append
fake.clear_tick_callbacks = fake._tick_callbacks.clear
sys.modules["gothic"] = fake

from dm import ticker  # noqa: E402

clock = [100.0]
ticker.time = types.SimpleNamespace(monotonic=lambda: clock[0], perf_counter=lambda: clock[0])
said = []
ticker.traceback = types.SimpleNamespace(print_exception=lambda *a: said.append(a[1]))
ticker.print = lambda *a: None

calls = {"fast": 0, "slow": 0, "after": 0}


def module(name, tick):
    sys.modules[name] = types.SimpleNamespace(_tick=tick)


def broken(dt):
    raise KeyError("a bug")


module("t.fast", lambda dt: calls.__setitem__("fast", calls["fast"] + 1))
module("t.slow", lambda dt: calls.__setitem__("slow", calls["slow"] + 1))
module("t.broken", broken)
module("t.after", lambda dt: calls.__setitem__("after", calls["after"] + 1))
ticker.every("t.fast")
ticker.every("t.slow", 2.0)
ticker.every("t.broken")
ticker.every("t.after")
ticker.every("t.slow", 2.0)                       # safe to repeat
assert len(fake._tick_callbacks) == 1             # the engine knows one callback, whatever is registered

for frame in range(100):                          # five seconds at twenty frames a second
    fake._tick_callbacks[0](50)
    clock[0] += 0.05
assert calls["fast"] == 100 and calls["slow"] == 3        # at 0, 2 and 4 seconds
assert calls["after"] == 100 and len(said) == 1           # a broken tick is said once and starves nobody

# A reloaded module's new tick is the one that runs.
module("t.fast", lambda dt: calls.__setitem__("fast", -1))
fake._tick_callbacks[0](50)
assert calls["fast"] == -1

# A module that is gone is passed over.
del sys.modules["t.after"]
fake._tick_callbacks[0](50)

# Each tick is timed; a module's own parts are too.
ticker.reset()
module("t.fast", lambda dt: clock.__setitem__(0, clock[0] + 0.004))   # four milliseconds each
for frame in range(10):
    fake._tick_callbacks[0](50)
    clock[0] += 0.096
ticker.record("story.rules", 0.001)
by_name = {s["name"]: s for s in ticker.stats()}
assert by_name["t.fast"]["calls"] == 10 and abs(by_name["t.fast"]["mean_ms"] - 4.0) < 1e-6
assert abs(by_name["t.fast"]["per_second_ms"] - 40.0) < 1e-6          # 40 ms of every second, at ten frames a second
assert by_name["frame"]["calls"] == 10 and by_name["story.rules"]["calls"] == 1
assert ticker.stats()[0]["name"] in ("t.fast", "frame") and "t.fast" in ticker.report_text()

# A game that ran before the ticker existed: the modules' own registrations go, or every tick would run twice.
del fake._dm_ticker_registered
fake._tick_callbacks[:] = ["story's own", "trip's own"]
fake._dm_story_registered = True
ticker.every("t.fast")
assert len(fake._tick_callbacks) == 1 and callable(fake._tick_callbacks[0])
print("ticker ok")
