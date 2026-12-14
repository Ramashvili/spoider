"""The canvas widget: lays out, draws, and hit-tests the mind map."""

from __future__ import annotations

import time
from bisect import bisect_left
from dataclasses import dataclass
from math import copysign
from typing import TYPE_CHECKING, cast

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.geometry import Region
from textual.strip import Strip
from textual.timer import Timer
from textual.widget import Widget

from .chrome import DIVIDER
from .layout import PAD, Layout, Placed, box_height, caret_pos, compute, index_at, mark_cells
from .properties import sections
from .render import (
    CHILD_WALL,
    DEPTH_COLORS,
    LINK_COLOR,
    STACK_START,
    Grid,
    build_grid,
    cache_window,
    caret_cell,
    caret_style,
    paint_box,
    strip_of,
)
from .text import clean, clip_head

if TYPE_CHECKING:
    from .app import SpoiderApp


#: The counts are plain text in the terminal's own colours. Reverse belongs to one
#: thing at a time — the place the keys are — and the top line is not a place, it is
#: what the map contains. A single space between the numbers keeps them as items.
STAT_STYLE = ""

#: The stack count turns yellow while the panel is open. One item changing colour
#: says which one is live; changing all of them says nothing.
STAT_ACTIVE_STYLE = "black on yellow"

#: The air between two counts. They are separate items, not a sentence, and at one
#: column they read as one long string of numbers.
GAP = "  "


class TopLine(Text):
    """The bar above the map, with the columns each count sits on.

    The counts are tabs: the one for the cells goes to the map and the one for the cuts opens the
    stack, so the line has to say where each of them is. It is a `Text` like any other, so writing
    it out is what it always was.
    """

    #: (first column, last column, which count) for every count drawn.
    regions: list[tuple[int, int, str]]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.regions = []


def compose_top_bar(
    width: int,
    version: str,
    where: str,
    stat: str,
    dirty: bool = False,
    extra: str = "",
    extra_active: bool = False,
    stat_active: bool = False,
    find: str = "",
    find_active: bool = False,
    picked: str = "",
) -> Text:
    """One line: name+version left, location centred, statistics right.

    `stat` counts the cells, `extra` counts the cuts waiting on the stack, and `find` counts the
    matches of a search that is running. Each wears the yellow while its own place has the keys:
    the cells while the map does, the cuts while the panel does, the matches while the find does.
    They degrade in stages as the terminal narrows: the matches go first, since they last only as
    long as a search, then the cuts, then the centre, then the location is truncated from the left
    (a path's tail is the useful half), then the name. The unsaved marker rides on the location,
    because a window title is not something everyone can see — tiling window managers have no
    title bar at all.
    """
    name = f"spoider {version}"
    if width <= 0:
        return Text("")

    def fits(candidate: str) -> bool:
        return width >= cell_len(candidate) + 6  # the name, and a gap either side

    items: list[tuple[str, bool, str]] = [(stat, stat_active, "cells")]
    if extra:
        items.append((extra, extra_active, "cuts"))
    if picked:
        items.append((picked, True, "picked"))
    if find:
        items.append((find, find_active, "find"))
    # The cells stay, since every other count is a fact about them. The matches leave first, because
    # they last only as long as a search, then the picked count, and the cuts leave after them.
    while len(items) > 1 and not fits(GAP.join(text for text, _active, _role in items)):
        items.pop()
    segments: list[tuple[str, str]] = [
        (text, STAT_ACTIVE_STYLE if active else STAT_STYLE) for text, active, _role in items
    ]
    joined = GAP.join(text for text, _active, _role in items)
    right_width = cell_len(joined)
    if width < right_width + 2:
        return Text(clip_head(joined, width), style=STAT_STYLE)

    where = clean(f"{where} *") if dirty else clean(where)
    name = clip_head(name, width - right_width - 1)

    # One blank column separates the name from the centre band, and the band from
    # the statistics, so the line always fills exactly `width` cells.
    band = width - cell_len(name) - right_width - 2
    middle = ""
    if band >= 6:
        middle = where if cell_len(where) <= band else "…" + where[-(band - 1) :]

    bar = TopLine(name)
    if middle:
        pad = (band - cell_len(middle)) // 2
        bar.append(" " * (1 + pad))
        bar.append(middle)
        bar.append(" " * (band - pad - cell_len(middle) + 1))
    else:
        bar.append(" " * (width - cell_len(name) - right_width))
    regions: list[tuple[int, int, str]] = []
    for index, ((text, style), (_text, _active, role)) in enumerate(zip(segments, items)):
        if index:
            bar.append(GAP)  # each count is its own item
        first = bar.cell_len
        bar.append(text, style=style)
        regions.append((first, bar.cell_len - 1, role))
    bar.regions = regions
    return bar


def name_bar(width: int, version: str) -> Text:
    """The name and the version alone, for the one state where nothing else is true.

    A file that could not be read has no path worth showing, no cell count and no shape
    drawn. The version is the only fact a reader may need from that screen, and it is the
    first thing anyone reporting the problem is asked for.
    """
    if width <= 0:
        return Text("")
    name = clip_head(f"spoider {version}", width)
    return Text(name + " " * max(0, width - cell_len(name)))


#: What the stack column calls itself, at the top of the wall.
STACK_TITLE = "LIFO cut/paste stack"


#: The most of the screen the stack column may take, in columns per hundred.
STACK_SHARE = 62
#: Below this window width a share of the screen is fewer columns than an entry needs to be read, so
#: the column is allowed this many instead. Above it the share is already wider than this, and the
#: percentage is the stricter rule.
STACK_NARROW = 130
STACK_COLUMNS = 80


def _whole(thousandths: int) -> int:
    """Thousandths as a whole number of cells, rounded towards zero, in either direction.

    `//` rounds a negative number down rather than towards zero, which would make a pull up or to
    the left move one cell more than the same pull down or to the right.
    """
    return thousandths // 1000 if thousandths >= 0 else -((-thousandths) // 1000)


#: The stack's scrollbar: a track and the part of it that is on the screen.
TRACK = "│"
THUMB = "█"


