"""Tree layout: assign every node a box on a character grid.

Six shapes, all of them a packing of the same tree:

- `spider`  — the root's children fan out both sides: the first half down the
  right, the second half down the left, so reading the map top to bottom matches
  the order in the tree; each subtree gets a band and a parent is centred on it.
- `branch`  — the same, but every child hangs to the right of its parent, so the
  map reads like a table of contents down the left margin.
- `pyramid` — the root sits at the top and children stack below it.
- `bush`    — the same, upside down: the root is at the bottom and the branches
  grow upwards.
- `column`  — the shape `tree(1)` prints: a cell's children stand below it, one
  indent to the right, depth first, so the map reads as an indented outline.

`side` is the left/right half a box lives on (only the spider uses both), and
`flow` is the direction a box's children hang in, which is what the renderer
uses to draw the link.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from rich.cells import cell_len

from .model import DEFAULT_LAYOUT, LAYOUTS, Node
from .text import clean, clean_text, expand_tabs, text_width

#: Columns between a box and what hangs off it, and rows between siblings.
#: Sideways shapes need the columns: that is where the connector runs. Stacked
#: shapes put the siblings side by side, where a column is expensive, so they
#: start twice as close and spend the extra space on the rows instead.
GAP_X = 5
STACK_GAP_X = 2
GAP_Y = 1
PAD = 1
BOX_H = 3
#: Columns a column layout steps right per level at the default spacing.
COLUMN_STEP = 3

#: The direction a box's children hang in.
RIGHT, LEFT, DOWN, UP = "right", "left", "down", "up"
#: A column layout's children hang below and to the right, off one trunk: its own flow, because
#: the renderer draws it as the outline `tree` prints rather than as a centred elbow.
COLUMN = "column"

# How far the spacing controls may push the gaps. The tight end has four steps, each
# a picture of its own: -1 is the default look, -2 pulls the walls together, -3 drops
# them and leaves a column between cells, -4 keeps one column and drops the rest.
MIN_SPACING = -5
#: From here down a cell is its text: no walls, one row.
BARE_SPACING = -3
MAX_SPACING = 12


@dataclass(frozen=True)
class Gaps:
    """Blank columns between neighbours, and blank rows between levels.

    A negative `x` means neighbours *share* a column: at the tightest settings a
    run of siblings is drawn as one wall with partitions, which is what marks
    them as siblings rather than as cells that merely happen to sit together.
    """

    x: int = GAP_X
    y: int = GAP_Y
    #: False at the tightest spacing: a cell is its text, with no walls and no box.
    walls: bool = True
    #: The cells other instances have open. Each wears a lock where its mark would stand, so it is as
    #: wide as the wider of the two: the columns are reserved whether or not the lock is showing, or
    #: the map would reflow twice a second as it blinked.
    taken: Collection[str] = ()


def gaps_for(
    spacing: int, layout: str = DEFAULT_LAYOUT, taken: Collection[str] = ()
) -> Gaps:
    """The gaps for a spacing setting in a given shape.

    Zero is the default look. Tightening the sideways shapes takes a column out
    each time. The stacked ones go from two columns straight to a shared wall,
    because one column between two boxes is just two walls standing apart; the
    last step then takes the blank row out from between the levels.

    Clamped here as well as in the app, so the layout itself can never be asked
    for a setting that collapses or explodes.
    """
    spacing = max(MIN_SPACING, min(MAX_SPACING, spacing))
    # The tight end is written out rather than computed: four steps, four pictures.
    # A connector needs a column to be read in, so each step down takes one column and
    # no more: from the default look to the floor, four, three, three, two, one. The
    # third step is the bare version of the second with a column more air, because a cell
    # without walls reads tighter than its gaps suggest.
    tight = {  # spacing: (sideways shapes, stacked shapes)
        -1: (GAP_X - 1, 1),
        -2: (GAP_X - 2, 0),
        -3: (GAP_X - 2, 2),
        -4: (GAP_X - 3, 1),
        -5: (GAP_X - 4, 0),
    }
    # A walled cell is three rows tall and a bare one is a single row, so the first bare
    # step keeps a blank row between levels: three rows of box become two lines of text
    # rather than one hard on top of the other.
    tight_y = {-1: 0, -2: 0, -3: 1, -4: 0, -5: 0}
    if layout == "column":
        # The indent is the step a level takes to the right, not a gap between two boxes, so it has
        # its own scale. From -3 up it steps one column further than the bare arithmetic puts it,
        # which is what gives the trunk and its stub a column each to be read in.
        bare = spacing <= BARE_SPACING
        x = max(2 if bare else 1, COLUMN_STEP + spacing)
        if spacing >= BARE_SPACING:
            x += 1
        if spacing >= -2:
            # from here the cells stand apart instead of sharing a border row, so the step grows
            # once more to keep the trunk and the stub apart from the walls
            x += 1
        # Rows are the shape's own ladder, because a trunk needs a row to stand in: -2 shares a
        # border row between the cells of a level, as every other shape does at -2; -5 has no row
        # to spare and lets the texts touch; -4 and -3 keep the one blank row the shape was drawn
        # with.
        y = {-5: 0, -4: 1, -3: 1, -2: -1}.get(spacing, max(-1, GAP_Y + spacing))
        return Gaps(walls=not bare, x=x, y=y, taken=taken)
    if layout in ("spider", "branch", "branch-left"):
        x = tight.get(spacing, (max(1, GAP_X + spacing), 0))[0]
    elif spacing >= 0:
        x = STACK_GAP_X + spacing
    else:
        x = tight.get(spacing, (0, 0))[1]
    return Gaps(
        walls=spacing > BARE_SPACING,
        x=x,
        taken=taken,
        # -1 lets two boxes share a border row: they touch, but each keeps its own
        # text row. With the walls gone a cell is a single row, so the floor needs a
        # row of its own instead of sharing the row that held two borders.
        y=tight_y.get(spacing, 0) if spacing <= BARE_SPACING else max(-1, GAP_Y + spacing),
    )


def fold_note(node: Node) -> str:
    """The children count a folded cell wears, `"+3"`, or nothing when it is open.

    One function so the row that draws it and the renderer that colours it cannot
    disagree about what it says.
    """
    # Editing the cell does not change the fact the count reports: a folded cell stays folded while
    # its text is being typed into, so the count stays on the box too.
    if not node.children or not node.collapsed:
        return ""
    return f"+{len(node.children)}"


def lines_of(node: Node) -> list[str]:
    """What the cell says, one entry per row, without the mark.

    A cell may hold several lines, so the box grows downwards with them. A tab in the text is
    expanded here, once, so the box is drawn and measured against the same columns the reader
    sees. Two things are not part of this: the mark stands beside the text on its middle row
    (`mark_cells` is the width it takes), and a folded cell's count stands at the far right of the
    box on the same row (`fold_note`, and `box_width` reserves its columns).
    """
    if node.preview is not None:
        text = clean_text(node.preview)
    else:
        # An empty cell is a cell: it keeps its place in the drawing and says so, the way
        # an empty cut on the stack always has. The placeholder is what the screen shows,
        # never what the file holds.
        text = clean_text(node.text or "").strip() or "(empty)"
    return expand_tabs(text).split("\n")


#: What a cell wears while another instance has it open. Two columns wide, like the emoji marks it
#: stands among, and drawn in the link colour so it reads as a state of the map rather than a mark
#: somebody chose.
LOCK = "🔒"


def mark_cells(node: Node, taken: Collection[str] = ()) -> int:
    """The columns a mark takes at the left of its cell: the glyph and a space after it.

    A cell another instance has open wears a lock in that place instead, so it takes the room the
    wider of the two needs: a cell whose mark is one letter grows to hold the lock, and one with an
    emoji mark already has the room.
    """
    mark = cell_len(clean(node.mark)) + 1 if node.mark else 0
    if node.id in taken:
        return max(mark, cell_len(LOCK) + 1)
    return mark


def mark_row(node: Node) -> int:
    """Which row of the text the mark stands beside: the middle one, upper when even."""
    return (len(lines_of(node)) - 1) // 2


def label(node: Node) -> str:
    """The whole cell as one string: search reads this, and a mark is part of what it says."""
    lines = lines_of(node)
    if node.mark:
        lines = [f"{clean(node.mark)} {lines[0]}", *lines[1:]]
    return "\n".join(lines)


def selection_span(
    node: Node, line: int, taken: Collection[str] = ()
) -> tuple[int, int] | None:
    """The selected columns of display line `line`, in cells, or None.

    The mark rides on the first line, so its width shifts the columns there; the
    span itself is in buffer coordinates, which are one line shorter than the drawn
    box by the borders.
    """
    if node.preview is None or node.sel is None:
        return None
    text = clean_text(node.preview)
    rows = text.split("\n")
    if line >= len(rows):
        return None
    offset = sum(len(row) + 1 for row in rows[:line])
    end_of_line = offset + len(rows[line])
    start, end = node.sel
    low, high = max(start, offset), min(end, end_of_line)
    if low >= high:
        return None
    left = text_width(text[offset:low])
    right = text_width(text[offset:high])
    # the mark's column is reserved on every line, so the text of every line starts past it
    shift = mark_cells(node, taken)
    return left + shift, right + shift


def box_width(node: Node, walls: bool = True, taken: Collection[str] = ()) -> int:
    edge = 2 if walls else 0
    width = max((cell_len(line) for line in lines_of(node)), default=0) + 2 * PAD + edge
    width += mark_cells(node, taken)
    # the count keeps its columns at the right of the box, with the same breath before the wall that
    # the text has, so a long cell never runs into it
    note = fold_note(node)
    if note:
        width += cell_len(note) + PAD
    # No extra column for the caret: a cell being typed into is the same width as a settled
    # one, so entering it does not stretch it. At the end of the text the caret sits on the
    # right wall, which shows it without a column of its own.
    return width


def box_height(node: Node, walls: bool = True) -> int:
    """A border, the text, and a border; only the text when there are no walls."""
    return len(lines_of(node)) + (2 if walls else 0)


def caret_pos(node: Node) -> tuple[int, int] | None:
    """(row, column in cells) of the renaming caret, inside the box's text."""
    if node.preview is None or node.caret is None:
        return None
    buffer = clean_text(node.preview)
    caret = max(0, min(node.caret, len(buffer)))
    line = buffer.count("\n", 0, caret)
    start = buffer.rfind("\n", 0, caret) + 1
    return line, text_width(buffer[start:caret])


