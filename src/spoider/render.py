"""Turn a Layout into styled terminal cells, then crop it into rich Text."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from itertools import pairwise

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.strip import Strip

from .chrome import CARET_STYLE
from .layout import (
    COLUMN,
    DOWN,
    LOCK,
    PAD,
    RIGHT,
    UP,
    Layout,
    Placed,
    caret_pos,
    fold_note,
    lines_of,
    mark_cells,
    mark_row,
    selection_span,
)
from .model import DEFAULT_COLOURS
from .text import clean, clusters, find_all

R, D, L, U = 1, 2, 4, 8

BOX_CHARS = {
    R | L: "─",
    U | D: "│",
    R | D: "╭",
    L | D: "╮",
    R | U: "╰",
    L | U: "╯",
    R | L | D: "┬",
    R | L | U: "┴",
    U | D | R: "├",
    U | D | L: "┤",
    R | L | U | D: "┼",
    R: "─",
    L: "─",
    U: "│",
    D: "│",
}

DEPTH_COLORS = ["cyan", "green", "yellow", "magenta", "blue", "red"]
#: The cut stack is its own document, so its top cells would wear the map's plain
#: foreground. It starts further down the palette instead, on yellow, which is also the
#: colour the top bar turns when the panel is open.
STACK_START = "yellow"
LINK_COLOR = "bright_black"


@dataclass
class Grid:
    """Characters and, underneath them, the geometry that produced them.

    A box border is stored as the set of directions that cell connects to — the
    same bits BOX_CHARS is keyed by — not as a finished glyph. Two boxes that
    share a border row then merge the way walls really would: `╰` and `╭` in the
    same cell become `├`, instead of one box's rounded corner overwriting the
    other's and leaving a notch.
    """

    cells: dict[tuple[int, int], tuple[str, str]] = field(default_factory=dict)
    edges: dict[tuple[int, int], tuple[int, str]] = field(default_factory=dict)
    links: dict[tuple[int, int], int] = field(default_factory=dict)
    wide: set[tuple[int, int]] = field(default_factory=set)
    #: Cells a letter or a mark stands in. A border may join another border, and a link
    #: may pass through an empty cell, but neither may paint out what a cell says.
    text: set[tuple[int, int]] = field(default_factory=set)
    #: The left wall of a cell being typed into, drawn as a solid block in the cell's own
    #: colour: a filled column says "this is the cell you are in".
    edited: dict[tuple[int, int], str] = field(default_factory=dict)
    #: The cells a picture is worth keeping, as (left, top, right, bottom) in grid
    #: coordinates: a write outside it is dropped, so the picture costs the screen rather
    #: than the document. None keeps everything.
    window: tuple[int, int, int, int] | None = None
    #: Where the caret hangs, as (x, y, overwrite). The caret is a style rather than a
    #: character, so it is applied while the window is assembled, not drawn into the picture:
    #: moving it then costs a repaint instead of a whole map.
    caret: tuple[int, int, bool] | None = None
    width: int = 0
    height: int = 0

    def _seen(self, x: int, y: int) -> bool:
        window = self.window
        if window is None:
            return True
        return window[0] <= x < window[2] and window[1] <= y < window[3]

    def put(self, x: int, y: int, ch: str, style: str) -> None:
        if not self._seen(x, y):
            return
        self.cells[(x, y)] = (ch, style)

    def put_text(
        self, x: int, y: int, text: str, style: str, mask: list[bool] | None = None
    ) -> None:
        """Draw a run; `mask` marks the characters a search found."""
        seen = self._seen
        cells = self.cells
        # a glyph and its selectors are one thing on screen: drawn a code point at a time, the
        # selector takes a column of its own and every glyph after an emoji is out by one
        for index, cluster in enumerate(clusters(text)):
            width = cell_len(cluster)
            # the whole row outside the window is skipped cell by cell, which is what makes a
            # picture cost the screen rather than the document
            if seen(x, y):
                found = mask is not None and index < len(mask) and mask[index]
                cells[(x, y)] = (cluster, _marked(style) if found else style)
                if cluster.strip():
                    self.text.add((x, y))
                for extra in range(1, max(width, 1)):
                    self.wide.add((x + extra, y))
                    if cluster.strip():
                        self.text.add((x + extra, y))
            x += max(width, 1)

    def add_edge(self, x: int, y: int, bits: int, style: str) -> None:
        if not self._seen(x, y):
            return
        """Join this cell to its neighbours in the given directions.

        Whoever claims a cell first keeps its style, so a wall that a link later
        joins stays in the colour of the box that owns it.
        """
        current, owner = self.edges.get((x, y), (0, style))
        self.edges[(x, y)] = (current | bits, owner)

    def add_link(self, x: int, y: int, bits: int) -> None:
        if not self._seen(x, y):
            return
        self.links[(x, y)] = self.links.get((x, y), 0) | bits

    def finalize(self) -> Grid:
        # Borders first: a link never overwrites a wall it only meets. A border is one
        # box's edge; a letter is a cell saying something, and no edge paints it out.
        for (x, y), (bits, style) in self.edges.items():
            if (x, y) in self.text:
                continue
            ch = BOX_CHARS.get(bits)
            if ch:
                self.cells[(x, y)] = (ch, style)
        for (x, y), colour in self.edited.items():
            self.cells[(x, y)] = ("█", colour)
        for (x, y), bits in self.links.items():
            if (x, y) in self.cells:
                continue
            ch = BOX_CHARS.get(bits)
            if ch:
                self.cells[(x, y)] = (ch, LINK_COLOR)
        return self


def strip_of(cells: list[tuple[str, str]], width: int) -> Strip:
    """One row of glyphs as the line Textual keeps: runs of a style, joined, never re-split."""
    segments: list[Segment] = []
    run: list[str] = []
    run_style = ""
    parsed: dict[str, Style] = {}
    for glyph, style in cells:
        if run and style != run_style:
            segments.append(Segment("".join(run), parsed.setdefault(run_style, Style.parse(run_style)) if run_style else None))
            run = []
        run_style = style
        run.append(glyph)
    if run:
        segments.append(Segment("".join(run), parsed.setdefault(run_style, Style.parse(run_style)) if run_style else None))
    return Strip(segments, width)


def cell_colour(mode: str, depth: int, family: int) -> str | None:
    """The ANSI colour a cell wears, or None for the terminal's default foreground.

    `depth` colours a whole level alike: everything at the same depth matches.
    `family` colours a whole subtree alike: every cell under the nth first-level
    branch wears one colour, so cells of different depths in one branch agree and
    cells at the same depth in different branches do not. The root and the first
    level read the same either way, and a family is offset past the first level's
    colour so no branch wears the colour of its own parent row.
    """
    if depth == 0:
        return None
    if mode == "family" and depth >= 2 and family >= 0:
        return DEPTH_COLORS[(family + 1) % len(DEPTH_COLORS)]
    return DEPTH_COLORS[(depth - 1) % len(DEPTH_COLORS)]


def node_style(colour: str | None, selected: bool) -> str:
    """ANSI colour names only — the terminal palette decides the actual colour.

    `colour` is None for the root, which keeps the terminal's default foreground;
    selection is a reverse video block, which inverts whatever fg/bg the terminal is
    already using.
    """
    # No bold anywhere: a terminal fakes it by emboldening the user's own face, which
    # smears the glyphs. Emphasis here is reverse video and ANSI colour, nothing else.
    parts: list[str] = [] if colour is None else [colour]
    if selected:
        parts.append("reverse")
    return " ".join(parts)


def build_grid(
    layout: Layout,
    selected: str | Collection[str],
    query: str = "",
    *,
    lead: str | None = None,
    colours: str = DEFAULT_COLOURS,
    depth_shift: int = 0,
    window: tuple[int, int, int, int] | None = None,
    taken: Collection[str] = (),
    lock_visible: bool = True,
    drop: str | None = None,
    drop_side: str | None = None,
) -> Grid:
    """`selected` is one id or a whole run of them; `lead` is the one the cursor
    is on. One selected cell is its own cursor, so a single selection needs no lead.

    `drop` is the cell a drag would land on. It is not part of `selected`: it wears the
    terminal's own foreground instead, frame and text, so a destination reads as somewhere the
    cells are going rather than as one more cell going with them. `drop_side` is the wall of that
    cell its connector comes through, which is drawn in full blocks with an arrow in the middle of
    it — the wall itself saying which way the branch arrives."""
    chosen = {selected} if isinstance(selected, str) else set(selected)
    if lead is None and len(chosen) == 1:
        lead = next(iter(chosen))
    grid = Grid(width=layout.width, height=layout.height, window=window)
    # A wall two boxes share keeps the style of whoever claims the cell first, so the cells the
    # cursor is on go first: at the tight spacings their walls run through their neighbours', and a
    # highlighted cell has to carry its whole perimeter in its own colour rather than in whichever
    # box happened to be drawn before it.
    # a box the window cannot reach is not drawn at all, and on a big map most of them cannot:
    # filtering before the sort is what makes the pass cost the screen instead of the document,
    # since the sort and the key function would otherwise be paid for every cell in the map
    boxes = (
        [box for box in layout.boxes.values() if _visible(box, window)]
        if window is not None
        else list(layout.boxes.values())
    )
    for box in sorted(
        boxes,
        key=lambda placed: (placed.node.id not in chosen, placed.y, placed.x),
    ):
        # A cell being renamed drops its selection block: the caret is the highlight
        # there, and a reverse-on-reverse caret would be invisible.
        editing = box.node.preview is not None
        colour = cell_colour(
            colours, box.depth + depth_shift, layout.families.get(box.node.id, -1)
        )
        chosen_here = box.node.id in chosen and not editing
        lead_here = box.node.id == lead
        frame = node_style(colour, chosen_here)
        # Selection is a block around the cell, never over its text: inverting the
        # letters fights the terminal's own colours, and an emoji mark comes out as a
        # block of reversed picture instead of a star. With the walls gone there is no
        # block left to draw, so the cursor's cell inverts and nothing else does.
        # A run of selected cells is filled in, all but the one the cursor is on: that one
        # keeps the walls reversed and its text plain, which is how a single cell looks, so
        # the cursor needs no mark of its own inside the block.
        inside = node_style(
            colour, chosen_here if not layout.walls else chosen_here and not lead_here
        )
        if box.node.id == drop:
            # the cell the press would land on: the terminal's default foreground, walls and text,
            # with no reverse and no depth colour — a lit destination, not a member of the set
            frame = node_style(None, False)
            inside = frame
        _draw_box(
            grid, box, frame, inside, query, walls=layout.walls, taken=taken, lock=lock_visible
        )
    # One vertical spine per parent per side, shared by all its children. Drawing a
    # separate line from the parent down to each child in turn costs n(n+1)/2 cells
    # for n children — a 4 000-sibling map spent four seconds rebuilding the grid on
    # every cursor move. The spine covers the same rows, once.
    # The destination's wall: blocks, and a reversed arrow in the middle of it. Held until after
    # the links are drawn, because a link is drawn into that same wall and would paint over the
    # arrow it is supposed to point at.
    wall: list[tuple[int, int, str, bool]] = []
    if drop is not None and drop_side is not None and layout.walls:
        landed = layout.box(drop)
        if landed is not None:
            wall = _drop_wall(landed, drop_side)
    spines: dict[tuple[str, int], tuple[int, int]] = {}
    for box in layout.boxes.values():
        if box.node.collapsed:
            continue
        if box.flow == COLUMN:
            # an outline hangs every child off one trunk, so the fan is drawn once for the parent
            # rather than a link at a time for each child
            below = [layout.boxes[c.id] for c in box.node.children if c.id in layout.boxes]
            if window is not None and not any(
                _link_visible(box, child, window) for child in below
            ):
                continue
            _draw_column_links(grid, box, below, walls=layout.walls)
            continue
        for child in box.node.children:
            child_box = layout.boxes.get(child.id)
            if child_box is None:
                continue
            # A link is drawn between the two cells it joins and nowhere else, so a pair whose
            # box misses the window draws nothing: testing the pair is a dozen comparisons
            # against drawing every edge in the document to have the window drop it.
            if window is not None and not _link_visible(box, child_box, window):
                continue
            _draw_link(
                grid, box, child_box, walls=layout.walls, spines=spines, bands=layout.bands
            )
    _draw_spines(grid, spines)
    grid.finalize()  # the edges become glyphs here, and would paint over the wall if it came first
    for x, y, char, reversed_cell in wall:
        # the arrow is the one cell turned round, so the eye finds the middle of the wall at once
        grid.put(x, y, char, node_style(None, reversed_cell))
    return grid


#: What each wall of a cell stands in for: the side, and the arrow that points at it.
DROP_ARROWS = {"top": "^", "bottom": "v", "left": "<", "right": ">"}

#: The wall a cell's children hang from, read off the direction the box's children flow. An
#: outline hangs them all off one trunk below, so its trunk stands in for "down".
CHILD_WALL = {"right": "right", "left": "left", "down": "bottom", "up": "top", "column": "bottom"}


def _drop_wall(box: Placed, side: str) -> list[tuple[int, int, str, bool]]:
    """The cells of a box's wall, as full blocks, with the arrow of its side in the middle.

    A wall is a line of one character where a thin border was, so the cell reads as a solid block on
    the side its children would hang from; the middle carries the arrow, and it is the only cell of
    the wall drawn reversed, which is what marks it as the one place the direction is said.
    """
    arrow = DROP_ARROWS[side]
    if side in ("left", "right"):
        x = box.x if side == "left" else box.right
        rows = list(range(box.y, box.bottom + 1))
        middle = rows[box.h // 2]
        return [(x, y, arrow if y == middle else "█", y == middle) for y in rows]
    y = box.y if side == "top" else box.bottom
    columns = list(range(box.x, box.right + 1))
    middle = columns[box.w // 2]
    return [(x, y, arrow if x == middle else "█", x == middle) for x in columns]


#: Pictures are cached per block of the map rather than per camera position. A caret moving
#: one column pans the camera by one, and a screen-sized picture rebuilt for that costs the
#: same as a document-sized one did before; a block covers the screen and a little more.
#:
#: The blocks are not square because the camera's moves are not: typing creeps sideways a
#: column at a time, while an arrow key re-centres on a cell up to twenty rows away. Measured
#: on a 120x40 screen over a 105-cell map, a picture rebuilt for 32x16 blocks costs 6.25 ms and
#: for 32x4 costs 5.15 ms, while the tall block buys a cache hit only for vertical moves of a
#: few rows, which navigation never makes.
BLOCK_X, BLOCK_Y = 32, 4


def cache_window(
    left: int, top: int, width: int, height: int
) -> tuple[int, int, int, int]:
    """The window a picture covers: the screen, rounded out to whole blocks."""
    x0 = (left // BLOCK_X) * BLOCK_X
    y0 = (top // BLOCK_Y) * BLOCK_Y
    x1 = -(-(left + width) // BLOCK_X) * BLOCK_X
    y1 = -(-(top + height) // BLOCK_Y) * BLOCK_Y
    return x0, y0, x1, y1


#: How far a link reaches outside the two boxes it joins: it leaves one wall and arrives at the
#: other, and its elbow stands up to three columns past a wall. A pair's reach is the boxes plus
#: this, which is what makes the test below safe rather than lucky.
LINK_REACH_X = 3
LINK_REACH_Y = 1


def _link_visible(
    parent: Placed, child: Placed, window: tuple[int, int, int, int]
) -> bool:
    """Whether anything drawn for a link between these two cells can fall inside the window.

    The stem, the elbow and the spine all live in and around the box that holds both cells, so a
    pair whose reach misses the window has nothing to say. A parent off the screen above with a
    child on it still passes, which is the case that matters: the spine has to come in from above.
    """
    left, top, right, bottom = window
    x0 = min(parent.x, child.x) - LINK_REACH_X
    x1 = max(parent.x + parent.w, child.x + child.w) + LINK_REACH_X
    y0 = min(parent.y, child.y) - LINK_REACH_Y
    y1 = max(parent.y + parent.h, child.y + child.h) + LINK_REACH_Y
    return x0 < right and x1 > left and y0 < bottom and y1 > top


def _visible(box: Placed, window: tuple[int, int, int, int]) -> bool:
    """Whether any of a box falls inside the window."""
    left, top, right, bottom = window
    return (
        box.x < right
        and box.x + box.w > left
        and box.y < bottom
        and box.y + box.h > top
    )


def _draw_spines(grid: Grid, spines: dict[tuple[str, int], tuple[int, int]]) -> None:
    for (_parent, column), (top, bottom) in spines.items():
        _vertical(grid, top, bottom, column)


def _marked(style: str) -> str:
    """A found word is drawn as a block, like a selection.

    Inside the selected cell the two blocks cancel out: the reader still sees the
    cell they picked, and a search that found something there is reported by the
    counter instead.
    """
    return style if "reverse" in style else f"{style} reverse"


def _mask(row: str, query: str) -> list[bool] | None:
    spans = find_all(row, query)
    if not spans:
        return None
    mask = [False] * len(row)
    for start, end in spans:
        for index in range(start, min(end, len(row))):
            mask[index] = True
    return mask


def _draw_box(
    grid: Grid,
    box: Placed,
    style: str,
    inside: str,
    query: str = "",
    walls: bool = True,
    taken: Collection[str] = (),
    lock: bool = True,
) -> None:
    """Draw a box as four walls that know which way they continue.

    Nothing here picks a glyph: a corner is "right and down", a side is "up and
    down", a rule is "left and right". `Grid.finalize` turns each cell's set of
    directions into the one character that fits, so a border shared with another
    box comes out as `├` / `┤` / `┬` / `┴` rather than as two rounded corners
    fighting over the same cell.
    """
    left, right = box.x, box.x + box.w - 1
    top, bottom = box.y, box.y + box.h - 1

    if walls:
        for x in range(left + 1, right):
            grid.add_edge(x, top, L | R, style)
        grid.add_edge(left, top, R | D, style)
        grid.add_edge(right, top, L | D, style)

        for y in range(top + 1, bottom):
            grid.add_edge(left, y, U | D, style)
            grid.add_edge(right, y, U | D, style)

        for x in range(left + 1, right):
            grid.add_edge(x, bottom, L | R, style)
        grid.add_edge(left, bottom, R | U, style)
        grid.add_edge(right, bottom, L | U, style)

        if box.node.preview is not None:
            # the cell being typed into: its left wall becomes one solid column, in the
            # colour the cell wears rather than in reversed video
            colour = style.replace(" reverse", "").strip()
            for y in range(top, bottom + 1):
                grid.edited[(left, y)] = colour

    inner = box.w - 2 if walls else box.w
    # the row carries its own padding, so the run starts at the first inner column
    text_x = left + 1 if walls else left
    text_y = top + 1 if walls else top
    lines = lines_of(box.node)
    # The mark takes the columns at the left of every row, and stands on the middle row: a
    # cell whose text is three lines says what it is about beside the middle of them.
    shift = mark_cells(box.node, taken)
    # an inverted cell keeps its mark out of the inversion: a picture has no colours to swap,
    # only colours to ruin
    plain = " ".join(part for part in inside.split() if part not in ("reverse", "underline"))
    for index, text in enumerate(lines):
        row = " " * (PAD + shift) + text + " " * max(0, inner - PAD - shift - cell_len(text))
        mask = _mask(row, query) or [False] * len(row)
        span = selection_span(box.node, index, taken)
        if span is not None:
            start = PAD + span[0]
            for column in range(start, min(start + (span[1] - span[0]), len(mask))):
                mask[column] = True
        grid.put_text(text_x, text_y + index, row, inside, mask)
    # The folded count stands at the far right of the box, on the row the mark would wear: the middle
    # of the text, so a cell of three lines says it from its own centre. It wears the link colour,
    # which is what makes it read as a number about the structure rather than part of the text.
    note = fold_note(box.node)
    if note:
        grid.put_text(
            text_x + inner - cell_len(note) - PAD, text_y + mark_row(box.node), note, LINK_COLOR
        )
    if box.node.id in taken:
        # the lock stands where the mark would, and blinks: it says what the map is doing rather than
        # what somebody decided, so it wears the colour a note about the structure wears
        if lock:
            grid.put_text(text_x + PAD, text_y + mark_row(box.node), LOCK, LINK_COLOR)
    elif box.node.mark:
        grid.put_text(
            text_x + PAD,
            text_y + mark_row(box.node),
            clean(box.node.mark),
            plain if "reverse" in inside else inside,
        )
    at = caret_cell(box, walls)
    if at is not None:
        grid.caret = (at[0], at[1], box.node.overwrite)


def caret_cell(box: Placed, walls: bool = True) -> tuple[int, int] | None:
    """The grid cell the caret of a cell being typed into hangs in, or None for a settled one.

    One place knows the arithmetic, so the picture and a repaint of it agree: the caret is
    the box's text origin, its mark's columns, and the line and column inside the text.
    """
    at = caret_pos(box.node)
    if at is None:
        return None
    line, column = at
    left = box.x + 1 if walls else box.x
    top = box.y + 1 if walls else box.y
    return left + PAD + mark_cells(box.node) + column, top + line


def caret_style(style: str, overwrite: bool) -> str:
    """Two cursors, two shapes: a filled block while inserting, an underline while
    overwriting, so the mode is visible at a glance rather than by remembering."""
    return f"{style} {'underline' if overwrite else CARET_STYLE}".strip()


def _draw_link(
    grid: Grid,
    parent: Placed,
    child: Placed,
    walls: bool = True,
    spines: dict[tuple[str, int], tuple[int, int]] | None = None,
    bands: dict[int, tuple[int, int]] | None = None,
) -> None:
    if child.flow in (DOWN, UP):
        _draw_stack_link(grid, parent, child, child.flow, walls=walls, bands=bands)
        return
    if child.flow == RIGHT:
        start = parent.x + parent.w
        end = child.x - 1
        leave_from = parent.x + parent.w - 1  # the parent's right wall
        arrive_at = child.x  # the child's left wall
        leaves, arrives = R, L
        mid = min(start + 2, max(start + 1, end))
    else:
        start = parent.x - 1
        end = child.x + child.w
        leave_from = parent.x  # the parent's left wall
        arrive_at = child.x + child.w - 1  # the child's right wall
        leaves, arrives = L, R
        mid = max(start - 2, min(start - 1, end))

    points = [(start, parent.cy), (mid, parent.cy), (mid, child.cy), (end, child.cy)]
    for (x1, y1), (x2, y2) in pairwise(points):
        if y1 == y2:
            _horizontal(grid, x1, x2, y1)
        elif spines is None:
            _vertical(grid, y1, y2, x1)
        else:
            # the vertical is shared with every sibling: widen this parent's spine
            key = (parent.node.id, mid)
            top, bottom = spines.get(key, (parent.cy, parent.cy))
            spines[key] = (min(top, y1, y2), max(bottom, y1, y2))

    # The line leaves one wall and arrives at the other, and both become a T
    # pointing at it — the same treatment the stacked shapes get. Without this
    # the connector stops a column short of the box and reads as unattached.
    if walls:
        grid.add_edge(leave_from, parent.cy, leaves, LINK_COLOR)
        grid.add_edge(arrive_at, child.cy, arrives, LINK_COLOR)


def _draw_column_links(
    grid: Grid, parent: Placed, children: list[Placed], walls: bool = True
) -> None:
    """The link an outline draws: one trunk under the parent, a stub into every child.

    This is the shape `tree` prints. The trunk stands one column in from the parent's left edge,
    so it leaves the parent's own footprint and cannot wander over a cousin, and every child hangs
    off it by a stub into its left wall. One vertical run serves all of them, so a child's stub is
    the only cell its own row costs.

    A link needs a row to travel in, which is why the layout keeps one blank row between a parent
    and its children.
    """
    if not children:
        return
    trunk = parent.x + (1 if walls else 0)
    top = parent.bottom + 1
    bottom = max(child.cy for child in children)
    # The trunk begins on the first row it owns. At the loose spacings that row is a blank one, so
    # the line starts there and the parent's own edge points into it. When the rows touch, the trunk
    # begins on the first child's row instead, and the cell above it is where the line came from, so
    # that first cell has to turn rather than stand.
    clearance = min(child.cy for child in children) - top
    for row in range(top, bottom + 1):
        bits = 0
        if row > top or clearance <= 0:
            bits |= U
        if row < bottom:
            bits |= D
        grid.add_link(trunk, row, bits)
    for child in children:
        if child.x - 1 > trunk:
            _horizontal(grid, trunk, child.x - 1, child.cy)
        if walls:
            grid.add_edge(child.x, child.cy, L, LINK_COLOR)
    if walls and clearance > 0:
        # a shared row already carries the child's top wall; an edge there would bend it
        grid.add_edge(trunk, parent.bottom, D, LINK_COLOR)


def _draw_stack_link(
    grid: Grid,
    parent: Placed,
    child: Placed,
    flow: str,
    walls: bool = True,
    bands: dict[int, tuple[int, int]] | None = None,
) -> None:
    """A link between two levels of a pyramid or a bush: down or up the page.

    The trunk turns in the gap between two *bands*, not between two boxes. A cell shorter than
    the tallest in its level leaves rows of the band beside it, and a trunk drawn in those rows
    runs into a cousin that owns them: the cousin's wall cuts the line in two. So the line
    leaves the box, travels down its own column to the band's edge, and only then turns.
    """
    down = flow == DOWN
    step = 1 if down else -1
    parent_edge = parent.bottom if down else parent.y
    child_edge = child.y if down else child.bottom
    bands = bands or {}
    pband = bands.get(parent.depth)
    cband = bands.get(child.depth)
    # the row the trunk turns in, and the last row it may reach: past the parent's band and
    # before the child's, so a cousin standing in its own band is never in the way
    turn = parent_edge + step if pband is None else (pband[1] + 1 if down else pband[0] - 1)
    limit = child_edge - step if cband is None else (cband[0] - 1 if down else cband[1] + 1)
    room = (limit - turn) * step

    if room < -1:
        # the bands leave no room between them: nothing to draw, and nothing to join
        return
    if room == -1:
        # the boxes are a row apart: their borders point at each other
        if walls:
            grid.add_edge(parent.cx, parent_edge, D if down else U, LINK_COLOR)
            grid.add_edge(child.cx, child_edge, U if down else D, LINK_COLOR)
        return

    mid = turn + step * min(1, room)

    if room == 0 and parent.cx == child.cx:
        # one row between two cells whose centres line up: that row is the whole line, and
        # there is no segment to draw it, so it is set by hand
        if walls:
            grid.add_edge(parent.cx, turn, U | D, LINK_COLOR)
        else:
            grid.add_link(parent.cx, turn, U | D)
    else:
        # down the cell's own column to the turn, across, then down the child's column
        points = [
            (parent.cx, parent_edge + step),
            (parent.cx, mid),
            (child.cx, mid),
            (child.cx, child_edge - step),
        ]
        for (x1, y1), (x2, y2) in pairwise(points):
            if y1 == y2:
                _horizontal(grid, x1, x2, y1)
            else:
                _vertical(grid, y1, y2, x1)

    # the trunk leaves the parent's edge and arrives at the child's
    if walls:
        grid.add_edge(parent.cx, parent_edge, D if down else U, LINK_COLOR)
        grid.add_edge(child.cx, child_edge, U if down else D, LINK_COLOR)


def _clip(first: int, second: int, low: int, high: int) -> tuple[int, int] | None:
    """The cells of a run from `first` to `second` that lie in [low, high), as a span.

    Both ends are cells, and both directions cover them: a run is drawn a pair at a time, each
    step touching the cell it leaves and the one it arrives at. Clipping the run rather than each
    cell it writes is what makes an off-window connector free: the span is empty and the loop
    that would have touched those characters never runs.

    The span comes back low end first whatever the direction, because the caller knows which way
    it was walking and a span clipped to a single cell has no direction left.
    """
    start, end = (first, second) if first <= second else (second, first)
    start, end = max(start, low), min(end, high - 1)
    return (start, end) if start <= end else None


def _horizontal(grid: Grid, x1: int, x2: int, y: int) -> None:
    if x1 == x2:
        return
    step = 1 if x2 > x1 else -1
    low, high = min(x1, x2), max(x1, x2)
    window = grid.window
    if window is not None:
        if not window[1] <= y < window[3]:
            return
        clipped = _clip(x1, x2, window[0], window[2])
        if clipped is None:
            return
        low, high = clipped
        # A run the window cut short still leaves its line going, so the cell at the cut keeps
        # that direction: one more step at each cut end writes it, and the picture drops the
        # cell that lies outside.
        if low > min(x1, x2):
            low -= 1
        if high < max(x1, x2):
            high += 1
    x1, x2 = (low, high) if step > 0 else (high, low)
    for x in range(x1, x2, step):
        grid.add_link(x, y, R if step > 0 else L)
        grid.add_link(x + step, y, L if step > 0 else R)


def _vertical(grid: Grid, y1: int, y2: int, x: int) -> None:
    if y1 == y2:
        return
    step = 1 if y2 > y1 else -1
    low, high = min(y1, y2), max(y1, y2)
    window = grid.window
    if window is not None:
        if not window[0] <= x < window[2]:
            return
        clipped = _clip(y1, y2, window[1], window[3])
        if clipped is None:
            return
        low, high = clipped
        if low > min(y1, y2):
            low -= 1
        if high < max(y1, y2):
            high += 1
    y1, y2 = (low, high) if step > 0 else (high, low)
    for y in range(y1, y2, step):
        grid.add_link(x, y, D if step > 0 else U)
        grid.add_link(x, y + step, U if step > 0 else D)


def render_text(
    grid: Grid,
    ox: int,
    oy: int,
    width: int,
    height: int,
    *,
    floaters: list[tuple[list[tuple[str, list[tuple[str, str]]]], str]] | None = None,
) -> Text:
    """The visible window as styled text.

    `floaters` are `(rows, style)` boxes pinned to the top-left of the *screen*, drawn after
    the camera has cropped the grid: an overlay that lived in grid coordinates would slide
    around as the map scrolled and lose its right edge with it.
    """
    caret = grid.caret
    screen: list[list[tuple[str, str]]] = []
    for y in range(oy, oy + height):
        line: list[tuple[str, str]] = []
        for x in range(ox, ox + width):
            if (x, y) in grid.wide:
                continue
            ch, style = grid.cells.get((x, y), (" ", ""))
            if caret is not None and x == caret[0] and y == caret[1]:
                # the character stays where it is and only its colours change, so a cursor
                # that is not part of the word never pushes it apart
                style = caret_style(style, caret[2])
            line.append((ch, style))
        screen.append(line)
    for rows, style in floaters or []:
        paint_box(screen, rows, style)

    out = Text()
    for index, line in enumerate(screen):
        run: list[str] = []
        run_style: str | None = None
        for ch, style in line:
            if run and style != run_style:
                out.append("".join(run), run_style or "")
                run = []
            run_style = style
            run.append(ch)
        if run:
            out.append("".join(run), run_style or "")
        if index != len(screen) - 1:
            out.append("\n")
    return out


def paint_box(
    screen: list[list[tuple[str, str]]],
    sections: list[tuple[str, list[tuple[str, str]]]],
    style: str = LINK_COLOR,
) -> None:
    """Draw titled sections of `(label, value)` rows as a box at the top-left of a screen.

    A title sits alone on its line, sections are parted by one empty line, and the box is as
    wide as its longest line but never wider than the screen it is painted on.
    """
    if not sections or not screen:
        return
    body: list[str] = []
    for index, (title, rows) in enumerate(sections):
        if index:
            body.append("")
        body.append(f" {title}")
        body.extend(f"   {label.ljust(8)} {value}" for label, value in rows)

    width = max(cell_len(line) for line in body) + 2
    height = len(body) + 2

    def put(x: int, y: int, ch: str) -> None:
        if 0 <= y < len(screen) and 0 <= x < len(screen[y]):
            screen[y][x] = (ch, style)

    top = min(width - 1, (len(screen[0]) - 1) if screen[0] else 0)
    put(0, 0, "╭")
    for x in range(1, top):
        put(x, 0, "─")
    put(top, 0, "╮")
    for index, line in enumerate(body, start=1):
        if index >= len(screen) - 1:
            break
        put(0, index, "│")
        put(top, index, "│")
        # the box is opaque: cells behind it are covered, not read through
        for x in range(1, top):
            put(x, index, " ")
        column = 1
        # a base glyph and the selectors after it are one thing on screen: the cluster goes in
        # a single cell and the columns it covers are reserved as empty
        for cluster in clusters(line):
            cluster_width = cell_len(cluster)
            if column + cluster_width > top:
                break
            put(column, index, cluster)
            for extra in range(1, cluster_width):
                put(column + extra, index, "")
            column += cluster_width
    bottom = min(height - 1, len(screen) - 1)
    put(0, bottom, "╰")
    for x in range(1, top):
        put(x, bottom, "─")
    put(top, bottom, "╯")
