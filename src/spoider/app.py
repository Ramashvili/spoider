"""The spoider application: key handling, inline editing, write/quit flow."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import socket
import subprocess
import sys
import time
import zlib
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import ClassVar, NoReturn, cast
from zipimport import zipimporter

from textual import events
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding, BindingType
from textual.css.query import NoMatches
from textual.notifications import SeverityLevel
from textual.screen import Screen
from textual.timer import Timer

from . import claims
from .actions_edit import EditActions
from .actions_map import MapActions
from .actions_stack import StackActions
from .addressing import find as find_cell
from .build import version_string
from .chrome import (
    FAILURE,
    NOTE,
    NOTICE_STYLES,
    QUICK,
    FooterBar,
    ask_chunks,
    error_chunks,
    find_chunks,
    help_chunks,
    prompt_chunks,
)
from .config import (
    Config,
    Migration,
    config_entries,
    config_sections,
    default_config_path,
    load_config,
    migrate,
    update_config,
    write_config,
)
from .desktop import desktop_available, install_desktop
from .desktop import plan as desktop_plan
from .drawers import AskBar, ErrorBar, NoticeBar, PanelBar, PromptBar
from .editing import MAX_UNDO, Buffer
from .files import SUFFIX, digest
from .formats import EXPORT_FORMATS, TEXT_FORMATS
from .history import CellSteps, Step
from .keys import (
    BINDINGS,
    TABLES,
    build_binding_keymap,
    build_keymap,
    chords_by_id,
    resolve,
)
from .layout import Layout, label
from .merge import conflicts_word, merge, mind_map_of
from .model import MapFileError, MindMap, Node, marks_of
from .nav import to_end, to_extreme_sibling, to_home
from .screens import help_text
from .text import clean, find_all, one_line, set_tab_width
from .widgets import MindMapView, TopBar

#: How long the caret stays solid after it moves, and how long each half of its blink lasts. An
#: editor that blinks from the first keystroke is harder to find than one that waits: the eye reads a
#: still block as "this is where you are", and a blinking one as "this is where typing goes".
CARET_IDLE = 0.6
CARET_BLINK = 0.5

# No colours here on purpose: the app runs on Textual's ansi theme, so every
# surface inherits the terminal's palette. `ansi_default` means "whatever the
# terminal already uses", and `reverse` swaps its own fg/bg.
APP_CSS = """
Screen {
    layers: base floating;
    /* A bar is placed outside the flow; the screen itself never scrolls, so it must not
       grow a scrollbar for one either. */
    overflow: hidden;
}
#topbar {
    width: 100%;
    height: 1;
    padding: 0 1;
    background: ansi_default;
    color: ansi_default;
    text-wrap: nowrap;
    text-overflow: clip;
}
MindMapView {
    width: 100%;
    height: 1fr;
}
/* A row of air under the header and under the map, so the map does not butt
   against either. Only when the window is tall enough to spare the rows: at the
   height below, every row is content and the air goes first. The drawers are not
   wrapped: a panel already keeps a blank line above the bar, and one is enough. */
Screen.roomy #topbar {
    margin-bottom: 1;
}
Screen.roomy MindMapView {
    margin-bottom: 1;
}
/* The drawers sit above the bar, never over the map. One of them is shown at a
   time and each takes only the rows it needs. */
#panel, #ask, #prompt {
    width: 100%;
    padding: 0 1;
    background: ansi_default;
    color: ansi_default;
    display: none;
    text-wrap: nowrap;
    text-overflow: clip;
}
/* One-row bars do not take a row: they are painted on a layer over the map's last row,
   which is the air above the bar when the window is tall enough to keep it, so a prompt
   or a notice cannot move anything. Absolute keeps them out of the screen's own layout,
   and the layer puts them above the map. */
#ask, #prompt, #error, #notice {
    width: 100%;
    height: 1;
    margin: 0;
    layer: floating;
    position: absolute;
}
/* A panel's last row is air: the bar is never hard against its text. A prompt cannot
   afford that row, because a prompt is one row tall. */
#panel {
    padding: 0 1 1 1;
}
/* A prompt is part of the footer, not part of the map: one blank row keeps the
   map off it, the way the bar itself keeps a line of air. */
#ask, #prompt {
    height: 1;
    margin-top: 1;
}
/* The error line: red, and the only thing that takes keys while it is up. */
#error {
    padding: 0 1;
    display: none;
    text-wrap: nowrap;
    text-overflow: clip;
}
/* The notice: what just happened, in the colour of its meaning. It draws its own single
   column of air, so the band is the sentence plus two and not a stripe across the screen. */
#notice {
    padding: 0;
    display: none;
    text-wrap: nowrap;
    text-overflow: clip;
}
#footer {
    width: 100%;
    height: 1;
    padding: 0 1;
    background: ansi_default;
    color: ansi_default;
    text-wrap: nowrap;
    text-overflow: clip;
}
/* The search prompt takes the footer's row while it is open, like nano's. */
#search {
    width: 100%;
    height: 1;
    padding: 0 1;
    background: ansi_default;
    color: ansi_default;
    display: none;
}
"""


#: What ↑ and ↓ do in each shape. The siblings always sit side by side; it is the
#: level that moves. A pyramid hangs its children below the parent, so down goes
#: deeper; a bush hangs them above it, so up goes deeper and down goes home. The
#: column outline puts them below and to the right, so it reads like a pyramid.


def editor_command() -> list[str]:
    raw = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
    try:
        return shlex.split(raw) or ["nano"]
    except ValueError:  # unbalanced quotes in $EDITOR / $VISUAL
        return ["nano"]


#: A file larger than this is not a map, and is not worth reading to find out.
_NOT_A_MAP_LIMIT = 64 * 1024 * 1024

#: How often `hot_reload` looks at the file: four times a second. A look is a stat unless the
#: timestamps moved, so a quarter of a second costs four stats and no reading, and a change shows up
#: about as fast as an eye can miss it.
HOT_RELOAD_SECONDS = 0.25

#: A full read of the file at least this often, whatever the stat says: some filesystems stamp a
#: modification time to the second, and two writes inside one second that leave the size alone are
#: then invisible to both parts of the cheap check.
HOT_RELOAD_BACKSTOP = 10.0

#: Who this process is, as the file records it: host, pid and the moment it started, so a claim left
#: by a process that is gone can be told apart from one that is merely on another machine.
#: This instance's name in the lock directory: the host, the pid, and when that process began, as
#: the kernel reckons it. Two instances on this machine agree on the third field without agreeing on
#: their clocks, which is what makes a reused pid recognisable.
INSTANCE = (
    f"{socket.gethostname()}:{os.getpid()}:"
    f"{int(claims.began_at(os.getpid()) or time.time())}"
)

#: How fast the lock over a cell somebody else has open blinks, in seconds on and off.
LOCK_BLINK = 0.5

#: A second press on a cell somebody else has open is a reader insisting: within this many seconds it
#: takes the claim over instead of refusing again.
LOCK_INSIST = 5.0

#: Modes that hold text somebody is in the middle of. A document replaced under one of them would
#: take the line away with it, so the watch waits. Help is not one of these: it draws its own rows
#: and holds nothing, and a reader looking at it is exactly a reader who wants the map to keep up.
HOLDING_MODES = ("search", "write", "marks", "justify", "ask")


def _not_a_map(path: Path) -> str | None:
    """What is wrong with this existing file, phrased to follow its name, or None when it is
    a spoider map.

    One clause, and no parser output: what the reader needs is that this is not a file of
    theirs to replace, not what the JSON reader made of its first line.
    """
    try:
        if path.is_dir():
            # a folder is not a file, and saving into one is not a thing this does
            return "is a directory"
        if path.stat().st_size > _NOT_A_MAP_LIMIT:
            return "already exists and is too large to read"
        MindMap.load(path)
    except MapFileError:
        return "already exists and is NOT a spoider map"
    except OSError as exc:
        return f"already exists and cannot be read: {exc.strerror or exc}"
    return None


def binding_ids() -> set[str]:
    """Every id the config file may name: the chords this build can bind, in both modes.

    A function rather than a method, because `--install-desktop` reads a config before there is an
    app to ask, and an app that a test has replaced must not be in the way of that.
    """
    return {binding.id for table in TABLES.values() for binding in table if binding.id}


def settings_file(
    config: Config,
    config_path: Path,
    *,
    replace_asked: bool,
) -> None:
    """The settings file, before the desktop files: written when missing, replaced only if asked.

    Every sentence here is in the past tense and comes after the write it names. The file used to
    be announced first and written later, which made a reader who answered the following question
    with a key that ends input believe a file had been written that never was.
    """
    if not config_path.exists():
        try:
            write_config(config, config_path, config_sections(config))
        except OSError as exc:
            # a home that cannot be written is a sentence, not a traceback: this runs before the
            # screen exists, in front of somebody who did not ask for a debugging session
            print(f"spoider: cannot write {config_path}: {exc.strerror or exc}")
            return
        print(f"wrote {config_path}")
        return
    if not replace_asked or not sys.stdin.isatty():
        return  # nobody can answer, and keeping the reader's file is the only safe default
    print(f"{config_path} already exists")
    try:
        reply = input("Replace it? [y/N] ")
    except EOFError:
        return
    if reply.strip().lower() in ("y", "yes"):
        try:
            write_config(config, config_path, config_sections(config))
        except OSError as exc:
            print(f"spoider: cannot write {config_path}: {exc.strerror or exc}")
            return
        print(f"wrote {config_path}")


def from_archive() -> bool:
    """Whether this copy was loaded out of a .pyz rather than installed.

    A download is not an installation: the reader saved one file and may move it tomorrow, so a
    launcher naming a command would either point at nothing or at a stale path. The copy is asked
    nothing, and `--install-desktop` still registers when someone wants it.
    """
    module = sys.modules.get("spoider.app")
    return isinstance(getattr(module, "__loader__", None), zipimporter)


def ask_desktop(config: Config, config_path: Path, *, replace_asked: bool = True) -> bool:
    """Ask, before the screen exists, whether to register .spoider with the desktop.

    The settings file comes first and is settled before the question: it is written whether the
    answer is yes or no, and a file an existing one may replace is replaced only if the reader says
    so. Then the desktop files, with what is already on the machine marked beside them.

    Nothing is asked of a terminal that is not one: a program launching a map gets no question. A
    machine without the freedesktop tools that would honour the answer is not asked either, and
    only a question that was put is recorded, so the question comes back on a machine that gains
    them.
    """
    if config.desktop_asked or not sys.stdin.isatty() or not desktop_available() or from_archive():
        return False
    settings_file(config, config_path, replace_asked=replace_asked)
    # the word says which answer is being given: nothing there is an install, anything there is a
    # reinstall over what the machine already has
    lines, any_present = desktop_plan()
    print("\n" + "\n".join(lines))
    ask = "Reinstall? [y/N] " if any_present else "Install? [y/N] "
    try:
        reply = input(ask)
    except EOFError:
        return False
    if reply.strip().lower() in ("y", "yes"):
        install_desktop()
    update_config(config_path, {"desktop_asked": "true"})
    return True


def edit_in_editor(path: Path) -> None:
    """Run the user's editor on a file, in the foreground."""
    subprocess.run([*editor_command(), str(path)], check=False)


class UnknownCell(Exception):
    """`--cursor` named a cell the map does not hold.

    A program that launches a map wants to know that, so this leaves the process with a
    non-zero code rather than opening the file at the root.
    """


#: Every config complaint starts with this, which is how the next reading finds and
#: clears the last one.
WARNING = "Warning: "