def index_at(node: Node, row: int, column: int) -> int | None:
    """The text index a point inside a cell would put the caret at: `caret_pos` the other way.

    A column past the end of a line lands at its end; a row past the last line lands at the end of
    the text; a row above the first lands at its beginning. Tabs are measured by the same rule
    `caret_pos` measures them with, so a press and the caret agree about where a column is.
    """
    if node.preview is None:
        return None
    text = clean_text(node.preview)
    lines = text.split("\n")
    if row < 0:
        return 0
    if row >= len(lines):
        return len(text)
    offset = sum(len(line) + 1 for line in lines[:row])
    taken = 0
    for index, char in enumerate(lines[row]):
        wide = text_width(char)
        if taken + wide > column:
            return offset + index
        taken += wide
    return offset + len(lines[row])


def subtree_height(node: Node, gap_y: int = GAP_Y, walls: bool = True) -> int:
    """How tall a subtree is when its children stack vertically (side layouts)."""
    own = box_height(node, walls)
    if node.collapsed or not node.children:
        return own
    total = sum(subtree_height(child, gap_y, walls) for child in node.children)
    total += gap_y * (len(node.children) - 1)
    return max(own, total)


@dataclass
class Placed:
    node: Node
    x: int
    y: int
    w: int
    h: int
    depth: int
    #: +1 when the box hangs off the right of the root, -1 when off the left.
    side: int
    #: Which way this box's children hang: right/left/down/up.
    flow: str = RIGHT

    @property
    def right(self) -> int:
        return self.x + self.w - 1

    @property
    def bottom(self) -> int:
        return self.y + self.h - 1

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


