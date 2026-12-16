# Plan: the game master's knowledge base

Status: plan, not built. Revision 2, after a Codex review (the first draft promised more than the data can carry).

## Why

A story author (me, or an author agent) today learns the world by grepping raw dumps and reading a few hand sheets. It
cannot ask "who is scheduled in the harbour at 22:00 in chapter 2", "who distrusts the militia", "who has heard of
Raven" or "what lies within 50 m of Lobart's field". Good stories (hidden layers, levers the player can pull, people
acting as one expects of them) need these questions answered with sources, fast, and honestly: an answer must say
when it does not know.

The direction follows current thinking on agentic knowledge bases: an actively maintained system whose unit is the
**claim with evidence**, not a document store with a vector index. Gothic suits this: the scripts are a closed corpus
where every spoken line has a key, and the world is temporal (hours, chapters, quest states, our own stories).

What a line key gives us is provenance, not truth: a line proves that someone *said* something. The design keeps
those apart throughout.

## What exists to build on

- `python/dm/characters/*.json` — 93 hand sheets. Paragraph fields (core, background, speech, attitudes, game_state,
  reacts_to) with an `evidence` list per field path. Our words, partly interpretation; five harbour sheets still quote
  the game and must be reworded.
- `python/dm/world_facts.json` — 79 facts (monastery, city, harbour, countryside), each with one key.
- `python/dm/places/taverne_kreuzung.json` — waypoints by zone, people by hour; `…relations.json` — 35 typed
  relations (`despises`, `trades_with`, `knows`, `fears`, `serves`, `owes`, `respects`, `rivals`, `suspects`,
  `protects`, `works_for`), five of them marked `invented: true` although they carry keys.
- `python/dm_runtime/mechanics/` (gitignored, game text): `dialogues.json` (4139 infos with conditions and effects),
  `lines.json` (18 041 lines by key), `functions.json` (3105 bodies, 1156 `RTN_` routines), `quests.json`,
  `items.json`, `npcs.json`, `npc_levels.json`, `world.jsonl` (waypoints, edges, item placements, containers, doors,
  with x/y/z).
- `python/dm/map_data.py` → `dm_runtime/map/map_data.json`: per world, insertion per chapter, routine swaps, removals,
  schedules `{from, to, activity, wp, x, z}`. **Known losses** (verified): a swap keeps only the routine name, not its
  condition; several swaps in one chapter overwrite each other; only the first insertion and removal per NPC are kept;
  `calls_in` flattens called scripts without carrying the caller's guards; y is dropped.
- `python/dm/checks.py` — the story check vocabulary, evaluated against the running game.
- `python/dm/mcp_server.py` — the `gothic` MCP server. Lore tools today: `get_character`, `list_characters`,
  `describe_name`.
- SQLite 3.42 with FTS5; numpy, torch, transformers installed.
- Rule: no game text in the repository.

## Design

### 1. The claim

One record per assertion, JSON Lines in git, one file per area or subject:

```json
{"id": "c:orlan.serves.gil_kdw",
 "subject": "npc:BAU_970_ORLAN", "predicate": "serves", "object": "faction:GIL_KDW",
 "text": "Orlan hält für die Wassermagier einen Teleportstein unter Verschluss.",
 "assertion": "fact",
 "holder": null,
 "provenance": [{"kind": "line", "key": "DIA_ADDON_ORLAN_TELEPORTSTEIN_05_02", "speaker": "npc:BAU_970_ORLAN"}],
 "valid": {"world": "NEWWORLD", "chapters": [1, 6], "conditions": null},
 "status": "active", "origin": "places/taverne_kreuzung.relations.json#0"}
```

Two independent axes:

**Provenance** — where the claim comes from. A list of entries, each one of:

