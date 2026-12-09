"""Replay a script of keys through the Python app and record the state after each one.

The goldens this writes are the only comparison of the two programs that is about *behaviour* rather
than about one function: a key goes in through each program's own front door, and what comes out is
the whole map, the cursor, the picks and the stack. A difference here is a difference a reader would
see, which is what the port is for.

    python tools/scenario_golden.py            # write tests/corpus/golden/scenarios.json

The ids of new cells are random, so every cell is recorded by its path from the root: `2.0` is the
first child of the third branch.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from pathlib import Path

from spoider.app import SpoiderApp
from spoider.model import Node

MAPS = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "maps"
OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "scenarios.json"

# Every script is a fixture and the keys pressed, in one program's spelling. Read them as sentences:
# "walk to the second branch, cut it, open the stack, delete the entry".
SCRIPTS: list[tuple[str, str, list[str]]] = [
    (
        "walk and travel",
        "spacing-default",
        ["right", "down", "down", "left", "up", "home", "end", "pageup", "pagedown"],
    ),
    ("a run is picked with shift", "spacing-default", ["right", "shift+down", "shift+down", "escape"]),
    ("typing grows the box", "spacing-default", ["right", "e", " ", "h", "e", "y", "enter"]),
    (
        "typing is one step of history",
        "spacing-default",
        ["right", "e", "a", "b", "c", "escape", "ctrl+z", "ctrl+y"],
    ),
    ("tab makes a cell and escape takes it away", "spacing-default", ["tab", "escape", "tab", "x", "enter"]),
    ("a cut goes to the stack and back", "spacing-default", ["right", "ctrl+k", "ctrl+u"]),
    (
        "the stack opens as a panel",
        "stack",
        ["p", "down", "down", "up", "p"],
    ),
    (
        "a panel cell is typed into",
        "stack",
        ["p", "e", "!", "enter", "p", "ctrl+u"],
    ),
    ("a panel cell is deleted", "stack", ["p", "down", "delete", "p"]),
    ("marks ride the cell", "marks", ["right", "w", "right", "down", "down"]),
    ("a find jumps to a match", "notes", ["ctrl+f", "d", "r", "a", "w", "enter", "ctrl+n", "escape"]),
    ("folding hides what is under a cell", "spacing-default", ["right", "t", "down", "t"]),
    ("spacing and shape follow the keys", "spacing-default", ["=", "=", "minus", "ctrl+l", "ctrl+l"]),
    ("colours follow the key", "spacing-default", ["c"]),
    ("undo takes back a delete", "spacing-default", ["right", "delete", "ctrl+z"]),
    ("paste parks a cut under another cell", "spacing-default", ["right", "ctrl+k", "down", "ctrl+u"]),
    # The long ones: several kinds of change in one script, so every state after a key is a place the
    # two programs have had to arrive at the same way, not just a single action in isolation.
    (
        "a run is cut and pasted under another branch, then undone and redone",
        "spacing-default",
        [
            "right",
            "shift+down",
            "ctrl+k",
            "up",
            "up",
            "ctrl+u",
            "ctrl+z",
            "ctrl+z",
            "ctrl+y",
            "ctrl+y",
            "escape",
        ],
    ),
    (
        "a panel entry is renamed, marked, folded, moved and given a child",
        "stack",
        [
            "p",
            "e",
            " renamed",
            "enter",
            "w",
            "t",
            "alt+up",
            "alt+down",
            "tab",
            "leaf",
            "enter",
            "p",
            "ctrl+u",
        ],
    ),
    (
        "a cut is rearranged inside the panel and deleted from it",
        "stack",
        ["p", "down", "ctrl+u", "down", "ctrl+k", "up", "ctrl+d", "p", "ctrl+z", "p"],
    ),
    # -- the audit batch: the corners the four long ones did not reach
    ("a find is left before a run, and a run before nothing", "spacing-default",
     ["ctrl+f", "a", "enter", "shift+down", "escape", "escape", "escape"]),
    ("the panel closes back to the cell the map left", "stack",
     ["right", "p", "down", "down", "p"]),
    ("an empty stack opens nothing", "spacing-default", ["p", "down"]),
    ("undo in the panel takes the last entry and closes it", "stack",
     ["p", "ctrl+d", "ctrl+d", "ctrl+d", "ctrl+z"]),
    ("a run is marked and folded together", "spacing-default",
     ["right", "shift+down", "w", "t", "escape"]),
    ("spacing walks to its ends and stops", "spacing-default",
     ["=", "=", "=", "-", "-", "-", "-", "-"]),
    ("a cell is justified while it is typed into", "multiline", ["e", "ctrl+j", "20", "enter"]),
    ("a cell's words are copied and typed into another", "spacing-default",
     ["right", "alt+6", "down", "e", "ctrl+u", "enter"]),
    ("select all then mark the whole level", "spacing-default", ["ctrl+a", "w", "escape"]),
    ("a run is cut, pasted, undone and redone", "spacing-default",
     ["right", "shift+down", "ctrl+k", "up", "ctrl+u", "ctrl+z", "ctrl+y"]),
    ("a new line inside a cell grows the box", "spacing-default",
     ["e", "shift+enter", "second", "enter"]),
    ("overwrite replaces instead of inserting", "spacing-default",
     ["e", "insert", "z", "insert", "enter"]),
    ("home, end and the sibling ends in the panel", "stack",
     ["p", "down", "home", "end", "alt+up", "alt+down", "p"]),
    ("a find inside the panel walks the stack", "stack",
     ["p", "ctrl+f", "cut", "enter", "alt+f", "escape", "escape"]),
    ("the marks prompt sets the vocabulary", "spacing-default", ["ctrl+w", "enter"]),
    ("a cell is written to another file", "spacing-default", ["ctrl+o", "enter"]),
    (
        "three cells are typed one after another, then taken back one at a time",
        "spacing-default",
        [
            "right",
            "tab",
            "one",
            "enter",
            "two",
            "enter",
            "three",
            "escape",
            "ctrl+z",
            "ctrl+z",
            "ctrl+z",
            "ctrl+y",
            "ctrl+z",
        ],
    ),
]


#: The key names a terminal has, so a script can say them. Anything else longer than one character
#: is text, and is pressed a character at a time: `pilot.press(" renamed")` presses a key called
#: " renamed", which no terminal has, and the script would quietly type nothing.
NAMED = {
    "tab",
    "enter",
    "escape",
    "backspace",
    "delete",
    "insert",
    "space",
    "home",
    "end",
    "pageup",
    "pagedown",
    "left",
    "right",
    "up",
    "down",
    "minus",
    "plus",
    "f1",
    "f2",
    "f3",
    "f4",
    "f5",
    "f6",
    "f7",
    "f8",
    "f9",
    "f10",
    "f11",
    "f12",
}


def keys_of(key: str) -> list[str]:
    """One script entry as the keys it means: a name, a chord, or the characters of a word."""
    if len(key) == 1 or "+" in key or key in NAMED:
        return [key]
    return list(key)


def path_of(root: Node, wanted: str) -> str | None:
    """The way to a cell from the root, as numbers: stable across two programs, unlike the id."""

    def walk(node: Node, way: list[str]) -> str | None:
        if node.id == wanted:
            return ".".join(way) if way else ""
        for index, child in enumerate(node.children):
            found = walk(child, [*way, str(index)])
            if found is not None:
                return found
        return None

    return walk(root, [])


def shape(node: Node) -> dict:
    """What a cell is, without its id: the words, the mark, whether it is folded, and what is under
    it. Everything a reader could see; nothing a program chose at random."""
    return {
        "text": node.text,
        "mark": node.mark,
        "collapsed": bool(node.collapsed),
        "children": [shape(child) for child in node.children],
    }


def state(app: SpoiderApp) -> dict:
    document = app.document
    picks = sorted(
        path
        for path in (path_of(document.root, picked) for picked in app.picks)
        if path is not None
    )
    return {
        "focus": path_of(document.root, app.focus),
        "picks": picks,
        "find": bool(getattr(app, "_find_mode", False)),
        "query": getattr(app, "search_query", ""),
        "doc": shape(document.root),
        "map": shape(app.mm.root),
        "stack": [shape(node) for node in app.mm.cut_stack],
        "spacing": document.spacing,
        "layout": document.layout,
        "colours": document.colours,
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
    OUT.write_text(json.dumps(goldens, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{OUT.relative_to(OUT.parent.parent.parent.parent)}")


if __name__ == "__main__":
    main()