@dataclass
class Layout:
    boxes: dict[str, Placed]
    width: int
    height: int
    #: id -> the index of the first-level branch it hangs under (-1 for the root).
    #: The family colouring reads it; nothing else does.
    families: dict[str, int] = field(default_factory=dict)
    #: False at the tightest spacing, where a cell is its text and nothing else.
    walls: bool = True
    #: For the stacked shapes only: the first and last row each level occupies. A cell
    #: shorter than its level leaves rows of the band at its sides, and a connector drawn in
    #: those rows is drawn inside a cousin's box.
    bands: dict[int, tuple[int, int]] = field(default_factory=dict)

    def box(self, node_id: str) -> Placed | None:
        return self.boxes.get(node_id)

    def hit(self, x: int, y: int) -> str | None:
        """The cell drawn at this point, or None where the picture is empty.

        A box keeps its edges inside itself, so two cells on neighbouring rows both claim the
        seam between them. The deeper cell is the one drawn over the other, so it is the one the
        point belongs to; a wall does not answer for the room beside it.
        """
        found: Placed | None = None
        for box in self.boxes.values():
            if box.x <= x <= box.right and box.y <= y <= box.bottom:
                if found is None or box.depth > found.depth:
                    found = box
        return found.node.id if found is not None else None


def compute(
    root: Node, spacing: int = 0, layout: str = DEFAULT_LAYOUT, taken: Collection[str] = ()
) -> Layout:
    return compute_with(root, gaps_for(spacing, layout, taken), layout)