class SpoiderApp(MapActions, StackActions, EditActions, App[None]):
    CSS = APP_CSS
    TITLE = "spoider"
    # Textual declares its table as `list[BindingType]`, the union with the tuple form
    # it also accepts. Ours only ever holds Binding, and the cast is the one place the
    # two shapes have to meet.
    BINDINGS: ClassVar[list[BindingType]] = cast("list[BindingType]", BINDINGS)
    ENABLE_COMMAND_PALETTE = False

    def __init__(
        self,
        path: Path | None = None,
        *,
        demo: bool = False,
        config_path: Path | None = None,
        cursor: str | None = None,
        migration: Migration | None = None,
    ) -> None:
        super().__init__()
        self.config_path = Path(config_path) if config_path is not None else default_config_path()
        self.migration = migration
        self.config: Config = load_config(self.config_path, self._binding_ids())
        #: Whether the terminal is reporting the mouse, which is a setting of the terminal rather
        #: than of the screen: Textual decides it once, when the app starts.
        self._mouse_on = self.config.mouse_enabled
        set_tab_width(self.config.tab_width)
        self.theme = "textual-ansi"
        # No file named means a new buffer: spoider never guesses at one. The
        # default location is only *offered* when you first write it out.
        #: A short blake2b of the file as this buffer last read or wrote it. Another instance writing
        #: in the meantime shows up as a mismatch, and a save that would bury that work asks first. A
        #: short hash on purpose: this compares one file with itself, and no one is forging collisions.
        self._seen: str | None = None
        #: The watch that follows the file when `hot_reload` is on.
        self._watcher: Timer | None = None
        #: (mtime_ns, size) of the file as this buffer last read or wrote it: the cheap screen that
        #: says whether a read is worth it.
        self._disk_stamp: tuple[int, int] | None = None
        #: The document as this buffer last saw the file, packed. The base a merge needs when both
        #: sides changed, taken when the file is read or written rather than per keystroke.
        self._base: bytes | None = None
        self._hashed_at = 0.0
        self._adopting = False
        #: (cell, when) of a press refused because another instance has the cell open: a press soon
        #: after it takes the claim over.
        self._lock_insisted: tuple[str, float] | None = None
        #: The cell another instance has open, as the picture last knew it, and whether its lock is
        #: in the lit half of the blink. The view reads both.
        self._lock_cells: frozenset[str] = frozenset()
        #: When the first lock appeared, so its blink begins lit rather than wherever the clock is.
        self._lock_since: float = 0.0
        #: When this instance last said its claim was fresh; the lease's own clock, monotonic
        self._beat_at: float = 0.0
        #: Said once when a lock cannot be written, so the reader is not told on every beat.
        self._lock_trouble: bool = False
        self.lock_visible = True
        #: A value in the past, so the very first tick reads the claims rather than waiting a second
        #: for the clock to pass a zero that monotonic time left behind at boot.
        self._claim_read_at = -1.0
        self.path: Path | None = Path(path) if path is not None else None
        self.has_file = self.path is not None and self.path.exists()
        self.load_error: str | None = None
        if self.has_file and self.path is not None:
            try:
                self.mm = MindMap.load(self.path, marks=self.config.marks_default)
            except MapFileError as exc:
                # Starting on an empty map beats a traceback on the terminal; the
                # reason is reported once the screen exists. The path is dropped with
                # it: the file is not a map, and ^S must never quietly replace it.
                self.mm = MindMap(marks=self.config.marks_default)
                self.has_file = False
                self.path = None
                self.load_error = str(exc)
        else:
            self.mm = MindMap.demo() if demo else MindMap(marks=self.config.marks_default)
        self._remember_disk()
        self.selected: str = self.mm.root.id
        #: Where `--cursor` asked the cursor to start: the cell, and which of the two documents
        #: holds it. An address or an id, resolved here so a name that spells no cell is refused
        #: before the screen exists rather than quietly opening the map at its root.
        self.start_at: tuple[str, bool] | None = None
        if cursor is not None:
            asked = find_cell(self.mm, cursor)
            if asked is None:
                raise UnknownCell(f"{clean(cursor)} is not a cell in this map")
            node, in_stack = asked
            self.start_at = (node.id, in_stack)
        #: The properties overlay: off by default, a debugging aid rather than furniture.
        self.show_properties = False
        #: When the caret last moved, on the monotonic clock: the blink is measured from here, so a
        #: keypress puts it back solid without any timer state of its own.
        self._caret_moved_at = 0.0
        #: The blink's timer, so it can be stopped when the screen goes: a timer that outlives the
        #: app reaches for a widget that is already gone.
        self._blink_timer: Timer | None = None
        #: The last cell whose text or mark was changed, for the overlay to name.
        self.last_edited: str | None = None
        #: Where a keyboard run started: shift+arrow grows a run from here to `selected`.
        self.anchor: str | None = None
        #: The cells picked one at a time, by Ctrl+click. Empty means the selection is `selected`
        #: alone; when it is not, `selected` is always in it, so the caret is never outside what an
        #: action would take. A keyboard run fills this set too, so there is one thing to draw and
        #: one thing to cut, and `anchor` is only where the next shift+arrow grows from.
        self.picks: set[str] = set()
        #: Id of the cell selected inside the stack panel; None when it is shut.
        #: Whether the cut stack has the keys, and where the map's cursor waits
        #: while it does: the cursor itself is `selected`/`anchor` in both places.
        self._stack_open = False
        #: The entry the cursor was in when the document was last swapped by undo: (its id, its
        #: place in the stack). A cut's cells live in the stack, not the map, so the cursor has to
        #: be put back by hand after the whole document has been replaced.
        self._stack_was: tuple[str | None, int | None] = (None, None)
        #: What a cell said when it was opened for typing, and whether this edit has written to
        #: the history yet: an edit that ends where it started is not a step.
        self._edit_was: str | None = None
        self._edit_pushed = False
        self._map_cursor: tuple[str | None, str | None] | None = None
        self.dirty = False
        #: Bumped by every change to the document. Pictures worked out from it — the stack's
        #: arrangement, above all — are kept until this moves, which is what makes a keystroke
        #: that changes nothing cost the frame and not the document.
        self.revision = 0
        self._stack_layout_key: tuple[int, str] | None = None
        self._stack_layout: Layout | None = None
        #: What was typed into the search prompt; empty means no search is on.
        self.search_query = ""
        #: Ids of the cells that contain it, in document order.
        self.matches: list[str] = []
        self._last_query = ""  # the last one submitted, to know a repeat
        self._search_history: list[str] = []
        self._write_then_quit = False
        #: The file a pending overwrite question is about.
        self._pending_write: Path | None = None
        #: keys | search | write | marks | ask | help
        self._mode = "keys"
        #: What acknowledging the red line does, while it is on screen. It lives here
        #: rather than on the drawer, because a drawer hears keys only while it has focus.
        self._error_ack: Callable[[], None] | None = None
        #: The words the open yes/no question offers, so the bar can name them.
        self._ask_words: tuple[str, str] = ("save", "discard")
        #: None when the escape answers what no answers, so the bar names them together.
        self._ask_cancel: str | None = "cancel"
        self._show_matches = False  # the count sits in the bar while a find is open
        self._find_mode = False
        #: History steps: the document as packed JSON, and what each step did to the fine
        #: histories of cells, so a step costs kilobytes rather than a tree of dicts. `_pack`
        #: writes one, `_restore` reads one.
        self._undo: list[Step] = []
        self._redo: list[Step] = []
        #: The fine history of every cell whose visit has ended, filed under the id it comes back
        #: with. A step of the document's history carries what it did to these, so the coarse and
        #: the fine histories can never disagree about the words in a cell.
        self._filed: dict[str, Buffer] = {}
        #: The stacks a cell had when its visit began, and the record of what the visit does to
        #: them, which the step of the document's history that opened the visit carries.
        self._edit_before: tuple[tuple[tuple[str, int], ...], tuple[tuple[str, int], ...]] = (
            (),
            (),
        )
        self._edit_delta: CellSteps | None = None
        self._edit_id: str | None = None
        self._buffer: Buffer | None = None
        #: Text cut or copied out of a cell. Kept here as well as pushed to the
        #: system clipboard, because reading that back needs a query a terminal may
        #: not answer.
        self._text_clip = ""
        self._justify_id: str | None = None
        self._edit_fresh = False

    # -- composition ----------------------------------------------------

    def compose(self) -> ComposeResult:
        # The one-row bars are placed by an offset and painted on their own layer, so a
        # question or a notice is drawn over the map's last row instead of taking a row
        # from it: nothing moves when one of them comes or goes.
        yield AskBar(id="ask")
        yield PromptBar(id="prompt")
        # the red line sits above the bar of keys, so the way out stays the bottom row
        # of the screen in every state
        yield ErrorBar(id="error")
        yield NoticeBar(id="notice")
        yield TopBar(id="topbar")
        yield MindMapView(self)
        # whatever the app has to ask is asked here, above the bar, and never in
        # a window over the map: one bar, and it says what the question accepts
        yield PanelBar(id="panel")
        yield FooterBar(id="footer")

    #: Rows a window needs before it can afford air around the map: below this,
    #: two rows of map are worth more than the tidier picture.
    ROOMY_HEIGHT = 30

    def on_resize(self, event: events.Resize) -> None:
        """Give the bars a row of air each while the window can spare them."""
        self.screen.set_class(event.size.height > self.ROOMY_HEIGHT, "roomy")
        self._place_bars()

    def on_mount(self) -> None:
        # ten looks a second, and each one does nothing unless a cell is open and the caret is due to
        # change: the blink is worked out from the clock rather than kept as a counter
        self._blink_timer = self.set_interval(0.1, self._blink_caret)
        # always: the setting can be turned on by a config the app reloads while it runs, and a
        # timer that only exists when the setting was there at the start would never notice
        self._watcher = self.set_interval(HOT_RELOAD_SECONDS, self._watch_disk)
        # a map opened while another instance has a cell open wears the lock from the first frame,
        # rather than from the first tick a hundred milliseconds later
        if self.path is not None:
            # one sweep at the start: a lock left by a crash is not asked about again, and the
            # directory beside a map is only ever as tidy as the last reader left it
            claims.sweep(self.path)
        self._blink_lock(time.monotonic())
        self.query_one(NoticeBar).on_change = self._place_bars
        self._place_bars()
        # A config is the reader's file: written once when it is missing, then only ever
        # edited line by line. Deleting it brings the commented template back.
        self._save_config()
        if self.migration is not None:
            # said here as well as on the command line: the command line's line is gone once the
            # screen takes the terminal, and a file rewritten under the reader should not be silent.
            # After the first refresh, because a notification posted while the screen is still
            # being built is cleared before anyone can read it.
            self.call_after_refresh(
                self.notify, self.migration.said(), timeout=NOTE
            )
        self._apply_keymap()
        self._report_clashes()
        if self.load_error is not None:
            # the file is not a map: there is nothing to edit, so there is no canvas,
            # no title and no cursor — one red line, and the only key leaves
            # the bar stays for its name and version: it is how a reader says which build
            # refused the file. The canvas has nothing to draw, so it takes its rows with
            # it and the red line and the keys come up under the bar, on an otherwise
            # empty screen: there is no map here, and the screen says so.
            self.query_one(MindMapView).display = False
            self._show_error(self.load_error, self._leave_refused_file)
            return
        self._set_terminal_title()
        self._apply_start_position()
        self.query_one(MindMapView).focus()
        self._sync_footer()

    def action_go_home(self) -> None:
        """`home` — the main cell of the tree the cursor is in, hierarchy only."""
        self.select(to_home(self.mm, self.selected))

    def action_go_end(self) -> None:
        """`end` — the deepest cell below this one, hierarchy only."""
        self.select(to_end(self.mm, self.selected))

    def action_top_sibling(self) -> None:
        """`pageup` — the first sibling under the same parent."""
        self.select(to_extreme_sibling(self.mm, self.selected, last=False))

    def action_bottom_sibling(self) -> None:
        """`pagedown` — the last sibling under the same parent."""
        self.select(to_extreme_sibling(self.mm, self.selected, last=True))

    def action_toggle_properties(self) -> None:
        """`i` — the file's own properties, drawn over the top-left of the map."""
        self.show_properties = not self.show_properties
        self.view.refresh()
        self._sync_footer()

    def _touched(self, node_id: str | None) -> None:
        """Remember the cell a change happened in, so the overlay can name it."""
        if node_id:
            self.last_edited = node_id

    def _apply_start_position(self) -> None:
        """Where the cursor starts: the address if one was given, else the map's own
        memory of where it was, else the root.

        A cell on the cut stack opens the panel first, because a cell you cannot see is
        not a place the cursor can be.
        """
        found: str | None = None
        in_stack = False
        if self.start_at is not None:
            found, in_stack = self.start_at
        elif self.mm.cursor:
            found, in_stack = self._find_saved_cursor(self.mm.cursor)
        if not found:
            return
        if in_stack:
            self.action_toggle_stack()
            self._stack_select(self._stack_doc(), found)
            return
        self.selected = found
        self.anchor = None

    def _find_saved_cursor(self, ident: str) -> tuple[str | None, bool]:
        """The id, and whether it names a cut rather than a cell in the map."""
        if self.mm.find(ident) is not None:
            return ident, False
        for entry in self.mm.cut_stack:
            if any(node.id == ident for node in entry.walk()):
                return ident, True
        return None, False

    def on_app_focus(self, event: events.AppFocus) -> None:
        """Come back to the terminal exactly where you left it."""
        self._restore_focus()

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        """Only the open drawer may hold the keys.

        Coming back to a window is usually a click, and a click focuses whatever
        is under the pointer — the map, behind a drawer that is still on screen.
        Rather than police individual events, the rule is enforced wherever focus
        lands: if a drawer is open, it takes the focus back.
        """
        owner = self._drawer_owner()
        if owner is not None and self.focused is not owner:
            self.call_later(owner.focus)

    def _drawer_owner(self):
        """The widget that must hold the keys: whatever prompt is on screen.

        Reading the widget rather than a list of mode names is the point. A mode
        added later — justify was one — keeps the keys on return without anyone
        remembering to add it here, which is how a prompt came to be left open with
        the map taking its keys.
        """
        for kind in (PromptBar, AskBar, PanelBar):
            drawer = self.query_one(kind)
            if drawer.display:
                return drawer
        return None

    def _restore_focus(self) -> None:
        if not self.is_mounted:
            return
        owner = self._drawer_owner()
        (owner or self.view).focus()

    def _title(self) -> str:
        marker = " *" if self.dirty else ""
        name = clean(self.path.name) if self.path else "untitled"
        return f"spoider — {name}{marker}"

    def _set_terminal_title(self) -> None:
        """Mirror the buffer into the terminal title, where the unsaved marker is
        visible even when the top bar is scrolled out of sight.

        The file name is untrusted — it can contain an ESC — and this string is
        written straight to the terminal, so it is cleaned like any other text.
        """
        driver = getattr(self, "_driver", None)
        if driver is not None:
            driver.write(f"\x1b]2;{clean(self._title())}\x07")

    def notify(
        self,
        message: str,
        *,
        title: str = "",
        severity: SeverityLevel = "information",
        timeout: float | None = None,
        markup: bool = True,
    ) -> None:
        """What just happened goes on one line above the bar of keys, the way nano says it.

        Some of what goes into one is untrusted — a file name, a cell's text, a parse error
        quoting the file — so it is cleaned here, once, and flattened: the line is one row, and
        a line break in a cell's text becomes a space instead of joining two words. The
        severity picks the colour of the band; a prompt, when one opens, takes the line and the
        notice goes.
        """
        notice = self.query_one(NoticeBar)
        notice.show(
            one_line(message), NOTICE_STYLES.get(severity, NOTICE_STYLES["information"]), timeout
        )
        self._place_bars()  # the band is as wide as the sentence, so it is centred again

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Nothing from the app keymap fires while a drawer or a cell has the
        keys: ^D must not delete the node you are editing, and ^X must not quit
        from behind a question.

        """
        if self._mode not in ("keys", "edit"):
            return None  # the drawer owns the keys, and its bar says so
        # The stack panel is the map with one difference, and it consumes the keys
        # it implements itself (cut, paste, delete, edit, new cells, marks, folds,
        # undo) before a binding can see them. What is left — save, quit, colours,
        # shape, spacing, help — means the same thing in both places, so it runs.
        # A cell owns every character while it is being typed into: a full stop and a
        # question mark are how sentences end, so `.` and `?` are text there, not keys.
        # Leave the cell with esc to reach the help.
        if self.editing:
            return None
        return True

    @staticmethod
    def _plain_action(action: str) -> str:
        """Textual's own ids read `app.focus_next`; the interesting half is the verb."""
        return action.split(".")[-1].replace("_", " ")

    @staticmethod
    def _foreign_chords(chords: dict[str, list[str]]) -> dict[str, str]:
        """Chords Textual answers before us, and what it does with them.

        The binding chain runs from the focused widget up through the screen to the
        app, so a chord the screen binds (`tab` for focus, `ctrl+c`) is taken before
        an ordinary app binding of ours ever sees it. `Tab` works here only because
        the cell-insert binding is `priority=True`, which outranks the screen — so a
        chord counts as ours only while a priority binding actually holds it, and any
        other line naming it will not do what it says.
        """
        priority = {
            b.action for b in BINDINGS if b.priority
        }
        held = {chord for action in priority for chord in chords.get(action, [])}
        foreign: dict[str, str] = {}
        for table in (App, Screen):
            for binding in table.BINDINGS:
                if not isinstance(binding, Binding):
                    continue  # Textual's own table may hold the tuple form
                for key in str(binding.key).split(","):
                    if key and key not in held:
                        foreign.setdefault(key, binding.action)
        return foreign

    def _report_clashes(self) -> bool:
        """Say what the config asked for and could not have, and whether there was anything.

        Two things can go wrong in the file and neither is visible in it: one chord
        given to two actions, and one name given two lines. `resolve` refuses the
        second claim (a key that runs one of two actions at random is worse than a key
        that does nothing) and `parse` lets the last line stand, as any rc file does;
        both are reported here, in red, once per reading of the file.
        """
        chords, clashes = resolve(self.config.keys)
        # a config that could not be read is said first: every setting is at its default, and the
        # file looks fine to whoever opens it
        said: list[str] = (
            [f"{WARNING}{self.config.unreadable}, so the defaults are in use ({self.config_path})."]
            if self.config.unreadable
            else []
        )
        said += [f"{WARNING}collision in config. {text}." for _chord, text in clashes]
        said += [
            f"{WARNING}{name} is set twice, the first line is ignored."
            for name in self.config.repeated
        ]
        # A chord that no keyboard can send is left out of its line, and the action keeps
        # what it had. Saying so is the point: the file looks right and the key is gone.
        said += [
            f"{WARNING}{name}: {chord} cannot be pressed, so it was left out."
            for name, chord in self.config.bad
        ]
        # A chord Textual answers to itself is one spoider cannot hand to you: the
        # widget or the app takes it first. Only for chords the defaults do not use,
        # so the keys spoider already owns (tab, escape) are not called a problem.
        foreign = self._foreign_chords(chords)
        mine = {f"{chord}" for chord in (c for listed in chords.values() for c in listed)}
        for chord in sorted(mine & foreign.keys()):
            said.append(
                f"{WARNING}{chord} is one Textual uses for {self._plain_action(foreign[chord])}, "
                "so a line binding it will not do what it says."
            )
        # the file has just been read, so a mistake that is no longer there must go with it
        self.query_one(NoticeBar).forget()
        if said:
            # one line holds one reading of the file, so the complaints are said together
            # rather than the last of them winning; no timeout, because a config that
            # fights itself is the reader's to fix and a warning that fades is not read
            self.notify(" ".join(said), severity="error", timeout=float("inf"))
        return bool(said)

    @property
    def finding(self) -> bool:
        """True while a find is open: the match count wears the colour of a mode."""
        return self._find_mode

    @property
    def place(self) -> str:
        """Where the keys are, in words: the cell being typed into, a prompt, the stack, the map.

        The debug box sits over a screen whose keys mean different things in different places, so
        it says which place is listening. The first of these that is true wins.
        """
        if self._mode == "help":
            return "help page"
        if self._mode == "ask":
            return "question"
        if self._mode == "error":
            return "error"
        if self._mode != "keys":
            return f"prompt: {self._mode}"
        if self.editing:
            return "cell edit"
        where = "cut stack" if self.stack_open else "main pane"
        # a find and a set picked by hand are sub-states of the pane they run in, not places of
        # their own: the pane is still where the keys are. They can both be running at once, and
        # they are listed in the order esc leaves them.
        states = [where]
        if self._find_mode:
            states.append("find")
        if self.picks:
            states.append("multi-selection")  # the count is on the cursor line, not here
        return " · ".join(states)

    @property
    def mode(self) -> str:
        """Who has the keys: the map, a cell being typed into, or a drawer."""
        if self._mode == "keys" and self.editing:
            return "edit"
        return self._mode

    def on_key(self, event: events.Key) -> None:
        """A refused file has one way out, and the focus must not decide whether it works.

        The red line is a drawer, and a drawer hears keys only while it holds the focus:
        a terminal that left the focus on the hidden canvas swallowed every key, and the
        program looked hung while it was alive and repainting. So the acknowledgement is
        answered here, at the top, before any widget can claim the key.
        """
        if self._mode == "error" and self._error_ack is not None:
            event.stop()
            event.prevent_default()
            ack, self._error_ack = self._error_ack, None
            ack()

    def action_help_quit(self) -> None:
        """^C is escape in spoider, not Textual's "press ^X to quit" nudge."""
        return

    # -- state ----------------------------------------------------------

    @property
    def view(self) -> MindMapView:
        return self.query_one(MindMapView)

    @property
    def node(self) -> Node | None:
        """The cell the cursor is on: from the map, or from the stack while that has the keys."""
        return self._live_node(self.selected)

    @property
    def stack_open(self) -> bool:
        """True while the cut stack is open in its own panel."""
        return self._stack_open

    @property
    def selected_ids(self) -> list[str]:
        """What an action applies to: the cells picked, in the order the map draws them.

        Anything picked wins, because it is the more deliberate act: a keyboard run, or cells
        Ctrl+clicked one at a time in any order. With nothing picked it is the cursor's own cell,
        which is how every action behaved before there was a set to have. The order is the map's
        and not the reader's, so cutting a set parks its cells in the stack in document order
        however they were picked.
        """
        if not self.picks:
            return [self.selected]
        picked = [node.id for node in self.document.nodes() if node.id in self.picks]
        return picked or [self.selected]

    @property
    def autosave(self) -> bool:
        """Editor preference, not document state — written to the config file.

        Following the file implies writing back: a buffer that takes the file's changes and keeps
        its own to itself is the fork that `hot_reload` exists to avoid.
        """
        return self.config.autosave or self.config.hot_reload

    @property
    def keymap(self) -> dict[str, str]:
        """binding id -> chord(s) in force: the defaults with the config on top."""
        return build_keymap(self.config.keys)

    @property
    def input_chords(self) -> dict[str, list[str]]:
        """id -> every chord it answers to while typing: what the bar prints, all of them."""
        return chords_by_id(self.config.keys, mode="input")

    def _apply_keymap(self) -> None:
        """Put the command chords on Textual's bindings, and keep the input ones for the buffer.

        Two tables, one config: the ids are unique across the modes, so one flat file names both and
        this is the only place either is built.
        """
        self.set_keymap(build_binding_keymap(self.config.keys))
        self.input_keymap = build_keymap(self.config.keys, mode="input")

    @staticmethod
    def _binding_ids() -> set[str]:
        """Every id the config file may name, in both modes; see `binding_ids`."""
        return binding_ids()

    def _key_entries(self, mode: str = "command") -> list[tuple[str, str, str]]:
        """The lines the config template prints for one mode; see `config_entries`."""
        return config_entries(self.config, mode)

    def open_config(self) -> None:
        """Hand the terminal to the editor on the config file, then reload it."""
        if not self.config_path.exists():
            self._save_config()
        try:
            with self.suspend():
                edit_in_editor(self.config_path)
        except (SuspendNotSupported, OSError) as exc:
            self.notify(f"could not start an editor: {exc}", severity="error", timeout=FAILURE)
            return

        # a green note on top of a red warning is the warning the reader never reads, and
        # the one who has just edited the file is exactly the one who needs it
        if self._reload_config():
            self.notify("config reloaded", timeout=NOTE)

    #: What a terminal needs to be told to start and to stop reporting the mouse. Written here
    #: rather than through the driver's own pair, which refuses to run when its flag already says
    #: what it is being asked for — and a runtime change goes both ways.
    MOUSE_ON = "\x1b[?1000h\x1b[?1003h\x1b[?1015h\x1b[?1006h"
    MOUSE_OFF = "\x1b[?1006l\x1b[?1015l\x1b[?1003l\x1b[?1000l"

    def _apply_mouse(self) -> None:
        """Tell the terminal whether to report the mouse, as the settings now say.

        `mouse_enabled` is a setting of the terminal rather than of the screen, so Textual takes it
        once when the app starts and has no way to change its mind. A reader who edits the file and
        comes back means it now: the sequences go out here, and the driver's own flag is kept in
        step so its shutdown does not undo the wrong thing.
        """
        wanted = self.config.mouse_enabled
        if wanted == self._mouse_on:
            return
        self._mouse_on = wanted
        driver = self._driver
        if driver is None:
            return
        if getattr(driver, "_mouse", None) is not None:
            setattr(driver, "_mouse", wanted)  # the driver's own flag, kept in step with ours
        driver.write(self.MOUSE_ON if wanted else self.MOUSE_OFF)
        driver.flush()

    def _reload_config(self) -> bool:
        """Read the file again and put it into force, saying whether it asked for nothing
        it cannot have.

        The mistakes it contains are worth saying again: a reader who has just edited
        the file by hand is exactly the one who needs to hear that two actions share a
        chord, so the memory of what was already reported is cleared with each read.
        """
        self.config = load_config(self.config_path, self._binding_ids())
        set_tab_width(self.config.tab_width)
        # A tab stop is read while the text is measured, so the rows drawn with the old one are
        # wrong now. The arrangement is asked for again for the same reason everywhere else: any
        # setting the picture reads is a setting the picture has to be given back.
        self.view.refresh_map()
        self._apply_keymap()  # new chords at once
        self._apply_mouse()  # the terminal hears about it too, not just the app
        complained = self._report_clashes()
        # hide_footer is a decision _sync_footer makes about the bar's box, so a reload
        # that skips it leaves the bar standing until the next mode change
        self._sync_footer()
        self._refresh_chrome()
        return not complained

    @property
    def marks(self) -> tuple[str, ...]:
        """The marks this map cycles through, in the order m walks them."""
        return self.mm.marks

    def set_marks(self, marks: Iterable[object]) -> None:
        """The palette is the map's, so it goes into the map rather than the rc.

        A prompt cleared of every mark asks for the palette the editor was started with, the same
        way a file that records none does: the built-in emoji is the floor under both, not a
        preference anyone chose.
        """
        cleaned = marks_of(marks, fallback=self.config.marks_default)
        if cleaned == self.mm.marks:
            return
        self.mm.marks = cleaned
        self._mark_dirty()

    def _save_config(self) -> None:
        """Write the template where the file is missing; an existing one is the reader's."""
        try:
            if not self.config_path.exists():
                write_config(self.config, self.config_path, config_sections(self.config))
        except OSError as exc:
            self.notify(f"could not write config: {exc}", severity="error", timeout=FAILURE)

    def cut_stat(self) -> str:
        """How many cuts are waiting, always shown: an empty stack is a fact about
        the document too, and a count that appears and disappears is harder to
        read than one that sits at zero."""
        count = len(self.mm.cut_stack)
        return "1 cut in stack" if count == 1 else f"{count} cuts in stack"

    def stat_text(self) -> str:
        """How many cells the document has. The stack's entries are counted beside it, on their own."""
        cells = self.mm.count()
        return "1 cell" if cells == 1 else f"{cells} cells"

    def pick_stat(self) -> str:
        """How many cells are picked by hand, or nothing when the selection is one cell.

        The set is either empty or a real one — `hold_selection` keeps it so — which is why there
        is no count of one to print.
        """
        return f"{len(self.picks)} picked" if self.picks else ""

    def find_stat(self) -> str:
        """How many cells a search found, or nothing when no search is running."""
        if not (self._show_matches and self.search_query.strip()):
            return ""
        found = len(self.matches)
        return "1 match" if found == 1 else f"{found} matches"

    @property
    def in_main_pane(self) -> bool:
        """True while the map has the keys: on a cell, typing into one, or finding in it.

        A cell opened in the stack is the panel's cell, not the map's: the count at the top is the
        map's, and a cell being typed into in the column must not light it up.
        """
        return self.mode in ("keys", "edit") and not self.stack_open

    # -- search ---------------------------------------------------------

    def action_search(self) -> None:
        """^F — find cells by their words, nano style: a prompt on the last line."""
        if self._mode not in ("keys", "edit"):
            return
        self._show_matches = True
        offered = self._search_history[0] if self._search_history else ""
        self._show_prompt(
            "search",
            "Search: ",
            offered,
            preselect=True,
            recall=self._search_history,
            change=self._search_changed,
            submit=self._search_submitted,
            cancel=self._search_cancelled,
        )

    def _search_changed(self, value: str) -> None:
        self.search_query = value
        self._show_matches = True
        self._refresh_matches()

    def _search_submitted(self, query: str) -> None:
        repeat = bool(self.matches) and query.casefold() == self._last_query.casefold()
        self._last_query = query
        self.search_query = query
        self._refresh_matches()
        self._close_drawers()
        if not self.matches:
            self._leave_find()
            self.notify(
                f"no match for {query!r}" if query else "nothing to find",
                severity="warning",
                timeout=NOTE,
            )
            return
        self._jump_to_match(include_current=not repeat)
        self._enter_find()

    def action_next_match(self) -> None:
        """^N — the next cell the last search found, wrapping at the end."""
        self._walk_matches(1)

    def action_previous_match(self) -> None:
        """^P — the cell before this one in the last search, wrapping at the start."""
        self._walk_matches(-1)

    def _walk_matches(self, direction: int) -> None:
        if not self.search_query.strip():
            self.notify("nothing to find: ^F searches first", severity="warning", timeout=NOTE)
            return
        self._refresh_matches()  # the document with the keys may have changed since
        if not self.matches:
            self.notify(f"no match for {self.search_query!r}", severity="warning", timeout=NOTE)
            return
        self._jump_to_match(direction=direction)
        self._enter_find()

    def _enter_find(self) -> None:
        """A search that found something is a place to stay in: the count keeps the bar, in the
        colour of a mode, and `alt+b` / `alt+f` walk the matches until `esc` says enough."""
        self._find_mode = True
        self._show_matches = True
        self._refresh_chrome()
        self._sync_footer()

    def _leave_find(self) -> None:
        """Leave a find and forget it: an escaped search is not one you keep for later."""
        if not self._find_mode and not self.search_query:
            return
        self._find_mode = False
        self._show_matches = False
        self._last_query = ""
        self.search_query = ""
        self._refresh_matches()
        self._refresh_chrome()
        self._sync_footer()

    def _search_cancelled(self) -> None:
        self.search_query = ""
        self._last_query = ""
        self.matches = []
        self._show_matches = False
        self._find_mode = False
        self._close_drawers()
        self.view.refresh_map()
        self._refresh_chrome()

    def _search_order(self) -> list[str]:
        """Every cell a search looks at: the map first, then what waits on the stack."""
        return [node.id for node in self.mm.nodes()] + [
            node.id for node in self._stack_doc().nodes() if node.text.strip()
        ]

    def _refresh_matches(self) -> None:
        query = self.search_query.strip()
        hits = {
            node.id
            for node in [*self.mm.nodes(), *self._stack_doc().nodes()]
            if node.text.strip() and find_all(label(node), query)
        }
        self.matches = [node_id for node_id in self._search_order() if node_id in hits]
        self.view.refresh_map()
        self._refresh_chrome()

    def _jump_to_match(self, *, direction: int = 1, include_current: bool = False) -> None:
        """Select a match from here, wrapping: `direction` 1 forward, -1 back.

        The walk is over whichever document has the keys, so a search inside an open
        stack panel steps through the cuts rather than the map behind them.
        """
        order = self._search_order()
        if not order or not self.matches:
            return
        try:
            start = order.index(self.focus)
        except ValueError:
            start = 0
        first = 0 if include_current else 1
        for step in range(first, len(order) + first):
            candidate = order[(start + step * direction) % len(order)]
            if candidate in self.matches:
                self._show_document_of(candidate)
                self._reveal(candidate)
                return

    def _show_document_of(self, node_id: str) -> None:
        """Bring the document holding a hit into view: the panel for a cut, the map for a cell.

        A search looks in both places, so a walk that crosses them has to cross the
        panel too, or the hit it just found would be off screen.
        """
        on_stack = any(node.id == node_id for node in self._stack_doc().nodes())
        if on_stack != self.stack_open:
            self.action_toggle_stack()

    def _reveal(self, node_id: str) -> None:
        """Open the folds above a match, so that selecting it actually shows it."""
        opened = False
        for node in self.document.path(node_id)[:-1]:
            if node.collapsed:
                node.collapsed = False
                opened = True
        if opened:
            self._mark_dirty()
        self.select(node_id)

    @property
    def spacing(self) -> int:
        """Per-document: it is written to the file, not held in the editor."""
        return self.mm.spacing

    def select(self, node_id: str, *, keep_pan: bool = False) -> None:
        """Move the cursor; a plain move gives up the run and anything picked by hand.

        `keep_pan` is for a press: the reader who panned the picture and then clicked a cell wants
        the picture where they left it. A key says where they want to be, so it centres again.
        """
        if not keep_pan:
            self.view.reset_pan()
        if node_id == self.selected and self.anchor is None and not self.picks:
            return  # a key that could not move it changes nothing on screen
        was = set(self.selected_ids)
        self.anchor = None
        self.picks.clear()
        self.selected = node_id
        self.view.refresh_selection(was, {node_id})

    def pick(self, node_id: str) -> None:
        """Ctrl+click: add a cell to the selection, or take it out of it.

        What is on screen is what the press adds to, whether it came from a click or from a
        keyboard run: a press is one more hand on a set that is already there. The caret goes
        with a cell being added, so the camera follows what the reader just chose; taking a cell
        out leaves the caret where it is, unless that was the cell removed, in which case the
        caret steps into what is left. The root is never picked: it is the map, and it cannot be
        moved or cut.
        """
        was = set(self.selected_ids)
        chosen = set(was)
        if node_id in chosen:
            if len(chosen) == 1:
                return  # the selection would be empty, and a caret is never nowhere
            chosen.discard(node_id)
            if node_id == self.selected:
                self.selected = next(
                    node.id for node in self.document.nodes() if node.id in chosen
                )
        else:
            if node_id == self.document.root.id:
                return  # the root of either picture: the map's, or the stack's invisible one
            chosen.add(node_id)
            self.selected = node_id
        self.anchor = None
        self.hold_selection(chosen)
        self.view.refresh_selection(was, set(self.selected_ids))

    def _push_undo(self, cells: tuple[CellSteps, ...] = ()) -> None:
        """Remember the document as it is, before a change goes into it.

        A step is a whole document, packed, so the history is bounded by steps rather than by the
        session, the way a buffer's history is: the oldest step goes when the `MAX_UNDO`th is
        reached, and ^Z can walk back that far and no further.
        """
        self._undo.append(Step(self._pack(), cells))
        del self._undo[: max(0, len(self._undo) - MAX_UNDO)]
        self._redo.clear()

    def _attach_cell_steps(
        self,
        node_id: str,
        before: tuple[tuple[tuple[str, int], ...], tuple[tuple[str, int], ...]],
    ) -> CellSteps | None:
        """Hang this cell's fine history on the newest step, which is the step the visit makes.

        Nothing is attached when there is no step to hang it on, since an edit that changes no words
        makes no step, and the returned record is completed when the visit ends.
        """
        if not self._undo:
            return None
        cell = CellSteps(cell=node_id, undo_before=before[0], redo_before=before[1])
        step = self._undo[-1]
        self._undo[-1] = Step(step.document, (*step.cells, cell))
        return cell

    def _forget_cell_steps(self, cell: CellSteps | None) -> None:
        """Take a cell's record back off the step holding it: nothing of that visit happened."""
        if cell is None:
            return
        for index in range(len(self._undo) - 1, -1, -1):
            step = self._undo[index]
            if any(entry is cell for entry in step.cells):
                rest = tuple(entry for entry in step.cells if entry is not cell)
                self._undo[index] = Step(step.document, rest)
                return

    def _file_buffer(self, node_id: str, buffer: Buffer) -> None:
        """Keep a cell's fine history after its visit, under the id the cell comes back with.

        A buffer with no steps is nothing to keep: the history of a cell nobody typed in is empty.
        """
        undo, redo = buffer.stacks()
        if not undo and not redo:
            return
        self._filed.pop(node_id, None)
        self._filed[node_id] = buffer

    def _move_cell_histories(self, cells: tuple[CellSteps, ...], *, forward: bool) -> None:
        """Carry the fine histories of cells with the document, so the two agree afterwards.

        A cell may be open, in which case its buffer is the one in hand, or filed when a visit
        ended. Its words come from the document, since a history that described a text the cell is
        not showing would be a history of a place that does not exist.
        """
        for cell in cells:
            buffer = self._buffer if cell.cell == self._edit_id else self._filed.get(cell.cell)
            if buffer is None:
                continue
            undo, redo = cell.forwards() if forward else cell.backwards()
            buffer.set_stacks(undo, redo)
            node = self.document.find(cell.cell)
            if node is not None:
                buffer.text = node.text or ""
                buffer.caret = min(buffer.caret, len(buffer.text))

    def _pack(self) -> bytes:
        """The document as one step of history: packed JSON rather than a tree of dicts.

        Measured on a five hundred cell map: 6.7 KB a step against 142 KB, for 1.1 ms once per
        edit and 4 ms once per ^Z. A step is read back by `_restore` alone, so nothing else in the
        program has to know the difference.
        """
        return zlib.compress(json.dumps(self.mm.to_dict()).encode("utf-8"), 6)

    def _refresh_chrome(self) -> None:
        """Both chrome rows read app state directly, so either can change under
        them: the top bar counts cells, the footer hides ^S under autosave."""
        if not self.is_mounted:
            return
        self.query_one(TopBar).refresh()
        self.query_one(FooterBar).refresh()
        self._place_bars()

    def _place_bars(self) -> None:
        """Put the one-row bars on the row above the bar of keys.

        They are on their own layer, inside a container with no height, so this row is not
        taken from the map: with a tall window it lands on the air above the bar, and on a
        short one it lands on the map's last row, which is the price of not moving anything.
        """
        if not self.is_mounted:
            return
        row = self.size.height - 1
        footer = self.query_one("#footer", FooterBar)
        if footer.display:
            # a bar that had to take two rows pushes the one-row bars up with it
            row -= max(1, footer.rows_needed)
        for selector in ("#ask", "#prompt", "#error"):
            for bar in self.query(selector):
                bar.styles.offset = (0, max(0, row))
        # the notice is as wide as its sentence, so it is centred rather than stretched
        for notice in self.query("#notice"):
            band = min(self.size.width, notice.band)  # type: ignore[attr-defined]
            notice.styles.offset = (max(0, (self.size.width - band) // 2), max(0, row))

    @property
    def needs_manual_save(self) -> bool:
        """True when autosave cannot be trusted to write this buffer, so ^S is the way out.

        A file another instance changed is not one autosave will touch, and the bar says so by
        keeping the save key in view while it holds the reader's work.
        """
        return self.autosave and self.dirty and self._disk_changed()

    def _autosave(self, *, quiet: bool = False) -> bool:
        """Write silently to the current path. False when the write failed, which
        matters to ^X: quitting after a failed autosave would lose the buffer.

        `quiet` is for a caller that has its own sentence to say about the same failure, so the
        reader gets one line rather than two that replace each other.
        """
        if self.path is None:  # a new buffer has nowhere to go yet
            return False
        if self._disk_changed():
            if self.config.hot_reload:
                # a buffer that follows the file has already taken it in, or takes it in now
                self._adopt_from_disk()
                if not self.dirty:
                    return True
            # the file is not the one this buffer has been editing, so a silent write would bury it.
            # Said every time it is tried: the reader is told on each change they make, not once and
            # then left to wonder why the buffer stays modified.
            if not quiet and not self.config.hot_reload:
                self.notify(
                    "autosave failed: the file has been altered by another instance, save it yourself",
                    severity="error",
                    timeout=FAILURE,
                )
            return False
        try:
            self.mm.save(self.path)
        except OSError as exc:
            self.notify(f"could not write {self.path}: {exc}", severity="error", timeout=FAILURE)
            return False
        self.dirty = False
        self.has_file = True
        self._remember_disk()
        self._set_terminal_title()
        self._refresh_chrome()
        return True

    def hold_selection(self, chosen: Iterable[str]) -> None:
        """Keep a set of cells as the selection, one cell being no set at all.

        `picks` is either empty or holds more than one cell: a set of one draws, counts and is
        acted on exactly as the cursor alone is, so it is stored as the cursor alone. Every path
        that fills the selection comes through here, so nothing can leave a set of one behind.
        """
        picked = set(chosen)
        self.picks = picked if len(picked) > 1 else set()

    def _settle_picks(self) -> None:
        """Forget picks whose cells are no longer in the document.

        A cut, a delete or a merge can take the cells a reader picked: an id that names nothing
        would leave the selection holding a cell that cannot be drawn, and an action over the
        picks would take an empty list and do nothing without saying so.
        """
        if self.picks:
            self.picks &= {node.id for node in self.document.nodes()}

    def _mark_dirty(self) -> None:
        self._settle_picks()
        self.dirty = True
        self.revision += 1
        if self.search_query:
            self._refresh_matches()
        self._set_terminal_title()
        self.view.refresh_map()
        self._refresh_chrome()
        if self.autosave:
            self._autosave()  # one write per change, after the screen agrees

    def _remember_disk(self) -> None:
        """Remember what the file holds, so a save that would bury another instance is seen.

        Three things are kept, and each answers a different question: the hash says whether the
        file is still the one this buffer is editing, the stamp says whether reading it again is
        worth the disk, and the packed document is the base a later merge needs.
        """
        self._seen = None
        self._disk_stamp = None
        self._base = self._pack()
        if self.path is None:
            return
        try:
            self._seen = digest(self.path.read_bytes())
            self._disk_stamp = self._file_stamp()
        except OSError:  # no file, or one that cannot be read: nothing to compare against
            self._seen = None
            self._disk_stamp = None

    def _file_stamp(self) -> tuple[int, int] | None:
        """When the file was last written, and how big it is: the cheap half of the watch."""
        if self.path is None:
            return None
        try:
            info = self.path.stat()
        except OSError:
            return None
        return (info.st_mtime_ns, info.st_size)

    def _base_document(self) -> MindMap | None:
        """The document this buffer last saw on disk, or None when it never saw one."""
        if self._base is None:
            return None
        try:
            return MindMap.from_dict(json.loads(zlib.decompress(self._base)), marks=self.mm.marks)
        except (MapFileError, ValueError, zlib.error):  # a step that cannot be read is no base
            return None

    def _content(self) -> dict:
        """The document minus where its reader was: the cursor is view, not content.

        A save writes the cursor as well as the map, so a peer's save moves this file even when
        nothing in the map changed. Comparing the whole document would reload this buffer and take
        its undo history for that; comparing content lets the cursor be copied over quietly.
        """
        return {key: value for key, value in self.mm.to_dict().items() if key != "cursor"}

    def _disk_changed(self) -> bool:
        """Whether the file under this buffer is not the one it last read or wrote.

        A file that went away counts: something else has been at it. A buffer that never had a file
        of its own has nothing to compare, and never asks.
        """
        if self.path is None or self._seen is None:
            return False
        try:
            return digest(self.path.read_bytes()) != self._seen
        except OSError:
            return True

    # -- following the file ---------------------------------------------

    def _watch_disk(self) -> None:
        """One look at the file, for a buffer that follows it.

        Nothing is adopted while a reader is in the middle of something: a document replaced under
        an open prompt, or under a cell being typed into, would take the text away from the caret
        that is in it. The look resumes on the next tick, so the change arrives when they are out.
        """
        if not self.config.hot_reload or self.path is None or self._adopting:
            return
        if self._mode in HOLDING_MODES or self.editing or not self.is_mounted:
            return
        stamp = self._file_stamp()
        now = time.monotonic()
        if stamp is not None and stamp == self._disk_stamp:
            if now - self._hashed_at < HOT_RELOAD_BACKSTOP:
                return
        self._hashed_at = now
        if not self._disk_changed():
            self._disk_stamp = stamp
            return
        self._adopt_from_disk()

    # -- a cell open for typing -----------------------------------------

    def _claim_cell(self, node_id: str) -> None:
        """Say, beside the map, which cell this instance has open.

        Advisory by design: it is written when a cell opens and taken out when it closes, so another
        instance can see the cell is somebody's and stay out of it.

        Written only when `hot_reload` is on, because that is the setting that says this file is
        shared: a buffer that follows nothing is one whose reader has decided the file is theirs to
        work on, and they know not to work on it from two places at once. A lock written for a
        reader who does not expect one would put a directory beside their map for nobody.
        """
        if not self.config.hot_reload or self.path is None or not self.has_file:
            return
        try:
            claims.write(self.path, INSTANCE, node_id)
        except OSError as exc:
            self._say_no_locks(exc)

    def _release_cell(self) -> None:
        """Take this instance's lock out, leaving every other instance's where it is."""
        if self.path is not None:
            claims.release(self.path, INSTANCE)

    def _say_no_locks(self, exc: OSError) -> None:
        """Say once that locks cannot be written, since the next reader will see no lock at all."""
        if self._lock_trouble:
            return
        self._lock_trouble = True
        self.notify(
            f"cannot write a lock beside this map ({exc.strerror or exc}): "
            "other instances will not see which cell is open",
            severity="warning",
            timeout=FAILURE,
        )

    def _claim_holders(self) -> dict[str, str]:
        """Cell -> instance, for every cell another live instance has open.

        Read from the directory beside the map on every ask, never from this buffer: a buffer in the
        middle of a visit stops following the file, so a copy kept here would age a peer's lock while
        that peer was still typing.

        Read whether or not this buffer follows the file. Not writing a lock is a decision about not
        being in the way of anybody; it is no reason to walk into a cell somebody else has open.
        """
        if self.path is None:
            return {}
        return claims.holders(self.path, mine=INSTANCE)

    def _may_open(self, node_id: str) -> bool:
        """Whether this instance may take the cell, when another one has it open.

        The first press is refused and says whose the cell is. A press again within `LOCK_INSIST`
        takes the claim over, because a claim that cannot be taken is a cell nobody can edit after a
        crash on another machine.
        """
        held = self._claim_holders()
        if node_id not in held:
            self._lock_insisted = None
            return True
        now = time.monotonic()
        if (
            self._lock_insisted is not None
            and self._lock_insisted[0] == node_id
            and now - self._lock_insisted[1] <= LOCK_INSIST
        ):
            self._lock_insisted = None
            return True
        self._lock_insisted = (node_id, now)
        who = held[node_id].partition(":")[0] or "another instance"
        self.notify(f"open in {who}; press again to take it", severity="warning", timeout=NOTE)
        return False

    def _adopt_from_disk(self) -> bool:
        """Take the file's version, merging the buffer into it when both sides wrote.

        A clean buffer adopts the file. A buffer with work in it merges: the cells only the file
        changed come from the file, the cells only this buffer changed stay, and a cell both sides
        touched keeps what the reader has in front of them and is named in the notice. The result
        goes back to the file, because a buffer that follows the file and keeps its own changes to
        itself is the fork this setting exists to prevent.
        """
        if self.path is None or self._adopting:
            return False
        self._adopting = True
        try:
            try:
                theirs = MindMap.load(self.path, marks=self.config.marks_default)
            except MapFileError:
                # a writer caught mid-write, or a path that stopped being a map: say nothing and
                # look again on the next tick, since a red line every second is worse than a wait
                return False
            was = self.mm
            if {
                key: value for key, value in theirs.to_dict().items() if key != "cursor"
            } == self._content():
                # only the cursor moved: it is where that reader was, not what the map says
                self.mm.cursor = theirs.cursor
                self._remember_disk()
                return False
            ours_changed = self.dirty
            base = self._base_document() if ours_changed else None
            conflicts: tuple[str, ...] = ()
            taken = 0
            if not ours_changed or base is None:
                merged = theirs
            else:
                result = merge(base, was, theirs)
                merged = mind_map_of(result.document)
                conflicts = result.conflicts
                taken = len(result.taken)
            merged_document = merged.to_dict()
            theirs_document = theirs.to_dict()
            same_on_screen = {
                key: value for key, value in merged_document.items() if key != "cursor"
            } == {key: value for key, value in was.to_dict().items() if key != "cursor"}
            if same_on_screen and merged_document == theirs_document:
                # the file said exactly what the buffer already had: nothing to redraw, nothing to
                # say, and the hash remembers it so the next look is cheap
                self._remember_disk()
                return False
            # one step back, and no older one: the buffer as it stood before the file was followed
            step = Step(self._pack(), ())
            self.mm = merged
            self._undo = [step]
            self._redo.clear()
            self._filed.clear()
            if not same_on_screen:
                self._keep_cursor(was)
            if self.stack_open:
                self._stay_in_the_stack(was)
            self.mm.cursor = self.selected
            # the buffer is in step with the file only when the merge is what the file holds; when
            # ours won anywhere, the merged document is the one that has to go back
            self.dirty = merged_document != theirs_document
            self.revision += 1
            self._remember_disk()
            self._set_terminal_title()
            self._refresh_chrome()
            self.view.refresh_map()
            name = clean(self.path.name)
            if not self.dirty:
                self.notify(f"reloaded {name} from disk", timeout=NOTE)
                return True
            if conflicts:
                self.notify(
                    f"{conflicts_word(len(conflicts))} changed on both sides, kept yours; "
                    f"the rest came from {name}",
                    severity="warning",
                    timeout=FAILURE,
                )
            elif taken:
                self.notify(f"merged {taken} cells from {name}", timeout=NOTE)
            else:
                self.notify(f"merged your changes into {name}", timeout=NOTE)
            self._write(self.path, quiet=True)
            return True
        finally:
            self._adopting = False

    def _stay_in_the_stack(self, was: MindMap) -> None:
        """A reload does not take the reader out of the panel.

        The panel is a place they went on purpose and are still reading, so the reload leaves them
        there: the cursor keeps its cell when that survived, takes the cell that now stands where it
        stood when it did not, and the panel closes only when the stack itself is empty and there is
        nothing left to show.
        """
        entries = self._stack_entries()
        if not entries:
            self._stack_open = False
            self.selected = self.mm.root.id
            return
        shown = [node.id for entry in entries for node in entry.walk()]
        if self.selected in shown:
            return
        before = [node.id for entry in was.cut_stack for node in entry.walk()]
        index = before.index(self.selected) if self.selected in before else 0
        self.selected = shown[min(index, len(shown) - 1)]

    def _keep_cursor(self, was: MindMap) -> None:
        """The cursor stays on its cell, or climbs to the nearest ancestor that survived.

        A cell the other side deleted takes its id with it, so the chain the cursor came down is
        the only thing that can place it: the deepest ancestor still in the document wins.
        """
        here = self.selected

        def present(node_id: str) -> bool:
            return self.mm.find(node_id) is not None or any(
                node.id == node_id for entry in self.mm.cut_stack for node in entry.walk()
            )

        for node in reversed(was.path(here)):
            if present(node.id):
                self.selected = node.id
                return
        self.selected = self.mm.root.id

    def _write(self, path: Path, *, quiet: bool = False) -> bool:
        """Write the map, refusing to bury a file that is not one.

        `quiet` is for a write the reader did not ask for, which is the write-back after a merge:
        the notice for that already says what happened to their buffer.
        """
        if path.exists() and path.is_file():
            reason = _not_a_map(path)
            if reason is not None:
                self.notify(
                    f"{clean(path.name)} {reason}; write somewhere else",
                    severity="error",
                    timeout=FAILURE,
                )
                return False
        # the file remembers where the cursor was, so opening it returns there
        self.mm.cursor = self.selected
        try:
            self.mm.save(path)
        except (OSError, ValueError) as exc:
            # ValueError is a path the filesystem cannot even look at: a NUL in a name, which
            # the paste handler no longer makes, and anything else this build has not met
            self.notify(f"could not write {clean(str(path))}: {exc}", severity="error", timeout=FAILURE)
            return False
        self.path = path
        self.has_file = True
        self.dirty = False
        self._remember_disk()
        self._set_terminal_title()
        self._refresh_chrome()
        if self.show_properties:
            # the overlay is painted by the map, not by the chrome, and a save changes three of its
            # lines: the state, the size and the moment the file was written
            self.view.refresh_map()
        if not quiet:
            self.notify(f"wrote {self.mm.count()} nodes to {clean(path.name)}", timeout=NOTE)
        return True

    def _ask_where_to_write(self, *, then_quit: bool = False) -> None:
        self._write_then_quit = then_quit
        offered, caret = self._write_offer()
        self._show_prompt(
            "write",
            "File name to write: ",
            offered,
            cursor=caret,
            submit=self._write_submitted,
            cancel=self._close_drawers,
        )

    def _write_offer(self) -> tuple[str, int]:
        """What the write prompt offers, and where the caret sits.

        The name comes with the map suffix already on it and the caret just before it, so
        the first keystroke edits the name and the suffix stays put.
        """
        name = str(self.path) if self.path is not None else SUFFIX
        if name.endswith(SUFFIX):
            return name, len(name) - len(SUFFIX)
        # a name with no suffix of its own gets one; an existing file of any other kind
        # is left exactly as the reader named it
        if Path(name).suffix:
            return name, len(name)
        return f"{name}{SUFFIX}", len(name)

    def _write_submitted(self, value: str) -> None:
        self._close_drawers()
        if not value.strip() or Path(value.strip()).name in ("", SUFFIX):
            self.notify("name the file, then the suffix follows it", severity="warning", timeout=NOTE)
            return
        target = Path(value).expanduser()
        if target.is_dir():
            self.notify(f"{target} is a directory", severity="error", timeout=FAILURE)
            return
        if self._would_bury(target):
            self._ask_overwrite(target)
            return
        self._finish_write(target)

    def _same_map(self, first: Path, second: Path) -> bool:
        """Whether two paths name one file, taking a link at its word rather than its name."""
        try:
            return first.expanduser().resolve() == second.expanduser().resolve()
        except OSError:  # a path that cannot be resolved is not one of ours
            return False

    def _would_bury(self, target: Path) -> bool:
        """Whether writing here would replace a map that is not the one being edited.

        A file that is not a map is not a question but a refusal, and that lives in `_write`;
        saving a map over its own file is what ^S is for and never asks.
        """
        # a buffer with no file of its own cannot be saving over itself, so it asks too
        if self.path is not None and self._same_map(target, self.path):
            return False
        if not target.is_file() or _not_a_map(target) is not None:
            return False
        return True

    def _ask_overwrite(self, target: Path) -> None:
        """A map is the most valuable file in reach, so replacing one is a question."""
        self._pending_write = target
        self._ask_words = ("overwrite", "cancel")
        self._ask_cancel = None  # nothing written either way
        self._mode = "ask"
        self._hide_drawers(AskBar)
        self.query_one(AskBar).ask(f"overwrite {clean(target.name)}?", self._overwrite_answered)
        self._sync_footer()

    def _overwrite_answered(self, choice: str | None) -> None:
        target, self._pending_write = self._pending_write, None
        self._close_drawers()
        if target is None:
            return
        if choice != "yes":
            # nothing was written, so the buffer stays dirty and a later ^S still offers it
            self._write_then_quit = False
            self.notify("nothing written", severity="warning", timeout=NOTE)
            return
        self._finish_write(target)

    def _ask_stale(self) -> None:
        """The file under this buffer changed while it was open, so writing would bury that."""
        self._ask_words = ("overwrite", "cancel")
        self._ask_cancel = None  # nothing written either way
        self._mode = "ask"
        self._hide_drawers(AskBar)
        name = clean(self.path.name) if self.path is not None else "the file"
        self.query_one(AskBar).ask(f"{name} has changed on disk: overwrite it?", self._stale_answered)
        self._sync_footer()

    def _stale_answered(self, choice: str | None) -> None:
        self._close_drawers()
        if choice != "yes" or self.path is None:
            # the buffer stays dirty, so a later ^S asks again rather than losing the work quietly
            self._write_then_quit = False
            self.notify("nothing written", severity="warning", timeout=NOTE)
            return
        self._finish_write(self.path)

    def _finish_write(self, target: Path) -> None:
        if self._write(target) and self._write_then_quit:
            self._leave()

    def _drawn(self, node_id: str) -> bool:
        """Whether the pane in front draws this cell.

        With the panel open that pane is the stack, so a map cell is not where the cursor can be
        seen; with it shut the map is, and a cell that only the stack holds is invisible there. An
        undo that leaves the cursor on a cell no pane draws hides it, and every key after that acts
        on something the reader cannot see.
        """
        if self.stack_open:
            return any(node.id == node_id for entry in self.mm.cut_stack for node in entry.walk())
        return self.mm.find(node_id) is not None

    def _cursor_home(self) -> None:
        """Put the cursor on a cell the pane in front holds, whatever just happened.

        One cursor serves two documents, and undo, a reload, a cut, a paste or a delete can move or
        remove the cell it stands on. So every path that changes either document ends here: the
        panel closes itself when its stack is empty, the cursor is taken when it has none, and it is
        the map's root when even that is gone. Nothing leaves without the cursor somewhere real.
        """
        if self.stack_open:
            if not self._stack_entries():
                self._close_stack()  # nothing left to show: the map, and its cursor
                return
            held = {node.id for entry in self.mm.cut_stack for node in entry.walk()}
            if self.selected not in held:
                self.selected, self.anchor = self._stack_entries()[0].id, None
                self.picks.clear()
            return
        if self.selected is None or self.mm.find(self.selected) is None:
            self.selected, self.anchor = self.mm.root.id, None
            self.picks.clear()

    def _restore(self, step: Step, *, forward: bool) -> None:
        was = self.mm
        try:
            self.mm = MindMap.from_dict(
                json.loads(zlib.decompress(step.document)), marks=self.mm.marks
            )
        except MapFileError as exc:  # only reachable if a snapshot were corrupt
            self.notify(f"cannot restore that state: {exc}", severity="error", timeout=FAILURE)
            return
        # the cursor goes to the cell the change touched, which the new document works out by
        # comparing itself with the one it replaced
        landing = self.mm.landing_from(was)
        if landing is not None and self._drawn(landing):
            self.selected = landing
        elif not self._drawn(self.selected):
            # the cursor was on something no pane draws any more: the map's root is always drawn
            self.selected = self.mm.root.id
        # the anchor and the picks belong to the document we just replaced
        self.anchor = None
        self.picks.clear()
        # and the cell it stands on has to survive somewhere, in whichever document is in front
        self._cursor_home()
        self._move_cell_histories(step.cells, forward=forward)
        self._mark_dirty()

    # -- inline editing -------------------------------------------------

    @property
    def editing(self) -> bool:
        return self._edit_id is not None

    def _caret_should_show(self, now: float) -> bool:
        """Whether the caret is lit `now` seconds after it last moved.

        Solid while the cell is being typed in, then one half-second on, one off, for as long as it
        sits. Worked out from the clock rather than remembered as a phase, so a keypress restarts the
        cycle exactly where the eye expects it: solid, immediately.
        """
        if not self.config.blink_cursor:
            return True
        still = now - self._caret_moved_at
        if still < CARET_IDLE:
            return True
        return int((still - CARET_IDLE) // CARET_BLINK) % 2 == 0

    def on_unmount(self) -> None:
        if self._blink_timer is not None:
            self._blink_timer.stop()
        if self._watcher is not None:
            self._watcher.stop()

    def _beat_claim(self, now: float) -> None:
        """Say the lock is still this instance's while the cell stays open.

        A timestamp rather than a keystroke: the beat is a touch on our own small file, so it costs a
        keystroke nothing and gives a reader on another machine something to judge.
        """
        cell = self._edit_id
        if cell is None or self.path is None:
            return
        self._beat_at = now
        try:
            claims.beat(self.path, INSTANCE, cell)
        except OSError as exc:
            self._say_no_locks(exc)

    def _blink_lock(self, now: float) -> None:
        """Keep the claim read for the picture, and blink the lock it wears.

        The claim is looked at once a second rather than every tick, because reading it asks whether
        the other instance is still alive, and the lock blinks at `LOCK_BLINK` from the clock rather
        than from a counter.
        """
        if not self.is_mounted:
            return
        if self.editing and self.config.hot_reload and self.path is not None:
            if now - self._beat_at >= claims.BEAT:
                self._beat_claim(now)
        if now - self._claim_read_at >= 1.0:
            self._claim_read_at = now
            was = self._lock_cells
            self._lock_cells = frozenset(self._claim_holders())
            if self._lock_cells != was:
                if self._lock_cells and not was:
                    # it arrives lit and blinks from there: a lock that spends its first half-second
                    # dark reads as a cell that has nobody in it
                    self._lock_since = now
                try:
                    self.view.refresh_map()
                except NoMatches:
                    return
        want = bool(self._lock_cells) and (now - self._lock_since) // LOCK_BLINK % 2 == 0
        if want != self.lock_visible:
            self.lock_visible = want
            try:
                self.view.refresh_lock()
            except NoMatches:
                return

    @property
    def locked_cells(self) -> frozenset[str]:
        """The cells other instances have open, which wear the lock while they do."""
        return self._lock_cells

    def _blink_caret(self) -> None:
        """The timer's tick: turn the caret over if the half it is in has changed.

        The lock is looked at first and without a cell of our own: it says what another instance is
        doing, which is exactly the state in which this one is not editing anything.
        """
        now = time.monotonic()
        self._blink_lock(now)
        if not self.editing or not self.is_mounted:
            return
        try:
            view = self.view
        except NoMatches:
            return  # the screen is coming down under the timer
        want = self._caret_should_show(now)
        if want != view.caret_visible:
            view.caret_visible = want
            view.refresh_caret()

    def _caret_moved(self) -> None:
        """A key moved the caret or typed into the cell: light it and start the wait again."""
        self._caret_moved_at = time.monotonic()
        if not self.view.caret_visible:
            self.view.caret_visible = True
            self.view.refresh_caret()

    def _live_node(self, node_id: str) -> Node | None:
        """A cell by id: from the map, or from the stack when that has the keys."""
        if self.stack_open:
            found = self._stack_doc().find(node_id)
            if found is not None:
                return found
        return self.mm.find(node_id)


    def refresh_footer(self) -> None:
        """Set the bar of keys again: a drawer may have changed what it can offer."""
        self._sync_footer()

    def _sync_footer(self) -> None:
        """The bar never leaves; it swaps to the keys of whatever has them now."""
        footer = self.query_one("#footer", FooterBar)
        footer.fit()
        mode = self._mode
        # help answers every key and pins nothing: its own hints get the whole bar
        footer.pinned = mode != "help"
        if mode in ("keys", "edit") and self._find_mode and not self.editing:
            footer.mode = "custom"
            footer.custom = find_chunks(
                self.keymap.get("next_match", ""), self.keymap.get("previous_match", "")
            )
        elif mode in ("keys", "edit"):
            if self.editing:
                footer.mode = "edit"
            elif self.stack_open:
                footer.mode = "stack"
            else:
                footer.mode = "keys"
        elif mode == "search":
            footer.mode = "search"
        elif mode in ("write", "marks", "justify"):
            footer.mode = "custom"
            footer.custom = prompt_chunks(
                "save" if mode == "marks" else mode,
                self.input_keymap.get("undo", ""),
                self.input_keymap.get("redo", ""),
            )
        elif mode == "ask":
            footer.mode = "custom"
            footer.custom = ask_chunks(*self._ask_words, cancel=self._ask_cancel)
        elif mode == "error":
            footer.mode = "custom"
            footer.custom = error_chunks()
        else:  # help
            footer.mode = "custom"
            panel = self.query_one(PanelBar)
            footer.custom = help_chunks(panel.scrollable, panel.wide)
        # hidden by preference while the map, the stack panel or a cell has the keys;
        # it comes back for a drawer, because a drawer's keys are named in the bar
        hiding = self.config.hide_footer and self._mode in ("keys", "edit")
        footer.display = not hiding
        footer.refresh()
        self._place_bars()  # the bars sit above the footer, wherever that row now is

    # -- the drawers themselves ------------------------------------------

    def _leave_refused_file(self) -> None:
        """A file that could not be read is left behind, not opened."""
        self.exit()

    def _show_error(self, message: str, on_ack) -> None:
        """Refuse and explain: one line, red, and nothing to do but acknowledge it."""
        self._mode = "error"
        self._error_ack = on_ack
        self._hide_drawers(ErrorBar)
        self.query_one(ErrorBar).show(message)
        self._sync_footer()
        self._refresh_chrome()

    def _hide_drawers(self, *keep: type) -> None:
        """Only one drawer is ever on screen: they share the bottom lines."""
        for drawer in (PromptBar, AskBar, PanelBar, ErrorBar):
            if drawer not in keep:
                self.query_one(drawer).close()
        # a question outranks a notice: it needs the line, so what just happened goes
        self.query_one(NoticeBar).close()

    def _show_prompt(
        self,
        mode: str,
        label: str,
        value: str = "",
        *,
        cursor: int | None = None,
        preselect: bool = False,
        recall: list[str] | None = None,
        change=None,
        submit,
        cancel,
    ) -> None:
        self._mode = mode
        self._hide_drawers(PromptBar)
        # the cell's frame steps aside while a prompt has the keys, so the map redraws
        self.view.refresh()
        self.query_one(PromptBar).ask(
            label,
            value,
            cursor=cursor,
            preselect=preselect,
            recall=recall,
            submit=submit,
            cancel=cancel,
            change=change,
        )
        self._sync_footer()
        self._refresh_chrome()

    def _close_drawers(self) -> None:
        """Put the drawers away and give the keys back — to the cell being typed
        into, or to the map."""
        for drawer in (PromptBar, AskBar, PanelBar):
            self.query_one(drawer).close()
        self._mode = "keys"
        self._error_ack = None
        # the line the question borrowed goes back to what was standing on it
        self.query_one(NoticeBar).restore()
        # the map comes back with the keys, unless there is no map to show at all
        self.view.display = self.load_error is None
        self._sync_footer()
        self.view.focus()
        self.view.refresh()
        self._refresh_chrome()


    # -- justify ---------------------------------------------------------------


    # -- editing actions ------------------------------------------------


    @property
    def document(self) -> MindMap:
        """The tree the keys are in.

        The stack panel is an ordinary MindMap built over the same Node objects, so
        everything below can work on `self.document` and mean the right thing in
        both places: editing, marks, folds, justify, new cells.
        """
        return self._stack_doc() if self.stack_open else self.mm

    @property
    def focus(self) -> str:
        """The cell the keys are on, in whichever document has them."""
        return self.selected


    def action_help(self) -> None:
        """? — every key and option, with a line of explanation."""
        self._mode = "help"
        self._hide_drawers(PanelBar)
        # the help is a page, not an overlay: a map half-visible behind a wall of text
        # competes with what is being read, and nothing about it can be acted on while
        # any key closes the page
        self.view.display = False
        self.query_one(PanelBar).show(lambda width: help_text(self, width), self._help_key)
        self._sync_footer()

    def _help_key(self, key: str) -> None:
        """Scroll the help, a screen or a step at a time; any other key closes it.

        The side keys scroll across only when the page is wider than the window: a key that does
        nothing in the common case is a key the reader has to remember is not the way out.
        """
        panel = self.query_one(PanelBar)
        step = 8
        if key in ("pagedown", "ctrl+f"):
            panel.scroll_by(panel.rows)
        elif key == "pageup":
            panel.scroll_by(-panel.rows)
        elif key in ("down", "j"):
            panel.scroll_by(1)
        elif key in ("up", "k"):
            panel.scroll_by(-1)
        elif key in ("right", "l") and panel.wide:
            panel.scroll_across(step)
        elif key in ("left", "h") and panel.wide:
            panel.scroll_across(-step)
        elif key == "end":
            panel.jump_to("bottom")
        elif key == "home":
            panel.jump_to("top")
        else:
            self._close_drawers()

    def action_settings(self) -> None:
        """`.` — the editor's settings, in your editor: the config file itself."""
        self.open_config()

    def _ask_to_save(self) -> None:
        self._ask_words = ("save", "discard")
        self._ask_cancel = "cancel"
        self._mode = "ask"
        self._hide_drawers(AskBar)
        self.query_one(AskBar).ask("Save modified buffer?", self._save_answered)
        self._sync_footer()

    # -- movement -------------------------------------------------------


    # -- history and files ----------------------------------------------

    def action_undo(self) -> None:
        if not self._undo:
            self.notify("nothing to undo", severity="warning", timeout=QUICK)
            return
        step = self._undo.pop()
        # what a redo puts back is where we are now, carrying the same cell records read forwards
        self._redo.append(Step(self._pack(), step.cells))
        self._restore(step, forward=False)

    def action_redo(self) -> None:
        if not self._redo:
            self.notify("nothing to redo", severity="warning", timeout=QUICK)
            return
        step = self._redo.pop()
        self._undo.append(Step(self._pack(), step.cells))
        self._restore(step, forward=True)

    def action_save(self) -> None:
        """^S — write straight back to the current file. A new buffer has no file
        yet, so it asks for one, the way nano does."""
        if self.path is None:
            self._ask_where_to_write()
            return
        if self._disk_changed():
            if self.config.hot_reload:
                # following the file leaves nothing to ask: merge with it, then write
                self._adopt_from_disk()
                return
            self._ask_stale()
            return
        self._write(self.path)

    def action_write(self) -> None:
        """^O — nano's Write Out: always asks which file to write."""
        self._ask_where_to_write()

    async def action_quit(self) -> None:
        """^X — nano's Exit: never throw away a modified buffer silently."""
        if self.autosave and self.path is not None:
            if self.dirty and not self._autosave(quiet=True):
                # autosave could not write, so the reader is asked rather than held here: the
                # question, then the overwrite question, then the way out
                self._ask_to_save()
                return
            self._leave()
            return
        if not self.dirty:
            self._leave()
            return

        self._ask_to_save()

    def _leave(self) -> None:
        """Go: the lock is taken out here, where leaving cannot be called off any more.

        Releasing it any earlier would take the cell out of reach of a peer for an exit the reader
        may still cancel, and the cell would sit open there while this one went on typing in it.
        """
        self._release_cell()
        self.exit()

    def _save_answered(self, choice: str | None) -> None:
        self._close_drawers()
        if choice == "no":
            self._leave()
        elif choice == "yes":
            if self.path is not None and self._disk_changed():
                # the file under the buffer belongs to someone else now, so the overwrite is its own
                # question, asked after the save and before the exit
                self._write_then_quit = True
                self._ask_stale()
                return
            self._ask_where_to_write(then_quit=True)


class _Help(argparse.HelpFormatter):
    """Wrap the option help as argparse does, and leave an example's line breaks alone."""

    def _fill_text(self, text: str, width: int, indent: str) -> str:
        filled: list[str] = []
        for paragraph in text.split("\n\n"):
            lines = paragraph.splitlines()
            if any(line.startswith("  ") for line in lines):
                # an indented line is a command: break it and the reader cannot copy it
                filled.append("\n".join(indent + line for line in lines))
            else:
                filled.append(argparse.HelpFormatter._fill_text(self, paragraph, width, indent))
        return "\n\n".join(filled)


def refused(message: str) -> None:
    """A refusal on stderr: `spoider: ERROR: …`, the word red where a terminal can show it.

    `ERROR` in capitals so the eye lands on it before the sentence; the colour is the terminal's
    own red, and both are dropped when stderr is not a terminal or `NO_COLOR` is set, the way the
    install plan's colours are. It is stderr that decides, not stdout: a refusal is read by the
    shell and by a log.
    """
    word = "ERROR"
    if sys.stderr.isatty() and not os.environ.get("NO_COLOR"):
        word = f"\033[31m{word}\033[39m"
    print(f"spoider: {word}: {message}", file=sys.stderr)


class RefusingParser(argparse.ArgumentParser):
    """argparse, with its own refusals printed the way every other refusal is.

    argparse writes `prog: error: message`; a reader who has learnt that this program says
    `spoider: ERROR: what you typed`, with the reason after it, should not meet a second shape
    for the same kind of sentence.
    """

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        refused(message)
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> None:
    parser = RefusingParser(
        prog="spoider",
        description="TUI mind map editor: one map, one bar of keys, your terminal's colours.",
        epilog=(
            "EXAMPLES\n"
            "  spoider notes.spoider --export svg -o notes.svg\n"
            "  spoider notes.spoider --export svg -o notes.svg --palette ink "
            '--font "JetBrainsMono Nerd Font"\n'
            "  spoider notes.spoider --export markdown -o notes.md\n"
            "  spoider notes.spoider --export text -o notes.txt\n"
            "  spoider notes.spoider --export mermaid -o notes.mmd\n"
            "  spoider notes.spoider --export markdown > notes.md\n"
            "\n"
            "SCRIPTING A MAP\n"
            "  spoider notes.spoider --print\n"
            "  spoider notes.spoider --print 9f2c1a8b\n"
            '  spoider notes.spoider --add-child-to 9f2c1a8b --text "new idea" --set-id idea-1\n'
            '  spoider notes.spoider --add-to-cut-stack --text "parked" --set-id parked-1\n'
            '  spoider notes.spoider --edit 9f2c1a8b --text "renamed"\n'
            "  spoider notes.spoider --edit 9f2c1a8b --mark 📌 --collapsed true\n"
            "  spoider notes.spoider --edit 9f2c1a8b --justify 24"
        ),
        formatter_class=_Help,
    )
    parser.add_argument(
        "path",
        nargs="?",
        help="map file to open; without one, spoider starts a new buffer",
    )
    parser.add_argument(
        "-d",
        "--demo",
        action="store_true",
        help="start with the manual as a map instead of an empty buffer",
    )

    opening = parser.add_argument_group("opening a map at a cell")
    opening.add_argument(
        "--cursor",
        default=None,
        metavar="ADDRESS|ID",
        help="open the map with the cursor on this cell: 0 is the root, 9 the ninth child, "
        "7.4.9 a path down, s2 or s2.1 a cell on the cut stack, or the id of a cell; a name "
        "that spells no cell exits 2",
    )

    reading = parser.add_argument_group("reading a map without opening it")
    reading.add_argument(
        "--print",
        dest="print_cell",
        default=None,
        nargs="?",
        const="",
        metavar="ADDRESS|ID",
        help="print the map as JSON and exit: the whole map when no cell is named, or when the "
        "root is; that cell and everything under it otherwise; every cell carries its id, its text "
        "and its mark, the text with the line breaks its width forced joined and the ones it meant "
        "kept, and the whole map carries the cut stack, which tells a document print from a cell "
        "print",
    )

    editing = parser.add_argument_group("editing a map without opening it")
    editing.add_argument(
        "--add-child-to",
        dest="add_child_to",
        default=None,
        metavar="ADDRESS|ID",
        help="add a cell under this one as its last child, print its id and exit",
    )
    editing.add_argument(
        "--add-to-cut-stack",
        dest="add_stack",
        action="store_true",
        help="add a cell on top of the cut stack, print its id and exit",
    )
    editing.add_argument(
        "--edit",
        dest="edit_cell",
        default=None,
        metavar="ADDRESS|ID",
        help="change a cell where it is, print its id and exit",
    )
    editing.add_argument(
        "--set-id",
        dest="set_id",
        default=None,
        metavar="ID",
        help="the id a new cell wears; one is made when this is left out",
    )
    editing.add_argument(
        "--text",
        default=None,
        metavar="TEXT",
        help="what the cell says; an empty value clears it, leaving it out keeps what is there",
    )
    editing.add_argument(
        "--mark",
        default=None,
        metavar="MARK",
        help="the mark the cell wears; an empty value clears it",
    )
    editing.add_argument(
        "--collapsed",
        default=None,
        metavar="true|false",
        help="whether the cell is folded: true or 1, false or 0; false when left out",
    )
    editing.add_argument(
        "--justify",
        default=None,
        metavar="WIDTH",
        help="reflow the cell's text to this width, 10 to 400, adding or removing line breaks "
        "the way ^J does; the map's own width is left alone",
    )

    exporting = parser.add_argument_group("exporting a map")
    exporting.add_argument(
        "--export",
        default=None,
        choices=EXPORT_FORMATS,
        metavar="FORMAT",
        help="write the map in this format, then exit: "
        f"{', '.join(EXPORT_FORMATS)}",
    )
    exporting.add_argument(
        "-o",
        "--output",
        default=None,
        metavar="PATH",
        help="where to write it; required with --export",
    )
    exporting.add_argument(
        "--palette",
        default=None,
        nargs="?",
        const="",
        metavar="NAME",
        help="paper, coloured-paper, coloured-ink or ink; paper without it; a bare --palette "
        "lists them; svg only",
    )
    exporting.add_argument(
        "--font",
        default=None,
        nargs="?",
        const="",
        metavar="NAME",
        help="a monospace family, by slug or by name; the one that ships with spoider without "
        "it; a bare --font lists the ones this machine can draw with; svg only",
    )
    exporting.add_argument(
        "--no-stack",
        action="store_true",
        help="leave the cut stack out of the file",
    )
    exporting.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="write over the file at -o if it is already there",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"spoider {version_string()}",
        help="print the version and exit",
    )
    parser.add_argument(
        "--install-desktop",
        action="store_true",
        help="register .spoider files with the desktop, then exit",
    )
    args = parser.parse_args(argv)
    if args.cursor is not None and not args.cursor.strip():
        parser.error(
            "missing argument; --cursor needs a cell: 0 for the root, ADDRESS for a path "
            "(example: --cursor 7.4.9), or a cell ID"
        )
    verbs = [args.add_child_to is not None, args.add_stack, args.edit_cell is not None]
    editing_asked = any(verbs)
    if sum(verbs) > 1:
        parser.error(
            "incompatible arguments; only one of --add-child-to, --add-to-cut-stack or --edit "
            "is allowed at a time"
        )
    knobs = (
        ("--set-id", args.set_id),
        ("--text", args.text),
        ("--mark", args.mark),
        ("--collapsed", args.collapsed),
        ("--justify", args.justify),
    )
    named = [name for name, value in knobs if value is not None]
    if named and not editing_asked:
        verb = "belongs" if len(named) == 1 else "belong"
        parser.error(
            f"incomplete arguments; {', '.join(named)} {verb} to an edit: "
            "name --add-child-to, --add-to-cut-stack or --edit"
        )
    if args.set_id is not None and args.edit_cell is not None:
        parser.error(
            "incompatible arguments; --set-id names a new cell; it goes with --add-child-to or "
            "--add-to-cut-stack"
        )
    if editing_asked and args.print_cell is not None:
        parser.error("incompatible arguments; choose --print or --edit, not both")
    if (editing_asked or args.print_cell is not None) and args.export:
        parser.error("incompatible arguments; choose only one of --print, --edit or --export")
    if editing_asked or args.print_cell is not None:
        if args.demo:
            parser.error("file not specified; --print and --edit work on a map file: no --demo")
        if args.cursor is not None:
            parser.error(
                "incompatible arguments; --cursor opens the map; it does not go with --print or "
                "--edit"
            )
    if args.output is not None and not args.export:
        parser.error(
            "incompatible arguments; -o/--output names where a map is written; use it with "
            "--export"
        )
    if args.export and args.output is None and args.export not in TEXT_FORMATS:
        parser.error(
            f"destination for {args.export} is missing; name the destination with -o/--output PATH"
        )
    if args.install_desktop:
        # the desktop and nothing else: the settings file is the editor's business, and a
        # registration that mentioned it would be asking about a file it has no use for
        print("\n".join(desktop_plan()[0]))
        raise SystemExit(install_desktop())
    path = Path(args.path).expanduser() if args.path else None
    if args.print_cell is not None or editing_asked:
        from .commands import (
            CommandError,
            add_child,
            add_to_cut_stack,
            edit,
        )
        from .commands import (
            document as printed,
        )

        if path is None:
            parser.error("file not specified; --print and --edit need a file to read")
        try:
            before = digest(path.read_bytes())
            map_ = MindMap.load(path)
        except MapFileError as exc:
            refused(str(exc))
            raise SystemExit(2) from None
        except OSError as exc:
            refused(f"cannot read {path}: {exc.strerror or exc}")
            raise SystemExit(2) from None
        try:
            if args.print_cell is not None:
                print(
                    json.dumps(printed(map_, args.print_cell or None), ensure_ascii=False, indent=2)
                )
                raise SystemExit(0)
            if args.add_child_to is not None:
                made = add_child(
                    map_,
                    args.add_child_to,
                    set_id=args.set_id,
                    text=args.text,
                    mark=args.mark,
                    collapsed=args.collapsed,
                    justify=args.justify,
                )
            elif args.add_stack:
                made = add_to_cut_stack(
                    map_,
                    set_id=args.set_id,
                    text=args.text,
                    mark=args.mark,
                    collapsed=args.collapsed,
                    justify=args.justify,
                )
            else:
                assert args.edit_cell is not None  # one of the three verbs was named
                made = edit(
                    map_,
                    args.edit_cell,
                    path=path,
                    text=args.text,
                    mark=args.mark,
                    collapsed=args.collapsed,
                    justify=args.justify,
                )
            if digest(path.read_bytes()) != before:
                # another script, or the editor, wrote between the read and this line: its work is
                # newer than the change this verb would make, so nothing is written
                raise CommandError(
                    "file changed; the map changed while this was being written, so nothing "
                    "was saved"
                )
            map_.save(path)
        except CommandError as exc:
            refused(str(exc))
            raise SystemExit(2) from None
        except OSError as exc:
            refused(f"cannot write {path}: {exc.strerror or exc}")
            raise SystemExit(2) from None
        print(made.id)
        raise SystemExit(0)
    if args.export:
        from .formats import ExportError

        # a document has no colours and no face; naming them would only mislead, so the flag is
        # named back rather than dropped: the reader typed something the format cannot hold
        named_flags = [
            flag
            for flag, given in (("--palette", args.palette), ("--font", args.font))
            if given is not None
        ]
        if args.export in TEXT_FORMATS and named_flags:
            flags = " and ".join(named_flags)
            parser.error(
                f"incompatible arguments; {flags} "
                f"flag{'s' if len(named_flags) > 1 else ''} not allowed for {args.export}"
            )
        if path is None:
            parser.error("file not specified; --export needs a file to read")
        if args.output is None:
            # a document piped somewhere: what it holds goes to stderr, so a pipe stays the
            # document and nothing else
            from .outline import document_of

            body, summary = document_of(path, form=args.export, with_stack=not args.no_stack)
            sys.stdout.write(body)
            sys.stdout.flush()
            print(f"spoider: {summary}", file=sys.stderr)
            raise SystemExit(0)
        target = Path(args.output).expanduser()
        try:
            if args.export == "svg":
                from .svg import export_map

                written, sheet = export_map(
                    path,
                    output=target,
                    palette_name=args.palette,
                    font_name=args.font,
                    with_stack=not args.no_stack,
                    overwrite=args.force,
                )
                caption = sheet.caption
            else:
                from .outline import export_document

                written, caption = export_document(
                    path,
                    form=args.export,
                    output=target,
                    overwrite=args.force,
                    with_stack=not args.no_stack,
                )
        except ExportError as exc:
            refused(str(exc))
            raise SystemExit(2) from None
        except OSError as exc:
            where = exc.filename or args.output
            refused(f"cannot write {where}: {exc.strerror or exc}")
            raise SystemExit(2) from None
        print(f"wrote {written} ({caption})")
        raise SystemExit(0)
    # before the editor reads it: a file from an older build is brought to this one's shape, and
    # says so, while the terminal is still a terminal
    migration = migrate()
    if migration is not None:
        print(f"spoider: {migration.said()}: {default_config_path()}")
    try:
        app = SpoiderApp(
            path, demo=args.demo, cursor=args.cursor, migration=migration
        )
    except UnknownCell as exc:
        # a program that launched this map asked for a cell that is not there; say so
        # on stderr and leave with a code it can test
        print(f"spoider: {exc}", file=sys.stderr)
        raise SystemExit(2) from None
    # a file this run has just rewritten is not one to ask about replacing
    ask_desktop(app.config, app.config_path, replace_asked=migration is None)
    app.run(mouse=app.config.mouse_enabled)
    if app.load_error is not None:
        # a program that launched this map gets a code it can test, as with a bad --id
        raise SystemExit(2)


if __name__ == "__main__":
    main()
