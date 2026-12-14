"""Replay scripts of keys through the Python app and record what the text editing did.

  python tools/editing_golden.py        # writes tests/corpus/golden/editing.json

Run it where the Python program is: the branch `python-maintenance`, with this file in that tree's
`tools/` and its `src/` beside it. The golden it writes is brought back here and committed — it is the
old program's answer, so it is never regenerated to make a comparison pass.

`scenarios.json` records the map after every key; this records the cell being typed into, which is
the other half of the same behaviour: the words, the caret, the selection, the bursts of one visit,
the history a cell keeps after its visit is over, and the document's own two stacks. A `^Z` inside a
cell, a visit reopened, a step taken back on the map: none of those move the picture the scenarios
compare, and all of them are what a reader feels.

The map's own stack is recorded too, and `dirty`: "is there work to save" is part of what typing
does, and a step that changed nothing for `^Z` to walk is exactly the kind of difference this record
exists to catch.

Ids are random, so a cell is named by its path from the root (`2.0`), and a cell on the cut stack by
its entry and path inside it (`s1.0`).
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.app import SpoiderApp
from spoider.drawers import PromptBar
from spoider.model import MindMap, Node

MAPS = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "maps"
OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "editing.json"

#: Scripts of keys, in the terminal's own spelling, read as sentences. This record is about the field's
#: *semantics* and not about its feel: goldens exist to keep this program compatible with the old one's
#: files, prints and shares, and how a cell is typed into is this program's own answer. A script belongs
#: here when it holds a rule a reader would lose words over, not when it surveys the keys; the two front
#: ends' own agreement is held by `crates/tui/tests/front_ends.rs`. "open this cell, type two
#: bursts, take one back, leave it, open it again, and take the earlier visit back".
SCRIPTS: list[tuple[str, str, list[str]]] = [
    # one visit: typing is bursts, ^Z walks them, and the map is untouched
    ("a visit types and takes its own bursts back", "spacing-default",
     ["right", "e", "a", "b", "ctrl+z", "ctrl+z", "ctrl+r", "ctrl+z", "ctrl+z"]),
    # the rule the reference holds: an open cell never reaches for the map's step
    ("an exhausted cell swallows the undo", "spacing-default",
     ["right", "e", "a", "ctrl+z", "ctrl+z", "ctrl+z", "ctrl+z"]),
    # a cell remade by a line break is three bursts, and three presses of ^Z walk all of them; the
    # fourth does nothing, and the visit still made one step of the map that ^Z takes back
    ("three bursts are three steps", "spacing-default",
     ["right", "e", "a", "shift+enter", "b", "shift+enter", "c",
      "ctrl+z", "ctrl+z", "ctrl+z", "ctrl+z", "enter", "ctrl+z"]),
    # the visit ends: the map's step goes in, and the cell's bursts are filed for the next visit
    ("a committed visit keeps its bursts", "spacing-default",
     ["right", "e", "a", "shift+enter", "b", "enter", "e", "ctrl+z", "ctrl+z"]),
    # the move that makes the two histories one: the step carries the stacks both ways
    ("the map's undo takes the bursts and the redo puts them back", "spacing-default",
     ["right", "e", "a", "enter", "ctrl+z", "e", "ctrl+z", "ctrl+z", "escape", "ctrl+r", "e",
      "ctrl+z"]),
    # a cell made a keystroke ago: the making is the step its typing rides on
    ("a fresh cell rides the step that made it", "spacing-default",
     ["right", "tab", "h", "i", "enter", "ctrl+z", "ctrl+r", "e", "ctrl+z"]),
    # abandoning a visit: the words stand, and nothing of it is filed
    ("a discarded visit leaves nothing", "spacing-default",
     ["right", "e", "a", "enter", "e", "b", "ctrl+c", "e", "ctrl+z"]),
    # the caret is where the last visit left it
    ("a visit opens where the last one stopped", "spacing-default",
     ["right", "e", "home", "x", "right", "enter", "e"]),
    # the caret's own walks inside a visit, and a selection that grows and is replaced
    ("the caret walks words and a selection grows", "multiline",
     ["e", "ctrl+home", "ctrl+right", "shift+ctrl+right", "right", "x", "ctrl+z"]),
    # overwrite is a mode of the visit, and its letters are bursts like any other
    ("overwrite replaces instead of inserting", "spacing-default",
     ["right", "e", "home", "insert", "z", "z", "ctrl+z", "insert"]),
    # a cut-stack entry is a cell: its visit, its bursts and the map's step all behave the same
    ("a cut entry is typed into and taken back", "stack",
     ["p", "e", "!", "enter", "p", "ctrl+z"]),
    ("a cut entry reopened walks its visit", "stack",
     ["p", "e", "!", "enter", "e", "ctrl+z", "ctrl+z"]),
    # a prompt is the cell editor with a word in it: typing, its own undo, its word moves
    ("a find prompt is typed into and taken back", "spacing-default",
     ["ctrl+f", "d", "r", "a", "f", "t", "ctrl+z", "ctrl+z", "ctrl+r"]),
    ("a prompt's word moves take words", "spacing-default",
     ["ctrl+f", "o", "n", "e", "space", "t", "w", "o", "ctrl+left", "alt+backspace"]),
    # the offered value is replaced by the first thing typed into it, and the offer is one burst
    # of its own: a ^Z in the prompt gives it back
    ("a prompt's offer gives way to the first keystroke", "spacing-default",
     ["ctrl+w", "x", "ctrl+z"]),
    # an answer is remembered, offered again, and walked
    ("a search is offered again and its history walked", "spacing-default",
     ["ctrl+f", "a", "enter", "ctrl+f", "b", "enter", "ctrl+f", "up", "up", "down"]),
    # a prompt closed leaves the map where it stood
    ("escape leaves a prompt and the map keeps its place", "spacing-default",
     ["ctrl+f", "a", "b", "escape", "ctrl+f", "ctrl+z"]),
    # a width is asked for while a cell is open: the question takes the keys, the cell waits
    ("a width is asked for over the cell being typed into", "spacing-default",
     ["right", "e", "ctrl+j", "2", "0", "enter"]),
    # marks are a word too, and the caret in them walks like any other
    ("marks are typed into and taken back", "spacing-default",
     ["ctrl+w", "k", "ctrl+z", "ctrl+z"]),
]

#: The key names a terminal has, so a script can say them. Anything else longer than one character
#: is text, and is pressed a character at a time.
NAMED = {
    "tab", "enter", "escape", "backspace", "delete", "insert", "space", "home", "end", "pageup",
    "pagedown", "left", "right", "up", "down", "minus", "plus", "f1", "f2", "f3", "f4", "f5", "f6",
    "f7", "f8", "f9", "f10", "f11", "f12",
}


def keys_of(key: str) -> list[str]:
    """One script entry as the keys it means: a name, a chord, or the characters of a word."""
    if len(key) == 1 or "+" in key or key in NAMED:
        return [key]
    return list(key)


def path_of(node: Node, wanted: str) -> str | None:
    """The way to a cell from a root, as numbers: stable across two programs, unlike the id."""
    if node.id == wanted:
        return ""
    for index, child in enumerate(node.children):
        found = path_of(child, wanted)
        if found is not None:
            return f"{index}.{found}" if found else str(index)
    return None


def cell_path(mm: MindMap, wanted: str | None) -> str | None:
    """A cell's name in either document: the map's path, or the entry's and the path inside it."""
    if wanted is None:
        return None
    for index, entry in enumerate(mm.cut_stack):
        found = path_of(entry, wanted)
        if found is not None:
            return f"s{index}" + (f".{found}" if found else "")
    return path_of(mm.root, wanted)


