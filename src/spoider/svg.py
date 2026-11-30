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


def _row(sheet: Sheet, row_number: int) -> list[tuple[int, str, Ink]]:
    """The cells of one row as (column, glyph, ink), left to right."""
    return [
        (x, ch, ink(sheet.palette, style))
        for (x, y), (ch, style) in sorted(sheet.grid.cells.items())
        if y == row_number
    ]


def _runs(sheet: Sheet, row_number: int) -> list[tuple[int, int, str, list[int], Ink]]:
    """One row as runs of cells that share an ink and touch each other.

    A run is one line of the picture, and it comes with three things: how many *cells* it covers,
    which is what reverse video is painted on; the characters it holds; and the column of every one
    of those characters. The columns are what a drawing needs, because an emoji is one character in
    two cells and the glyph after it must start two columns on, whatever width a viewer gives the
    mark. Measuring in characters would come up a cell short for every one of them.

    Trailing spaces are trimmed from the characters and kept in the span: a padded line has nothing
    to draw at its end, and a viewer handed a length it can see is a viewer that may stretch the
    letters to fill it.
    """
    runs: list[list] = []
    for x, ch, current in _row(sheet, row_number):
        width = cell_len(ch)
        if runs and runs[-1][4] == current and runs[-1][5] == x:
            runs[-1][1] += width
            runs[-1][2] += ch
            runs[-1][3].append(x)
            runs[-1][5] = x + width
        else:
            runs.append([x, width, ch, [x], current, x + width])
    cut: list[tuple[int, int, str, list[int], Ink]] = []
    for start, cells, text, columns, current, _end in runs:
        while text and text[-1] == " ":
            text = text[:-1]
            columns = columns[:-1]
        cut.append((start, cells, text, columns, current))
    return cut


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
        media, payload = embedded(str(sheet.font.path))
        kind = "woff2" if media.endswith("woff2") else "truetype"
        face = (
            "<style>@font-face{font-family:'Spoider Export';"
            f"src:url(data:{media};base64,{payload}) format('{kind}')"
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

    for row_number in sorted({y for _x, y in sheet.grid.cells}):
        y = row_number * cell_h
        for start, cells, text, columns, current in _runs(sheet, row_number):
            if current.reverse and cells:
                parts.append(
                    f'<rect x="{start * cell_w:.2f}" y="{y:.2f}" '
                    f'width="{cells * cell_w:.2f}" height="{cell_h:.2f}" '
                    f'fill="{current.background}"/>'
                )
            if not text:
                continue
            foreground, _fill = current.resolved()
            decoration = ' text-decoration="underline"' if current.underline else ""
            # One element per line, and inside it one x for every character. A line of text laid
            # out by the viewer is only as good as its idea of what a cell is wide: a glyph drawn
            # narrower than its cell, or one it cannot draw at all, makes it put the difference
            # somewhere, and where it goes moves every letter after it. The list of columns takes
            # that decision away, and it is also what reserves the second cell of a mark.
            family_here = ""
            if any(cell_len(ch) > 1 for ch in text):
                # a wide glyph is a mark, and the face the map is drawn in carries no mark: the
                # emoji faces come first on this line, or a viewer draws that face's empty box
                family_here = f" font-family={quoteattr(sheet.font.mark_families)}"
            xs = " ".join(f"{x * cell_w:.2f}" for x in columns)
            parts.append(
                f'<text x="{xs}" y="{y + baseline:.2f}" text-anchor="start"'
                f"{family_here} fill=\"{foreground}\"{decoration}>{escape(text)}</text>"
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
        raise ExportError(f"{path} is a directory: -o names the file to write, not the folder to put it in")
    if path.exists() and not overwrite:
        raise ExportError(f"{path} already exists; use --force to allow replace")
    written = Path(path).expanduser()
    write_atomic(written, svg(sheet))
    return written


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

    palette = by_name(palette_name or "paper")
    if palette is None:
        known = ", ".join(item.name for item in PALETTES)
        raise ExportError(f"no palette called {palette_name}; there is {known}")

    # only TrueType travels: a CFF face embeds, loads and then draws nothing at all, and a
    # bitmap face cannot be scaled, so both would leave a viewer to pick a substitute
    usable = [face for face in fonts() if face.available and is_truetype(str(face.path))]
    if font_name:
        font = font_by_name(font_name)
        if font is None or not font.available:
            known = ", ".join(item.name for item in fonts())
            raise ExportError(f"no typeface called {font_name}; there is {known}")
        if font not in usable:
            known = ", ".join(face.name for face in usable) or "none on this machine"
            raise ExportError(
                f"{font.label} is not a TrueType face, so a viewer would draw nothing; "
                f"there is {known}"
            )
    else:
        if not usable:
            raise ExportError("this machine has no TrueType monospace face to draw with")
        font = usable[0]

    sheet = compose(document=document, palette=palette, font=font, with_stack=with_stack)
    target = output or path.with_suffix(".svg")
    if target.exists() and target.resolve() == Path(path).expanduser().resolve():
        raise ExportError(f"{target} is the map itself; choose another name")
    return write_svg(sheet, target, overwrite=overwrite), sheet
