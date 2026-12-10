"""Write what the old implementation answers for every arrow, for every cell.

  python3 tools/nav_golden.py

One entry per cell: its parent, its first and last child, the cell above and below it in reading
order, the ends of its level, which side of the root it hangs off, and where it sits in its level.
That is the whole hierarchy half of navigation, and it is the half a screen cannot change.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider import nav  # noqa: E402
from spoider.model import MindMap  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"
GOLDEN = ROOT / "tests" / "corpus" / "golden"


def answers(mm: MindMap, node_id: str) -> dict:
    level = mm.level(node_id)
    return {
        "parent": nav.to_parent(mm, node_id),
        "first_child": nav.to_child(mm, node_id),
        "child_on_right": nav.to_child_on_side(mm, node_id, 1),
        "child_on_left": nav.to_child_on_side(mm, node_id, -1),
        "next": nav.to_sibling(mm, node_id, 1),
        "previous": nav.to_sibling(mm, node_id, -1),
        "home": nav.to_home(mm, node_id),
        "end": nav.to_end(mm, node_id),
        "first_sibling": nav.to_extreme_sibling(mm, node_id, last=False),
        "last_sibling": nav.to_extreme_sibling(mm, node_id, last=True),
        "side": nav.side(mm, node_id, mm.layout),
        "level_index": level.index(node_id),
        "level_size": len(level),
    }


def main() -> int:
    for path in sorted(MAPS.glob("*.spoider")):
        mm = MindMap.load(path)
        nodes = {node.id: answers(mm, node.id) for node in mm.root.walk()}
        out = GOLDEN / path.stem
        out.mkdir(parents=True, exist_ok=True)
        body = {"layout": mm.layout, "nodes": nodes}
        (out / "nav.json").write_text(json.dumps(body, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{path.stem:20s} {len(nodes):5d} cells")
    return 0


if __name__ == "__main__":
    sys.exit(main())
