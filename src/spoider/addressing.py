"""Naming a cell: which one the cursor starts on, prints, or edits.

An address is a path of 1-based child numbers, `0` for the root itself: `9` is the ninth
child of the root, `7.4.9` the ninth child of the fourth grandchild of the seventh child.
An address may begin with that `0`, since the root is the centre cell and saying where a path
starts from is no harm: `0.7.4.9` is the same cell as `7.4.9`. A `0` anywhere else is not a
cell, so it is rejected rather than silently guessed at.

The cut stack is addressed with a leading `s`, in the order the panel shows it (newest
first): `s2` is the second cut, `s2.1` its first child. A malformed or out-of-range address
falls back to the root, which is what an argument nobody typed should do.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import MindMap, Node

STACK_PREFIX = "s"


@dataclass(frozen=True)
class Address:
    """A path to a cell, and which of the two documents it names."""

    stack: bool
    steps: tuple[int, ...]


def parse(text: str) -> Address | None:
    """The address `text` spells, or None when it spells nothing."""
    cleaned = text.strip().lower()
    if not cleaned:
        return None
    stack = cleaned.startswith(STACK_PREFIX)
    if stack:
        cleaned = cleaned[len(STACK_PREFIX) :]
    parts = cleaned.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        return None
    numbers = tuple(int(part) for part in parts)
    if not stack and numbers[:1] == (0,):
        # the leading zero is the centre cell, named before the path that leaves it; dropping it
        # leaves exactly the address that never said it
        numbers = numbers[1:]
    if not numbers:
        return Address(stack=False, steps=())
    if any(number < 1 for number in numbers):
        return None
    return Address(stack=stack, steps=numbers)


def resolve(mm: MindMap, address: Address) -> str | None:
    """The id the address points at, or None when the map has no such cell."""
    if address.stack:
        # newest first, which is the order the panel draws
        entries = list(reversed(mm.cut_stack))
        if not address.steps or address.steps[0] > len(entries):
            return None
        node = entries[address.steps[0] - 1]
        steps = address.steps[1:]
    else:
        node = mm.root
        steps = address.steps
    for step in steps:
        if step > len(node.children):
            return None
        node = node.children[step - 1]
    return node.id


def _path_in(root: Node, target: str) -> list[int] | None:
    """The child numbers from `root` down to `target`, or None when it is not below it."""
    for index, child in enumerate(root.children, start=1):
        if child.id == target:
            return [index]
        below = _path_in(child, target)
        if below is not None:
            return [index, *below]
    return None


def cell(mm: MindMap, node_id: str) -> tuple[Node, bool] | None:
    """The cell with this id, and whether it is on the cut stack.

    The map's own index only walks the tree, so a cell somebody cut is found by walking the
    stack: it is a cell of this document all the same, and `--cursor`, `--print` and the edits
    all have to be able to name it.
    """
    node = mm.find(node_id)
    if node is not None:
        return node, False
    for entry in mm.cut_stack:
        for node in entry.walk():
            if node.id == node_id:
                return node, True
    return None


def find(mm: MindMap, where: str) -> tuple[Node, bool] | None:
    """The cell `where` names, address first and id second, or None when it names nothing.

    An address is tried first because it cannot be mistaken for an id: ids are twelve hex
    characters, so anything that parses and resolves to a cell is an address, and everything
    else is looked up as an id. An address that parses but names no cell falls through to the
    id lookup, which is what makes a twelve-digit id safe.
    """
    address = parse(where)
    if address is not None:
        node_id = resolve(mm, address)
        if node_id is not None:
            return cell(mm, node_id)
    return cell(mm, where.strip())


def address_of(mm: MindMap, node_id: str) -> str:
    """The address a person would type for this cell, `s` prefixed on the cut stack.

    The inverse of `parse`/`resolve`, so the properties overlay can say 7.4.9 where the
    cursor is, and the same text can be typed back into `-p`.
    """
    if node_id == mm.root.id:
        return "0"
    below = _path_in(mm.root, node_id)
    if below is not None:
        return ".".join(str(step) for step in below)
    for index, entry in enumerate(reversed(mm.cut_stack), start=1):
        if entry.id == node_id:
            return f"s{index}"
        inside = _path_in(entry, node_id)
        if inside is not None:
            return "s" + ".".join(str(step) for step in [index, *inside])
    return "?"