| kind | what | example |
|---|---|---|
| `line` | a spoken line key, with its speaker | `DIA_…_05_02` |
| `info` | a dialogue info's condition or effect | `DIA_ORLAN_TRADE` effect gives an item |
| `script` | a function body operation | `RTN_START_970` calls `TA_STAND_DRINKING` |
| `placement` | a world.jsonl object | a container at x/y/z |
| `interpretation` | an author's reading; must list `basis` (other claim ids or keys) | "Lobart is secretly glad…" |
| `outside` | lore from outside this corpus (Gothic 1, the Barrier); `basis: []` | |

**Assertion** — what kind of statement it is:

| assertion | meaning |
|---|---|
| `fact` | true in the world, as far as the corpus shows (needs `line`/`info`/`script`/`placement` provenance whose content establishes it) |
| `reported` | someone said it; `holder` is the speaker; says nothing about truth |
| `belief` | `holder` holds it true (may be false; may name the claim it `contradicts`) |
| `hypothesis` | an author's interpretation, not established |
| `invention` | made up by us (sheet colour, story material); never presented as canon |

Rules the checker enforces:
- `fact` requires at least one non-interpretation provenance entry. An interpretation can never make a fact.
- `holder: null` is allowed only for `fact`, `hypothesis` and `invention`; `reported` and `belief` need a holder.
- An `interpretation`'s `basis` may cite keys and `fact`/`reported` claims, never another `hypothesis` or
  `invention`: summaries of summaries cannot become evidence.
- A key existing is checked; a key *supporting* the claim is not checkable by code. That is the curator's job, and the
  claim records who accepted it (`origin`, git history).
- Corroboration counts independent accounts: distinct speakers or distinct provenance kinds, not distinct keys (two
  lines of one monologue are one account).

`predicate` comes from a fixed vocabulary that starts with what the data already uses: `is`, `member_of`,
`scheduled_at`, `initially_contains`, `associated_with_quest`, `serves`, `works_for`, `trades_with`, `owns`, `owes`,
`fears`, `respects`, `despises`, `distrusts`, `rivals`, `suspects`, `protects`, `knows`, `knows_about`, `kin_of`,
`wants`. Adding one is a reviewed change to the vocabulary file.

### 2. Identity

Every id carries its type; anything physical carries its world.

| id | identity |
|---|---|
| `npc:BAU_970_ORLAN` | script instance (names are aliases only: "Bauer", "Söldner" repeat) |
| `faction:GIL_KDW` | guild constant; informal groups as `group:<slug>` defined in a group file |
| `item:ITPL_BLUEPLANT` | item definition |
| `placed:NEWWORLD/<n>` | one item placement, numbered by its line in world.jsonl, with instance and x/y/z |
| `container:NEWWORLD/<n>`, `door:NEWWORLD/<n>` | the same for containers and doors (often unnamed or duplicated) |
| `wp:NEWWORLD/NW_TAVERNE_IN_04` | a waypoint |
| `place:taverne_kreuzung`, `zone:taverne_kreuzung/innen` | hand-mapped areas and their zones |
| `quest:<name>`, `topic:<slug>` | quests from quests.json; conversation topics defined in a topic file |

Placement ids are stable only for one dump; the build manifest records the dump fingerprint, and a changed dump means
a full rebuild.

**Space:** positions in game units (cm). Queries take a world and a radius, and say whether the distance is
`horizontal` or `3d` (default 3d, so cellars and upper floors do not mix). Navigable distance over the waypoint graph is
later work.

### 3. Time and conditions

`valid` has:
- `world`, `chapters` (inclusive range), `hours` as minute windows `[[from, to]]`, wrapping midnight (a 22:00–06:00
  routine is one window, `[1320, 360]`);
- `conditions`: `{"raw": ["script guard as extracted"], "checks": [<story check objects>]}`. `raw` is never
  evaluated; `checks` are the subset translated to the checks.py vocabulary.

Every query that filters by time or state returns claims in three groups: **holds**, **does not hold**, **unknown**
(a raw condition, or a check that needs a live game that is not running). Unknown is returned, never folded into holds.
Answers in the first slice are from the original corpus, not from a save, and say so.

