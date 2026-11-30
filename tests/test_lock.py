"""A cell open for typing is a claim in the file, so another instance stays out of it.

The claim is advisory: it is written when a cell opens, taken out when it closes, and a claim left by
a process that is gone is ignored. These drive the real open and close, not a marker of their own.
"""

from __future__ import annotations

import json
import socket
import time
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


def MapWith(*names: str, mark: str | None = None) -> MindMap:
    """A map in memory, for the drawing rules."""
    mm = MindMap(Node("root"))
    for name in names:
        child = mm.add_child(mm.root.id, name)
        child.mark = mark
    return mm


def config(tmp_path: Path, **lines: str) -> Path:
    path = tmp_path / "spoider.conf"
    path.write_text("".join(f"{name} = {value}\n" for name, value in lines.items()))
    return path


def claim_in(path: Path) -> dict:
    """Every instance's claim, keyed by instance."""
    return json.loads(path.read_text()).get("editing") or {}


def foreign(cell: str, who: str = "elsewhere.example:1:0") -> dict:
    return {who: {"cell": cell, "at": time.time()}}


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
        assert claim, "a text editor opening the map sees the claim"
        assert claim[INSTANCE]["cell"] == cell
        assert claim[INSTANCE]["at"] > 0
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

        assert claim_in(path) == {}
        assert json.loads(path.read_text())["root"]["children"][0]["text"] == "alpha, edited"


