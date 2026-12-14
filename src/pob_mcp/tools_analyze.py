"""One-call build analysis: Path of Building measures the candidates, the model chooses.

Trying changes one tool call at a time (allocate, read stats, reload...) takes dozens of
model turns. `analyze_build` does the measuring inside PoB in one go -- every notable or
keystone within reach with its path, what each support of the main skill is worth and what
each other valid support would add, every quest reward the build does not count -- then
restores the build and returns the best candidates, ranked, with their measured gains.
"""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import Context, MCPServer

from .app_context import get_manager

ANALYSIS_TIMEOUT = 300.0
TOP = 10


def _dps_key(base: dict[str, float]) -> str:
    return "CombinedDPS" if "CombinedDPS" in base else "TotalDPS"


def _defence(gains: dict[str, float]) -> float:
    """Survival gained: effective HP when PoB computes it, else life plus energy shield."""
    if "TotalEHP" in gains:
        return gains["TotalEHP"]
    return gains.get("Life", 0) + gains.get("EnergyShield", 0)


def summarise(raw: dict[str, Any]) -> dict[str, Any]:
    """The useful part of a raw analysis, ranked (per passive point for the tree)."""
    base = raw.get("base", {})
    dps = _dps_key(base)

    def passive(entry: dict[str, Any]) -> dict[str, Any]:
        return {k: entry[k] for k in ("id", "name", "type", "cost", "stats", "gains")}

    passives = [p for p in raw.get("passives", []) if any(v > 0 for v in p["gains"].values())]
    damage = sorted(
        (p for p in passives if p["gains"].get(dps, 0) > 0),
        key=lambda p: p["gains"][dps] / p["cost"],
        reverse=True,
    )[:TOP]
    defence = sorted(
        (p for p in passives if _defence(p["gains"]) > 0),
        key=lambda p: _defence(p["gains"]) / p["cost"],
        reverse=True,
    )[:TOP]
    skill = raw.get("mainSkill", {})
    useful = sorted(
        (s for s in skill.get("additions", []) if s["gains"].get(dps, 0) > 0),
        key=lambda s: s["gains"][dps],
        reverse=True,
    )
    # Lineage supports are rare and costly: listed apart so they do not hide common ones.
    additions = [s for s in useful if not s.get("lineage")][:TOP]
    lineage = [s for s in useful if s.get("lineage")][:5]
    quests = [q for q in raw.get("quests", []) if any(v > 0 for v in q["gains"].values())]
    return {
        "base": base,
        "dps_key": dps,
        "passives_for_damage": [passive(p) for p in damage],
        "passives_for_defence": [passive(p) for p in defence],
        "main_skill_supports_now": skill.get("current", []),
        "main_skill_supports_to_add": additions,
        "lineage_supports_to_add": lineage,
        "quest_rewards_not_counted": quests,
        "notes": (
            "Gains are PoB deltas from the build as it is. A passive's cost is the points of its "
            "whole path (give save_advice the target id only). supports_now: what each current "
            "support is worth (its gains if removed, so negative). supports_to_add: a support added "
            "to the main skill -- with no free socket, it replaces the weakest current one: say so. "
            "lineage_supports_to_add: rare, costly lineage gems (price them before advising). "
            "Quest rewards: set_config var to count them if the player has done the quest."
        ),
    }


def register(mcp: MCPServer) -> None:
    @mcp.tool()
    async def analyze_build(ctx: Context, max_points: int = 8, limit: int = 40) -> dict:
        """Measure, in one call, the best improvements for the loaded build with PoB's own
        engine: the notables/keystones within `max_points` passive points (up to `limit`, the
        nearest first), ranked per point for damage and for defence; what each support gem of
        the main skill is worth and the valid supports that would add the most; the quest
        rewards the build does not count. The build is restored afterwards. Start every
        analysis with this rather than trying changes one by one; use the other tools only
        for what it does not cover (gear, other skills)."""
        bridge = await get_manager(ctx).primary()
        original = (await bridge.call("save_build_xml"))["xml"]
        try:
            raw = await bridge.call(
                "analyze_build", {"maxCost": max_points, "limit": limit}, timeout=ANALYSIS_TIMEOUT
            )
        finally:
            await bridge.call("load_build_xml", {"xml": original, "name": ""})
        return summarise(raw)
