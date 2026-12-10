"""The `--print` view of every corpus map, and of a few cells named by address.

`--print` is what a script reads, so it is a contract: the whole map with its cut stack, or one
cell's subtree that carries its own address. The command line produces it, and the Rust shell has to
produce the same document for the same map.

    python tools/print_golden.py            # write tests/corpus/golden/print.json
"""

from __future__ import annotations

import json
from pathlib import Path

from spoider.commands import document as printed
from spoider.model import MindMap

MAPS = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "maps"
OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "print.json"

#: The addresses asked of every map: the root's own address, the first child, a path two deep, and
#: the two ends of the stack. A map with fewer cells simply answers "no such cell" and is not asked.
ADDRESSES = ["0", "1", "1.1", "s1", "s1.1"]


def main() -> None:
    goldens: dict[str, dict[str, object]] = {}
    for path in sorted(MAPS.glob("*.spoider")):
        map_ = MindMap.load(path)
        entry: dict[str, object] = {"whole": printed(map_)}
        cells: dict[str, object] = {}
        for address in ADDRESSES:
            try:
                cells[address] = printed(map_, address)
            except Exception:
                cells[address] = None
        entry["cells"] = cells
        goldens[path.stem] = entry
        print(f"{path.stem}: {len(cells)} addresses")
    OUT.write_text(json.dumps(goldens, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(OUT.relative_to(OUT.parent.parent.parent.parent))


if __name__ == "__main__":
    main()