async def test_another_instance_having_the_cell_keeps_this_one_out(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = foreign(cell)
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        assert not app.editing, "the cell stays shut"
        assert "open in elsewhere.example" in notice(app)
        kept = claim_in(path)
        assert list(kept) == ["elsewhere.example:1:0"], "and the claim is still theirs"
        assert kept["elsewhere.example:1:0"]["cell"] == cell


async def test_a_second_press_takes_the_cell_anyway(tmp_path: Path):
    """A claim that cannot be taken is a cell nobody can edit after a crash on another machine."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = foreign(cell)
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        app.begin_edit(cell)  # the second press is the reader insisting

        assert app.editing
        assert claim_in(path)[INSTANCE]["cell"] == cell


async def test_a_claim_from_a_dead_process_is_ignored(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = foreign(cell, f"{socket.gethostname()}:999999:0")
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)

        assert app.editing, "the process that claimed it is gone"
        assert claim_in(path)[INSTANCE]["cell"] == cell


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

        assert claim_in(path) == {}
        assert json.loads(path.read_text())["root"]["children"][1]["text"] == "written meanwhile"


def test_the_claimed_cell_widens_to_hold_the_lock():
    """The lock stands where the mark would, so the cell takes the room the wider of the two needs:
    reserved whether or not it is showing, or the map would reflow as it blinked."""
    from spoider.layout import LOCK, box_width, compute, mark_cells

    mm = MapWith("alpha")
    cell = mm.root.children[0].id
    plain = box_width(mm.find(cell))
    taken = box_width(mm.find(cell), taken=cell)

    assert taken - plain == mark_cells(mm.find(cell), cell) - mark_cells(mm.find(cell))
    assert taken - plain == 3, f"the lock takes {len(LOCK)} columns and the space after it"

    emoji = MapWith("alpha", mark="⭐")
    emoji_cell = emoji.root.children[0].id
    assert box_width(emoji.find(emoji_cell), taken=emoji_cell) == box_width(
        emoji.find(emoji_cell)
    ), "an emoji mark already takes the room the lock needs"

    letter = MapWith("alpha", mark="!")
    letter_cell = letter.root.children[0].id
    assert (
        box_width(letter.find(letter_cell), taken=letter_cell)
        == box_width(letter.find(letter_cell)) + 1
    ), "a one-cell mark leaves the box a column short"

    for layout in ("spider", "branch", "column", "pyramid"):
        assert compute(mm.root, 0, layout, taken=cell).box(cell).w > compute(
            mm.root, 0, layout
        ).box(cell).w


def test_the_lock_is_drawn_where_the_mark_would_be_and_blinks():
    from spoider.layout import LOCK, compute
    from spoider.render import build_grid

    mm = MapWith("alpha", mark="⭐")
    cell = mm.root.children[0].id
    layout = compute(mm.root, 0, "branch", taken=cell)

    lit = build_grid(layout, "", taken=cell, lock_visible=True)
    dark = build_grid(layout, "", taken=cell, lock_visible=False)
    plain = build_grid(layout, "")

    assert LOCK in "".join(glyph for glyph, _ in lit.cells.values())
    assert LOCK not in "".join(glyph for glyph, _ in dark.cells.values()), "the dark half"
    assert "⭐" not in "".join(glyph for glyph, _ in lit.cells.values()), "the lock is over the mark"
    assert "⭐" in "".join(glyph for glyph, _ in plain.cells.values()), "and the mark is back after"


def test_a_picture_of_a_claimed_cell_keeps_its_columns_in_the_dark_half():
    """The blink must not move anything: the same cells, one glyph missing."""
    from spoider.layout import compute
    from spoider.render import build_grid

    mm = MapWith("alpha")
    cell = mm.root.children[0].id
    layout = compute(mm.root, 0, "branch", taken=cell)

    lit = build_grid(layout, "", taken=cell, lock_visible=True)
    dark = build_grid(layout, "", taken=cell, lock_visible=False)

    assert lit.cells.keys() == dark.cells.keys()
    assert sum(1 for at, (glyph, _) in lit.cells.items() if glyph != dark.cells[at][0]) <= 2


async def test_the_screen_shows_the_lock_over_a_cell_another_instance_has_open(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = foreign(cell)
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        if app._blink_timer is not None:
            app._blink_timer.stop()  # the phase is the test's to choose, not the clock's
        app._blink_lock(1.0)
        app.lock_visible = True
        app.view.refresh_map()
        await pilot.pause()

        assert app.locked_cells == frozenset({cell})
        shown = "".join(glyph for row in app.view.screen_cells() for glyph, _ in row)
        assert "🔒" in shown, "the lock is on the screen"


async def test_the_lock_blinks_without_this_instance_typing_anything(tmp_path: Path):
    """The lock says what another instance is doing, which is exactly when this one has no cell
    open: the tick that draws it must not wait for a caret that is not there."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = foreign(cell)
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        assert not app.editing, "nothing is open here"
        if app._blink_timer is not None:
            app._blink_timer.stop()

        app._blink_lock(1.0)   # the first half of a second: lit
        assert app.lock_visible
        shown = "".join(glyph for row in app.view.screen_cells() for glyph, _ in row)
        assert "🔒" in shown

        app._blink_lock(1.5)   # the second half: dark
        assert not app.lock_visible
        shown = "".join(glyph for row in app.view.screen_cells() for glyph, _ in row)
        assert "🔒" not in shown, "and the cell is still as wide as it was"


async def test_our_own_visit_leaves_another_instances_lock_where_it_is(tmp_path: Path):
    """The bug this was reported as: opening and leaving a cell of our own took the other
    instance's claim out of the file with it, so their lock vanished from the map."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    theirs, mine = (child.id for child in mm.root.children)
    data = json.loads(path.read_text())
    data["editing"] = {"elsewhere.example:1:0": {"cell": theirs, "at": time.time()}}
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert app.locked_cells == frozenset({theirs})

        app.begin_edit(mine)
        await pilot.pause()
        assert claim_in(path)["elsewhere.example:1:0"]["cell"] == theirs, "both claims are in the file"
        assert claim_in(path)[INSTANCE]["cell"] == mine

        app.finish_edit(commit=False)
        await pilot.pause()

        kept = claim_in(path)["elsewhere.example:1:0"]
        assert kept["cell"] == theirs, "the other instance's claim is left where it was"
        assert app.locked_cells == frozenset({theirs}), "and the lock is still on their cell"


async def test_a_cut_stack_entry_wears_the_lock_too(tmp_path: Path):
    """The panel is a document of its own, drawn by the same picture: a claim on an entry shows
    there exactly as it shows on the map."""
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "alpha")
    entry = mm.add_child(mm.root.id, "cut here")
    mm.cut_stack.append(entry)
    mm.save(path)
    data = json.loads(path.read_text())
    data["editing"] = {"elsewhere.example:1:0": {"cell": entry.id, "at": time.time()}}
    path.write_text(json.dumps(data))
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(110, 24)) as pilot:
        await pilot.pause()
        if app._blink_timer is not None:
            app._blink_timer.stop()
        await pilot.press("p")
        await pilot.pause()
        assert app.stack_open
        app._blink_lock(1.0)
        app.lock_visible = True
        app.view.refresh_map()
        await pilot.pause()

        assert entry.id in app.locked_cells
        shown = "".join(glyph for row in app.view.screen_cells() for glyph, _ in row)
        assert "🔒" in shown, "the lock is in the panel, not only on the map"


async def test_a_reload_leaves_the_reader_in_the_panel(tmp_path: Path):
    """The panel is a place somebody went to; a file that arrives while they are in it does not
    throw them back onto the map."""
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    keep = mm.add_child(mm.root.id, "alpha")
    entry = mm.add_child(mm.root.id, "cut here")
    mm.cut_stack.append(entry)
    mm.save(path)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(110, 24)) as pilot:
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        assert app.stack_open
        app.select(entry.id)

        other = MindMap.load(path)
        other.find(keep.id).text = "written meanwhile"
        other.save(path)
        app._watch_disk()
        await pilot.pause()

        assert app.stack_open, "still in the panel"
        assert app.mm.find(entry.id) is not None, "the entry is still there"
        assert app.selected == entry.id, "with the cursor where it was"


async def test_a_reload_that_empties_the_stack_closes_the_panel(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "alpha")
    entry = mm.add_child(mm.root.id, "cut here")
    mm.cut_stack.append(entry)
    mm.save(path)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(110, 24)) as pilot:
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        app.select(entry.id)

        other = MindMap.load(path)
        other.cut_stack.clear()
        other.save(path)
        app._watch_disk()
        await pilot.pause()

        assert not app.stack_open, "there is nothing left to show"
        assert app.selected == app.mm.root.id


async def test_a_claim_is_kept_fresh_while_the_cell_stays_open(tmp_path: Path):
    """The lease is only as good as the beat: an open cell says so again every BEAT seconds."""
    from spoider import claims

    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 26)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()
        first = claim_in(path)[INSTANCE]["at"]

        # a beat is due, so the next look at the lock says the claim is still this instance's
        app._beat_at = time.monotonic() - claims.BEAT - 1
        app._blink_lock(time.monotonic())
        await pilot.pause()
        second = claim_in(path)[INSTANCE]["at"]

        assert second >= first
        assert {"cell": cell, "at": second} == claim_in(path)[INSTANCE]


async def test_a_claim_inside_the_lease_still_holds_the_cell(tmp_path: Path):
    """A beat may be missed: the lease is three of them, and the lock outlives one quiet beat."""
    from spoider import claims

    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    data = json.loads(path.read_text())
    data["editing"] = {"elsewhere.example:1:0": {"cell": cell, "at": time.time() - claims.BEAT - 1}}
    path.write_text(json.dumps(data))

    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        assert cell in app.locked_cells, "one missed beat is not a dead instance"
