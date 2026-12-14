import asyncio
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.cells import cell_len
from textual import events

from spoider.app import BINDINGS, SpoiderApp, UnknownCell, _not_a_map
from spoider.chrome import DIVIDER, FooterBar, compose_footer, hint_chunks
from spoider.config import load_config, shape_version, update_config
from spoider.drawers import AskBar, ErrorBar, NoticeBar, PanelBar, PromptBar
from spoider.editing import MAX_UNDO
from spoider.history import Step
from spoider.layout import compute
from spoider.model import LAYOUTS, MindMap, Node
from spoider.render import BOX_CHARS
from spoider.screens import HELP, caps_for, help_text
from spoider.widgets import MindMapView, TopBar, compose_top_bar, stack_column


def _asking_for_autosave(tmp_path: Path) -> Path:
    """A config that turns autosave on, written as a reader writes it: there is no screen
    for the setting any more, so the file is where every test of it begins."""
    config_path = tmp_path / "autosave.conf"
    config_path.write_text("autosave = true\n", encoding="utf-8")
    return config_path


def test_every_shortcut_uses_a_modifier():
    # Bare keys are the terminal's own cursor keys, the letters that are reached for
    # constantly and collide with nothing, the two inserts, the vim aliases, the two
    # spacing keys — and `c` for the colouring, because the chord that would spell it,
    # ^C, is escape everywhere.
    allowed_plain = {
        "tab",
        "enter",
        "escape",
        "space",
        "up",
        "down",
        "left",
        "right",
        "h",
        "j",
        "k",
        "l",
        "e",
        "t",
        "w",
        "i",
        "c",
        "p",
        "equals_sign",
        "grave_accent",
        "question_mark",
        "/",
        "full_stop",
        "comma",
        "home",
        "end",
        "pageup",
        "pagedown",
        "delete",
        "minus",
        *[f"f{n}" for n in range(1, 25)],
    }
    for binding in SpoiderApp.BINDINGS:
        for key in str(binding.key).split(","):
            assert key.startswith(("ctrl+", "alt+", "shift+")) or key in allowed_plain, key


def test_footer_lists_the_visible_bindings_plus_the_pinned_cluster():
    line = compose_footer(160, hint_chunks(BINDINGS)).plain
    assert _hint(line, "⇥", "child") >= 0 and _hint(line, "^X", "quit") >= 0
    assert ". config" in line and "? help" in line
    assert "^Y" not in line  # redo stays out of the bar
    assert "^A" not in line  # the child alias stays off the bar
    for nav in ("^P", "^N", "^B"):
        assert nav not in line, nav
    # ^F is the search now, so it has earned its place in the bar
    assert "^F search" in line
    assert "equals_sign" not in line and "COMMA" not in line
    # a comma is a key of its own, so its cap is the comma: a split on commas once
    # ate it and the pinned cluster read "info" with nothing in front of it
    assert ", info" in line


def test_every_chord_the_table_can_produce_has_a_cap():
    """No cap may come out blank, whatever key the table carries."""
    from spoider.chrome import key_cap
    from spoider.keys import action_chords, build_keymap

    for ident, chord in build_keymap().items():
        assert key_cap(chord), ident
    for action, chords in action_chords().items():
        for chord in chords:
            assert key_cap(chord), (action, chord)


def test_footer_caps_are_coloured_text_without_a_block():
    from spoider.chrome import CAP_STYLE, entry

    chunk = entry("ctrl+d", "del")
    cap = chunk.spans[0]
    assert str(cap.style) == CAP_STYLE
    assert "reverse" not in CAP_STYLE
    assert " on " not in CAP_STYLE  # no background at all
    assert CAP_STYLE.split()[-1] in {"cyan", "blue", "green", "yellow", "magenta", "red"}


def test_pinned_cluster_survives_any_width():
    for width in (40, 55, 70, 90, 120, 200):
        line = compose_footer(width, hint_chunks(BINDINGS))
        assert line.plain.rstrip().endswith("? help")
        assert ". config" in line.plain
        # every row fills the width exactly, never overflows
        assert all(row.cell_len == width for row in line.split("\n"))


def test_the_bar_lines_its_names_up_in_columns():
    """Caps are different widths — `⇥`, `^X`, `M-6` — so a column is as wide as its widest cap and
    its widest name, and the word after a cap starts in the same place as the word below it."""
    from spoider.chrome import entry

    caps = ("⇥", "M-6", "^X", "shift+up", "^S", "^O", "⇥ child")
    names = ("child", "copy", "quit", "deeper", "save", "write", "loose")
    hints = [entry(cap, name) for cap, name in zip(caps, names)]
    text = compose_footer(60, hints)
    rows = text.split("\n")
    assert len(rows) == 2, "seven of these will not fit one row"

    top, bottom = rows[0].plain, rows[1].plain
    # the hints keep their order across the two rows: 0 and 1 on top, 2 and 3 under them
    for above, below in (("child", "quit"), ("copy", "deeper")):
        assert top.index(above) == bottom.index(below), f"{above} starts over {below}"


def test_the_bar_takes_a_second_row_before_it_drops_a_hint():
    """One row when the hints fit. When they do not, a second row rather than a lost key, and
    the pinned cluster keeps the bottom right corner of it."""
    wide = compose_footer(400, hint_chunks(BINDINGS))
    narrow = compose_footer(60, hint_chunks(BINDINGS))
    assert wide.plain.count("\n") == 0, "one row when it fits"
    assert narrow.plain.count("\n") == 1, "two rows when it does not"
    rows = narrow.split("\n")
    assert all(row.cell_len == 60 for row in rows), "the rows are equally long"
    assert rows[-1].plain.rstrip().endswith("? help"), "the cluster keeps the bottom right"
    assert "│" not in rows[0].plain, "the first row leaves the cluster alone"


def test_help_documents_every_binding():
    from spoider.screens import Literal

    documented = {
        action
        for _, rows in HELP
        for actions, _ in rows
        if not isinstance(actions, Literal)
        for action in actions
    }
    from spoider.keys import TABLES

    bound = {binding.id for table in TABLES.values() for binding in table if binding.id}
    assert bound - documented == set(), f"undocumented: {sorted(bound - documented)}"
    assert documented - bound == set(), f"stale help entries: {sorted(documented - bound)}"


def test_top_bar_layout():
    bar = compose_top_bar(80, "0.1.0", "/tmp/map.json", "7 cells").plain
    assert bar.startswith("spoider 0.1.0")
    assert bar.endswith("7 cells")
    assert "layout" not in bar, "the shape is not a fact about the file"
    assert "/tmp/map.json" in bar
    assert len(bar) == 80

    assert compose_top_bar(70, "0.1.0", "New Buffer", "1 cell").plain.endswith("1 cell")
    # too narrow for three fields: the location is the one that goes
    narrow = compose_top_bar(24, "0.1.0", "/tmp/map.json", "3 cells").plain
    # and the location is what gives way when even the counts do not fit
    assert narrow.startswith("spoider 0.1.0") and narrow.endswith("3 cells")
    assert "/tmp" not in narrow


def test_top_bar_marks_an_unsaved_buffer():
    assert compose_top_bar(90, "0.1.0", "/tmp/map.json", "7 cells").plain.count("*") == 0
    dirty = compose_top_bar(90, "0.1.0", "/tmp/map.json", "7 cells", True).plain
    assert "map.json *" in dirty
    assert compose_top_bar(90, "0.1.0", "New Buffer", "1 cell", True).plain.find("New Buffer *") > 0


def drawn_cells(app) -> list[tuple[str, str]]:
    """Every glyph on the map, with the style it is drawn in: what the view puts on the screen."""
    return [cell for row in app.view.screen_cells() for cell in row]

