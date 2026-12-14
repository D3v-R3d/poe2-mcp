"""Structured build advice, saved next to the build sheets for a host application's page.

After analysing a build, the model calls `save_advice` with its recommendations, each with
the gain Path of Building measured (stat deltas), what it costs, and the passives it
involves; they are written to `<POB_MCP_BUILDS_DIR>/advice/<time>.json`, tied to the latest
build sheet. A page can then list them, mark them done or declined, and highlight the
suggested passives on the tree.

The tool checks what it can rather than trusting the model: an advice without a measured
gain is refused; passives are checked against the build the sheet shows, a passive to take
gets the whole path PoB would allocate to reach it (a lone far-away node is not advice), and
one to refund must be allocated.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from .app_context import get_manager
from .sheets import SHEETS_FOLDER

ADVICE_FOLDER = "advice"


class Advice(BaseModel):
    title: str = Field(min_length=3, max_length=120, description="What to do, short (in the user's language).")
    detail: str = Field(default="", max_length=1200, description="Why, and how to do it.")
    kind: Literal["passive", "gem", "item", "config", "purchase", "other"] = "other"
    gains: dict[str, float] = Field(
        default_factory=dict,
        description="Stat deltas Path of Building measured for this change, by get_stats key "
        "(e.g. {'TotalDPS': 12.5, 'Life': 40}). Required: at least one positive delta.",
    )
    cost: str | None = Field(default=None, max_length=120, description="Price or effort, e.g. '2 exalts'.")
    priority: int = Field(default=2, ge=1, le=3, description="1 = do first, 3 = nice to have.")
    take_nodes: list[int] = Field(
        default_factory=list,
        description="Passive node ids to allocate: the target notable/keystone is enough, the path to it is added.",
    )
    drop_nodes: list[int] = Field(default_factory=list, description="Allocated passive node ids to refund.")


def _latest_sheet(builds: Path) -> Path | None:
    sheets = sorted((builds / SHEETS_FOLDER).glob("*.json"))
    return sheets[-1] if sheets else None


def unmeasured(advice: list[Advice]) -> list[str]:
    """Titles of the advice with no positive measured gain."""
    return [a.title for a in advice if not any(v > 0 for v in a.gains.values())]


async def complete_paths(bridge, advice: list[Advice]) -> list[str]:
    """Give each passive to take its full path from the build; return what is wrong (unknown
    or unreachable nodes, refunds of nodes not allocated), empty when all is well."""
    ids = sorted({n for a in advice for n in a.take_nodes + a.drop_nodes})
    if not ids:
        return []
    found = {n["id"]: n for n in (await bridge.call("node_paths", {"ids": ids}))["nodes"]}
    problems: list[str] = []
    for a in advice:
        path: list[int] = []
        for node in a.take_nodes:
            info = found.get(node, {})
            if not info.get("known"):
                problems.append(f"{a.title}: node {node} does not exist in this tree")
            elif info.get("allocated"):
                problems.append(f"{a.title}: node {node} is already allocated")
            elif not info.get("reachable"):
                problems.append(f"{a.title}: node {node} cannot be reached from this build")
            else:
                path += [step for step in info["path"] if step not in path]
        a.take_nodes = path
        for node in a.drop_nodes:
            if not found.get(node, {}).get("allocated"):
                problems.append(f"{a.title}: node {node} to refund is not allocated")
        if a.kind == "passive" and a.take_nodes and not a.cost:
            a.cost = f"{len(a.take_nodes)} points"
    return problems


def register(mcp: MCPServer) -> None:
    @mcp.tool()
    async def save_advice(ctx: Context, summary: str, advice: list[Advice]) -> dict:
        """Save your recommendations for the build last loaded, so the user can see them on
        their build page (needs POB_MCP_BUILDS_DIR). Call it once per analysis, with every
        recommendation, best first: `summary` is two or three sentences on the build's state;
        each advice has a short title, the reason, the gains Path of Building measured when you
        tried the change (get_stats before/after; at least one positive delta, never an
        estimate), its cost, a priority (1 = first), and for the tree the target passive ids to
        take (the path to them is added) or allocated ones to refund. Advice that is not
        measured is refused: measure it, or leave it out."""
        builds = os.environ.get("POB_MCP_BUILDS_DIR")
        if not builds:
            raise ToolError("POB_MCP_BUILDS_DIR is not set: there is nowhere to save advice.")
        if not advice:
            raise ToolError("advice is empty: give at least one recommendation.")
        missing = unmeasured(advice)
        if missing:
            raise ToolError(
                "No measured gain for: " + "; ".join(missing) + ". Try each change in Path of Building "
                "(get_stats before and after) and put the deltas in `gains`, or leave it out: nothing was saved."
            )
        folder = Path(builds).expanduser()
        sheet = _latest_sheet(folder)
        if any(a.take_nodes or a.drop_nodes for a in advice):
            bridge = await get_manager(ctx).primary()
            # Paths are computed on the build the page shows, not on a build left modified by tries.
            if sheet is not None and sheet.with_suffix(".xml").is_file():
                xml = sheet.with_suffix(".xml").read_text(encoding="utf-8")
                await bridge.call("load_build_xml", {"xml": xml, "name": ""})
            problems = await complete_paths(bridge, advice)
            if problems:
                raise ToolError("Passives to fix (nothing was saved): " + "; ".join(problems))
        now = datetime.now(timezone.utc)
        payload = {
            "version": 1,
            "savedAt": now.isoformat(timespec="seconds"),
            "sheet": sheet.stem if sheet else None,
            "summary": summary.strip(),
            "advice": [{"id": i + 1, "status": None, **a.model_dump()} for i, a in enumerate(advice)],
        }
        target = folder / ADVICE_FOLDER / f"{now:%Y%m%d-%H%M%S}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"saved": str(target), "count": len(advice), "sheet": payload["sheet"]}
