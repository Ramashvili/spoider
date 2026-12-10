"""Write what the old implementation answers for the four arrows over the picture.

  python3 tools/canvas_golden.py

For every cell of every corpus map, and for each of the four directions, the three canvas questions:
`towards` (the arrow that crosses a gap), `nearest` (the step that crosses the picture) and
`child_towards` (which of several children you meant). These need boxes, so the golden is written
from the layout the old code computes for the same map.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider import nav  # noqa: E402
from spoider.layout import compute  # noqa: E402
from spoider.model import MindMap  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"
GOLDEN = ROOT / "tests" / "corpus" / "golden"
DIRECTIONS = {"right": (1, 0), "left": (-1, 0), "down": (0, 1), "up": (0, -1)}


def main() -> int:
    for path in sorted(MAPS.glob("*.spoider")):
        mm = MindMap.load(path)
        layout = compute(mm.root, mm.spacing, mm.layout)
        cells: dict[str, dict] = {}
        for node in mm.root.walk():
            cell: dict[str, dict] = {}
            for name, (dx, dy) in DIRECTIONS.items():
                towards = nav.towards(mm, layout, node.id, dx, dy)
                nearest = nav.nearest(mm, layout, node.id, dx, dy)
                child = nav.child_towards(mm, layout, node.id, dx, dy)
                cell[name] = {"towards": towards, "nearest": nearest, "child": child}
            cells[node.id] = cell
        out = GOLDEN / path.stem
        out.mkdir(parents=True, exist_ok=True)
        (out / "canvas.json").write_text(
            json.dumps({"boxes": {k: [b.x, b.y, b.w, b.h] for k, b in layout.boxes.items()}, "cells": cells},
                       indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"{path.stem:20s} {len(cells):5d} cells")
    return 0


if __name__ == "__main__":
    sys.exit(main())
