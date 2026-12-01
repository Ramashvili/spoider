"""Write a map as an SVG: the picture the renderer already drew, as a file.

Nothing here decides layout, colour or wording. `compose` takes the cells the renderer
produced, gives the cut stack a column of its own when asked, adds a caption, and moves the
origin to zero so a left branch is inside the picture rather than hanging off it. `svg` turns
that into text.
"""

from __future__ import annotations

import errno
import os
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .files import write_atomic
from .formats import ExportError
from .layout import compute, compute_stack
from .model import MindMap
from .palettes import (
    PALETTES,
    Font,
    Ink,
    Palette,
    bundled,
    by_name,
    embedded,
    font_by_name,
    fonts,
    ink,
    is_truetype,
    metrics,
)
from .render import Grid, build_grid
from .text import cell_len, counted

#: Cell size in multiples of the type size, used only when a face will not say. A face that
#: does say gets its own advance and line height, so the boxes and the text agree.
CELL_WIDTH = 0.6
CELL_HEIGHT = 1.4

#: The type size a picture is drawn at. Not a question worth asking: every coordinate is a
#: multiple of it, so a different size writes the same drawing with bigger numbers.
FONT_SIZE = 12.0

#: Blank cells around the picture, and between the map and the stack column. Two, so a
#: box edge is visibly inside the picture rather than a hairline from its border.
MARGIN = 5
GAP = 3


@dataclass(frozen=True)
class Sheet:
    """One picture: the cells, the caption under them, and how to draw them."""

    grid: Grid
    caption: str
    palette: Palette
    font: Font

    @property
    def width(self) -> int:
        return self.grid.width

    @property
    def height(self) -> int:
        return self.grid.height


def _normalised(grid: Grid) -> Grid:
    """The same picture with its top-left cell at (0, 0).

    A layout is free to place a left branch at negative coordinates, which is right while a
    camera decides what to show and wrong for a file: everything left of zero would be cut
    off the picture instead of sitting in the margin.
    """
    points = [*grid.cells, *grid.edges, *grid.links]
    if not points:
        return grid
    left = min(x for x, _y in points)
    top = min(y for _x, y in points)
    if left == 0 and top == 0:
        return grid
    out = Grid(
        width=max(x for x, _y in points) - left + 1,
        height=max(y for _x, y in points) - top + 1,
    )
    for (x, y), value in grid.cells.items():
        out.cells[(x - left, y - top)] = value
    for (x, y), value in grid.edges.items():
        out.edges[(x - left, y - top)] = value
    for (x, y), value in grid.links.items():
        out.links[(x - left, y - top)] = value
    out.wide.update((x - left, y - top) for x, y in grid.wide)
    out.text.update((x - left, y - top) for x, y in grid.text)
    return out


def _paste(target: Grid, source: Grid, at_x: int, at_y: int) -> None:
    for (x, y), value in source.cells.items():
        target.cells[(at_x + x, at_y + y)] = value
    for (x, y), value in source.edges.items():
        target.edges[(at_x + x, at_y + y)] = value
    for (x, y), value in source.links.items():
        target.links[(at_x + x, at_y + y)] = value
    target.wide.update((at_x + x, at_y + y) for x, y in source.wide)


def compose(*, document: MindMap, palette: Palette, font: Font, with_stack: bool = True) -> Sheet:
    """The map, the stack beside it when asked for, and a caption counting what it holds.

    There is no cursor and no search highlight: this is a picture of the document, so what a
    person was doing when they asked for it leaves no trace in it.
    """
    layout = compute(document.root, document.spacing, document.layout)
    main = _normalised(build_grid(layout, selected=(), colours=document.colours).finalize())

    entries = list(reversed(document.cut_stack))
    panel = (
        _normalised(
            build_grid(
                compute_stack(entries, document.spacing), selected=(), colours="depth"
            ).finalize()
        )
        if with_stack and entries
        else None
    )

    width = MARGIN * 2 + main.width + (GAP + panel.width if panel is not None else 0)
    caption = counted(document.count(), "cell") + (
        f", {counted(len(entries), 'cut')}" if panel is not None else ""
    )
    picture = Grid(width=width, height=main.height + MARGIN * 3)

    _paste(picture, main, MARGIN, MARGIN)
    if panel is not None:
        _paste(picture, panel, MARGIN + main.width + GAP, MARGIN)
    picture.put_text(MARGIN, MARGIN + main.height + MARGIN, caption, "bright_black")
    picture.finalize()
    # the canvas is measured from the cells that are really there, not from the arithmetic
    # that placed them: a picture whose right edge touches a box is a picture that lost its
    # margin somewhere no one was looking
    return Sheet(grid=_framed(picture), caption=caption, palette=palette, font=font)


