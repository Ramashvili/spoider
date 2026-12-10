"""Write the picture of each corpus map, cell by cell, so the port can be checked against it.

  python3 tools/picture_golden.py

A picture is every glyph and the style it wears: walls, the text inside them, the links between a
cell and its children, the folded count, the mark, and the cursor's own cell in reverse. The two
giant fixtures are left out — a hundred thousand cells of JSON would test the file system, not the
renderer — and everything else is compared whole.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.layout import compute  # noqa: E402
from spoider.model import MindMap  # noqa: E402
from spoider.render import build_grid  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"
GOLDEN = ROOT / "tests" / "corpus" / "golden"
SKIP = {"large", "deep", "manual", "stack"}


def main() -> int:
    for path in sorted(MAPS.glob("*.spoider")):
        if path.stem in SKIP:
            continue
        mm = MindMap.load(path)
        layout = compute(mm.root, mm.spacing, mm.layout)
        grid = build_grid(layout, mm.root.id, colours=mm.colours)
        cells = [[x, y, ch, style] for (x, y), (ch, style) in sorted(grid.cells.items())]
        out = GOLDEN / path.stem
        out.mkdir(parents=True, exist_ok=True)
        (out / "picture.json").write_text(
            json.dumps(
                {
                    "width": layout.width,
                    "height": layout.height,
                    "cells": cells,
                    "caret": list(grid.caret) if grid.caret else None,
                },
                indent=0,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"{path.stem:20s} {len(cells):6d} cells")
    return 0


if __name__ == "__main__":
    sys.exit(main())
