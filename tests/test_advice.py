"""save_advice: recommendations written next to the build sheets."""

import json

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from pob_mcp import tools_advice


async def _save(**arguments):
    server = MCPServer("test")
    tools_advice.register(server)
    return await server.call_tool("save_advice", arguments)


async def test_advice_is_saved_and_tied_to_the_latest_sheet(tmp_path, monkeypatch):
    monkeypatch.setenv("POB_MCP_BUILDS_DIR", str(tmp_path))
    (tmp_path / "sheets").mkdir()
    (tmp_path / "sheets" / "20261214-145816-witch-20.json").write_text("{}")
    await _save(
        summary="Résistances trop basses.",
        advice=[
            {"title": "Prendre Raw Destruction", "kind": "passive", "gains": {"TotalDPS": 9.5}, "take_nodes": [51184]},
            {"title": "Acheter une bague de résistances", "kind": "purchase", "cost": "1 exalt", "priority": 1},
        ],
    )
    [saved] = (tmp_path / "advice").glob("*.json")
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert data["sheet"] == "20261214-145816-witch-20" and data["summary"] == "Résistances trop basses."
    assert [a["id"] for a in data["advice"]] == [1, 2] and data["advice"][0]["take_nodes"] == [51184]
    assert data["advice"][1]["status"] is None and data["advice"][1]["priority"] == 1


async def test_no_folder_or_no_advice_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("POB_MCP_BUILDS_DIR", raising=False)
    with pytest.raises(ToolError):
        await _save(summary="x", advice=[{"title": "abc"}])
    monkeypatch.setenv("POB_MCP_BUILDS_DIR", str(tmp_path))
    with pytest.raises(ToolError):
        await _save(summary="x", advice=[])