### 4. Layers

1. **Derived** (`kb_build.py`, automatic, rebuilt wholesale; never hand-edited). Only conservative predicates:
   - `scheduled_at` from routines, with the routine's activity, minute windows, chapters and the conditions under which
     that routine is active. Never "present": a routine names where an NPC goes for an activity, not where he is while
     walking, fighting or talking.
   - `member_of` from npcs.json; `initially_contains` from world.jsonl (containers, and items lying in places); NPC
     start inventories as `initially_carries`; `associated_with_quest` from quests.json. No `sells` or `gives` until an
     extractor can justify them from dialogue effects.
   - waypoint → zone → place only for hand-mapped places. Other waypoints have no place yet; prefix and cluster guesses
     are shown as `candidate_place`, never used as a filter.
2. **Curated** (in git): claim files written by hand or accepted from proposals. The existing sheets stay
   authoritative and are served by `get_character` unchanged until a rendered view proves it carries the same
   information; conversion is per sheet, reviewed, with each claim's `origin` naming the sheet field it came from.
3. **Story** (later): claims a story introduces, valid only in a timeline where it ran, applied by predicate and
   condition (a death ends `scheduled_at` and `wants`, not `kin_of` or past deeds). Needs save identity, reload and
   rollback defined first.

### 5. Extractor fixes (before any derived claim)

`map_data.py` (or a new `routines.py` it and the KB share):
- keep every swap with its chapter, condition and calling dialogue or script, not one name per chapter;
- keep all insertions and removals with conditions;
- carry the guards of the calling function down through `calls_in`;
- keep y;
- list dialogue-driven routines with the dialogue info that switches to them.

The map viewer keeps working from the same output (its current fields are a subset).

### 6. Build

Full rebuild every time, into a temporary file swapped in atomically: `dm_runtime/kb/kb.sqlite` (gitignored, holds
line text). A manifest table records corpus fingerprint (hash of the mechanics files and world.jsonl), extractor
version, schema version, claim-file hashes and, later, the embedding model revision. A claim whose provenance keys no
longer exist is reported `needs_review` (not deleted, not "false"); curated claims store a fingerprint of the lines
they cite so a changed line also flags them. Incremental compilation waits until full rebuilds are measurably slow.

Tables: `entities`, `aliases`, `claims`, `provenance`, `validity`, `conditions`, `positions`, FTS5 over claim text,
entity names, aliases and lines (`unicode61 remove_diacritics 2`; German compounds and inflections are tested in the
eval, not assumed handled).

### 7. Agent interface (MCP, on the `gothic` server)

First slice:
- `kb_search(query, world?, chapter?, minute?, kinds?, assertion?, limit=20, cursor?)` — SQL filters first, then FTS
  ranking. Returns claims with assertion, provenance and the holds/does-not-hold/unknown split.
- `kb_place(place_or_wp, minute, chapter, radius?)` — who is *scheduled* there then, with activity and conditions;
  objects, containers and doors within the radius. Complete result set, paginated.
- `kb_gaps(place)` — NPCs scheduled there without curated claims; relations with only `invention`/`hypothesis`
  support; waypoints not mapped to a zone.

All tools: bounded responses with a cursor, an explicit "ambiguous" result listing candidates when a name matches
several ids, and a clear error when the index is missing or older than the claim files.

Line text in responses: the index is local, but whatever the MCP returns enters the author's context and travels with
it, as grepping the dumps does today. Tools return keys plus text only where asked (`with_text`), so story drafts and
logs carry keys by default.

Later: `kb_entity`, `kb_beliefs(npc)`, `kb_lines(npc, topic)`, `kb_propose(claims, reason)` (proposals land in
`dm_runtime/kb/proposals/`, are checked, and are accepted only by a curator).

### 8. Evaluation, written first

`python/dm/kb_eval.json` (our words, gold answers as entity ids, claim ids or keys) and `kb_eval.py`, built before the
index and run on every build:

