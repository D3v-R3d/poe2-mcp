"""Export the currently loaded build back to PoB XML or a shareable code."""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import Context, MCPServer

from .app_context import get_manager


def register(mcp: MCPServer) -> None:
    @mcp.tool()
    async def export_build(ctx: Context, format: str = "xml", to_file: str | None = None) -> dict:
        """Export the currently loaded build.

        format="xml" (default) returns full PoB build XML. format="code" returns a shareable PoB
        import code (the text you'd paste into PoB's Import tab or another pobb.in-style site);
        this requires zlib to be available to the bridge -- if it isn't, use format="xml" instead.
        If `to_file` is given, the result is also written to that local path; a bare file name
        (or relative path) goes into the Builds folder named by POB_MCP_BUILDS_DIR when it is
        set, so successive exports of a character can be listed and compared later.
        """
        manager = get_manager(ctx)
        bridge = await manager.primary()
        if format not in ("xml", "code"):
            raise ValueError("format must be 'xml' or 'code'")
        if format == "xml":
            content = (await bridge.call("save_build_xml"))["xml"]
        else:
            content = (await bridge.call("save_build_code"))["code"]
        saved = None
        if to_file:
            target = Path(to_file).expanduser()
            builds_dir = os.environ.get("POB_MCP_BUILDS_DIR")
            if not target.is_absolute() and builds_dir:
                target = Path(builds_dir).expanduser() / target
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            saved = str(target)
        return {"format": format, "content": content, "savedTo": saved}
