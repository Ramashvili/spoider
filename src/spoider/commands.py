"""The verbs that work on a map without opening the editor: `--print` and the three edits.

Everything here goes through `MindMap`: the file is loaded, changed, and saved by the model, so
the document's own state survives an edit made from a script. A program that rewrites the JSON
by hand loses what it does not know about, which is `spacing`, `layout`, `colours`, `marks`,
`justify` and `cursor`.

A cell can be named either way, the same as `--cursor`: an address (`0`, `7.4.9`, `s2.1`) or an
id. Omission keeps what is there; an empty `--text` or `--mark` clears the field it names.
"""

from __future__ import annotations

from pathlib import Path

from .addressing import address_of, cell, find
from .editing import reflow
from .model import MindMap, Node, new_id
from .text import clean_text, unwrapped


class CommandError(Exception):
    """What was asked for cannot be done: `main` prints the sentence and exits 2."""


TRUE_WORDS = ("true", "1")
FALSE_WORDS = ("false", "0")

#: The widths a reflow is allowed to use, the same ones `^J` clamps to. Outside them the caller is
#: told rather than quietly given a different number.
JUSTIFY_MIN = 10
JUSTIFY_MAX = 400


def flag_collapsed(text: str) -> bool:
    """`true`/`1` or `false`/`0`, the two ways the same switch is typed."""
    word = text.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise CommandError(f"wrong value; --collapsed takes true or false, not {text!r}")


def flag_justify(text: str) -> int:
    """The width to reflow a cell's text to, the same range `^J` offers."""
    try:
        number = int(text.strip())
    except ValueError:
        raise CommandError(
            f"wrong value; --justify takes a width from {JUSTIFY_MIN} to {JUSTIFY_MAX}, "
            f"not {text!r}"
        ) from None
    if not JUSTIFY_MIN <= number <= JUSTIFY_MAX:
        raise CommandError(
            f"wrong value; --justify takes a width from {JUSTIFY_MIN} to {JUSTIFY_MAX}, "
            f"not {number}"
        )
    return number


def one_cell(mm: MindMap, where: str) -> tuple[Node, bool]:
    """The cell `where` names, or a sentence saying it names none."""
    found = find(mm, where)
    if found is None:
        raise CommandError(f"unknown cell; the map has no cell at {where!r}")
    return found


def _checked_id(mm: MindMap, wanted: str | None) -> str:
    """The id a new cell wears: the one asked for, or a fresh one.

    A wanted id that is already in use is an error rather than a quiet repair: a script that
    asked for one id and got another would be told a lie it cannot see.
    """
    if wanted is None:
        return new_id()
    if not wanted.strip() or any(character.isspace() for character in wanted):
        raise CommandError(
            f"wrong id; an id cannot be {wanted!r}: an id is at least one character and "
            "holds no spaces"
        )
    if cell(mm, wanted) is not None:
        raise CommandError(
            f"duplicate id; the map already has a cell with id {wanted!r}: choose another "
            "value, or use --edit to change the cell that has it"
        )
    return wanted


def locked(path: Path, node_id: str) -> bool:
    """Whether an editor has this cell open, read from the lock directory beside the map.

    A script reads what the editor reads: a lock whose process is gone from this machine is nobody's,
    the same verdict the editor reaches. Only an edit of the cell itself is refused. Adding a child
    changes the parent's list of children, which merges without a conflict, while a change to the
    cell's own text would be reverted by the other instance's next save, since that save takes its
    side of the cell.
    """
    from .claims import holders

    try:
        return node_id in holders(path, mine=None)
    except OSError:
        # a directory this reader cannot look into answers nothing, and an advisory lock is not
        # worth refusing an edit over: the editor would be told about a lock it cannot see either
        return False


def _wrapped(text: str, justify: str | None) -> str:
    """The cell's text, reflowed when a width was asked for, exactly as `^J` would leave it."""
    if justify is None:
        return text
    return reflow(text, flag_justify(justify))


