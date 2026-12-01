"""The map as an SVG: what it holds, what it refuses, and what it names."""

from __future__ import annotations

import itertools
import re
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from spoider import palettes
from spoider.palettes import (
    BUNDLED_FAMILY,
    PALETTES,
    bundled,
    by_name,
    fonts,
    is_truetype,
)
from spoider.svg import GAP, MARGIN, ExportError, compose, export_map, svg

SVG = {"s": "http://www.w3.org/2000/svg"}
MANUAL = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"


def palette(name: str = "paper"):
    found = by_name(name)
    assert found is not None
    return found


def test_the_american_spelling_of_a_palette_is_answered_and_never_listed():
    """A reader who spells it colored is not sent back to the list to check their spelling, and the
    list keeps saying coloured, which is the spelling the palettes are named with."""
    assert by_name("colored-paper") is not None
    assert by_name("colored-paper").name == "coloured-paper"
    assert by_name("colored-ink").name == "coloured-ink"
    assert by_name("colour") is None, "only the names there are, in either spelling"

    names = [palette.name for palette in PALETTES]
    assert "colored-paper" not in names, "the alias stays silent"
    assert all("colored" not in name for name in names)


def a_font():
    """The face that ships with spoider: the tests draw in the one an export draws in, so what
    they measure is the same on a machine with Adwaita, a machine with DejaVu and a runner with
    no monospace at all."""
    return bundled()


def test_the_face_that_ships_is_the_one_named_when_none_is(tmp_path: Path):
    """A box with no fonts still makes the picture, and it is the picture every other box makes."""
    written, sheet = export_map(MANUAL, output=tmp_path / "x.svg")

    assert sheet.font.label == BUNDLED_FAMILY
    text = written.read_text()
    assert '"Spoider Export, ' + BUNDLED_FAMILY in text, "the face is embedded and named behind it"
    assert "data:font/ttf;base64," in text, "the font itself, not a reference to it, and not a "
    "compressed form only some viewers decode"


def test_the_same_map_is_the_same_file_wherever_it_is_written(tmp_path: Path, monkeypatch):
    """Nothing about the machine may reach the bytes: not a compressor, not a font, not a path."""
    first, _sheet = export_map(MANUAL, output=tmp_path / "here.svg")

    monkeypatch.setattr(palettes, "_fontconfig", lambda *args: [])
    palettes.fonts.cache_clear()
    try:
        second, _sheet = export_map(MANUAL, output=tmp_path / "elsewhere.svg")
    finally:
        palettes.fonts.cache_clear()

    assert first.read_bytes() == second.read_bytes()


def test_the_list_of_faces_marks_the_one_an_export_takes(tmp_path: Path, monkeypatch):
    """A writer naming nothing should be able to see what they will get, and by which name."""
    monkeypatch.setattr(palettes, "_fontconfig", lambda *args: [])
    palettes.fonts.cache_clear()
    try:
        with pytest.raises(ExportError) as refused:
            export_map(MANUAL, output=tmp_path / "x.svg", font_name="nope")
        listed = str(refused.value)
        assert "dejavu-sans-mono (the default)" in listed, listed
        assert listed.index("dejavu-sans-mono") == listed.index("there is ") + len("there is ")
    finally:
        palettes.fonts.cache_clear()


def test_a_zip_install_unpacks_the_face_into_the_users_cache(tmp_path: Path, monkeypatch):
    """A package inside a zip has no file to open, so a copy is taken out where the user owns it,
    written again if it was cut short, and never into a directory anyone on the machine can write."""
    payload = bundled().path.read_bytes()

    box = {"payload": payload}

    class Zipped:
        """What a resource inside a zip answers: bytes, and no path anything can open."""

        def joinpath(self, *parts: str) -> Zipped:
            return self

        def read_bytes(self) -> bytes:
            return box["payload"]

        def __str__(self) -> str:
            return "/nowhere/inside.whl/spoider/data/DejaVuSansMono.ttf"

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(palettes.resources, "files", lambda package: Zipped())
    palettes.bundled.cache_clear()
    try:
        face = bundled()
        folder = tmp_path / "cache" / "spoider"
        assert face.path.parent == folder
        assert face.path.name.startswith("DejaVuSansMono-"), "named after what is in it"
        assert face.available and face.path.read_bytes() == payload

        # a copy left by another release is another file, so it can never be read as this face;
        # the copies nothing names any more go when the new one is written
        stale = folder / "DejaVuSansMono-0000000000000000.ttf"
        stale.write_bytes(b"not this face")
        box["payload"] = payload + b"\0"
        palettes.bundled.cache_clear()
        again = bundled()
        assert again.path != face.path, "another face is another file"
        assert again.path.read_bytes() == box["payload"]
        assert not stale.exists(), "and the copy nothing names is gone"
    finally:
        palettes.bundled.cache_clear()


