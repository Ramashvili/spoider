"""The map as an SVG: what it holds, what it refuses, and what it names."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from spoider.palettes import PALETTES, by_name, fonts, is_truetype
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
    face = next((font for font in fonts() if font.available and is_truetype(str(font.path))), None)
    assert face is not None, "the tests need one monospace face on this machine"
    return face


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


def lines_of(text: str) -> list[tuple[float, str, list[float]]]:
    """(y, the characters of one line, the column of each character) for every line drawn."""
    tree = ET.fromstring(text)
    return [
        (
            float(element.get("y")),
            element.text or "",
            [float(column) for column in (element.get("x") or "").split()],
        )
        for element in tree.findall(".//s:text", SVG)
    ]


def cells_of(text: str) -> float:
    """How wide one cell is in the picture, from the narrowest gap between two columns."""
    columns = sorted({column for _y, _shown, columns in lines_of(text) for column in columns})
    return min(round(b - a, 6) for a, b in zip(columns, columns[1:]))


def test_the_svg_is_well_formed_and_keeps_awkward_text(manual):
    """Words are read back by putting each line's characters together in the order drawn."""
    manual.root.text = "cells <with> & signs"
    text = svg(sheet_of(manual))
    ET.fromstring(text)  # well formed, with the angle brackets escaped
    picture = " ".join(shown for _y, shown, _columns in sorted(lines_of(text)))
    assert "<with>" in picture and "& signs" in picture, (
        "the awkward text survives, whole and in order, spaces and all"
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
    assert "no palette called purple" in str(bad_palette.value)
    with pytest.raises(ExportError) as bad_font:
        export_map(MANUAL, output=tmp_path / "x.svg", font_name="no-such-face")
    assert "no typeface called no-such-face" in str(bad_font.value)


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
    """An emoji is one character in two cells: the glyph after it starts two columns on."""
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "⭐x"
    text = svg(sheet_of(document))
    cell = cells_of(text)
    line = next(
        (shown, columns) for _y, shown, columns in lines_of(text) if "⭐" in shown and "x" in shown
    )
    shown, columns = line
    star = shown.index("⭐")
    after = shown.index("x")
    assert round((columns[after] - columns[star]) / cell) == 2, (
        "the mark holds two columns and the letter waits for the second"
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
    centred. A line is now one element whose characters each carry their column, and its padding is
    not in the string at all.
    """
    from spoider.commands import edit
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "one two three four five six seven eight nine ten eleven"
    edit(document, "0", justify="24", path=None)
    text = svg(sheet_of(document))
    cell = cells_of(text)

    lines = [
        (shown, columns)
        for _y, shown, columns in sorted(lines_of(text))
        if shown.startswith("│")  # the box's own rows, not its caption
    ]
    assert len(lines) == 3, "the text wrapped into three lines"
    starts = [next(columns[i] for i, ch in enumerate(shown) if ch.isalpha()) for shown, columns in lines]
    assert len(set(starts)) == 1, f"every line starts at the same column: {starts}"

    shown, columns = lines[-1]
    word = [(ch, columns[i]) for i, ch in enumerate(shown) if ch.isalpha()]
    assert "".join(ch for ch, _x in word) == "eleven"
    assert all(
        round(b - a, 4) == cell for (_ch, a), (_ch2, b) in zip(word, word[1:])
    ), "and its letters sit one cell apart, not spread over the box"


def test_a_mark_names_the_emoji_faces_first(manual):
    """The face a map is drawn in carries no mark, so a mark must not be offered that face first."""
    from spoider.model import MindMap

    document = MindMap()
    document.root.text = "x ⭐"
    text = svg(sheet_of(document))
    tree = ET.fromstring(text)
    marked = [element for element in tree.findall(".//s:text", SVG) if "⭐" in (element.text or "")]
    plain = [element for element in tree.findall(".//s:text", SVG) if (element.text or "").strip() == "x"]
    assert marked, "the star is drawn"
    assert all(
        element.get("font-family", "").startswith("Noto Color Emoji") for element in marked
    ), "a viewer that takes the first family it is given would draw an empty box"
    assert "Adwaita Mono" in marked[0].get("font-family", ""), "and the text faces are still behind it"
    assert all(not element.get("font-family") for element in plain), (
        "a line with no mark in it inherits the map's own face"
    )
