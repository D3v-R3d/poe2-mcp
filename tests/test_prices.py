"""poe.ninja economy answers turned into price rows (no network)."""

from pob_mcp.tools_prices import _rows

OVERVIEW = {
    "core": {
        "items": [{"id": "divine", "name": "Divine Orb"}],
        "rates": {"exalted": 112.1, "chaos": 21.73},
        "primary": "divine",
    },
    "lines": [
        {"id": "alch", "primaryValue": 0.009958, "volumePrimaryValue": 249.3, "sparkline": {"totalChange": 157.2}},
        {"id": "ghost", "primaryValue": None},
    ],
    "items": [{"id": "alch", "name": "Orb of Alchemy"}],
}


def test_rows_give_divine_and_exalted_values() -> None:
    (row,) = _rows(OVERVIEW, "Currency")
    assert row["name"] == "Orb of Alchemy" and row["category"] == "Currency"
    assert row["divine"] == 0.01 and row["exalted"] == 1.12
    assert row["change7d"] == 157.2 and row["volume"] == 249.3
