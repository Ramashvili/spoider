"""Diff this implementation's idea of a character's width against the Rust crate's.

  python3 tools/width_diff.py /tmp/rust-widths.txt

Both tables are consulted for every codepoint, and the differences are grouped by what they
would do to a map rather than listed raw, because "how many" is a useless number and "which of
these can appear in a cell" is the question.
"""

from __future__ import annotations

import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from rich.cells import cell_len


def python_width(code: int) -> int:
    try:
        return cell_len(chr(code))
    except (ValueError, OverflowError):
        return 0


def main() -> int:
    path = Path(sys.argv[1])
    rows = [tuple(int(part) for part in line.split()) for line in path.read_text().splitlines()]
    differences: dict[int, tuple[int, int]] = {}
    for code, rust in rows:
        here = python_width(code)
        if here != rust:
            differences[code] = (here, rust)

    print(f"codepoints compared: {len(rows)}")
    print(f"codepoints that differ: {len(differences)} "
          f"({100 * len(differences) / len(rows):.3f}%)")

    by_pair = Counter(differences.values())
    for (here, rust), count in by_pair.most_common():
        print(f"  python {here} / rust {rust}: {count}")

    # which planes, so a difference in cp1252-ish text is not lost among emoji
    planes: dict[str, int] = defaultdict(int)
    for code in differences:
        planes[f"U+{code >> 16:02X}"] += 1
    for plane, count in sorted(planes.items()):
        print(f"  plane {plane}: {count}")

    interesting = [
        code for code in differences
        if unicodedata.category(chr(code))[0] in ("L", "N", "P", "S", "Z", "M")
    ]
    print(f"differing codepoints with a category a cell can hold: {len(interesting)}")
    for code in interesting[:25]:
        here, rust = differences[code]
        print(f"  U+{code:04X} {unicodedata.category(chr(code))} "
              f"{unicodedata.name(chr(code), '?')}: python {here}, rust {rust}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