def _framed(grid: Grid) -> Grid:
    """The picture with `MARGIN` cells of air on all four sides, measured from its content."""
    if not grid.cells:
        return grid
    widest = max(x for x, _y in grid.cells)
    deepest = max(y for _x, y in grid.cells)
    out = Grid(width=max(grid.width, widest + 1 + MARGIN), height=max(grid.height, deepest + 1 + MARGIN))
    for (x, y), value in grid.cells.items():
        out.cells[(x, y)] = value
    for (x, y), value in grid.edges.items():
        out.edges[(x, y)] = value
    for (x, y), value in grid.links.items():
        out.links[(x, y)] = value
    out.wide.update(grid.wide)
    return out


def _rows(sheet: Sheet) -> dict[int, list[tuple[int, str, Ink]]]:
    """The sheet's cells grouped by row, each row left to right, in one pass.

    Grouping once is what keeps an export from cost growing faster than the map: sorting the whole
    cell dictionary for every row is rows times the work, and the file may hold thousands of cells.
    """
    rows: dict[int, list[tuple[int, str, Ink]]] = {}
    for (x, y), (ch, style) in sorted(sheet.grid.cells.items(), key=lambda item: item[0][::-1]):
        rows.setdefault(y, []).append((x, ch, ink(sheet.palette, style)))
    return rows


def _spans(cells: list[tuple[int, str, Ink]]) -> list[tuple[int, int, Ink]]:
    """The row's cells joined into spans that share an ink and touch each other.

    A span comes with the number of *cells* it covers, not the number of characters: an emoji is
    one character and two cells, and a span measured in characters would come up a cell short for
    every one of them. Spans are what reverse video is painted on.
    """
    spans: list[list] = []
    for x, ch, current in cells:
        width = cell_len(ch)
        if spans and spans[-1][2] == current and spans[-1][3] == x:
            spans[-1][1] += width
            spans[-1][3] = x + width
        else:
            spans.append([x, width, current, x + width])
    return [(start, cells, current) for start, cells, current, _end in spans]


