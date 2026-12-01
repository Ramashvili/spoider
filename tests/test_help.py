"""The help page: a table that keeps its keys, wraps its words, and scrolls when it must."""

from __future__ import annotations

from pathlib import Path

import pytest
from rich.cells import cell_len

from spoider.app import SpoiderApp
from spoider.chrome import CAP_STYLE, key_cap
from spoider.drawers import PanelBar
from spoider.screens import (
    HELP,
    NARROWEST_DESCRIPTION,
    WIDEST_PARAGRAPH,
    Literal,
    caps_for,
    help_text,
    key_cell,
    key_column_width,
)


@pytest.fixture
def app(tmp_path: Path) -> SpoiderApp:
    return SpoiderApp(tmp_path / "map.json", demo=True, config_path=tmp_path / "c.conf")


def rows(app: SpoiderApp) -> list[tuple[list[str], str]]:
    return [
        ([actions.keys] if isinstance(actions, Literal) else caps_for(app, actions), explanation)
        for _heading, section in HELP
        for actions, explanation in section
    ]


def key_column(app: SpoiderApp, width: int) -> int:
    return key_column_width((cell_len(key_cell(caps).plain) for caps, _ in rows(app)), width)


def test_a_chord_carries_the_colour_the_bar_gives_keys(app: SpoiderApp):
    """The keys on the page are the keys on the bar: one style, in one place."""
    cell = key_cell(caps_for(app, ("save",)))
    assert cell.spans, "the cap is styled"
    assert str(cell.spans[0].style) == CAP_STYLE
    assert cell.plain.startswith("^S"), "the chord the file leads with leads here too"


def test_a_second_chord_is_offered_in_brackets_and_the_brackets_are_plain(app: SpoiderApp):
    """A second way to press a key is worth knowing, but it is not what the row is about."""
    cell = key_cell(caps_for(app, ("save",)))

    assert "(F2)" in cell.plain
    styles = {
        cell.plain[span.start : span.end]: str(span.style) for span in cell.spans
    }
    assert styles.get("(") is None, "the bracket carries no colour of its own"
    assert styles.get("F2") == CAP_STYLE, "and the chord inside it does"


def test_shift_is_spelled_sh():
    """`S-` reads as a letter and a dash; `Sh-` reads as shift."""
    assert key_cap("shift+left") == "Sh-←"
    assert key_cap("shift+enter") == "Sh-⏎"
    assert "S-" not in key_cap("shift+alt+left")


def test_the_page_says_what_the_marks_mean(app: SpoiderApp):
    page = help_text(app, 100)
    body = page.plain

    assert "'^' stands for Ctrl" in body
    assert "'M-' for meta" in body
    assert "'Sh-' for shift" in body
    assert "three-key chord" in body, "a terminal that cannot tell chords apart is worth a word"

    # the mark is coloured like a key and its quotes are not: the sentence is prose, and the marks
    # in it are the same thing the table shows
    styled = {page.plain[span.start : span.end]: str(span.style) for span in page.spans}
    for mark in ("^", "M-", "Sh-"):
        assert styled.get(mark) == CAP_STYLE
    assert "'" not in styled, "the quotes carry no colour"


def test_an_item_starts_its_own_line_and_its_words_wrap_under_it(app: SpoiderApp):
    """One item per line: the keys open it, and the wrapped words keep the same left edge."""
    width = 100
    body = help_text(app, width).plain.splitlines()
    keycol = key_column(app, width)

    starts = [
        line
        for line in body
        if line.startswith("  ") and not line.startswith(" " * (keycol + 4))
    ]
    assert len(starts) == len(rows(app)), "one line opens each item, and only one"

    for line in body:
        if not line.strip() or line.startswith("spoider") or line.startswith(" ") is False:
            continue
        assert cell_len(line) <= width or "Sh-" in line, line


