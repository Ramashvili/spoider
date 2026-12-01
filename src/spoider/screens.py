"""What the help drawer puts on screen.

Plain data and builders only: the drawers themselves live in spoider.drawers, so a
screen never draws its own footer and there is only ever the one bar.
"""

from __future__ import annotations

import textwrap
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.cells import cell_len
from rich.text import Text

from .chrome import CAP_STYLE, key_cap
from .keys import chords_by_id

if TYPE_CHECKING:
    from .app import SpoiderApp


#: (heading, ((actions, explanation), …))
#: A row is either binding ids, or literal keys for the editor (see `Literal`).
HelpRow = tuple["tuple[str, ...] | Literal", str]
HelpSection = tuple[str, tuple[HelpRow, ...]]

# The chords are not written here: they are read from the keymap, so a rebound
# key cannot leave the help lying. Every binding action must appear — the tests
# enforce that in both directions.
@dataclass(frozen=True)
class Literal:
    """Keys that belong to the editor rather than to a binding: they are handled
    while a cell is being typed into, so they have no id for `caps_for` to find."""

    keys: str


HELP: tuple[HelpSection, ...] = (
    (
        "",
        (
            (("help",), "this help"),
            (("settings",), "the editor's settings, opened in your editor"),
            (("toggle_properties",), "the file's properties and where the cursor stands"),
        ),
    ),
    (
        "Shared by both modes",
        (
            (("cut",), "cut the selected cells into the stack, or the selected text"),
            (("copy",), "copy the cell's text to the clipboard, or the selected text"),
            (("paste",), "paste the newest cut, or the clipboard text"),
            (("select_all",), "every sibling of the selected cell, or all the text"),
            (("justify",), "reflow to a width you type: the cell's text, or the text in one"),
            (("undo", "redo"), "undo or redo the last edit: the map, or the text"),
        ),
    ),
    (
        "Making cells",
        (
            (("add_child",), "add a child and type its name"),
            (("add_sibling",), "add a sibling after the selection"),
            (("edit",), "rename the selected cell in place"),
            (("delete",), "delete the cell and everything under it"),
        ),
    ),
    (
        "Marks and folds",
        (
            (("mark",), "cycle the mark, then off"),
            (("set_marks",), "set the marks this map cycles, in order"),
            (("fold",), "fold or unfold the branch"),
        ),
    ),
    (
        "Navigation",
        (
            (("go_up",), "previous sibling"),
            (("go_down",), "next sibling"),
            (("go_left",), "left: out to parent, or deeper on a left branch"),
            (("go_right",), "right: the mirror of the above"),
            (
                ("extend_prev", "extend_next", "extend_left", "extend_right"),
                "hold shift and an arrow: select a run of siblings",
            ),
            (("clear_selection",), "back to a single cell, without moving"),
            (("go_home",), "the main cell of this tree"),
            (("go_end",), "the deepest cell below this one"),
            (("top_sibling",), "the first sibling under the same parent"),
            (("bottom_sibling",), "the last sibling under the same parent"),
            (("search",), "find cells by their words, in the map and on the stack"),
            (
                ("next_match", "previous_match"),
                "the next or previous hit, wrapping; the panel opens for a cut",
            ),
        ),
    ),
    (
        "Arrangement",
        (
            (("layout",), "cycle the shape: spider, branch right, branch left, column, pyramid, bush"),
            (("colours",), "colour by depth, or by family, one colour per branch"),
            (("spacing_more",), "more air between cells, saved with the map"),
            (("spacing_less",), "less air, down to cells sharing a border row"),
            (("move_up",), "move the cell up among its siblings"),
            (("move_down",), "move it down"),
        ),
    ),
    (
        "The cut stack",
        (
            (("toggle_stack",), "open the cut stack: its keys are the map's own"),
        ),
    ),
    (
        "File",
        (
            (("save",), "write straight back to the current file"),
            (("write",), "write out: asks which file, so it saves as"),
            (("quit",), "quit; asks y / n / esc if unsaved"),
        ),
    ),
    (
        "Input mode: applies to all places where user edits text",
        (
            (("finish_cell",), "done: keep the text and leave; a cell left empty goes away"),
            (("discard_cell",), "cancel: discard the current cell edit and leave the cell"),
            (("insert_line_break",), "start a new line"),
            (("insert_tab",), "type a tab"),
            (("toggle_overwrite",), "overwrite: typing replaces the character under the caret"),
            (("delete_char_back", "delete_char_forward"), "erase a character back, or forward"),
            (("delete_word_back", "delete_word_forward"), "erase a word back, or forward"),
            (("caret_left", "caret_right", "caret_up", "caret_down"), "move the caret"),
            (("caret_home", "caret_end"), "to the start or the end of the line"),
            (("caret_page_up", "caret_page_down"), "a page up or down"),
            (("caret_document_home", "caret_document_end"), "to the start or the end of the text"),
            (("caret_word_left", "caret_word_right"), "move by a word"),
            (("select_left", "select_right", "select_up", "select_down"), "select by character"),
            (("select_word_left", "select_word_right"), "select by word"),
            (("select_home", "select_end"), "select to the ends of the line"),
            (("select_page_up", "select_page_down"), "select a page"),
        ),
    ),
)


