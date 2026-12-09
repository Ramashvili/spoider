"""Write the corpus of maps that the Rust port has to match, and nothing else.

  python3 tools/corpus.py

Every fixture is written as plain JSON with ids this script chooses, so a fixture is byte-stable
across runs and a golden file can be compared with `cmp`. The maps are built here rather than in
the app because the loader is the thing under test: a fixture is input, not output.

Run `tools/golden.py` afterwards to write what the current implementation makes of each of them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.model import MindMap

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"

MARKS = ["⭐", "💡", "❓", "⚠️", "✅", "📌", "⌛", "🤡"]

_counter = 0


def fresh() -> str:
    """A twelve-hex id, deterministic so a golden never moves under a rerun."""
    global _counter
    _counter += 1
    return f"{_counter:012x}"


def node(text: str, children: list[dict] | None = None, mark: str = "",
         collapsed: bool = False) -> dict:
    return {
        "id": fresh(),
        "text": text,
        "mark": mark,
        "collapsed": collapsed,
        "children": children or [],
    }


def document(root: dict, *, layout: str = "branch", spacing: int = 0,
             colours: str = "family", marks: list[str] | None = None,
             justify: int | None = None, cut: list[dict] | None = None,
             cursor: str = "") -> dict:
    doc = {
        "version": 1,
        "spacing": spacing,
        "layout": layout,
        "colours": colours,
        "marks": marks if marks is not None else list(MARKS),
        "cursor": cursor,
        "root": root,
        "cut": cut or [],
    }
    if justify:
        doc["justify"] = justify
    return doc


def a_tree() -> dict:
    """A tree worth laying out: four depths, a fold, a mark, siblings of mixed width."""
    return node("spoider", [
        node("a mind map in a terminal", [
            node("efficient keyboard navigation"),
            node("hierarchical structure"),
            node("every colour is inherited", collapsed=True),
        ]),
        node("making cells", [
            node("tab makes a child"),
            node("return makes a sibling", [node("shift+return starts a line")], mark="💡"),
            node("^J justifies the text", mark="✅"),
        ]),
        node("the cut stack"),
    ])


def write(name: str, doc: dict, *, compact: bool = False) -> None:
    """Write one fixture, then start the next one's ids from one again.

    Ids are internal, but a fixture's bytes are a golden's input: numbering them across the whole
    script means adding a map renumbers every map after it, and the diff says "changed" about
    forty files that did not change.
    """
    global _counter
    MAPS.mkdir(parents=True, exist_ok=True)
    path = MAPS / f"{name}.spoider"
    # a four-hundred-level tree indents into megabytes; the shape of the JSON does not matter to
    # the loader, and the fixture is input rather than output
    body = json.dumps(doc, ensure_ascii=False) if compact else json.dumps(doc, indent=2, ensure_ascii=False)
    path.write_text(body + "\n", encoding="utf-8")
    print(f"{name:24s} {path.stat().st_size:8d} bytes")
    _counter = 0


def main() -> int:
    global _counter
    _counter = 0

    # one tree in every shape, so a layout change in any shape shows up
    for shape in ("spider", "branch", "branch-left", "column", "pyramid", "bush"):
        write(f"shape-{shape}", document(a_tree(), layout=shape))

    # spacing: the two ends of the range and the default
    for spacing, name in ((-5, "tight"), (0, "default"), (12, "loose")):
        write(f"spacing-{name}", document(a_tree(), spacing=spacing))

    # every mark, including the variation-selector one and a mark on a parent
    marks = [node(f"cell wearing {mark}", mark=mark) for mark in MARKS]
    marks.append(node("a parent with a mark", [node("and a child")], mark="⭐"))
    marks.append(node("a mark of two codepoints", mark="👨‍👩‍👧"))
    write("marks", document(node("marks", marks)))

    # tabs, at several offsets, and a tab first
    write("tabs", document(node("tabs", [
        node("\tone tab first"),
        node("a\tb\tc"),
        node("text\t\twith a double tab"),
        node("ends with a tab\t"),
    ])))

    # empty cells: a cell is a cell, and the screen writes (empty) into it
    write("empty", document(node("empty cells", [
        node(""),
        node(" "),
        node("  two spaces  "),
        node("", [node("")]),
    ])))

    # several lines in one cell, one of them long
    paragraph = (
        "Cutting with ^K places a branch onto a stack, and ^U pastes the most recent cut under "
        "whichever cell you select next. If you are reorganising a large map, press p to open "
        "the stack side-by-side: you can browse what you cut, edit or fold items inside it, or "
        "reorder them before pasting them back."
    )
    write("multiline", document(node("several lines", [
        node("first line\nsecond line"),
        node("a line\n\nand a blank one"),
        node(paragraph),
    ]), justify=42))

    # what the width table has to agree with: wide, emoji, combining, zero width
    write("wide", document(node("wide glyphs", [
        node("日本語のテキスト"),
        node("한국어"),
        node("emoji ✅ and 📌"),
        node("a warning ⚠️ with a selector"),
        node("e\u0301 combining, and \u200b a zero width space"),
        node("🇯🇵 a flag of two codepoints"),
    ])))

    # the deepest tree the loader accepts
    deep = node("root")
    walking = deep
    for level in range(1, 400):
        child = node(f"level {level}")
        walking["children"].append(child)
        walking = child
    write("deep", document(deep), compact=True)

    # a joined emoji inside a cell's text, which is the one place the two implementations count
    # differently: the old one splits at the joiner and the new one keeps one glyph
    write("joined", document(node("joined emoji", [
        node("a family 👨‍👩‍👧 in the text"),
        node("a hand with a skin tone 👍🏽"),
    ])))

    # a thousand cells: the benchmark and the tallest picture
    branches = []
    for index in range(10):
        children = [node(f"cell {index}.{cell} of the map") for cell in range(99)]
        branches.append(node(f"branch {index}", children))
    write("large", document(node("large map", branches)))

    # a cut stack, one entry with children, newest last
    write("stack", document(
        a_tree(),
        cut=[
            node("a cut branch", [node("with a child"), node("and another")]),
            node("a single cut cell"),
            node("the newest cut", [node("nested", [node("deeper")])]),
        ],
    ))

    # a document that carries its own justify, and text wrapped at a different width
    write("justify", document(node("justify", [
        node("wrapped at thirty\nonly to prove the field does nothing on load"),
    ]), justify=30))

    # the manual that ships with the app, put through the loader and written back, so what lands
    # here is a document rather than the file as it happens to be spelled: the shipped copy still
    # carries four `"mark": null` and one id used twice, and a fixture that a loader has to repair
    # cannot be compared byte for byte. The repairs themselves are tested in the crate.
    manual = ROOT / "src" / "spoider" / "data" / "manual.spoider"
    target = MAPS / "manual.spoider"
    loaded = MindMap.load(manual)
    # a null mark survives a load and a save in the app, so it is cleaned here: a fixture that the
    # loader has to repair cannot be the one that proves the loader changes nothing
    for cell in loaded.root.walk():
        if not isinstance(cell.mark, str):
            cell.mark = ""
    for entry in loaded.cut_stack:
        for cell in entry.walk():
            if not isinstance(cell.mark, str):
                cell.mark = ""
    loaded.save(target)
    print(f"{'manual':24s} {target.stat().st_size:8d} bytes (loaded and written back)")

    # the map this project plans itself with, snapshotted rather than followed: a fixture that
    # changes every time somebody edits the live file cannot be a golden, so this is a frozen copy
    # of the working map at one moment, and regenerating it means accepting new goldens
    notes = ROOT / "issues-and-plans.spoider"
    if notes.exists():
        snapshot = MindMap.load(notes)
        for cell in snapshot.root.walk():
            if not isinstance(cell.mark, str):
                cell.mark = ""
        for entry in snapshot.cut_stack:
            for cell in entry.walk():
                if not isinstance(cell.mark, str):
                    cell.mark = ""
        snapshot.save(MAPS / "notes.spoider")
        print(f"{'notes':24s} {(MAPS / 'notes.spoider').stat().st_size:8d} bytes (snapshot)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
