"""Structured build advice, saved next to the build sheets for a host application's page.

After analysing a build, the model calls `save_advice` with its recommendations, each with
the gain Path of Building measured (stat deltas), what it costs, and the passives it
involves; they are written to `<POB_MCP_BUILDS_DIR>/advice/<time>.json`, tied to the latest
build sheet. A page can then list them, mark them done or declined, and highlight the
suggested passives on the tree.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

from .sheets import SHEETS_FOLDER

ADVICE_FOLDER = "advice"


class Advice(BaseModel):
    title: str = Field(min_length=3, max_length=120, description="What to do, short (in the user's language).")
    detail: str = Field(default="", max_length=1200, description="Why, and how to do it.")
    kind: Literal["passive", "gem", "item", "config", "purchase", "other"] = "other"
    gains: dict[str, float] = Field(
        default_factory=dict,
        description="Stat deltas Path of Building measured for this change, by get_stats key "
        "(e.g. {'TotalDPS': 12.5, 'Life': 40}). Leave empty rather than guess.",
    )
    cost: str | None = Field(default=None, max_length=120, description="Price or effort, e.g. '2 exalts' or '3 passive points'.")
    priority: int = Field(default=2, ge=1, le=3, description="1 = do first, 3 = nice to have.")
    take_nodes: list[int] = Field(default_factory=list, description="Passive node ids to allocate.")
    drop_nodes: list[int] = Field(default_factory=list, description="Passive node ids to refund.")


def _latest_sheet(builds: Path) -> str | None:
    sheets = sorted((builds / SHEETS_FOLDER).glob("*.json"))
    return sheets[-1].stem if sheets else None


def register(mcp: MCPServer) -> None:
    @mcp.tool()
    async def save_advice(summary: str, advice: list[Advice]) -> dict:
        """Save your recommendations for the build last loaded, so the user can see them on
        their build page (needs POB_MCP_BUILDS_DIR). Call it once per analysis, with every
        recommendation, best first: `summary` is two or three sentences on the build's state;
        each advice has a short title, the reason, the gains Path of Building measured when you
        tried the change (stat deltas, never invented), its cost, a priority (1 = first), and
        the passive node ids to take or refund if it is about the tree."""
        builds = os.environ.get("POB_MCP_BUILDS_DIR")
        if not builds:
            raise ToolError("POB_MCP_BUILDS_DIR is not set: there is nowhere to save advice.")
        if not advice:
            raise ToolError("advice is empty: give at least one recommendation.")
        folder = Path(builds).expanduser()
        now = datetime.now(timezone.utc)
        payload = {
            "version": 1,
            "savedAt": now.isoformat(timespec="seconds"),
            "sheet": _latest_sheet(folder),
            "summary": summary.strip(),
            "advice": [{"id": i + 1, "status": None, **a.model_dump()} for i, a in enumerate(advice)],
        }
        target = folder / ADVICE_FOLDER / f"{now:%Y%m%d-%H%M%S}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"saved": str(target), "count": len(advice), "sheet": payload["sheet"]}