def _made(
    mm: MindMap,
    *,
    set_id: str | None,
    text: str | None,
    mark: str | None,
    collapsed: str | None,
    justify: str | None,
) -> Node:
    """A cell from the flags, with the omissions meaning what the document already says."""
    return Node(
        text=_wrapped(clean_text(text or ""), justify),
        id=_checked_id(mm, set_id),
        mark=mark or None,
        collapsed=flag_collapsed(collapsed) if collapsed is not None else False,
    )


def add_child(
    mm: MindMap,
    parent_where: str,
    *,
    set_id: str | None = None,
    text: str | None = None,
    mark: str | None = None,
    collapsed: str | None = None,
    justify: str | None = None,
) -> Node:
    """Put a new cell under an existing one, as its last child."""
    parent, _on_stack = one_cell(mm, parent_where)
    node = _made(
        mm, set_id=set_id, text=text, mark=mark, collapsed=collapsed, justify=justify
    )
    mm.insert(parent, node)
    return node


def add_to_cut_stack(
    mm: MindMap,
    *,
    set_id: str | None = None,
    text: str | None = None,
    mark: str | None = None,
    collapsed: str | None = None,
    justify: str | None = None,
) -> Node:
    """Put a new cell on top of the cut stack: no parent, waiting to be pasted."""
    node = _made(
        mm, set_id=set_id, text=text, mark=mark, collapsed=collapsed, justify=justify
    )
    mm.push_cut([node])
    return node


def edit(
    mm: MindMap,
    where: str,
    *,
    path: Path | None = None,
    text: str | None = None,
    mark: str | None = None,
    collapsed: str | None = None,
    justify: str | None = None,
) -> Node:
    """Change what was given and leave the rest alone.

    Refused while an editor has the cell open, which is known from the lock directory beside the
    map: its next save takes its own side of that cell, so an edit written here would be reverted,
    and a caller that is told nothing would believe it worked. A map with no path has no directory
    to ask and no editor to be in the way.
    """
    node, _on_stack = one_cell(mm, where)
    if path is not None and locked(path, node.id):
        raise CommandError(f"locked cell; {node.id} is open in another instance")
    if text is not None or justify is not None:
        node.text = _wrapped(clean_text(text if text is not None else node.text), justify)
    if mark is not None:
        node.mark = mark or None
    if collapsed is not None:
        node.collapsed = flag_collapsed(collapsed)
    return node


def tree(node: Node) -> dict[str, object]:
    """One cell and everything under it, in the shape a writer reads and writes.

    What a cell says and what it wears: `id`, `text`, and `mark` when it has one. The text is the
    words rather than the column they were drawn in: a single line break inside a cell is a wrap,
    so it is joined, and two in a row are a paragraph, so they stay. A fold is not here, because a
    fold is what this reader is looking at and not what the cell holds: its children are printed
    whether it is open or shut.

    A field is there when it is set and absent when it is not, and `mark` is the verb's own name,
    so what a script reads is spelled the way it writes. `children` is always an array, so a leaf
    says it has none rather than leaving the reader to guess.

    Recursive, as deep as `json.dumps` can carry: a map too deep for this is too deep for the
    print it is made for.
    """
    out: dict[str, object] = {"id": node.id, "text": unwrapped(node.text)}
    if node.mark:
        out["mark"] = node.mark
    out["children"] = [tree(child) for child in node.children]
    return out


def document(mm: MindMap, where: str | None = None) -> dict[str, object]:
    """The map as a script wants it: the whole tree, or one cell's subtree, with its stack.

    `path` says where the printed tree sits, so a subtree carries its address and a reader is not
    left to work out which one it was handed. The cut stack rides along with the whole map only:
    it is a second document, its cells are not in the tree, and a cell printed from it needs no
    list of its neighbours. The whole map always carries the key, empty or not, so its presence is
    what tells a document print from a cell print, exactly as `children` tells a leaf from a branch.
    Naming the root is naming the whole map, so `--print 0` and a bare `--print` are one document
    and print one thing.
    """
    if where is None:
        node, on_stack = mm.root, False
    else:
        node, on_stack = one_cell(mm, where)
    out: dict[str, object] = {"path": address_of(mm, node.id)}
    out.update(tree(node))
    if not on_stack and node is mm.root:
        out["stack"] = [tree(entry) for entry in mm.cut_stack]
    return out
