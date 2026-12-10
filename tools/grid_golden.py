"""Write what a script of grid operations produces, so the port can be checked against it.

  python3 tools/grid_golden.py

The grid is the bottom of the renderer: borders stored as connections rather than glyphs, links that
pass through empty cells, text that no edge may paint out, a window that drops writes outside it, and
`finalize` turning geometry into glyphs. Each script exercises one of those, and the golden is the
finished cells.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.render import Grid  # noqa: E402

R, D, L, U = 1, 2, 4, 8  # the same bits render.py uses for a border's connections

OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "grid.json"


def box(grid: Grid, x: int, y: int, w: int, h: int, style: str) -> None:
    """A rounded box drawn as connections, the way `build_grid` draws one."""
    for i in range(w):
        grid.add_edge(x + i, y, R | L, style)
        grid.add_edge(x + i, y + h - 1, R | L, style)
    for j in range(h):
        grid.add_edge(x, y + j, U | D, style)
        grid.add_edge(x + w - 1, y + j, U | D, style)
    grid.add_edge(x, y, R | D, style)
    grid.add_edge(x + w - 1, y, L | D, style)
    grid.add_edge(x, y + h - 1, R | U, style)
    grid.add_edge(x + w - 1, y + h - 1, L | U, style)


SCRIPTS = {
    "boxes": [
        ("box", (0, 0, 8, 3, "cyan")),
        ("box", (7, 1, 6, 3, "green")),  # shares a column with the first: corners must merge
        ("finalize", None),
    ],
    "text_wins": [
        ("box", (0, 0, 10, 3, "cyan")),
        ("put_text", (2, 1, "a word", "reverse", None)),
        ("put_text", (8, 1, "x", "cyan", None)),  # inside the frame's right column
        ("finalize", None),
    ],
    "wide": [
        ("put_text", (0, 0, "a 👍🏽 and ⚠️ after", "cyan", None)),
        ("put_text", (0, 1, "found here", "cyan", [False, True, True, True, True])),
        ("finalize", None),
    ],
    "links": [
        ("add_link", (0, 0, R)),
        ("add_link", (1, 0, R | L)),
        ("put_text", (1, 0, "x", "cyan", None)),  # a letter beats a link
        ("add_link", (3, 0, L)),
        ("finalize", None),
    ],
    "window": [
        ("window", (1, 1, 4, 3)),
        ("put", (0, 0, "#", "red")),  # outside, dropped
        ("put", (2, 2, "@", "red")),  # inside
        ("put_text", (0, 1, "abcdef", "cyan", None)),  # half in, half out
        ("finalize", None),
    ],
    "edited": [
        ("box", (0, 0, 9, 3, "cyan")),
        ("edited", (0, 1, "cyan")),
        ("finalize", None),
    ],
}


def main() -> int:
    out: dict[str, list] = {}
    for name, script in SCRIPTS.items():
        grid = Grid(width=16, height=6)
        for op, argument in script:
            if op == "box":
                box(grid, *argument)
            elif op == "put":
                grid.put(*argument)
            elif op == "put_text":
                grid.put_text(*argument)
            elif op == "add_link":
                grid.add_link(*argument)
            elif op == "window":
                grid.window = argument
            elif op == "edited":
                grid.edited[argument[:2]] = argument[2]
            elif op == "finalize":
                grid.finalize()
            else:
                raise SystemExit(f"unknown step {op}")
        out[name] = [[x, y, ch, style] for (x, y), (ch, style) in sorted(grid.cells.items())]
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(OUT.parents[3])}: {sum(len(v) for v in out.values())} cells")
    return 0


if __name__ == "__main__":
    sys.exit(main())
