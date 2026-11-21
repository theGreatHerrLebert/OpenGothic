# Plan: fixes from the November review

Status: in progress. Source: the code review of 2026-11-21 over everything the fork adds to upstream. No cost below was
profiled; the review read the code and took two timings on one save. Each phase ends with the Python tests green, and
each engine phase with a build and a run in the game.

Done so far (2026-11-21), built and covered by the Python tests, not yet run in the game: all of phases 1 and 2; from phase 5 the three early-outs that cannot change a pixel (5.2, the glow branch of 5.3, the fire glow
of 5.1). `gothic.world.name` is new, for 1.4.

Order: robustness first because the changes are small and the failures are total; then measurement; then speed, in the
order the measurement gives. Commits are split engine / Python as usual.

## Phase 1: robustness, Python

| # | What | Where | Fix |
|---|---|---|---|
| 1.1 | A rule op raising anything but `PlanError`/`RuntimeError`/`ValueError` re-runs every frame and starves the rest of the tick, the dialogue player included | `story.py` `_tick_rules`, queue branch, `_tick` | Catch `Exception`, record `fail_rule`; one guard per stage of `_tick` so `_player.on_tick()` always runs |
| 1.2 | `place_item` with a malformed `quest` places the item, then raises before the undo exists | `story.py` `_world_place`, `_check_place` | Validate `quest` and `count` when submitted; remove the item if anything after placement fails |
| 1.3 | A list-valued `unless` on a choice raises every frame; a string `requires` is read letter by letter | `graph.py` choices, `graphs.validate` | One helper turns string-or-list into a list; validation rejects other types |
| 1.4 | A story creature that cannot be found counts as dead, so its death rules fire in another world | `creatures.py` `is_dead` | Record the world at spawn; "gone" means dead only in that world |
| 1.5 | The scene timeout counts frames: 10 s at 30 fps, 1.5 s at 200 fps | `story.py` `SCENE_OPEN_TICKS` | A deadline in seconds |
| 1.6 | `trip`, `weather`, `climate`, `observer` ticks catch only `RuntimeError`; in `trip` a miss leaves the look on and saving blocked | their `_tick` | Catch `Exception`, report once; the trip ends itself on a failure |
| 1.7 | Attributes created lazily outside `__init__` survive a load | `story.py` `weapon_drawn`, `state_held`, `narrator_quiet_until` | Initialise in `__init__` |

Tests for each: the tick error path and what still runs after it, the leaked item, choice condition types, creatures
across a world change, the timeout at two frame rates.

## Phase 2: robustness, engine

| # | What | Where | Fix |
|---|---|---|---|
| 2.1 | The bridge's directory loop can throw out of `World::tick`; it also lists the directory every frame | `pybridge.cpp` `poll`, `pythonvm.cpp` `tick` | Non-throwing iteration, inside the `try`, polled every 50 ms |
| 2.2 | A failing tick callback logs an empty error every frame | `pythonvm.cpp` `tick` | `e.restore()` before formatting; one log line per distinct error |
| 2.3 | One raising save/load callback skips the rest | `pythonvm.cpp` `notify` | A `try` per callback |
| 2.4 | The game master's block-save / block-talk flags outlive a load | `gothic.h`, `mainwindow.cpp` `onStartLoading` | Reset on load |
| 2.5 | Held routines and reserved objects are not saved | `npc.cpp`, `interactive.h` | A save writes the NPC's own routine instead of the stand-in, so a load finds him released and no format changes; Python lays the reservation again after a load, as before. Saving is no longer refused while someone waits |
| 2.6 | `daedalus.call` runs any symbol unchecked | `py_daedalus.cpp` | Require a function, check the argument count, convert before pushing |
| 2.7 | `PyItem::makeQuest` dereferences a raw pointer unchecked | `pybindings_common.h` | Validate against the live item list first |

2.5 was decided as "release before saving". Until then the story refused saving while someone waited
(`trip.saving_blocked`); that refusal is gone.

## Phase 3: measure

Built (2026-11-21), tested against the fake game, not yet run in the game: `dm/ticker.py`. The engine knows one
callback; the ten modules register with `ticker.every(module, seconds)`. Every tick and each stage of the story tick
is timed. To read it in a running game, play for a minute and then:

    scripts/pyeval 'from dm import ticker; print(ticker.report_text())'

"ms per s" is what a tick takes out of every second of play; `ticker.reset()` starts the count again. Not built: the
engine-side markers (the ticker's "frame" row covers all of Python but the dispatch) and a view in the inspector.
GPU time of the weather passes is not measured by this; that stays a before-and-after frame time in the game.

The plan as written: a shared `dm/ticker.py`: `every(seconds, fn)`, one exception policy, per-callback timing readable from the inspector.
The ten modules that carry their own tick/throttle block move onto it. Engine side: frame-time markers around
`PythonVM::tick` and the weather passes. Phases 4 and 5 are reordered by what this shows.

## Phase 4: execution speed

| # | What | Fix |
|---|---|---|
| 4.1 | Two to four extra Bullet contact tests per moving NPC per tick (`npc.cpp` `setDirection`, `tryTranslate`) | Gate only the player and nearby NPCs, one reusable probe body, early return on an unchanged rotation |
| 4.2 | `validate` deep-copies the whole state, 4.7 ms on a five-story save | Record one-field internal plans directly; copy only containers |
| 4.3 | The story tick is unthrottled and walks the rules of ended stories | Dialogue player and perceptions per frame, the rest at 10 Hz; a list of live rule ids |
| 4.4 | The full inventory is marshalled twice a frame, with about nine linear `find_npc` scans | `player.item_count(instance)` in C++; topics at 2–4 Hz |
| 4.5 | Files read on the game thread (`overlay.py`, `trip.py` settings, voice lookups) | Check the mtime first; cache lookups |
| 4.6 | Fixed overhead in `PythonVM::tick` | Cache the callback list; drain the capture only when written to |

## Phase 5: render speed

| # | What | Fix |
|---|---|---|
| 5.1 | Weather clouds: about 28 procedural noises per dense march step | Noise from a tiling 3D texture; light steps reuse the large-scale cover; the fire glow only when it is on |
| 5.2 | Snow/wet cover: five roof-map taps before the normal is looked at | `up` first, early return for walls without wetness |
| 5.3 | Ground fog: a second noise field for a glow that is usually zero | Branch on the glow; clip the ray to the fog slab |
| 5.4 | The full trip pass runs for screen snow alone | Branch on trip strength |
| 5.5 | Smaller: whole snow-trail buffer uploaded per change, trip targets never released, time wraps, point-sampled heat shimmer | As the review lists them |

Every change here is judged in the game: same weather, before and after, by eye and by frame time.

## Phase 6: code quality

Split `story.py` (op definitions by domain, plan engine and log, per-frame runtime, wiring). One item-validation helper
in the bindings; `PyPlayer` delegates to `PyNpc`. Shared noise include for the shaders. Done last, so it does not move
code under the fixes above.

## Not reviewed

The offline tools (inspector, MCP server, voice baking, playability scripts, quest miner), parts of `trip.py`, the OBJ
mesh loader and the belt rendering.