def families_of(root: Node) -> dict[str, int]:
    """Which branch under the root each cell belongs to, by id.

    The root itself is -1 and every cell below a first-level child carries that
    child's index, however deep it is — that is what makes a subtree one family.
    """
    families: dict[str, int] = {root.id: -1}
    for index, child in enumerate(root.children):
        for node in child.walk():
            families[node.id] = index
    return families


def compute_with(root: Node, gaps: Gaps, layout: str = DEFAULT_LAYOUT) -> Layout:
    if layout not in LAYOUTS:
        layout = DEFAULT_LAYOUT
    boxes: dict[str, Placed] = {}

    if layout == "column":
        _place_column(boxes, root, gaps)
    elif layout in ("pyramid", "bush"):
        flow = DOWN if layout == "pyramid" else UP
        _place_stack(boxes, root, gaps, flow)
    else:
        root_width = box_width(root, gaps.walls, gaps.taken)
        root_height = box_height(root, gaps.walls)
        root_box = Placed(root, -root_width // 2, -(root_height // 2), root_width, root_height, 0, 1, RIGHT)
        boxes[root.id] = root_box
        if root.children and not root.collapsed:
            if layout == "spider":
                # First half down the right, second half down the left. Splitting
                # the list instead of alternating it keeps document order and
                # reading order the same: ↓ walks a side without hopping across
                # the root, and the jump happens once, where the sides meet.
                split = (len(root.children) + 1) // 2
                _place_children(boxes, root_box, root.children[:split], 1, gaps, RIGHT)
                _place_children(boxes, root_box, root.children[split:], -1, gaps, LEFT)
            elif layout == "branch-left":
                # the mirror of branch: the root sits at the right edge and every
                # child, at every depth, unfolds to its left
                _place_children(boxes, root_box, root.children, -1, gaps, LEFT)
            else:  # branch: every child, at every depth, hangs to the right
                _place_children(boxes, root_box, root.children, 1, gaps, RIGHT)

    min_x = min(box.x for box in boxes.values())
    min_y = min(box.y for box in boxes.values())
    if min_x or min_y:
        for box in boxes.values():
            box.x -= min_x
            box.y -= min_y

    width = max(box.right for box in boxes.values()) + 1
    height = max(box.bottom for box in boxes.values()) + 1
    # A level's band is the rows its cells share: the tallest cell in a level covers all of
    # them, whichever edge the shape aligns on, so the boxes themselves say where it is.
    bands: dict[int, tuple[int, int]] = {}
    if layout in ("pyramid", "bush"):
        for placed in boxes.values():
            top, bottom = bands.get(placed.depth, (placed.y, placed.bottom))
            bands[placed.depth] = (min(top, placed.y), max(bottom, placed.bottom))
    return Layout(boxes, width, height, families_of(root), walls=gaps.walls, bands=bands)


def compute_stack(
    entries: Sequence[Node], spacing: int = 0, taken: Collection[str] = ()
) -> Layout:
    """The cut stack as a picture: newest at the top, one blank row between
    entries, and each entry's branch hanging to the right of it.

    Every entry is laid out on its own — with the branch shape, so its children
    read left to right — and then stacked, which is what makes the panel a list of
    bubbles rather than a tree with an invisible root.
    """
    boxes: dict[str, Placed] = {}
    families: dict[str, int] = {}
    width = 0
    height = 0
    for entry in entries:
        layer = compute(entry, spacing, "branch", taken)
        for box in layer.boxes.values():
            boxes[box.node.id] = Placed(
                box.node, box.x, box.y + height, box.w, box.h, box.depth, 1, RIGHT
            )
        width = max(width, layer.width)
        height += layer.height + 1
        families.update(layer.families)  # each entry is a root of its own layer
    return Layout(boxes, width, max(0, height - 1), families, walls=gaps_for(spacing).walls)


def _place_children(
    boxes: dict[str, Placed],
    parent: Placed,
    children: list[Node],
    side: int,
    gaps: Gaps,
    flow: str,
) -> None:
    if not children:
        return
    near_x = parent.x + parent.w + gaps.x if side > 0 else parent.x - gaps.x
    heights = [subtree_height(child, gaps.y, gaps.walls) for child in children]
    total = sum(heights) + gaps.y * (len(heights) - 1)
    top = parent.cy - total // 2
    for child, height in zip(children, heights):
        _place_subtree(boxes, child, near_x, top + height // 2, side, parent.depth + 1, gaps, flow)
        top += height + gaps.y


def _place_subtree(
    boxes: dict[str, Placed],
    node: Node,
    x: int,
    cy: int,
    side: int,
    depth: int,
    gaps: Gaps,
    flow: str,
) -> None:
    width = box_width(node, gaps.walls, gaps.taken)
    left = x if side > 0 else x - width
    height = box_height(node, gaps.walls)
    box = Placed(node, left, cy - height // 2, width, height, depth, side, flow)
    boxes[node.id] = box
    if node.children and not node.collapsed:
        _place_children(boxes, box, node.children, side, gaps, flow)


def _walk(root: Node):
    """Every node under `root`, root included, without recursion."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(node.children)


def _place_column(boxes: dict[str, Placed], root: Node, gaps: Gaps) -> None:
    """Place an outline: every cell below its parent and one indent to the right.

    Document order, depth first: a cell is followed by its own subtree and then by its next
    sibling, the way `tree` prints a directory. Columns depend on depth alone, which is what
    makes every cell of one level stand in the same column and lets a parent's children hang
    from one trunk; rows are counted as the walk goes, so a cell is as tall as its own text.

    The indent is fixed rather than measured from the parent's width. A wide parent simply has
    its children under it, on their own rows, and the picture still reads as one branch; an
    indent that grew with every wide cell would walk a deep map off the right of the screen.
    """
    row = 0
    pending = [(root, 0, 0)]
    while pending:
        node, x, depth = pending.pop()
        width = box_width(node, gaps.walls, gaps.taken)
        height = box_height(node, gaps.walls)
        boxes[node.id] = Placed(node, x, row, width, height, depth, 1, COLUMN)
        row += height + gaps.y
        if node.children and not node.collapsed:
            # reversed, because the children are taken off the end of one stack: the first child
            # has to be the first one placed
            for child in reversed(node.children):
                pending.append((child, x + gaps.x, depth + 1))


def _place_stack(boxes: dict[str, Placed], root: Node, gaps: Gaps, flow: str) -> None:
    """Place a whole pyramid (flow=down) or bush (flow=up).

    Levels are fixed rows, so only the columns have to be solved. That is done by
    `_stack_outline`, which packs each row of siblings against the *outline* of
    the subtrees already placed rather than against a reserved rectangle: a child
    with wide grandchildren no longer leaves an empty band beside its own narrow
    box. The parent ends up centred between its first and last child.
    """
    offsets: dict[str, int] = {}  # child id -> offset from its parent's centre
    depths: dict[str, int] = {}
    _stack_outline(root, 0, gaps, offsets, depths)

    # A level is as tall as its tallest cell, so a cell with three lines does not
    # overlap the level below it.
    level_height: dict[int, int] = {}
    for node in _walk(root):
        depth = depths.get(node.id, 0)
        level_height[depth] = max(level_height.get(depth, 0), box_height(node, gaps.walls))
    top_of: dict[int, int] = {}
    running = 0
    for depth in range(max(level_height, default=0) + 1):
        top_of[depth] = running
        running += level_height.get(depth, 0) + gaps.y

    centres: dict[str, int] = {root.id: 0}
    pending = [root]
    while pending:
        node = pending.pop()
        centre = centres[node.id]
        width = box_width(node, gaps.walls, gaps.taken)
        height = box_height(node, gaps.walls)
        depth = depths[node.id]
        top = top_of.get(depth, 0)
        # Downwards, a level starts at its top; upwards, it ends at its bottom, so
        # the cells of one row still line up with the links that join them.
        y = top if flow == DOWN else -(top + level_height.get(depth, height))
        boxes[node.id] = Placed(node, centre - width // 2, y, width, height, depth, 1, flow)
        for child in node.children:
            if child.id in offsets:
                centres[child.id] = centre + offsets[child.id]
                pending.append(child)


def _separation(gaps: Gaps, level: int) -> int:
    """Distance from the right edge of one subtree to the left edge of the next.

    A positive gap clears that many blank columns; a negative one overlaps, which
    is the shared wall. At the sibling's own level the setting stands as it is.
    Below it a column is always kept, because those cells have different parents
    — two cousins must never merge the way two siblings do.
    """
    if gaps.x < 0 and level:
        return 2  # one blank column: enough to read as two walls, not one
    return gaps.x + 1


def _stack_outline(
    node: Node,
    depth: int,
    gaps: Gaps,
    offsets: dict[str, int],
    depths: dict[str, int],
) -> dict[int, tuple[int, int]]:
    """Pack a subtree with its own centre at column 0; return its outline.

    The outline maps a level to the leftmost and rightmost column the subtree
    reaches there, measured from the node's centre. Siblings are separated by the
    minimum shift that keeps those outlines `gaps.x` apart at every level, which
    is what removes the wasted band a rectangle packer leaves behind.

    `offsets` collects each child's column relative to its parent's centre.
    """
    width = box_width(node, gaps.walls, gaps.taken)
    half = width // 2
    depths[node.id] = depth
    own = (-half, width - 1 - half)

    if node.collapsed or not node.children:
        return {0: own}

    placed: dict[int, tuple[int, int]] = {}  # level -> extent of children so far
    columns: list[int] = []
    for index, child in enumerate(node.children):
        outline = _stack_outline(child, depth + 1, gaps, offsets, depths)
        shift = 0
        if index:
            for level, (left, _right) in outline.items():
                reached = placed.get(level)
                if reached is not None:
                    # both extents are cell columns, so clearing by a gap means
                    # starting one past it; a negative gap is deliberate overlap
                    shift = max(shift, reached[1] + _separation(gaps, level) - left)
        columns.append(shift)
        for level, (left, right) in outline.items():
            moved = (left + shift, right + shift)
            reached = placed.get(level)
            placed[level] = moved if reached is None else (
                min(reached[0], moved[0]),
                max(reached[1], moved[1]),
            )

    middle = (columns[0] + columns[-1]) // 2
    for child, column in zip(node.children, columns):
        offsets[child.id] = column - middle

    outline = {0: own}
    for level, (left, right) in placed.items():
        outline[level + 1] = (left - middle, right - middle)
    return outline
