"""Write what a script of edits does to a map, without saying anything about ids.

  python3 tools/edit_golden.py

A cell's id is random, so two programs cannot be compared by their ids. They can be compared by what
the map looks like: for each step, the nested shape of the tree — every cell's text, its mark, whether
its branch is folded — and, where a step moves the cursor, the path to where it lands. The targets are
index paths, so each step means the same thing on both sides as long as the shapes agree.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.model import MindMap, Node  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"
GOLDEN = ROOT / "tests" / "corpus" / "golden"
FIXTURES = ["shape-spider", "notes", "spacing-tight"]


def shape(node: Node) -> dict:
    return {
        "text": node.text,
        "mark": node.mark or "",
        "folded": node.collapsed,
        "children": [shape(child) for child in node.children],
    }


def at(mm: MindMap, path: list[int]) -> Node | None:
    node = mm.root
    for index in path:
        if index >= len(node.children):
            return None
        node = node.children[index]
    return node


def path_to(mm: MindMap, node_id: str) -> list[int]:
    chain = mm.path(node_id)
    path: list[int] = []
    for depth in range(1, len(chain)):
        parent = chain[depth - 1]
        path.append(next(i for i, child in enumerate(parent.children) if child.id == chain[depth].id))
    return path


def run(name: str) -> list[dict]:
    mm = MindMap.load(MAPS / f"{name}.spoider")
    steps: list[dict] = []

    def record(op: str, **extra) -> None:
        steps.append({"op": op, "shape": shape(mm.root), **extra})

    made = mm.add_child(mm.root.id, "made on the root")
    record("add_child", cursor=path_to(mm, made.id))
    first = at(mm, [0])
    if first is not None:
        sibling = mm.add_sibling(first.children[0].id, "made beside a grandchild") if first.children else None
        record("add_sibling", cursor=path_to(mm, sibling.id) if sibling else None)
    victim = at(mm, [0, 1]) or at(mm, [0, 0])
    if victim is not None:
        result = mm.delete(victim.id)
        record("delete", cursor=path_to(mm, result[1]) if result else None)
    branch = at(mm, [1]) or at(mm, [0])
    host = at(mm, [0, 0])
    if branch is not None and host is not None:
        moved = mm.reparent([branch.id], host.id)
        record("reparent", moved=bool(moved))
    trunk = at(mm, [0])
    if trunk is not None:
        record("move_sibling", moved=mm.move_sibling(trunk.id, 1))
    target = at(mm, [0])
    if target is not None:
        result = mm.delete(target.id)
        record("delete_middle", cursor=path_to(mm, result[1]) if result else None)
    return steps


def main() -> int:
    for name in FIXTURES:
        steps = run(name)
        out = GOLDEN / name
        out.mkdir(parents=True, exist_ok=True)
        (out / "edits.json").write_text(
            json.dumps({"steps": steps}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"{name:20s} {len(steps)} steps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