- **Structured** (complete answer sets, precision and recall): "Wer ist um 23:00 im Kapitel 1 in der Taverne
  eingeplant?", "Welche Truhen liegen im Umkreis von 10 m um Orlans Tresen?"
- **Lookup** (recall@5, MRR): "Wer hält einen Teleportstein unter Verschluss?"
- **Assertion handling**: an `invention` must not come back as `fact`; a `reported` claim must show its speaker.
- **Negative and boundary cases**: an NPC from another world; a removed NPC in a later chapter; a routine across
  midnight; minute-level windows (8:30); a conditional swap returned as unknown; an ambiguous alias ("Bauer"); a
  waypoint without coordinates; a question the KB cannot answer, which must return nothing rather than near misses.
- Timeline questions (story beliefs) are listed but marked deferred.

Thirty questions is a pilot set for catching regressions and gross gaps, not for proving small ranking gains.

### 9. Quote guard (new work)

`check_story.py` has no quote detector today. A new `quote_guard.py` scans every authored text field of claim files
(and sheets) for normalized overlap with `lines.json` (word n-grams, n ≥ 6). It is a review aid: it misses short and
edited quotes, so curation still reads the text.

## First slice, in order

1. Extractor fixes (5), with tests on a few known NPCs (Orlan, Rukhar, a farmer with chapter swaps).
2. `kb_eval.json` for the tavern and crossroads, including the negative cases.
3. Schema, id scheme, vocabulary and the claim checker, with tests.
4. Hand-map the tavern place (zones already exist in `taverne_kreuzung.json`).
5. Pilot conversion: the tavern relations and one sheet (Orlan), reviewed claim by claim with the user; the five
   `invented: true` relations become `invention`.
6. Derived layer for NEWWORLD, full rebuild into SQLite with FTS5; quote guard.
7. MCP tools `kb_search`, `kb_place`, `kb_gaps`; eval passes.

Then, decided by the eval and by use in a real story: embeddings (local multilingual model, pinned revision, cached
by content hash, measured against the FTS baseline on the lookup questions), graph expansion with validity filters
applied during traversal, more places, sheet views replacing sheets, story timelines, proposals and curation,
procedural memory from story ratings.

## Amendment after the second review

Codex's second round found revision 2 sound but under-specified in seven places. These rules override the sections
above where they differ.

### A1. Routines are a history of events, not a condition per routine

The extractor emits, per NPC, the start routine and an ordered list of **routine events**:

```json
{"npc": "BAU_973_RUKHAR", "routine": "WETTKAMPFRUKHARWON", "op": "B_STARTOTHERROUTINE",
 "source": {"kind": "dialogue", "id": "DIA_ORLAN_WETTKAMPFLAEUFT", "choice": null},
 "path": ["DIA_ORLAN_WETTKAMPFLAEUFT"], "chapter": null,
 "guarded": true, "guard_refs": ["RUKHAR", "RUKHAR_WON_WETTKAMPF"], "exclusive_with": ["<event id of the Lost branch>"]}
```

- `source.kind` is `chapter` (a chapter script, runs on entering the world in that chapter), `startup`, `dialogue`,
  `choice` (a dialogue choice function), `function` (a script function whose callers are listed in `path`) or
  `trigger` (a function no script calls: the world calls it).
- `path` is the call path from the source to the operation; `calls_in` tracks cycles per path, not with one shared
  `seen` set, so a function reached twice through different guards yields two events.
- A guard is the condition for the *event to run*. It says nothing about how long its effect lasts: a routine set by an
  event stays until another event replaces it.
- Dialogue choices nest (a choice adds further choices); the extractor walks them all, and `source.choice` names
  the innermost one. Routine operations can sit in helpers that take an NPC parameter; the extractor binds the
  argument at each call site (e.g. `B_MAKERANGERREADYFORMEETING(ORLAN)` — that one only changes armour).
