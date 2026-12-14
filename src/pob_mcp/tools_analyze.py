"""One-call build analysis: Path of Building measures the candidates, the model chooses.

Trying changes one tool call at a time (allocate, read stats, reload...) takes dozens of
model turns. `analyze_build` does the measuring inside PoB in one go -- every notable or
keystone within reach with its path, what each support of the main skill is worth and what
each other valid support would add, every quest reward the build does not count -- then
restores the build and returns the best candidates, ranked, with their measured gains.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from pydantic import BaseModel, Field

from .app_context import get_manager

ANALYSIS_TIMEOUT = 300.0
TOP = 10
KEY_GAINS = (
    "CombinedDPS", "TotalDPS", "Life", "EnergyShield", "Mana", "Spirit", "TotalEHP", "Armour", "Evasion",
    "FireResist", "ColdResist", "LightningResist", "ChaosResist",
)
IDEAS_FOLDER = "pistes"


class Change(BaseModel):
    """One idea to try (from an analysis, a guide, a build seen on the web...)."""

    type: Literal["passive", "remove_passive", "support", "skill", "remove_skill", "main_skill", "item", "config"]
    label: str = Field(default="", description="Where the idea comes from or what it is, kept with the result.")
    node: int | str | None = Field(default=None, description="passive/remove_passive: node id or exact name.")
    gem: str | None = Field(default=None, description="support/skill: gem name (as in the game).")
    group: int | str | None = Field(default=None, description="Skill group index or active gem name (default: main).")
    replace: str | None = Field(default=None, description="support: the gem it replaces in the group.")
    supports: list[str] = Field(default_factory=list, description="skill: supports linked to the new skill.")
    text: str | None = Field(default=None, description="item: the item text as copied from the game.")
    slot: str | None = None
    var: str | None = Field(default=None, description="config: option id (see list_config_options).")
    value: bool | int | float | str | None = None


def _delta(before: dict[str, float], after: dict[str, float]) -> dict[str, float]:
    out = {}
    for key, value in after.items():
        if isinstance(value, (int, float)) and isinstance(before.get(key), (int, float)):
            diff = round(value - before[key], 1)
            if abs(diff) >= 0.1:
                out[key] = diff
    return out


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
        "skills": raw.get("skills", []),
        "notes": (
            "Gains are PoB deltas from the build as it is. A passive's cost is the points of its "
            "whole path (give save_advice the target id only). supports_now: what each current "
            "support is worth (its gains if removed, so negative). supports_to_add: a support added "
            "to the main skill -- with no free socket, it replaces the weakest current one: say so. "
            "lineage_supports_to_add: rare, costly lineage gems (price them before advising). "
            "Quest rewards: set_config var to count them if the player has done the quest. "
            "skills: each skill group's DPS if it were the main skill, and what the build loses "
            "without it (lossWithout: a curse, buff or aura shows there); noMeasurableEffect means "
            "PoB sees nothing it does -- a candidate to drop unless it is movement or utility."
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

    @mcp.tool()
    async def compare_skills(ctx: Context, limit: int = 15) -> dict:
        """Which other skills would hit harder: every active skill gem the character can use (at
        the highest level its level allows) is measured alone as the main skill, beside the
        current main skill without its supports, so the comparison is fair. Takes about a
        minute; the build is restored afterwards. Use it to suggest a new main skill or to say
        the current one is the right choice."""
        bridge = await get_manager(ctx).primary()
        original = (await bridge.call("save_build_xml"))["xml"]
        try:
            return await bridge.call("compare_skills", {"limit": limit}, timeout=ANALYSIS_TIMEOUT)
        finally:
            await bridge.call("load_build_xml", {"xml": original, "name": ""})

    @mcp.tool()
    async def try_changes(ctx: Context, changes: list[Change]) -> dict:
        """Measure a list of ideas in one call, each on the build as it is (it is restored in
        between and afterwards): allocate or refund a passive, add or swap a support, try a new
        skill (as the main skill, with its supports), drop a skill, equip an item, set a config
        option. Use it for ideas from guides or builds seen on the web, or anything
        analyze_build does not cover. Results are also kept in POB_MCP_BUILDS_DIR/pistes/."""
        bridge = await get_manager(ctx).primary()
        original = (await bridge.call("save_build_xml"))["xml"]
        base = (await bridge.call("get_stats", {"fields": list(KEY_GAINS)}))["stats"]
        results = []
        try:
            for change in changes:
                wanted = change.model_dump(exclude_none=True, exclude={"label"})
                entry: dict[str, Any] = {"label": change.label, "change": wanted}
                try:
                    applied = await bridge.call("apply_change", {"change": wanted})
                    after = (await bridge.call("get_stats", {"fields": list(KEY_GAINS)}))["stats"]
                    entry |= {"applied": applied.get("applied"), "gains": _delta(base, after)}
                except Exception as exc:  # noqa: BLE001 - one bad idea must not stop the others
                    entry["error"] = str(exc)
                results.append(entry)
                await bridge.call("load_build_xml", {"xml": original, "name": ""})
        finally:
            await bridge.call("load_build_xml", {"xml": original, "name": ""})
        saved = _keep_ideas(base, results)
        return {"base": base, "results": results, "savedTo": saved}


def _keep_ideas(base: dict[str, Any], results: list[dict[str, Any]]) -> str | None:
    """Tested ideas and their measured results, kept for later (and for a host page)."""
    builds = os.environ.get("POB_MCP_BUILDS_DIR")
    if not builds:
        return None
    now = datetime.now(timezone.utc)
    target = Path(builds).expanduser() / IDEAS_FOLDER / f"{now:%Y%m%d-%H%M%S}.json"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"savedAt": now.isoformat(timespec="seconds"), "base": base, "results": results}
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        return None
    return str(target)
