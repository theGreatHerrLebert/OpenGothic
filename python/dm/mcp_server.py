"""MCP server through which a Director reads the game and submits story plans.

Run with the dm_runtime/mcp virtualenv. The game must be started with
OPENGOTHIC_PY_BRIDGE=1 for live tools; plot checking works without it.
"""

import json
import pathlib
import sys

from mcp.server.mcpserver import MCPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bridge  # noqa: E402
import kb_query  # noqa: E402
import knowledge  # noqa: E402
import status  # noqa: E402

CHARACTERS = pathlib.Path(__file__).resolve().parent / "characters"

mcp = MCPServer("gothic")
_call = bridge.call


@mcp.tool()
def get_recent_events(count: int = 50) -> str:
    """Recent player activity: places, conversations, items, NPCs nearby."""
    return json.dumps(_call("events", count), ensure_ascii=False)


@mcp.tool()
def get_world() -> str:
    """Current time, player location and inventory, and who is nearby."""
    return json.dumps(_call("world"), ensure_ascii=False)


@mcp.tool()
def get_weather(hours: int = 24) -> str:
    """The weather now (what falls, wind, snow lying, wet ground, who decides it) and a forecast for the next hours,
    for stories that wait for weather or bring it (the weather check and the weather op)."""
    return json.dumps(_call("weather", hours), ensure_ascii=False)


@mcp.tool()
def get_story_state() -> str:
    """Committed facts, flags, removed NPCs, active dialogues and plan results."""
    return json.dumps(_call("story_state"), ensure_ascii=False)


@mcp.tool()
def describe_name(name: str) -> str:
    """Whether a name is an NPC instance, item instance or waypoint in the game."""
    return json.dumps(_call("describe", name), ensure_ascii=False)


@mcp.tool()
def get_character(name: str) -> str:
    """A character sheet by name, for example tilo or harek."""
    path = CHARACTERS / f"{pathlib.Path(name).name.lower()}.json"
    return path.read_text(encoding="utf-8") if path.exists() else json.dumps({"error": "no such character"})


@mcp.tool()
def list_characters() -> str:
    """Names of the available character sheets."""
    return json.dumps(sorted(p.stem for p in CHARACTERS.glob("*.json")))


@mcp.tool()
def check_plot(plot: dict, conversations: dict) -> str:
    """Prove a plot is solvable and its dialogue consistent. Returns errors and warnings."""
    errors, warnings = knowledge.check(plot, conversations)
    return json.dumps({"ok": not errors, "errors": errors, "warnings": warnings}, ensure_ascii=False)


@mcp.tool()
def validate_plan(ops: list) -> str:
    """Check story operations against the game without applying them."""
    return json.dumps(_call("validate", ops), ensure_ascii=False)


@mcp.tool()
def submit_plan(reason: str, ops: list) -> str:
    """Queue validated story operations. They apply together, or not at all, at a safe moment."""
    return json.dumps(_call("submit", reason, ops), ensure_ascii=False)


@mcp.tool()
def report_status(stage: str, done: int | None = None, total: int | None = None, quest: str | None = None) -> str:
    """Show what the DM is doing on the in-game panel. Stage is schreibt, prüft, Stimmen or bereit; counts and quest title are optional.

    Works without the game. The panel clears itself after two minutes without a new report.
    """
    try:
        status.report(stage, done, total, quest)
    except ValueError as error:
        return json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False)
    return json.dumps({"ok": True, "panel": status.read()}, ensure_ascii=False)


@mcp.tool()
def clear_status() -> str:
    """Hide the in-game DM panel."""
    status.clear()
    return json.dumps({"ok": True})


@mcp.tool()
def kb_search(query: str, world: str | None = None, chapter: int | None = None, minute: int | None = None,
              kinds: list[str] | None = None, assertion: list[str] | None = None, episodes: list[str] | None = None,
              limit: int = 20, cursor: str | None = None, with_text: bool = False) -> str:
    """Search the knowledge base's curated claims about people, places and things, in German; best first.

    Each claim carries its assertion (fact, reported, belief, hypothesis, invention, needs_review), holder and
    provenance keys. Returns nothing rather than near misses. kinds (npc, faction, item, quest, place, zone, group,
    topic) looks up entities by name and says when a name is ambiguous. Invented lore in trial episodes appears only
    when the episode is named in episodes. Line text only with with_text. minute is minutes since midnight.
    """
    return json.dumps(kb_query.kb_search(query, world, chapter, minute, kinds, assertion, episodes, limit, cursor,
                                         with_text), ensure_ascii=False)


@mcp.tool()
def kb_place(place: str, chapter: int | None = None, minute: int | None = None, world: str | None = None,
             radius: float | None = None, distance: str = "3d", limit: int = 100, cursor: str | None = None,
             with_items: bool = False) -> str:
    """Who the routines send to a place at a chapter and minute of the day (scheduled, possible after some event,
    grouped per person, unknown), and the containers and doors there; lying items only with with_items.

    place is zone:<place>/<zone> (e.g. zone:taverne_kreuzung/innen), place:<place> or wp:<WORLD>/<WAYPOINT>.
    Scheduled is not presence: people walk, fight and talk. A missing chapter or minute widens the answer.
    """
    return json.dumps(kb_query.kb_place(place, chapter, minute, world, radius, distance, limit, cursor, with_items),
                      ensure_ascii=False)


@mcp.tool()
def kb_entity(name: str, world: str | None = None, chapter: int | None = None, episodes: list[str] | None = None,
              with_text: bool = False) -> str:
    """Everything the knowledge base holds about one person, faction, group, topic, item or place (a name or an id such
    as npc:BAU_970_ORLAN): who it is, what is true of it grouped by relation with facts first, what others feel or say
    about it, what it says and believes, its secrets and who knows of them. Trial episodes only when named."""
    return json.dumps(kb_query.kb_entity(name, world, chapter, episodes, with_text), ensure_ascii=False)


@mcp.tool()
def kb_gaps(place: str, episodes: list[str] | None = None) -> str:
    """What the knowledge base lacks for a place: people its routines can send there without curated claims, claims
    that rest only on invention or hypothesis (trial episodes only when named), nearby waypoints in no zone."""
    return json.dumps(kb_query.kb_gaps(place, episodes), ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