- Guard pairs that are exact negations around the same operation collapse into one unguarded event.
- Routine names are normalized to upper case (`Krank` and `KRANK` are the same `RTN_KRANK_951`).
- `SELF` and `OTHER` in a dialogue resolve to the dialogue's NPC and the hero.
- Raw guard text stays in `dm_runtime/`; fixtures and claims in git carry only `guard_refs` (identifiers).

Insertions and removals are events too, and each insertion is its own body: an instance inserted twice is two NPCs.

### A2. What a query answers

Given a world, chapter and minute, each NPC's routine falls into one group:

| group | meaning |
|---|---|
| `holds` | the routine set by the last unguarded event before this chapter, and **no** event can change it in this chapter |
| `default` | the same routine, but listed events (dialogue, choice, function, trigger, or guarded chapter events) may have replaced it; each comes back in `unless` with its source and guard refs |
| `possible` | a routine some listed event may have switched to, with the events that lead to it |
| `unknown` | the corpus cannot say which routine is the default (an NPC inserted only under a guard, events whose order cannot be known) |
| `not_applicable` | wrong world, before insertion, after an unguarded removal |

Composition: a known mismatch (world, chapter, minute) decides `not_applicable` regardless of unresolved guards.
Unresolved guards never promote anything to `holds`. A translated check that is true does not discharge an
untranslated guard. Missing query parameters (no minute) widen the answer, they do not default to "now".
`not_applicable` means the claim does not apply here, never that it is false.

Offline there is no live game, so an offline check context answers `unknown` for anything the corpus cannot decide;
`checks.py` is reused only through that context, never directly.

### A3. Placement references

Curated claims never reference a bare line number. A curated reference to a placed item, container or door is
`{"world": "NEWWORLD.ZEN", "kind": "container", "instance": "...", "name": "...", "pos": [x, y, z]}`; the build
resolves it to the nearest matching object within 50 cm and fails the claim to `needs_review` when none or several
match. Derived rows may use dump-scoped ids. World ids are the dump's names (`NEWWORLD.ZEN`). NPCs are not
world-qualified: their world comes from insertion events.

### A4. Facts and corroboration

- `fact` requires a provenance entry of kind `line`, `info`, `script` or `placement` (an allowlist; `outside` and
  `interpretation` never make a fact). Passing the checker is structural; a curator still accepts each fact.
- Claims are as narrow as their evidence: "keeps a teleport stone locked for the Water Mages" is a `fact`; "serves
  the Water Mages" is a `hypothesis` with that fact as basis. The §1 example is to be read that way.
- Corroboration is not computed in the first slice. Provenance entries record a `source_event` (the dialogue info or
  function they come from), so a later count can treat entries with the same event as one account.

### A5. Evaluation gates

- Routine fixtures (`python/dm/kb_fixtures/routines.json`, written before the extractor fix) list, per case, the
  expected events and the expected group for given chapter and minute. Gold answers are worked out by hand from the
  scripts, not from any extractor output.
- The extractor fix is done when every fixture passes. The first slice is done when the routine fixtures pass, the
  structured questions in `kb_eval.json` reach precision and recall 1.0 (they are SQL over known data: anything less is
  a bug), lookup questions reach recall@5 ≥ 0.8, and every negative case abstains.
- A live spot check compares `default`/`holds` waypoints with NPC positions at the routine's hour, within a tolerance
  and allowing for walking; it is evidence, not a gate.

### A6. The map viewer

The extractor's richer output is additive. `map_data.json` keeps `routines` (one per chapter: the `holds` or
`default` routine), `spawn`, `leaves` and `[x, z]` waypoints as a legacy projection, so `inspector/map.html` keeps
working; new fields (`events`, `y`, groups) sit beside them. The viewer shows the new groups in a later step.

### A7. Smaller contracts

- **Place membership:** a hand-mapped place is its zones' waypoints plus a radius (default 15 m) around each; an
  object belongs to the place if it lies within that radius of any of its waypoints, 3D distance.
