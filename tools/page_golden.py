"""Write the help page the reference draws, at the widths the port is checked at.

The page is decided by a table of rows and a layout rule, and neither is visible in a golden of the
whole screen: this writes the page's own lines, with no bar above it and no keys below, so a red
comparison names the row that moved rather than the frame around it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "src")

from spoider import screens  # noqa: E402

TARGET = Path("tests/corpus/golden/pages.json")
WIDTHS = [20, 30, 40, 50, 60, 80, 100, 120, 160]


class Stub:
    """What `help_text` asks of the app: the reader's keymap, and nothing else."""

    class config:  # noqa: D106 - the shape the reference's app has
        keys: dict[str, str] = {}


def main() -> None:
    page: dict[str, list[str]] = {}
    for width in WIDTHS:
        # the panel keeps a column of air at each edge, so its words are laid out inside them
        room = max(4, width - 2)
        text = screens.help_text(Stub(), room)  # type: ignore[arg-type]
        # and a page that still does not fit is laid out again two columns narrower, so the margins
        # a scrolling page needs come out of the window rather than out of the words
        if max((len(line) for line in text.plain.split("\n")), default=0) > room:
            text = screens.help_text(Stub(), max(1, room - 2))  # type: ignore[arg-type]
        page[str(width)] = [line.rstrip() for line in text.plain.split("\n")]
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(page, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {TARGET} ({len(WIDTHS)} widths)")


if __name__ == "__main__":
    main()