#: The narrowest the description column may be. Below it the page is wider than the window and
#: scrolls sideways, rather than squeezing the words into a river one letter wide.
NARROWEST_DESCRIPTION = 25

#: The most of the window the key column may take, and the least. A row whose keys need more than
#: the column may have puts them on a line of their own: the keys are never dropped, and the words
#: never become a column of single letters because one action answers to nine chords.
KEY_COLUMN_SHARE = 40
KEY_COLUMN_FLOOR = 16

#: The width a block of prose stops at. A wide window is a wide window, not an invitation to run a
#: sentence across 200 cells: the eye loses the line it was on.
WIDEST_PARAGRAPH = 75


def describe_action(action: str, fallback: str = "") -> str:
    """The one-line explanation for an action, as used by the help screen."""
    for _, rows in HELP:
        for actions, explanation in rows:
            if isinstance(actions, Literal):
                continue
            if action in actions:
                return explanation
    return fallback or action


#: Arrows read in this order on a keyboard, so a grouped cap does too.
ARROW_CHARS = "←↑↓→"


def caps_for(app: SpoiderApp, actions: tuple[str, ...]) -> list[str]:
    """Every chord these actions answer to, as the bar draws them, in the binding's order.

    All of them, because a second chord is as real as the first: `save` reads `^S (F2)`, and
    `go_left` reads `←  ^B  h` with the arrow still leading. A binding whose chords were all
    refused says `none` rather than showing a key it no longer has.
    """
    # both tables: an input id is as real a line in the help as a command one, and the ids are
    # unique across the modes, so one lookup answers for either
    chords = {
        **chords_by_id(app.config.keys),
        **chords_by_id(app.config.keys, mode="input"),
    }
    caps: list[str] = []
    for action in actions:
        listed = chords.get(action) or []
        if not listed:
            caps.append("none")
            continue
        for chord in listed:
            cap = key_cap(chord)
            if cap not in caps:
                caps.append(cap)
    return _group_arrows(caps)


def key_cell(caps: list[str]) -> Text:
    """One row's keys: the first bare, every other in brackets, and the brackets left plain.

    A second key is worth knowing but is not the one the row is about, so it is offered rather
    than announced, and only the cap itself carries the colour the bar gives keys.
    """
    cell = Text()
    for at, cap in enumerate(caps):
        if at:
            cell.append(" (")
        cell.append(cap, style=CAP_STYLE)
        if at:
            cell.append(")")
    return cell


def _group_arrows(caps: list[str]) -> list[str]:
    """Arrow caps that share a prefix read better as one: M-↑↓, Sh-←↑↓→.

    Only when every cap is an arrow, so a row like `^P  ↑  k` keeps its shape.
    """
    if len(caps) < 2 or caps[0][-1] not in ARROW_CHARS:
        return caps
    prefix = caps[0][:-1]
    if not all(cap.startswith(prefix) and cap[-1] in ARROW_CHARS for cap in caps):
        return caps
    arrows = sorted((cap[-1] for cap in caps), key=ARROW_CHARS.index)
    return [prefix + "".join(arrows)]


#: The page's opening words: what the marks in the table mean, and what a terminal may do to them.
LEGEND = (
    "'^' stands for Ctrl, 'M-' for meta (Alt, or Cmd where the keyboard has one) and 'Sh-' for "
    "shift. A chord in brackets is another way to press the same thing. A terminal that cannot "
    "tell some chords apart sends the nearest thing it has, so a shifted letter or a three-key "
    "chord may arrive as something else."
)

#: The marks the legend names, quoted: the quotes are plain and the mark inside them carries the
#: colour the bar gives keys, so a lone character in prose is neither mistaken for punctuation
#: nor lost against the rest of the sentence.
MARKED = ("'^'", "'M-'", "'Sh-'")


def _colour_marks(page: Text, paragraph: str, start: int) -> None:
    """Colour the marks in one legend line, which begins at `start` in `page`."""
    for quoted in MARKED:
        at = paragraph.find(quoted)
        while at != -1:
            page.stylize(CAP_STYLE, start + at + 1, start + at + len(quoted) - 1)
            at = paragraph.find(quoted, at + len(quoted))