def shape(node: Node) -> dict:
    return {
        "text": node.text,
        "mark": node.mark,
        "collapsed": bool(node.collapsed),
        "children": [shape(child) for child in node.children],
    }


def prompt_state(app: SpoiderApp) -> dict | None:
    """The line a question is asked on, when one is open: the text in it and where the caret is.

    The selection is not recorded on purpose. The reference does not select the value it offers; it
    holds a flag and takes the whole line on the first keystroke. The port draws what it offers
    chosen, which is the owner's rule for every prompt, so the two disagree on the selection and
    agree on everything a key leaves behind.
    """
    bar = app.query_one(PromptBar)
    if not bar.display:
        return None
    return {"label": bar.label, "text": bar.value, "caret": bar.buffer.caret}


def state(app: SpoiderApp) -> dict:
    """Everything the text editing is answerable for, after one key."""
    buffer = app._buffer
    selection = buffer.selection() if buffer is not None else None
    return {
        "focus": cell_path(app.mm, app.focus),
        "panel": bool(app.stack_open),
        "editing": cell_path(app.mm, app._edit_id) if app.editing else None,
        "text": buffer.text if buffer is not None else None,
        "caret": buffer.caret if buffer is not None else None,
        "selection": list(selection) if selection is not None else None,
        "overwrite": bool(buffer.overwrite) if buffer is not None else False,
        "bursts": [len(buffer.stacks()[0]), len(buffer.stacks()[1])] if buffer is not None else None,
        "history": [len(app._undo), len(app._redo)],
        "dirty": bool(app.dirty),
        "doc": shape(app.mm.root),
        "stack": [shape(entry) for entry in app.mm.cut_stack],
        "prompt": prompt_state(app),
    }


async def replay(fixture: str, keys: list[str]) -> list[dict]:
    work = Path(tempfile.mkdtemp()) / "map.spoider"
    shutil.copy(MAPS / f"{fixture}.spoider", work)
    config = work.parent / "config.spoider"
    config.write_text("", encoding="utf-8")
    app = SpoiderApp(work, config_path=config, demo=False)
    async with app.run_test(size=(110, 26)) as pilot:
        await pilot.pause()
        states = [state(app)]
        for key in keys:
            for part in keys_of(key):
                await pilot.press(part)
                await pilot.pause()
                states.append(state(app))
        return states


def main() -> None:
    goldens = {}
    for name, fixture, keys in SCRIPTS:
        goldens[name] = {
            "fixture": fixture,
            "keys": keys,
            "states": asyncio.run(replay(fixture, keys)),
        }
        print(f"{name}: {len(keys)} keys")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(goldens, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(OUT.parent.parent.parent.parent)}")


if __name__ == "__main__":
    main()