def stack_column(panel: Layout | None, width: int) -> int:
    """How many columns the stack takes: as many as its widest entry needs, up to 62 in a hundred of
    the screen, and never so few that the title does not fit.

    A narrow window gets the worse of the two rules: 62 in a hundred of 100 columns is 61, and an
    entry that needs 80 is cut for no reason a reader chose. So under `STACK_NARROW` columns the
    column may take up to `STACK_COLUMNS`, never more than the window itself, which is what keeps a
    very narrow window from asking for more columns than it has.

    The map keeps the rest: the column is a look at the stack, and the map it was cut from is still
    the thing being worked on.
    """
    if panel is None:
        return 0
    wanted = max(panel.width + 3, len(STACK_TITLE) + 3)
    # one column short of the share, so the column stays under it rather than sitting on it
    share = max(1, (width * STACK_SHARE - 1) // 100)
    if width < STACK_NARROW:
        share = min(width, max(share, STACK_COLUMNS))
    return min(wanted, share)


class TopBar(Widget):
    """Chrome above the map: identity, location, size."""

    def render(self) -> Text:
        from .build import version_string

        app = cast("SpoiderApp", self.app)
        height = self.size.width
        if height <= 0:
            return Text("")
        if app.load_error is not None:
            return name_bar(height, version_string())
        # The name, not the file: `spoider new.spoider` names where the first ^S goes, and
        # a file deleted mid-session is still where the next ^S goes. "New Buffer" is left
        # for a buffer with no name at all, which includes one whose file would not load.
        where = str(app.path) if app.path is not None else "New Buffer"
        return compose_top_bar(
            height,
            version_string(),
            where,
            app.stat_text(),
            app.dirty,
            extra=app.cut_stat(),
            extra_active=app.stack_open,
            stat_active=app.in_main_pane,
            picked=app.pick_stat(),
            find=app.find_stat(),
            find_active=app.finding,
        )

    async def on_mouse_down(self, event: events.MouseDown) -> None:
        """A count is a tab: the cells go to the map, the cuts open the stack.

        The two pictures share one screen, and the counts at the top are what says which is
        which: a press on one of them is the reader asking for that one.
        """
        if event.button != 1:
            return
        app = cast("SpoiderApp", self.app)
        line = self.render()
        for first, last, role in getattr(line, "regions", ()):
            if first <= event.x <= last:
                event.stop()
                if role == "cuts" and not app.stack_open:
                    await app.run_action("toggle_stack")
                elif role == "cells" and app.stack_open:
                    await app.run_action("toggle_stack")
                return


@dataclass
class Hold:
    """What the reader is holding down at this moment, if anything.

    Three gestures share one picture: a press that drags a cell, a middle press that pulls the
    picture, and the bar being scrubbed. They never run at once — a press ends whatever was held —
    so they share one object, and letting go is one assignment rather than nine. The pane is part
    of it: a press belongs to the picture it went down in, and a pointer that has wandered into
    the other one has left the thing it pressed on.
    """

    #: The picture the press belongs to: "map" or "stack".
    pane: str = "map"
    #: Where a left press went down and on which cell: a press that travels is a drag.
    press: tuple[int, int, str | None] | None = None
    dragged: bool = False
    #: The cell a drag would drop on, lit while the button is still down.
    drop: str | None = None
    moved_to: tuple[int, int] = (0, 0)
    #: True while the button is down on the stack's bar and the picture is following it.
    scrubbing: bool = False
    #: A middle press, in the screen's own coordinates, and the timer that reads the pointer.
    scroll_from: tuple[int, int] | None = None
    #: True while the middle button is holding the picture rather than pulling it.
    grabbed: bool = False
    #: Where a drag inside an open cell started, as an index into its text: the anchor of a
    #: selection made with the pointer, the way shift+arrow makes one with the keys.
    text_from: int | None = None
    timer: Timer | None = None
    #: thousandths of a cell the pull has moved and not yet spent, kept between ticks
    leftover_x: int = 0
    leftover_y: int = 0
    #: the distance the pull was last worked out for, and what it came to
    speed_for: tuple[int, int] | None = None
    speed: tuple[int, int] = (0, 0)

    def held(self) -> bool:
        """True while something is down: a press, a pull, or the bar."""
        return (
            self.press is not None
            or self.scroll_from is not None
            or self.scrubbing
            or self.grabbed
        )


def panel_page(
    top: int, focus: Placed | None, height: int, reach: int, caret: int | None = None
) -> int:
    """Where the stack's page wants to be, before the reader's own hand is laid on it.

    What counts is the whole cell, not one line of it: a cell whose top border stands behind the
    stack's title is a cell the reader cannot see, however much of the rest of it is showing. So the
    page follows the cell's own edges, and while they are inside the window it does not move at all:
    a caret walking up or down a tall entry moves against still text instead of dragging it along.

    It moves by half a window at a time, not a whole one: the page that has just been read stays on
    the screen, and a cell that leaves by one row brings half a page of new entries with it rather
    than putting the cell against the far edge and taking everything above it away.
    """
    start = 2
    last = height - 3
    if focus is None:
        return top
    head = top + focus.y
    foot = top + focus.y + focus.h - 1
    if caret is not None:
        # a caret can walk past the edge of a cell taller than the window, and it is what the
        # reader is looking at, so its line counts as part of the cell
        head = min(head, top + caret)
        foot = max(foot, top + caret)
    step = max(1, (last - start) // 2)
    if head < start:
        return min(start, top + step)
    if foot > last:
        return max(reach, top - step)
    return top


class MindMapView(Widget, can_focus=True):
    """A camera over the map, drawn a line at a time.

    A key changes a few rows of the screen: the cell being typed into, the cell that lost the
    cursor, the rows a cell has pushed aside. So the view is asked for a line and draws that line,
    and marks only the rows that changed: Textual keeps the lines it already holds, and a keystroke
    costs the lines it touches instead of the window. Painting is where the time went -- a
    screen-sized widget repainted for one changed cell measured 49 ms against 1 ms for the cell
    itself -- and this is the shape that follows from the measurement.
    """

    def __init__(self, spoider: SpoiderApp) -> None:
        super().__init__()
        self.spoider = spoider
        self._layout: Layout | None = None
        #: What the field, the camera and the caret were worked out for: rows are drawn against
        #: what is settled here, so two rows of one frame cannot disagree about the camera.
        self._settled_for: tuple | None = None
        self._offset_x = 0
        self._offset_y = 0
        #: How far the stack's page was moved left when the frame was cut: a caret that asks for
        #: another page is a frame to build again, not a row to repaint.
        self._panel_page = 0
        self._panel_top = 2
        self._field = 0
        #: The caret's place in the grid, when a cell is being typed into.
        self._caret: tuple[int, int, bool] | None = None
        #: Whether the caret is in the visible half of its blink; the app turns this over while a
        #: cell sits untouched, and nothing else does.
        self.caret_visible: bool = True
        #: Every row of the window, drawn once for the frame this was drawn for.
        self._rows: list[tuple[list[int], list[tuple[str, str]]]] | None = None
        self._rows_for: tuple | None = None
        #: The cell the last press landed on, and when: a second press inside DOUBLE_CLICK opens it.
        self._clicked: str | None = None
        self._clicked_at: float | None = None
        #: How many presses in a row have landed inside a cell being typed into.
        self._clicks = 0
        #: Everything that is down, if anything: a press that drags, a pull, the bar being
        #: scrubbed. One object, so letting go is one assignment.
        self.hold = Hold()
        #: How far the stack's own picture was moved under a still caret: the panel follows its
        #: selection, and this is the reader's hand on top of that.
        self._panel_pan_x = 0
        self._panel_pan_y = 0
        #: How far the picture was moved under a still caret, right and down, in cells: a drag of
        #: four cells to the right leaves the picture four cells to the right. A keyboard move puts
        #: it back to nothing, because a key says where the reader wants to be.
        self._pan_x = 0
        self._pan_y = 0

    # -- what the app says changed ------------------------------------
    def refresh_map(self) -> None:
        """A change of shape or structure: the arrangement is done again.

        The map is drawn once for the window and its rows are cut from that, and only the rows
        that actually moved are handed back to Textual: a letter that grows a cell moves the
        cells below and beside it, not the whole screen.
        """
        previous = self._layout
        camera = (self._offset_x, self._offset_y)
        self._layout = None
        # the panel is arranged from the same document, so its picture is stale for the same reasons
        self.spoider.forget_stack_layout()
        self._forget()
        self._settle()
        if camera != (self._offset_x, self._offset_y) or previous is None:
            self.refresh()
            return
        self._mark(self._moved_rows(previous, self.layout_))

    def refresh_picture(self) -> None:
        """A cell says something else at the size it had: only its own rows are new."""
        self._forget()
        self._touch([self.spoider.selected])

    def refresh_lock(self) -> None:
        """Only the lock blinked: the arrangement stands, and the rows are drawn again."""
        self._forget()
        self.refresh()

    def refresh_selection(self, before: set[str], after: set[str]) -> None:
        """The selection changed: only the cells that entered or left it are drawn again.

        A run of a dozen cells is still a handful of rows, and a whole row is cheaper to draw than
        the picture; a selection that changes more cells than a screen holds is repainted whole.
        """
        # the top bar counts what is picked and says where the keys are, so a selection is a
        # change to the chrome as well as to the picture
        self.spoider._refresh_chrome()
        changed = before ^ after
        if not changed:
            return
        self._forget()
        if len(changed) > 40:
            self.refresh()
            return
        self._touch(list(changed))

    def refresh_caret(self) -> None:
        """Only the caret moved: the row it left and the row it reached, and no picture rebuilt.

        Unless the caret walked out of the window, or out of the place the stack's page was left
        at: the camera and the page follow the caret, and a frame cut for the old one would draw
        the caret nowhere. Then the frame is worked out again, since the picture is what moved.
        """
        before = self._caret
        # the rows of the frame are drawn without the caret, so only its place is worked out again
        self._caret = self._caret_here(self.layout_)
        if self._caret_walks_off():
            self._forget()
            self.refresh()
            return
        rows = {
            row
            for row in (self._row_on_screen(before), self._row_on_screen(self._caret))
            if row is not None
        }
        self._mark(rows)

    def _caret_walks_off(self) -> bool:
        """Whether the caret has left the window, or the page the stack's picture was cut at.

        This is the one thing a repaint cannot show: the camera and the panel's page move with the
        caret, and both are worked out once per frame.
        """
        caret = self._caret
        if caret is None:
            return False
        width, height = self.size
        across, down = caret[0] - self._offset_x, caret[1] - self._offset_y
        if not (0 < across < width - 2 and 1 < down < height - 2):
            return True
        panel = self.spoider.stack_layout()
        if panel is None:
            return False
        if self._panel_shift(panel, width) != self._panel_page:
            return True
        return self._panel_origin(panel, width, height)[1] != self._panel_top

    def _forget(self) -> None:
        """Everything worked out for the last frame is out of date."""
        self._settled_for = None
        self._rows = None
        self._rows_for = None

    def _moved_rows(self, before: Layout, after: Layout) -> set[int]:
        """The screen rows whose glyphs changed: the cells that moved, and the places they left."""
        rows: set[int] = set()
        for node_id, box in after.boxes.items():
            old = before.boxes.get(node_id)
            if old is not None and (old.x, old.y, old.w, old.h) == (box.x, box.y, box.w, box.h):
                continue
            rows.update(range(box.y, box.y + box.h))
            if old is not None:
                rows.update(range(old.y, old.y + old.h))
        for node_id, old in before.boxes.items():
            if node_id not in after.boxes:
                rows.update(range(old.y, old.y + old.h))
        on_screen = {row - self._offset_y for row in rows}
        return {row for row in on_screen if 0 <= row < self.size.height}

    def _touch(self, ids: list[str]) -> None:
        """Mark the rows of these cells dirty, and only those.

        A cell of the cut stack is not in the map's arrangement, and the stack takes columns of
        every row besides, so anything that names a cell the map does not hold asks for the window
        rather than for rows: the panel is a small place that is being paged through by hand.
        """
        self._settle()
        if self.spoider.stack_layout() is not None:
            self.refresh()
            return
        rows: set[int] = set()
        for node_id in ids:
            box = self.layout_.box(node_id)
            if box is None:
                self.refresh()
                return
            for row in range(box.y, box.y + box.h):
                on_screen = self._row_on_screen((box.x, row, False))
                if on_screen is not None:
                    rows.add(on_screen)
        self._mark(rows)

    def _row_on_screen(self, cell: tuple[int, int, bool] | None) -> int | None:
        if cell is None:
            return None
        row = cell[1] - self._offset_y
        return row if 0 <= row < self.size.height else None

    def _mark(self, rows: set[int]) -> None:
        """Ask Textual for these rows again, and for nothing else."""
        if not rows:
            return
        width = self.size.width or 1
        self.refresh(*(Region(0, row, width, 1) for row in sorted(rows)))

    @property
    def layout_(self) -> Layout:
        if self._layout is None:
            mm = self.spoider.mm
            self._layout = compute(
                mm.root, mm.spacing, mm.layout, taken=self.spoider.locked_cells
            )
        return self._layout

    def caret_row(self, layout, focus) -> int | None:
        """The layout row the caret sits on inside a cell being typed into.

        A cell can be taller than the screen. Centring on the box would leave the
        caret below the fold while the reader types, so while editing the camera
        follows the line instead of the cell.
        """
        at = caret_pos(focus.node)
        if at is None:
            return None
        return focus.y + (1 if layout.walls else 0) + at[0]

    def caret_column(self, layout, focus) -> int | None:
        """The layout column the caret sits on inside a cell being typed into.

        The same argument as `caret_row`, sideways: a cell can be wider than the
        screen, and the caret can be past its right edge. The column comes from
        `caret_pos`, so a tab counts as the cells it is drawn in and the camera
        centres on the character the reader sees under the caret.
        """
        at = caret_pos(focus.node)
        if at is None:
            return None
        left = focus.x + (1 if layout.walls else 0) + PAD
        return left + at[1]

    def camera(self, width: int, height: int) -> tuple[int, int]:
        layout = self.layout_
        focus = layout.box(self.spoider.selected)
        across: int | None = None
        if focus is not None:
            across = self.caret_column(layout, focus)
            x = (across if across is not None else focus.cx) - width // 2
            aimed = self.caret_row(layout, focus)
            y = (aimed if aimed is not None else focus.cy) - height // 2
        else:
            x = layout.width // 2 - width // 2
            y = layout.height // 2 - height // 2

        # A caret at the very edge of the map is a caret at the very edge of the window, with
        # nothing after it: the window is allowed to run past the map by a third, so the line
        # being typed into comes to rest in the middle of the screen instead of against the frame.
        room = width // 3 if focus is not None and across is not None else 0
        if layout.width <= width:
            x = -((width - layout.width) // 2)
        else:
            x = min(max(x, 0), layout.width - width + room)
        if layout.height <= height:
            y = -((height - layout.height) // 2)
        else:
            y = min(max(y, 0), layout.height - height)
        # the pan is the reader's own steering, taken off after the window has been placed where
        # the caret asked: a picture a reader moved stays where their hand put it, and the hand
        # moves it the way a hand does
        return x - self._pan_x, y - self._pan_y

    def _settle(self) -> None:
        """Work out the field, the camera and the caret once for the rows about to be drawn."""
        key = (
            id(self.layout_),
            self._pan_x,
            self._pan_y,
            self._panel_pan_x,
            self._panel_pan_y,
            self.hold.drop,
            self.spoider.selected,
            tuple(self.spoider.selected_ids),
            self.spoider.search_query,
            self.spoider.mm.colours,
            self.size,
            self.spoider.stack_open,
            self.spoider.mode,
            self.spoider.show_properties,
            self.spoider.locked_cells,
            self.spoider.lock_visible,
        )
        if key == self._settled_for:
            return
        # anything that changes what a row says — the mode, a selection, the panel opening — goes
        # through here, so a change the view was not told about still gets drawn: a frame whose
        # key moved asks for every row, and the rows that matter ask for themselves as well
        self.refresh()
        width, height = self.size
        panel = self.spoider.stack_layout()
        # While the stack is open the right of the screen is its column, so the map is framed in
        # what is left of the screen instead of being centred underneath it.
        self._field = self.wall()
        self._offset_x, self._offset_y = self.camera(self._field, height)
        # The page belongs to the panel, so it is only remembered while a panel is drawing: a zero
        # written here with the panel shut reads as a page of its own and clips the first entry the
        # next time the panel opens.
        if panel is not None:
            self._panel_page = self._panel_shift(panel, width)
            # where the page wants to be, before the reader's hand: `_panel_origin` keeps it, so a
            # pan is not added twice on the next frame
            self._panel_origin(panel, width, height)
        self._caret = self._caret_here(self.layout_)
        self._settled_for = key

    def forget_panel_page(self) -> None:
        """Put the stack's page back at its first entry, for a panel about to open on one."""
        self._panel_page = 0
        self._panel_top = 2

    def drop_side(self, layout: Layout) -> str | None:
        """The wall of the cell a drag would land on: the side its own children hang from.

        Not the side its parent is on — the cell a cell goes into is the side the branch grows, and
        the drop is offering a cell a new child. The direction comes from the box's flow, so the
        tree shape decides it rather than this code: a branch hangs its children beside it, a
        pyramid below it, a bush above it, and an outline off the trunk beneath.
        """
        node_id = self.hold.drop
        if node_id is None or not layout.walls:
            return None
        box = layout.box(node_id)
        return CHILD_WALL.get(box.flow) if box is not None else None

    def _chosen(self) -> tuple[str, ...]:
        """What wears the reverse: one thing at a time, and nothing while a bar has the keys.

        The cell a drag is over is not here: it is a destination rather than a member of the set,
        and `build_grid` lights it in the terminal's own foreground so the two read differently.
        """
        elsewhere = self.spoider.stack_open or self.spoider.mode not in ("keys", "edit")
        return () if elsewhere else tuple(self.spoider.selected_ids)

    def screen_cells(self) -> list[list[tuple[str, str]]]:
        """Every row of the window as it is drawn: what the tests read, and what the eye sees."""
        return [self._row_at(y) for y in range(self.size.height)]

    #: A row of the frame is the columns its cells sit on, and the cells themselves. The columns
    #: are kept because a wide glyph is one cell on two columns: a list index stops being a screen
    #: column the moment one appears, and the caret is placed by screen column.

    def render_line(self, y: int) -> Strip:
        """One row of the window, drawn from the arrangement and the camera."""
        width = self.size.width
        if width <= 0 or y < 0 or y >= self.size.height:
            return Strip.blank(max(width, 0))
        return strip_of(self._row_at(y), width)

    def _row_at(self, y: int) -> list[tuple[str, str]]:
        """One row of the window, with the caret on it if the caret is on it.

        The rows of the frame are drawn without the caret and kept until the map itself changes,
        so a caret move is a copy of one row with one glyph restyled: the picture is not built
        again for it, and no other row is touched.
        """
        self._settle()
        columns, cells = self._rows_frame()[y]
        cells = self._with_marker(y, columns, cells)
        caret = self._caret
        if caret is not None and self.caret_visible and caret[1] - self._offset_y == y:
            # by screen column, not by list position: a wide glyph is one cell on two columns
            at = bisect_left(columns, caret[0])
            if at < len(columns) and columns[at] == caret[0]:
                glyph, style = cells[at]
                cells = list(cells)
                cells[at] = (glyph, caret_style(style, caret[2]))
        return cells

    #: The held-scroll marker: a cross round the point the middle button went down on, drawn the
    #: way a browser draws it, so the reader can see where the pull is measured from. The centre is
    #: a solid block and the arms are the ground reversed, which is what makes the eye land on it.
    MARKER = (" ^ ", "<█>", " v ")
    MARKER_STYLE = "reverse bright_black"
    #: The centre, which is a block rather than a hole: grey on its own, no reverse over it.
    MARKER_MIDDLE = "█"
    MARKER_MIDDLE_STYLE = "bright_black"

    def _with_marker(self, y: int, columns: list[int], cells: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """The row with the held-scroll marker on it, when the marker is on this row.

        The marker stands where the button went down and stays there while the picture moves under
        it, which is what makes it useful: it says where the pull is measured from, not where the
        map has got to.
        """
        if self.hold.scroll_from is None:
            return cells
        x = self.hold.scroll_from[0] - self.region.x
        row = y - (self.hold.scroll_from[1] - self.region.y) + 1
        if not 0 <= row < len(self.MARKER):
            return cells
        shown = list(cells)
        # the row keeps the picture column of each cell, and the picture starts where the row's
        # first column does: a point on the screen is a column on the picture plus that start
        first = columns[0] if columns else 0
        for index, char in enumerate(self.MARKER[row]):
            if char == " ":
                continue
            at = x - 1 + index + first
            here = bisect_left(columns, at)
            if here < len(columns) and columns[here] == at:
                style = self.MARKER_MIDDLE_STYLE if char == self.MARKER_MIDDLE else self.MARKER_STYLE
                shown[here] = (char, style)
        return shown

    def _rows_frame(self) -> list[tuple[list[int], list[tuple[str, str]]]]:
        """Every row of the window, drawn once for this frame.

        One picture for the whole window, cut into rows: a row drawn on its own would have to
        walk the map to find the cells on it, and the connectors between two cells resolve from
        the rows above and below them, so a row is not something that can be drawn in isolation.
        """
        if self._rows is not None and self._rows_for == self._settled_for:
            return self._rows
        # (each row keeps the columns its cells sit on, so the caret can be found by column)
        width, height = self.size
        chosen = self._chosen()
        panel = self.spoider.stack_layout()
        grid = build_grid(
            self.layout_,
            chosen,
            self.spoider.search_query,
            lead=self.spoider.selected if len(chosen) > 1 else None,
            colours=self.spoider.mm.colours,
            window=cache_window(self._offset_x, self._offset_y, self._field, height),
            taken=self.spoider.locked_cells,
            lock_visible=self.spoider.lock_visible,
            drop=self.hold.drop,
            drop_side=self.drop_side(self.layout_),
        )
        if panel is not None:
            grid = self._with_stack(grid, panel, width, height)
        rows: list[tuple[list[int], list[tuple[str, str]]]] = []
        for row in range(height):
            columns: list[int] = []
            cells: list[tuple[str, str]] = []
            for x in range(self._offset_x, self._offset_x + width):
                columns.append(x)
                if (x, self._offset_y + row) in grid.wide:
                    # a wide glyph's second column belongs to the glyph: it is kept in the row so a
                    # list index is a screen column — which is what the box and the caret count in —
                    # and it draws nothing, because the glyph beside it already covers it
                    _glyph, style = grid.cells.get((x - 1, self._offset_y + row), (" ", ""))
                    cells.append(("", style))
                    continue
                cells.append(grid.cells.get((x, self._offset_y + row), (" ", "")))
            rows.append((columns, cells))
        if self.spoider.show_properties:
            painted = [row for _columns, row in rows]
            paint_box(painted, self._property_sections(), LINK_COLOR)
            rows = [(columns, cells) for (columns, _old), cells in zip(rows, painted, strict=False)]
        self._rows, self._rows_for = rows, self._settled_for
        return rows

    def render(self) -> Text:
        """The whole window as one Text: what the tests read, and what the screen holds."""
        text = Text()
        for y in range(self.size.height):
            for segment in self.render_line(y):
                text.append(segment.text, segment.style or "")
            if y != self.size.height - 1:
                text.append("\n")
        return text

    def _panel_origin(self, panel: Layout, width: int, height: int) -> tuple[int, int]:
        """Where the panel's own arrangement starts on the screen: its column, and its scroll.

        A stack taller than the column follows its own selection. One place works this out, so the
        picture and the caret drawn into it cannot disagree about where an entry is, and the
        reader's own hand is laid on top of it and then held inside the stack: a stack never
        begins below the first row of the column, never runs past the last row, and never shows
        blank ground at either end. The pan is brought back to the edge it ran into, so a wheel
        held against the end does not bank a scroll it would take back later.
        """
        column = stack_column(panel, width)
        wall = width - column
        chosen = self.spoider.selected
        focus = panel.box(chosen) if chosen else None

        # The rows the stack may stand on: the title takes the first row of the picture and a blank
        # one under it, and the last row of the stack is the last row of the picture. A stack that
        # fits does not move at all; a taller one travels between its own first and last row.
        start = 2
        # and the last row of the stack stops one row short of the picture's end, so a caret at the
        # foot of a tall entry is never the last thing on the screen
        reach = height - 1 - panel.height
        rows = (start, start) if reach >= start else (reach, start)
        caret = None
        if focus is not None and focus.node.preview is not None:
            at = caret_cell(focus, panel.walls)
            caret = at[1] if at is not None else None
        top = panel_page(self._panel_top or start, focus, height, reach, caret)

        follow = top
        self._panel_top = follow  # the page remembers where it wants to be, not where the hand put it
        top = max(rows[0], min(follow + self._panel_pan_y, rows[1]))
        self._panel_pan_y = top - follow

        # across, the column is filled by construction: the panel's own shift follows its caret and
        # puts the window where the caret is, so the only thing a hand could do there is show
        # blank ground. A picture wider than the column is cut at the wall by the drawing code.
        return wall + 2 - self._panel_shift(panel, width), top

    def _panel_shift(self, panel: Layout, width: int) -> int:
        """How far the stack's page is moved left, so that the chosen entry is in the column.

        The column is at most 62 in a hundred of the screen, so an entry wider than that cannot be
        shown whole. The smallest shift that keeps it whole is the one taken; when it is too wide for
        that, the shift follows the caret instead, and the left edge when nothing is being typed.
        """
        inner = max(0, stack_column(panel, width) - 3)
        # the reader's own hand: a stack wider than the column can be pulled sideways, and the
        # pull is held to the stack's own edges, so neither end shows blank ground
        if self._panel_pan_x:
            follow = self._panel_follow(panel, width)
            reach = max(0, panel.width - inner)
            shift = max(0, min(follow + self._panel_pan_x, reach))
            self._panel_pan_x = shift - follow
            return shift
        return self._panel_follow(panel, width)

    def _panel_follow(self, panel: Layout, width: int) -> int:
        """Where the column would look if the hand were not on it: the page follows its caret."""
        chosen = self.spoider.selected
        focus = panel.box(chosen) if chosen else None
        if focus is None:
            return 0
        inner = max(0, stack_column(panel, width) - 3)
        if focus.w <= inner:
            return max(0, focus.x + focus.w - inner)
        at = caret_cell(focus, panel.walls) if focus.node.preview is not None else None
        if at is None:
            return max(0, focus.x)
        # the caret keeps a third of the column ahead of it, so the words coming next are on the
        # screen rather than the entry's tail hanging off the wall
        return max(0, at[0] - inner + max(1, inner // 3))

    def _caret_here(self, layout) -> tuple[int, int, bool] | None:
        """Where the caret hangs now, in grid coordinates, or None when nothing is being typed.

        A cell is a cell wherever it is drawn: the map's cells and the cut stack's are placed by
        the same picture, so the caret is worked out from the arrangement that holds it, offset by
        where that arrangement starts on the screen.
        """
        chosen = self.spoider.selected
        panel = self.spoider.stack_layout()
        source = layout
        offset = (0, 0)
        if panel is not None and layout.box(chosen) is None:
            # being typed into, the cell is an entry of the cut stack, in the panel's columns
            source = panel
            left, top = self._panel_origin(panel, self.size.width, self.size.height)
            offset = (self._offset_x + left, self._offset_y + top)
        focus = source.box(chosen)
        if focus is None or focus.node.preview is None:
            return None
        at = caret_cell(focus, source.walls)
        if at is None:
            return None
        return at[0] + offset[0], at[1] + offset[1], focus.node.overwrite

    def _property_sections(self) -> list[tuple[str, list[tuple[str, str]]]]:
        spoider = self.spoider
        return sections(
            spoider.mm,
            spoider.path,
            spoider.selected,
            len(spoider.selected_ids),
            spoider.last_edited,
            dirty=spoider.dirty,
            autosave=spoider.autosave,
            hot_reload=spoider.config.hot_reload,
            place=spoider.place,
        )

    def _with_stack(self, grid: Grid, panel: Layout, width: int, height: int) -> Grid:
        """Give the right-hand columns to the stack.

        A wall down the full height of the view, the title at the top of it, the
        cells inside. The column is cleared first, so the map is genuinely out of
        the way rather than showing through between the bubbles, and the wall goes
        all the way down — that is what says the screen is shared between the two
        rather than a card floated over the map.
        """
        column = stack_column(panel, width)
        wall = width - column
        combined = Grid(width=max(grid.width, width), height=max(grid.height, height))
        combined.cells.update(grid.cells)
        combined.wide |= grid.wide
        blank = (" ", "")
        for row in range(height):
            for x in range(wall, width):
                combined.cells[(self._offset_x + x, self._offset_y + row)] = blank
            combined.cells[(self._offset_x + wall, self._offset_y + row)] = (DIVIDER, "bright_black")

        inner = max(0, column - 3)
        for index, char in enumerate(STACK_TITLE[:inner]):
            combined.cells[(self._offset_x + wall + 2 + index, self._offset_y)] = (char, "")

        # The panel colours by level, never by family: its entries are separate
        # little trees, so "family" would give two children of one cut two colours.
        left, top = self._panel_origin(panel, width, height)
        shift = self._panel_shift(panel, width)
        # The picture is the column, not the stack: every entry is placed either way, but the
        # text of an entry paged off the screen is measured and cleaned for nobody. The window is
        # in the panel's own coordinates, where the column runs from `shift` to `shift + inner`
        # and the rows from one below the title to the last row of the screen.
        art = build_grid(
            panel,
            tuple(self.spoider.selected_ids),
            self.spoider.search_query,  # a hit is a hit in either document
            lead=self.spoider.selected if len(self.spoider.selected_ids) > 1 else None,
            colours="depth",
            depth_shift=DEPTH_COLORS.index(STACK_START) + 1,
            window=cache_window(shift, 1 - top, inner + 1, height - 2),
            taken=self.spoider.locked_cells,
            lock_visible=self.spoider.lock_visible,
            drop=self.hold.drop,
            drop_side=self.drop_side(panel),
        )
        # the column's own edges: the stack is drawn inside its half of the screen and nowhere
        # else, so a picture pushed sideways is cut at the wall rather than written over the map
        first_column, last_column = wall + 1, width - 2
        for (x, y), cell in art.cells.items():
            row = top + y
            column = left + x
            if shift <= x <= shift + inner and 0 < row < height:
                if first_column <= column <= last_column:
                    combined.cells[(self._offset_x + column, self._offset_y + row)] = cell
        for x, y in art.wide:
            row = top + y
            column = left + x
            if shift <= x <= shift + inner and 0 < row < height:
                if first_column <= column <= last_column:
                    combined.wide.add((self._offset_x + column, self._offset_y + row))
        self._stack_scrollbar(combined, panel, width, height, top)
        return combined

    #: How many rows the panel's picture may use: the title takes the first.
    def _stack_scrollbar(
        self, grid: Grid, panel: Layout, width: int, height: int, top: int
    ) -> None:
        """A bar down the right edge of the column, when the stack is taller than the screen.

        The thumb says where the window stands in the stack and how much of it is on the screen;
        the track is the rest. A stack that fits has no bar at all, because a bar that always sat
        there would say a picture continues when it does not.
        """
        track = height - 1  # from the row under the title to the last row of the picture
        if panel.height <= track or width <= 2:
            return
        column = width - 1
        for row in range(1, height):
            grid.cells[(self._offset_x + column, self._offset_y + row)] = (TRACK, "bright_black")
        length = max(1, round(track * track / panel.height))
        travel = 2 - (height - 1 - panel.height)  # how far the stack may go, start to end
        moved = 2 - top  # how far it has gone, from the top of the stack
        at = 1 + round((track - length) * max(0, min(moved, travel)) / max(1, travel))
        for row in range(at, min(height, at + length)):
            grid.cells[(self._offset_x + column, self._offset_y + row)] = (THUMB, "bright_white")

    #: Two presses on one cell inside this many seconds are one double click. The terminal hands
    #: over presses, not chains, so the chain is counted here.
    DOUBLE_CLICK = 0.4

    def cell_at(self, x: int, y: int) -> str | None:
        """The cell drawn at a point in this widget, or None where the map is empty.

        Only the map: the cut stack is its own document with its own page, and a click in its
        column is the panel's business rather than the map's.
        """
        self._settle()
        if self.in_stack(x):
            return None
        return self.layout_.hit(self._offset_x + x, self._offset_y + y)

    def _panned(self, moved: bool) -> None:
        """The picture moved, or it did not: it is drawn again only when it did."""
        if moved:
            self._forget()
            self.refresh()

    def pan_by(self, dx: int, dy: int) -> None:
        """Move the picture under a still caret: what the wheel and a drag do to the view.

        A pan never takes the picture off the screen entirely: it may go as far as its own size,
        which leaves a corner of it showing and a reader with something to aim at.
        """
        layout = self.layout_
        x = max(-layout.width, min(self._pan_x + dx, layout.width))
        y = max(-layout.height, min(self._pan_y + dy, layout.height))
        moved = (x, y) != (self._pan_x, self._pan_y)
        self._pan_x, self._pan_y = x, y
        self._panned(moved)  # against an edge nothing moved, and nothing is redrawn

    def reset_pan(self) -> None:
        """Put the caret back in the middle of the window: what any keyboard move means."""
        if self._pan_x or self._pan_y or self._panel_pan_x or self._panel_pan_y:
            self._pan_x = self._pan_y = 0
            self._panel_pan_x = self._panel_pan_y = 0
            self._forget()
            self.refresh()

    def pan_panel_by(self, dy: int, dx: int = 0) -> None:
        """Move the stack's picture under a still caret: the wheel and a drag in that column.

        Across as well as up and down: an entry wider than the column can be pulled to see its
        tail. How far either way may go is decided where the picture is placed, against the
        stack's own edges, so neither end or side shows blank ground.
        """
        panel = self.spoider.stack_layout()
        if panel is None:
            return
        before = self._panel_origin(panel, *self.size)
        self._panel_pan_y += dy
        # across, the pan is a shift of the page rather than a move of it: a hand that moves right
        # shows what is further left, so the page's own shift goes the other way
        self._panel_pan_x -= dx
        self._panned(self._panel_origin(panel, *self.size) != before)

    def wall(self) -> int:
        """The column the stack's wall stands in: from here right is the stack's picture.

        The whole width when the stack is shut, so "in the stack" is never true of a point the
        stack is not drawing in, and one place decides where the two pictures meet.
        """
        return self.size.width - stack_column(self.spoider.stack_layout(), self.size.width)

    def in_stack(self, x: int) -> bool:
        """True when a column of this widget belongs to the stack rather than to the map."""
        return x >= self.wall()

    #: How many rows one notch of the wheel moves the picture.
    WHEEL_STEP = 3

    #: How many ticks a second a held middle button pulls at, and the shape of its speed, in cells a
    #: second: `d ** 2 * CONSTANT + OFFSET`, no faster than the ceiling. The constant is what makes
    #: the square land on speeds a hand can use here rather than somewhere else; the offset is what
    #: keeps the first cells from standing still.
    AUTOSCROLL_TICKS = 30
    AUTOSCROLL_SPEED_CONSTANT = 0.2
    AUTOSCROLL_SPEED_OFFSET = 1.8
    AUTOSCROLL_SPEED_CEILING = 240
    #: The ceiling across is this many times the one down: a cell across is a narrower thing than a
    #: cell down, so the same number of cells a second reads as a slower pull sideways, and the eye
    #: believes it has hit the ceiling sooner than it has.
    AUTOSCROLL_WIDE_FACTOR = 2

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        """A notch down reads further down, so the picture goes up under the window.

        Over the stack's column the wheel moves the stack, not the map: the panel beside the map is
        what the reader is looking at there, and a wheel that moved something else would be a
        wheel that did nothing they could see.
        """
        event.stop()
        self.wheel_moved(-1 if event.shift else 0, 0 if event.shift else -1, event.x)

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        self.wheel_moved(1 if event.shift else 0, 0 if event.shift else 1, event.x)

    def wheel_moved(self, dx: int, dy: int, x: int) -> None:
        """A notch of the wheel, in steps of `WHEEL_STEP`, the way the reader's terminal means it.

        A few terminals come out backwards, and the settings file says so: the whole notch is
        turned round rather than each axis separately, since it is the wheel that is inverted and
        not one of the two directions it can be pushed.
        """
        sign = -1 if self.spoider.config.invert_mouse_scroll else 1
        self.scroll_picture(dx * sign * self.WHEEL_STEP, dy * sign * self.WHEEL_STEP, x)

    def scroll_picture(self, dx: int, dy: int, x: int) -> None:
        """Move whichever picture the pointer is over: the map, or the stack beside it."""
        if self.in_stack(x):
            self.pan_panel_by(dy, dx)
        else:
            self.pan_by(dx, dy)

    #: A press has to travel this far, in cells, before it is a drag rather than a shaky click.
    DRAG_THRESHOLD = 2

    def on_mouse_move(self, event: events.MouseMove) -> None:
        """A press that travels drags: the selection to a cell, or the picture under the hand.

        A press that started on empty ground moves the picture, which is the one way to look at a
        map larger than the window without touching the keyboard. A press that started on a cell
        carries the selection, and the cell it ends on is where the selection goes.
        """
        if self.pane_at(int(event.x)) != self.hold.pane:
            if self.hold.held():
                self.let_go()  # the press left the picture it belongs to
            return
        if self.hold.scrubbing:
            self.scrollbar_to(int(event.y))
            return
        if self.hold.text_from is not None and event.button == 1:
            # a drag inside an open cell selects what it crosses, anchored where it started
            index = self.text_point(int(event.x), int(event.y))
            if index is not None:
                self.spoider.select_range(self.hold.text_from, index)
            return
        if event.button == 2:
            if self.hold.grabbed:
                # a grab: the picture follows the hand, one cell for every cell it travelled
                last_x, last_y = self.hold.moved_to
                self.hold.moved_to = (int(event.x), int(event.y))
                # the picture follows the hand the same way in either pane; the page's own shift
                # is what the panel's pan moves, and `pan_panel_by` knows which way that runs
                if self.hold.pane == "stack":
                    self.pan_panel_by(int(event.y) - last_y, int(event.x) - last_x)
                else:
                    self.pan_by(int(event.x) - last_x, int(event.y) - last_y)
                return
            # a held middle button: the pull begins when the hand moves, so a click that only
            # presses and releases scrolls nothing at all
            if self.hold.scroll_from is not None and self.hold.timer is None:
                self._start_scrolling()
            return
        if self.hold.press is None or event.button != 1:
            return
        x0, y0, pressed = self.hold.press
        if not self.hold.dragged:
            if abs(event.x - x0) + abs(event.y - y0) < self.DRAG_THRESHOLD:
                return
            self.hold.dragged = True
        event.stop()
        if pressed is None:
            return  # a press that started on empty ground has nothing to carry
        over = self.cell_anywhere(int(event.x), int(event.y))
        self.hold.drop = over if over is not None and self._would_land(over, pressed) else None
        self.refresh()

    def _would_land(self, over: str, pressed: str) -> bool:
        """Whether letting go over this cell would put anything under it.

        A cell onto itself, or onto something inside its own branch, is refused when the button
        comes up; lighting it white while the button is still down would promise a drop that is not
        going to happen. A set with one cell that cannot go still moves the rest, so a partial drop
        lights the cell: the question is whether anything lands, not whether everything does.
        """
        if over == pressed:
            return False
        return bool(self.spoider.document.movable_under(self.spoider.selected_ids, over))

    def _count_click(self) -> int:
        """How many presses in a row this is: one, two for a word, three for all of it."""
        now = time.monotonic()
        if self._clicked_at is not None and now - self._clicked_at <= self.DOUBLE_CLICK:
            self._clicks += 1
        else:
            self._clicks = 1
        self._clicked_at = now
        return self._clicks

    def _start_scrolling(self) -> None:
        """Hold the picture still and let the pointer pull it: one step per tick, for as long as
        the middle button is down."""
        if self.hold.timer is None:
            self.hold.timer = self.set_interval(
                1 / self.AUTOSCROLL_TICKS, self._scroll_step, pause=False
            )

    def autoscroll_speed(self, distance: int, *, across: bool = False) -> float:
        """Cells a second the pull runs at, for a pointer `distance` cells from where it started.

        The curve is `CONSTANT * distance ** 2 + OFFSET`, no faster than the ceiling — twice that
        across, where a cell is a narrower thing and the same speed reads as slower — and the whole
        of it is the reader's `autoscroll_speed_multiplier`. One place knows what a speed is, and
        `_pull` is only about turning it into ticks.
        """
        ceiling = self.AUTOSCROLL_SPEED_CEILING * (self.AUTOSCROLL_WIDE_FACTOR if across else 1)
        curve = self.AUTOSCROLL_SPEED_CONSTANT * distance * distance + self.AUTOSCROLL_SPEED_OFFSET
        return min(ceiling, curve) * self.spoider.config.autoscroll_speed_multiplier

    def _pull(self, away: int, *, across: bool = False) -> int:
        """How far one tick pulls, in thousandths of a cell, for a pointer `away` cells off.

        The sign of the distance is the direction: a pointer above or to the left pulls the picture
        the other way, at the same speed.
        """
        if not away:
            return 0
        per_tick = self.autoscroll_speed(abs(away), across=across) * 1000 / self.AUTOSCROLL_TICKS
        return round(copysign(per_tick, away))

    #: Which picture a column of the screen belongs to: the stack's own column, or the map.
    def pane_at(self, x: int) -> str:
        return "stack" if self.in_stack(x) else "map"

    def pointer_pane(self) -> str | None:
        """The pane the pointer is over, or None when it is off the picture altogether."""
        pointer = self.app.mouse_position
        if not self.region.contains(pointer.x, pointer.y):
            return None
        return self.pane_at(int(pointer.x - self.region.x))

    def pointer_in_pane(self, pane: str) -> bool:
        """True while the pointer is over the picture the press belongs to.

        The map and the stack share a screen: a press that started in one of them and wandered into
        the other has left the thing it was pressed on, and a press that has left is a press that
        was let go. A terminal hands a move to whatever is under the pointer, so this is the only
        way the picture hears about a pointer that has gone elsewhere.
        """
        return self.pointer_pane() == pane

    def let_go(self) -> None:
        """Nothing is being held any more: no pull, no press, no drop waiting to happen."""
        self._stop_timer()
        self.hold = Hold()
        self.refresh()

    def _stop_timer(self) -> None:
        """Stop reading the pointer; what it had moved so far is already where it was moved to."""
        if self.hold.timer is not None:
            self.hold.timer.pause()
            self.hold.timer = None

    def _stop_scrolling(self) -> None:
        self._stop_timer()
        self.hold.scroll_from = None
        self.hold.leftover_x = self.hold.leftover_y = 0
        self.hold.speed_for = None
        self.refresh()  # and the marker goes with it

    def _scroll_step(self) -> None:
        """One tick of the held middle button: away from where it went down, faster further off.

        The speed is `min(ceiling, AUTOSCROLL_SPEED_CONSTANT * delta ** 2 +
        AUTOSCROLL_SPEED_OFFSET)` cells a second, times the reader's multiplier, on each axis —
        counted in thousandths and carried between ticks, so a pointer a cell off creeps instead of
        stalling and one far off runs. The ceiling across is twice the one down.
        """
        if self.hold.scroll_from is None:
            self._stop_scrolling()
            return
        if not self.pointer_in_pane(self.hold.pane):
            self.let_go()  # the pointer left the picture: the button is up, as far as this is concerned
            return
        x, y = self.hold.scroll_from
        pointer = self.app.mouse_position
        delta = (pointer.x - x, pointer.y - y)
        if delta != self.hold.speed_for:
            # the pull is a function of the distance, and a hand that is still while it holds has
            # the same distance thirty times a second: the power is worked out when the pointer
            # moves, not on every tick
            self.hold.speed_for = delta
            self.hold.speed = (self._pull(delta[0], across=True), self._pull(delta[1]))
        # thousandths of a cell, counted in whole numbers: a fraction kept as a float loses the
        # last thousandth to rounding, and a slow pull would then never quite reach a whole cell
        self.hold.leftover_x += self.hold.speed[0]
        self.hold.leftover_y += self.hold.speed[1]
        away_x, away_y = _whole(self.hold.leftover_x), _whole(self.hold.leftover_y)
        self.hold.leftover_x -= away_x * 1000
        self.hold.leftover_y -= away_y * 1000
        if away_x or away_y:
            # the picture moved is the one the press belongs to, not whichever one the pointer has
            # wandered over: a pull that crossed the wall has already been let go above
            if self.hold.pane == "stack":
                self.pan_panel_by(-away_y, -away_x)
            else:
                self.pan_by(-away_x, -away_y)

    def on_mouse_up(self, event: events.MouseUp) -> None:
        """The end of a drag: the selection goes under the cell it was let go on."""
        if event.button == 2:
            # the middle button lets go of the picture, whichever way it was holding it
            self.hold.grabbed = False
            self._stop_scrolling()
            return
        if self.pane_at(int(event.x)) != self.hold.pane:
            self.let_go()  # let go in another picture: nothing was dropped there
            return
        if self.hold.scrubbing:
            self.hold.scrubbing = False
            return
        press, self.hold.press = self.hold.press, None
        dragged, self.hold.dragged = self.hold.dragged, False
        self.hold.drop = None
        self.hold.text_from = None
        if press is None or event.button != 1:
            return
        event.stop()
        if press[2] is None:
            # a press on empty ground that did not travel is a click away from the cells, and a
            # click away is how a reader lets go of a set picked by hand
            if not dragged:
                self.spoider.action_clear_selection()
            return
        if not dragged:
            return
        landed = self.cell_anywhere(int(event.x), int(event.y))
        if landed is not None and landed != press[2]:
            self.spoider.move_under(landed)

    def text_point(self, x: int, y: int) -> int | None:
        """The text index a press lands on inside the cell being typed into, or None outside it.

        The cell is a box like any other: its walls take the edge, the mark takes the columns at
        the left of every row, and what is left is the text, laid out by `lines_of`. A cell being
        typed into may be in the stack rather than the map, so it is looked for in the picture it
        is drawn in, and the point is brought into that picture's own coordinates first.
        """
        self._settle()  # the camera the cell was drawn with, which is where the point must land
        node = self.spoider.node
        if node is None or node.preview is None:
            return None
        panel = self.spoider.stack_layout()
        if panel is not None and node.id in self.spoider.stack_cells():
            layout = panel
            left, top = self._panel_origin(panel, *self.size)
            x, y = x - left, y - top
        else:
            layout = self.layout_
            # the map's boxes are laid out in the picture's coordinates and drawn through the
            # camera: a point in the widget is a point on the picture plus where the camera is,
            # which is what `cell_at` has always done and this had not
            x, y = x + self._offset_x, y + self._offset_y
        box = layout.box(node.id)
        if box is None:
            return None
        walls = layout.walls
        first_x = box.x + 1 if walls else box.x
        first_y = box.y + 1 if walls else box.y
        rows = box_height(node, walls) - (2 if walls else 0)
        last_x = box.x + box.w - (1 if walls else 0)
        if not (first_x <= x < last_x and first_y <= y < first_y + rows):
            return None
        shift = mark_cells(node, self.spoider.locked_cells)
        return index_at(node, y - first_y, x - first_x - PAD - shift)

    def cell_anywhere(self, x: int, y: int) -> str | None:
        """The cell drawn at a point, in whichever picture the point is over.

        The map and the stack are two documents in two pictures on one screen, and a reader does
        not care which is which: a press lands on a cell, and what that cell is behind is the
        app's business.
        """
        if self.in_stack(x):
            return self.stack_cell_at(x, y)
        return self.cell_at(x, y)

    def scrollbar_at(self, x: int, y: int) -> bool:
        """True when a point is on the stack's own bar, which only exists when it runs past."""
        panel = self.spoider.stack_layout()
        if panel is None or panel.height <= self.size.height - 1:
            return False
        return x == self.size.width - 1 and 1 <= y < self.size.height

    def scrollbar_to(self, y: int) -> None:
        """Put the stack's window where a press on its bar points.

        The bar is the whole stack in miniature, so a press on a row of it means that part of the
        stack: the thumb lands there, which is what a press on a scrollbar does everywhere.
        """
        panel = self.spoider.stack_layout()
        if panel is None:
            return
        height = self.size.height
        start = 2
        reach = height - 1 - panel.height
        travel = start - reach
        if travel <= 0:
            return
        # the last row of the track is the end of the stack, and the one under the title is its
        # beginning: the two rows the picture keeps for the title and its air are not track
        fraction = (y - 1) / max(1, height - 3)
        self._panel_pan_y = start - round(travel * max(0.0, min(1.0, fraction))) - self._panel_top
        self._forget()
        self.refresh()

    def stack_cell_at(self, x: int, y: int) -> str | None:
        """The stack cell drawn at a point in this widget, or None."""
        panel = self.spoider.stack_layout()
        if panel is None:
            return None
        left, top = self._panel_origin(panel, *self.size)
        found = panel.hit(x - left, y - top)
        if found is None or found not in self.spoider.stack_cells():
            return None
        return found

    def point_of(self, node_id: str) -> tuple[int, int] | None:
        """Where a cell's middle is on the screen: the other way round from `cell_at`."""
        self._settle()
        box = self.layout_.box(node_id)
        if box is None:
            return None
        return box.cx - self._offset_x, box.cy - self._offset_y

    async def on_mouse_down(self, event: events.MouseDown) -> None:
        """A press, sent to the button it came from.

        Only while the map or a cell has the keys: a press that reached a drawer would act on
        something the reader is not looking at. A press also ends whatever was held before it, so
        a pull, a drag and a bar being scrubbed can never be down at once.
        """
        self.hold.scrubbing = False
        self.hold.grabbed = False
        self._stop_scrolling()
        if self.spoider.mode not in ("keys", "edit"):
            return
        if self.spoider.editing:
            if event.button == 1:
                self._press_in_text(event)
            return
        if event.button == 2:
            self._middle_press(event)
        elif event.button == 3:
            await self._right_press(event)
        elif event.button == 1:
            self._left_press(event)

    def _press_in_text(self, event: events.MouseDown) -> None:
        """A press while a cell is open: a place, a word, all of it, or the way out.

        A cell is a text field while it is open, so it takes the pointer the way a text field
        does: once for a place, twice for the word under it, three times for all of it, and a
        press outside the cell keeps the text and leaves.
        """
        index = self.text_point(int(event.x), int(event.y))
        event.stop()
        if index is None:
            self.spoider.leave_cell()  # a press outside the cell is the reader leaving it
            return
        self.hold.text_from = index  # a drag from here selects what it crosses
        self.spoider.caret_to(index, clicks=self._count_click())

    async def _right_press(self, event: events.MouseDown) -> None:
        """Right: the mark, the one thing a press on a cell does.

        Folding stays with the keys, since a folded cell is a thing you do to what you are reading
        rather than to a cell you are pointing at.
        """
        cell = self.cell_anywhere(int(event.x), int(event.y))
        if cell is None:
            return
        event.stop()
        self.spoider.select(cell, keep_pan=True)
        await self.spoider.run_action("mark")

    def _middle_press(self, event: events.MouseDown) -> None:
        """Middle: the picture, either held still to pull or taken by the hand.

        The button does nothing to a cell, so it works over one as well as over empty ground. With
        autoscroll the press leaves a marker and the picture is pulled away from it while the
        button is down; without it the press is a grab, and the picture follows the pointer one
        cell for one. The point is kept in the screen's own coordinates, which is the space the
        pointer is reported in — a press measured in the picture's coordinates and a pointer
        measured on the screen are two places, two rows apart on a screen with a bar on top.
        """
        event.stop()
        self.hold.pane = self.pane_at(int(event.x))
        self.hold.moved_to = (int(event.x), int(event.y))
        # one or the other, and the other one is cleared: a press that found the setting turned
        # round must not carry the gesture the last press was
        self.hold.grabbed = not self.spoider.config.middle_button_autoscroll
        if self.hold.grabbed:
            self.hold.scroll_from = None
        else:
            self.hold.scroll_from = (self.region.x + int(event.x), self.region.y + int(event.y))
            self.refresh()  # the marker stands where the button went down

    def _left_press(self, event: events.MouseDown) -> None:
        """Left: the bar, then a cell to go to, to pick, or to open.

        Ctrl turns the press into a pick, and a second press on the same cell opens it, which is
        what a double click means here. The press is remembered as well, because a press that
        travels is a drag: one that starts on a cell carries the selection, and one that starts on
        empty ground moves the picture.
        """
        if self.scrollbar_at(int(event.x), int(event.y)):
            # the bar is the stack in miniature: a press on it goes to that part of the stack, and
            # holding the button scrubs the way a browser's bar does
            event.stop()
            self.hold.pane = "stack"
            self.hold.scrubbing = True
            self.scrollbar_to(int(event.y))
            return
        if self.spoider.stack_open and not self.in_stack(int(event.x)):
            # while the stack is open the reader is in the stack, and a press in the map beside it
            # is a press on something they are not working on
            return
        node_id = self.cell_anywhere(int(event.x), int(event.y))
        event.stop()
        self.hold.pane = self.pane_at(int(event.x))
        self.hold.press = (event.x, event.y, node_id)
        self.hold.dragged = False
        if node_id is None:
            return
        now = time.monotonic()
        twice = (
            self._clicked == node_id
            and self._clicked_at is not None
            and now - self._clicked_at <= self.DOUBLE_CLICK
        )
        self._clicked, self._clicked_at = node_id, now
        if event.ctrl:
            self.spoider.pick(node_id)
            return
        if node_id not in self.spoider.selected_ids:
            # a press on a cell already in the selection keeps the selection, because that is
            # what the drag that follows carries
            self.spoider.select(node_id, keep_pan=True)
        if twice:
            self.spoider.action_edit()

    def on_key(self, event: events.Key) -> None:
        """Typing into a node, or working inside the stack panel, is handled by the
        app; swallow the key so no binding fires underneath it."""
        if self.spoider.handle_edit_key(event.key, event.character):
            event.stop()
            return
        if self.spoider.handle_stack_key(event.key, event.character):
            event.stop()