def test_the_shipped_face_is_offered_with_whatever_the_machine_has():
    assert BUNDLED_FAMILY in [face.label for face in fonts()]


def test_a_machine_with_no_fonts_still_exports(tmp_path: Path, monkeypatch):
    """The state the checks run in: fontconfig answers nothing, and the picture is still made."""
    monkeypatch.setattr(palettes, "_fontconfig", lambda *args: [])
    palettes.fonts.cache_clear()
    try:
        assert [face.label for face in fonts()] == [BUNDLED_FAMILY], "the shipped face is the list"
        written, sheet = export_map(MANUAL, output=tmp_path / "x.svg")
        assert sheet.font.label == BUNDLED_FAMILY
        assert written.exists()
    finally:
        palettes.fonts.cache_clear()


@pytest.fixture
def manual():
    from spoider.model import MindMap

    return MindMap.load(MANUAL)


def sheet_of(document, with_stack: bool = True, palette_name: str = "paper"):
    return compose(
        document=document, palette=palette(palette_name), font=a_font(), with_stack=with_stack
    )


def test_every_cell_lands_inside_the_canvas(manual):
    """A layout may put a left branch at negative coordinates; the picture must not clip it."""
    for shape in ("spider", "branch", "branch-left", "pyramid", "bush", "column"):
        manual.layout = shape
        sheet = sheet_of(manual)
        xs = [x for x, _y in sheet.grid.cells]
        ys = [y for _x, y in sheet.grid.cells]
        assert min(xs) == MARGIN and min(ys) == MARGIN, shape
        assert max(xs) < sheet.width and max(ys) < sheet.height, shape


def test_the_caption_counts_cells_and_cuts(manual):
    assert sheet_of(manual).caption == f"{manual.count()} cells"
    cut = next(node for node in manual.nodes() if node is not manual.root)
    manual.cut_stack.append(cut)
    with_stack = sheet_of(manual)
    assert with_stack.caption.endswith("1 cut"), "one cut, not one cuts"


def test_the_stack_column_sits_beside_the_map_and_can_be_left_out(manual):
    cut = next(node for node in manual.nodes() if node is not manual.root)
    manual.cut_stack.append(cut)
    alone = sheet_of(manual, with_stack=False)
    together = sheet_of(manual)
    assert together.width > alone.width + GAP, "the column takes room to the right"
    assert "cut" not in alone.caption


def test_the_picture_is_the_maps_colour_mode(manual):
    family = sheet_of(manual)
    manual.colours = "depth"
    assert svg(family) != svg(sheet_of(manual))


def test_the_svg_is_well_formed_and_keeps_awkward_text(manual):
    """A glyph per element, so the words are read back by joining each row in the order it is drawn."""
    manual.root.text = "cells <with> & signs"
    tree = ET.fromstring(svg(sheet_of(manual)))
    rows: dict[float, list[tuple[float, str]]] = {}
    for element in tree.findall(".//s:text", SVG):
        rows.setdefault(float(element.get("y")), []).append(
            (float(element.get("x")), element.text or "")
        )
    picture = " ".join(
        "".join(ch for _x, ch in sorted(cells)) for _y, cells in sorted(rows.items())
    )
    assert "<with>" in picture and "&signs" in picture, "the awkward text survives, whole and in order"

def test_every_glyph_is_pinned_to_its_own_cell(manual):
    """Each glyph carries its column, so no viewer's spacing can move it off the grid."""
    text = svg(sheet_of(manual))
    assert "textLength" not in text and "lengthAdjust" not in text, (
        "stretching a run is what let a viewer place the letters where it liked"
    )
    assert text.count('text-anchor="start"') == text.count("<text "), (
        "every glyph is drawn from the left edge of its cell, never centred in it"
    )
    xs = sorted({float(x) for x in re.findall(r'<text x="([0-9.]+)"', text)})
    steps = [round(b - a, 6) for a, b in itertools.pairwise(xs)]
    # the cell is measured across the whole line, not from one step: a face whose advance is
    # 7.2044 and not 7.2 writes coordinates a hundredth apart from one another, and a cell read off
    # the smallest step then drifts by a fifth of a cell over two hundred columns
    span = xs[-1] - xs[0]
    cell = span / max(1, round(span / statistics.median(steps)))
    off = [(x - xs[0]) / cell for x in xs]
    assert all(abs(v - round(v)) * cell < 0.02 for v in off), (
        "every column is a whole number of cells, within the hundredth the coordinates are written to"
    )


def test_the_face_travels_inside_the_file(manual):
    text = svg(sheet_of(manual))
    assert "@font-face" in text and "base64," in text, "a named face can be substituted"
    assert "Spoider Export," in text