- **Freshness:** tools refuse to answer when the manifest's corpus, schema or extractor version differs from the
  current files, or claim files are newer than the index. `needs_review` claims are returned, marked, never as `fact`.
- **Vocabulary** lives in `python/dm/kb_vocabulary.json` (predicates with allowed subject and object types, groups,
  topics). Step 3 added `guards` (keeps something under lock or watch: the narrow form of the §1 example) and
  `located_in`; `scheduled_at`, `initially_contains` and `associated_with_quest` are derived only, never hand-written.
- **Vocabulary:** add `initially_carries` only when an inventory extractor exists (npcs.json has no inventories);
  deferred.
- **Search scope:** structured questions go to `kb_place` and SQL filters; FTS ranks only free-text lookup. A lookup
  with no hit above a score floor returns nothing.
- **API:** every tool takes `world`, `limit`, `cursor`; spatial tools take `distance: "3d" | "horizontal"`; text tools
  take `with_text` (default false).

### A8. What play settles (the play layer)

The game leaves much open: does Orlan, a member of the Ring, know the Water Mage Myxir? The corpus is silent. The
moment a story or an improvised answer lets Orlan say "heard of him, never met him", that question is closed for this
playthrough, and every later author must respect it, or Orlan contradicts himself. Play manifests facts that were not
tied down before.

- **Silence is not no.** The KB distinguishes *unknown* (no claim, the corpus is silent) from *decided*. Queries
  return unknown openly; an author may decide only what is unknown and not ruled out by canon or by earlier decisions.
- **Negative claims.** A claim may carry `"negated": true`: "Orlan does not know Myxir" is a claim in its own right,
  not the absence of one. The vocabulary already separates `knows` (met) from `knows_about` (heard of); the example
  is `knows_about` plus a negated `knows`.
- **What is settled is first what was said.** The spoken answer becomes a `reported` claim with the speaker as holder.
  Whether it is true is a second, separate decision of the author, recorded as a new assertion `established` (made
  up by us, now binding). Keeping them apart leaves room for hidden layers: Orlan may have met Myxir at a Ring
  meeting and keep it quiet; then the report stands and the established truth contradicts it.
- **Provenance kind `play`:** `{"kind": "play", "story": ..., "node": ..., "save": ..., "game_time": ...}`. A play
  claim is `binding` within its timeline.
- **Scope is the timeline.** Another playthrough may answer differently. Play claims live in the save's story log
  (a save keeps the log and replays it; a side file would not survive a load) and are masked outside it. The user can
  promote a play claim to fork-wide canon; it then becomes a curated claim with origin naming the play it came from.
- **Contamination.** An established claim may be cited by later stories of the same timeline as fiction-canon, never
  as game evidence: it never becomes `fact`, and an interpretation resting on it is a hypothesis about our fiction.
- **Checked before it is spoken.** An improvised answer is checked against canon facts, other play claims of the
  timeline and the speaker's knowledge (what the KB says they know or could know), as `check_story.py` does for a
  story's dialogue. A contradiction blocks the line or makes it an explicit lie (a `reported` claim that contradicts
  a fact, written deliberately).

Build order: after the first slice and the story layer. The schema allows `negated`, `established`, `play` and
`binding` from the start so nothing needs rebuilding.

### A9. Episodes: trying out lore before pinning it down