def key_column_width(wanted: Iterable[int], width: int) -> int:
    """How wide the key column is: the widest row that fits in its share of the window.

    Sizing the column to the single longest list would spend most of the width on the one row that
    needs it and wrap every other row for no reason, so that row puts its keys on a line of their
    own and the column is as wide as the rows that will actually use it.
    """
    cap = max(KEY_COLUMN_FLOOR, width * KEY_COLUMN_SHARE // 100)
    widths = list(wanted)
    fitting = [width_ for width_ in widths if width_ <= cap]
    return max(fitting) if fitting else min(widths, default=KEY_COLUMN_FLOOR)


def wrapped(text: str, width: int) -> list[str]:
    """`text` split into lines of at most `width`, never ending on a single word.

    A line carrying one word reads as a mistake and costs a row on a page that scrolls; when the
    last line would hold one word, a word is taken from the line before it, which is the only
    rebalancing worth doing to a block this short. The word is kept only when the line it lands in
    still fits: a long word beside the short one would break the width this promised, and a line
    one cell over is worse than a line with one word in it.
    """
    parts = textwrap.wrap(text, width, break_long_words=False, break_on_hyphens=False) or [""]
    if len(parts) > 1 and len(parts[-1].split()) == 1 and len(parts[-2].split()) > 1:
        head, _, last = parts[-2].rpartition(" ")
        moved = f"{last} {parts[-1]}"
        if len(moved) <= width:
            parts[-2] = head
            parts[-1] = moved
    return parts


def help_text(app: SpoiderApp, width: int = 100) -> Text:
    """The help page: one item per line, its keys on the left and its words wrapped beside them.

    The key column is as wide as the widest row that fits its share of the window, and a row whose
    keys need more than that puts them on a line of their own: a key that is not shown is a key the
    reader does not have. The words wrap into a block to the right of it, and no block runs wider
    than `WIDEST_PARAGRAPH`.

    A window too narrow for that column and a block both drops the column: each row then follows
    its own keys by two spaces, which fits more words before the page has to be wider than the
    window and scroll sideways. The keys still start at the same place, so the page reads down its
    left edge even when the words stop being lined up.
    """
    rows = [
        ([actions.keys] if isinstance(actions, Literal) else caps_for(app, actions), explanation)
        for _heading, section in HELP
        for actions, explanation in section
    ]
    keycol = key_column_width((cell_len(key_cell(caps).plain) for caps, _ in rows), width)
    # a column is worth having only when a block of words fits beside it
    aligned = keycol + 4 + NARROWEST_DESCRIPTION <= width

    page = Text()
    page.append("spoider — keys and options\n")
    for paragraph in wrapped(LEGEND, min(WIDEST_PARAGRAPH, max(NARROWEST_DESCRIPTION, width - 2))):
        at = len(page.plain)
        page.append(paragraph + "\n")
        _colour_marks(page, paragraph, at)
    page.append("\n")
    for heading, section in HELP:
        if heading:  # an unnamed section leads the screen: help, settings and info, first
            # a heading is prose too, and the longest one would otherwise be the narrowest the page
            # could ever be: the table can fold, the name of its section could not
            page.append("\n")
            for line in wrapped(heading, min(WIDEST_PARAGRAPH, max(NARROWEST_DESCRIPTION, width - 2))):
                page.append(line + "\n", style="reverse")
        for actions, explanation in section:
            caps = [actions.keys] if isinstance(actions, Literal) else caps_for(app, actions)
            keys = key_cell(caps)
            wide = cell_len(keys.plain)
            inline = wide <= keycol
            # where this row's words begin: one column for every row, or two spaces after its own
            # keys when the window is too narrow to afford the column
            start = keycol + 4 if aligned else (2 + wide + 2 if inline else 4)
            parts = wrapped(
                explanation, min(WIDEST_PARAGRAPH, max(NARROWEST_DESCRIPTION, width - start))
            )
            if not inline:
                # more keys than the column may hold: they take a line of their own, and the words
                # begin under them rather than beyond the right edge of the window
                page.append("  ")
                page.append_text(keys)
                page.append("\n")
                for part in parts:
                    page.append(" " * start + part + "\n")
                continue
            for at, part in enumerate(parts):
                if at:
                    page.append("\n" + " " * start + part)
                else:
                    page.append("  ")
                    page.append_text(keys)
                    page.append(" " * (start - 2 - wide) + part)
            page.append("\n")
    return page