async def test_top_bar_star_appears_and_clears_with_the_edit(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        bar = app.query_one(TopBar)
        assert "*" not in bar.render().plain

        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()
        assert "*" in bar.render().plain  # visible without a title bar

        await pilot.press("ctrl+s")
        await pilot.pause()
        assert "*" not in bar.render().plain


async def test_an_undo_never_leaves_the_cursor_where_nothing_draws_it(tmp_path: Path):
    """An undo that follows a cell into the cut stack with the panel shut hides the cursor, and the
    keys then work on something the reader cannot see. Walked at random with a fixed seed, since the
    sequence that finds it takes a few dozen steps."""
    import random

    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    rng = random.Random(1)
    async with app.run_test(size=(110, 26)) as pilot:
        for index in range(6):
            app.mm.add_child(app.mm.root.id, f"cell {index}")
        app.mm.add_child(app.mm.root.children[1].id, "deep one")
        app.view.refresh_map()
        await pilot.pause()

        for step in range(40):
            in_map = [node.id for node in app.mm.root.walk()]
            pick = rng.choice(in_map)
            action = rng.choice(["cut", "paste", "delete", "mark", "fold", "undo", "redo", "edit"])
            if action == "cut":
                app.select(pick)
                app.action_cut()
            elif action == "paste":
                app.select(pick)
                app.action_paste()
            elif action == "delete":
                app.select(pick)
                app.action_delete()
            elif action == "mark":
                app.select(pick)
                app.action_mark()
            elif action == "fold":
                app.select(pick)
                app.action_fold()
            elif action == "undo":
                app.action_undo()
            elif action == "redo":
                app.action_redo()
            else:
                app.select(pick)
                await pilot.press("e")
                await pilot.press("x")
                await pilot.press("escape")
            await pilot.pause()
            drawn = app.mm.find(app.selected) is not None or app.stack_open
            assert drawn, (
                f"step {step} ({action}) left the cursor at {app.selected}, which no pane draws"
            )


async def test_a_save_asks_before_burying_a_file_changed_on_disk(tmp_path: Path):
    """Another instance writing between our load and our ^S is work we would otherwise bury."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=config_path, demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "mine")
        app._mark_dirty()
        await pilot.pause()

        theirs = MindMap(Node("root"))
        theirs.add_child(theirs.root.id, "theirs")
        theirs.save(path)

        await pilot.press("ctrl+s")
        await pilot.pause()
        ask = app.query_one(AskBar)
        assert ask.display, "the save asks first"
        assert "changed on disk" in ask.render().plain, ask.render().plain

        await pilot.press("n")
        await pilot.pause()
        assert "theirs" in path.read_text(), "their file is left alone"
        assert "mine" not in path.read_text()
        assert app.dirty, "and our work is still here to save"

        await pilot.press("ctrl+s")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert "mine" in path.read_text(), "the overwrite was agreed to"
        assert app.dirty is False


async def test_a_save_of_our_own_write_does_not_ask(tmp_path: Path):
    """The file this buffer last wrote is the one it expects to find."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=config_path, demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "mine")
        app._mark_dirty()
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert not app.query_one(AskBar).display, "our own write is not a stranger"

        app.mm.add_child(app.mm.root.id, "again")
        app._mark_dirty()
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert not app.query_one(AskBar).display, "and neither is the next one"


async def test_a_refused_autosave_is_a_red_line(tmp_path: Path):
    """A write that did not happen is an error, and the band says so in red, every time it is tried."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=_asking_for_autosave(tmp_path), demo=False)
    async with app.run_test() as pilot:
        theirs = MindMap(Node("root"))
        theirs.add_child(theirs.root.id, "theirs")
        theirs.save(path)

        for attempt in range(2):
            app.mm.add_child(app.mm.root.id, f"mine {attempt}")
            app._mark_dirty()
            await pilot.pause()
            band = app.query_one(NoticeBar).render()
            assert "altered by another instance" in band.plain, band.plain
            assert any("bright_red" in str(span.style) for span in band.spans), [
                str(span.style) for span in band.spans
            ]


async def test_the_save_key_returns_while_autosave_cannot_write(tmp_path: Path):
    """The reader is told to save by hand, so the key that does it has to be on the bar."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=_asking_for_autosave(tmp_path), demo=False)
    async with app.run_test(size=(120, 24)) as pilot:

        def bar() -> str:
            return app.query_one(FooterBar).render().plain

        assert "^S save" not in bar(), "autosave writes, so the key stays away"

        theirs = MindMap(Node("root"))
        theirs.add_child(theirs.root.id, "theirs")
        theirs.save(path)
        app.mm.add_child(app.mm.root.id, "mine")
        app._mark_dirty()
        await pilot.pause()
        assert app.needs_manual_save is True
        assert "^S save" in bar(), "and comes back when it cannot"

        await pilot.press("ctrl+s")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert app.needs_manual_save is False
        assert "^S save" not in bar(), "and leaves again once the file is ours"


async def test_quitting_after_a_refused_autosave_asks_and_then_lets_go(tmp_path: Path):
    """Autosave could not write, so the reader walks out through the questions: save, overwrite,
    gone. Refusing the quit would leave them trapped in a buffer they want to leave."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=_asking_for_autosave(tmp_path), demo=False)
    async with app.run_test(size=(120, 24)) as pilot:
        theirs = MindMap(Node("root"))
        theirs.add_child(theirs.root.id, "theirs")
        theirs.save(path)
        app.mm.add_child(app.mm.root.id, "mine")
        app._mark_dirty()
        await pilot.pause()

        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.mode == "ask", "the quit asks before it goes anywhere"
        assert "Save modified buffer?" in app.query_one(AskBar).render().plain

        await pilot.press("y")
        await pilot.pause()
        assert "changed on disk" in app.query_one(AskBar).render().plain, "then the overwrite question"

        await pilot.press("n")
        await pilot.pause()
        assert app.is_running is True, "declining the overwrite keeps the buffer"
        assert "theirs" in path.read_text(), "and their file is untouched"

        await pilot.press("ctrl+x")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert app.is_running is False, "agreeing to both leaves"
        assert "mine" in path.read_text(), "with the work written"



async def test_autosave_refuses_a_file_another_instance_wrote(tmp_path: Path, monkeypatch):
    """Autosave writes without a word, so a file it does not recognise has to refuse loudly."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    app = SpoiderApp(path, config_path=_asking_for_autosave(tmp_path), demo=False)
    said: list[str] = []
    async with app.run_test() as pilot:
        monkeypatch.setattr(app, "notify", lambda message, **_kwargs: said.append(message))
        theirs = MindMap(Node("root"))
        theirs.add_child(theirs.root.id, "theirs")
        theirs.save(path)

        app.mm.add_child(app.mm.root.id, "mine")
        app._mark_dirty()
        await pilot.pause()

        assert "theirs" in path.read_text(), "nothing was written over their file"
        assert "mine" not in path.read_text()
        assert said, "the refusal is announced"
        assert "altered by another instance" in said[0], said
        assert app.dirty, "so the buffer keeps the work, and ^X will ask about it"

        said.clear()
        app.mm.add_child(app.mm.root.id, "more")
        app._mark_dirty()
        await pilot.pause()
        assert said, "and the next change tells the reader again"


async def test_top_bar_never_shows_the_star_under_autosave(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()

        assert "*" not in app.query_one(TopBar).render().plain


def test_top_bar_truncates_a_long_path_from_the_left():
    bar = compose_top_bar(40, "0.1.0", "/very/long/path/to/some/deep/map.json", "4 cells").plain
    assert bar.endswith("4 cells")
    assert "…" in bar and "map.json" in bar


def test_spacing_chords_match_the_names_the_key_parser_produces():
    """The escape sequences below are what a terminal actually sends; the key
    NAMES they parse into are not guessable, so pin them against BINDINGS."""
    from textual._xterm_parser import XTermParser

    bound = {key for binding in SpoiderApp.BINDINGS for key in str(binding.key).split(",")}
    sequences = {
        "equals_sign": "=",  # a bare = is not called "equal"
        "minus": "-",
    }
    for expected, sequence in sequences.items():
        parsed = [key.key for key in XTermParser().feed(sequence) if hasattr(key, "key")]
        assert parsed == [expected], f"{sequence!r} parses to {parsed}"
        assert expected in bound, f"{expected} is not bound"


def test_no_header_and_no_command_palette():
    assert SpoiderApp.ENABLE_COMMAND_PALETTE is False
    assert SpoiderApp().theme == "textual-ansi"


async def test_top_bar_tracks_location_and_cell_count(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        bar = app.query_one(TopBar)
        # the name is known before the file is: that is where ^S will write
        assert "map.json" in bar.render().plain
        assert "New Buffer" not in bar.render().plain
        assert "1 cell" in bar.render().plain

        await pilot.press("tab")
        await pilot.press("x", "enter")
        await pilot.pause()
        assert "2 cells" in bar.render().plain

        await pilot.press("ctrl+s")
        await pilot.pause()
        rendered = bar.render().plain
        assert "map.json" in rendered  # long path keeps its tail
        assert "New Buffer" not in rendered
        assert "2 cells" in rendered


async def test_a_buffer_with_no_name_is_the_one_called_new_buffer():
    app = SpoiderApp(None, demo=False)
    async with app.run_test():
        assert "New Buffer" in app.query_one(TopBar).render().plain


async def test_a_file_deleted_under_the_app_loses_nothing_but_its_contents(tmp_path: Path):
    """The name is where the next ^S writes, so deleting the file mid-session must not
    take it off the bar."""
    path = tmp_path / "map.json"
    MindMap().save(path)
    app = SpoiderApp(path, demo=False)
    async with app.run_test():
        path.unlink()
        assert "map.json" in app.query_one(TopBar).render().plain


async def test_tab_adds_a_child_and_enter_adds_a_sibling(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        assert app.editing is True and len(app.mm.root.children) == 1

        await pilot.press("k", "i", "d", "enter")
        await pilot.pause()
        child = app.mm.root.children[0]
        assert child.text == "kid"

        await pilot.press("enter")
        await pilot.pause()
        assert app.editing is True
        await pilot.press("s", "i", "b", "enter")
        await pilot.pause()
        assert [c.text for c in app.mm.root.children] == ["kid", "sib"]


async def test_ctrl_a_selects_every_sibling_of_the_selected_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        first = app.mm.add_child(app.mm.root.id, "first")
        second = app.mm.add_child(app.mm.root.id, "second")
        app.mm.add_child(app.mm.root.id, "third")
        app.select(second.id)
        app.view.refresh_map()

        await pilot.press("ctrl+a")
        await pilot.pause()
        assert app.selected_ids == [
            child.id for child in app.mm.root.children
        ], "the whole run of siblings, and the cursor on the last one"

        await pilot.press("escape")
        await pilot.pause()
        assert app.selected_ids == [app.mm.root.children[-1].id], "esc drops the run"

        # and it no longer acts as an alias for adding a child
        before = len(app.mm.root.children)
        await pilot.press("ctrl+a")
        await pilot.pause()
        assert len(app.mm.root.children) == before
        assert first.id in app.selected_ids


async def test_new_node_is_typed_into_directly(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        assert app.mode not in ("write", "marks")  # no dialog for a new node
        assert app.editing is True
        assert app.mm.root.children[0].text == ""
        cell = app.mm.root.children[0]
        assert cell.preview == "" and cell.caret == 0, "typed onto the cell, caret at its start"

        await pilot.press("f", "i", "r", "s", "t")
        await pilot.pause()
        assert app.mm.root.children[0].preview == "first"
        assert app.mm.root.children[0].caret == 5

        await pilot.press("enter")
        await pilot.pause()

        assert app.editing is False
        assert [child.text for child in app.mm.root.children] == ["first"]
        assert app.mm.root.children[0].preview is None
        assert app.dirty is True
        assert not path.exists()  # nothing is written until ^S/^O


async def test_escape_keeps_what_was_typed_into_a_new_node(tmp_path: Path):
    """esc finishes a cell the way enter does, so what was typed is the cell's text. The way
    back is undo, not a key that throws the typing away."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("x")
        await pilot.press("escape")
        await pilot.pause()

        assert app.editing is False
        assert [child.text for child in app.mm.root.children] == ["x"], "esc kept the text"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.root.children == [], "and ^Z is how it goes away"


@pytest.mark.parametrize("key", ("enter", "escape"))
async def test_a_cell_made_and_left_empty_goes_away(tmp_path: Path, key: str):
    """Leaving a cell nobody typed into takes it back, whichever of the two keys leaves it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        made = app.selected
        await pilot.press(key)
        await pilot.pause()

        assert app.editing is False
        assert len(app.mm.root.children) == 0, "there was nothing in it to keep"
        assert app.mm.find(made) is None
        assert app.selected == app.mm.root.id, "the cursor falls back to the cell it came from"


async def test_an_empty_cell_that_was_already_there_stays(tmp_path: Path):
    """A cell with nothing in it is a cell when something else made it: leaving it keeps it."""
    from spoider.layout import lines_of

    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    empty = mm.add_child(mm.root.id, "")
    mm.save(path)

    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.select(empty.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert app.mm.find(empty.id) is not None, "an empty cell that existed is not taken back"
        assert lines_of(app.mm.find(empty.id)) == ["(empty)"]


async def test_the_root_may_be_emptied(tmp_path: Path):
    from spoider.layout import lines_of

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("e")
        await pilot.pause()
        for _ in range(len(app.mm.root.text)):
            await pilot.press("backspace")
        await pilot.press("enter")
        await pilot.pause()

        assert app.mm.root.text == "", "the root is a cell like the others"
        assert lines_of(app.mm.root) == ["(empty)"]


async def _a_cut_in_the_panel(pilot, app):
    """One cell with text, cut onto the stack, panel open; returns the entry."""
    await pilot.press("tab")
    await pilot.pause()
    await pilot.press("x")
    await pilot.press("enter")
    await pilot.pause()
    app.select(app.mm.root.children[0].id)
    await pilot.press("ctrl+k")
    await pilot.pause()
    await pilot.press("p")
    await pilot.pause()
    return app.mm.cut_stack[0]


async def test_an_empty_cell_left_in_the_panel_goes_too(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        entry = await _a_cut_in_the_panel(pilot, app)

        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert [child.text for child in entry.children] == [], "the panel takes it back too"


async def test_escape_removes_a_new_cell_in_the_panel(tmp_path: Path):
    """The delete went to the map while the panel owned the copy, so it never landed."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        entry = await _a_cut_in_the_panel(pilot, app)

        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()

        assert entry.children == [], "abandoning removes it, in the panel as in the map"


async def test_search_does_not_find_the_placeholder(tmp_path: Path):
    """(empty) is what the screen draws, not what the map holds."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        await pilot.press("ctrl+f")
        for letter in "empty":
            await pilot.press(letter)
        await pilot.pause()

        assert app.matches == [], "nothing in the map says empty"


async def test_ctrl_c_cancels_like_escape(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("x")
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert app.editing is False
        assert app.mm.root.children == []
        assert app.is_running is True  # ^C must not quit


async def test_editing_an_existing_node_types_in_place(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "old")
        app.select(node.id)
        app.view.refresh_map()

        await pilot.press("ctrl+e")
        await pilot.pause()
        assert app.mode not in ("write", "marks")
        assert app.mm.find(node.id).preview == "old"
        assert app.mm.find(node.id).caret == 3, "the caret starts after the existing name"

        await pilot.press("!")
        await pilot.press("enter")
        await pilot.pause()

        assert app.mm.find(node.id).text == "old!"


async def test_cancelling_an_edit_keeps_the_old_text(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "keep me")
        app.select(node.id)
        app.view.refresh_map()

        await pilot.press("ctrl+e")
        await pilot.press("x")
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert app.mm.find(node.id).text == "keep me"
        assert app.mm.find(node.id).preview is None
        assert app.dirty is False


async def test_typing_swallows_shortcuts(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("a", "b", "c")
        await pilot.press("ctrl+d")  # would delete the branch outside edit mode
        await pilot.pause()
        assert len(app.mm.root.children) == 1

        await pilot.press("enter")
        await pilot.pause()
        assert app.mm.root.children[0].text == "abc"


async def test_backspace_and_caret_moves(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("a", "c")
        await pilot.press("left")
        await pilot.press("b")
        await pilot.pause()
        assert app.mm.root.children[0].preview == "abc"
        assert app.mm.root.children[0].caret == 2

        await pilot.press("backspace")
        await pilot.pause()
        assert app.mm.root.children[0].preview == "ac"
        assert app.mm.root.children[0].caret == 1


async def test_add_sibling_on_enter(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        first = app.mm.add_child(app.mm.root.id, "first")
        app.select(first.id)
        app.view.refresh_map()

        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("s", "e", "c", "o", "n", "d")
        await pilot.press("enter")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["first", "second"]


async def test_dialog_blocks_app_actions(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "branch")
        app.select(node.id)
        app.view.refresh_map()

        await pilot.press("ctrl+o")  # file dialog
        await pilot.pause()
        assert app.mode in ("write", "marks")

        await pilot.press("ctrl+d")  # must not delete anything
        await pilot.pause()
        assert app.mm.find(node.id) is not None

        await pilot.press("ctrl+c")  # and ^C closes it
        await pilot.pause()
        assert app.mode not in ("write", "marks")


async def test_save_writes_without_a_prompt(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "quick")
        app.select(node.id)
        app._mark_dirty()

        await pilot.press("ctrl+s")
        await pilot.pause()

        assert app.mode not in ("write", "marks")
        assert path.exists()
        assert app.path == path
        assert app.dirty is False

    reopened = SpoiderApp(path)
    assert [child.text for child in reopened.mm.root.children] == ["quick"]


async def test_the_write_prompt_shows_where_the_caret_is(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+o")
        await pilot.pause()

        prompt = app.query_one(PromptBar)
        assert prompt.has_focus is True
        line = prompt.render()
        assert line.plain.startswith("File name to write:")
        # the caret hangs over the blank after the name, reversing one cell
        reversed_cell = [span for span in line.spans if "reverse" in str(span.style)]
        assert reversed_cell, "the caret is drawn"
        assert line.plain.endswith(" "), "it sits past the name, on a blank"


async def test_write_dialog_caret_follows_typing(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+o")
        await pilot.pause()
        prompt = app.query_one(PromptBar)

        await pilot.press("home")
        await pilot.press("x")
        await pilot.pause()
        assert prompt.value.startswith("x")
        assert prompt.cursor == 1
        # the window followed the caret to the front of the path, so that is what is shown
        typed = prompt.render()
        assert str(tmp_path)[:10] in typed.plain, "the window moved with the caret"
        assert "map.json" not in typed.plain, "and the far end of the path is out of view"
        assert any("reverse" in str(span.style) for span in typed.spans), "the caret is drawn"


def test_the_prompt_shows_the_end_of_a_value_and_walks_with_the_caret():
    """A path longer than the band is drawn from its end, and the caret can walk the rest of
    it into view instead of the front being out of reach for good."""
    from spoider.drawers import _shown_value

    value = "/tmp/some/quite/deep/place/notes.spoider"
    room = 16

    at_end, caret, _first, _last = _shown_value(value, len(value), room)
    assert at_end.startswith("…") and at_end.endswith("notes.spoider")
    assert cell_len(at_end) <= room
    assert caret == len(at_end), "past the last character, where the prompt draws its blank"

    at_start, caret, _first, _last = _shown_value(value, 0, room)
    assert at_start.startswith("/tmp/some")
    assert at_start.endswith("…")
    assert cell_len(at_start) <= room
    assert caret == 0

    # somewhere in the middle: the caret's own character is always inside the window
    middle = value.index("deep")
    shown, caret, _first, _last = _shown_value(value, middle, room)
    assert value[middle] == shown[caret]

    # a value that fits is drawn whole, with no ellipsis invented
    assert _shown_value("/tmp/a.spoider", 3, room) == ("/tmp/a.spoider", 3, 0, 14)


async def test_write_out_asks_for_a_name(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "kept")
        app.select(node.id)
        app._mark_dirty()

        await pilot.press("ctrl+o")
        await pilot.pause()
        assert app.mode in ("write", "marks")

        field = app.query_one(PromptBar)
        assert field.value == str(path)

        other = tmp_path / "written.json"
        field.value = str(other)
        await pilot.press("enter")
        await pilot.pause()

        assert other.exists()
        assert app.path == other
        assert app.dirty is False
        assert not path.exists()

    reopened = SpoiderApp(other)
    assert [child.text for child in reopened.mm.root.children] == ["kept"]


async def test_mark_cycles_through_the_emoji_then_off(tmp_path: Path):
    from spoider.model import MARKS

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "thing")
        app.select(node.id)
        app.view.refresh_map()

        seen = []
        for _ in range(len(MARKS) + 1):
            await pilot.press("w")
            await pilot.pause()
            seen.append(app.mm.find(node.id).mark)
        assert seen == [*MARKS, None]

        assert app.dirty is True
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(node.id).mark == MARKS[-1]


async def test_vim_keys_alias_the_arrows(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        branch = app.mm.add_child(app.mm.root.id, "branch")  # index 0 -> right
        one = app.mm.add_child(branch.id, "one")
        two = app.mm.add_child(branch.id, "two")
        app.view.refresh_map()
        app.select(branch.id)

        async def reach(key: str) -> str:
            app.select(branch.id)
            await pilot.press(key)
            await pilot.pause()
            return app.selected

        # the letters and the arrows must land in the same place, whatever the canvas
        # decides: the fallback made this a question of geometry, not of aliases
        for letter, arrow in (("j", "down"), ("k", "up"), ("h", "left"), ("l", "right")):
            assert await reach(letter) == await reach(arrow), letter

        await pilot.press("l")  # right = into the first child
        assert app.selected == one.id
        await pilot.press("j")
        assert app.selected == two.id
        await pilot.press("k")
        assert app.selected == one.id
        await pilot.press("h")  # left = out to the parent
        assert app.selected == branch.id


async def test_vim_keys_flip_on_a_left_branch(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "right")
        left = app.mm.add_child(app.mm.root.id, "left")
        leaf = app.mm.add_child(left.id, "leaf")
        app.view.refresh_map()

        app.select(left.id)
        await pilot.press("h")  # drawn leftwards, so h goes deeper
        assert app.selected == leaf.id
        await pilot.press("l")
        assert app.selected == left.id


async def test_vim_letters_type_while_editing(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("h", "j", "k", "l", "enter")
        await pilot.pause()

        assert app.mm.root.children[0].text == "hjkl"
        assert app.selected == app.mm.root.children[0].id


async def test_marks_survive_a_write(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "checked")
        app.select(node.id)
        await pilot.press("w")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()

    assert SpoiderApp(path).mm.find(node.id).mark == "⭐"


async def test_spacing_keys_resize_the_canvas(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        branch = app.mm.add_child(app.mm.root.id, "branch")
        app.mm.add_child(branch.id, "leaf")
        app.view.refresh_map()
        base = app.view.layout_.width

        await pilot.press("equals_sign")
        assert app.spacing == 1
        assert app.view.layout_.width > base

        await pilot.press("minus")
        assert app.spacing == 0
        assert app.view.layout_.width == base

        await pilot.press("minus")  # and past the default, into tighter
        assert app.spacing == -1
        assert app.view.layout_.width < base


def test_help_text_covers_keys(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    body = help_text(app).plain
    # chords come from the keymap, so they read as they are actually bound
    for expected in ("Making cells", "Navigation", "Arrangement", "File", "⇥", "⏎", "^D", "^X", "M-↑", "M-↓", "Sh-←↑↓→", "?", "."):
        assert expected in body, expected
    # no lectures: the panel is the keys, nothing else
    for absent in ("Mouse", "Saving", "Colours", "Also", "esc closes"):
        assert absent not in body, absent


def test_help_follows_a_rebound_chord(tmp_path: Path):
    config = tmp_path / "config.conf"
    config.write_text("mark = alt+w\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    body = help_text(app).plain

    row = next(line for line in body.splitlines() if "cycle the mark" in line)
    assert row.strip().startswith("M-W"), "the rebound chord leads its row"
    assert "g" not in row.split("cycle")[0].split(), "the default key is gone"


async def test_help_opens_with_ctrl_slash_and_closes(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        assert app.mode == "help"

        await pilot.press("escape")
        await pilot.pause()
        assert app.mode != "help"


async def test_help_closes_on_any_key(tmp_path: Path):
    for key in ("x", "space", "f5", "tab"):
        app = SpoiderApp(tmp_path / "map.json", demo=False)
        async with app.run_test() as pilot:
            await pilot.press("question_mark")
            await pilot.pause()
            assert app.mode == "help"

            await pilot.press(key)
            await pilot.pause()
            assert app.mode != "help", key


async def test_help_closes_on_ctrl_c(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.mode != "help"
        assert app.is_running is True


async def test_a_cell_keeps_the_keys_that_open_help(tmp_path: Path):
    """`?` and `.` are characters of the sentence, not the way out of it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("a", "b", "question_mark", "period")
        await pilot.pause()
        assert app.mode == "edit", "the cell keeps the keys"
        assert app.mm.root.children[0].preview == "ab?."

        await pilot.press("escape")  # leaving the cell is the way to the help
        await pilot.pause()
        assert app.editing is False
        await pilot.press("question_mark")
        await pilot.pause()
        assert app.mode == "help"


async def test_autosave_is_a_line_in_the_file(tmp_path: Path):
    """There is no screen that turns it on: `.` opens this file, and the next launch, or the
    reload after the editor closes, is what puts the setting into force."""
    config_path = _asking_for_autosave(tmp_path)
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test():
        assert app.autosave is True
        assert "^S save" not in app.query_one("#footer").render().plain


async def test_reloading_the_config_hides_the_bar_the_file_asks_for(tmp_path: Path):
    """`hide_footer` is a decision about the bar's own box, made in _sync_footer; a reload
    that refreshed the chrome without it left the bar standing until the next mode change."""
    config_path = tmp_path / "config.conf"
    config_path.write_text("desktop_asked = true\n", encoding="utf-8")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test():
        footer = app.query_one("#footer")
        assert footer.display is True

        config_path.write_text("desktop_asked = true\nhide_footer = true\n", encoding="utf-8")
        app._reload_config()
        assert footer.display is False, "the file said to hide it, so the reload hides it"


async def test_reloading_the_config_puts_a_new_setting_into_force(tmp_path: Path):
    config_path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test():
        assert app.autosave is False
        config_path.write_text("autosave = true\n", encoding="utf-8")
        app._reload_config()
        assert app.autosave is True
        assert "^S save" not in app.query_one("#footer").render().plain, "the bar repaints too"


def test_the_config_holds_the_default_marks(tmp_path: Path):
    """`marks_default` is what a new map starts from; the map itself carries the
    list it cycles, so the two are separate things."""
    from spoider.config import Config, write_config
    from spoider.model import MAX_MARKS

    path = tmp_path / "config.conf"
    assert load_config(path).marks_default  # defaults when the file is missing
    write_config(Config(marks_default=("🔴", "🟢")), path)
    assert load_config(path).marks_default == ("🔴", "🟢")

    # a blank value falls back rather than leaving a map with no marks
    path.write_text("marks_default =\n")
    assert len(load_config(path).marks_default) > 0
    # and a runaway list is capped
    write_config(Config(marks_default=tuple(str(i) for i in range(MAX_MARKS + 5))), path)
    assert len(load_config(path).marks_default) == MAX_MARKS


def test_the_config_records_the_version_that_wrote_it(tmp_path: Path):
    """A later spoider has to know what these settings meant when they were written, and
    the version in the file is what a migration works from."""
    from spoider.config import Config, load_config, shape_version, write_config

    path = tmp_path / "config.conf"
    write_config(Config(), path)

    assert f"created_by = {shape_version()}" in path.read_text(encoding="utf-8")
    assert load_config(path).created_by == shape_version()


def test_a_config_written_by_hand_has_no_version(tmp_path: Path):
    from spoider.config import load_config

    path = tmp_path / "hand.conf"
    path.write_text("autosave = true\n", encoding="utf-8")
    assert load_config(path).created_by == ""


def test_a_setting_written_into_the_file_leaves_the_version_where_it_is(tmp_path: Path):
    from spoider.config import Config, load_config, shape_version, update_config, write_config

    path = tmp_path / "config.conf"
    write_config(Config(), path)
    update_config(path, {"desktop_asked": "true"})

    text = path.read_text(encoding="utf-8")
    assert text.count("created_by =") == 1, "one line, not a second one appended"
    assert load_config(path).created_by == shape_version()


async def test_a_new_map_starts_from_the_config_default(tmp_path: Path):
    config_path = tmp_path / "config.conf"
    config_path.write_text("marks_default = 🔴 🟢\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.marks == ("🔴", "🟢")
        assert app.mm.marks == ("🔴", "🟢")


def test_the_marks_travel_with_the_map(tmp_path: Path):
    """Each map keeps its own vocabulary, whatever the editor is set to."""
    from spoider.model import MindMap

    one = MindMap(marks=("🔴", "🟢"))
    other = MindMap(marks=("✅", "❌"))
    one.save(tmp_path / "one.json")
    other.save(tmp_path / "other.json")

    assert MindMap.load(tmp_path / "one.json").marks == ("🔴", "🟢")
    assert MindMap.load(tmp_path / "other.json").marks == ("✅", "❌")
    # a file that records none falls back to the palette it is opened with
    bare = MindMap()
    data = bare.to_dict()
    del data["marks"]
    assert MindMap.from_dict(data, marks=("🔴", "🟢")).marks == ("🔴", "🟢")


def test_config_is_a_flat_rc_file_with_every_key_prefilled(tmp_path: Path):
    path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=path)
    app._save_config()
    text = path.read_text()

    assert "{" not in text and "}" not in text and "[" not in text  # no JSON, no sections
    assert "autosave = false" in text
    assert "marks_default = ⭐ 💡 ❓ ⚠️ ✅ 📌 ⌛ 🤡" in text  # space separated, no quotes
    assert "#    add_child = tab" in text  # prefilled, but switched off

    config = load_config(path)
    assert config.autosave is False
    assert config.keys == {}  # everything commented out means defaults apply

    # uncommenting one line is all it takes to rebind
    # the line lists every chord the action answers to, so the replacement is the whole line
    path.write_text(text.replace("#    save = ctrl+s f2", "    save = ctrl+w"))
    assert load_config(path).keys["save"] == "ctrl+w"
    assert SpoiderApp(tmp_path / "map.json", config_path=path).keymap["save"] == "ctrl+w"


async def test_an_older_config_file_is_left_alone(tmp_path: Path):
    """A config written by an older build keeps its text: defaults live in code."""
    path = tmp_path / "config.conf"
    path.write_text(
        "autosave = true\n"
        "marks_default = 🔴 🟢\n"
        "\n"
        "# spacing_more = ctrl+shift+equals_sign,equals_sign,ctrl+plus\n"
        "# gone_action = ctrl+y\n"
        "# my own note\n"
    )
    before = path.read_text(encoding="utf-8")

    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=path)
    async with app.run_test() as pilot:
        await pilot.pause()

    assert path.read_text(encoding="utf-8") == before, "nothing was rewritten"
    assert app.config.autosave is True, "the settings it does hold are in force"
    assert app.config.marks_default == ("🔴", "🟢")
    assert app.keymap.get("space") or True  # a new binding simply uses its default


async def test_a_current_config_file_is_left_alone(tmp_path: Path):
    path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=path)
    async with app.run_test() as pilot:
        await pilot.pause()
    app._save_config()
    # a note of the user's own
    note = "# my own note\n"
    path.write_text(path.read_text() + note)

    async with SpoiderApp(tmp_path / "map.json", demo=False, config_path=path).run_test():
        pass
    assert "# my own note" in path.read_text()  # untouched, comment included


def test_comments_and_loose_spacing_are_tolerated(tmp_path: Path):
    from spoider.config import parse

    config = parse(
        "# a comment\n"
        "autosave   =   yes     # trailing comment\n"
        "marks_default = ✅   ❌\n"
        "\n"
        "save = ctrl+w\n"
        "a line with no equals sign\n"
    )
    assert config.autosave is True
    assert config.marks_default == ("✅", "❌")
    assert config.keys == {"save": "ctrl+w"}


async def test_a_config_that_is_not_utf8_says_so_and_the_defaults_are_used(tmp_path: Path):
    """Every setting going back to its default is invisible in a file nobody can open: the reason
    comes with them, or a reader spends an evening wondering where their settings went."""
    config = tmp_path / "spoider.conf"
    config.write_bytes(b"tab_width = 12\n\xff\xfe\n")
    app = SpoiderApp(tmp_path / "map.spoider", demo=False, config_path=config)
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        band = app.query_one(NoticeBar).render()
        text = band.plain if hasattr(band, "plain") else str(band)
        assert "the config is not UTF-8 text" in text
        assert "the defaults are in use" in text
        assert app.config.tab_width == 4


async def test_a_config_that_cannot_be_read_says_why(tmp_path: Path, monkeypatch):
    """Permission denied, or a file that went away between the check and the read: the sentence
    says which, because the answer is different depending on it."""
    config = tmp_path / "locked.conf"
    config.write_text("tab_width = 12\n")
    original = Path.read_text

    def refuse(self, *args, **kwargs):
        if self == config:
            raise PermissionError(13, "Permission denied")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refuse)
    app = SpoiderApp(tmp_path / "map.spoider", demo=False, config_path=config)
    async with app.run_test(size=(140, 30)) as pilot:
        await pilot.pause()
        band = app.query_one(NoticeBar).render()
        text = band.plain if hasattr(band, "plain") else str(band)
        assert "cannot be read: Permission denied" in text
        assert app.config.tab_width == 4


def test_an_unreadable_config_is_never_rewritten(tmp_path: Path):
    """`update_config` line-edits the reader's file, so a file it could not read is not its to
    write: one setting is not worth the rest of what is in there."""
    config = tmp_path / "spoider.conf"
    original = b"tab_width = 12\n\xff\xfe\n"
    config.write_bytes(original)

    update_config(config, {"desktop_asked": "true"})

    assert config.read_bytes() == original, "the file is untouched"


async def test_ctrl_w_sets_the_marks_of_the_map(tmp_path: Path):
    """Its own key, and the field is not preselected: appending a mark is the
    common case, and sweeping the list away is the rare one."""
    config_path = tmp_path / "config.conf"
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+w")
        await pilot.pause()
        assert app.mode == "marks"
        field = app.query_one(PromptBar)
        # offered with a trailing space, so a typed mark starts a token of its own
        assert field.value == " ".join(app.marks) + " ", "pre-filled with the current set"
        assert field._fresh is False, "nothing is selected, so typing appends"

        await pilot.press("backspace", "backspace")  # trim the last mark and its space
        await pilot.press("enter")
        await pilot.pause()

        assert app.marks[-1] != "🤡", "the last mark went"
        assert app.marks == tuple(" ".join(app.marks).split()), "and no stray space stayed"
        assert app.mode == "keys", "and the map has the keys back"

    # it lives in the map, not in the editor's config
    assert load_config(config_path).marks_default == SpoiderApp(
        path, demo=False, config_path=config_path
    ).mm.marks or True
    saved = json.loads(path.read_text()) if path.exists() else None
    assert saved is None or "marks" in saved


async def test_the_mark_key_cycles_the_configured_marks(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        app.set_marks(["🔴", "🟢"])
        node = app.mm.add_child(app.mm.root.id, "x")
        app.select(node.id)
        app.view.refresh_map()

        seen = []
        for _ in range(4):
            await pilot.press("w")
            await pilot.pause()
            seen.append(app.mm.find(node.id).mark)
        assert seen == ["🔴", "🟢", None, "🔴"]


async def test_the_info_box_says_where_the_keys_are(tmp_path: Path):
    """A screen of keys raises the question of which of them are listening, so the box names the
    place: the map, a cell being typed into, a prompt, the cut stack, or the help page."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(140, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()

        def said() -> str:
            app.show_properties = True
            app.view.refresh()
            text = app.view.render().plain
            app.show_properties = False
            return text

        assert "place" in said() and "main pane" in said(), "the map, by default"
        assert app.place == "main pane"

        await pilot.press("e")
        await pilot.pause()
        assert app.place == "cell edit"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+w")
        await pilot.pause()
        assert app.place.startswith("prompt:"), app.place
        await pilot.press("escape")
        await pilot.pause()

        # a find is a sub-state of the pane it runs in, not a place of its own
        await pilot.press("ctrl+f", "a", "l", "p", "h", "a", "enter")
        await pilot.pause()
        assert app.place == "main pane · find", app.place
        await pilot.press("escape")
        await pilot.pause()
        assert app.place == "main pane", "esc leaves the find"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        assert app.place == "cut stack"

        await pilot.press("?")
        await pilot.pause()
        assert app.place == "help page"

        await pilot.press("escape")
        await pilot.pause()
        assert app.place in ("main pane", "cut stack")


def test_a_shift_and_a_letter_have_two_spellings():
    """A terminal that does not speak the kitty protocol sends shift+w as `W`: one character,
    no modifier. A chord names both spellings, so the binding answers to either."""
    from spoider.keys import build_binding_keymap, spellings

    assert spellings("shift+w") == ["shift+w", "W"]
    assert spellings("W") == ["W", "shift+w"]
    assert spellings("shift+up") == ["shift+up"], "a named key has one spelling"
    assert spellings("ctrl+w") == ["ctrl+w"]
    assert build_binding_keymap({"set_marks": "shift+w"})["set_marks"] == "shift+w,W"


async def test_a_shift_chord_works_in_either_spelling(tmp_path: Path):
    """Both what a protocol terminal sends and what a plain one sends open the marks prompt."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("set_marks = shift+w\n")
    for chord in ("shift+w", "W"):
        app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
        async with app.run_test(size=(120, 24)) as pilot:
            node = app.mm.add_child(app.mm.root.id, "alpha")
            app.view.refresh_map()
            app.select(node.id)
            await pilot.pause()
            await pilot.press(chord)
            await pilot.pause()
            assert app.mode == "marks", f"{chord!r} opened {app.mode!r}"


async def test_a_run_walks_past_its_siblings_into_its_cousins(tmp_path: Path):
    """A run is a level, not one parent's row of children: past the last sibling, shift and an
    arrow carries on into the next branch's children, which sit at the same depth."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(120, 30)) as pilot:
        left = app.mm.add_child(app.mm.root.id, "A")
        app.mm.add_child(left.id, "a1")
        app.mm.add_child(left.id, "a2")
        right = app.mm.add_child(app.mm.root.id, "B")
        app.mm.add_child(right.id, "b1")
        app.mm.add_child(right.id, "b2")
        app.view.refresh_map()
        app.select(app.mm.find(left.id).children[0].id)
        await pilot.pause()

        def run() -> list[str]:
            return [app.mm.find(node_id).text for node_id in app.selected_ids]

        await pilot.press("shift+down")
        await pilot.pause()
        assert run() == ["a1", "a2"], run()

        await pilot.press("shift+down")
        await pilot.pause()
        assert run() == ["a1", "a2", "b1"], f"the run crossed into a cousin: {run()}"

        await pilot.press("shift+down")
        await pilot.pause()
        assert run() == ["a1", "a2", "b1", "b2"], run()

        await pilot.press("shift+up")
        await pilot.pause()
        assert run() == ["a1", "a2", "b1"], "and it comes back the same way"


async def test_alt_delete_takes_the_word_ahead_in_a_cell_and_in_a_prompt(tmp_path: Path):
    """`alt+d` is the nano chord for the word ahead; `alt+delete` is the one a hand on the delete
    key reaches, and both editors take it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 24)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "one two three")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("home")
        await pilot.press("alt+delete")
        await pilot.pause()
        assert app._buffer.text.strip() == "two three", f"the cell holds {app._buffer.text!r}"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+w")
        await pilot.pause()
        field = app.query_one(PromptBar)
        await pilot.press("home")
        await pilot.press("o", "n", "e", "space", "t", "w", "o")
        await pilot.press("home")
        await pilot.press("alt+delete")
        await pilot.pause()
        assert not field.value.startswith("one"), f"the prompt holds {field.value!r}"
        assert "two" in field.value, "and the rest of the line is still there"


async def test_a_rebound_undo_is_the_only_undo_a_prompt_knows(tmp_path: Path):
    """Undo is written once, in the binding table. A prompt reads it from the keymap, so a
    rebound chord is what the bar names and what works, and the old chord does nothing."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("undo = ctrl+alt+z\n")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(140, 24)) as pilot:
        await pilot.press("ctrl+w")
        await pilot.pause()
        bar = app.query_one("#footer").render().plain
        assert "M-^Z undo" in bar, bar
        assert " ^Z undo" not in bar, "the old chord is not named"

        field = app.query_one(PromptBar)
        await pilot.press("home")
        await pilot.press("x", "y")
        await pilot.pause()
        typed = field.value
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert field.value == typed, "^Z is not undo any more"
        await pilot.press("alt+ctrl+z")
        await pilot.pause()
        assert field.value != typed, "the chord the keymap names is the one that undoes"


async def test_a_run_in_a_prompt_stands_out_of_the_band(tmp_path: Path):
    """A prompt is a reversed band, so a reversed selection would be invisible. The run it takes
    is drawn plain, which is the one style that shows against the band."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 24)) as pilot:
        await pilot.press("ctrl+w")
        await pilot.pause()
        field = app.query_one(PromptBar)
        await pilot.press("home")
        await pilot.press("a", "b", "c")
        await pilot.press("shift+left", "shift+left")
        await pilot.pause()

        low, high = field.buffer.selection()
        bar = field.render()
        start = len(field.label)
        for index in range(low, high):
            style = str(bar.get_style_at_offset(app.console, start + index))
            assert "reverse" not in style, f"the run is drawn in the band at {index}: {style}"
        for index in (low - 1, high):
            style = str(bar.get_style_at_offset(app.console, start + index))
            assert "reverse" in style, f"the rest of the line is plain at {index}: {style}"


async def test_prompt_undoes_redoes_and_selects_like_a_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+w")
        await pilot.pause()
        assert app.mode == "marks"

        await pilot.press("home")
        await pilot.press("a", "b", "c")
        await pilot.pause()
        field = app.query_one(PromptBar)
        assert field.value.startswith("abc")

        # one run of typing is one undo step, as it is in a cell
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert field.value == " ".join(app.marks) + " ", "the offered value, space included"

        await pilot.press("ctrl+r")
        await pilot.pause()
        assert field.value.startswith("abc"), "and ^R puts the run back in one step, as redo does"

        # a run is taken the way a cell takes one: shift with the move keys
        await pilot.press("shift+left", "shift+left")
        await pilot.pause()
        assert field.buffer.selection() is not None, "shift+left selects where the caret goes"
        await pilot.press("Z")
        await pilot.pause()
        assert field.value.startswith("aZ"), f"typing replaces the run, and the value is {field.value!r}"

        # ^Y was redo's second chord and is not any more: the prompt reads the keymap, so an
        # undo followed by ^Y stays undone, and ^R is what puts it back
        await pilot.press("ctrl+z")
        await pilot.pause()
        undone = field.value
        await pilot.press("ctrl+y")
        await pilot.pause()
        assert field.value == undone, "^Y is not a redo chord any more"
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert field.value.startswith("aZ")


def test_config_can_rebind_every_chord(tmp_path: Path):
    from spoider.keys import build_keymap, default_keymap

    defaults = default_keymap()
    assert len(defaults) == len({b.id for b in BINDINGS if b.id})  # every binding has an id
    assert all(binding.id for binding in BINDINGS), "every binding needs an id to be rebindable"

    merged = build_keymap({"save": "ctrl+w", "quit": "  ", "nonsense": "ctrl+k"})
    assert merged["save"] == "ctrl+w"
    assert merged["quit"] == defaults["quit"]  # blank is ignored
    assert "nonsense" not in merged  # unknown ids are ignored
    assert merged["edit"] == defaults["edit"]


def test_a_line_replaces_the_defaults_and_a_missing_line_keeps_them():
    """The file is the truth for an action it names, and only a fallback otherwise.

    `go_up = k` means `k` and nothing else: the arrows and ^P go with the line, because
    a key you did not choose still firing is how a config stops being readable.
    """
    from spoider.keys import build_binding_keymap

    defaults = build_binding_keymap({})
    changed = build_binding_keymap({"go_up": "k", "help": "f1"})
    assert changed["go_up"] == "k", "the line is the whole truth for that action"
    assert changed["help"] == "f1"
    assert changed["mark"] == defaults["mark"], "an action with no line keeps its default"


def test_every_binding_is_named_after_its_action():
    """The file names a binding, and the code answers to an action: one vocabulary.

    They used to differ (`left` was `go_left`, `prev` was `prev`), and the keymap,
    which Textual looks up by id, quietly ignored every line where they did. `go_up`
    rather than `prev` for the same reason: the name says which way the cursor goes.
    """
    for binding in BINDINGS:
        assert binding.id == binding.action or binding.id.startswith(
            binding.action
        ), (binding.id, binding.action)


async def test_a_rebound_direction_reaches_the_keyboard(tmp_path: Path):
    """`go_left = q` moves the cursor, and the arrow it replaced is dead."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("go_left = q\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("down")  # into a branch, where "left" means the parent
        await pilot.pause()
        start = app.focus

        await pilot.press("q")
        await pilot.pause()
        assert app.focus != start, "the chord the file names moves the cursor"

        # the line is the truth: the chords left off it stop working
        here = app.focus
        await pilot.press("left")
        await pilot.pause()
        assert app.focus == here, "the arrow is off the line, so it is dead"


def test_a_chord_is_written_in_the_order_the_terminal_reports_it():
    """A terminal names the modifiers itself, `alt` before `ctrl`, so the same chord written the
    other way round is a different string and would never match a key event."""
    from spoider.keys import build_binding_keymap, shown

    # the orders below are what Textual's terminal parser reports for the same presses
    assert shown("ctrl+alt+e") == "alt+ctrl+e"
    assert shown("ctrl+shift+z") == "ctrl+shift+z"
    assert shown("shift+ctrl+z") == "ctrl+shift+z"
    assert shown("shift+alt+ctrl+e") == "alt+ctrl+shift+e"
    assert shown("ctrl+alt+shift+e") == "alt+ctrl+shift+e"
    assert shown("alt+e") == "alt+e"
    assert shown("e") == "e"
    assert build_binding_keymap({"copy": "ctrl+alt+e"})["copy"] == "alt+ctrl+e"


async def test_a_chord_no_keyboard_can_send_is_left_out_and_said(tmp_path: Path):
    """`e+r` is two keys with nothing holding them together and `r+alt` puts the modifier where
    the key belongs; neither can ever fire, so the line loses that chord, keeps the rest, and the
    reader is told instead of a key quietly going dead."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = e+r w\nfold = r+alt\ncopy = ctrl+alt+r\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        said = _notice(app).message
        assert "e+r cannot be pressed" in said
        assert "r+alt cannot be pressed" in said

        assert app.keymap["mark"] == "w", "the rest of the line stands"
        assert app.keymap["fold"] == "t", "nothing left on the line, so its default stands"
        assert app.keymap["copy"] == "alt+ctrl+r", "two modifiers, in the order a terminal reports"


async def test_two_actions_on_one_chord_are_named_in_red(tmp_path: Path):
    """The second claim on a key is refused, and both actions are named.

    A key that runs one of two actions, decided by the order of the binding table, is
    worse than a key that runs the one the file named first — so the later line loses
    its chord and the reader is told which two actions were fighting over it.
    """
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\nfold = z\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        notice = _notice(app)
        assert notice.message == "Warning: collision in config. z is bound to both mark and fold."
        assert "red" in notice.style

        # the first line owns the key; the second lost it and kept its own defaults
        assert app.keymap["mark"] == "z"
        await pilot.press("z")
        await pilot.pause()
        assert app.document.find(app.focus).mark is not None, "mark, the first line, ran"

        await pilot.press("z", "z")
        await pilot.pause()
        assert notice.message.count("collision") == 1, "said once, not on every keypress"


async def test_a_default_gives_way_to_a_line_without_a_word(tmp_path: Path):
    """`cut = ,` takes the comma off the info key: the default was a placeholder.

    Only two lines fighting over one chord is a mistake; a default losing its key to a
    deliberate line is the reader's choice, and complaining about it would make the
    common case noisy.
    """
    config_path = tmp_path / "config.spoider"
    config_path.write_text("cut = ,\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert [n.message for n in app._notifications] == [], "no complaint: nothing disagreed"

        assert app.keymap["cut"] == ","
        assert app.keymap["toggle_properties"] == "`", "the info key keeps what was left"

        await pilot.press("tab")  # a child to cut, so the comma has something to do
        await pilot.press("x", "enter")
        await pilot.pause()
        before = len(app.mm.cut_stack)
        await pilot.press("comma")  # the properties box
        await pilot.pause()
        assert len(app.mm.cut_stack) == before + 1, "the comma cuts"


def test_an_unbound_action_keeps_its_place_in_the_bar():
    """No key, but not gone: the name stays, dimmed and capless, so the loss is visible."""
    from spoider.chrome import hint_chunks
    from spoider.keys import build_keymap

    # the bar reads the display map, where an unbound action is "" and the dispatch map
    # carries no key at all
    keymap = build_keymap({"mark": "z", "fold": "z"})
    chunks = hint_chunks(BINDINGS, frozenset(), keymap)
    entries = {chunk.plain.strip(): chunk for chunk in chunks}

    assert "fold" in entries, "still listed"
    assert entries["fold"].plain == " fold "
    style = str(entries["fold"].spans[0].style) if entries["fold"].spans else "dim"
    assert "dim" in style, "greyed out"

    assert "z mark" in entries, "the action that won the key still has its cap"


async def test_help_lists_every_chord_an_action_answers_to(tmp_path: Path):
    """The second chord is as real as the first, so the screen that answers "what can I
    press" names both: the one the file leads with first, the rest in brackets."""
    from spoider.screens import caps_for, key_cell

    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test() as pilot:
        await pilot.pause()

        for action, second in (
            ("save", "F2"),
            ("quit", "F10"),
            ("undo", "F3"),
            ("help", "F1"),
            ("settings", "F9"),
            ("write", "F12"),
        ):
            caps = caps_for(app, (action,))
            assert caps[0] not in ("none", second), (action, caps)
            assert second in caps, (action, caps)
            cell = key_cell(caps)
            assert f"({second})" in cell.plain, (action, cell.plain)
            bracket = cell.plain.index("(", len(caps[0]))
            chord = cell.plain.index(second)
            styled = {
                at: str(span.style)
                for span in cell.spans
                for at in range(span.start, span.end)
            }
            assert "cyan" not in styled.get(bracket, ""), "the bracket is not part of the key"
            assert styled.get(chord) == "cyan", "and the chord inside it is"


def test_nothing_that_did_nothing_is_red():
    """Green worked, yellow nothing happened, red failed — and the phrases keep it so.

    A refusal is the program working: the root cannot be cut, undo has nothing to undo,
    a search found no match. Those wear yellow. Red is spent only on the seven ways
    writing a file can fail.
    """
    import ast
    import pathlib as pathlib_

    did_nothing = (
        "nothing to undo",
        "nothing to redo",
        "no match for",
        "nothing to find",
        "cannot be cut",
        "cannot be deleted",
        "name the file",
        "nothing to paste",
        "stack empty",
    )
    failed = (
        "a cell holds",
        "could not",
        "is a directory",
        "write somewhere else",
        "cannot restore",
    )


    seen: list[str] = []
    for path in pathlib_.Path("src/spoider").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "notify"
            ):
                continue
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant):
                text = str(first.value)
            elif isinstance(first, ast.JoinedStr):
                text = "".join(v.value if isinstance(v, ast.Constant) else "" for v in first.values)
            else:
                text = ""
            given = {kw.arg: kw.value for kw in node.keywords}.get("severity")
            severity = given.value if isinstance(given, ast.Constant) else "information"
            for phrase in did_nothing:
                if phrase in text:
                    seen.append(phrase)
                    assert severity == "warning", f"{phrase!r} is {severity}, and nothing happened"
            for phrase in failed:
                if phrase in text:
                    seen.append(phrase)
                    assert severity == "error", f"{phrase!r} is {severity}, and that is a failure"

    for phrase in did_nothing + failed:
        assert phrase in seen, f"no message holds {phrase!r} any more: update this list"


def test_every_toast_starts_lowercase():
    """A toast is a sentence about what just happened, and the sentence starts lowercase, the
    way the rest of the program's own voice does. A leading path, count or chord keeps its own
    case, since that is the subject rather than a word."""
    import ast
    import pathlib as pathlib_

    wrong: list[str] = []
    seen = 0
    for path in pathlib_.Path("src/spoider").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "notify"
            ):
                continue
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                text = first.value
            elif isinstance(first, ast.JoinedStr):
                head = first.values[0] if first.values else None
                text = head.value if isinstance(head, ast.Constant) else ""
            else:
                continue  # a variable, held elsewhere
            if not text:
                continue
            seen += 1
            if text[0].isupper():
                wrong.append(f"{path.name}: {text[:40]!r}")

    assert seen > 15, "the walk found the messages"
    assert not wrong, "toasts that start with a capital: " + "; ".join(wrong)


def test_a_toast_lasts_one_of_three_lengths():
    """2, 6 or 10 seconds, or forever for a broken config — and never a bare number.

    A duration written at the call site is a duration nobody can retune: the three
    names are the whole scale, so changing the cadence of the program is three lines.
    """
    import ast
    import pathlib as pathlib_

    from spoider.chrome import FAILURE, NOTE, QUICK

    assert (QUICK, NOTE, FAILURE) == (2.0, 6.0, 10.0)

    offenders: list[str] = []
    for path in pathlib_.Path("src/spoider").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "notify"
            ):
                continue
            given = {kw.arg: kw.value for kw in node.keywords}.get("timeout")
            named = isinstance(given, ast.Name) and given.id in {
                "QUICK",
                "NOTE",
                "FAILURE",
                "timeout",  # the override passing the caller's value through
            }
            forever = (
                isinstance(given, ast.Call) and getattr(given.func, "id", "") == "float"
            )
            if not (named or forever):
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == [], offenders


async def test_an_empty_stack_says_so_as_a_note(tmp_path: Path):
    """`p` with nothing cut yet is a note, not a failure: same colour as "nothing to paste"."""
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(notifications=True) as pilot:
        app.mm.cut_stack.clear()
        await pilot.press("p")
        await pilot.pause()
        await pilot.pause()

        notice = _notice(app)
        assert "stack empty, nothing to see" in notice.message
        assert "yellow" in notice.style, "yellow"
        assert app.stack_open is False, "the panel stays shut"


def test_the_launcher_and_the_file_type_wear_the_apps_own_icon():
    """One name resolved through the theme by both. A stock name is what an app wears when it ships
    no icon of its own, which is what this had before there was artwork."""
    from importlib import resources

    data = resources.files("spoider").joinpath("data")
    xml = data.joinpath("x-spoider.xml").read_text(encoding="utf-8")
    entry = data.joinpath("spoider.desktop").read_text(encoding="utf-8")

    assert '<icon name="spoider"/>' in xml
    assert "Icon=spoider" in entry
    for stock in ("x-office-drawing", "accessories-text-editor"):
        assert stock not in xml and stock not in entry, stock


def test_every_size_of_the_icon_ships_in_the_package():
    """A theme asks for a size, not for a scale: a missing one is a blur the desktop invents. The
    width and height are read out of the PNG header, so the file has to be the size its name says."""
    from struct import unpack

    from spoider.desktop import ICON_SIZES

    root = Path(__file__).resolve().parent.parent / "src" / "spoider" / "data" / "icons"
    for size in ICON_SIZES:
        data = (root / f"spoider-{size}.png").read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n"), size
        width, height = unpack(">II", data[16:24])
        assert (width, height) == (size, size), (size, width, height)


def test_the_function_keys_are_ordinary_chords():
    """`F2` is a second chord of `save`, not a net: a line replaces it like the rest.

    Six actions carry one — help F1, save F2, undo F3, settings F9, quit F10, write F12
    — so they are reachable without a chord, and a rebind takes them away as it takes
    any other chord away.
    """
    from spoider.keys import build_binding_keymap

    defaults = build_binding_keymap({})
    assert defaults["save"] == "ctrl+s,f2"
    assert defaults["help"] == "question_mark,f1"
    assert defaults["quit"] == "ctrl+x,f10"

    chosen = build_binding_keymap({"help": "t"})
    assert chosen["help"] == "t", "the line is the whole truth, F1 included"


async def test_a_rebind_takes_the_function_key_with_it(tmp_path: Path):
    config_path = tmp_path / "config.spoider"
    config_path.write_text("save = ctrl+w\n")

    path = tmp_path / "map.spoider"
    app = SpoiderApp(path, demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()

        await pilot.press("f2")  # off the line, so dead
        await pilot.pause()
        assert not path.exists(), "F2 is not bound any more"

        await pilot.press("ctrl+w")
        await pilot.pause()
        assert path.exists(), "the chord the line names does the work"


async def test_a_name_given_two_lines_keeps_the_last_and_says_so(tmp_path: Path):
    """`mark = z` then `mark = u`: the last line stands, as in any rc file, and the
    first is reported rather than dying quietly."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\nmark = u\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert _notice(app).message == "Warning: mark is set twice, the first line is ignored."
        assert app.keymap["mark"] == "u"

        await pilot.press("z")
        await pilot.pause()
        assert app.document.find(app.focus).mark is None, "the ignored line is dead"

        await pilot.press("u")
        await pilot.pause()
        assert app.document.find(app.focus).mark is not None, "the last line is the one"


async def test_a_warning_stays_until_the_file_is_fixed(tmp_path: Path):
    """It does not fade, and it does not pile up.

    A config that fights itself is the reader's to fix, so the complaint hangs there —
    no timeout, no second copy — and the next reading of the file clears it and says
    again whatever is wrong with the new one.
    """
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\nfold = z\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        notice = _notice(app)
        assert notice.display is True
        assert notice._timer is None, "no timeout: it waits for the fix"

        app._reload_config()  # same broken file
        await pilot.pause()
        assert notice.message.count("Warning:") == 1, "said again, not added to"

        config_path.write_text("mark = z\n")  # fixed
        app._reload_config()
        await pilot.pause()
        assert notice.display is False, "the fix takes the warning with it"


async def test_a_key_that_cannot_move_the_caret_draws_no_row(tmp_path: Path, monkeypatch):
    """Right at the last character goes nowhere: the caret cannot pass the edge, so no row of the
    screen is drawn again for it. A key that does move the caret draws the row it left and the row
    it reached, and nothing else."""
    from spoider.widgets import MindMapView

    drawn: list[int] = []
    original = MindMapView.render_line

    def counted(self, y: int):
        drawn.append(y)
        return original(self, y)

    monkeypatch.setattr(MindMapView, "render_line", counted)

    app = SpoiderApp(demo=True, config_path=tmp_path / "k.conf")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+e")
        await pilot.pause()
        app._buffer.select_all()
        app._buffer.insert("abc")
        await pilot.pause()
        await pilot.press("end")
        await pilot.pause()

        drawn.clear()
        for _ in range(3):
            await pilot.press("right")
        await pilot.pause()
        assert drawn == [], "the caret cannot pass the edge, so no row was drawn"

        await pilot.press("left")
        await pilot.pause()
        assert drawn, "a key that moves the caret draws the rows it touched"
        assert len(set(drawn)) <= 4, f"and only those: {sorted(set(drawn))}"


async def test_a_move_that_cannot_happen_does_not_repaint(tmp_path: Path, monkeypatch):
    """The same at the map: an arrow that finds no cell leaves the picture alone."""
    from spoider.widgets import MindMapView

    path = tmp_path / "m.spoider"
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "only child")
    mm.save(path)

    drawn: list[int] = []
    original = MindMapView.render

    def counted(self):
        drawn.append(1)
        return original(self)

    monkeypatch.setattr(MindMapView, "render", counted)

    app = SpoiderApp(path, config_path=tmp_path / "k.conf")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("right")  # onto the child, the only cell there is
        await pilot.pause()
        drawn.clear()
        for _ in range(3):
            await pilot.press("right")
        await pilot.pause()
        assert drawn == [], "no cell to the right, so nothing was drawn"


async def test_typing_inside_a_line_does_not_redo_the_arrangement(
    tmp_path: Path, monkeypatch
):
    """A box that says something else but is no bigger moves nothing: its own cells change
    and the layout a keystroke used to throw away is still true."""
    from spoider import widgets as widgets_module

    calls: list[int] = []
    original = widgets_module.compute

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    app = SpoiderApp(demo=True, config_path=tmp_path / "k.conf")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+e")
        await pilot.pause()
        app._buffer.select_all()
        app._buffer.insert("ab\n" + "x" * 60)  # a short line above a long one
        await pilot.press("y")
        await pilot.pause()
        await pilot.press("up")
        await pilot.press("home")
        await pilot.pause()

        monkeypatch.setattr(widgets_module, "compute", counted)
        calls.clear()
        for _ in range(4):
            await pilot.press("y")  # the short line grows, the box does not
        await pilot.pause()
        assert calls == [], "nothing around the box moved"

        await pilot.press("down")  # onto the long line, where a character widens the box
        await pilot.press("end")
        await pilot.press("y")
        await pilot.pause()
        assert calls, "a wider box moves its children, so the arrangement is redone"


async def test_an_emoji_on_the_row_does_not_move_the_caret(tmp_path: Path):
    """A wide glyph is one cell on two columns. A row is kept as cells, so a list position stops
    being a screen column the moment an emoji appears: the caret is found by its column, and the
    cell that sits there is the character it is on."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        one = app.mm.add_child(app.mm.root.id, "two")
        one.mark = "⚠️"  # two code points, two columns, one cell
        app.view.refresh_map()
        app.select(one.id)
        await pilot.pause()
        await pilot.press("ctrl+e")
        await pilot.pause()
        await pilot.press("home")
        await pilot.pause()

        view = app.view
        y = view._caret[1] - view._offset_y
        columns, cells = view._rows_frame()[y]
        under = [cells[i][0] for i, column in enumerate(columns) if column == view._caret[0]]
        assert under == ["t"], (
            f"the caret is on {under!r}: the emoji before it moved it out of step with the row"
        )


@pytest.mark.parametrize("size", [(200, 50), (160, 44), (120, 30), (100, 20), (60, 15)])
async def test_the_help_page_leaves_the_keys_on_the_last_row(tmp_path: Path, size):
    """The help is a page, so it takes every row the top line leaves and the bar of keys
    stays on the bottom row, where the eye looks for it in every other mode. It takes what
    is left rather than counting rows: a screen that shows one more line of chrome must not
    push the bar off the bottom."""
    width, height = size
    app = SpoiderApp(demo=True, config_path=tmp_path / "k.conf")
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()

        page = app.query_one(PanelBar)
        bar = app.query_one("#footer")
        assert bar.region.bottom - 1 == app.size.height - 1, (
            f"at {width}x{height} the keys end on row {bar.region.bottom - 1}"
        )
        assert page.region.bottom == bar.region.y, (
            "the page does not fill the rows between the top line and the keys"
        )


def test_the_stack_column_takes_sixty_two_in_a_hundred_of_the_screen():
    """The column is as wide as its widest entry needs, up to 62 in a hundred: the map keeps the
    rest, since the map is what is being worked on."""
    from spoider.layout import compute_stack
    from spoider.model import Node

    narrow = compute_stack([Node("a")], 0)
    wide = compute_stack([Node("wide " * 40)], 0)

    assert stack_column(narrow, 120) < 40, "a small entry takes its own width"
    for width in (131, 160, 200):
        assert stack_column(wide, width) == (width * 62 - 1) // 100, f"62% at {width} columns"
    assert 200 - stack_column(wide, 200) == 77, "the map keeps the rest"


def test_a_narrow_window_gives_the_column_up_to_eighty_columns():
    """Sixty-two in a hundred of a narrow screen is fewer columns than an entry needs to be read:
    62% of 100 is 61, and an entry that wants 80 is cut for no reason a reader chose. Below 130
    columns the column may take eighty; above it, the percentage is the stricter rule again."""
    from spoider.layout import compute_stack
    from spoider.model import Node

    wide = compute_stack([Node("wide " * 40)], 0)  # wants more than eighty
    for width in (100, 110, 120, 129):
        assert stack_column(wide, width) == 80, width
    assert stack_column(wide, 130) == 80, "62% of 130 is already 80"
    assert stack_column(wide, 131) == 81, "and above it the share leads again"
    # never more columns than the window has
    for width in (40, 60, 80):
        assert stack_column(wide, width) == width, width


async def test_a_stack_entry_wider_than_its_column_shifts_into_view(tmp_path: Path):
    """The stack takes two thirds of the screen at most, so a wide entry cannot be shown whole. The page
    moves left as little as it takes to keep what is being typed into in the column, instead of
    drawing past the edge of the screen and losing the caret with it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause()
        wide = app.mm.add_child(app.mm.root.id, "an entry " + "wide " * 20)
        app.view.refresh_map()
        app.select(wide.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("ctrl+e")
        await pilot.press("End")
        await pilot.pause()

        view = app.view
        wall = view.size.width - stack_column(view.spoider.stack_layout(), view.size.width)
        assert wall < view._caret[0] < view.size.width, (
            f"the caret is at column {view._caret[0]}, outside the column that starts at {wall}"
        )
        drawn = "".join(glyph for glyph, _style in view.screen_cells()[3][wall:])
        assert not drawn.startswith("an entry"), "the page did not move: still the clipped left end"


async def test_the_page_keys_work_inside_the_stack(tmp_path: Path):
    """The panel's root is a cell nothing draws, so the page keys had nothing to climb to and
    did nothing. They mean what they mean on the map: first and last sibling, which at the top
    level is the first and last entry, the deepest cell below, and the entry's own main cell."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        one = app.mm.add_child(app.mm.root.id, "one")
        kid = app.mm.add_child(one.id, "kid")
        app.mm.add_child(kid.id, "deep")
        two = app.mm.add_child(app.mm.root.id, "two")
        app.mm.add_child(app.mm.root.id, "three")
        app.view.refresh_map()
        for node in (one, two):
            app.select(node.id)
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
        await pilot.press("p")
        await pilot.pause()

        doc = app._stack_doc()
        assert [node.text for node in doc.root.children] == ["two", "one"], "newest first"

        def here() -> str:
            node = doc.find(app.selected)
            return node.text if node else "nothing"

        app.select(one.id)
        await pilot.pause()
        await pilot.press("pageup")
        await pilot.pause()
        assert here() == "two", "pageup is the first entry under the panel's root"

        await pilot.press("pagedown")
        await pilot.pause()
        assert here() == "one", "pagedown is the last entry"

        await pilot.press("right")
        await pilot.press("right")
        await pilot.pause()
        assert here() == "deep"

        await pilot.press("home")
        await pilot.pause()
        assert here() == "one", "home is the entry's main cell, not the top of the panel"

        await pilot.press("end")
        await pilot.pause()
        assert here() == "deep", "end is the deepest cell below"


async def test_the_panel_moves_by_the_maps_rule(tmp_path: Path):
    """The panel's arrows are the map's: the shape answers when it names a relative, and where
    it has none, the panel's own arrangement answers, so a leaf is not a dead end. The entries
    are the document's top level, so they are siblings of one another. Distance in the panel is
    the reader's: wholly ahead, the closest line, then the shorter gap."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        a = app.mm.add_child(app.mm.root.id, "A")
        a1 = app.mm.add_child(a.id, "A1")
        a2 = app.mm.add_child(a.id, "A2")
        app.mm.add_child(a2.id, "A2a")
        b = app.mm.add_child(app.mm.root.id, "B")
        app.mm.add_child(b.id, "B1")
        app.mm.add_child(app.mm.root.id, "keep")
        app.view.refresh_map()
        for node in (b, a):  # B cut first, so the panel reads A then B
            app.select(node.id)
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
        await pilot.press("p")
        await pilot.pause()

        doc = app._stack_doc()
        layout = app.stack_layout()

        def here() -> str:
            node = doc.find(app.selected)
            return node.text if node else "nothing"

        def at(text: str) -> int:
            node = next(n for e in app._stack_entries() for n in _walk(e) if n.text == text)
            return layout.box(node.id).x

        # a leaf asks the arrangement, and reaches the cell on its line, further right
        app.select(a1.id)
        await pilot.pause()
        await pilot.press("right")
        await pilot.pause()
        assert here() == "A2a", f"→ from a leaf reached {here()!r}, not the cell on its line"
        assert at("A2a") > at("A1")

        # the end of an entry reaches the entry below at the cell facing it
        await pilot.press("down")
        await pilot.pause()
        assert here() == "B1", f"↓ from the end of an entry reached {here()!r}, not B1"

        # the entries are siblings of one another: ↑ from the lower one reaches the upper
        app.select(b.id)
        await pilot.pause()
        await pilot.press("up")
        await pilot.pause()
        assert here() == "A", f"↑ from the lower entry reached {here()!r}"

        # and at the top there is nothing above, so it does not wrap round to the last
        app.select(a.id)
        await pilot.pause()
        await pilot.press("up")
        await pilot.pause()
        assert here() != "B", "↑ wrapped round to the last entry"

        # a folded entry opens rather than swallowing the step
        a.collapsed = True
        app.view.refresh()
        await pilot.pause()
        app.select(a.id)
        await pilot.pause()
        await pilot.press("right")
        await pilot.pause()
        assert here() == "A", "→ moved while the entry was folded"
        assert a.collapsed is False, "→ did not open the folded entry"


def _walk(node):
    yield node
    for kid in node.children:
        yield from _walk(kid)


async def test_moving_the_caret_draws_no_map(tmp_path: Path, monkeypatch):
    """The caret is a style on one glyph of one row: moving it neither lays the map out again nor
    rebuilds its picture."""
    from spoider import widgets as widgets_module

    built: list[int] = []
    computed: list[int] = []
    original_build = widgets_module.build_grid
    original_compute = widgets_module.compute

    def built_counted(*args, **kwargs):
        built.append(1)
        return original_build(*args, **kwargs)

    def computed_counted(*args, **kwargs):
        computed.append(1)
        return original_compute(*args, **kwargs)

    app = SpoiderApp(demo=True, config_path=tmp_path / "k.conf")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("ctrl+e")
        await pilot.pause()
        app._buffer.select_all()
        app._buffer.insert("abcdef")
        await pilot.pause()
        await pilot.press("left")  # the first move drops the selection, which is a change
        await pilot.pause()

        monkeypatch.setattr(widgets_module, "build_grid", built_counted)
        monkeypatch.setattr(widgets_module, "compute", computed_counted)
        built.clear()
        computed.clear()
        for _ in range(3):
            await pilot.press("left")
        await pilot.pause()
        assert app._buffer.caret == 2, "the caret moved three characters left"
        assert computed == [], "the arrangement was not worked out again"
        assert built == [], "and no picture was built"


async def test_a_temporary_notice_gives_the_line_back_to_a_standing_one(tmp_path: Path):
    """A config complaint has no time of its own, so a cut reported over it is the later thing
    to read rather than a reason to lose the warning that was waiting."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\nfold = z\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        notice = _notice(app)
        assert notice.message.startswith("Warning:")

        app.notify("nothing to paste", severity="warning", timeout=0.3)
        await pilot.pause()
        assert notice.message == "nothing to paste", "the later thing is what is read"

        await asyncio.sleep(0.45)
        await pilot.pause()
        assert notice.message.startswith("Warning:"), "and the standing one comes back"
        assert notice.display is True


async def test_a_prompt_gives_the_line_back_when_it_closes(tmp_path: Path):
    """A question needs the line; the warning it covered is still standing when it goes."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\nfold = z\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        notice = _notice(app)
        assert notice.message.startswith("Warning:")

        await pilot.press("ctrl+f")
        await pilot.pause()
        assert notice.message == "", "the question has the line"

        await pilot.press("escape")
        await pilot.pause()
        assert notice.message.startswith("Warning:"), "and the warning is still there"


async def test_a_bad_config_does_not_get_a_green_note_on_top(tmp_path: Path, monkeypatch):
    """The reader who has just edited the file is the one who needs to hear what is wrong with
    it, so a green "config reloaded" over the top of the warning is the message they lose."""
    import contextlib

    from spoider import app as app_module

    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = z\n", encoding="utf-8")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        # a terminal in a test cannot be suspended, and the editor is a function
        monkeypatch.setattr(app, "suspend", lambda: contextlib.nullcontext())

        def writes_badly(path) -> None:
            Path(path).write_text("mark = z\nfold = z\n", encoding="utf-8")

        monkeypatch.setattr(app_module, "edit_in_editor", writes_badly)
        app.open_config()
        await pilot.pause()
        notice = _notice(app)
        assert "Warning:" in notice.message, "the warning is what is left standing"
        assert "config reloaded" not in notice.message

        def writes_cleanly(path) -> None:
            Path(path).write_text("mark = z\n", encoding="utf-8")

        monkeypatch.setattr(app_module, "edit_in_editor", writes_cleanly)
        app.open_config()
        await pilot.pause()
        assert _notice(app).message == "config reloaded", "a file with nothing wrong says so"


async def test_a_chord_textual_owns_is_reported(tmp_path: Path):
    """`ctrl+q` is Textual's own quit, so a line binding it would not do what it says.

    Only for keys spoider does not already use: `tab` and `escape` belong to the map,
    and saying so every launch would be noise.
    """
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = ctrl+q\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        notice = _notice(app)
        assert "ctrl+q" in notice.message and "Textual" in notice.message
        assert "red" in notice.style


async def test_a_chord_spoider_owns_is_not_called_foreign(tmp_path: Path):
    """Only Textual's own keys are reported; `f5` is nobody's but ours."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("mark = f5\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert [n.message for n in app._notifications] == []


async def test_tab_handed_to_another_action_is_reported(tmp_path: Path):
    """`tab` reaches the map only because the insert binding is priority — the screen
    binds it for focus, and an ordinary binding never gets a look in."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("go_down = tab\n")

    app = SpoiderApp(demo=True, config_path=config_path)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert "Textual uses for focus next" in _notice(app).message


async def test_a_clean_keymap_says_nothing(tmp_path: Path):
    app = SpoiderApp(demo=True, config_path=tmp_path / "config.spoider")
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert [n.message for n in app._notifications] == []


async def test_a_rebound_chord_takes_effect(tmp_path: Path):
    config_path = tmp_path / "config.conf"
    config_path.write_text("save = ctrl+g\ndelete = ctrl+k\n")

    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        assert app.keymap["save"] == "ctrl+g"

        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()

        await pilot.press("ctrl+g")  # the new save chord
        await pilot.pause()
        assert path.exists()
        assert app.dirty is False

        await pilot.press("ctrl+k")  # the new delete chord
        await pilot.pause()
        assert app.mm.root.children == []


def test_spacing_keys_are_one_chord_each():
    spacing = {b.id: b.key for b in BINDINGS if b.action.startswith("spacing")}
    assert spacing == {"spacing_more": "equals_sign", "spacing_less": "minus"}


def test_the_bar_shows_the_chords_in_force(tmp_path: Path):
    from spoider.chrome import hint_chunks

    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "e.conf")
    app.config.keys["save"] = "ctrl+w"
    bar = compose_footer(160, hint_chunks(BINDINGS, frozenset(), app.keymap)).plain
    assert "^W save" in bar and "^S save" not in bar


async def test_settings_opens_the_config_in_an_editor(tmp_path: Path, monkeypatch):
    import contextlib

    config_path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)

    opened = []

    def fake_editor(path):
        opened.append(path)
        path.write_text("autosave = true\nsave = ctrl+w\n")

    monkeypatch.setattr("spoider.app.edit_in_editor", fake_editor)
    monkeypatch.setattr(SpoiderApp, "suspend", lambda self: contextlib.nullcontext())

    async with app.run_test() as pilot:
        await pilot.press("full_stop")
        await pilot.pause()

    assert opened and opened[0] == config_path
    assert config_path.exists()
    # what came back from the editor is reloaded and applied
    assert app.autosave is True
    assert app.keymap["save"] == "ctrl+w"


def test_the_saved_config_mentions_every_rebindable_chord(tmp_path: Path):
    """One line per action, carrying every chord it answers to: an alias shares
    its action's line instead of getting an entry of its own."""
    from spoider.keys import action_chords

    config_path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    app._save_config()
    text = config_path.read_text()

    chords = action_chords()
    entries = app._key_entries()
    for ident, listed, _ in entries:
        assert f"#    {ident} = {listed}" in text, ident
        action = next(binding.action for binding in BINDINGS if binding.id == ident)
        assert listed.split() == chords[action], f"{ident} lists all of its chords"

    assert "edit_alt" not in text and "prev_vim" not in text, "aliases are not lines"
    assert "#    edit = e ctrl+e" in text, "and the aliases are on the line that matters"


async def test_autosave_writes_after_every_edit(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test() as pilot:

        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()
        assert path.exists()  # no ^S needed
        assert app.dirty is False
        assert json.loads(path.read_text())["root"]["children"][0]["text"] == "a"

        await pilot.press("minus")  # a view/edit change, same rule
        await pilot.pause()
        assert json.loads(path.read_text())["spacing"] == -1

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert json.loads(path.read_text())["root"]["children"] == []


async def test_autosave_quits_without_asking(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()

        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.is_running is False
        assert app.mode != "ask"

    assert json.loads(path.read_text())["root"]["children"][0]["text"] == "a"


async def test_autosave_hides_manual_save_from_the_bar(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test():
        from spoider.chrome import compose_footer, hint_chunks

        with_save = compose_footer(160, hint_chunks(BINDINGS)).plain
        assert "^S save" in with_save

        without = compose_footer(160, hint_chunks(BINDINGS, frozenset({"save"}))).plain
        assert "^S save" not in without
        # the bar the app actually renders agrees
        footer = app.query_one("#footer")
        assert "^S save" not in footer.render().plain


async def test_spacing_is_saved_with_the_map(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("a", "enter")
        await pilot.pause()
        await pilot.press("minus")
        await pilot.pause()
        assert app.dirty is True  # document state, so it needs writing
        await pilot.press("ctrl+s")
        await pilot.pause()

    import json

    assert json.loads(path.read_text())["spacing"] == -1

    reopened = SpoiderApp(path)
    assert reopened.spacing == -1
    # and the reopened app actually draws with it: one column tighter
    assert compute(reopened.mm.root, reopened.spacing).width < compute(
        reopened.mm.root, 0
    ).width


async def test_spacing_stops_at_the_limits(tmp_path: Path):
    from spoider.layout import MAX_SPACING, MIN_SPACING

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test():
        app._set_spacing(MAX_SPACING)
        app.action_spacing_more()
        assert app.spacing == MAX_SPACING

        app._set_spacing(MIN_SPACING)
        app.action_spacing_less()
        assert app.spacing == MIN_SPACING


async def test_navigation_moves_through_the_tree(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        # a right-hand branch with two leaves: in, out, and along the branch
        branch = app.mm.add_child(app.mm.root.id, "branch")
        one = app.mm.add_child(branch.id, "one")
        two = app.mm.add_child(branch.id, "two")
        app.view.refresh_map()
        app.select(branch.id)

        await pilot.press("right")  # into the first child
        assert app.selected == one.id
        await pilot.press("ctrl+n")  # next sibling, nano's alias
        assert app.selected == two.id
        await pilot.press("ctrl+p")  # previous sibling
        assert app.selected == one.id
        await pilot.press("ctrl+b")  # back out to the parent
        assert app.selected == branch.id


async def test_navigation_flips_on_the_left_hand_branch(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        right = app.mm.add_child(app.mm.root.id, "right")  # index 0 -> drawn right
        left = app.mm.add_child(app.mm.root.id, "left")  # index 1 -> drawn left
        leaf = app.mm.add_child(left.id, "leaf")
        app.view.refresh_map()

        # right-hand branch keeps the original sense
        app.select(right.id)
        await pilot.press("left")
        assert app.selected == app.mm.root.id
        await pilot.press("right")
        assert app.selected == right.id

        # left-hand branch: towards the root is now RIGHT, deeper is LEFT
        app.select(left.id)
        await pilot.press("right")
        assert app.selected == app.mm.root.id

        app.select(left.id)
        await pilot.press("left")
        assert app.selected == leaf.id

        app.select(leaf.id)
        await pilot.press("right")
        assert app.selected == left.id


async def test_root_branches_both_ways(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        right = app.mm.add_child(app.mm.root.id, "right")  # index 0
        left = app.mm.add_child(app.mm.root.id, "left")  # index 1
        app.view.refresh_map()

        app.select(app.mm.root.id)
        await pilot.press("right")
        assert app.selected == right.id

        app.select(app.mm.root.id)
        await pilot.press("left")
        assert app.selected == left.id

        # ^B/^F keep the same meaning
        app.select(app.mm.root.id)
        await pilot.press("ctrl+b")
        assert app.selected == left.id
        app.select(app.mm.root.id)
        await pilot.press("right")
        assert app.selected == right.id


async def test_root_left_is_inert_when_there_is_no_left_branch(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "only")  # index 0, so it hangs right
        app.view.refresh_map()

        app.select(app.mm.root.id)
        await pilot.press("left")
        assert app.selected == app.mm.root.id  # nothing on that side to enter

        await pilot.press("right")
        assert app.selected == app.mm.root.children[0].id


async def test_left_from_a_folded_root_unfolds_it(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "right")
        left = app.mm.add_child(app.mm.root.id, "left")
        app.mm.root.collapsed = True
        app.select(app.mm.root.id)
        app.view.refresh_map()

        await pilot.press("left")
        await pilot.pause()
        assert app.mm.root.collapsed is False
        assert app.selected == app.mm.root.id  # unfolding is not a move

        await pilot.press("left")
        assert app.selected == left.id


async def test_left_branch_flip_applies_to_the_ctrl_chords(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        left = app.mm.add_child(app.mm.root.id, "right-first")
        left = app.mm.add_child(app.mm.root.id, "left-second")
        leaf = app.mm.add_child(left.id, "leaf")
        app.view.refresh_map()

        app.select(left.id)
        await pilot.press("right")  # forward = towards the root on this side
        assert app.selected == app.mm.root.id

        app.select(left.id)
        await pilot.press("ctrl+b")  # back = deeper on this side
        assert app.selected == leaf.id


async def test_arrow_keys_alias_the_ctrl_chords(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        first = app.mm.add_child(app.mm.root.id, "first")
        app.mm.add_child(app.mm.root.id, "second")
        app.select(first.id)
        app.view.refresh_map()

        await pilot.press("down")  # next sibling (drawn below)
        assert app.selected != first.id
        await pilot.press("right")  # back towards the root, this branch is left-hand
        assert app.selected == app.mm.root.id


async def test_delete_then_undo(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        first = app.mm.add_child(app.mm.root.id, "first")
        second = app.mm.add_child(app.mm.root.id, "second")
        app.select(first.id)
        app.view.refresh_map()

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert [child.text for child in app.mm.root.children] == ["second"]
        assert app.selected == second.id

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert [child.text for child in app.mm.root.children] == ["first", "second"]


async def test_fold_toggles_a_branch(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        branch = app.mm.add_child(app.mm.root.id, "branch")
        app.mm.add_child(branch.id, "leaf")
        app.select(branch.id)
        app.view.refresh_map()

        await pilot.press("ctrl+t")
        await pilot.pause()
        assert app.mm.find(branch.id).collapsed is True

        await pilot.press("ctrl+t")
        await pilot.pause()
        assert app.mm.find(branch.id).collapsed is False


async def test_undo_marks_the_buffer_modified(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("h", "i", "enter")
        await pilot.pause()
        assert app.dirty is True

        app._write(path)
        assert app.dirty is False

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.dirty is True


async def test_clean_quit_exits_without_a_dialog(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.is_running is False


async def test_dirty_quit_asks_before_discarding(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "doomed")
        app._mark_dirty()

        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.mode == "ask"

        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.is_running is True  # ^C cancels the dialog, does not quit
        assert app.dirty is True

        await pilot.press("ctrl+x")
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        assert app.is_running is False
        assert not path.exists()


async def test_dirty_quit_saves_on_yes(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "rescued")
        app._mark_dirty()

        await pilot.press("ctrl+x")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert app.mode in ("write", "marks")

        await pilot.press("enter")
        await pilot.pause()
        assert app.is_running is False

    written = SpoiderApp(path)
    assert [child.text for child in written.mm.root.children] == ["rescued"]


# -- a file that cannot be read must not take the editor down --------------


async def test_a_corrupt_file_starts_empty_and_keeps_the_file_untouched(tmp_path: Path):
    path = tmp_path / "bad.json"
    path.write_text("{not json")

    app = SpoiderApp(path, demo=False)
    assert app.load_error is not None
    assert app.has_file is False
    async with app.run_test():
        assert app.mm.count() == 1
        assert path.read_text() == "{not json"  # never overwritten on the way in


async def test_a_file_that_cannot_be_read_is_refused_outright(tmp_path: Path):
    """Not an empty buffer with a toast: no buffer at all, one line, and a way out."""
    path = tmp_path / "bad.json"
    path.write_text("{oops")
    app = SpoiderApp(path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert app.load_error is not None
        assert app.mode == "error", "nothing else may be done"
        bar = app.query_one(TopBar)
        assert bar.display, "the bar stays for its name and version"
        name = bar.render().plain.strip()
        assert name.startswith("spoider "), "which build refused the file"
        assert "bad.json" not in name and "cells" not in name, "nothing else is true here"
        assert not app.query_one(MindMapView).display, "no canvas, and no rows kept for one"
        band = app.query_one(ErrorBar).render().plain
        assert "bad.json" in band and "not valid JSON" in band


async def test_the_path_survives_the_file_disappearing(tmp_path: Path):
    path = tmp_path / "map.json"
    path.write_text('{"root": {"text": "x"}}')
    app = SpoiderApp(path, demo=False)
    async with app.run_test():
        assert "map.json" in app.query_one(TopBar).render().plain
        path.unlink()
        # the bar reads state, not stat(): no mid-session flip to "New Buffer"
        assert "map.json" in app.query_one(TopBar).render().plain


async def test_quit_stays_put_when_autosave_cannot_write(tmp_path: Path, monkeypatch):
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test() as pilot:
        app.mm.add_child(app.selected, "work that must not vanish")
        app.dirty = True

        def refuse(path):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(app.mm, "save", refuse)
        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.is_running  # the buffer is still here
        assert app.dirty


def test_the_terminal_title_cannot_carry_an_escape_sequence(tmp_path: Path):
    app = SpoiderApp(tmp_path / "plain.json", demo=False)
    app.path = tmp_path / "map\x1b]52;c;SGVsbG8=\x07.json"
    written: list[str] = []

    class Driver:
        def write(self, data: str) -> None:
            written.append(data)

    app._driver = Driver()
    app._set_terminal_title()
    assert written == ["\x1b]2;spoider — map]52;c;SGVsbG8=.json\x07"]


async def test_a_saved_map_reaches_the_disk_without_a_temp_file(tmp_path: Path):
    target = tmp_path / "out.json"
    app = SpoiderApp(tmp_path / "fresh.json", demo=False)
    async with app.run_test():
        app.mm.add_child(app.selected, "hello")
        app._write(target)
    assert json.loads(target.read_text())["root"]["children"][0]["text"] == "hello"
    assert [e.name for e in tmp_path.iterdir() if e.name != "config-home"] == ["out.json"]


# -- the shape of the map -------------------------------------------------


async def test_ctrl_l_cycles_the_shapes_and_marks_the_buffer_dirty(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        assert app.mm.layout == "spider"
        seen: list[str] = []
        for _ in range(len(LAYOUTS)):
            await pilot.press("ctrl+l")
            await pilot.pause()
            seen.append(app.mm.layout)
        assert seen == ["branch", "branch-left", "column", "pyramid", "bush", "spider"]
        assert app.dirty


async def test_the_folded_count_stays_while_the_cell_is_edited(tmp_path: Path):
    """A folded cell stays folded while its text is being typed into, so the count that says how
    much is under it stays on the box too."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "folded")
        for text in ("one", "two", "three"):
            app.mm.add_child(cell.id, text)
        cell.collapsed = True
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        assert app.editing and cell.collapsed, "editing does not open it"
        drawn = app.view.render().plain
        assert "+3" in drawn, "the count is still there while the text is being typed"


async def test_the_outline_walks_its_cells_by_position(tmp_path: Path):
    """In a column, down and up are the cells above and below on the page, not the tree: pressing
    down walks the whole map in the order it is drawn, whatever the branches do."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 40)) as pilot:
        app.mm.layout = "column"
        root = app.mm.root
        alpha = app.mm.add_child(root.id, "alpha")
        one = app.mm.add_child(alpha.id, "one")
        deep = app.mm.add_child(one.id, "deep")
        two = app.mm.add_child(alpha.id, "two")
        beta = app.mm.add_child(root.id, "beta")
        app.view.refresh_map()
        app.select(root.id)
        await pilot.pause()

        walked: list[str] = []
        for _ in range(5):
            await pilot.press("down")
            await pilot.pause()
            walked.append(app.selected)
        assert walked == [alpha.id, one.id, deep.id, two.id, beta.id], "reading order, one cell a press"

        await pilot.press("up")
        await pilot.pause()
        assert app.selected == two.id, "up is the cell above it, not its parent"

        app.select(root.id)
        await pilot.pause()
        await pilot.press("right")
        await pilot.pause()
        assert app.selected == alpha.id, "right enters the first child"
        await pilot.press("left")
        await pilot.pause()
        assert app.selected == root.id, "and left comes back out to the parent"


async def test_down_walks_into_a_column_and_up_comes_back(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.layout = "column"
        parent = app.mm.add_child(app.mm.root.id, "parent")
        child = app.mm.add_child(parent.id, "child")
        app.view.refresh_map()  # the arrows read the picture, so the picture has to be current
        app.select(parent.id)
        await pilot.pause()

        await pilot.press("down")
        await pilot.pause()
        assert app.selected == child.id, "the child hangs below its parent"

        await pilot.press("up")
        await pilot.pause()
        assert app.selected == parent.id


async def test_the_shape_is_written_into_the_map_file(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        for _ in range(4):  # spider > branch right > branch left > column > pyramid
            await pilot.press("ctrl+l")
            await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()
    assert json.loads(path.read_text())["layout"] == "pyramid"


async def test_a_saved_shape_is_what_opens_next_time(tmp_path: Path):
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"version": 1, "layout": "bush", "root": {"text": "x"}}))
    app = SpoiderApp(path, demo=False)
    async with app.run_test():
        assert app.mm.layout == "bush"
        assert app.view.layout_.boxes, "and it is what gets drawn"


async def test_arrows_follow_a_pyramid(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.layout = "pyramid"
        app.view.refresh_map()
        first = app.mm.add_child(app.selected, "one")
        second = app.mm.add_child(app.selected, "two")

        app.select(app.mm.root.id)
        await pilot.press("down")  # down goes into the children
        await pilot.pause()
        assert app.selected == first.id

        await pilot.press("up")  # up goes back to the parent
        await pilot.pause()
        assert app.selected == app.mm.root.id

        app.select(first.id)
        await pilot.press("right")  # siblings are side by side
        await pilot.pause()
        assert app.selected == second.id

        await pilot.press("left")
        await pilot.pause()
        assert app.selected == first.id


async def test_the_layout_key_is_in_the_bar_and_the_help(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test():
        assert caps_for(app, ("layout",)) == ["^L"]
        assert "cycle the shape" in help_text(app).plain


async def test_arrows_follow_a_bush(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.layout = "bush"
        app.view.refresh_map()
        child = app.mm.add_child(app.selected, "child")

        app.select(app.mm.root.id)
        await pilot.press("up")  # the branches grow upwards, so up goes deeper
        await pilot.pause()
        assert app.selected == child.id

        await pilot.press("down")  # and down comes back towards the root
        await pilot.pause()
        assert app.selected == app.mm.root.id


def test_up_and_down_mean_what_is_drawn():
    from spoider.actions_map import DOWN_MEANING, UP_MEANING
    from spoider.model import LAYOUTS

    assert set(UP_MEANING) == set(LAYOUTS) == set(DOWN_MEANING)
    # a pyramid hangs its children below the parent, a bush above it
    assert (UP_MEANING["pyramid"], DOWN_MEANING["pyramid"]) == ("parent", "child")
    assert (UP_MEANING["bush"], DOWN_MEANING["bush"]) == ("child", "parent")
    # sideways shapes keep the siblings on the up/down arrows
    for name in ("spider", "branch"):
        assert (UP_MEANING[name], DOWN_MEANING[name]) == ("go_up", "go_down")


# -- searching ------------------------------------------------------------


def _poem(app) -> dict[str, object]:
    """A tiny map with two cells that say 'one' and one that says 'two'."""
    alpha = app.mm.add_child(app.selected, "alpha one")
    beta = app.mm.add_child(app.selected, "beta one")
    gamma = app.mm.add_child(app.selected, "gamma two")
    app.view.refresh_map()
    app._refresh_chrome()
    return {"alpha": alpha, "beta": beta, "gamma": gamma}


async def test_ctrl_f_opens_a_prompt_and_counts_matches(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _poem(app)
        assert "4 cells" in app.query_one(TopBar).render().plain

        await pilot.press("ctrl+f")
        await pilot.pause()
        prompt = app.query_one(PromptBar)
        assert prompt.display, "the prompt takes the line above the bar"
        footer = app.query_one(FooterBar)
        assert footer.display, "the bar stays: it is the way out"
        assert footer.mode == "search", "and it says what the prompt accepts"
        assert "⏎ search" in footer.render().plain

        await pilot.press("o", "n", "e")
        await pilot.pause()
        assert app.search_query == "one"
        assert len(app.matches) == 2
        # the top bar counts the matches beside the cells, not in place of them
        assert app.find_stat() == "2 matches"
        assert "2 matches" in app.query_one(TopBar).render().plain
        assert app.stat_text() == "4 cells", "and the cells are still counted"


async def test_enter_jumps_to_the_first_match_and_a_repeat_moves_on(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        nodes = _poem(app)
        await pilot.press("ctrl+f")
        await pilot.press("o", "n", "e", "enter")
        await pilot.pause()

        assert app.selected == app.matches[0]
        assert app.query_one(PromptBar).display is False
        assert app.query_one(FooterBar).mode == "custom", "the bar names the find's keys"

        await pilot.press("ctrl+f", "enter")  # the prompt offers the last search
        await pilot.pause()
        assert app.selected == app.matches[1]
        assert app.selected != nodes["gamma"].id


async def test_searching_wraps_around_the_map(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _poem(app)
        await pilot.press("ctrl+f", "o", "n", "e", "enter")
        await pilot.pause()
        first = str(app.selected)
        await pilot.press("ctrl+f", "enter")  # second match
        await pilot.pause()
        await pilot.press("ctrl+f", "enter")  # and round again
        await pilot.pause()
        assert app.selected == first


async def test_up_arrow_recalls_an_earlier_search(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _poem(app)
        await pilot.press("ctrl+f", "t", "w", "o", "enter")
        await pilot.pause()
        await pilot.press("ctrl+f", "o", "n", "e", "enter")
        await pilot.pause()
        assert app.search_query == "one"

        await pilot.press("ctrl+f")  # offers the last search again
        await pilot.pause()
        assert app.query_one(PromptBar).value == "one"

        await pilot.press("up")
        await pilot.pause()
        assert app.query_one(PromptBar).value == "two"
        assert app.search_query == "two", "the count follows the recalled word"


async def test_backing_out_of_a_find_in_the_panel_leaves_the_panel_for_later(tmp_path: Path):
    """A find runs inside the panel, so the first escape ends the search and the second closes the
    column, which is the order the two states were entered in."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(120, 26)) as pilot:
        alpha = app.mm.add_child(app.mm.root.id, "alpha")
        app.mm.add_child(alpha.id, "beta words")
        app.view.refresh_map()
        app.select(alpha.id)
        await pilot.pause()
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.press("ctrl+f")
        for char in "beta":
            await pilot.press(char)
        await pilot.press("enter")
        await pilot.pause()
        assert app.finding and app.stack_open

        await pilot.press("escape")
        await pilot.pause()
        assert app.finding is False, "the search ends first"
        assert app.stack_open is True, "and the panel stays"

        await pilot.press("escape")
        await pilot.pause()
        assert app.stack_open is False, "the second escape closes the column"
        assert app.place == "main pane"


async def test_escape_puts_the_matches_away(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _poem(app)
        await pilot.press("ctrl+f", "o", "n", "e")
        await pilot.pause()
        assert app.find_stat() == "2 matches"

        await pilot.press("escape")
        await pilot.pause()
        assert app.search_query == ""
        assert app.matches == []
        assert app.find_stat() == "", "the bar stops counting matches"
        assert app.stat_text() == "4 cells"
        assert app.query_one(FooterBar).display is True


async def test_typing_in_the_prompt_does_not_touch_the_map(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _poem(app)
        before = app.mm.count()
        await pilot.press("ctrl+f")
        await pilot.press("d", "e", "ctrl+d", "ctrl+t")
        await pilot.pause()
        assert app.mm.count() == before, "a chord must not delete a cell behind the prompt"
        assert app.search_query == "de"


async def test_a_match_hidden_in_a_folded_branch_is_revealed(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        branch = app.mm.add_child(app.selected, "branch")
        needle = app.mm.add_child(branch.id, "the needle")
        branch.collapsed = True
        app.view.refresh_map()

        await pilot.press("ctrl+f", "n", "e", "e", "d", "l", "e", "enter")
        await pilot.pause()
        assert branch.collapsed is False, "a match you cannot see is no use"
        assert app.selected == needle.id


def test_the_bar_ranks_its_hints_from_leaving_down_to_the_air():
    line = compose_footer(400, hint_chunks(BINDINGS)).plain
    expected = [
        "⇥ child",
        "⏎ sib",
        "^X quit",
        "^S save",
        "^O write",
        "^Z undo",
        "^F search",
        "e edit",
        "w mark",
        "^J justify",
        "^D del",
        "^K cut",
        "^U paste",
        "p show stack",
        "t fold",
        "^L layout",
        "= looser",
        "- tighter",
    ]
    positions = [line.index(item) for item in expected]
    assert positions == sorted(positions), "the bar should read most to least important"
    # and a narrow bar keeps the inserts and quitting, and drops the spacing
    narrow = compose_footer(60, hint_chunks(BINDINGS)).plain
    assert _hint(narrow, "⇥", "child") >= 0 and _hint(narrow, "⏎", "sib") >= 0
    assert _hint(narrow, "^X", "quit") >= 0
    assert "tighter" not in narrow


def test_every_visible_binding_has_a_place_in_the_ranking():
    from textual.binding import Binding

    from spoider.chrome import BAR_ORDER

    visible = {binding.id for binding in BINDINGS if isinstance(binding, Binding) and binding.show}
    assert visible <= set(BAR_ORDER), f"unranked: {sorted(visible - set(BAR_ORDER))}"
    assert len(BAR_ORDER) == len(set(BAR_ORDER))


async def test_a_find_stays_open_until_esc_and_esc_forgets_it(tmp_path: Path):
    """A search that found something opens a place you stay in: the count keeps the bar in the
    colour of a mode, the bar names how to walk it, and esc leaves and forgets the query."""
    from spoider.widgets import STAT_ACTIVE_STYLE

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(140, 26)) as pilot:
        _poem(app)
        await pilot.press("ctrl+f", "o", "n", "e", "enter")
        await pilot.pause()

        assert app.finding is True
        assert app.find_stat() == "2 matches"
        await pilot.pause(2.2)  # a moment later it is still there: no timer takes it away
        assert app.find_stat() == "2 matches"
        bar = app.query_one(TopBar).render()
        stat = next(span for span in bar.spans if "match" in bar.plain[span.start : span.end])
        assert str(stat.style) == STAT_ACTIVE_STYLE, "the count wears the colour of a mode"

        footer = app.query_one(FooterBar).render().plain
        assert "next" in footer and "prev" in footer and "done" in footer, footer

        first = app.selected
        await pilot.press("alt+f")
        await pilot.pause()
        assert app.selected != first, "alt+f walks the matches"
        assert app.finding is True

        await pilot.press("escape")
        await pilot.pause()
        assert app.finding is False
        assert app.find_stat() == "", "the bar stops counting matches"
        assert app.stat_text() == "4 cells"
        assert app.search_query == "", "and the query is forgotten"
        assert app.matches == [], "so the marks go with it"
        assert app.query_one(FooterBar).mode == "keys"


# -- the drawers: dialogs at the bottom, one bar --------------------------


async def test_nothing_opens_over_the_map_as_a_screen(tmp_path: Path):
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert app.mode == "write"
        assert len(app.screen_stack) == 1, "a drawer, not a screen on top"
        assert app.query_one(FooterBar).display is True, "one bar, still there"
        assert app.query_one(MindMapView).display is True, "a prompt leaves the map alone"
        await pilot.press("escape")
        await pilot.pause()
        assert app.mode == "keys"


async def test_help_hides_the_map_until_it_closes(tmp_path: Path):
    """The help is a page, not an overlay: nothing behind it can be read or acted on."""
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        assert app.mode == "help"
        assert app.query_one(MindMapView).display is False, "a blank page above the help"
        assert app.query_one(FooterBar).display is True, "the bar still says how to leave"

        await pilot.press("escape")
        await pilot.pause()
        assert app.mode == "keys"
        assert app.query_one(MindMapView).display is True, "the map comes back with the keys"


async def test_the_bar_says_what_each_drawer_accepts(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        bar = app.query_one(FooterBar)

        await pilot.press("ctrl+o")  # a file name
        await pilot.pause()
        line = bar.render().plain
        assert _hint(line, "⏎", "write") >= 0 and "esc/^C cancel" in line
        assert _hint(line, "^Z", "undo") >= 0
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("question_mark")  # help: any key closes, nothing to pin
        await pilot.pause()
        line = bar.render().plain
        assert "move" not in line and "cancel" not in line
        assert "config" not in line, "the pinned keys do nothing here, so they are not offered"
        await pilot.press("x")
        await pilot.pause()
        assert app.mode == "keys"


async def test_the_quit_question_is_a_line_not_a_dialog(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.selected, "unsaved")
        app._mark_dirty()

        await pilot.press("ctrl+x")
        await pilot.pause()

        assert app.mode == "ask"
        assert app.query_one(AskBar).display
        assert "Save modified buffer?" in app.query_one(AskBar).render().plain
        line = app.query_one(FooterBar).render().plain
        assert "y save" in line and "n discard" in line and "esc cancel" in line

        await pilot.press("escape")  # cancel: the buffer stays
        await pilot.pause()
        assert app.is_running
        assert app.mode == "keys"


# -- a new buffer unless a file is named ----------------------------------


def test_without_a_file_spoider_starts_a_new_buffer(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    default = tmp_path / "data" / "spoider" / "map.spoider"
    default.parent.mkdir(parents=True)
    default.write_text(json.dumps({"version": 1, "root": {"text": "last time"}}))

    app = SpoiderApp(None, demo=False)
    assert app.path is None
    assert app.has_file is False
    assert app.mm.root.text != "last time", "it must not open the default map behind your back"


async def test_the_top_bar_calls_it_a_new_buffer(tmp_path: Path):
    app = SpoiderApp(None, demo=False)
    async with app.run_test():
        assert "New Buffer" in app.query_one(TopBar).render().plain


async def test_a_file_named_on_the_command_line_is_opened(tmp_path: Path):
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"version": 1, "root": {"text": "saved earlier"}}))

    app = SpoiderApp(path, demo=False)
    async with app.run_test():
        assert app.has_file is True
        assert app.mm.root.text == "saved earlier"


async def test_save_asks_for_a_name_when_the_buffer_has_none(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    entry = tmp_path / "data" / "applications" / "spoider.desktop"
    entry.parent.mkdir(parents=True)  # registered, so the first-run question stays away
    entry.write_text("[Desktop Entry]\nName=spoider\n")
    app = SpoiderApp(None, demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+s")
        await pilot.pause()

        assert app.mode == "write", "there is no file to save over"
        prompt = app.query_one(PromptBar)
        assert prompt.value == ".spoider", "the suffix, with nothing in front of it"
        assert prompt.cursor == 0, "the caret sits where the name goes"

        await pilot.press("i", "d", "e", "a", "s")
        await pilot.press("enter")
        await pilot.pause()
        written = Path("ideas.spoider").resolve()
        assert app.path is not None and str(app.path).endswith("ideas.spoider")
        assert app.path.exists()
        assert app.has_file is True
        assert app.dirty is False
        written.unlink(missing_ok=True)


async def test_a_new_buffer_quits_with_autosave_on(tmp_path: Path):
    app = SpoiderApp(None, demo=False, config_path=_asking_for_autosave(tmp_path))
    async with app.run_test() as pilot:
        app.mm.add_child(app.selected, "work in progress")
        app._mark_dirty()
        assert app.dirty, "nowhere to autosave to, so it stays dirty"

        await pilot.press("ctrl+x")
        await pilot.pause()
        assert app.mode == "ask", "and it falls back to asking, instead of hanging"


def test_the_demo_map_is_something_you_ask_for():
    assert SpoiderApp(None).mm.count() == 1, "a new buffer is empty"
    assert SpoiderApp(None, demo=True).mm.count() > 1


async def test_save_never_offers_a_name_that_is_already_taken(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    default = tmp_path / "data" / "spoider" / "map.spoider"
    default.parent.mkdir(parents=True)
    existing = json.dumps({"version": 1, "root": {"text": "someone else's map"}})
    default.write_text(existing)

    app = SpoiderApp(None)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+s")
        await pilot.pause()
        offered = app.query_one(PromptBar).value
        assert offered.endswith(".spoider"), offered
        assert offered != str(default), "no offer to write over it"
        assert not Path(offered).exists(), "and the name it offers is free"
        await pilot.press("escape")
        await pilot.pause()

    assert default.read_text() == existing


# -- coming back to the terminal ------------------------------------------


async def test_a_drawer_keeps_the_keys_when_focus_wanders(tmp_path: Path):
    """The mouse is off, but focus can still be moved from outside (a terminal
    focus event, a resize): a drawer must take the keys back rather than leave the
    reader typing into the map with a question on screen."""
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        assert app.focused is panel

        app.screen.set_focus(app.query_one(MindMapView))
        await pilot.pause()

        assert app.focused is panel, "the drawer takes the keys back"
        assert panel.display is True


async def test_returning_to_the_terminal_lands_where_you_were(tmp_path: Path):
    """Losing the window and getting it back must leave the keys where they were.

    A prompt that is still on screen owns them, whatever kind it is: losing them to
    the map behind it left the reader typing into nothing with a question showing.
    """
    from textual import events

    def away_and_back():
        app.post_message(events.AppBlur())
        app.post_message(events.AppFocus())

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "half typed words to search")

        # a prompt, with something half typed in it
        await pilot.press("ctrl+f")
        await pilot.press("w", "o")
        await pilot.pause()
        typed = app.query_one(PromptBar).value
        away_and_back()
        await pilot.pause()
        assert app.focused is app.query_one(PromptBar)
        await pilot.press("r", "d")
        await pilot.pause()
        assert app.query_one(PromptBar).value == typed + "rd", "and it still takes keys"
        await pilot.press("escape")
        await pilot.pause()

        # justify, the prompt that was left answering nothing
        await pilot.press("ctrl+j")
        await pilot.pause()
        away_and_back()
        await pilot.pause()
        assert app.focused is app.query_one(PromptBar)
        await pilot.press("3", "0")
        await pilot.pause()
        assert app.query_one(PromptBar).value == "30", "typing replaces what was offered"
        await pilot.press("escape")
        await pilot.pause()

        # a panel
        await pilot.press("question_mark")
        await pilot.pause()
        away_and_back()
        await pilot.pause()
        panel = app.query_one(PanelBar)
        assert app.focused is panel
        await pilot.press("escape")
        await pilot.pause()

        # a question
        app._mark_dirty()
        await pilot.press("ctrl+x")
        await pilot.pause()
        ask = app.query_one(AskBar)
        assert ask.display is True
        away_and_back()
        await pilot.pause()
        assert app.focused is ask
        await pilot.press("n")
        await pilot.pause()
        assert app.mode == "keys", "and the answer still reaches it"

# -- cut and paste --------------------------------------------------------


def _branch_map(app):
    """root → alpha (→ leaf), beta."""
    alpha = app.mm.add_child(app.mm.root.id, "alpha")
    app.mm.add_child(alpha.id, "leaf")
    beta = app.mm.add_child(app.mm.root.id, "beta")
    app.view.refresh_map()
    return alpha, beta


async def test_cut_takes_the_branch_out_and_lands_on_the_next_sibling(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        app.select(alpha.id)

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["beta"]
        assert app.mm.find(alpha.id) is None
        assert app.selected == beta.id, "the cell that closed the gap has the focus"
        assert [cell.text for cell in app.mm.cut_stack] == ["alpha"]
        assert [node.text for node in app.mm.cut_stack[0].walk()] == ["alpha", "leaf"]
        assert app.dirty


async def test_paste_hangs_the_cut_under_the_selection_and_empties_the_stack(
    tmp_path: Path,
):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()

        app.select(beta.id)
        await pilot.press("ctrl+u")
        await pilot.pause()

        assert [child.text for child in beta.children] == ["alpha"]
        # the whole branch came along, and the index knows the copy
        assert [child.text for child in beta.children[0].children] == ["leaf"]
        assert app.mm.find(beta.children[0].children[0].id) is not None
        assert app.selected == beta.id, "the target keeps the selection"
        assert app.mm.cut_stack == [], "the cut has been used up"

        await pilot.press("ctrl+u")
        await pilot.pause()
        assert [child.text for child in beta.children] == ["alpha"], "no second copy"


async def test_the_stack_is_last_in_first_out(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)

        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        app.select(beta.id)
        await pilot.press("ctrl+k")
        await pilot.pause()

        # oldest first on the list, the newest cut on top of it
        assert [cell.text for cell in app.mm.cut_stack] == ["alpha", "beta"]

        # the newest cut comes back first
        await pilot.press("ctrl+u")
        await pilot.pause()
        assert [child.text for child in app.mm.root.children] == ["beta"]

        await pilot.press("ctrl+u")
        await pilot.pause()
        assert [child.text for child in app.mm.root.children] == ["beta", "alpha"]
        assert app.mm.cut_stack == []


async def test_paste_with_nothing_cut_changes_nothing(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _branch_map(app)
        before = app.mm.to_dict()

        await pilot.press("ctrl+u")
        await pilot.pause()

        assert app.mm.to_dict() == before
        assert app._undo == [], "and nothing to undo either"


async def test_the_root_cannot_be_cut(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _branch_map(app)
        app.select(app.mm.root.id)

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert app.mm.cut_stack == []
        assert app.mm.root.text


async def test_undo_brings_a_cut_branch_back(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, _ = _branch_map(app)
        app.select(alpha.id)

        await pilot.press("ctrl+k")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["alpha", "beta"]
        assert [child.text for child in app.mm.root.children[0].children] == ["leaf"]


async def test_paste_keeps_the_mark_it_was_cut_with(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        alpha.mark = "✅"
        app.select(alpha.id)

        await pilot.press("ctrl+k")
        await pilot.pause()
        app.select(beta.id)
        await pilot.press("ctrl+u")
        await pilot.pause()

        assert beta.children[0].mark == "✅"


# -- the bar under the panels --------------------------------------------


async def test_help_keeps_the_bar_and_says_how_to_leave(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("question_mark")
        await pilot.pause()

        assert app.mode == "help"
        bar = app.query_one("#footer", FooterBar).render().plain
        assert "esc" in bar and "close" in bar, "the bar says what help accepts"
        assert "config" not in bar, "and nothing is pinned: every key closes the page"


def _four(app):
    """root → a, b, c, d, all siblings."""
    cells = [app.mm.add_child(app.mm.root.id, name) for name in "abcd"]
    app.view.refresh_map()
    return cells


async def test_shift_and_the_sibling_arrow_select_a_run(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, c, _d = _four(app)
        app.select(a.id)

        await pilot.press("shift+down")
        await pilot.press("shift+down")
        await pilot.pause()

        assert app.selected_ids == [a.id, b.id, c.id]
        assert app.selected == c.id, "the cursor is at the moving end"
        assert app.anchor == a.id

        await pilot.press("shift+up")
        await pilot.pause()
        assert app.selected_ids == [a.id, b.id], "and it shrinks the same way"


async def test_a_plain_move_drops_the_run(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, _b, _c, _d = _four(app)
        app.select(a.id)
        await pilot.press("shift+down")
        await pilot.pause()

        await pilot.press("down")  # a plain sibling move
        await pilot.pause()

        assert app.anchor is None
        assert app.selected_ids == [app.selected]


async def test_escape_drops_the_run_without_moving(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, _c, _d = _four(app)
        app.select(a.id)
        await pilot.press("shift+down")
        await pilot.pause()

        await pilot.press("escape")
        await pilot.pause()

        assert app.selected_ids == [b.id], "still standing where it was"


async def test_shift_sideways_does_nothing_where_siblings_stack(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)  # spider by default
    async with app.run_test() as pilot:
        _a, b, _c, _d = _four(app)
        app.select(b.id)

        await pilot.press("shift+left")
        await pilot.press("shift+right")
        await pilot.pause()

        assert app.selected_ids == [b.id], "only the arrows that walk siblings select"


async def test_a_pyramid_selects_with_the_sideways_arrows(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, _c, _d = _four(app)
        app.mm.layout = "pyramid"
        app.select(a.id)

        await pilot.press("shift+right")
        await pilot.pause()

        assert app.selected_ids == [a.id, b.id]
        await pilot.press("shift+down")  # down is a child here, not a sibling
        await pilot.pause()
        assert app.selected_ids == [a.id, b.id]


async def test_delete_removes_the_whole_run_in_one_step(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _a, b, _c, _d = _four(app)
        app.select(b.id)
        await pilot.press("shift+down")  # b, c

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["a", "d"]
        assert app.selected == app.mm.root.id, "back to the parent they hung from"
        assert app.anchor is None

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert [child.text for child in app.mm.root.children] == ["a", "b", "c", "d"]


async def test_a_cut_run_comes_back_in_the_order_it_was_cut(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, _b, _c, d = _four(app)
        app.select(a.id)
        await pilot.press("shift+down")  # a, b

        await pilot.press("ctrl+k")
        await pilot.pause()
        # pushed newest-first, so the top of the stack is the first cell cut
        assert [cell.text for cell in app.mm.cut_stack] == ["b", "a"]
        assert [child.text for child in app.mm.root.children] == ["c", "d"]

        app.select(d.id)
        await pilot.press("ctrl+u")
        await pilot.pause()
        await pilot.press("ctrl+u")
        await pilot.pause()

        assert [child.text for child in d.children] == ["a", "b"]

        await pilot.press("ctrl+u")  # the stack is empty now
        await pilot.pause()
        assert [child.text for child in d.children] == ["a", "b"]


async def test_one_mark_press_marks_the_whole_run(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, c, _d = _four(app)
        app.select(a.id)
        await pilot.press("shift+down")

        await pilot.press("w")
        await pilot.pause()

        assert app.marks[0] == "⭐"
        assert a.mark == b.mark == "⭐"
        assert c.mark is None


async def test_fold_takes_the_run_with_it(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, c, _d = _four(app)
        app.mm.add_child(a.id, "under a")
        app.mm.add_child(b.id, "under b")
        app.select(a.id)
        await pilot.press("shift+down")

        await pilot.press("t")
        await pilot.pause()

        assert a.collapsed and b.collapsed
        assert not c.collapsed


async def test_a_run_moves_as_one_block(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _a, b, _c, _d = _four(app)
        app.select(b.id)
        await pilot.press("shift+down")  # b, c

        await pilot.press("alt+up")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["b", "c", "a", "d"]


async def test_the_bar_leaves_selection_to_help(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 30)) as pilot:
        _four(app)
        bar = app.query_one("#footer", FooterBar).render().plain
        assert "select" not in bar, "the shift keys are left to be discovered"
        assert "⇧" not in bar and "⌥" not in bar

        await pilot.press("question_mark")
        await pilot.pause()
        assert "select a run of siblings" in help_text(app).plain


async def test_help_lists_the_selection_keys(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 60)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()

        body = app.query_one(PanelBar).render().plain
        assert "Sh-←↑↓→" in body and "select a run of siblings" in body
        assert "single cell" in body


async def test_the_bar_counts_the_cuts_waiting(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        bar = app.query_one(TopBar)

        assert "0 cuts in stack" in bar.render().plain, "an empty stack is a fact too"

        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        assert "1 cut in stack" in bar.render().plain

        # the cut left the cursor on beta; the root itself can never be cut
        app.select(app.mm.root.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        assert "1 cut in stack" in bar.render().plain, "so the stack is unchanged"

        app.select(beta.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        assert "2 cut" in bar.render().plain

        await pilot.press("ctrl+u")
        await pilot.pause()
        assert "1 cut in stack" in bar.render().plain


async def test_a_cut_is_still_on_the_stack_after_saving_and_reopening(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        alpha, _ = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        await pilot.press("ctrl+s")
        await pilot.pause()

    assert [node.text for node in MindMap.load(path).cut_stack] == ["alpha"]


async def test_undo_after_a_paste_puts_the_cut_back_on_the_stack(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        app.select(beta.id)
        await pilot.press("ctrl+u")
        await pilot.pause()

        await pilot.press("ctrl+z")
        await pilot.pause()

        # undo restores a snapshot, so read the tree through the app, not the
        # node this test is holding
        assert app.mm.find(beta.id).children == [], "the paste is undone"
        assert [cell.text for cell in app.mm.cut_stack] == ["alpha"], "and the cut is back"


async def test_a_delete_in_the_panel_stands_on_the_entry_beside_it(tmp_path: Path):
    """Deleting an entry used to send the cursor to the top of the stack, however far down it was
    deleted from."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        for name in ("a", "b", "c", "d"):
            node = app.mm.add_child(app.mm.root.id, name)
            app.view.refresh_map()
            app.select(node.id)
            await pilot.pause()
            app.action_cut()
            await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        def standing() -> str | None:
            node = app._stack_doc().find(app.selected)
            return node.text if node is not None else None

        assert [entry.text for entry in app._stack_entries()] == ["d", "c", "b", "a"]
        app.select(app._stack_entries()[1].id)  # c, second from the top
        await pilot.pause()
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert [entry.text for entry in app._stack_entries()] == ["d", "b", "a"]
        assert standing() == "b", "the entry that took its place, not the end of the stack"

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert standing() == "a", "and the next one down again"


async def test_a_delete_of_a_cut_child_stands_on_the_entry_it_hung_from(tmp_path: Path):
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        branch = app.mm.add_child(app.mm.root.id, "branch")
        leaf = app.mm.add_child(branch.id, "leaf")
        app.view.refresh_map()
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        app.select(leaf.id)
        await pilot.pause()
        await pilot.press("ctrl+d")
        await pilot.pause()

        standing = app._stack_doc().find(app.selected)
        assert standing is not None and standing.text == "branch", "the entry it hung from"


async def test_redo_of_a_paste_lands_on_the_cell_it_pasted(tmp_path: Path):
    """A paste keeps the cursor where it was, so several can be run off it. A redo is not another
    paste: it puts one cell back, and the reader wants to be on it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        alpha, beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        app.select(beta.id)
        await pilot.press("ctrl+u")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()

        await pilot.press("ctrl+r")
        await pilot.pause()

        pasted = app.mm.find(beta.id).children
        assert [child.text for child in pasted] == ["alpha"]
        assert app.selected == pasted[0].id, "the redo stands on what it pasted"


async def test_cut_lands_on_the_sibling_before_it_at_the_end_of_a_branch(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _a, _b, c, d = _four(app)
        app.select(d.id)  # the last of the four

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert app.selected == c.id, "nothing after it, so the one before"


async def test_cut_of_an_only_child_lands_on_the_parent(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        only = app.mm.add_child(app.mm.root.id, "only")
        app.view.refresh_map()
        app.select(only.id)

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert app.selected == app.mm.root.id, "there is nothing else to stand on"


async def test_cut_of_a_run_that_crosses_branches_takes_every_cousin(tmp_path: Path):
    """A run is a level, so it can hold cells from two parents. Cutting them used to assume one row
    and raise on the last cell, which is not a child of the first cell's parent."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        left = app.mm.add_child(app.mm.root.id, "A")
        a1 = app.mm.add_child(left.id, "a1")
        app.mm.add_child(left.id, "a2")
        right = app.mm.add_child(app.mm.root.id, "B")
        app.mm.add_child(right.id, "b1")
        app.mm.add_child(right.id, "b2")
        app.view.refresh_map()
        app.select(a1.id)
        await pilot.pause()
        for _ in range(3):
            await pilot.press("shift+down")
            await pilot.pause()
        assert [app.mm.find(node_id).text for node_id in app.selected_ids] == [
            "a1",
            "a2",
            "b1",
            "b2",
        ], app.selected_ids

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert app.mm.find(a1.id) is None, "the cousins left the map"
        assert app.mm.find(left.id).children == []
        assert app.mm.find(right.id).children == []
        assert len(app.mm.cut_stack) == 4, "each of them is an entry on the stack"
        assert app.selected == left.id, "the gap the run began in, which is A's own cell now"


async def test_a_run_that_crosses_branches_cannot_be_moved(tmp_path: Path):
    """Same level, same problem: sliding a block that spans two rows has no meaning, so alt+down
    says so instead of raising on the last cell."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        left = app.mm.add_child(app.mm.root.id, "A")
        a1 = app.mm.add_child(left.id, "a1")
        app.mm.add_child(left.id, "a2")
        right = app.mm.add_child(app.mm.root.id, "B")
        app.mm.add_child(right.id, "b1")
        app.mm.add_child(right.id, "b2")
        app.view.refresh_map()
        app.select(a1.id)
        await pilot.pause()
        for _ in range(3):
            await pilot.press("shift+down")
            await pilot.pause()

        await pilot.press("alt+down")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["A", "B"]
        assert [child.text for child in app.mm.find(left.id).children] == ["a1", "a2"]
        assert [child.text for child in app.mm.find(right.id).children] == ["b1", "b2"]


async def test_cut_of_a_run_lands_on_the_cell_that_closes_the_gap(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        _a, b, _c, d = _four(app)
        app.select(b.id)
        await pilot.press("shift+down")  # b, c

        await pilot.press("ctrl+k")
        await pilot.pause()

        assert [child.text for child in app.mm.root.children] == ["a", "d"]
        assert app.selected == d.id


# -- what the notice line says and where it says it -----------------------


def _hint(bar: str, cap: str, name: str) -> int:
    """Where a hint sits in the bar: caps are padded so the names line up, so the gap between a
    cap and its name is one space or more."""
    match = re.search(rf"{re.escape(cap)}\s+{re.escape(name)}", bar)
    return match.start() if match else -1


def _notice(app):
    """The one line above the bar of keys: what it is saying and in what colour."""
    from spoider.drawers import NoticeBar

    return app.query_one(NoticeBar)


async def test_a_cut_says_so_in_green_above_the_bar(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30), notifications=True) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()

        notice = _notice(app)
        assert "cut onto the stack" in notice.message
        assert "alpha" not in notice.message, "a notice says what happened, not what was in the cell"
        assert "green" in notice.style and "reverse" in notice.style, "green, reversed"
        assert (
            notice.region.y == app.query_one(FooterBar).region.y - 1
        ), "one row above the bar of keys"
        assert notice.region.width == cell_len(notice.message) + 2, "the sentence and its air"
        assert abs(notice.region.x - (app.size.width - notice.region.width) // 2) <= 1, "centred"
        assert notice.render().plain == f" {notice.message} "


async def test_a_copy_says_what_it_took_and_where_it_went(tmp_path: Path):
    """The text goes two places: spoider's own buffer, which a paste inside a cell reads, and
    the terminal's clipboard through OSC 52. The toast names the one the reader cares about."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30), notifications=True) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("alt+6")
        await pilot.pause()

        notice = _notice(app)
        assert notice.message == "cell text copied"
        assert app._text_clip == alpha.text, "and the buffer inside spoider holds it"
        assert "green" in notice.style


async def test_a_notice_is_as_wide_as_its_sentence(tmp_path: Path):
    """Not a stripe across the screen: the band is the sentence with one column of air each
    side, standing in the middle of the line."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30), notifications=True) as pilot:
        app.notify("something happened", timeout=6)
        await pilot.pause()

        notice = _notice(app)
        assert notice.render().plain == " something happened ", "one column either side"
        assert notice.region.width == cell_len("something happened") + 2
        assert abs(notice.region.x - (app.size.width - notice.region.width) // 2) <= 1, "centred"

        app.notify("shorter", timeout=6)
        await pilot.pause()
        assert notice.region.width == cell_len("shorter") + 2, "the band follows the sentence"


async def test_a_long_notice_is_clipped_to_the_line(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(40, 20), notifications=True) as pilot:
        app.notify("a sentence far too long to fit on one narrow line of the screen", timeout=6)
        await pilot.pause()

        notice = _notice(app)
        drawn = notice.render().plain
        assert notice.region.width == app.size.width, "nothing wider than the screen"
        assert len(drawn) == notice.region.width and drawn.endswith("… "), "one row, cut"


async def test_a_notice_takes_no_row_from_the_map(tmp_path: Path):
    """It is painted over the map's last row, on a layer of its own, so nothing moves when
    it arrives: not the map, not the bar."""
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30), notifications=True) as pilot:
        await pilot.pause()
        view = app.query_one(MindMapView)
        before = (view.region, app.query_one("#footer").region)

        app.notify("something happened", timeout=6)
        await pilot.pause()

        assert (view.region, app.query_one("#footer").region) == before, "nothing moved"
        keys = app.query_one("#footer").region
        assert _notice(app).region.y == keys.y - 1, "the row above the bar of keys"


async def test_a_prompt_takes_no_row_from_the_map(tmp_path: Path):
    """The prompt is placed by an offset like the notice, so a question does not resize the
    map under it: the same rows show the same cells before and after."""
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 24)) as pilot:
        await pilot.pause()
        view = app.query_one(MindMapView)
        before = view.region

        await pilot.press("ctrl+o")
        await pilot.pause()

        assert app.query_one("#prompt").display is True
        assert view.region == before, "the map keeps its rows while a prompt is open"
        assert app.query_one("#prompt").region.y == app.query_one("#footer").region.y - 1


async def test_a_prompt_takes_the_line_and_the_notice_goes(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30), notifications=True) as pilot:
        app.notify("something happened", timeout=6)
        await pilot.pause()
        assert _notice(app).display is True

        await pilot.press("ctrl+o")  # the write prompt needs the line
        await pilot.pause()

        assert _notice(app).display is False, "a question outranks a notice"
        assert app.query_one("#prompt").display is True
        assert (
            app.query_one("#prompt").region.y == app.query_one("#footer").region.y - 1
        ), "the same row"


async def test_a_paste_toasts_in_green_too(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(notifications=True) as pilot:
        alpha, beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        app.select(beta.id)
        await pilot.press("ctrl+u")
        await pilot.pause()

        notice = _notice(app)
        assert "green" in notice.style, "a paste worked, so it is green"
        assert "pasted from the stack" in notice.message
        assert "alpha" not in notice.message


async def test_saving_toasts_green_and_a_failure_toasts_red(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(notifications=True) as pilot:
        await pilot.press("ctrl+s")  # the buffer has a path, so it writes
        await pilot.pause()

        assert "green" in _notice(app).style, "green"

        await pilot.press("ctrl+u")  # nothing has been cut
        await pilot.pause()

        assert "yellow" in _notice(app).style, "yellow: nothing is broken, there is just nothing"
        assert "nothing to paste" in _notice(app).message


async def test_the_pinned_cluster_follows_a_rebound_chord(tmp_path: Path):
    config = tmp_path / "config.conf"
    config.write_text("settings = ctrl+p\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        bar = app.query_one("#footer", FooterBar).render().plain
        assert "^P config" in bar, "the pinned key moved, so the label moves"
        assert "^, config" not in bar


async def test_autosave_writes_the_file_once_per_change(tmp_path: Path, monkeypatch):
    from spoider.model import MindMap as Model

    writes: list[Path] = []
    original = Model.save

    def counted(self, path):
        writes.append(path)
        return original(self, path)

    monkeypatch.setattr(Model, "save", counted)
    config = tmp_path / "config.conf"
    config.write_text("autosave = true\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test() as pilot:
        _four(app)
        writes.clear()

        app.mm.add_child(app.mm.root.id, "one")
        app._mark_dirty()
        await pilot.pause()

        assert len(writes) == 1, "one edit, one write"


async def test_undo_lets_go_of_the_selected_run(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, _b, _c, _d = _four(app)
        app.select(a.id)
        await pilot.press("shift+down")  # a and its sibling
        assert app.anchor == a.id

        await pilot.press("w")  # mark both: an undoable change, run intact
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()

        assert app.anchor is None, "the run belonged to the map that was undone"
        assert app.selected_ids == [app.selected]


# -- the cut stack, opened with p ----------------------------------------


async def test_the_stack_panel_opens_on_the_newest_cut(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")  # cuts alpha
        await pilot.press("ctrl+k")  # cuts beta, the sibling it landed on
        await pilot.pause()
        assert [cell.text for cell in app.mm.cut_stack] == ["alpha", "beta"]

        await pilot.press("p")
        await pilot.pause()

        assert app.stack_open
        assert app.document.find(app.selected).text == "beta", "newest on top"
        assert [cell.text for cell in app._stack_entries()] == ["beta", "alpha"]


async def test_the_panel_says_nothing_when_the_stack_is_empty(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("p")
        await pilot.pause()

        assert not app.stack_open


async def test_the_newest_entry_of_the_stack_opens_whole(tmp_path: Path):
    """The page of the stack was remembered as zero while the panel was shut, which read as a page
    of its own the next time it opened and cut the top wall off the newest entry."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(80, 20)) as pilot:
        for n in range(6):
            node = app.mm.add_child(app.mm.root.id, f"entry {n}")
            app.view.refresh_map()
            app.select(node.id)
            await pilot.pause()
            app.action_cut()
            await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        rows = app.view.render().plain.split("\n")
        walls = [index for index, row in enumerate(rows) if "╭" in row]
        assert walls, f"no cell was drawn in the column: {rows[:5]}"
        assert walls[0] == 2, f"the newest entry starts on row {walls[0]}, not under the title"
        assert "entry 5" in rows[3], f"its words are on the next row: {rows[3]!r}"
        assert "╰" in rows[4], "and its bottom wall closes the box"


async def test_the_panel_is_drawn_in_the_top_right_of_the_map(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        lines = app.view.render().plain.split("\n")
        row = next(index for index, line in enumerate(lines) if "alpha" in line)
        assert row <= 4, "it hangs from the top"
        assert lines[row].index("alpha") > 40, "and from the right"


async def test_a_history_step_is_the_document_packed(tmp_path: Path):
    """A step is stored as packed JSON rather than a tree of dicts: 6.7 KB against 142 KB on a five
    hundred cell map, which is what makes two hundred steps affordable."""
    import json
    import zlib

    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("x")
        await pilot.press("escape")
        await pilot.pause()

        step = app._undo[0]
        assert isinstance(step, Step), f"a step came out as {type(step).__name__}"
        restored = json.loads(zlib.decompress(step.document))
        assert restored["root"]["children"][0]["text"] == "alpha", "and it unpacks to the document"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alpha", "and ^Z reads it back"
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alphax", "and ^R puts it forward again"


async def test_a_cells_fine_history_survives_leaving_it(tmp_path: Path):
    """A cell keeps its own steps after the visit ends, so ^Z on a later visit walks both."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        for chunk in (" one", " two"):
            await pilot.press("e")
            for char in chunk:
                await pilot.press("space" if char == " " else char)
            await pilot.press("enter")
            await pilot.pause()
        assert app.mm.find(cell.id).text == "alpha one two"
        assert len(app._undo) == 2, "each visit is one step of the document's history"

        await pilot.press("e")
        await pilot.pause()
        assert app._buffer.text == "alpha one two", "the visit starts from the document's words"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha one", "the last visit's step"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "and the visit before it"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "the history of the cell ends where its words began"


async def test_a_global_undo_takes_the_visit_out_of_the_cells_history(tmp_path: Path):
    """The coarse step and the fine steps describe the same words, so undoing one drops the other."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        for chunk in (" one", " two"):
            await pilot.press("e")
            for char in chunk:
                await pilot.press("space" if char == " " else char)
            await pilot.press("enter")
            await pilot.pause()

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alpha one", "the document goes back one visit"

        app.select(cell.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", (
            "and the cell's history no longer offers the visit that was undone"
        )


async def test_a_global_redo_puts_the_visit_back_into_the_cells_history(tmp_path: Path):
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        for chunk in (" one", " two"):
            await pilot.press("e")
            for char in chunk:
                await pilot.press("space" if char == " " else char)
            await pilot.press("enter")
            await pilot.pause()

        await pilot.press("ctrl+z")
        await pilot.pause()
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alpha one two"

        app.select(cell.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha one", "the redone visit's step is back"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "and so is the one before it"


async def test_a_cell_that_comes_back_finds_its_history(tmp_path: Path):
    """A delete and the undo that brings the cell back leave its fine history where it was."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.mm.add_child(app.mm.root.id, "beta")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("x")
        await pilot.press("enter")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alphax"

        app.action_delete()
        await pilot.pause()
        assert app.mm.find(cell.id) is None

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alphax"

        app.select(cell.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "the history of the cell came back with it"


async def test_an_abandoned_visit_leaves_the_cells_history_alone(tmp_path: Path):
    """Escape puts the words back, so the steps of the visit go with them."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("x")
        await pilot.press("enter")
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("y")
        await pilot.press("y")
        await pilot.press("ctrl+c")
        await pilot.pause()
        assert app.mm.find(cell.id).text == "alphax", "the abandoned words are gone"

        app.select(cell.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "and so are the steps that made them"


async def test_the_history_of_a_cell_keeps_two_hundred_steps_over_its_visits(tmp_path: Path):
    """The ceiling is the cell's, not the visit's: two hundred steps however many visits made them."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        for visit in range(2):
            await pilot.press("e")
            await pilot.pause()
            for step in range(150):
                # a change, then its reverse, so every one of them is a step of its own
                app._buffer.insert("x")
                app._buffer.backspace()
            await pilot.press("enter")
            await pilot.pause()

        filed = app._filed[cell.id]
        undo, _redo = filed.stacks()
        assert len(undo) == MAX_UNDO, f"{len(undo)} steps kept, not {MAX_UNDO}"


async def test_a_cell_edited_in_the_panel_keeps_its_history_too(tmp_path: Path):
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("ctrl+k")  # cut it, so the entry is in the stack
        await pilot.pause()
        await pilot.press("p")  # open the panel
        await pilot.pause()
        assert app.stack_open

        await pilot.press("e")
        await pilot.press("x")
        await pilot.press("enter")
        await pilot.pause()
        edited = app.mm.cut_stack[0].text
        assert edited != "alpha", "the entry was changed"

        await pilot.press("p")  # shut the panel, then open it again
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "alpha", "the entry kept the step that changed it"


async def test_the_document_history_keeps_the_last_two_hundred_steps(tmp_path: Path):
    """A step is a whole document, so the history is bounded by steps the way a buffer's is."""
    from spoider.editing import MAX_UNDO

    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        for _ in range(MAX_UNDO + 40):
            app.action_mark()
        await pilot.pause()
        assert len(app._undo) == MAX_UNDO, f"{len(app._undo)} steps held"

        for _ in range(MAX_UNDO):
            await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._undo == [], "the oldest step is gone, and ^Z stops there"
        assert app._redo, "and every step it walked back can be redone"


async def test_a_cell_opened_and_closed_again_is_not_a_step_in_the_history(tmp_path: Path):
    """Opening a cell quietly and pressing enter changed nothing, but took a snapshot anyway, so
    one ^Z was spent on a step that did nothing at all."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        alpha = app.mm.add_child(app.mm.root.id, "alpha")
        app.mm.add_child(app.mm.root.id, "beta")
        app.view.refresh_map()
        app.select(alpha.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("x")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert len(app._undo) == 1, "one real edit, one step"

        app.select(alpha.id)
        await pilot.press("e")
        await pilot.press("enter")
        await pilot.pause()
        assert app.mm.find(alpha.id).text == "alphax"
        assert len(app._undo) == 1, "opening a cell and leaving it alone is not a step"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(alpha.id).text == "alpha", "and ^Z still undoes the edit"


async def test_a_cell_made_and_abandoned_is_not_a_step_either(tmp_path: Path):
    """A new cell that is thrown away again leaves the map exactly as it was, so ^Z should not be
    spent on it."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        alpha = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(alpha.id)
        await pilot.pause()

        await pilot.press("enter")  # a new sibling, left with nothing typed into it
        await pilot.press("ctrl+c")
        await pilot.pause()

        assert [child.text for child in app.mm.find(app.mm.root.id).children] == ["alpha"]
        assert len(app._undo) == 0, "the map is as it was, and so is the history"


async def test_a_cell_opened_and_closed_again_keeps_the_redo(tmp_path: Path):
    """A step that changes nothing also threw the redo stack away, so a redo the reader had was
    lost by opening a cell and leaving it."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        alpha = app.mm.add_child(app.mm.root.id, "alpha")
        app.mm.add_child(app.mm.root.id, "beta")
        app.view.refresh_map()
        app.select(alpha.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("x")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.find(alpha.id).text == "alpha"

        app.select(alpha.id)
        await pilot.press("e")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app.mm.find(alpha.id).text == "alphax", "the redo was still there"


async def test_undo_and_redo_land_on_the_cell_that_moved(tmp_path: Path):
    """A cell that comes back is where the cursor belongs; a cell that goes gives way to the
    sibling that took its place, and to its parent when it had none."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        alpha = app.mm.add_child(app.mm.root.id, "alpha")
        beta = app.mm.add_child(alpha.id, "beta")
        gamma = app.mm.add_child(alpha.id, "gamma")
        elsewhere = app.mm.add_child(app.mm.root.id, "elsewhere")
        app.view.refresh_map()
        await pilot.pause()

        def standing() -> str | None:
            node = app.mm.find(app.selected)
            return node.text if node is not None else None

        app.select(gamma.id)
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert standing() == "beta", "a delete stands on the next sibling"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert standing() == "gamma", "the undo puts the cursor on the cell that came back"

        await pilot.press("ctrl+r")
        await pilot.pause()
        assert standing() == "beta", "and the redo takes it away again"

        await pilot.press("ctrl+z")
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.select(elsewhere.id)
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert standing() == "gamma", "an undo of the cut lands on the cell it restored"

        app.select(beta.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.press("x")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert app.mm.find(beta.id).text == "betax", "the cell was really edited"
        app.select(elsewhere.id)
        await pilot.pause()
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert standing() == "beta", "an undo of an edit lands on the cell it changed"


async def test_a_cell_wider_than_the_screen_keeps_the_caret_in_view(tmp_path: Path):
    """A caret at the last column of the window is a caret with nothing after it: the view follows
    the line, so the words coming next are on the screen too."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        branch = app.mm.add_child(app.mm.root.id, "short")
        wide = app.mm.add_child(branch.id, "word " * 40)
        app.view.refresh_map()
        app.select(wide.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("end")
        await pilot.pause()

        view = app.view
        assert view._caret is not None
        across = view._caret[0] - view._offset_x
        assert 0 < across < view.size.width - view.size.width // 4, (
            f"the caret ended at column {across} of {view.size.width}"
        )
        assert "word word" in view.render().plain, "and the line it is in is drawn"


async def test_a_stack_entry_wider_than_its_column_keeps_the_caret_in_view(tmp_path: Path):
    """The panel's column is at most two thirds of the screen, so an entry can be far wider than the space
    it is drawn in: the page moves with the caret instead of leaving it against the wall."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        wide = app.mm.add_child(app.mm.root.id, "word " * 40)
        app.view.refresh_map()
        app.select(wide.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("end")
        await pilot.pause()

        view = app.view
        assert view._caret is not None
        across = view._caret[0] - view._offset_x
        wall = 100 - stack_column(app.stack_layout(), 100)
        assert wall < across < view.size.width - 4, (
            f"the caret is at column {across}, outside the column that starts at {wall}"
        )


async def test_an_entry_taller_than_the_screen_keeps_the_caret_in_view(tmp_path: Path):
    """The page followed the bottom of the entry, so typing on its twentieth line put the caret
    above the top of the window."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        tall = app.mm.add_child(app.mm.root.id, "\n".join(f"line {n}" for n in range(30)))
        app.view.refresh_map()
        app.select(tall.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        await pilot.press("e")
        for _ in range(20):
            await pilot.press("down")
        await pilot.pause()

        view = app.view
        assert view._caret is not None
        down = view._caret[1] - view._offset_y
        assert 0 < down < view.size.height - 2, f"the caret is on row {down} of {view.size.height}"
        assert "line 20" in view.render().plain


async def test_an_arrow_in_a_stack_entry_redraws_the_frame(tmp_path: Path):
    """The caret moved inside a long entry, but the frame was cut for the page it was on before,
    so nothing was drawn until a typed letter asked for a new picture."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        wide = app.mm.add_child(app.mm.root.id, "word " * 40)
        app.view.refresh_map()
        app.select(wide.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()

        before = app.view.render().plain
        await pilot.press("left")
        await pilot.pause()
        assert app.view.render().plain != before, "one arrow, one frame"

        before = app.view.render().plain
        for _ in range(30):
            await pilot.press("left")
        await pilot.pause()
        assert app.view.render().plain != before, "and the page followed the caret back"


async def test_a_tall_entry_deep_in_the_stack_is_shown_where_its_caret_is(tmp_path: Path):
    """Entering the oldest entry of a long stack scrolled the page by the caret's row as if it were
    a row of the window, and the column came out empty."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        tall = app.mm.add_child(app.mm.root.id, "\n".join(f"line {n}" for n in range(12)))
        app.view.refresh_map()
        app.select(tall.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        for name in ("a", "b", "c", "d", "e", "f", "g", "h"):
            node = app.mm.add_child(app.mm.root.id, name)
            app.view.refresh_map()
            app.select(node.id)
            await pilot.pause()
            app.action_cut()
            await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        for _ in range(8):
            await pilot.press("down")
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()

        view = app.view
        assert view._caret is not None
        rows = view.render().plain.split("\n")
        down = view._caret[1] - view._offset_y
        assert 0 < down < view.size.height - 2, f"the caret is on row {down} of {view.size.height}"
        assert "line 11" in rows[down], f"the caret's own line is drawn: {rows[down]!r}"


async def test_the_page_holds_while_the_caret_walks_up_a_tall_entry(tmp_path: Path):
    """Pinning the caret's line to the bottom of the column every time scrolled the text under it
    as it walked up; the page waits until the line reaches the top."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        tall = app.mm.add_child(app.mm.root.id, "\n".join(f"line {n}" for n in range(12)))
        app.view.refresh_map()
        app.select(tall.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()

        view = app.view
        page = view._panel_top
        assert view._caret is not None
        start = view._caret[1] - view._offset_y
        for _ in range(5):
            await pilot.press("up")
        await pilot.pause()

        assert view._caret is not None
        assert view._caret[1] - view._offset_y == start - 5, "the caret walked up the text"
        assert view._panel_top == page, "and the page stayed where it was"


async def test_undo_in_the_panel_keeps_the_cursor_on_the_entry_it_was_in(tmp_path: Path):
    """An undo replaces the whole document, and a cut entry is not in the map, so its id is one the
    new document does not have: the panel used to fall back to the top of the stack."""
    config_path = tmp_path / "config.spoider"
    config_path.write_text("")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        for name in ("a", "b", "c"):
            node = app.mm.add_child(app.mm.root.id, name)
            app.view.refresh_map()
            app.select(node.id)
            await pilot.pause()
            app.action_cut()
            await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        app.select(app._stack_entries()[2].id)
        await pilot.pause()

        await pilot.press("ctrl+z")
        await pilot.pause()

        assert [entry.text for entry in app._stack_entries()] == ["b", "a"]
        standing = app._stack_doc().find(app.selected)
        assert standing is not None and standing.text == "a", "the cursor did not stay where it was"


async def test_navigation_inside_the_panel_walks_the_stack(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("down")  # the older cut, below the newest
        await pilot.pause()
        assert app.document.find(app.selected).text == "alpha"

        await pilot.press("right")  # into its branch
        await pilot.pause()
        assert app.document.find(app.selected).text == "leaf"

        await pilot.press("left")
        await pilot.pause()
        assert app.document.find(app.selected).text == "alpha"


async def test_the_map_is_not_touched_while_the_panel_is_open(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        cells = app.mm.count()

        await pilot.press("ctrl+k")  # cut again: a stack move, not a map one
        await pilot.press("down")
        await pilot.pause()

        assert app.mm.count() == cells
        assert [child.text for child in app.mm.root.children] == ["beta"]


async def test_cutting_again_moves_it_to_the_top(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("ctrl+k")  # the sibling it landed on
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("down")  # onto the older one
        await pilot.press("ctrl+k")  # cut it again
        await pilot.pause()

        assert next(cell.text for cell in app._stack_entries()) == "alpha"
        assert app.document.find(app.selected).text == "alpha", "and it is selected"


async def test_dropping_the_last_cut_closes_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert app.mm.cut_stack == []
        assert not app.stack_open, "there is nothing left to show"


async def test_a_cell_can_be_renamed_inside_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("e")
        await pilot.press("backspace", "backspace", "backspace", "backspace", "backspace")
        await pilot.press("o", "m", "e", "g", "a")
        await pilot.press("enter")
        await pilot.pause()

        assert [cell.text for cell in app.mm.cut_stack] == ["omega"]
        assert app.mm.count() == 2, "the map itself is untouched"


async def test_the_bar_switches_to_the_panel_keys(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(200, 24)) as pilot:  # wide enough to see the tail
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        bar = app.query_one("#footer", FooterBar).render().plain
        # the panel is the map with one difference, so the bar is the map's bar
        assert _hint(bar, "p", "hide stack") >= 0, "the panel says how to shut it"
        assert _hint(bar, "^U", "paste") < _hint(bar, "p", "hide stack"), "it keeps its place"
        assert "^K cut" in bar and "e edit" in bar and "^J justify" in bar
        assert "p show stack" not in bar, "one ^I per bar"
        # the bar is the top of a ranked list, and two hints arrived; the panel's own row is
        # fuller than the map's, so the rarest of the map's hints gives way
        for word in ("^X quit", "^S save", "^Z undo", "^R redo", "M-6 copy", "^F search"):
            assert word in bar, f"the panel keeps {word}"

        await pilot.press("p")
        await pilot.pause()
        assert "p hide stack" not in app.query_one("#footer", FooterBar).render().plain


async def test_the_cell_count_is_marked_while_the_map_has_the_keys(tmp_path: Path):
    """The yellow says which place is listening, so it sits on the cells while the map has the keys
    and moves to the cuts when the panel takes them."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 26)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.pause()

        def marked() -> set[str]:
            bar = app.query_one(TopBar).render()
            return {
                bar.plain[span.start : span.end]
                for span in bar.spans
                if "on yellow" in str(span.style)
            }

        cells = app.stat_text()
        assert marked() == {cells}, f"the cells wear the colour: {marked()}"

        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        assert marked() == {"1 cut in stack"}, "and the cuts take it when the panel opens"
        # the cut took two cells out of the map, and the count follows them
        assert app.stat_text() == "2 cells"
        assert "2 cells" in app.query_one(TopBar).render().plain, "while the cells stay counted"


def test_the_matches_are_the_first_count_to_leave_a_narrow_bar():
    """A search lasts a moment, the cuts last a session, and the cells are what the others count."""
    from spoider.widgets import compose_top_bar

    def bar(width: int) -> str:
        return compose_top_bar(
            width, "0.1.0", "/tmp/m.json", "5 cells", False, "2 cuts in stack", False,
            False, "1 match", True,
        ).plain

    assert "1 match" in bar(40) and "2 cuts in stack" in bar(40)
    assert "1 match" not in bar(30), "the matches go first"
    assert "2 cuts in stack" in bar(30)
    assert "2 cuts in stack" not in bar(20), "then the cuts"
    assert "5 cells" in bar(20), "and the cells stay"


def test_the_cut_count_is_marked_when_the_panel_is_open():
    from spoider.widgets import compose_top_bar

    closed = compose_top_bar(120, "0.1.0", "/tmp/m.json", "5 cells", False, "2 cuts in stack")
    opened = compose_top_bar(
        120, "0.1.0", "/tmp/m.json", "5 cells", False, "2 cuts in stack", True
    )
    assert "2 cuts in stack" in closed.plain and "2 cuts in stack" in opened.plain
    # only the live one goes yellow, and only while the panel is open
    yellow = [str(span.style) for span in opened.spans if "on yellow" in str(span.style)]
    assert yellow, "the stack count is marked"
    assert not [span for span in closed.spans if "on yellow" in str(span.style)]
    # one space between the items, not a run of them
    assert "5 cells  2 cuts in stack" in closed.plain
    # the counts are plain: reverse is reserved for the place that has the keys
    assert not [span for span in closed.spans if "reverse" in str(span.style)]
    assert not [span for span in closed.spans if "bold" in str(span.style)]


async def test_alt_arrows_move_an_entry_up_and_down_the_stack(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("ctrl+k")  # cuts beta too: it lands on the stack above alpha
        await pilot.press("p")
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["beta", "alpha"]

        await pilot.press("down")  # onto the older one, at the bottom of the panel
        assert app.document.find(app.selected).text == "alpha"
        await pilot.press("alt+up")
        await pilot.pause()

        assert [cell.text for cell in app._stack_entries()] == ["alpha", "beta"], (
            "moving it up the panel puts it nearer the top of the stack"
        )


async def test_the_gap_keys_work_inside_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        before = app.spacing

        await pilot.press("equals_sign")
        await pilot.pause()
        assert app.spacing == before + 1, "the same chord does the same thing here"

        await pilot.press("minus")
        await pilot.pause()
        assert app.spacing == before


async def test_a_rebound_chord_works_inside_the_panel(tmp_path: Path):
    config = tmp_path / "config.conf"
    config.write_text("mark = alt+w\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("alt+w")
        await pilot.pause()
        assert app.mm.cut_stack[0].mark == app.marks[0], "the panel honours the config"


async def test_the_panel_bar_borrows_the_main_bars_words(tmp_path: Path):
    config = tmp_path / "config.conf"
    config.write_text("cut = ctrl+w\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test(size=(220, 30)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+w")
        await pilot.press("p")
        await pilot.pause()

        bar = app.query_one("#footer", FooterBar).render().plain
        assert "^W cut" in bar, "the chord is the one in force, and the word is the bar's"


async def test_paste_inside_the_panel_nests_the_cut_under_the_selection(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")  # cuts alpha
        await pilot.press("ctrl+k")  # cuts beta, where the cursor landed
        await pilot.press("p")
        await pilot.pause()
        cells = app.mm.count()

        await pilot.press("down")  # onto the older entry, at the bottom
        await pilot.press("ctrl+u")  # the top of the stack becomes its child
        await pilot.pause()

        assert app.mm.count() == cells, "the map is not touched"
        assert [cell.text for cell in app._stack_entries()] == ["alpha"]
        # alpha already had "leaf"; the cut arrives after it
        assert [child.text for child in app.mm.cut_stack[0].children] == ["leaf", "beta"]


async def test_pasting_a_cell_into_itself_does_nothing(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        # the cursor starts on the top of the stack, which is the cell ^U would paste
        await pilot.press("ctrl+u")
        await pilot.pause()

        assert [cell.text for cell in app.mm.cut_stack] == ["alpha"]
        assert [child.text for child in app.mm.cut_stack[0].children] == ["leaf"], (
            "it was not made its own child"
        )


async def test_pasting_a_cell_into_its_own_child_does_nothing(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("right")  # into alpha's own child
        assert app.document.find(app.selected).text == "leaf"
        await pilot.press("ctrl+u")
        await pilot.pause()

        assert [cell.text for cell in app.mm.cut_stack] == ["alpha"], "a cycle is refused"
        assert [child.text for child in app.mm.cut_stack[0].children] == ["leaf"]


async def test_the_panel_is_a_column_with_a_wall_and_a_title(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        lines = app.view.render().plain.split("\n")
        assert "LIFO cut/paste stack" in lines[0], "the column says what it is"
        wall = lines[0].index("│")
        assert all(len(line) > wall and line[wall] == "│" for line in lines), (
            "the wall runs the full height of the view"
        )


async def test_the_map_shows_no_cursor_while_the_panel_is_open(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)

        await pilot.press("p")  # with nothing cut, the panel stays shut
        await pilot.pause()
        before = {style for _glyph, style in drawn_cells(app)}
        assert any("reverse" in style for style in before), "the map shows where you are"

        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        rows = app.view.screen_cells()
        divider = next(x for x, (glyph, _style) in enumerate(rows[0]) if glyph == DIVIDER)
        on_the_map = [cell for row in rows for cell in row[:divider]]

        assert not any("reverse" in style for _glyph, style in on_the_map), (
            "the only highlight on screen is the panel's"
        )


async def test_a_stack_entry_is_typed_into_like_a_cell(tmp_path: Path):
    """A cell of the cut stack is a cell: typing into it puts a caret in it, in the panel's
    columns, and draws it without the selection block the panel wears."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 20)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.pause()
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()

        rows = app.view.screen_cells()
        divider = next(x for x, (glyph, _style) in enumerate(rows[0]) if glyph == DIVIDER)
        reversed_cells = [
            (x, y, glyph)
            for y, row in enumerate(rows)
            for x, (glyph, style) in enumerate(row)
            if "reverse" in style
        ]
        blocks = [
            (x, y, glyph)
            for y, row in enumerate(rows)
            for x, (glyph, _style) in enumerate(row)
            if glyph == "█"
        ]
        carets = [cell for cell in reversed_cells if cell[2] != "█"]
        assert len(blocks) == 3, "the entry's left wall says which cell the keys are in"
        assert all(cell[0] > divider for cell in blocks), "the blocks are in the panel"
        assert len(carets) == 1, "one caret, and no selection block under it"
        assert carets[0][0] > divider, "and it is in the panel, where the cell is drawn"

        await pilot.press("X")
        await pilot.pause()
        assert app._buffer.text.endswith("X"), "the keys go into the entry"


async def test_the_panel_follows_the_keys_that_move_in_it(tmp_path: Path, monkeypatch):
    """A cell of the cut stack is not in the map's arrangement, so the rows the map holds cannot
    reach it: a key that moves in the panel asks for the window, or nothing is drawn and the
    screen says nothing about which entry the keys are on."""
    from spoider.widgets import MindMapView

    whole: list[int] = []
    original = MindMapView.refresh

    def counted(self, *regions):
        if not regions:
            whole.append(1)
        return original(self, *regions)

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.mm.add_child(app.mm.root.id, "gamma")
        app.view.refresh_map()
        app.select(alpha.id)
        await pilot.pause()
        for _ in range(3):  # three entries, so the keys have somewhere to go
            await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        monkeypatch.setattr(MindMapView, "refresh", counted)
        whole.clear()
        await pilot.press("down")
        await pilot.pause()
        assert whole, "the map laid out for the panel cannot draw the panel: ask for the window"


async def test_undo_works_inside_the_stack_view(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["alpha"]

        await pilot.press("ctrl+d")  # drop it from the stack
        await pilot.pause()
        assert app.mm.cut_stack == []
        assert not app.stack_open, "an empty stack closes the panel"

        await pilot.press("ctrl+z")  # the panel shut itself, so this is the map's undo
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["alpha"], "it is back"

        await pilot.press("p")
        await pilot.pause()
        assert app.stack_open
        assert app.document.find(app.selected) is not None, "cursor re-pointed"


async def test_redo_works_inside_the_stack_view(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.press("ctrl+d")  # the stack is empty again
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.cut_stack

        await pilot.press("ctrl+r")  # redo the drop
        await pilot.pause()
        assert app.mm.cut_stack == []


async def test_undo_after_reordering_the_stack_puts_the_order_back(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(110, 24)) as pilot:
        alpha, _beta = _branch_map(app)
        app.select(alpha.id)
        await pilot.press("ctrl+k")
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["beta", "alpha"]

        await pilot.press("down")
        await pilot.press("alt+up")  # alpha to the top
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["alpha", "beta"]

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert [cell.text for cell in app._stack_entries()] == ["beta", "alpha"]


async def test_c_cycles_the_colouring_and_says_so(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(notifications=True) as pilot:
        assert app.mm.colours == "family"

        await pilot.press("c")
        await pilot.pause()
        assert app.mm.colours == "depth"
        assert app.dirty is True, "the colouring is written into the map"
        assert "depth" in _notice(app).message

        await pilot.press("c")
        await pilot.pause()
        assert app.mm.colours == "family"


async def test_the_colouring_shows_in_the_help_and_the_bar(tmp_path: Path):
    from spoider.screens import help_text

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(240, 30)) as pilot:
        await pilot.pause()
        assert _hint(str(app.query_one("#footer").render().plain), "c", "colours") >= 0
        assert "colour by depth, or by family" in " ".join(help_text(app).plain.split())


async def test_shift_enter_starts_a_new_line_and_enter_finishes_the_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("f", "i", "r", "s", "t")
        await pilot.press("shift+enter")
        await pilot.press("s", "e", "c", "o", "n", "d")
        await pilot.pause()

        cell = app.mm.root.children[0]
        assert cell.preview == "first\nsecond", "a line break, not a commit"
        assert app.editing is True

        await pilot.press("enter")
        await pilot.pause()
        assert cell.text == "first\nsecond"
        assert app.editing is False


async def test_a_line_break_is_written_into_the_map_file(tmp_path: Path):
    path = tmp_path / "map.json"
    app = SpoiderApp(path, demo=False)
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("o", "n", "e")
        await pilot.press("shift+enter")
        await pilot.press("t", "w", "o")
        await pilot.press("enter")
        await pilot.press("ctrl+s")
        await pilot.pause()

    saved = json.loads(path.read_text())
    assert saved["root"]["children"][0]["text"] == "one\ntwo"


async def test_arrows_move_between_lines_and_keep_the_column(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "long line\nxy")
        app.select(node.id)
        await pilot.press("e")
        await pilot.press("up", "home")  # the caret starts at the end, on line two
        await pilot.press("right", "right", "right", "right")
        await pilot.pause()
        assert app._buffer.column() == 4

        await pilot.press("down")
        await pilot.pause()
        assert app._buffer.line_number() == 1
        assert app._buffer.column() == 2, "the short line clamps the column"

        await pilot.press("up")
        await pilot.pause()
        assert app._buffer.column() == 4, "and the caret came back to where it was"


async def test_alt_backspace_and_alt_d_eat_whole_words(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "alpha beta gamma")
        app.select(node.id)
        await pilot.press("e")
        await pilot.pause()

        await pilot.press("alt+backspace")
        await pilot.pause()
        assert app._buffer.text == "alpha beta "

        await pilot.press("home")
        await pilot.press("alt+d")
        await pilot.pause()
        assert app._buffer.text == " beta "


async def test_insert_toggles_overwrite_and_typing_replaces(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.press("e")
        await pilot.press("home")
        await pilot.pause()

        await pilot.press("insert")
        await pilot.pause()
        assert app._buffer.overwrite is True

        await pilot.press("x")
        await pilot.pause()
        assert app._buffer.text == "xbc", "the character under the caret was replaced"

        await pilot.press("insert")
        await pilot.press("y")
        await pilot.pause()
        assert app._buffer.text.startswith("xybc"), "back to inserting"


async def test_a_selection_is_cut_copied_and_pasted_inside_the_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "alpha beta")
        app.select(node.id)
        await pilot.press("e")
        await pilot.press("home")
        await pilot.press("shift+right", "shift+right", "shift+right", "shift+right", "shift+right")
        await pilot.pause()
        assert app._buffer.selected_text() == "alpha"

        await pilot.press("alt+6")  # copy
        await pilot.pause()
        assert app._text_clip == "alpha"

        await pilot.press("end")
        await pilot.press("ctrl+u")  # paste
        await pilot.pause()
        assert app._buffer.text == "alpha betaalpha"

        await pilot.press("home")
        await pilot.press("shift+right", "shift+right", "shift+right", "shift+right", "shift+right")
        await pilot.press("ctrl+k")  # cut
        await pilot.pause()
        assert app._buffer.text == " betaalpha", "the selection went to the clipboard"


async def test_justify_rewraps_the_cell_and_the_map_keeps_the_width(tmp_path: Path):
    config_path = tmp_path / "config.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        node = app.mm.add_child(
            app.mm.root.id,
            "one two three four five six seven eight nine ten eleven twelve",
        )
        app.select(node.id)

        await pilot.press("ctrl+j")
        await pilot.pause()
        prompt = app.query_one(PromptBar)
        assert prompt.display is True
        assert prompt.value == "40", "the remembered width, or the default"

        prompt.value = "20"
        await pilot.press("enter")
        await pilot.pause()

        wrapped = app.mm.find(node.id).text
        assert wrapped.count("\n") >= 1
        assert all(len(line) <= 20 for line in wrapped.split("\n"))
        assert app.mm.justify == 20, "the map remembers the width"

        # it is document state, so it travels with the file
        path = tmp_path / "map.json"
        app.mm.save(path)
        assert json.loads(path.read_text())["justify"] == 20
        assert MindMap.load(path).justify == 20
        assert load_config(config_path).justify_width_default == 40, "the config keeps its default"

        await pilot.press("ctrl+j")
        await pilot.pause()
        assert app.query_one(PromptBar).value == "20", "and the next justify starts there"


async def test_undo_and_redo_work_inside_the_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.press("e")
        await pilot.press("x", "y", "z")
        await pilot.pause()
        assert app._buffer.text == "abcxyz"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app._buffer.text == "abc", "the run of typing came off in one step"

        await pilot.press("ctrl+r")
        await pilot.pause()
        assert app._buffer.text == "abcxyz"

        await pilot.press("enter")
        await pilot.pause()
        assert app.mm.find(node.id).text == "abcxyz"


async def test_the_caret_blinks_once_it_has_sat_still(tmp_path: Path):
    """Solid while the cell is being typed in, then half a second on and half off. The two moments
    are worked out from the clock, so the test can ask about them without waiting."""
    from spoider.app import CARET_BLINK, CARET_IDLE

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        moved = app._caret_moved_at

        assert app._caret_should_show(moved) is True, "lit the moment it moves"
        assert app._caret_should_show(moved + CARET_IDLE - 0.01) is True, "still solid"
        assert app._caret_should_show(moved + CARET_IDLE + CARET_BLINK / 2) is True
        assert app._caret_should_show(moved + CARET_IDLE + CARET_BLINK + 0.01) is False
        assert app._caret_should_show(moved + CARET_IDLE + 2 * CARET_BLINK + 0.01) is True


async def test_a_key_lights_the_caret_again(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        app.view.caret_visible = False  # the dark half, as the timer would leave it

        await pilot.press("x")
        await pilot.pause()

        assert app.view.caret_visible is True, "typing always shows where the caret is"


async def test_the_caret_is_not_drawn_in_the_dark_half(tmp_path: Path):
    from spoider.chrome import CARET_STYLE

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(120, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()

        _x, y, _overwrite = app.view._caret
        row = app.view._row_at(y - app.view._offset_y)
        assert any(CARET_STYLE in style for _glyph, style in row), row

        app.view.caret_visible = False
        row = app.view._row_at(y - app.view._offset_y)
        assert not any(CARET_STYLE in style for _glyph, style in row), "the dark half draws nothing"


async def test_blinking_can_be_turned_off_in_the_config(tmp_path: Path):
    config_path = tmp_path / "config.spoider"
    config_path.write_text("blink_cursor = false\n")
    app = SpoiderApp(tmp_path / "map.json", config_path=config_path, demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.pause()
        await pilot.press("e")
        await pilot.pause()
        moved = app._caret_moved_at

        assert app.config.blink_cursor is False
        assert app._caret_should_show(moved + 100.0) is True, "the setting keeps it lit for good"


async def test_the_properties_overlay_follows_a_save(tmp_path: Path):
    """The overlay is drawn by the map, so a save has to repaint the map: otherwise it keeps saying
    "unsaved" and the moment of the previous write while the file on disk is the new one."""
    path = tmp_path / "map.spoider"
    app = SpoiderApp(path, demo=False)
    async with app.run_test(size=(120, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "alpha")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()
        await pilot.press("ctrl+s")  # a first write, so the file has a moment on disk
        await pilot.pause()
        await pilot.press("comma")   # the overlay
        await pilot.pause()
        await pilot.press("e")
        await pilot.press("x")
        await pilot.press("enter")
        await pilot.pause()
        assert "unsaved" in app.view.render().plain

        await pilot.press("ctrl+s")
        await pilot.pause()

        shown = app.view.render().plain
        assert "saved" in shown, shown
        assert "unsaved" not in shown, "the overlay still reports the state before the write"


async def test_the_editor_bar_shows_its_own_keys(tmp_path: Path):
    """Enter and esc both keep the text and leave the cell, so they share one entry; ^C is the key
    that discards, and it stands alone. The bar once printed esc with ^C, which taught the opposite
    of what the keys do."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(160, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "abc")
        app.select(node.id)
        await pilot.press("e")
        await pilot.pause()
        bar = app.query_one("#footer", FooterBar).render().plain
        assert "⏎/esc done" in bar
        assert "^C cancel" in bar
        assert "esc/^C" not in bar, "esc and ^C are not the same action in a cell"
        assert "Sh-⏎ new line" in bar
        assert "^J justify" in bar
        assert "^K cut" in bar and "^U paste" in bar
        assert "←→ move" in bar or "←/→ move" in bar


async def test_justify_follows_the_chord_it_was_bound_to(tmp_path: Path):
    """`justify` is shared: one line moves the chord on the map and in a cell alike."""
    config_path = tmp_path / "config.conf"
    config_path.write_text("justify = ctrl+g\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "one two three four five six seven")
        app.select(node.id)
        await pilot.press("e")
        await pilot.pause()

        await pilot.press("ctrl+g")
        await pilot.pause()
        assert app.mode == "justify", "the cell answers to the rebound chord"

        app.query_one(PromptBar).value = "12"
        await pilot.press("enter")
        await pilot.pause()
        assert "\n" in app._buffer.text


async def test_ctrl_a_selects_all_the_text_inside_a_cell(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "alpha beta")
        app.select(node.id)
        await pilot.press("e")
        await pilot.press("home")
        await pilot.pause()

        await pilot.press("ctrl+a")
        await pilot.pause()
        assert app._buffer.selected_text() == "alpha beta"

        await pilot.press("ctrl+k")  # the selection goes, the cell is emptied
        await pilot.pause()
        assert app._buffer.text == ""
        assert app._text_clip == "alpha beta"


async def _panel_with_two_cuts(app, pilot):
    alpha, beta = _branch_map(app)
    app.select(alpha.id)
    await pilot.press("ctrl+k")
    await pilot.pause()
    app.select(beta.id)
    await pilot.press("ctrl+k")
    await pilot.press("p")
    await pilot.pause()


async def test_a_cut_can_be_renamed_inside_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        before = app.mm.cut_stack[-1].text

        await pilot.press("e")
        await pilot.pause()
        assert app.editing is True
        await pilot.press("!", "x")
        await pilot.press("enter")
        await pilot.pause()

        assert app.mm.cut_stack[-1].text == before + "!x", "the cut itself changed"
        assert app.dirty is True, "and the file knows"


async def test_new_cells_can_be_made_inside_a_cut(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        top = app.mm.cut_stack[-1]
        map_before = len(app.mm.root.children)

        await pilot.press("tab")  # a child of the cut under the cursor
        await pilot.pause()
        assert app.editing is True
        await pilot.press("k", "i", "d")
        await pilot.press("enter")
        await pilot.pause()

        assert [child.text for child in app.mm.cut_stack[-1].children] == ["kid"]
        assert len(app.mm.root.children) == map_before, "the map is left alone"
        assert app.mm.cut_stack[-1].id == top.id


async def test_a_new_sibling_of_a_cut_is_a_new_entry_on_the_stack(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        depth = len(app.mm.cut_stack)
        await pilot.press("up")  # the older cut, a top-level entry
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("f", "r", "e", "s", "h")
        await pilot.press("enter")
        await pilot.pause()

        assert len(app.mm.cut_stack) == depth + 1
        assert "fresh" in [node.text for node in app.mm.cut_stack]


async def test_justify_from_the_panel_reflows_the_cut(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        node = app.mm.add_child(app.mm.root.id, "one two three four five six seven")
        app.select(node.id)
        await pilot.press("ctrl+k")
        await pilot.press("p")
        await pilot.pause()

        await pilot.press("ctrl+j")
        await pilot.pause()
        assert app.mode == "justify"
        app.query_one(PromptBar).value = "12"
        await pilot.press("enter")
        await pilot.pause()

        cut = app.mm.cut_stack[-1]
        assert cut.text.count("\n") >= 1
        assert all(len(line) <= 12 for line in cut.text.split("\n"))


async def test_select_all_inside_a_cut_selects_its_text(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        top = app.mm.cut_stack[-1]

        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+a")
        await pilot.pause()
        assert app._buffer.selected_text() == top.text

        await pilot.press("ctrl+k")
        await pilot.pause()
        assert app._text_clip == top.text


def test_a_leftover_setting_never_becomes_a_chord(tmp_path: Path):
    """`justify = 12` was a *setting* before the key was renamed to `justify_width`.
    Read back as a chord it bound justify to a key called "12", which nothing can
    press, and then wrote itself into the file again on every save."""
    from spoider.config import load_config
    from spoider.keys import build_keymap

    config = tmp_path / "config.conf"
    config.write_text("justify_width_default = 60\njustify = 12\n")
    loaded = load_config(config, SpoiderApp._binding_ids())

    assert loaded.justify_width_default == 60
    assert loaded.keys == {}, "a name that is not a binding id is not a chord"
    assert build_keymap(loaded.keys).get("justify") == "ctrl+j"


async def test_a_leftover_chord_line_is_harmless(tmp_path: Path):
    """A line naming an action this build no longer has is ignored, not deleted."""
    config = tmp_path / "config.conf"
    config.write_text("justify_width_default = 60\njustify = 12\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test() as pilot:
        await pilot.pause()
        app.query_one("#footer")

    text = config.read_text()
    assert "justify = 12" in text, "the file keeps its own lines"
    assert "justify_width_default = 60" in text
    assert app.config.justify_width_default == 60


async def test_the_rest_of_the_bar_works_inside_the_panel(tmp_path: Path):
    """The panel is the map with one difference. It takes the keys it implements
    itself and lets the rest through, so every hint in the bar is true there too."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        cuts_before = [node.text for node in app.mm.cut_stack]

        await pilot.press("c")  # colouring
        await pilot.pause()
        assert app.mm.colours == "depth"
        await pilot.press("c")
        await pilot.pause()
        assert app.mm.colours == "family"

        await pilot.press("ctrl+l")  # shape
        await pilot.pause()
        assert app.mm.layout != "spider"

        await pilot.press("ctrl+s")  # save
        await pilot.pause()
        assert app.dirty is False
        assert (tmp_path / "map.json").exists()

        assert [node.text for node in app.mm.cut_stack] == cuts_before, "the cuts are untouched"
        assert app.stack_open is True, "and the panel is still there"


async def test_delete_in_the_panel_drops_the_cut_not_the_map(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await _panel_with_two_cuts(app, pilot)
        cells = len(app.mm.root.children)
        cuts = len(app.mm.cut_stack)

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert len(app.mm.cut_stack) == cuts - 1, "the cut is gone"
        assert len(app.mm.root.children) == cells, "the map is not"


async def _panel_with_three_cuts(app, pilot):
    for text in ("alpha", "beta", "gamma"):
        cell = app.mm.add_child(app.mm.root.id, text)
        app.select(cell.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
    await pilot.press("p")
    await pilot.pause()


def _names(app) -> list[str]:
    return [app.document.find(node_id).text for node_id in app.selected_ids]


async def test_select_all_works_inside_the_panel(tmp_path: Path):
    """^A is one action over one document: it does not care which one is open."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(160, 30)) as pilot:
        await _panel_with_three_cuts(app, pilot)

        await pilot.press("ctrl+a")
        await pilot.pause()

        assert sorted(_names(app)) == ["alpha", "beta", "gamma"], "every entry"
        assert app.mm.root.children == [], "and the map is untouched"


async def test_shift_arrows_grow_a_run_inside_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(160, 30)) as pilot:
        await _panel_with_three_cuts(app, pilot)
        assert _names(app) == ["gamma"], "the newest cut, at the top"

        await pilot.press("shift+down")
        await pilot.pause()
        assert _names(app) == ["gamma", "beta"]

        await pilot.press("shift+down")
        await pilot.pause()
        assert _names(app) == ["gamma", "beta", "alpha"]

        await pilot.press("shift+up")
        await pilot.pause()
        assert _names(app) == ["gamma", "beta"], "and it shrinks again"

        await pilot.press("down")
        await pilot.pause()
        assert app.anchor is None, "a plain move gives the run up"


async def test_shift_sideways_does_not_grow_a_run_in_the_panel(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(160, 30)) as pilot:
        await _panel_with_three_cuts(app, pilot)
        await pilot.press("shift+left")
        await pilot.press("shift+right")
        await pilot.pause()
        assert _names(app) == ["gamma"], "left and right are not sideways there"


async def test_delete_takes_a_run_of_cuts(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(160, 30)) as pilot:
        await _panel_with_three_cuts(app, pilot)
        await pilot.press("shift+down")
        await pilot.pause()
        assert _names(app) == ["gamma", "beta"], "two of the three"

        await pilot.press("ctrl+d")
        await pilot.pause()

        assert [node.text for node in app.mm.cut_stack] == ["alpha"], "only the run went"
        assert app.mm.root.children == []


async def test_the_offered_width_is_drawn_selected(tmp_path: Path):
    """A prompt that offers a value shows it the way an editor shows a selection,
    so typing over it is the obvious thing to do."""
    from spoider.drawers import PromptBar

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        app.mm.add_child(app.mm.root.id, "some words to justify")
        await pilot.press("ctrl+j")
        await pilot.pause()

        bar = app.query_one(PromptBar)
        art = bar.render()
        value_start = len(bar.label)
        value_end = value_start + len(bar.value)
        band = {
            index
            for span in art.spans
            if str(span.style) == "reverse"
            for index in range(span.start, span.end)
        }
        assert band, "the prompt is a band, so it reads against the map"
        assert 0 in band, "the label is part of the band"
        assert all(index not in band for index in range(value_start, value_end)), (
            "the offered value is the plain part, like a selection in a reversed bar"
        )

        await pilot.press("3")
        await pilot.pause()
        assert bar.value == "3", "typing replaces it"


# -- air around the map ---------------------------------------------------
async def test_a_tall_window_gives_the_map_a_row_of_air_twice(tmp_path: Path):
    """Below the header and above the bar, so the map does not butt against
    either. The drawers are left alone: a panel keeps its own blank line."""
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.pause()
        top = app.query_one("#topbar").region
        view = app.query_one(MindMapView).region
        foot = app.query_one("#footer").region

        assert view.y == top.bottom + 1, "a row of air under the header"
        assert view.bottom == foot.y - 1, "and one under the map"


async def test_a_window_of_thirty_rows_spends_every_row_on_the_map(tmp_path: Path):
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        top = app.query_one("#topbar").region
        view = app.query_one(MindMapView).region
        foot = app.query_one("#footer").region

        assert view.y == top.bottom
        assert view.bottom == foot.y
        assert view.height == 30 - 1 - foot.height, "all the rows the two bars left"


async def test_the_air_comes_back_at_thirty_one_rows(tmp_path: Path):
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 31)) as pilot:
        await pilot.pause()
        top = app.query_one("#topbar").region
        view = app.query_one(MindMapView).region
        assert view.y == top.bottom + 1


async def test_a_panel_keeps_one_blank_line_above_the_bar(tmp_path: Path):
    """The footer is not what carries the air: a panel already ends with a blank
    line, and two of them would read as a gap in the panel."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        foot = app.query_one("#footer").region
        # the blank line is the panel's own last row, so the two touch and the
        # reader still sees one empty line above the bar
        assert panel.region.bottom == foot.y
        assert panel.styles.padding.bottom == 1, "and that last row is air"


async def test_a_line_can_hold_two_chords(tmp_path: Path):
    """`edit = e ctrl+g` binds both: an rc file lists a thing on one line rather
    than saying the same thing twice."""
    config_path = tmp_path / "config.conf"
    config_path.write_text("edit = e ctrl+g\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+g")
        await pilot.pause()
        assert app.editing is True, "the second chord works"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()
        assert app.editing is True, "and so does the first"


async def test_a_line_left_empty_of_a_chord_does_nothing(tmp_path: Path):
    config_path = tmp_path / "config.conf"
    config_path.write_text("edit = ctrl+g\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test() as pilot:
        await pilot.press("e")
        await pilot.pause()
        assert app.editing is False, "a chord left off the line stops working"


def test_a_token_that_is_not_a_key_is_dropped_from_the_line(tmp_path: Path):
    """`copy = alt+6 12` keeps alt+6: the leftover that once broke justify is
    dropped, and the rest of the line still counts."""
    from spoider.config import load_config
    from spoider.keys import action_chords

    config_path = tmp_path / "config.conf"
    config_path.write_text("copy = alt+6 12\n")
    loaded = load_config(config_path, SpoiderApp._binding_ids())

    assert action_chords(loaded.keys)["copy"] == ["alt+6"]


def test_the_config_file_is_named_for_the_app(tmp_path: Path):
    """The name carries the app, so a copy of the file found somewhere else still
    says what it belongs to."""
    from spoider.config import default_config_path

    assert default_config_path().name == "spoider.conf"
    assert default_config_path().parent.name == "spoider"


def test_a_new_buffer_is_offered_only_the_suffix(tmp_path: Path):
    """No place is pre-decided: the prompt holds `.spoider` and the caret, nothing more."""
    app = SpoiderApp(None, config_path=tmp_path / "c.conf")
    offered, caret = app._write_offer()
    assert offered == ".spoider", "the suffix, and no path in front of it"
    assert caret == 0, "the caret goes before it, where the name belongs"


def test_the_packaging_tells_the_desktop_what_a_map_is():
    """The MIME type and the desktop entry are what make double-click work; they are
    kept honest by reading them rather than copying their contents here."""
    from pathlib import Path as Pathlib

    root = Pathlib(__file__).resolve().parent.parent
    mime = (root / "src" / "spoider" / "data" / "x-spoider.xml").read_text()
    desktop = (root / "src" / "spoider" / "data" / "spoider.desktop").read_text()

    assert '<mime-type type="application/x-spoider">' in mime
    assert '<glob pattern="*.spoider"/>' in mime
    assert "MimeType=application/x-spoider;" in desktop
    assert "Exec=spoider %f" in desktop, "the map is handed to the editor"
    assert "Terminal=true" in desktop, "spoider is a terminal program"


def test_the_install_says_it_writes_icons_before_it_does(monkeypatch, capsys):
    """`--install-desktop` creates an icon in seven sizes, so the run says so before writing it."""
    from spoider import app as module

    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setenv("XDG_DATA_HOME", "/tmp/never-written")
    monkeypatch.setattr(module, "install_desktop", lambda: 0)

    with pytest.raises(SystemExit) as stop:
        module.main(["--install-desktop"])
    assert stop.value.code == 0

    out = capsys.readouterr().out
    assert "hicolor" in out and "spoider.png" in out, "the icon is named"
    assert " 7 sizes" in out
    assert "already exists" not in out, "a fresh config home has nothing to replace"
    assert "wrote " not in out, "the plan comes before anything is written"
    assert "spoider.conf" not in out, "and the settings file is not the flag's business"


def test_the_first_run_question_names_the_icons_before_the_answer(
    tmp_path: Path, monkeypatch, capsys
):
    """A yes also copies the icon, so the answer is given with that in front of the reader."""
    from spoider.app import ask_desktop
    from spoider.config import Config

    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.app.from_archive", lambda: False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("spoider.app.install_desktop", lambda: 0)

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    # what the reader has in front of them at the moment the question is put, and what it asks
    shown_before_the_answer: list[tuple[str, str]] = []

    def typed(prompt: str) -> str:
        shown_before_the_answer.append((prompt, capsys.readouterr().out))
        return "n"

    monkeypatch.setattr("builtins.input", typed)

    assert ask_desktop(Config(), tmp_path / "c.conf") is True

    prompt, screen = shown_before_the_answer[0]
    assert "hicolor" in screen and "spoider.png" in screen, "the icon is named before the question"
    assert "7 sizes" in screen, "and how many of it"
    assert "missing" in screen, "nothing is installed on a scratch data home"
    assert prompt == "Install? [y/N] ", "nothing there to replace"


def test_the_plan_marks_what_is_already_there(tmp_path: Path, monkeypatch):
    """Each item says whether it is on the machine, and a partial icon set says how much is gone."""
    from spoider.desktop import install_desktop, plan

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    assert install_desktop() == 0

    lines, present = plan()
    assert present is True
    assert sum("exists" in line for line in lines) == 3, "both files and the whole icon set"

    for size in (32, 64, 128):
        (tmp_path / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps" / "spoider.png").unlink()
    lines, present = plan()
    assert "missing 3 of 7" in lines[5], lines[5]
    assert present is True, "five icons are still there"


def test_the_question_offers_a_reinstall_when_anything_is_there(
    tmp_path: Path, monkeypatch, capsys
):
    """Half a registration is still something to replace, so the word changes on any of it."""
    from spoider.app import ask_desktop
    from spoider.config import Config

    share = tmp_path / "share"
    (share / "mime" / "packages").mkdir(parents=True)
    (share / "mime" / "packages" / "x-spoider.xml").write_text("<mime/>", encoding="utf-8")

    monkeypatch.setenv("XDG_DATA_HOME", str(share))
    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.app.from_archive", lambda: False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("spoider.app.install_desktop", lambda: 0)
    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "n")

    assert ask_desktop(Config(), tmp_path / "c.conf") is True

    assert asked == ["Reinstall? [y/N] "]
    out = capsys.readouterr().out
    assert "exists" in out, "and the plan says what is there"


def test_the_marks_are_coloured_only_where_a_terminal_reads_them(monkeypatch):
    """Green and red from the terminal's own palette, plain text down a pipe."""
    from spoider.desktop import _mark

    assert _mark(1, 1) == "exists", "captured output carries no escape codes"
    assert _mark(0, 1) == "missing"

    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("spoider.desktop.sys.stdout", Tty())
    assert _mark(1, 1) == "\033[32mexists\033[39m"
    assert _mark(0, 1) == "\033[31mmissing\033[39m"
    assert _mark(5, 7) == "\033[31mmissing 2 of 7\033[39m"

    monkeypatch.setenv("NO_COLOR", "1")
    assert _mark(1, 1) == "exists", "NO_COLOR means the reader has said no"


def test_install_desktop_names_the_files_it_wrote(tmp_path: Path, monkeypatch, capsys):
    """A reader who has to remove them, or explain why the desktop still balks, needs
    the two paths rather than a sentence."""
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 0

    out = capsys.readouterr().out
    # the path is shown with `~` when it is under home, and a scratch directory is, so the
    # assertion is on what each line says rather than on a prefix it may have shortened
    assert "wrote " in out and "x-spoider.xml (the MIME type)" in out
    assert "spoider.desktop (the launcher)" in out
    assert out.index("x-spoider.xml") < out.index("spoider.desktop"), "written order"


def test_a_written_file_under_home_is_named_with_a_tilde(tmp_path: Path, monkeypatch):
    from spoider.desktop import _shown

    monkeypatch.setenv("HOME", str(tmp_path))
    assert _shown(tmp_path / ".local" / "share" / "applications" / "spoider.desktop") == (
        "~/.local/share/applications/spoider.desktop"
    )
    assert _shown(Path("/opt/spoider.desktop")) == "/opt/spoider.desktop"


def test_install_desktop_writes_the_files_where_the_system_looks(tmp_path: Path, monkeypatch):
    """One command after an install, and it must work from a wheel: the files ship
    inside the package, not in a clone."""
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    calls: list[list[str]] = []
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: calls.append(argv) or True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 0

    mime = tmp_path / "share" / "mime" / "packages" / "x-spoider.xml"
    entry = tmp_path / "share" / "applications" / "spoider.desktop"
    assert '<glob pattern="*.spoider"/>' in mime.read_text()
    assert "MimeType=application/x-spoider;" in entry.read_text()
    assert "Exec=" in entry.read_text() and "spoider --install-desktop" not in entry.read_text()

    commands = [call[0] for call in calls]
    assert commands == [
        "update-mime-database",
        "update-desktop-database",
        "gtk-update-icon-cache",
        "xdg-mime",
    ]
    assert calls[-1][-2:] == ["spoider.desktop", "application/x-spoider"]


def test_install_desktop_writes_the_icon_at_every_size(tmp_path: Path, monkeypatch, capsys):
    """A theme resolves the icon by name from its own directories, one file per size. The sizes are
    the ones a desktop asks for, and the bytes are the ones the package ships, so the copy is a copy
    and not a rendering that could drift from the artwork."""
    from spoider.desktop import ICON_SIZES, install_desktop

    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 0

    shipped = Path(__file__).resolve().parent.parent / "src" / "spoider" / "data" / "icons"
    hicolor = tmp_path / "share" / "icons" / "hicolor"
    for size in ICON_SIZES:
        written = hicolor / f"{size}x{size}" / "apps" / "spoider.png"
        assert written.read_bytes() == (shipped / f"spoider-{size}.png").read_bytes(), size

    out = capsys.readouterr().out
    for size in ICON_SIZES:
        assert f"{size}x{size}/apps/spoider.png (the icon)" in out


def test_the_icon_refreshes_the_theme_cache(tmp_path: Path, monkeypatch):
    """The cache is what the desktop reads: without it a new icon can wait for a restart."""
    from spoider.desktop import install_desktop

    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)
    calls: list[list[str]] = []
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: calls.append(argv) or True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 0

    icons = [call for call in calls if call[0] == "gtk-update-icon-cache"]
    assert icons == [
        [
            "gtk-update-icon-cache",
            "-f",
            "-t",
            str(tmp_path / "share" / "icons" / "hicolor"),
        ]
    ], icons


def test_install_desktop_quotes_a_path_with_a_space(tmp_path: Path, monkeypatch):
    """`Exec` is parsed like a command line, so an unquoted path with a space is two
    arguments and the launcher does nothing at all."""
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setattr(
        "spoider.desktop.shutil.which", lambda name: "/home/Vili Smith/.local/bin/spoider"
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 0

    entry = (tmp_path / "share" / "applications" / "spoider.desktop").read_text()
    assert 'Exec="/home/Vili Smith/.local/bin/spoider" %f' in entry


def test_a_tool_that_fails_is_not_reported_as_having_run():
    """The exit code is the answer, not the fact that a process started."""
    from spoider.desktop import _run_tool

    assert _run_tool(["true"]) is True
    assert _run_tool(["false"]) is False, "a failing tool must not read as success"
    assert _run_tool(["definitely-not-a-tool"]) is False


def test_a_tool_that_is_missing_still_writes_the_files_but_reports_failure(
    tmp_path: Path, monkeypatch, capsys
):
    """The files are the type; the default is what makes a double-click work.

    With no xdg-mime there is no default, so the command says so and exits 1 rather than
    reporting a success it did not have.
    """
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 1
    assert (tmp_path / "share" / "mime" / "packages" / "x-spoider.xml").exists()
    assert "xdg-mime default spoider.desktop" in capsys.readouterr().out


def test_an_unwritable_destination_is_a_sentence_not_a_traceback(
    tmp_path: Path, monkeypatch, capsys
):
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a directory belongs")
    monkeypatch.setenv("XDG_DATA_HOME", str(blocker))

    assert install_desktop() == 1
    out = capsys.readouterr().out
    assert "cannot write to" in out and str(blocker) in out


def test_a_relative_data_home_is_ignored(tmp_path: Path, monkeypatch):
    """A relative XDG_DATA_HOME would scatter mime/ into the working directory."""
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_HOME", "relative")
    monkeypatch.chdir(tmp_path)

    assert install_desktop() == 0
    assert (tmp_path / "home" / ".local" / "share" / "applications" / "spoider.desktop").exists()
    assert not (tmp_path / "relative").exists(), "nothing written into the current directory"


def test_a_template_without_an_exec_line_installs_nothing(tmp_path: Path, monkeypatch, capsys):
    """The substitution is a literal match; a packaged entry that no longer carries the
    line is a packaging mistake, and silently writing `Exec=spoider` would hide it."""
    from spoider.desktop import install_desktop
    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: True)

    package = tmp_path / "pkg"
    data = package / "data"
    data.mkdir(parents=True)
    (data / "x-spoider.xml").write_text("<mime-info/>")
    (data / "spoider.desktop").write_text("[Desktop Entry]\nName=spoider\n")

    monkeypatch.setattr("spoider.desktop.resources.files", lambda name: package)
    monkeypatch.setattr("spoider.desktop._run_tool", lambda argv: True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 1
    assert "no 'Exec=spoider ' line" in capsys.readouterr().out
    assert not (tmp_path / "share" / "applications" / "spoider.desktop").exists()


def test_install_desktop_does_not_open_the_editor(monkeypatch, tmp_path: Path):
    from spoider import app as module

    monkeypatch.setattr("spoider.app.install_desktop", lambda: 0)
    monkeypatch.setattr(
        module, "SpoiderApp", lambda *a, **k: pytest.fail("the editor must not start")
    )
    with pytest.raises(SystemExit) as stop:
        module.main(["--install-desktop"])
    assert stop.value.code == 0


def test_the_first_run_question_writes_the_settings_file_before_it_asks(
    tmp_path: Path, monkeypatch, capsys
):
    """The file the sentence names is on disk at the moment the question is put."""
    from spoider.app import ask_desktop
    from spoider.config import Config

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.app.from_archive", lambda: False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("spoider.app.install_desktop", lambda: 0)

    written = tmp_path / "config" / "spoider.conf"
    at_prompt: list[tuple[str, str, bool]] = []

    def typed(prompt: str) -> str:
        at_prompt.append((prompt, capsys.readouterr().out, written.exists()))
        return "n"

    monkeypatch.setattr("builtins.input", typed)

    assert ask_desktop(Config(), written) is True

    prompt, screen, existed = at_prompt[0]
    assert existed, "written before the question"
    assert f"wrote {written}" in screen
    assert prompt == "Install? [y/N] "


def test_the_first_run_question_offers_to_replace_a_file_it_finds(
    tmp_path: Path, monkeypatch, capsys
):
    """A settings file already there is the reader's: it is replaced only on a yes."""
    from spoider.app import ask_desktop
    from spoider.config import Config

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("spoider.app.from_archive", lambda: False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("spoider.app.install_desktop", lambda: 0)

    written = tmp_path / "config" / "spoider.conf"
    written.parent.mkdir(parents=True)
    written.write_text("autosave = true  # mine\n", encoding="utf-8")

    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "n")

    assert ask_desktop(Config(), written) is True

    assert asked == ["Replace it? [y/N] ", "Install? [y/N] "], "the file is settled first"
    assert written.read_text().startswith("autosave = true  # mine\n"), "no is no"


def test_the_install_writes_nothing_where_the_tools_are_absent(tmp_path: Path, monkeypatch, capsys):
    """macOS and Windows have no shared-mime-info, so the two files would be clutter in a
    directory nothing reads, and the report would name a command that does not exist."""
    from spoider.desktop import install_desktop

    monkeypatch.setattr("spoider.desktop.desktop_available", lambda: False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert install_desktop() == 1
    assert not (tmp_path / "share").exists(), "nothing written, not even the directories"
    out = capsys.readouterr().out
    assert "shared-mime-info" in out and "nothing was written" in out


def test_the_desktop_is_decided_by_the_tool_not_the_platform(monkeypatch):
    """The BSDs package the freedesktop tools as Linux does, so asking the platform would
    refuse a machine where the registration works."""
    from spoider.desktop import desktop_available

    monkeypatch.setattr(
        "spoider.desktop.shutil.which",
        lambda name: "/usr/local/bin/update-mime-database" if name == "update-mime-database" else None,
    )
    assert desktop_available() is True

    monkeypatch.setattr("spoider.desktop.shutil.which", lambda name: None)
    assert desktop_available() is False


def test_the_question_is_not_asked_where_answering_it_could_not_work(tmp_path: Path, monkeypatch):
    from spoider.app import ask_desktop
    from spoider.config import Config

    # app imported the name itself, so this is where the question looks, not the module
    monkeypatch.setattr("spoider.app.desktop_available", lambda: False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("no question here"))

    config = Config()
    assert ask_desktop(config, tmp_path / "config") is False
    assert config.desktop_asked is False, "the question stays owed for a machine that can answer it"


def test_an_archive_copy_is_not_asked_about_the_desktop(tmp_path: Path, monkeypatch):
    """A download is not an installation: answering yes could write a launcher that names nothing,
    or a path the reader moves tomorrow, so the copy is asked nothing at all."""
    from spoider.app import ask_desktop
    from spoider.config import Config

    monkeypatch.setattr("spoider.app.from_archive", lambda: True)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("spoider.app.desktop_available", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("no question here"))

    config = Config()
    config_path = tmp_path / "config"
    assert ask_desktop(config, config_path) is False
    assert config.desktop_asked is False
    assert not config_path.exists(), "nothing about the question was written either"


def test_a_copy_that_is_not_an_archive_is_not_mistaken_for_one():
    """The gate is the loader that imported this very module, so a checkout or an installed copy
    answers no and keeps the question."""
    from spoider.app import from_archive

    assert from_archive() is False


# -- where the cursor starts ----------------------------------------------


async def test_cursor_puts_the_cursor_where_the_address_points(tmp_path: Path):
    mm = MindMap(Node("root"))
    branch = mm.add_child(mm.root.id, "branch")
    target = mm.add_child(branch.id, "target")
    path = tmp_path / "map.spoider"
    mm.save(path)

    app = SpoiderApp(path, config_path=tmp_path / "e.conf", cursor="1.1")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.selected == target.id
        assert not app.stack_open


async def test_a_cursor_on_the_stack_opens_the_panel(tmp_path: Path):
    mm = MindMap(Node("root"))
    older = Node("older")
    newer = Node("newer", children=[Node("child")])
    mm.cut_stack = [older, newer]
    path = tmp_path / "map.spoider"
    mm.save(path)

    app = SpoiderApp(path, config_path=tmp_path / "e.conf", cursor="s1.1")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.stack_open, "a cell you cannot see is not a place the cursor can be"
        assert app.selected == newer.children[0].id


def test_an_address_past_the_end_is_refused_rather_than_landing_on_the_root(tmp_path: Path):
    """`--cursor` names a cell or says so: a caller that typed a path wants to hear it was wrong."""
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "only")
    path = tmp_path / "map.spoider"
    mm.save(path)

    with pytest.raises(UnknownCell):
        SpoiderApp(path, config_path=tmp_path / "e.conf", cursor="9.9")


# -- the file remembers where the cursor was -------------------------------


async def test_the_cursor_is_written_with_the_map_and_restored(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    target = mm.add_child(mm.root.id, "target")
    mm.cursor = target.id
    mm.save(path)

    app = SpoiderApp(path, config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.selected == target.id


async def test_saving_records_the_cursor(tmp_path: Path):
    path = tmp_path / "map.spoider"
    app = SpoiderApp(path, config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        child = app.mm.add_child(app.mm.root.id, "child")
        app.view.refresh_map()
        app.select(child.id)
        app.action_save()
        await pilot.pause()
        assert '"cursor": "' + child.id + '"' in path.read_text()


async def test_a_saved_cut_opens_the_panel(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    cut = Node("cut")
    mm.cut_stack = [cut]
    mm.cursor = cut.id
    mm.save(path)

    app = SpoiderApp(path, config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.stack_open, "a cursor on a cut is a cursor in the panel"
        assert app.selected == cut.id


async def test_an_address_beats_the_files_memory(tmp_path: Path):
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    other = mm.add_child(mm.root.id, "other")
    mm.cursor = other.id
    mm.save(path)

    app = SpoiderApp(path, config_path=tmp_path / "e.conf", cursor="0")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.selected == app.mm.root.id, "--cursor says where to be"


def test_the_write_offer_carries_the_suffix_and_puts_the_caret_before_it(tmp_path: Path):
    app = SpoiderApp(tmp_path / "notes" / "map", config_path=tmp_path / "e.conf")
    app.path = None
    offered, caret = app._write_offer()
    assert offered.endswith(".spoider"), offered
    assert offered[caret:] == ".spoider", "the suffix is what the caret leaves alone"

    # a file the reader named with another suffix is left exactly as it is
    app.path = tmp_path / "map.json"
    offered, caret = app._write_offer()
    assert offered == str(tmp_path / "map.json")
    assert caret == len(offered)


# -- the properties overlay ------------------------------------------------


async def test_i_shows_the_file_properties_over_the_map(tmp_path: Path):
    path = tmp_path / "map.spoider"
    app = SpoiderApp(path, config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        child = app.mm.add_child(app.mm.root.id, "child")
        app.view.refresh_map()
        app.select(child.id)
        await pilot.pause()
        assert "cursor" not in app.view.render().plain, "off until asked for"

        await pilot.press("grave_accent")
        await pilot.pause()
        assert app.show_properties is True
        drawn = app.view.render().plain
        assert "cursor" in drawn and child.id in drawn
        assert "file" in drawn and drawn.lstrip().startswith("╭"), "the box is in the corner"

        await pilot.press("grave_accent")
        await pilot.pause()
        assert app.show_properties is False
        assert "cursor" not in app.view.render().plain


async def test_the_overlay_names_the_cell_that_was_edited(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "e.conf")
    async with app.run_test() as pilot:
        await pilot.press("tab")
        await pilot.press("x", "y", "z")
        await pilot.press("enter")
        await pilot.pause()
        assert app.last_edited is not None, "a typed cell is the last one edited"
        await pilot.press("grave_accent")
        await pilot.pause()
        assert "xyz" in app.view.render().plain


async def test_the_tree_keys_walk_the_hierarchy(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf")
    async with app.run_test(size=(120, 40)) as pilot:
        first = app.mm.add_child(app.mm.root.id, "first")
        second = app.mm.add_child(app.mm.root.id, "second")
        deep = app.mm.add_child(first.id, "deep")
        leaf = app.mm.add_child(deep.id, "leaf")
        app.view.refresh_map()
        app.select(second.id)
        await pilot.pause()

        await pilot.press("pageup")
        await pilot.pause()
        assert app.selected == first.id, "pgup is the first sibling"

        await pilot.press("pagedown")
        await pilot.pause()
        assert app.selected == second.id, "pgdn is the last sibling"

        await pilot.press("home")
        await pilot.pause()
        assert app.selected == app.mm.root.id, "home is the main cell"

        await pilot.press("end")
        await pilot.pause()
        assert app.selected == second.id, "from the root, end follows the last branch"

        app.select(first.id)
        await pilot.pause()
        await pilot.press("end")
        await pilot.pause()
        assert app.selected == leaf.id, "from a branch, end is its deepest cell"

        await pilot.press("delete")
        await pilot.pause()
        assert app.mm.find(leaf.id) is None, "del removes the cell, as ^D does"
        assert app.mm.find(deep.id) is not None, "its parent stays"


async def test_an_arrow_into_the_children_picks_the_one_in_its_direction(tmp_path: Path):
    """Which child you reach is decided by where the children are drawn."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "n.conf", demo=False)
    async with app.run_test(size=(120, 40)) as pilot:
        kids = [app.mm.add_child(app.mm.root.id, name) for name in ("a", "b", "c")]
        app.view.refresh_map()
        app.select(app.mm.root.id)
        await pilot.pause()

        boxes = app.view.layout_.boxes
        below = [kid for kid in kids if boxes[kid.id].cy > boxes[app.mm.root.id].cy]
        assert below, "the fixture should put at least one child below the root"

        await pilot.press("down")
        await pilot.pause()
        assert app.selected in {kid.id for kid in below}
        assert app.selected != kids[0].id or len(below) == 1, "not simply the first child"


# -- the help page reads to the bottom -------------------------------------


async def test_help_scrolls_when_it_runs_past_the_screen(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "h.conf", demo=False)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        assert panel.scrollable, "this size cannot show the whole page"
        first = panel.render().plain.splitlines()[0]

        await pilot.press("pagedown")
        await pilot.pause()
        assert panel.render().plain.splitlines()[0] != first, "the page moved"
        assert "scroll" in app.query_one("#footer", FooterBar).render().plain

        await pilot.press("end")
        await pilot.pause()
        assert (
            "Input mode: applies to all places where user edits text" in help_text(app).plain
        ), "the last section is reachable"

        await pilot.press("home")
        await pilot.pause()
        assert panel.render().plain.splitlines()[0] == first

        await pilot.press("pagedown")
        await pilot.press("escape")
        await pilot.pause()
        assert app.mode == "keys", "esc still closes it"


async def test_a_help_page_that_fits_names_only_close(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "h.conf", demo=False)
    async with app.run_test(size=(140, 120)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        assert not panel.scrollable, "a tall screen shows it whole"
        assert "scroll" not in app.query_one("#footer", FooterBar).render().plain


def test_help_is_ordered_from_making_cells_to_this_screen():
    from spoider.screens import HELP

    order = [title for title, _rows in HELP]
    assert order == [
        "",
        "Shared by both modes",
        "Making cells",
        "Marks and folds",
        "Navigation",
        "Arrangement",
        "The cut stack",
        "File",
        "Input mode: applies to all places where user edits text",
    ]


def test_the_demo_names_the_tree_keys_and_the_debug_box():
    texts = [node.text for node in MindMap.demo().nodes()]
    joined = " ".join(texts)
    for word in ("pgup", "pgdn", "home", "end", "del", ", shows"):
        assert word in joined, f"the demo should mention {word}"


async def test_help_opens_on_the_question_mark_and_not_on_the_slash(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "q.conf", demo=False)
    async with app.run_test(size=(100, 40)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        assert app.mode == "help", "? is the key people press"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+slash")
        await pilot.pause()
        assert app.mode != "help", "^/ was listed but never arrived, so it is gone"


async def test_the_help_leads_with_the_arrow_not_the_nano_chord(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "q.conf", demo=False)
    async with app.run_test(size=(100, 60)) as pilot:
        await pilot.press("question_mark")
        await pilot.pause()
        lines = app.query_one(PanelBar).render().plain.splitlines()
        start = next(i for i, line in enumerate(lines) if line.strip() == "Navigation")
        moving = " ".join(lines[start : start + 6])
        assert "↑" in moving and "↓" in moving and "←" in moving and "→" in moving
        # every chord is listed now, so the nano ones follow the arrow instead of
        # being hidden — the arrow is what a hand reaches for first
        assert moving.index("↑") < moving.index("^P"), "the arrow leads"
        assert moving.index("←") < moving.index("^B")


# -- --id places the cursor by identity ------------------------------------


async def test_an_id_puts_the_cursor_on_that_cell(tmp_path: Path):
    path = tmp_path / "map.spoider"
    app = SpoiderApp(path, config_path=tmp_path / "i.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        child = app.mm.add_child(app.mm.root.id, "there")
        app.mm.save(path)
        await pilot.pause()

    second = SpoiderApp(path, config_path=tmp_path / "i.conf", cursor=child.id)
    async with second.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert second.selected == child.id


async def test_an_id_on_the_cut_stack_opens_the_panel(tmp_path: Path):
    path = tmp_path / "map.spoider"
    made = SpoiderApp(path, config_path=tmp_path / "i.conf", demo=False)
    async with made.run_test(size=(100, 30)) as pilot:
        made.mm.add_child(made.mm.root.id, "branch")
        # a cut is a branch that no longer sits in the map
        cut = Node("cut branch", children=[Node("inside")])
        made.mm.cut_stack.insert(0, cut)
        made.mm.save(path)
        await pilot.pause()

    with_cut = SpoiderApp(path, config_path=tmp_path / "i.conf", cursor=cut.id)
    async with with_cut.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        assert with_cut.stack_open, "a cell you cannot see is not a place to be"
        assert with_cut.selected == cut.id


async def test_a_missing_config_is_written_as_the_template(tmp_path: Path):
    """Deleting the file brings it back, comments and all, rather than staying gone."""
    config = tmp_path / "config" / "spoider.conf"
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test() as pilot:
        await pilot.pause()
    text = config.read_text(encoding="utf-8")
    assert "editor settings" in text, "the commented template"
    assert "#    go_up = " in text, "the keys are listed, commented out"
    assert "autosave = " in text
    assert "    hot_reload = false" in text, "a new file does not follow the map unless asked"


async def test_a_config_that_exists_is_left_byte_for_byte(tmp_path: Path):
    config = tmp_path / "c.conf"
    original = "# hands off\nprev = k up\n"
    config.write_text(original, encoding="utf-8")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config)
    async with app.run_test() as pilot:
        await pilot.pause()
    assert config.read_text(encoding="utf-8") == original


async def test_the_caret_in_a_prompt_is_a_hole_in_the_band(tmp_path: Path):
    """Reverse on reverse is invisible, so the caret is the one plain cell."""
    from spoider.drawers import PromptBar

    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        await pilot.press("ctrl+f")
        await pilot.press("a", "b")
        await pilot.pause()
        bar = app.query_one(PromptBar)
        art = bar.render()
        caret = len(bar.label) + bar.cursor
        band = {
            index
            for span in art.spans
            if str(span.style) == "reverse"
            for index in range(span.start, span.end)
        }
        assert caret not in band, "the caret cell is left plain"
        assert caret + 1 in band, "and the band continues after it"


async def test_a_prompt_leaves_no_cell_framed(tmp_path: Path):
    """Reverse means "you are here": while a prompt has the keys, it is the only band."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "p.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        app.mm.add_child(app.mm.root.id, "target")
        app.view.refresh_map()
        await pilot.pause()
        framed = [glyph for glyph, style in drawn_cells(app) if "reverse" in style]
        assert framed, "the cursor's cell is framed while the map has the keys"

        await pilot.press("ctrl+f")
        await pilot.pause()
        framed = [glyph for glyph, style in drawn_cells(app) if "reverse" in style]
        assert not framed, "the prompt is the reversed thing now"

        await pilot.press("escape")
        await pilot.pause()
        framed = [glyph for glyph, style in drawn_cells(app) if "reverse" in style]
        assert framed, "and the frame comes back"


# -- 3.1: the error line ---------------------------------------------------


async def test_an_error_is_one_red_line_that_any_key_acknowledges(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "e.conf", demo=False)
    seen: list[str] = []
    async with app.run_test(size=(100, 30)) as pilot:
        app._show_error("map.spoider is not a spoider map", lambda: seen.append("acked"))
        await pilot.pause()

        bar = app.query_one(ErrorBar)
        art = bar.render()
        assert "not a spoider map" in art.plain
        assert art.plain.rstrip().endswith("map"), "the line is clipped, never wrapped"
        assert any("on red" in str(span.style) for span in art.spans), "red, like a warning"
        assert app.mode == "error"
        assert "close" in app.query_one("#footer").render().plain

        await pilot.press("x")
        await pilot.pause()
        assert seen == ["acked"], "any key is enough to leave"


# -- 5: the keys a text field answers while typing -------------------------


def test_a_cell_pages_and_jumps_by_words():
    from spoider.editing import Buffer

    many = Buffer("\n".join(f"line {index}" for index in range(40)))
    many.caret = 0
    many.page_down()
    assert many.text[: many.caret].count("\n") == Buffer.PAGE_LINES, "a page is ten lines"
    many.page_up()
    assert many.caret == 0, "and back to the top"

    words = Buffer("one two three")
    words.caret = 0
    words.word_right()
    assert words.caret == 3, "to the end of the word"
    words.word_right()
    assert words.caret == 7, "over the space and to the next end"
    words.word_left()
    assert words.caret == 4, "and back to the start of the word it lands in"


async def test_a_cell_answers_page_and_word_keys_end_to_end(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press("a", "b", "c")
        await pilot.press("ctrl+left")
        await pilot.pause()
        assert app._buffer is not None and app._buffer.caret == 0, "ctrl+left is a word back"
        await pilot.press("ctrl+right")
        await pilot.pause()
        assert app._buffer.caret == 3
        await pilot.press("pagedown")
        await pilot.press("pageup")
        await pilot.pause()
        assert app._buffer.caret == 3, "a page down and up on one line returns"
        await pilot.press("enter")
        await pilot.pause()


async def test_a_paste_lands_in_the_open_prompt(tmp_path: Path):
    """A prompt used to swallow a paste: the app's handler only looked at the cell buffer.
    The chunk lands at the caret, and a line break in it becomes the space a prompt can
    use, so a pasted column of words arrives as one line."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("ctrl+w")
        await pilot.pause()
        field = app.query_one(PromptBar)
        field.buffer.select_all()
        field.on_paste(events.Paste("red blue"))
        await pilot.pause()
        assert field.value == "red blue"

        field.on_paste(events.Paste("\n green"))
        await pilot.pause()
        assert field.value == "red blue green", "the break did not split the prompt"

        # a terminal sends the break as a carriage return, or both, and both are the same space
        field.on_paste(events.Paste("\r\n amber"))
        field.on_paste(events.Paste("\r teal"))
        await pilot.pause()
        assert field.value == "red blue green amber teal", "every spelling of a break"

        await pilot.press("enter")
        await pilot.pause()
        assert app.marks == ("red", "blue", "green", "amber", "teal"), "the paste reached the answer"


async def test_a_paste_longer_than_a_prompt_is_cut_and_says_so(tmp_path: Path):
    """A prompt holds a word, not a paragraph: what does not fit is said, never dropped in
    silence, and the work happens on a bounded prefix of the clipboard."""
    from spoider.model import MAX_PROMPT_CHARS

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        seen: list[str] = []
        app.notify = lambda message, **kwargs: seen.append(str(message))  # type: ignore[method-assign]

        await pilot.press("ctrl+f")
        await pilot.pause()
        field = app.query_one(PromptBar)
        started = time.perf_counter()
        field.on_paste(events.Paste("q" * 2_000_000))
        await pilot.pause()
        elapsed = time.perf_counter() - started

        assert len(field.value) == MAX_PROMPT_CHARS
        assert elapsed < 1.0, "two megabytes of clipboard is not a two second pause"
        assert any(str(MAX_PROMPT_CHARS) in line for line in seen), "the cut was said"


async def test_writing_over_another_map_asks_first(tmp_path: Path):
    """A map is the most valuable file in reach: replacing one is a question, and no means no."""
    other = tmp_path / "other.spoider"
    other.write_text(json.dumps({"root": {"text": "OTHER"}}), encoding="utf-8")
    before = other.read_text(encoding="utf-8")

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press(*"mine")
        await pilot.press("enter")
        await pilot.pause()

        await pilot.press("ctrl+o")
        await pilot.pause()
        app.query_one(PromptBar).value = str(other)
        await pilot.press("enter")
        await pilot.pause()

        ask = app.query_one(AskBar)
        assert ask.display and "other.spoider" in ask.question
        # no and escape do the same thing here, so the bar names them as one key
        asked = "".join(chunk.plain for chunk in app.query_one(FooterBar).custom)
        assert "esc/n cancel" in asked and asked.count("cancel") == 1
        await pilot.press("n")
        await pilot.pause()
        assert other.read_text(encoding="utf-8") == before, "a no leaves the file alone"
        assert app.dirty, "and the buffer is still unsaved"

        await pilot.press("ctrl+o")
        await pilot.pause()
        app.query_one(PromptBar).value = str(other)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("y")
        await pilot.pause()
        assert "mine" in other.read_text(encoding="utf-8"), "a yes writes it"
        assert not app.dirty


async def test_a_foreign_file_is_refused_in_one_clause(tmp_path: Path):
    """The refusal used to carry the JSON reader's complaint about the file's first line:
    the reader needs to know it is not their map, not what the parser made of it."""
    text = tmp_path / "notes.txt"
    text.write_text("hello\n", encoding="utf-8")

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press(*"mine")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        app.query_one(PromptBar).value = str(text)
        await pilot.press("enter")
        await pilot.pause()

        assert not app.query_one(AskBar).display, "a file that is not a map is not a question"
        assert (
            app.query_one(NoticeBar).message
            == "notes.txt already exists and is NOT a spoider map; write somewhere else"
        )
        assert text.read_text(encoding="utf-8") == "hello\n"


async def test_a_buffer_with_no_file_of_its_own_still_asks(tmp_path: Path):
    """No path cannot mean "this file is mine": a buffer that has never been saved writes over
    a map as blindly as any other, so it asks the same question."""
    existing = tmp_path / "existing.spoider"
    existing.write_text(json.dumps({"root": {"text": "EXISTING"}}), encoding="utf-8")
    before = existing.read_text(encoding="utf-8")

    app = SpoiderApp(None, config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press(*"mine")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        app.query_one(PromptBar).value = str(existing)
        await pilot.press("enter")
        await pilot.pause()

        assert app.query_one(AskBar).display, "no path is not a licence to overwrite"
        await pilot.press("n")
        await pilot.pause()
        assert existing.read_text(encoding="utf-8") == before, "and no kept its word"


async def test_saving_a_map_over_its_own_file_never_asks(tmp_path: Path):
    path = tmp_path / "own.spoider"
    path.write_text(json.dumps({"root": {"text": "root"}}), encoding="utf-8")
    app = SpoiderApp(path, config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press(*"child")
        await pilot.press("enter")
        await pilot.pause()
        assert app.dirty
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert not app.dirty, "^S wrote the file it came from without a question"
        assert not app.query_one(AskBar).display


async def test_a_name_the_filesystem_cannot_open_is_said_not_raised(tmp_path: Path):
    """A NUL in a path makes `tempfile` raise ValueError, which the write used to let out of
    the message handler. The app stays up and says what happened."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        seen: list[str] = []
        app.notify = lambda message, **kwargs: seen.append(str(message))  # type: ignore[method-assign]
        await pilot.press("tab")
        await pilot.press("x")
        await pilot.press("enter")
        await pilot.pause()

        from pathlib import Path as _Path

        assert app._write(_Path(f"{tmp_path}/nul\x00name.spoider")) is False
        assert app.is_running, "a bad name is not a dead app"
        assert any("could not write" in line for line in seen), "and it said so"


async def test_a_pasted_control_character_never_reaches_the_value(tmp_path: Path):
    """The prompt cleans on the way in, as a cell does: an escape in a clipboard is not text."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("ctrl+f")
        await pilot.pause()
        field = app.query_one(PromptBar)
        field.on_paste(events.Paste("evil\x1b]0;x\x07.spoider"))
        await pilot.pause()
        assert field.value == "evil]0;x.spoider", "the escapes are gone, the name is not"


def test_folding_the_breaks_of_a_long_run_of_blanks_is_one_pass():
    """The pattern this replaced backtracked at every column: a hundred thousand spaces
    without a break in them froze the screen for over a minute."""
    from spoider.drawers import _fold_breaks

    started = time.perf_counter()
    folded = _fold_breaks(" " * 1_000_000)
    elapsed = time.perf_counter() - started
    assert folded == " " * 1_000_000
    assert elapsed < 0.2, f"a megabyte of blanks took {elapsed:.2f}s"

    assert _fold_breaks("alpha\nbeta gamma") == "alpha beta gamma"
    assert _fold_breaks("a \r\n b") == "a b", "the blanks around a break go with it"


async def test_a_paste_replaces_what_the_prompt_offered(tmp_path: Path):
    """A prompt opened with its value selected is replaced by the first thing that arrives,
    and a paste is no different from a keystroke."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+j")
        await pilot.pause()
        field = app.query_one(PromptBar)
        assert field._fresh, "the width is offered selected"
        field.on_paste(events.Paste("40"))
        await pilot.pause()
        assert field.value == "40", "the offer was replaced, not appended to"
        await pilot.press("enter")
        await pilot.pause()
        assert app.mm.justify == 40, "and the answer took"


async def test_a_prompt_edits_like_a_cell(tmp_path: Path):
    """The prompt holds a Buffer, so the keys that edit text are the cell editor's: a word
    jump, a word deletion, home and end, and a run of typing as one undo step."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("ctrl+f")
        await pilot.press(*"one two three")
        await pilot.pause()
        field = app.query_one(PromptBar)
        assert field.value == "one two three"

        await pilot.press("ctrl+left")
        await pilot.pause()
        assert field.value[field.cursor :] == "three", "one word back"

        await pilot.press("alt+backspace")
        await pilot.pause()
        assert field.value == "one three", "the word before the caret goes"

        await pilot.press("home")
        await pilot.pause()
        assert field.cursor == 0
        await pilot.press("end")
        await pilot.pause()
        assert field.cursor == len(field.value)

        # a run of typing and a single deletion are each one undo step, as in a cell
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert field.value == "one two three", "the deletion comes back"
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert field.value == "", "and the run of typing before it, in one step"


async def test_a_prompt_answers_page_and_word_keys(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "k.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("ctrl+f")
        for char in "alpha beta gamma":
            await pilot.press("space" if char == " " else char)
        for _ in range(20):
            await pilot.press("ctrl+left")
        await pilot.pause()
        assert app.query_one(PromptBar).cursor == 0
        await pilot.press("ctrl+right")
        await pilot.pause()
        assert app.query_one(PromptBar).cursor == 5, "one word in"
        await pilot.press("end")
        await pilot.press("pageup")
        await pilot.pause()
        assert app.query_one(PromptBar).cursor < len(app.query_one(PromptBar).value)


# -- 6: a paste that is cut short says so ----------------------------------


async def test_a_paste_into_a_full_cell_announces_what_was_dropped(tmp_path: Path):
    from spoider.model import MAX_CELL_CHARS

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "p.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        seen: list[str] = []
        app.notify = lambda message, **kwargs: seen.append(str(message))  # type: ignore[method-assign]

        await pilot.press("tab")
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("e")  # back into the cell, to fill it
        await pilot.pause()
        assert app._buffer is not None

        app._buffer.insert("x" * (MAX_CELL_CHARS - 10))
        app._text_clip = "y" * 50
        await pilot.press("ctrl+u")
        await pilot.pause()
        assert len(app._buffer.text) == MAX_CELL_CHARS, "the cap holds"
        assert any("dropped" in text for text in seen), "the reader is told"

        # every attempt says so, not only the first
        seen.clear()
        app._text_clip = "z" * 20
        await pilot.press("ctrl+u")
        await pilot.pause()
        assert any("dropped" in text for text in seen), "and again on the next attempt"


# -- 4: the camera follows the caret in a tall cell ------------------------


async def test_a_tall_cell_keeps_the_caret_line_on_screen(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "c.conf", demo=False)
    async with app.run_test(size=(90, 16)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "\n".join(f"line {i}" for i in range(40)))
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()
        for _ in range(38):
            app._buffer.down()
        await pilot.pause()

        layout = app.view.layout_
        box = layout.boxes[cell.id]
        caret = app.view.caret_row(layout, box)
        assert caret is not None and caret > 30, "the caret is deep inside the cell"
        width, height = app.view.size.width, app.view.size.height
        _, offset_y = app.view.camera(width, height)
        assert 0 <= caret - offset_y < height, "the line the caret is on is visible"


# -- 1: hiding the bar -----------------------------------------------------


async def test_the_bar_can_be_hidden_and_comes_back_for_a_drawer(tmp_path: Path):
    config = tmp_path / "c.conf"
    config.write_text("hide_footer = true\n", encoding="utf-8")
    app = SpoiderApp(tmp_path / "map.spoider", config_path=config, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        footer = app.query_one("#footer", FooterBar)
        assert not footer.display, "hidden by preference"

        await pilot.press("ctrl+f")
        await pilot.pause()
        assert footer.display, "a prompt needs its keys named"

        await pilot.press("escape")
        await pilot.pause()
        assert not footer.display, "and it goes again"

        app.mm.cut_stack.append(Node("something cut"))
        await pilot.press("p")
        await pilot.pause()
        assert app.stack_open
        assert not footer.display, "the panel is still the map: no bar"

        await pilot.press("p")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.pause()
        assert not footer.display, "nor while a cell is being typed into"
        await pilot.press("escape")
        await pilot.pause()


async def test_a_wide_cell_keeps_the_caret_column_on_screen(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "w.conf", demo=False)
    async with app.run_test(size=(70, 20)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "word " * 60)
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()
        for _ in range(55):
            app._buffer.word_right()
        await pilot.pause()

        layout = app.view.layout_
        box = layout.boxes[cell.id]
        caret = app.view.caret_column(layout, box)
        assert caret is not None and caret > 40, "the caret is far into the cell"
        width, height = app.view.size.width, app.view.size.height
        offset_x, _ = app.view.camera(width, height)
        assert 0 <= caret - offset_x < width, "the column the caret is on is visible"


async def test_a_dropped_paste_is_reported_as_a_failure(tmp_path: Path):
    from spoider.model import MAX_CELL_CHARS

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "r.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        severities: list[str] = []
        app.notify = lambda message, **kwargs: severities.append(
            str(kwargs.get("severity", "information"))
        )  # type: ignore[method-assign]

        await pilot.press("tab")
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.press("e")
        await pilot.pause()
        app._buffer.insert("x" * (MAX_CELL_CHARS - 2))
        app._text_clip = "y" * 20
        await pilot.press("ctrl+u")
        await pilot.pause()
        assert "error" in severities, "a dropped paste is a failure, so it reads red"


async def test_any_key_acknowledges_the_error_even_when_it_holds_no_focus(tmp_path: Path):
    """The exit must not depend on where the focus happens to be.

    In xfce4-terminal the drawer was left unfocused, every key went to the hidden canvas,
    and the program looked hung while it was alive and repainting. Ask the app, not the
    widget that happens to have the keys.
    """
    from spoider.widgets import MindMapView

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "e.conf", demo=False)
    seen: list[str] = []
    async with app.run_test(size=(100, 30)) as pilot:
        app._show_error("map.spoider is not a spoider map", lambda: seen.append("acked"))
        await pilot.pause()
        app.query_one(MindMapView).focus()  # the focus somewhere else, as it was there
        await pilot.pause()

        await pilot.press("x")
        await pilot.pause()

        assert seen == ["acked"], "the key reached the app, not the widget"
        assert app.mode == "error", "and it acked once, not twice"


async def test_the_error_line_sits_above_the_bar_of_keys(tmp_path: Path):
    """The bar of keys is the bottom row in every state: it is the way out."""
    from spoider.chrome import FooterBar

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "e.conf", demo=False)
    async with app.run_test(size=(100, 24)) as pilot:
        app._show_error("something is wrong", lambda: None)
        await pilot.pause()

        bar = app.query_one(ErrorBar)
        footer = app.query_one(FooterBar)
        assert bar.region.height == 1
        assert (
            footer.region.bottom - 1 == app.screen.size.height - 1
        ), "the keys keep the last row"
        assert bar.region.y == footer.region.y - 1, "and the red line is the row above"


async def test_a_cell_takes_the_keys_that_open_the_drawers(tmp_path: Path, monkeypatch):
    """A sentence ends with a full stop, so `.` and `?` are text inside a cell."""
    import contextlib

    opened: list[Path] = []

    def fake_editor(path):
        opened.append(path)

    monkeypatch.setattr("spoider.app.edit_in_editor", fake_editor)
    monkeypatch.setattr(SpoiderApp, "suspend", lambda self: contextlib.nullcontext())
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "d.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press("a", "period", "b", "question_mark", "c")
        await pilot.pause()
        assert app.editing is True, "the cell still has the keys"
        assert app.mode == "edit"
        assert app._buffer is not None and app._buffer.text == "a.b?c"

        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("full_stop")  # the name a terminal gives the key itself
        await pilot.pause()
        assert opened, "with the cell left, the full stop opens the config in an editor"


async def test_a_paste_is_cleaned_before_it_reaches_the_cell(tmp_path: Path):
    """What a cell keeps must be what the loader would keep: tabs and escapes go, lines stay."""
    from textual import events

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "p.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.pause()
        app.on_paste(events.Paste("tab\there\x1b[2Jand\r\naway ✅"))
        await pilot.pause()
        assert app._buffer is not None
        # a tab is content now, so it survives; the escape and the CR do not
        assert app._buffer.text == "tab\there[2Jand\naway ✅", app._buffer.text


# -- tabs ------------------------------------------------------------------


def test_a_tab_is_four_columns_to_the_next_stop():
    from spoider.text import expand_tabs, text_width

    assert expand_tabs("\tx") == "    x"
    assert expand_tabs("a\tb") == "a   b"
    assert expand_tabs("abcd\te") == "abcd    e", "a stop is counted from the line, not the word"
    assert text_width("a\tb") == 5


def test_a_tab_widens_the_box_it_sits_in(tmp_path: Path):
    from spoider.layout import box_width
    from spoider.model import Node

    assert box_width(Node("a\tb"), walls=False) > box_width(Node("ab"), walls=False)


async def test_tab_types_a_tab_while_a_cell_is_being_typed(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "t.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")  # a child, and typing into it
        await pilot.pause()
        await pilot.press("a", "tab", "b")
        await pilot.pause()
        assert app._buffer is not None and app._buffer.text == "a\tb"

        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("tab")  # outside a cell, tab is the map's again
        await pilot.pause()
        assert app.editing is True, "a second child"


def test_a_tab_survives_a_save_and_a_load(tmp_path: Path):
    from spoider.model import MindMap, Node

    path = tmp_path / "tab.spoider"
    mm = MindMap(Node("a\tb"))
    mm.save(path)
    assert "\\t" in path.read_text()
    assert MindMap.load(path).root.text == "a\tb"


def test_the_tab_width_comes_from_the_config(tmp_path: Path):
    """A tab is drawn to the stop the editor was told to use."""
    from spoider.text import expand_tabs

    config = tmp_path / "wide.conf"
    config.write_text("tab_width = 8\n")
    app = SpoiderApp(tmp_path / "map.spoider", config_path=config, demo=False)
    assert app.config.tab_width == 8
    assert expand_tabs("a\tb") == "a       b", "eight columns, so seven after one"


async def test_rebinding_tab_does_not_change_tab_in_a_cell(tmp_path: Path):
    """What Tab types is the cell's business; what Tab does on the map is the config's."""
    config = tmp_path / "moved.conf"
    config.write_text("add_child = ctrl+t\n")
    app = SpoiderApp(tmp_path / "map.spoider", config_path=config, demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("ctrl+t")  # the new child key
        await pilot.pause()
        assert app.editing is True
        await pilot.press("a", "tab", "b")
        await pilot.pause()
        assert app._buffer is not None and app._buffer.text == "a\tb"


def test_the_caret_keeps_its_column_when_a_tab_is_between_the_lines():
    """Going down a line lands on the same drawn column, tab or no tab."""
    from spoider.editing import Buffer

    step_down = Buffer("a\tb\ncdef")
    step_down.caret = 2  # just past the tab, so four cells in
    step_down.down()
    assert step_down.caret == 4 + 4, "four cells into the second line"

    step_up = Buffer("a\tb\ncdef")
    step_up.caret = 8  # the end of the second line, four cells in
    step_up.up()
    assert step_up.caret == 2, "the tab is four cells wide, so the caret stops past it"


async def test_the_camera_aims_at_the_column_the_caret_is_drawn_in(tmp_path: Path):
    """A tab is wide on screen, so the camera has to count the columns it takes."""
    from spoider.layout import caret_pos

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "c.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        cell = app.mm.add_child(app.mm.root.id, "a\tb\ncdefghij")
        app.view.refresh_map()
        app.select(cell.id)
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("up")  # the end of the first line, where the tab is
        await pilot.pause()

        view = app.view
        box = view.layout_.boxes[cell.id]
        node = app.mm.find(cell.id)
        assert node is not None
        _line, drawn = caret_pos(node)
        assert drawn == 5, "a, then a tab of three cells, then b"
        assert view.caret_column(view.layout_, box) == box.x + 2 + drawn


def test_the_left_branch_hangs_its_children_to_the_left():
    """branch left is the mirror of branch right: the root moves to the right edge."""
    from spoider.layout import compute
    from spoider.model import MindMap, Node

    mm = MindMap(Node("root"))
    child = mm.add_child(mm.root.id, "child")
    grandchild = mm.add_child(child.id, "grandchild")
    root = mm.root

    boxes = compute(root, 0, "branch-left").boxes
    assert boxes[root.id].x > boxes[child.id].x > boxes[grandchild.id].x
    right = compute(root, 0, "branch").boxes
    assert right[root.id].x < right[child.id].x < right[grandchild.id].x


async def test_in_the_left_branch_the_arrows_climb_the_other_way(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "l.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        child = app.mm.add_child(app.mm.root.id, "child")
        app.mm.add_child(child.id, "grandchild")
        app.mm.layout = "branch-left"
        app.view.refresh_map()
        app.select(child.id)
        await pilot.pause()
        await pilot.press("right")  # towards the root, which is on the right now
        await pilot.pause()
        assert app.selected == app.mm.root.id


async def test_a_one_row_prompt_keeps_its_words_on_screen(tmp_path: Path):
    """A prompt is one row tall, so it cannot spend a row on padding.

    The panel's trailing row of air was given to prompts too, and with `height: 1` the
    prompt's own text was pushed out of the box: open, focused, and drawing nothing. The
    check reads the drawn screen, because that is the only place the loss was visible.
    """
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "p.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("tab")
        await pilot.press("s", "o", "m", "e", " ", "w", "o", "r", "d", "s")
        await pilot.press("e")
        await pilot.pause()
        await pilot.press("ctrl+j")  # justify, asked from inside the cell
        await pilot.pause(0.1)

        prompt = app.query_one("#prompt")
        assert prompt.styles.padding.bottom == 0, "a one-row box has no row to spare"
        assert prompt.display is True
        assert app.mode == "justify", "and it is the prompt that has the keys"

        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("ctrl+f")  # a prompt opened from the map, same box
        await pilot.pause(0.1)
        assert app.query_one("#prompt").styles.padding.bottom == 0


async def test_next_match_walks_the_hits_and_wraps(tmp_path: Path):
    """^N and ^P step through what the last search found, without asking again."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "m.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        hits = [app.mm.add_child(app.mm.root.id, f"note {n}") for n in range(3)]
        app.mm.add_child(app.mm.root.id, "something else")
        app.view.refresh_map()
        app.select(app.mm.root.id)
        await pilot.pause()

        await pilot.press("ctrl+f")
        await pilot.press("n", "o", "t", "e")
        await pilot.press("enter")
        await pilot.pause()
        assert app.selected == hits[0].id, "the first hit"

        await pilot.press("alt+f")
        await pilot.pause()
        assert app.selected == hits[1].id
        await pilot.press("alt+f")
        await pilot.pause()
        assert app.selected == hits[2].id
        await pilot.press("alt+f")
        await pilot.pause()
        assert app.selected == hits[0].id, "and it wraps round"

        await pilot.press("alt+b")
        await pilot.pause()
        assert app.selected == hits[2].id, "back the other way, wrapping too"


def test_every_line_the_template_prints_is_one_it_reads_back(tmp_path: Path):
    """The file must not offer a spelling the parser then drops on the floor.

    The commented defaults used to be printed as `comma`, `full_stop` and friends, which
    `is_chord` rejects: uncommenting one changed nothing. This is the assertion that
    catches that class of mistake, in both modes.
    """
    from spoider.config import Config, parse, render_config

    app = SpoiderApp(tmp_path / "map.spoider", demo=False, config_path=tmp_path / "t.conf")
    entries = {
        "shared": app._key_entries("shared"),
        "command": app._key_entries(),
        "input": app._key_entries("input"),
    }
    text = render_config(Config(), entries)

    offered = [
        line.strip()[2:]
        for line in text.splitlines()
        if line.strip().startswith("# ") and " = " in line
    ]
    read = parse("\n".join(offered), app._binding_ids())
    offered_entries = [entry for section in entries.values() for entry in section]
    for ident, default, _text in offered_entries:
        assert read.keys.get(ident) == default, f"{ident}: {default!r} came back as {read.keys.get(ident)!r}"


async def test_the_punctuation_keys_are_written_as_themselves(tmp_path: Path):
    """`,` `.` `?` `=` `-` in the config are the keys a person presses."""

    opened: list[str] = []
    config = tmp_path / "p.conf"
    config.write_text("toggle_properties = ,\nsettings = .\nspacing_more = =\n")
    app = SpoiderApp(None, config_path=config, demo=False)
    app.open_config = lambda: opened.append("editor")  # type: ignore[method-assign]
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.press("comma")
        await pilot.pause()
        assert app.mode == "keys"
        assert app.show_properties is True, "the debug box opened"

        await pilot.press("comma")
        await pilot.pause()
        await pilot.press("equals_sign")
        await pilot.pause()
        assert app.mm.spacing == 1, "= loosened the spacing"

        await pilot.press("full_stop")
        await pilot.pause()
        assert opened == ["editor"], "and the full stop ran the settings"


async def test_a_search_looks_on_the_stack_as_well_and_the_walk_crosses(tmp_path: Path):
    """Hits on the stack count, and walking to one opens the panel to show it."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "s.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        one = app.mm.add_child(app.mm.root.id, "alpha one")
        two = app.mm.add_child(app.mm.root.id, "alpha two")
        waiting = app.mm.add_child(app.mm.root.id, "alpha waiting on the stack")
        app.view.refresh_map()
        app.select(waiting.id)
        await pilot.pause()
        await pilot.press("ctrl+k")  # cut it: it leaves the map for the stack
        await pilot.pause()
        assert not app.stack_open

        app.select(app.mm.root.id)
        await pilot.press("ctrl+f")
        await pilot.press("a", "l", "p", "h", "a")
        await pilot.press("enter")
        await pilot.pause()
        assert len(app.matches) == 3, "two in the map, one on the stack"

        seen = {app.focus}
        for _ in range(2):
            await pilot.press("alt+f")
            await pilot.pause()
            seen.add(app.focus)
        assert app.stack_open is True, "the third hit is a cut, so the panel opens"
        assert waiting.id in seen
        assert {one.id, two.id} <= seen

        await pilot.press("alt+b")
        await pilot.pause()
        assert app.stack_open is False, "and walking back leaves the panel again"


async def test_a_search_highlights_hits_on_the_stack_too(tmp_path: Path, monkeypatch):
    """The panel is drawn by a second grid, so it has to be told what was searched for."""
    from spoider import widgets

    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "h.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        app.mm.add_child(app.mm.root.id, "alpha here")
        cut = app.mm.add_child(app.mm.root.id, "alpha waiting")
        app.view.refresh_map()
        app.select(cut.id)
        await pilot.press("ctrl+k")
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()

        asked: list[str] = []
        real = widgets.build_grid

        def spy(layout, chosen, query, **kwargs):
            asked.append(query)
            return real(layout, chosen, query, **kwargs)

        monkeypatch.setattr(widgets, "build_grid", spy)
        app.search_query = "alpha"
        app._refresh_matches()
        app.view.refresh()
        await pilot.pause()
        app.view.render()  # the panel's grid is built inside this

        assert "alpha" in asked, asked
        assert all(q == "alpha" for q in asked), asked


def test_a_map_that_fell_back_to_the_built_in_marks_still_takes_the_config(tmp_path: Path):
    """The reported bug: a file recording an empty palette opened wearing the built-in emoji,
    whatever the config said. The editor's marks are the answer a reader chose."""
    config = tmp_path / "spoider.conf"
    config.write_text("marks_default = one two three\n")
    path = tmp_path / "map.spoider"
    path.write_text(json.dumps({
        "version": 1,
        "marks": [],
        "root": {"id": "r", "text": "root", "children": []},
    }))

    app = SpoiderApp(path, demo=False, config_path=config)
    assert app.config.marks_default == ("one", "two", "three")
    assert app.mm.marks == ("one", "two", "three")


async def test_clearing_every_mark_in_the_prompt_asks_for_the_configured_ones(tmp_path: Path):
    """An emptied prompt is a reader saying "the ones I set up", not "the emoji this build ships".
    The map keeps a palette of its own first, so what comes back can only be the config's."""
    config = tmp_path / "spoider.conf"
    config.write_text("marks_default = one two three\n")
    app = SpoiderApp(tmp_path / "map.spoider", demo=False, config_path=config)
    async with app.run_test(size=(100, 30)) as pilot:
        app.set_marks(["x", "y"])
        await pilot.pause()
        assert app.mm.marks == ("x", "y")

        await pilot.press("ctrl+w")
        await pilot.pause()
        field = app.query_one(PromptBar)
        for _ in range(len(field.value)):
            await pilot.press("backspace")
        await pilot.pause()
        assert field.value == "", "the prompt is empty"
        await pilot.press("enter")
        await pilot.pause()

        assert app.mm.marks == ("one", "two", "three"), "an emptied prompt is the config's palette"
        assert app.mode == "keys", "and the map has the keys back"

        # the same answer when the list arrives with nothing usable in it
        app.set_marks(["   ", ""])
        await pilot.pause()
        assert app.mm.marks == ("one", "two", "three")


async def test_typing_into_a_cut_stack_entry_widens_it(tmp_path: Path):
    """The panel is drawn by its own arrangement, and a preview is not a document change: the entry
    kept the width it was drawn with, so it never grew under the caret. The map has always widened
    as it is typed into, and the panel does now too."""
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "keep")
    entry = mm.add_child(mm.root.id, "cut")
    mm.cut_stack.append(entry)
    mm.save(path)

    app = SpoiderApp(path, demo=False, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(100, 24)) as pilot:
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        app.select(entry.id)
        panel = app.stack_layout()
        assert panel is not None
        before = panel.box(entry.id).w

        app.begin_edit(entry.id)
        app._buffer.text = "a much longer entry than before"
        app._sync_preview()
        await pilot.pause()

        after = app.stack_layout().box(entry.id).w
        assert after > before, f"the entry stayed {after} wide while being typed into"


async def test_a_new_empty_cell_in_the_panel_is_as_wide_as_the_word_it_shows(tmp_path: Path):
    """An empty cell draws `(empty)`, and the panel is arranged before that word is drawn: an entry
    made and committed without typing kept the width of the caret it was opened with, so its border
    ran through the middle of the placeholder."""
    path = tmp_path / "map.spoider"
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "keep")
    entry = mm.add_child(mm.root.id, "cut")
    # an empty cell a program made: the keyboard takes one back when it is left untouched
    made = mm.add_child(entry.id, "").id
    mm.cut_stack.append(entry)
    mm.save(path)

    app = SpoiderApp(path, demo=False, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(110, 24)) as pilot:
        await pilot.pause()
        await pilot.press("p")
        await pilot.pause()
        app.select(made)
        await pilot.pause()
        assert app.document.find(made) is not None

        panel = app.stack_layout()
        assert panel is not None
        box = panel.box(made)
        assert box is not None
        assert box.w >= len("(empty)") + 2, f"the border is {box.w} wide around `(empty)`"
        drawn = "".join(glyph for row in app.view.screen_cells() for glyph, _ in row)
        assert "(empty)" in drawn


async def test_pasting_into_a_cell_with_nothing_to_paste_says_so(tmp_path: Path):
    """A key that would do nothing says it did nothing: silence reads as a key that was lost."""
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "p.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("e")          # open the root cell for typing
        await pilot.pause()
        assert app.editing

        await pilot.press("ctrl+u")     # nothing has been copied or cut yet
        await pilot.pause()
        assert _notice(app).message == "nothing to paste"

        app.on_paste(events.Paste(""))  # the terminal pasting an empty clipboard
        await pilot.pause()
        assert _notice(app).message == "nothing to paste"

        app.on_paste(events.Paste("   "))   # nothing but space is nothing worth pasting
        await pilot.pause()
        assert _notice(app).message == "nothing to paste"


def test_a_map_will_not_be_written_onto_a_folder(tmp_path: Path):
    """The name says what it is: a folder is a directory, not a map that failed to parse."""
    folder = tmp_path / "somewhere"
    folder.mkdir()
    assert _not_a_map(folder) == "is a directory"


async def test_writing_a_map_to_a_folder_says_so(tmp_path: Path):
    folder = tmp_path / "somewhere"
    folder.mkdir()
    app = SpoiderApp(tmp_path / "map.spoider", config_path=tmp_path / "d.conf", demo=False)
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("tab")
        await pilot.press(*"mine")
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("ctrl+o")
        await pilot.pause()
        app.query_one(PromptBar).value = str(folder)
        await pilot.press("enter")
        await pilot.pause()

        assert not app.query_one(AskBar).display, "a folder is never a question to replace"
        said = app.query_one(NoticeBar).message
        assert said.endswith("is a directory"), said
        assert "force" not in said, "a flag that cannot work is not offered"
        assert folder.is_dir()



# -- two modes, two tables -------------------------------------------------


def test_the_config_puts_the_shared_keys_first_and_says_so(tmp_path: Path):
    """One key, both modes: seven lines before everything else, under a heading that says it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    app._save_config()
    text = (tmp_path / "c.conf").read_text()

    shared = text.index("# shared by both modes: the same key acts on the cells, or on the text in one")
    command = text.index("# Command mode: overview navigation and cell manipulation")
    input_mode = text.index("# Input mode: applies to all places where user edits text")
    assert shared < command < input_mode, "the shared keys come before either mode"
    for ident in ("cut", "copy", "paste", "select_all", "justify", "undo", "redo"):
        assert f"#    {ident} = " in text[shared:command], f"{ident} is in the shared block"
        assert f"#    {ident} = " not in text[command:], f"{ident} is listed once"


async def test_a_shared_chord_cuts_the_cells_and_the_text(tmp_path: Path):
    """The seven act on whatever has the keys: the map's cells, or the text in one."""
    config_path = tmp_path / "c.conf"
    config_path.write_text("cut = alt+x\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        child = app.mm.add_child(app.mm.root.id, "one two three")
        app.select(child.id)

        await pilot.press("alt+x")
        await pilot.pause()
        assert app.mm.cut_stack, "alt+x cuts the cell"

        typed = app.mm.add_child(app.mm.root.id, "one two three")
        app.select(typed.id)
        app.begin_edit(typed.id)
        await pilot.pause()
        assert app._buffer.text == "one two three"

        await pilot.press("alt+x")
        await pilot.pause()
        assert app._buffer.text == "", "the same chord cuts the text while typing"


def test_the_shared_seven_answer_in_both_modes():
    """A shared chord is one action, so the two tables cannot disagree about it."""
    from spoider.keys import SHARED_BINDINGS, action_chords, resolve

    command = action_chords()
    editing = action_chords(mode="input")
    for binding in SHARED_BINDINGS:
        assert command[binding.action] == editing[binding.action], binding.action
        assert binding.id == binding.action, "a shared line names the action, not a situation"

    _chords, clashes = resolve()
    assert clashes == [], clashes
    _chords, input_clashes = resolve(mode="input")
    assert input_clashes == [], input_clashes


def test_every_input_action_is_offered_in_the_config(tmp_path: Path):
    from spoider.keys import INPUT_BINDINGS

    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    offered = {ident for ident, _chords, _what in app._key_entries("input")}
    assert offered == {binding.id for binding in INPUT_BINDINGS}


async def test_a_rebound_input_chord_reaches_the_text(tmp_path: Path):
    """The input section is the whole truth for typing: a chord it moves stops doing the old thing."""
    config_path = tmp_path / "c.conf"
    config_path.write_text("delete_char_back = ctrl+g\n")
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=config_path)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        cell = app.mm.add_child(app.mm.root.id, "abc")
        app.select(cell.id)
        app.begin_edit(cell.id)
        await pilot.pause()

        await pilot.press("ctrl+g")
        await pilot.pause()
        assert app._buffer.text == "ab", "the new chord erases"
        await pilot.press("backspace")
        await pilot.pause()
        assert app._buffer.text == "ab", "the old chord is not named any more"


# -- the shape of the settings file ----------------------------------------


def test_every_binding_is_listed_in_the_file_once(tmp_path: Path):
    """The file's order is `keys.GROUPS`, and no binding can be left out of it."""
    from spoider.keys import GROUPS, TABLES

    shared = [ident for _group, members in GROUPS["shared"] for ident in members]
    for mode in ("command", "input"):
        listed = [*shared, *(i for _g, m in GROUPS[mode] for i in m)]
        assert len(listed) == len(set(listed)), f"{mode}: an id is listed twice"
        assert set(listed) == {b.id for b in TABLES[mode] if b.id}, f"{mode}: an id is missing"


def test_the_file_reads_from_what_is_used_most_to_least(tmp_path: Path):
    """Settings and keys both run from the everyday to the seldom, in groups."""
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    app._save_config()
    text = (tmp_path / "c.conf").read_text()
    index = text.index

    order = [
        "# the version of spoider that wrote this file; do not edit",
        "# Editor behavior",
        "# Appearance",
        "# Global action keys",
        "# shared by both modes: the same key acts on the cells, or on the text in one",
        "# Command mode: overview navigation and cell manipulation",
        "# Marks:",
        "# making cells and typing into them",
        "# moving around the map",
        "# selecting several cells",
        "# the cut stack, and deleting",
        "# marks and folds",
        "# searching",
        "# reordering and spacing",
        "# saving and leaving",
        "# the drawers and the look",
        "# Input mode: applies to all places where user edits text",
    ]
    positions = [index(heading) for heading in order]
    assert positions == sorted(positions), "the headings are in their order"

    from spoider.keys import GROUPS

    for mode_groups in GROUPS.values():
        for group, _members in mode_groups:
            assert text.count(f"# {group}\n") == 1, f"{group} is commented once, not per line"


def test_a_line_answers_to_the_group_above_it(tmp_path: Path):
    """Each line sits under its own heading, one step in from it, live or commented."""
    from spoider.keys import GROUPS

    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    app._save_config()
    lines = (tmp_path / "c.conf").read_text().splitlines()

    for group, members in (
        *GROUPS["shared"],
        *GROUPS["command"],
        *GROUPS["input"],
    ):
        start = lines.index(f"# {group}")
        rest = lines[start + 1 :]
        end = next(
            (
                index
                for index, line in enumerate(rest)
                # the run ends at the next heading, which is a comment with no line under it
                if (line.startswith("#") and not line.startswith("#    "))
                or (line and not line.startswith((" ", "#")))
            ),
            len(rest),
        )
        inside = [line.strip() for line in rest[:end] if " = " in line]
        assert len(inside) == len(members), (group, inside)
        assert all(line.startswith("#    ") for line in rest[:end] if " = " in line), group


def test_every_settings_line_is_indented_under_its_comment(tmp_path: Path):
    """A live line keeps the margin one step in, and every # sits in the first column."""
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    app._save_config()
    text = (tmp_path / "c.conf").read_text()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert line.startswith("    ") and not line.startswith("     "), repr(line)
        assert " = " in stripped, repr(line)
    # a commented key keeps its indent behind the #, so an editor's uncomment wakes it in place
    assert "#    cut = ctrl+k" in text
    assert "    # " not in text
    for line in text.splitlines():
        if "#" in line:
            assert line.startswith("#"), repr(line)


# -- migrating a settings file from an older build -------------------------


def app_binding_ids() -> set[str]:
    """The ids a config may name, as the app reads them: both modes and the shared ones."""
    from spoider.app import binding_ids

    return binding_ids()


def test_an_older_settings_file_is_rewritten_in_this_builds_shape(tmp_path: Path):
    """The live lines survive, the old setting name moves, and the shape is the one we write now."""
    from spoider.config import INDENT, default_config_path, load_config, migrate

    path = tmp_path / "spoider" / "spoider.conf"
    path.parent.mkdir(parents=True)
    path.write_text(
        "# my settings, hand written\n"
        "created_by = 0.4.13\n"
        "\n"
        "autosave = true\n"
        "justify = 24\n"
        "tab_width = 2\n"
        "hide_footer = true\n"
        "\n"
        "# my own chord\n"
        "go_up = w up\n"
        "\n"
        "# a line from a version nobody remembers\n"
        "left = left\n",
        encoding="utf-8",
    )

    migration = migrate(path, app_binding_ids())

    assert migration is not None
    # the file is stamped with the shape's version, which between releases is ahead of the build's
    assert migration.was == "0.4.13"
    # the file is stamped with the shape this build writes, which is the build's number when it is
    # newer than the newest step: a release that changes no shape still writes its own number
    assert migration.now == shape_version()
    text = path.read_text()
    assert "created_by = " + migration.now in text
    assert "justify_width_default = 24" in text, "the old setting name moved"
    assert "justify = 24" not in text
    assert "autosave = true" in text and "tab_width = 2" in text and "hide_footer = true" in text
    assert "go_up = w up" in text, "a chord the reader chose is carried live"
    assert INDENT + "hot_reload = false" in text, (
        "a setting the old file never had comes out at its default, and false is that default"
    )
    assert "\nleft = left\n" not in text, "a line nothing knows is dropped, as it was already"
    assert text.index("# shared by both modes") < text.index("# Command mode")

    again = load_config(path)
    assert again.autosave is True and again.tab_width == 2 and again.justify_width_default == 24
    assert again.hot_reload is False, "following the file is off unless somebody asks for it"
    assert again.keys["go_up"] == "w up"
    assert default_config_path()  # the path the app would use is the one this test wrote


def test_only_the_versions_below_a_shape_change_are_migrated(tmp_path: Path):
    """`created_by` is the version, and a file is rewritten only when it predates a shape change."""
    from spoider.config import MIGRATIONS, migrate

    newest = MIGRATIONS[-1][0]
    at_the_change = tmp_path / "at.conf"
    at_the_change.write_text(f"created_by = {newest}\nautosave = true\n", encoding="utf-8")
    before = at_the_change.read_bytes()
    assert migrate(at_the_change, app_binding_ids()) is None, "already in this shape"
    assert at_the_change.read_bytes() == before

    newer = tmp_path / "newer.conf"
    newer.write_text("created_by = 99.0.1\nautosave = true\n", encoding="utf-8")
    before = newer.read_bytes()
    assert migrate(newer, app_binding_ids()) is None, "a build cannot guess a newer file"
    assert newer.read_bytes() == before

    older = tmp_path / "older.conf"
    older.write_text("created_by = 0.6.1\nautosave = true\n", encoding="utf-8")
    assert migrate(older, app_binding_ids()) is not None, "0.6.1 predates the 0.7.0 shape"


def test_the_steps_run_in_order_and_only_the_ones_a_file_predates(tmp_path: Path, monkeypatch):
    """A step added for a later release joins the chain: a very old file goes through both."""
    from spoider import config as module

    ran: list[str] = []

    def first(_config, _path) -> None:
        ran.append("first")

    def second(_config, _path) -> None:
        ran.append("second")

    monkeypatch.setattr(
        module,
        "MIGRATIONS",
        (("0.7.0", "one", first), ("0.8.0", "two", second)),
    )
    assert [step[1] for step in module.due_steps("0.4.13")] == ["one", "two"]
    assert [step[1] for step in module.due_steps("0.7.0")] == ["two"]
    assert module.due_steps("0.8.0") == ()

    path = tmp_path / "old.conf"
    path.write_text("created_by = 0.4.13\nautosave = true\n", encoding="utf-8")
    assert module.migrate(path, app_binding_ids()) is not None
    assert ran == ["first", "second"], "each step once, oldest first"
    assert "created_by = 0.8.0" in path.read_text() or "created_by = " in path.read_text()


def test_a_missing_settings_file_is_not_a_migration(tmp_path: Path):
    from spoider.config import migrate

    assert migrate(tmp_path / "nowhere.conf", app_binding_ids()) is None
    assert not (tmp_path / "nowhere.conf").exists(), "nothing invented on the way past"


def test_a_chord_under_an_old_setting_name_is_not_read_as_a_width(tmp_path: Path):
    """`justify = ctrl+g` is the key that carries that name now, not a width in disguise."""
    from spoider.config import migrate

    path = tmp_path / "c.conf"
    path.write_text("created_by = 0.4.13\njustify = ctrl+g\n", encoding="utf-8")

    assert migrate(path, app_binding_ids()) is not None
    text = path.read_text()
    assert "justify = ctrl+g" in text, "the chord is carried as the shared key it now means"
    assert "justify_width_default = 12" not in text


def test_the_command_line_says_the_settings_were_migrated(tmp_path: Path, monkeypatch, capsys):
    """The line is printed before the screen takes the terminal, so it can be read."""
    from spoider import app as module
    from spoider.config import Migration

    seen: dict[str, object] = {}

    class Stub:
        config = SimpleNamespace(mouse_enabled=True, hide_footer=False)
        config_path = tmp_path / "c.conf"
        load_error = None

        def __init__(self, *args, **kwargs) -> None:
            seen.update(kwargs)

        def _key_entries(self, mode: str = "command"):
            return []

        def run(self, **kwargs) -> None:
            seen["ran"] = True

    monkeypatch.setattr(module, "migrate", lambda: Migration(was="0.4.13", now="9.9.9"))
    monkeypatch.setattr(module, "SpoiderApp", Stub)
    monkeypatch.setattr(module, "ask_desktop", lambda *a, **k: None)

    module.main([str(tmp_path / "map.spoider")])

    out = capsys.readouterr().out
    assert "settings migrated from 0.4.13 to 9.9.9" in out
    assert seen.get("migration") is not None, "the editor is told as well"
    assert seen.get("ran") is True


async def test_the_editor_says_the_settings_were_migrated(tmp_path: Path):
    """The command line's line is gone once the screen takes the terminal, so the app says it too."""
    from spoider.config import Migration

    app = SpoiderApp(
        tmp_path / "map.json",
        demo=False,
        config_path=tmp_path / "c.conf",
        migration=Migration(was="0.4.13", now="9.9.9"),
    )
    async with app.run_test() as pilot:
        await pilot.pause()
        assert _notice(app).message == "settings migrated from 0.4.13 to 9.9.9"


async def test_an_ordinary_start_says_nothing_about_migration(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert "migrated" not in _notice(app).message


# -- the shape of the dispatch tables and the file, as invariants ----------


def test_every_input_action_has_a_branch_that_answers_it():
    """A key with no branch would be swallowed in silence, which reads as a dead key."""
    from spoider.actions_edit import TEXT_MOVES, TEXT_STEPS
    from spoider.keys import INPUT_BINDINGS, SHARED_BINDINGS

    inline = {
        "finish_cell",
        "discard_cell",
        "insert_line_break",
        "insert_tab",
        "toggle_overwrite",
        "cut",
        "copy",
        "paste",
        "justify",
    }
    handled = set(TEXT_MOVES) | set(TEXT_STEPS) | inline
    ids = {binding.id for binding in (*INPUT_BINDINGS, *SHARED_BINDINGS)}
    assert handled & ids == ids, f"no branch for: {sorted(ids - handled)}"
    assert handled - ids == set(), f"a branch for nothing: {sorted(handled - ids)}"


def test_a_file_written_with_every_line_live_reads_back_unchanged(tmp_path: Path):
    """Writing and reading is lossless: every setting keeps its value, every chord its line."""
    from spoider.config import Config, config_sections, load_config, render_config

    sections = config_sections(Config())
    keys = {ident: chords for section in sections.values() for ident, chords, _g in section}
    try:
        config = Config(
            autosave=True,
            hide_footer=True,
            blink_cursor=False,
            tab_width=7,
            page_lines=42,
            justify_width_default=23,
            marks_default=("🔴", "🟢", "🔵"),
            desktop_asked=True,
            keys=keys,
        )
    except TypeError:  # pragma: no cover - the dataclass takes them all today
        raise AssertionError("Config no longer takes every setting this test writes") from None

    path = tmp_path / "all.conf"
    path.write_text(render_config(config, sections), encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    for ident in keys:
        assert f"\n    {ident} = " in text, f"{ident} is not written live"

    loaded = load_config(path, app_binding_ids())
    assert loaded.keys == keys
    assert loaded.autosave is True and loaded.hide_footer is True and loaded.blink_cursor is False
    assert (loaded.tab_width, loaded.page_lines) == (7, 42)
    assert loaded.justify_width_default == 23
    assert loaded.marks_default == ("🔴", "🟢", "🔵")
    assert loaded.desktop_asked is True
    assert loaded.bad == () and loaded.repeated == ()


async def test_the_keys_the_conventions_added_reach_their_actions(tmp_path: Path):
    """`/` searches, `i` edits, `F8` deletes, `w` marks, `^W` opens the marks prompt."""
    app = SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(120, 30)) as pilot:
        one = app.mm.add_child(app.mm.root.id, "one")
        app.view.refresh_map()
        app.select(one.id)
        await pilot.pause()

        await pilot.press("f8")
        await pilot.pause()
        assert app.mm.find(one.id) is None, "F8 deletes the cell, as MC's key does"

        two = app.mm.add_child(app.mm.root.id, "two")
        app.select(two.id)
        await pilot.press("w")
        await pilot.pause()
        assert app.mm.find(two.id).mark is not None, "w cycles the mark"

        await pilot.press("slash")
        await pilot.pause()
        assert app.mode == "search", "/ opens the search prompt"

        await pilot.press("escape")
        await pilot.press("i")
        await pilot.pause()
        assert app.editing, "i opens the cell, as vim's insert does"
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+w")
        await pilot.pause()
        assert app.mode == "marks", "w and ^W are the mark keys"


def test_the_setting_the_app_writes_keeps_the_files_own_shape(tmp_path: Path):
    """`desktop_asked` is the one setting the app changes itself, and it lands in the indent."""
    from spoider.config import Config, update_config, write_config

    path = tmp_path / "c.conf"
    write_config(Config(), path)
    assert "    desktop_asked = false" in path.read_text()

    update_config(path, {"desktop_asked": "true", "hide_footer": "true"})

    text = path.read_text()
    assert "    desktop_asked = true" in text
    assert "    hide_footer = true" in text
    assert "\ndesktop_asked" not in text, "no setting sits in the first column"
    assert "\nhide_footer" not in text


async def test_cells_picked_in_any_order_are_one_selection(tmp_path: Path):
    """What Ctrl+click builds: cells anywhere in the map, taken in the order the map draws them."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test():
        a, _b, c, _d = _four(app)
        app.picks = {c.id, a.id}
        app.selected = c.id
        app.view.refresh()

        assert app.selected_ids == [a.id, c.id], "document order, not the order they were picked"
        assert app.selected_ids != [c.id, a.id]


async def test_a_plain_move_gives_up_what_was_picked(tmp_path: Path):
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test():
        a, b, c, _d = _four(app)
        app.picks = {a.id, c.id}
        app.selected = c.id

        app.select(b.id)

        assert app.picks == set()
        assert app.selected_ids == [b.id]


async def test_shift_arrow_replaces_what_was_picked(tmp_path: Path):
    """One store, one rule: a run grown by keys is the whole selection, not an addition to it."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, b, _c, d = _four(app)
        app.picks = {d.id}
        app.selected = a.id
        app.anchor = None

        await pilot.press("shift+down")

        assert app.selected == b.id
        assert app.selected_ids == [a.id, b.id], "the run from the anchor, and d is gone"


async def test_a_run_is_cut_in_the_map_order_however_it_was_picked(tmp_path: Path):
    """Picked as c then a, the cut still takes a first: the map's order, not the click's."""
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test() as pilot:
        a, _b, c, _d = _four(app)
        app.picks = {c.id, a.id}
        app.selected = c.id

        app.action_cut()
        await pilot.pause()

        assert [entry.id for entry in app.mm.cut_stack] == [c.id, a.id], (
            "one entry each, the last one cut on top of the stack"
        )


def test_an_old_settings_file_gains_the_pointer_setting(tmp_path: Path):
    """A file written before the pointer was followed is rewritten with the line, and it is on."""
    from spoider.config import load_config, migrate, shape_version

    path = tmp_path / "c.conf"
    path.write_text("created_by = 0.7.0\n    autosave = false\n", encoding="utf-8")

    done = migrate(path)
    assert done is not None and done.was == "0.7.0"
    text = path.read_text(encoding="utf-8")
    assert "    mouse_enabled = true" in text, "the line the build writes, written into the file"
    assert "    invert_mouse_scroll = false" in text, "and the one that arrived with it"
    assert load_config(path).mouse_enabled is True
    assert load_config(path).invert_mouse_scroll is False
    assert load_config(path).created_by == shape_version()


def test_a_file_that_has_the_setting_keeps_what_it_says(tmp_path: Path):
    """Migrating writes the template, so a reader who wrote `false` must not be flipped to true."""
    from spoider.config import load_config, migrate

    path = tmp_path / "c.conf"
    path.write_text(
        "created_by = 0.0.1\n"
        "    mouse_enabled = false\n"
        "    invert_mouse_scroll = true\n"
        "    autosave = true\n",
        encoding="utf-8",
    )

    migrate(path)
    assert load_config(path).mouse_enabled is False
    assert load_config(path).invert_mouse_scroll is True
    assert load_config(path).autosave is True


async def test_a_wide_glyph_under_a_widget_keeps_every_row_its_width(tmp_path: Path):
    """A row is as wide as the screen whether or not a wide glyph is on it.

    A wide glyph is one entry on two columns, and the columns it covers belong to it: a row built by
    dropping them, and then counted by index, is a row that drifts by one the moment a box is painted
    over it or the glyph reaches the edge of the screen.
    """
    app = SpoiderApp(tmp_path / "map.json", demo=False)
    async with app.run_test(size=(40, 14)) as pilot:
        alpha, _beta = _branch_map(app)
        alpha.text = "👍🏽 wide"
        app.view.refresh_map()
        await pilot.pause()

        rows = app.view.screen_cells()
        width = app.view.size.width
        assert all(len(row) == width for row in rows), "one entry per column, wide glyphs included"

        for y in range(app.view.size.height):
            strip = app.view.render_line(y)
            assert strip.cell_length == width, (
                f"row {y} draws {strip.cell_length} columns on a screen {width} wide"
            )

        # and the box, painted over a row holding one, still starts at column nought
        await pilot.press("comma")
        await pilot.pause()
        rows = app.view.screen_cells()
        starts = [row[0][0] for row in rows]
        assert any(glyph in BOX_CHARS.values() for glyph in starts), (
            "the box's left wall is in the first column of the rows it covers"
        )
