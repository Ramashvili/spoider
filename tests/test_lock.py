"""A cell open for typing wears a lock beside the map, so another instance stays out of it.

The lock is advisory: a file written when a cell opens, taken out when it closes, and one left by a
process that is gone is ignored. These drive the real open and close, not a marker of their own.
"""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

from spoider import claims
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


def locks_in(path: Path) -> dict[str, str]:
    """Instance -> cell, as the directory beside the map says."""
    return claims.held(path)


def a_foreign_lock(path: Path, cell: str, who: str = "elsewhere.example:1:0") -> None:
    """Another instance saying it has this cell open, the way one would on disk."""
    claims.write(path, who, cell)


def notice(app: SpoiderApp) -> str:
    band = app.query_one(NoticeBar).render()
    return band.plain if hasattr(band, "plain") else str(band)


async def test_opening_a_cell_puts_a_lock_beside_the_map(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    before = path.read_bytes()
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        assert locks_in(path) == {INSTANCE: cell}
        assert path.read_bytes() == before, "the map itself is never written for a lock"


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

        assert locks_in(path) == {}
        assert json.loads(path.read_text())["root"]["children"][0]["text"] == "alpha, edited"


async def test_another_instance_having_the_cell_keeps_this_one_out(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    a_foreign_lock(path, cell)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()

        assert not app.editing, "the cell stays shut"
        assert "open in elsewhere.example" in notice(app)
        assert locks_in(path) == {"elsewhere.example:1:0": cell}, "and the lock is still theirs"


async def test_a_second_press_takes_the_cell_anyway(tmp_path: Path):
    """A claim that cannot be taken is a cell nobody can edit after a crash on another machine."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    a_foreign_lock(path, cell)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        app.begin_edit(cell)  # the second press is the reader insisting

        assert app.editing
        assert locks_in(path)[INSTANCE] == cell


async def test_a_claim_from_a_dead_process_is_ignored(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    a_foreign_lock(path, cell, f"{socket.gethostname()}:999999:0")
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)

        assert app.editing, "the process that claimed it is gone"
        assert locks_in(path)[INSTANCE] == cell
        assert not (claims.directory(path) / f"{socket.gethostname()}:999999:0").exists()


async def test_a_map_nobody_follows_carries_no_lock(tmp_path: Path):
    """With `hot_reload` off the reader has said the file is theirs: no lock, and no directory."""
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
        assert not claims.directory(path).exists()
        assert path.read_bytes() == before, "the map was not touched either"


async def test_a_map_nobody_follows_still_stays_out_of_a_cell_somebody_has_open(tmp_path: Path):
    """Not writing a lock is a decision not to be in the way; it is no reason to walk in."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="false"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        a_foreign_lock(path, cell)
        app._blink_lock(time.monotonic() + 2)
        await pilot.pause()

        assert cell in app.locked_cells
        app.begin_edit(cell)
        assert not app.editing, "the cell stays shut, and the press says whose it is"
        assert not claims.directory(path).joinpath(INSTANCE).exists(), "and no lock of ours was made"


async def test_a_visit_leaves_the_map_exactly_as_it_found_it(tmp_path: Path):
    """A lock is a file of its own, so opening and closing a cell cannot bury a change either."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    mine = mm.root.children[0].id
    before = path.read_bytes()
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(mine)
        await pilot.pause()
        app.finish_edit(commit=False)
        await pilot.pause()

        assert path.read_bytes() == before
        assert locks_in(path) == {}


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
    a_foreign_lock(path, cell)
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
    a_foreign_lock(path, cell)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        assert not app.editing, "nothing is open here"
        if app._blink_timer is not None:
            app._blink_timer.stop()

        app._lock_since = 1.0  # the lock arrived here, and the phase is the test's to choose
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
    a_foreign_lock(path, theirs)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        assert app.locked_cells == frozenset({theirs})

        app.begin_edit(mine)
        await pilot.pause()
        assert locks_in(path) == {"elsewhere.example:1:0": theirs, INSTANCE: mine}, (
            "both locks are in the directory"
        )

        app.finish_edit(commit=False)
        await pilot.pause()

        assert locks_in(path).get("elsewhere.example:1:0") == theirs, (
            "the other instance's lock is left where it was"
        )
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
    a_foreign_lock(path, entry.id)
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


async def test_a_lock_is_kept_fresh_while_the_cell_stays_open(tmp_path: Path):
    """The lease is only as good as the beat: an open cell says so again every BEAT seconds."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 26)) as pilot:
        await pilot.pause()
        app.begin_edit(cell)
        await pilot.pause()
        entry = claims.directory(path) / INSTANCE
        old = time.time() - claims.LEASE - 1
        os.utime(entry, (old, old))

        # a beat is due, so the next look at the lock finds it fresh again
        app._beat_at = time.monotonic() - claims.BEAT - 1
        app._blink_lock(time.monotonic())
        await pilot.pause()

        assert entry.stat().st_mtime > old + claims.LEASE
        assert locks_in(path) == {INSTANCE: cell}


async def test_a_lock_inside_the_lease_still_holds_the_cell(tmp_path: Path):
    """A beat may be missed: the lease is three of them, and the lock outlives one quiet beat."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    a_foreign_lock(path, cell)
    entry = claims.directory(path) / "elsewhere.example:1:0"
    old = time.time() - claims.BEAT - 1
    os.utime(entry, (old, old))

    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        assert cell in app.locked_cells, "one missed beat is not a dead instance"


async def test_a_peers_lock_keeps_showing_while_this_instance_types(tmp_path: Path):
    """The lock is read from the directory on every ask, never from a copy taken at some point.

    Reading it from the buffer was the bug: a buffer in a visit stops following the file, so a live
    peer's lock aged here, vanished after the lease, and the first press took the cell it was using.
    The lock in this test is written *after* this instance has mounted and is typing, so a snapshot
    taken at any earlier moment cannot contain it.
    """
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    theirs, mine = (child.id for child in mm.root.children)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.begin_edit(mine)
        await pilot.pause()
        assert app.locked_cells == frozenset(), "nobody else is in the map yet"

        a_foreign_lock(path, theirs)
        app._blink_lock(time.monotonic() + 2)  # past the once-a-second look at the directory
        await pilot.pause()
        assert theirs in app.locked_cells, "a lock written after we started is seen"
        assert app._may_open(theirs) is False, "and the first press does not take their cell"

        # the peer beats, and keeps typing while we do: the lock stays
        claims.beat(path, "elsewhere.example:1:0", theirs)
        app._blink_lock(time.monotonic() + 4)
        await pilot.pause()
        assert theirs in app.locked_cells


async def test_a_save_leaves_a_peers_lock_alone(tmp_path: Path):
    """A save writes the map. The peer's lock is not in the map, so it cannot be dropped by one."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    theirs, mine = (child.id for child in mm.root.children)
    a_foreign_lock(path, theirs)
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        app.select(mine)
        app.mm.find(mine).text = "written here"
        app._mark_dirty()
        app.action_save()
        await pilot.pause()

        assert locks_in(path).get("elsewhere.example:1:0") == theirs
        assert "editing" not in json.loads(path.read_text())


async def test_a_peers_save_does_not_take_this_instances_history(tmp_path: Path):
    """A save writes the cursor too, so a peer's save moves the file with nothing else changed.

    Keeping the history across that is the difference between following a file and being handed a
    new document: nothing here was reloaded, and three steps back are still three steps.
    """
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha", "beta")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        for step in range(3):
            app._push_undo()
            app.mm.find(cell).text = f"alpha {step}"
        app.action_save()
        await pilot.pause()
        assert len(app._undo) == 3

        theirs = MindMap.load(path)
        theirs.cursor = mm.root.children[1].id  # they saved from another cell
        theirs.save(path)
        app._watch_disk()
        await pilot.pause()

        assert len(app._undo) == 3, "the history is where it was"
        assert app.mm.find(cell).text == "alpha 2", "and so is the text"
        assert app.mm.cursor == theirs.cursor, "the cursor came across quietly"


async def test_a_quit_that_is_called_off_keeps_the_lock(tmp_path: Path):
    """The lock goes with the editor, not with the question: answering no to saving stays here."""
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
        assert locks_in(path) == {}

        app.begin_edit(cell)
        await pilot.pause()
        assert locks_in(path) == {INSTANCE: cell}

        app._buffer.text = "still editing"
        await pilot.press("ctrl+x")  # a dirty buffer asks before it leaves
        await pilot.pause()
        assert app.is_running, "the question is up"
        assert locks_in(path) == {INSTANCE: cell}, "and the lock is still ours"


async def test_a_lock_arrives_lit_and_blinks_from_that_moment(tmp_path: Path):
    """A lock's first half-second is the half the eye needs: dark first reads as an empty cell."""
    path = tmp_path / "map.spoider"
    mm = map_on_disk(path, "alpha")
    cell = mm.root.children[0].id
    app = SpoiderApp(path, demo=False, config_path=config(tmp_path, hot_reload="true"))
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        if app._blink_timer is not None:
            app._blink_timer.stop()

        a_foreign_lock(path, cell)
        app._claim_read_at = 0.0  # a look at the directory is due
        app._blink_lock(100.0)  # a moment nothing shares with the epoch
        await pilot.pause()

        assert app.locked_cells == frozenset({cell})
        assert app.lock_visible, "it is lit the moment it appears"

        app._blink_lock(100.0 + 0.5)
        assert not app.lock_visible, "and a half-second later it is dark, as it blinks"
        app._blink_lock(100.0 + 1.0)
        assert app.lock_visible