def svg(sheet: Sheet) -> str:
    """The sheet as an SVG document: text where the text is, rectangles under reverse video."""
    advance, line = (
        metrics(str(sheet.font.path)) if sheet.font.path is not None else (CELL_WIDTH, CELL_HEIGHT)
    )
    cell_w = FONT_SIZE * advance
    cell_h = FONT_SIZE * line
    width = sheet.width * cell_w
    height = sheet.height * cell_h
    baseline = cell_h * 0.78

    family = sheet.font.families
    face = ""
    if sheet.font.path is not None and is_truetype(str(sheet.font.path)):
        payload = embedded(str(sheet.font.path))
        face = (
            "<style>@font-face{font-family:'Spoider Export';"
            f"src:url(data:font/ttf;base64,{payload}) format('truetype')"
            "}</style>"
        )
        family = "Spoider Export, " + family

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.2f}" height="{height:.2f}" '
            f'viewBox="0 0 {width:.2f} {height:.2f}">'
        ),
        *( [face] if face else [] ),
        f'<rect width="{width:.2f}" height="{height:.2f}" fill="{sheet.palette.background}"/>',
        (
            f"<g font-family={quoteattr(family)} "
            f'font-size="{FONT_SIZE:.2f}" xml:space="preserve">'
        ),
    ]

    rows = _rows(sheet)
    for row_number in sorted(rows):
        y = row_number * cell_h
        for start, width_cells, current in _spans(rows[row_number]):
            if current.reverse and width_cells:
                # a reversed cell draws its text in the background colour, so the rectangle under
                # it must be the colour the text is in, not the one it is leaving behind
                _text, fill = current.resolved()
                parts.append(
                    f'<rect x="{start * cell_w:.2f}" y="{y:.2f}" '
                    f'width="{width_cells * cell_w:.2f}" height="{cell_h:.2f}" '
                    f'fill="{fill}"/>'
                )
        # One glyph per cell element, each pinned to its own column. A run of text with a
        # textLength is only as good as the viewer's idea of what a cell is wide: a viewer that
        # draws a glyph narrower than its cell, or cannot draw it at all, has to put the difference
        # somewhere, and where it goes moves every letter after it. Pinning the column takes that
        # decision away from the viewer, so the grid in the file is the grid in the terminal, and
        # every glyph starts at the left edge of its cell, whatever it is drawn in.
        for x, ch, current in rows[row_number]:
            if ch == " ":  # nothing to draw: the columns around it say where it is
                continue
            foreground, _fill = current.resolved()
            decoration = ' text-decoration="underline"' if current.underline else ""
            # A wide glyph is a mark, and the face the map is drawn in carries no mark. Naming the
            # emoji families first on that one element keeps the embedded face out of its way: a
            # viewer that takes the first family it is given would otherwise draw its empty box.
            family_here = ""
            if cell_len(ch) > 1:
                family_here = f" font-family={quoteattr(sheet.font.mark_families)}"
            parts.append(
                f'<text x="{x * cell_w:.2f}" y="{y + baseline:.2f}" text-anchor="start"'
                f"{family_here} fill=\"{foreground}\"{decoration}>{escape(ch)}</text>"
            )

    parts.append("</g>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def write_svg(sheet: Sheet, path: Path, *, overwrite: bool = False) -> Path:
    """Write the sheet where asked, and never over something that is already there.

    A command that writes wherever it is pointed can write over a person's notes, their keys,
    or the map it was reading a moment ago, and the mistake is silent. The folder has to exist
    and the file has to be new, unless `overwrite` was asked for by name; the write is atomic,
    so an interrupted export leaves the old file rather than half of a new one.
    """
    if not Path(path).expanduser().parent.is_dir():
        # the atomic writer would build the road; an export writes the file and no more
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    if Path(path).expanduser().is_dir():
        # a folder is never a thing to replace, so --force is not the answer and is not offered
        raise ExportError(f"unusable destination; {path} is a directory: -o names the file to write, not the folder to put it in")
    if path.exists() and not overwrite:
        raise ExportError(f"unusable destination; {path} already exists: use --force to allow replacing it")
    written = Path(path).expanduser()
    write_atomic(written, svg(sheet))
    return written


def usable() -> list[Font]:
    """The faces an export can actually draw with: the ones present, and TrueType.

    A CFF face embeds, loads and then draws nothing at all, and a bitmap face cannot be scaled, so
    neither can be asked for by name. Both messages that list faces list this list, so the names a
    reader is offered are the names that work.
    """
    return [face for face in fonts() if face.available and is_truetype(str(face.path))]


def offered() -> str:
    """The faces a writer may name, in order, with the one an export takes by itself marked.

    The shipped face is always in the list, on a machine that has it installed and on one that has
    no fonts at all, so a reader who names nothing can see what they are getting and a reader who
    names something is told the names that exist.
    """
    shipped = bundled()
    return ", ".join(
        f"{face.name} (the default)" if face.name == shipped.name else face.name
        for face in usable()
    )


def export_map(
    path: Path,
    *,
    output: Path | None = None,
    overwrite: bool = False,
    palette_name: str | None = None,
    font_name: str | None = None,
    with_stack: bool = True,
) -> tuple[Path, Sheet]:
    """Read a map and write it as SVG, saying where it went.

    A named palette or typeface that is not there is an error rather than a silent fallback:
    a person who asked for one face and got another would rightly call that a bug.
    """
    try:
        document = MindMap.load(path)
    except Exception as exc:  # MapFileError and anything else the reader raises
        raise ExportError(str(exc)) from None

    # a bare --palette asks which ones there are, and so does a name that spells none
    if palette_name == "":
        known = ", ".join(item.name for item in PALETTES)
        raise ExportError(f"unknown palette; a --palette needs a name: there is {known}")
    palette = by_name(palette_name or "paper")
    if palette is None:
        known = ", ".join(item.name for item in PALETTES)
        raise ExportError(f"unknown palette; no palette called {palette_name}: there is {known}")

    # only TrueType travels: a CFF face embeds, loads and then draws nothing at all, and a
    # bitmap face cannot be scaled, so both would leave a viewer to pick a substitute
    drawable = usable()
    if font_name == "":
        raise ExportError(f"unknown typeface; a --font needs a name: there is {offered()}")
    if font_name:
        font = font_by_name(font_name)
        if font is None or not font.available:
            raise ExportError(f"unknown typeface; no typeface called {font_name}: there is {offered()}")
        if font not in drawable:
            raise ExportError(
                f"unusable typeface; {font.label} is not a TrueType face, so a viewer would "
                f"draw nothing: there is {offered()}"
            )
    else:
        # the face that ships with spoider, so the same map and palette make the same picture on a
        # machine with no fonts, a machine with a hundred, and the runner that has neither
        font = bundled()
        if not font.available or not is_truetype(str(font.path)):
            raise ExportError(
                "unusable typeface; the face that ships with spoider is missing: name one with "
                "--font"
            )

    sheet = compose(document=document, palette=palette, font=font, with_stack=with_stack)
    target = output or path.with_suffix(".svg")
    if target.exists() and target.resolve() == Path(path).expanduser().resolve():
        raise ExportError(f"unusable destination; {target} is the map itself: choose another name")
    return write_svg(sheet, target, overwrite=overwrite), sheet
