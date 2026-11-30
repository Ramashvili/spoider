"""Merging one map with the version that was written to its file.

Two instances of the editor, or an editor and a shell script, share nothing but the file. A reload
therefore cannot ask anyone what happened: it has three documents and has to work it out. They are
the document this buffer last saw on disk (`base`), the document in the buffer (`ours`) and the one
the file holds now (`theirs`).

Cell ids are random and written into the file, which is what makes this tractable. Two instances
that create a cell at the same moment never choose the same id, so identity survives a merge and a
cell's text says who changed it. Merging is then per cell: a cell one side changed takes that side,
a cell both sides changed is a conflict, and the caller decides what a conflict means.

Nothing here touches the editor, the screen or the filesystem, so the rules can be tested as rules.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import MindMap, Node

#: A cell's identity is its id: these are the things a merge can move.
CONTENT = ("text", "mark", "collapsed")

#: The two places children can hang from. The tree has a root cell of its own; the cut stack is a
#: list of cells that belong to no tree, so it hangs from a name no id can be.
TREE = "\x00tree"
STACK = "\x00stack"

#: Settings that are one value for the whole file, merged field by field, ours first.
#: Settings that are one value for the whole file. Claims are not among them: each instance's is its
#: own line, and they merge key by key (`_merge_claims`).
SETTINGS = ("spacing", "layout", "colours", "marks", "justify", "cursor")


@dataclass
class Merged:
    """What the two documents add up to, and where they disagreed."""

    document: dict
    #: Ids both sides changed in different ways. Ours is what the document holds for each of them.
    conflicts: tuple[str, ...] = ()
    #: Ids the other side is responsible for: taken from the file rather than from the buffer.
    taken: tuple[str, ...] = ()
    #: Lines of the map that are in the merged document and not in `ours`.
    added: int = 0
    #: Lines of the map that are in `ours` and not in the merged document.
    dropped: int = 0

def mind_map_of(document: dict) -> MindMap:
    """A document dict read back as a map, for comparing and for the editor to adopt."""
    return MindMap.from_dict(document)


def _content(node: Node) -> tuple[str, str | None, bool]:
    return (node.text, node.mark, node.collapsed)


def _shape(mm: MindMap) -> tuple[dict[str, tuple[str, str | None, bool]], dict[str, list[str]]]:
    """Every cell in the document, by id, with its content and the order of its children.

    The cut stack is part of the merge: an entry there is a cell with children like any other, hung
    from `STACK` because it belongs to no tree.
    """

    cells: dict[str, tuple[str, str | None, bool]] = {}
    kids: dict[str, list[str]] = {}

    def walk(node: Node, parent: str) -> None:
        cells[node.id] = _content(node)
        kids[parent] = [*kids.get(parent, []), node.id]
        for child in node.children:
            walk(child, node.id)

    walk(mm.root, TREE)
    for entry in mm.cut_stack:
        walk(entry, STACK)
    return cells, kids


def _merge_cells(
    base: dict[str, tuple[str, str | None, bool]],
    ours: dict[str, tuple[str, str | None, bool]],
    theirs: dict[str, tuple[str, str | None, bool]],
) -> tuple[dict[str, tuple[str, str | None, bool]], set[str], set[str]]:
    """Which cells survive, with whose content, and which of them both sides touched.

    Returns the merged content by id, the ids taken from the file, and the ids in conflict.
    """

    merged: dict[str, tuple[str, str | None, bool]] = {}
    taken: set[str] = set()
    conflicts: set[str] = set()
    for node_id in base.keys() | ours.keys() | theirs.keys():
        was = base.get(node_id)
        mine = ours.get(node_id)
        other = theirs.get(node_id)
        if mine is None and other is None:
            continue  # gone from both sides: nothing to merge
        if mine is None:
            if was is None:
                merged[node_id] = other  # type: ignore[assignment]
                taken.add(node_id)
                continue
            if other is not None and other != was:
                # we deleted it, they changed it. A deletion is a decision, so ours stands, but the
                # file's version is worth a line of its own: it is the one thing a reader would want
                # back
                conflicts.add(node_id)
            continue
        if other is None:
            if was is None or mine != was:
                merged[node_id] = mine  # ours added it, or changed it while they deleted it
                if was is not None:
                    conflicts.add(node_id)
                continue
            continue  # they deleted a cell we did not touch
        if other == mine:
            merged[node_id] = mine
            continue
        if was is not None and mine == was:
            merged[node_id] = other
            taken.add(node_id)
            continue
        if was is not None and other == was:
            merged[node_id] = mine
            continue
        if was is None:
            # both sides created this id: only reachable from a hand-edited file, and ours is the
            # one the reader has in front of them
            merged[node_id] = mine
            conflicts.add(node_id)
            continue
        merged[node_id] = mine
        conflicts.add(node_id)
    return merged, taken, conflicts


def _order(ours: list[str], theirs: list[str], alive: set[str]) -> list[str]:
    """The children of one parent, ours first, with the file's new ones set where they stand.

    Ours is the order on the screen, so it leads. A cell the file added is placed after the nearest
    sibling before it that also survives, which is where a reader would look for it; one that has no
    such sibling goes to the head of the list, as it does in the file.
    """

    kept = [child for child in ours if child in alive]
    seen = set(kept)
    for index, child in enumerate(theirs):
        if child not in alive or child in seen:
            continue
        anchor: str | None = None
        for earlier in reversed(theirs[:index]):
            if earlier in kept:
                anchor = earlier
                break
        if anchor is None:
            kept.insert(0, child)
        else:
            kept.insert(kept.index(anchor) + 1, child)
        seen.add(child)
    return kept


def merge(base: MindMap, ours: MindMap, theirs: MindMap) -> Merged:
    """The two documents as one, with ours kept wherever both sides touched the same cell."""

    base_cells, _base_kids = _shape(base)
    our_cells, our_kids = _shape(ours)
    their_cells, their_kids = _shape(theirs)

    content, taken, conflicts = _merge_cells(base_cells, our_cells, their_cells)
    alive = set(content)

    kids: dict[str, list[str]] = {}
    for parent in set(base_cells) | set(our_kids) | set(their_kids):
        ordered = _order(our_kids.get(parent, []), their_kids.get(parent, []), alive)
        # a child whose parent did not survive climbs to the nearest ancestor that did, which is
        # what keeps a cell ours still holds from vanishing along with the parent they deleted
        if parent not in alive and parent not in (TREE, STACK):
            continue
        kids[parent] = ordered

    orphans = set(alive) - {child for children in kids.values() for child in children}
    for orphan in orphans:  # only reachable when a parent was dropped and a child kept
        kids.setdefault(TREE, []).insert(0, orphan)

    def pick(name: str) -> object:
        """One setting: ours when this buffer changed it, the file's when it did not."""
        mine, was, other = getattr(ours, name), getattr(base, name), getattr(theirs, name)
        return other if mine == was else mine

    document: dict[str, object] = {
        "version": 1,
        "spacing": pick("spacing"),
        "layout": pick("layout"),
        "colours": pick("colours"),
        "marks": list(pick("marks")),  # type: ignore[call-overload]
        "cursor": pick("cursor") or "",
        "root": _build(kids[TREE][0], kids, content),
        "cut": [_build(entry, kids, content) for entry in kids.get(STACK, [])],
    }
    if pick("justify"):
        document["justify"] = pick("justify")
    claims = _merge_claims(base.editing, ours.editing, theirs.editing)
    if claims:
        document["editing"] = claims

    added = len(set(content) - set(our_cells))
    dropped = len(set(our_cells) - set(content))
    return Merged(
        document=document,
        conflicts=tuple(sorted(conflicts)),
        taken=tuple(sorted(taken)),
        added=added,
        dropped=dropped,
    )