Inventions are not lore yet. Every `invention` belongs to an **episode**, a named trial of invented lore listed in
`python/dm/kb_episodes.json` with a description and a status, so ideas can be test-driven in stories before they are
pinned down (the user's rule, from the tavern pilot).

- `trial`: the episode's claims are returned only when a story or author asks for the episode by name. A story
  declares the episodes it plays in; trial lore never leaks into other stories by accident.
- `pinned`: the user adopts it; its claims become the fork's canon (still `invention`, never game evidence).
- `dropped`: its claims are `retracted`; the checker refuses active claims in a dropped episode.

Episodes are author-side and fork-wide; A8's play claims are player-side and bound to one timeline. A story that plays
in an episode and settles something in play produces play claims that name the episode too, so dropping the episode
later also tells which timelines leaned on it. Changing an episode's status is the user's decision, never an agent's.

First episodes (2026-12-15): `tavernenalltag` (who knows whom in the bar room, who runs a tab, who plays for beer)
and `vinos_flucht` (Vino drinking at the crossroads after his escape: the game has the routine but never uses it).

### First slice, revised order

0. Routine fixtures (done with this amendment) and a synthetic test for repeated guarded calls.
1. Extractor fix: routine events, insertions as bodies, removals; legacy projection for the map.
2. `kb_eval.json` for the tavern and crossroads.
3. Schema, ids, vocabulary, claim checker.
4. Hand-mapped tavern place; pilot conversion (tavern relations + Orlan), reviewed with the user.
5. Derived layer, SQLite + FTS5 build with manifest; quote guard.
6. MCP tools `kb_search`, `kb_place`, `kb_gaps`; gates in A5 pass.

Step 5 as built (2026-12-16, `kb_build.py`, `quote_guard.py`): the checker runs first; authoring errors stop the build,
while corpus drift (a cited line, info, function or NPC gone, a placed object no longer resolving, a changed speaker)
flags the claim `needs_review` and the build goes on. Line drift is judged against `dm_runtime/kb/accepted_lines.json`
(the hash of each cited line as a curator last accepted it), not against the previous build, so a flag stays until
`kb_build.py --accept <claim>`. Fingerprints (corpus, GOTHIC.DAT, extractor and its helpers, schema, places, claim
files, accepted lines) are taken before reading and compared again before the atomic swap. Derived: guild membership,
routines as `scheduled_at` (an NPC inserted only by dialogue takes the world that has the waypoint), container
contents, quest links merged per quest variable. Only curated claims are ranked by FTS; derived rows are reached by
SQL. Faction names in German live in the vocabulary for search.

Step 6 as built (2026-12-16, `kb_query.py`, `kb_eval.py`, tools on the `gothic` MCP server): first slice done, all
A5 gates pass (structured 8/8 at precision and recall 1.0, lookup recall@5 0.80 and MRR 0.70, negatives 4/4,
assertions 4/4). Search ranks curated claims by FTS5 over their text, the German labels of their predicate, the names
and sheet roles of their entities, and (weighted lower, local only) the text of the lines they cite; German compounds
and inflections are met by prefix stems and compound splits against the index's own words; a result must cover half
the query's words, else the tool abstains. Trial episodes stay hidden unless named, also in `kb_gaps`; the two
assertion questions about trial lore now name `tavernenalltag`. The two lookup misses (l6 Greg as a tenant who paid
badly and vanished, l9 guests kept away by black robes) are split across two claims or worded only in the sheets; at a
floor of 0.4 both would pass, but the floor is not tuned to the eval without a decision. `absent` in the structured
gold: a pair is forbidden in every group, a bare id only in scheduled and unknown (s1 lists Rukhar as possible).

After the first test drive (2026-12-16): `kb_entity` added (one person, faction, group, topic, item or place, grouped:
facts and traits by relation with facts first, secrets and who knows of them, what others hold, what it says and
believes; person variants such as Lares and Lares_DI are one entity). Search counts sheet roles at half weight; the
first `knows_about` claims record who knows which secret.

## Risks and open questions

- **Conditions mostly stay unknown.** Many swaps hang on script guards that only a live game can answer. The KB is
  useful anyway if it lists them honestly; evaluating them through the bridge is later work.
- **Curation is the bottleneck.** A pilot of one sheet tells us the cost per sheet before committing to 93.
- **Routine extraction may still miss cases** (routines set from dialogue effects inside called functions, `B_StartOtherRoutine` on other NPCs). The eval's boundary cases and a spot check against the live game (`world.npcs` positions at a set hour) are the guard.
- **Embeddings may not earn their place** on a small German corpus with Gothic's register; the FTS baseline decides.
