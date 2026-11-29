"""What the help drawer puts on screen.

Plain data and builders only: the drawers themselves live in spoider.drawers, so a
screen never draws its own footer and there is only ever the one bar.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.cells import cell_len
from rich.text import Text

from .chrome import key_cap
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
    while a cell is being typed into, so they have no id for `keys_for` to find."""

    keys: str


HELP: tuple[HelpSection, ...] = (
    (
        "",
        (
            (("help",), "this help"),
            (("settings",), "the editor's settings, opened in your editor"),
        ),
    ),
    (
        "Making cells",
        (
            (("add_child",), "add a child and type its name"),
            (("add_sibling",), "add a sibling after the selection"),
            (("edit",), "rename the selected cell in place"),
            (("delete",), "delete the cell and everything under it"),
            (("copy_cell",), "copy the cell's text to the clipboard"),
            (("justify_cell",), "reflow the cell's text to a width you type"),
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
            (("select_all_cells",), "select every sibling of the selected cell"),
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
            (("toggle_properties",), "the file's properties and where the cursor stands"),
        ),
    ),
    (
        "The cut stack",
        (
            (("cut_cell",), "cut the cells into a LIFO stack, to paste back anywhere"),
            (("paste_cell",), "paste the newest cut; the older ones stay on the stack"),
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
        "History",
        (
            (("undo_map",), "undo the last edit"),
            (("redo_map",), "redo the last undone edit"),
        ),
    ),
    (
        "Input mode: applies to all places where user edits text",
        (
            (("finish_cell", "leave_cell"), "done: keep the text and leave the cell"),
            (("discard_cell",), "cancel: leave the cell without the change"),
            (("insert_line_break",), "start a new line"),
            (("insert_tab",), "type a tab"),
            (("justify_text",), "justify to a width you type; the width is remembered"),
            (("cut_selected_text", "copy_selected_text", "paste_text"), "cut, copy and paste the text"),
            (("undo_text", "redo_text"), "undo and redo the typing"),
            (("toggle_overwrite",), "overwrite: typing replaces the character under the caret"),
            (("delete_char_back", "delete_char_forward"), "erase a character back, or forward"),
            (("delete_word_back", "delete_word_forward"), "erase a word back, or forward"),
            (("caret_left", "caret_right", "caret_up", "caret_down"), "move the caret"),
            (("caret_home", "caret_end", "caret_page_up", "caret_page_down",
              "caret_document_home", "caret_document_end"), "jump: line ends, a page, or the text"),
            (("caret_word_left", "caret_word_right"), "move by a word"),
            (("select_left", "select_right", "select_up", "select_down", "select_home",
              "select_end", "select_page_up", "select_page_down", "select_word_left",
              "select_word_right"), "select text: by character, word or page"),
            (("select_all_text",), "select all the text"),
        ),
    ),
)


def _pad(text: str, width: int) -> str:
    return text + " " * max(1, width - cell_len(text))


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


def keys_for(app: SpoiderApp, actions: tuple[str, ...]) -> str:
    """Every chord these actions answer to, in the order the binding lists them.

    All of them, because a second chord is as real as the first: `save` reads `^S  F2`,
    and `go_left` reads `←  ^B  h` with the arrow still leading. A binding whose chords
    were all refused says `none` rather than showing a key it no longer has.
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
    return "  ".join(_group_arrows(caps))


def _group_arrows(caps: list[str]) -> list[str]:
    """Arrow caps that share a prefix read better as one: M-↑↓, S-←↑↓→.

    Only when every cap is an arrow, so a row like `^P  ↑  k` keeps its shape.
    """
    if len(caps) < 2 or caps[0][-1] not in ARROW_CHARS:
        return caps
    prefix = caps[0][:-1]
    if not all(cap.startswith(prefix) and cap[-1] in ARROW_CHARS for cap in caps):
        return caps
    arrows = sorted((cap[-1] for cap in caps), key=ARROW_CHARS.index)
    return [prefix + "".join(arrows)]


def help_text(app: SpoiderApp) -> Text:
    text = Text()
    text.append("spoider — keys and options\n")
    for heading, rows in HELP:
        if heading:  # an unnamed section leads the screen: help and settings, first
            text.append(f"\n{heading}\n", style="reverse")
        for actions, explanation in rows:
            keys = actions.keys if isinstance(actions, Literal) else keys_for(app, actions)
            text.append(f"  {_pad(keys, 16)}")
            text.append(f"{explanation}\n")
    return text