def _merge_claims(
    base: dict[str, dict[str, object]],
    ours: dict[str, dict[str, object]],
    theirs: dict[str, dict[str, object]],
) -> dict[str, dict[str, object]]:
    """Each instance's claim, key by key: released by the side that released it, kept otherwise.

    A claim is a line per instance, so it merges like a set of lines rather than like a value: two
    instances opening different cells both keep theirs, and a release is a line taken out, which only
    the side that took it out can mean.
    """
    merged: dict[str, dict[str, object]] = {}
    for instance in base.keys() | ours.keys() | theirs.keys():
        was, mine, other = base.get(instance), ours.get(instance), theirs.get(instance)
        if mine is None:
            if other is not None and other != was:
                merged[instance] = other  # they moved it after we let go
            continue
        if other is None:
            if was is None:
                merged[instance] = mine  # new here, and the file has not seen it yet
            continue  # released on their side, so it is released
        if other == mine:
            merged[instance] = mine
        elif was is not None and mine == was:
            merged[instance] = other  # only they moved it
        else:
            merged[instance] = mine  # only we moved it, or both: ours, as everywhere else
    return merged


def _build(node_id: str, kids: dict[str, list[str]], content: dict) -> dict:
    text, mark, collapsed = content[node_id]
    return {
        "id": node_id,
        "text": text,
        "collapsed": collapsed,
        "mark": mark,
        "children": [_build(child, kids, content) for child in kids.get(node_id, [])],
    }


def conflicts_word(count: int) -> str:
    return "1 cell" if count == 1 else f"{count} cells"
