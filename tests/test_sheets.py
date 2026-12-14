"""Build sheets written next to the exports (no PoB needed: the bridge is faked)."""

import json

from pob_mcp.sheets import save_sheet


class _Bridge:
    def __init__(self, reply=None, error=None):
        self.reply, self.error = reply, error

    async def call(self, method, params=None):
        assert method == "build_sheet"
        if self.error:
            raise self.error
        return self.reply


SHEET = {
    "character": {"className": "Witch", "ascendClassName": "Infernalist", "level": 42},
    "equipment": [{"slot": "Helmet", "name": "Innsmouth"}],
    "skills": [],
}


async def test_a_sheet_is_written_in_the_builds_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("POB_MCP_BUILDS_DIR", str(tmp_path))
    path = await save_sheet(_Bridge(SHEET), {"Life": 900}, "https://pobb.in/abc")
    sheet = json.loads(open(path, encoding="utf-8").read())
    assert path.startswith(str(tmp_path / "sheets")) and path.endswith("-infernalist-42.json")
    assert sheet["name"] == "Infernalist 42" and sheet["origin"] == "https://pobb.in/abc"
    assert sheet["stats"] == {"Life": 900} and sheet["equipment"][0]["name"] == "Innsmouth"


async def test_reloading_the_same_build_writes_no_new_sheet(tmp_path, monkeypatch):
    monkeypatch.setenv("POB_MCP_BUILDS_DIR", str(tmp_path))
    first = await save_sheet(_Bridge(SHEET), {"Life": 900.5}, "import")
    again = await save_sheet(_Bridge(SHEET), {"Life": 900.5}, "https://pobb.in/abc")
    assert again == first and len(list((tmp_path / "sheets").glob("*.json"))) == 1
    changed = SHEET | {"character": SHEET["character"] | {"level": 43}}
    other = await save_sheet(_Bridge(changed), {"Life": 950.0}, "import")
    assert other != first and len(list((tmp_path / "sheets").glob("*.json"))) == 2


async def test_no_folder_or_a_failure_never_breaks_loading(tmp_path, monkeypatch):
    monkeypatch.delenv("POB_MCP_BUILDS_DIR", raising=False)
    assert await save_sheet(_Bridge(SHEET), {}, "import") is None
    monkeypatch.setenv("POB_MCP_BUILDS_DIR", str(tmp_path))
    assert await save_sheet(_Bridge(error=RuntimeError("lua")), {}, "import") is None