def test_every_key_of_an_action_is_on_the_page_however_narrow(app: SpoiderApp):
    """The column may hold a share of the window, but a key is never dropped: it moves to a line."""
    width = 60
    body = help_text(app, width).plain
    lines = body.splitlines()

    for caps, explanation in rows(app):
        cell = key_cell(caps).plain
        assert any(cell in line for line in lines), (cell, explanation)
    assert max(cell_len(line) for line in lines) <= width


def test_a_key_list_longer_than_its_column_takes_a_line_of_its_own(app: SpoiderApp):
    width = 60
    lines = help_text(app, width).plain.splitlines()
    keycol = key_column(app, width)

    wide = next(caps for caps, _ in rows(app) if cell_len(key_cell(caps).plain) > keycol)
    cell = key_cell(wide).plain
    line = next(line for line in lines if line.strip() == cell)

    assert line.startswith("  "), "the keys sit at the margin"
    at = lines.index(line)
    assert lines[at + 1].startswith(" " * (keycol + 4)), "and the words follow under them"


def test_a_narrow_window_keeps_the_words_whole_and_scrolls_sideways(app: SpoiderApp):
    """Below the narrowest block the page keeps its width: a river of one word per line is worse."""
    width = 40
    body = help_text(app, width).plain.splitlines()
    widest = max(cell_len(line) for line in body)

    assert widest > width - 2, "the page is wider than the room it has, so it scrolls"
    assert widest >= NARROWEST_DESCRIPTION + 4, "and no block of words is folded under 25 cells"


def test_a_paragraph_stops_at_seventy_five(app: SpoiderApp):
    """A wide window is not an invitation to run a sentence across two hundred cells."""
    wide = help_text(app, 200).plain.splitlines()
    column = key_column(app, 200)

    assert max(cell_len(line) for line in wide) <= column + 4 + WIDEST_PARAGRAPH
    assert max(cell_len(line) for line in wide) < 200, "the page does not fill a wide window"
    assert any(
        cell_len(line) > column + 4 + WIDEST_PARAGRAPH - 20 for line in wide
    ), "and long explanations still use the width they are allowed"


def test_an_empty_line_stops_the_opening_paragraph(app: SpoiderApp):
    lines = help_text(app, 100).plain.splitlines()
    first = next(at for at, line in enumerate(lines) if "(F1)" in line)

    assert lines[first - 1] == "", "the table begins after a blank line, as every section does"


def test_a_narrow_window_puts_the_words_two_spaces_after_the_keys(app: SpoiderApp):
    """Below the width a column needs, the column goes and every row keeps its own two spaces."""
    narrow = help_text(app, 40).plain.splitlines()
    line = next(line for line in narrow if "(F1)" in line)
    assert "? (F1)  this help" in line, "two spaces, not a column"
    assert "(F9)  the editor's settings" in next(line for line in narrow if "(F9)" in line)


def test_the_roomy_page_lines_its_descriptions_up(app: SpoiderApp):
    lines = help_text(app, 100).plain.splitlines()
    help_row = next(line for line in lines if "(F1)" in line)
    settings_row = next(line for line in lines if "the editor's settings" in line)

    assert help_row.index("this help") == settings_row.index("the editor's settings")


def test_the_properties_row_sits_with_help_and_settings(app: SpoiderApp):
    """It is about the program, not about the arrangement of the map."""
    first = HELP[0][1]
    ids = [
        actions
        for actions, _explanation in first
        if not isinstance(actions, Literal)
    ]
    assert ("toggle_properties",) in ids


def test_cancel_says_what_it_throws_away(app: SpoiderApp):
    assert "discard the current cell edit and leave the cell" in help_text(app, 100).plain


async def test_the_page_scrolls_across_only_when_it_is_wider_than_the_window(tmp_path: Path):
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        assert panel.wide, "a narrow window makes a wide page"
        before = panel.render().plain.splitlines()[8]

        await pilot.press("right")
        await pilot.pause()
        assert panel.render().plain.splitlines()[8] != before, "and the side key moves it"

        await pilot.press("left")
        await pilot.pause()
        assert panel.render().plain.splitlines()[8] == before, "and back"