def test_a_palette_decides_the_colours(manual):
    white = svg(sheet_of(manual, palette_name="paper"))
    black = svg(sheet_of(manual, palette_name="ink"))
    assert palette("paper").background in white
    assert palette("ink").background in black
    assert white != black


def test_export_map_writes_the_file_and_says_what_it_holds(tmp_path: Path):
    target = tmp_path / "picture.svg"
    written, sheet = export_map(MANUAL, output=target, palette_name="coloured-paper")
    assert written == target and target.read_text(encoding="utf-8").startswith("<?xml")
    assert sheet.caption.endswith("cells")


def test_a_palette_or_face_that_is_not_there_is_an_error(tmp_path: Path):
    with pytest.raises(ExportError) as bad_palette:
        export_map(MANUAL, output=tmp_path / "x.svg", palette_name="purple")
    assert "unknown palette; no palette called purple" in str(bad_palette.value)
    with pytest.raises(ExportError) as bad_font:
        export_map(MANUAL, output=tmp_path / "x.svg", font_name="no-such-face")
    assert "unknown typeface; no typeface called no-such-face" in str(bad_font.value)


def test_the_folder_has_to_exist(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        export_map(MANUAL, output=tmp_path / "missing" / "x.svg")
    assert not (tmp_path / "missing").exists(), "nothing was created to put it in"


def test_only_truetype_travels(tmp_path: Path):
    """A CFF face embeds, loads, and then draws nothing: refused rather than hoped for."""
    assert is_truetype(str(MANUAL)) is False, "a map file is not a font"
    offered = [face for face in fonts() if face.available and is_truetype(str(face.path))]
    assert offered, "this machine has a TrueType monospace to draw with"

    cff = next(
        (face for face in fonts() if face.available and not is_truetype(str(face.path))), None
    )
    if cff is None:
        pytest.skip("this machine has no CFF face to refuse")
    with pytest.raises(ExportError) as refused:
        export_map(MANUAL, output=tmp_path / "x.svg", font_name=cff.label)
    assert "not a TrueType face" in str(refused.value)
    assert not (tmp_path / "x.svg").exists(), "and nothing is written"


def test_the_picture_takes_the_faces_own_metrics():
    """A cell is as wide as the glyphs and as tall as the lines, so nothing has to be stretched."""
    from spoider.palettes import metrics

    assert metrics(str(MANUAL)) == (0.6, 1.4), "an unreadable file falls back, it does not raise"
    face = a_font()
    advance, line = metrics(str(face.path))
    assert 0.4 < advance < 1.2, (face.label, advance)
    assert 0.9 < line < 2.2, (face.label, line)


def test_the_canvas_is_the_cells_times_the_faces_own_metrics(manual):
    """The one place the metrics are used: page size. If this drifts, the grid drifts."""
    from spoider.palettes import metrics
    from spoider.svg import FONT_SIZE

    sheet = sheet_of(manual)
    advance, line = metrics(str(sheet.font.path))
    text = svg(sheet)
    assert f'width="{sheet.width * FONT_SIZE * advance:.2f}"' in text
    assert f'height="{sheet.height * FONT_SIZE * line:.2f}"' in text


def test_a_wide_glyph_takes_two_columns_and_the_next_starts_after_them():
    """An emoji is one character and two cells: counting characters came up a cell short."""
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "⭐x"
    text = svg(sheet_of(document))
    every = sorted({float(x) for x in re.findall(r'<text x="([0-9.]+)"', text)})
    cell = min(round(b - a, 6) for a, b in itertools.pairwise(every))
    glyphs = {
        ch: float(x) for x, ch in re.findall(r'<text x="([0-9.]+)"[^>]*>([^<]*)</text>', text)
    }
    assert round((glyphs["x"] - glyphs["⭐"]) / cell) == 2, (
        "the star holds two columns, and the next glyph waits for the second"
    )

def test_an_export_never_replaces_a_file_without_being_asked(tmp_path: Path):
    """A command that writes where it is pointed can write over a person's notes."""
    target = tmp_path / "picture.svg"
    target.write_text("something valuable", encoding="utf-8")
    with pytest.raises(ExportError) as refused:
        export_map(MANUAL, output=target)
    assert "already exists" in str(refused.value)
    assert target.read_text(encoding="utf-8") == "something valuable", "and it is untouched"

    export_map(MANUAL, output=target, overwrite=True)
    assert target.read_text(encoding="utf-8").startswith("<?xml")


def test_an_export_refuses_to_write_over_the_map_itself(tmp_path: Path):
    source = tmp_path / "notes.spoider"
    source.write_text(MANUAL.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ExportError) as refused:
        export_map(source, output=source, overwrite=True)
    assert "is the map itself" in str(refused.value)
    assert source.read_text(encoding="utf-8").lstrip().startswith("{"), "the map survives"


def test_the_write_is_atomic(tmp_path: Path, monkeypatch):
    from spoider import files
    from spoider import svg as module

    called: list[Path] = []
    real = files.write_atomic

    def spy(path, text):
        called.append(Path(path))
        real(path, text)

    monkeypatch.setattr(module, "write_atomic", spy)
    export_map(MANUAL, output=tmp_path / "atomic.svg")
    assert called == [tmp_path / "atomic.svg"], "written through the atomic writer"


def test_an_export_refuses_a_directory_and_does_not_offer_force(tmp_path: Path):
    """A folder is not a thing to replace, so the overwrite question does not apply to it."""
    folder = tmp_path / "pictures"
    folder.mkdir()
    with pytest.raises(ExportError) as refused:
        export_map(MANUAL, output=folder)
    said = str(refused.value)
    assert f"{folder} is a directory" in said
    assert "--force" not in said, "a flag that cannot work is not offered"
    assert folder.is_dir()


def test_a_short_last_line_is_not_spread_across_the_box(manual):
    """A cell whose last line is shorter must be drawn tight at the left, never stretched.

    The words of a line and the spaces padding it to the box used to be one text run, and a viewer
    that drops trailing whitespace was left with a run narrower than its `textLength`; the
    difference came back out as spacing between the letters, so the last line read as stretched or
    centred. One glyph per element leaves nothing to stretch.
    """
    from spoider.commands import edit
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "one two three four five six seven eight nine ten eleven"
    edit(document, "0", justify="24", path=None)
    text = svg(sheet_of(document))

    assert "textLength" not in text and "lengthAdjust" not in text
    tree = ET.fromstring(text)
    rows: dict[float, list[tuple[float, str]]] = {}
    for element in tree.findall(".//s:text", SVG):
        rows.setdefault(float(element.get("y")), []).append(
            (float(element.get("x")), element.text or "")
        )
    assert all(len(ch) == 1 for cells in rows.values() for _x, ch in cells), (
        "a glyph per element, or a viewer is free to space a run out"
    )

    lines = [
        sorted(cells)
        for _y, cells in sorted(rows.items())
        if cells and sorted(cells)[0][1] == "│"  # the box's own rows, not its caption
    ]
    assert len(lines) == 3, "the text wrapped into three lines"
    starts = [next(x for x, ch in cells if ch.isalpha()) for cells in lines]
    assert len(set(starts)) == 1, f"every line starts at the same column: {starts}"

    last = [(x, ch) for x, ch in lines[-1] if ch.isalpha()]  # the borders are the box's, not the word
    assert "".join(ch for _x, ch in last) == "eleven"
    # a coordinate is written to the hundredth, so a cell of 7.2246 comes out as steps of 7.22 and
    # 7.23 in turn: what is being refused is a letter moved by a fraction of a cell, not a rounded one
    steps = [b[0] - a[0] for a, b in itertools.pairwise(last)]
    assert all(abs(step - steps[0]) < 0.02 for step in steps), (
        f"and its letters sit one cell apart, not spread over the box: {steps}"
    )


def test_a_mark_names_the_emoji_faces_first(manual):
    """The face a map is drawn in carries no mark, so a mark must not be offered that face first."""
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "x ⭐"
    sheet = sheet_of(document)
    text = svg(sheet)
    tree = ET.fromstring(text)
    elements = list(tree.findall(".//s:text", SVG))
    star = next(element for element in elements if element.text == "⭐")
    plain = next(element for element in elements if element.text == "x")
    assert star.get("font-family", "").startswith("Noto Color Emoji"), (
        "a viewer that takes the first family it is given would draw an empty box"
    )
    assert sheet.font.named[0] in star.get("font-family", ""), (
        "the text faces are still behind it: whatever face this machine has, it is the one the "
        "map is drawn in"
    )
    assert not plain.get("font-family"), "an ordinary glyph inherits the map's own face"


def test_a_face_that_cannot_be_drawn_with_is_not_offered(tmp_path: Path, monkeypatch):
    """A name in the list is a name that works: a CFF face would only get a refusal."""
    from spoider import svg as writer
    from spoider.palettes import Font

    cff = Font("cff-face", "A CFF Face", MANUAL, "A CFF Face")  # a map file: not a font
    monkeypatch.setattr(writer, "fonts", lambda: (bundled(), cff))

    listed = writer.offered()
    assert "dejavu-sans-mono" in listed, "the shipped face is offered"
    assert "cff-face" not in listed, "a face that draws nothing is not"

    with pytest.raises(ExportError) as refused:
        writer.export_map(MANUAL, output=tmp_path / "never.svg", font_name="cff-face")
    assert "cff-face" not in str(refused.value).split(": there is ")[1]
