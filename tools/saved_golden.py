"""What every corpus map looks like when the old program saves it again.

The fixture on disk is an *input*: some were written before a field existed, and a file keeps what a
reader's folder keeps. What a save produces is the contract, and it is fixed: the settings, then
`cursor`, then the tree, then the stack; a cell is its id, its words, its fold, its mark (`null` when
it wears none) and its children. The Rust port writes the same bytes, which is what this golden is
for — a map saved by either program has to `git diff` clean in the other.

    python tools/saved_golden.py            # write tests/corpus/golden/saved/<map>.spoider
"""

from __future__ import annotations

import json
from pathlib import Path

from spoider.model import MindMap

MAPS = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "maps"
OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "saved"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for path in sorted(MAPS.glob("*.spoider")):
        map_ = MindMap.load(path)
        text = json.dumps(map_.to_dict(), indent=2, ensure_ascii=False) + "\n"
        (OUT / path.name).write_text(text, encoding="utf-8")
        print(f"{path.stem}: {len(text)} bytes")
    print(OUT.relative_to(OUT.parent.parent.parent.parent))


if __name__ == "__main__":
    main()
