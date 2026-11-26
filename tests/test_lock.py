"""A cell open for typing is a claim in the file, so another instance stays out of it.

The claim is advisory: it is written when a cell opens, taken out when it closes, and a claim left by
a process that is gone is ignored. These drive the real open and close, not a marker of their own.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

from spoider.app import INSTANCE, SpoiderApp
from spoider.drawers import NoticeBar
from spoider.model import MindMap, Node


def map_on_disk(path: Path, *names: str) -> MindMap:
    mm = MindMap(Node("root"))
    for name in names:
        mm.add_child(mm.root.id, name)
    mm.save(path)
    return mm


def config(tmp_path: Path, **lines: str) -> Path:
    path = tmp_path / "spoider.conf"
    path.write_text("".join(f"{name} = {value}\n" for name, value in lines.items()))
    return path


def claim_in(path: Path) -> dict | None:
    return json.loads(path.read_text()).get("editing")


def notice(app: SpoiderApp) -> str:
    band = app.query_one(NoticeBar).render()
    return band.plain if hasattr(band, "plain") else str(band)


async def test_opening_a_cell_puts_the_claim_in_the_file(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        claim = claim_in(path)
        assert claim is not None, "a text editor opening the map sees the claim"
        assert claim["cell"] == cell
        assert claim["by"] == INSTANCE
        assert claim["at"] > 0
        assert json.loads(path.read_text())["root"]["children"][0]["text"] == "alpha", (
            "and the cell's text is untouched"
        )


async def test_closing_the_cell_takes_the_claim_out(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        app._buffer.text = "alpha, edited"
        app.finish_edit(commit=True)
        await pilot.pause()

        assert claim_in(path) is None
        assert json.loads(path.read_text())["root"]["children"][0]["text"] == "alpha, edited"


async def test_another_instance_having_the_cell_keeps_this_one_out(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = {"cell": cell, "by": "elsewhere.example:1:0", "at": 1}
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        assert not app.editing, "the cell stays shut"
        assert "open in elsewhere.example" in notice(app)
        assert claim_in(path)["by"] == "elsewhere.example:1:0", "and the claim is still theirs"


async def test_a_second_press_takes_the_cell_anyway(tmp_path: Path):
    """A claim that cannot be taken is a cell nobody can edit after a crash on another machine."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = {"cell": cell, "by": "elsewhere.example:1:0", "at": 1}
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        app.begin_edit(cell)  # the second press is the reader insisting

        assert app.editing
        assert claim_in(path)["by"] == INSTANCE


async def test_a_claim_from_a_dead_process_is_ignored(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = {"cell": cell, "by": f"{socket.gethostname()}:999999:0", "at": 1}
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)

        assert app.editing, "the process that claimed it is gone"
        assert claim_in(path)["by"] == INSTANCE


async def test_a_map_nobody_follows_carries_no_claim(tmp_path: Path):
    """Two extra writes per visit are not worth it for a claim no second instance will read."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    before = path.read_bytes()
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="false"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        assert app.editing
        assert path.read_bytes() == before, "the file was not touched"


async def test_taking_the_claim_out_does_not_bury_a_change_made_meanwhile(tmp_path: Path):
    """The claim is written into the file as it stands. Writing the buffer's whole document instead
    would answer "who has this cell" by throwing away what the other side wrote."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    mine = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(mine)
        await pilot.pause()

        data = json.loads(path.read_text())
        data["root"]["children"][1]["text"] = "written meanwhile"
        path.write_text(json.dumps(data))

        app.finish_edit(commit=False)
        await pilot.pause()

        assert claim_in(path) is None
        assert json.loads(path.read_text())["root"]["children"][1]["text"] == "written meanwhile"
