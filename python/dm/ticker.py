"""One clock for everything the game master runs each frame.

A module registers its tick once, with how often it wants to be called:

    from dm import ticker
    ticker.every("dm.climate", 2.0)      # dm.climate._tick(dt), every two seconds
    ticker.every("dm.story")             # every frame

The engine calls ticker.run once a frame. The tick is looked up through sys.modules each time, so reloading a module
in a running game takes effect. A tick that raises is reported once per kind of failure and the others still run.

Every tick is timed, and a module may time its own parts with ticker.record:

    scripts/pyeval 'from dm import ticker; print(ticker.report_text())'
"""

import sys
import time
import traceback

_entries = {}      # module name -> entry, in the order of registration
_stats = {}        # name -> [calls, total seconds, worst seconds, last seconds]
_reported = set()
_since = time.monotonic()


def every(module, seconds=0.0, attr="_tick"):
    """Call module.attr(dt) every so many seconds, or every frame. Safe to repeat: the last call's pace holds."""
    entry = _entries.setdefault(module, {"module": module, "next": 0.0})
    entry.update(seconds=float(seconds), attr=attr)
    _register()


def _register():
    try:
        import gothic
    except ModuleNotFoundError:   # a tool or a test without the game
        return
    if getattr(gothic, "_dm_ticker_registered", False) or not hasattr(gothic, "on_tick"):
        return
    # A game that was running before this module existed still holds each module's own registration: those go,
    # or every tick would run twice. Callbacks registered by hand (python/tools.py) go with them, once.
    legacy = [name for name in vars(gothic) if name.startswith("_dm_") and name.endswith("_registered")]
    if legacy and hasattr(gothic, "clear_tick_callbacks"):
        gothic.clear_tick_callbacks()
    gothic.on_tick(lambda dt: sys.modules["dm.ticker"].run(dt))
    gothic._dm_ticker_registered = True


def run(dt):
    frame = time.perf_counter()
    now = time.monotonic()
    for entry in list(_entries.values()):
        if now < entry["next"]:
            continue
        if entry["seconds"]:
            entry["next"] = now + entry["seconds"]
        tick = getattr(sys.modules.get(entry["module"]), entry["attr"], None)
        if tick is None:
            continue
        started = time.perf_counter()
        try:
            tick(dt)
        except Exception as err:
            report(entry["module"], err)
        record(entry["module"], time.perf_counter() - started)
    record("frame", time.perf_counter() - frame)


def report_once(key):
    """True the first time a failure of this kind is seen, so a tick that breaks does not fill the log every frame."""
    if key in _reported or len(_reported) >= 100:
        return False
    _reported.add(key)
    return True


def report(where, err):
    if report_once(f"{where}: {type(err).__name__}: {err}"):
        print(f"[dm] {where} raised:")
        traceback.print_exception(type(err), err, err.__traceback__)


def record(name, seconds):
    stat = _stats.get(name)
    if stat is None:
        stat = _stats[name] = [0, 0.0, 0.0, 0.0]
    stat[0] += 1
    stat[1] += seconds
    if seconds > stat[2]:
        stat[2] = seconds
    stat[3] = seconds


def stats():
    """What each tick has cost since the last reset, the most expensive first. Times in milliseconds; per_second is
    what it takes out of every second of play, which is what a tick called rarely and one called every frame share."""
    span = max(time.monotonic() - _since, 1e-6)
    out = [{"name": name, "calls": calls, "mean_ms": total / calls * 1000, "worst_ms": worst * 1000,
            "last_ms": last * 1000, "per_second_ms": total / span * 1000}
           for name, (calls, total, worst, last) in _stats.items() if calls]
    return sorted(out, key=lambda s: -s["per_second_ms"])


def reset():
    global _since
    _stats.clear()
    _since = time.monotonic()


def report_text():
    lines = [f"{'tick':28} {'calls':>8} {'mean ms':>9} {'worst ms':>9} {'ms per s':>9}"]
    for s in stats():
        lines.append(f"{s['name']:28} {s['calls']:8d} {s['mean_ms']:9.3f} {s['worst_ms']:9.3f} {s['per_second_ms']:9.3f}")
    return "\n".join(lines)