async def test_the_bar_names_the_side_keys_only_when_the_page_is_wide(tmp_path: Path):
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        assert "across" in app.query_one("#footer").render().plain


async def test_a_row_that_is_cut_says_so_in_the_margin(tmp_path: Path):
    """A chevron answers for its own row: the one long list of keys, and not a row that fits."""
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(30, 90)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        page = panel.render()
        lines = page.plain.splitlines()
        width = panel.size.width

        assert panel.wide
        assert all(len(line) == width for line in lines), "the page is drawn to the panel's width"
        short = next(line for line in lines if "keys and options" in line)
        long = next(line for line in lines if "(F9)" in line)
        assert not short.endswith(">"), "a row whose words all fit carries no chevron"
        assert long.endswith(">"), "the row that runs past the edge carries one"
        assert not any(line.startswith("<") for line in lines), "and nothing to the left yet"
        chevrons = [span for span in page.spans if page.plain[span.start : span.end] == ">"]
        assert chevrons and all(str(span.style) == "reverse" for span in chevrons)

        await pilot.press("right")
        await pilot.pause()
        scrolled = panel.render().plain.splitlines()
        assert next(line for line in scrolled if "keys and options" in line).startswith(
            "<"
        ), "scrolled off its left edge, a row says so"


async def test_the_far_right_edge_has_nothing_further_to_show(tmp_path: Path):
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(45, 22)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        for _press in range(20):
            await pilot.press("right")
        await pilot.pause()

        lines = panel.render().plain.splitlines()
        assert all(line.startswith("<") for line in lines if line.strip())
        assert not any(line.endswith(">") for line in lines), "the page has been read to its end"


async def test_a_page_that_fits_keeps_both_margins_out(tmp_path: Path):
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)

        assert not panel.wide
        assert not any(
            line.endswith(">") or line.startswith("<")
            for line in panel.render().plain.splitlines()
        )


async def test_a_resize_keeps_the_page_at_its_left_edge(tmp_path: Path):
    """A page rebuilt for a new width has a new left edge: an old offset would draw its middle."""
    app = SpoiderApp(demo=True, config_path=tmp_path / "c.conf")
    async with app.run_test(size=(30, 20)) as pilot:
        await pilot.pause()
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        panel = app.query_one(PanelBar)
        for _press in range(3):
            await pilot.press("right")
        await pilot.pause()
        assert not panel.render().plain.splitlines()[0].startswith("spoider"), "scrolled"

        await pilot.resize_terminal(120, 30)
        await pilot.pause()
        first = panel.render().plain.splitlines()[0]
        assert "spoider" in first and first.startswith("spoider"), (
            f"the title is back at the left edge: {first!r}"
        )


def test_a_section_heading_wraps_like_the_prose(app: SpoiderApp):
    """The page is never wider than it must be because one heading is a long sentence."""
    from spoider.screens import HELP

    longest = max((heading for heading, _section in HELP if heading), key=len)
    narrow = help_text(app, 40).plain.splitlines()
    held = [line for line in narrow if line.strip() and not line.startswith(" ")]
    assert all(cell_len(line) <= 38 for line in held), "no heading runs past the window"
    assert any(longest.split(":")[0] in line for line in held), "and it is still there"


def test_a_line_never_grows_past_its_width_to_avoid_one_word():
    """Rebalancing may not break the width it promised: a cell over is worse than an orphan."""
    from spoider.screens import wrapped

    text = "aaa bbb cccccccccccccccccccccc"
    longest = max(len(word) for word in text.split())
    for width in range(20, 40):
        for line in wrapped(text, width):
            assert len(line) <= max(width, longest), "only a word longer than the line may overflow"
