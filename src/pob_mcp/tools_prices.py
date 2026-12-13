"""Item prices for the current league, from poe.ninja's public PoE2 economy API.

poe.ninja documents its economy endpoints as the supported part of its API (builds and
character profiles are internal and blocked for automated clients). Only exchange
categories are covered (currency, runes, essences, soul cores, gems, omens...): poe.ninja
has no PoE2 unique-item prices. Answers are cached for `CACHE_SECONDS` per league and
category to stay a light, polite client.
"""

from __future__ import annotations

import time
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

API = "https://poe.ninja/poe2/api/economy"
USER_AGENT = "pob2-mcp (+https://github.com/D3v-R3d/poe2-mcp)"
CACHE_SECONDS = 1800
CATEGORIES = (
    "Currency",
    "Fragments",
    "Runes",
    "Essences",
    "SoulCores",
    "Idols",
    "UncutGems",
    "LineageSupportGems",
    "Expedition",
    "Ritual",
    "Delirium",
    "Breach",
    "Abyss",
)

_cache: dict[str, tuple[float, Any]] = {}


async def _get(path: str, params: dict[str, str] | None = None) -> Any:
    key = f"{path}?{sorted((params or {}).items())}"
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
        response = await client.get(f"{API}/{path}", params=params)
        response.raise_for_status()
        data = response.json()
    _cache[key] = (time.monotonic(), data)
    return data


async def current_league() -> str:
    """The current challenge league (poe.ninja lists it first)."""
    leagues = await _get("leagues")
    if not leagues:
        raise RuntimeError("poe.ninja returned no PoE2 league")
    return str(leagues[0]["id"])


def _rows(data: dict[str, Any], category: str) -> list[dict[str, Any]]:
    """One row per item: value in divine and exalted orbs, 7-day change."""
    core = data.get("core") or {}
    exalted_per_divine = (core.get("rates") or {}).get("exalted")
    names = {item["id"]: item for item in data.get("items", [])}
    names.update({item["id"]: item for item in core.get("items", [])})
    rows = []
    for line in data.get("lines", []):
        item = names.get(line.get("id"), {})
        divine = line.get("primaryValue")
        if divine is None:
            continue
        rows.append(
            {
                "name": item.get("name", line.get("id")),
                "category": category,
                "divine": round(divine, 4),
                "exalted": round(divine * exalted_per_divine, 2) if exalted_per_divine else None,
                "change7d": (line.get("sparkline") or {}).get("totalChange"),
                "volume": line.get("volumePrimaryValue"),
            }
        )
    return rows


async def prices(query: str, category: str | None = None, league: str | None = None) -> dict[str, Any]:
    league = league or await current_league()
    wanted = [c for c in CATEGORIES if category is None or c.lower() == category.lower()]
    if not wanted:
        raise ValueError(f"unknown category {category!r}; known: {', '.join(CATEGORIES)}")
    words = query.lower().split()
    found: list[dict[str, Any]] = []
    rates: dict[str, Any] = {}
    for name in wanted:
        data = await _get("exchange/current/overview", {"league": league, "type": name})
        if name == "Currency":
            rates = (data.get("core") or {}).get("rates") or {}
        found += [r for r in _rows(data, name) if all(w in r["name"].lower() for w in words)]
    found.sort(key=lambda r: -(r["volume"] or 0))
    return {
        "league": league,
        "exaltedPerDivine": rates.get("exalted"),
        "items": found[:25],
        "more": max(0, len(found) - 25),
        "source": "poe.ninja economy API (prices in divine and exalted orbs)",
    }


def register(mcp: MCPServer) -> None:
    @mcp.tool()
    async def list_leagues() -> dict:
        """PoE2 leagues known to poe.ninja; the first one is the current challenge league."""
        return {"leagues": await _get("leagues")}

    @mcp.tool()
    async def price_check(query: str, category: str | None = None, league: str | None = None) -> dict:
        """Current market price of PoE2 exchange items (currency, runes, essences, soul cores,
        uncut and lineage support gems, omens, fragments, catalysts...), from poe.ninja.

        `query`: words of the item name ("divine", "greater rune", "essence of battle").
        `category`: limit to one of Currency, Fragments, Runes, Essences, SoulCores, Idols,
        UncutGems, LineageSupportGems, Expedition, Ritual, Delirium, Breach, Abyss.
        `league`: defaults to the current challenge league. Unique items are not priced
        (poe.ninja has no PoE2 unique prices). Values are in divine and exalted orbs.
        """
        return await prices(query, category, league)
