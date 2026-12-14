"""Item and gem pictures for build sheets.

PoB knows each gem's icon (`grantedEffect.icon`, a game art path) but not item art. Item
art paths come from RePoE's PoE2 export (base items and uniques, by name), cached on disk
for a week. A game art path ("Art/2DItems/.../Name.dds") becomes a picture address on
poe2db's image CDN. Pictures are a convenience: any failure just leaves them out.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

IMAGE_CDN = "https://cdn.poe2db.tw/image/"
REPOE = "https://repoe-fork.github.io/poe2/"
SOURCES = {"bases": "base_items.min.json", "uniques": "uniques.min.json"}
MAX_AGE = 7 * 24 * 3600
RETRY_AFTER = 3600
USER_AGENT = "pob2-mcp (+https://github.com/D3v-R3d/poe2-mcp)"

_tables: dict[str, dict[str, str]] | None = None
_failed_at = 0.0


def picture(art_path: str | None) -> str | None:
    """Picture address for a game art path, or None."""
    if not art_path or not art_path.startswith("Art/"):
        return None
    return IMAGE_CDN + art_path.removesuffix(".dds").removesuffix(".png") + ".webp"


def _cache_dir() -> Path:
    explicit = os.environ.get("POB_MCP_CACHE_DIR")
    if explicit:
        return Path(explicit).expanduser()
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "pob2-mcp"


def _load(name: str, file: str) -> dict | list:
    path = _cache_dir() / file
    fresh = path.is_file() and time.time() - path.stat().st_mtime < MAX_AGE
    if not fresh:
        try:
            response = httpx.get(REPOE + file, timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
            response.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(response.content)
        except (httpx.HTTPError, OSError) as exc:
            if not path.is_file():
                raise
            logger.info("item art %s not refreshed (%s): using the cached copy", name, exc)
    return json.loads(path.read_text(encoding="utf-8"))


def _art_tables() -> dict[str, dict[str, str]] | None:
    """{"bases": {name: art path}, "uniques": {name: art path}}, or None when unavailable."""
    global _tables, _failed_at
    if _tables is not None:
        return _tables
    if time.time() - _failed_at < RETRY_AFTER:
        return None
    try:
        tables: dict[str, dict[str, str]] = {"ids": {}}
        for name, file in SOURCES.items():
            table: dict[str, str] = {}
            raw = _load(name, file)
            if name == "bases" and isinstance(raw, dict):
                tables["ids"] = {
                    key: entry["visual_identity"]["dds_file"]
                    for key, entry in raw.items()
                    if (entry.get("visual_identity") or {}).get("dds_file")
                }
            for entry in raw.values() if isinstance(raw, dict) else raw:
                art = (entry.get("visual_identity") or {}).get("dds_file")
                label = entry.get("name")
                if not art or not label:
                    continue
                if name == "bases" and entry.get("release_state") not in (None, "released"):
                    continue
                if name == "uniques" and entry.get("is_alternate_art"):
                    continue
                table.setdefault(label, art)
            tables[name] = table
        _tables = tables
        return tables
    except Exception as exc:  # noqa: BLE001 - pictures are optional
        _failed_at = time.time()
        logger.warning("item art unavailable: %s", exc)
        return None


def item_picture(item: dict) -> str | None:
    """Picture of an equipped item: its unique art, else its base type's."""
    tables = _art_tables()
    if tables is None:
        return None
    if item.get("rarity") in ("UNIQUE", "RELIC") and item.get("name") in tables["uniques"]:
        return picture(tables["uniques"][item["name"]])
    return picture(tables["bases"].get(item.get("base") or ""))


def gem_picture(gem: dict) -> str | None:
    """A support gem's round gem picture; an active skill's skill icon (PoB's own data)."""
    tables = _art_tables()
    if gem.get("support") and tables is not None and gem.get("gameId") in tables["ids"]:
        return picture(tables["ids"][gem["gameId"]])
    return picture(gem.get("icon"))
