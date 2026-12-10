"""Write what a script of keystrokes does to a cell's text, for the port to be checked against.

  python3 tools/buffer_golden.py

Each script is a list of operations applied to one starting text; after every operation the text,
the caret and the selection are recorded. Nothing is drawn, so nothing about the screen is in here:
this is the editing behaviour itself — where a caret lands after a word jump, whether a vertical
move keeps its column through a short line, when a burst of typing is one undo step.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider.editing import Buffer  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "buffer.json"

PARAGRAPH = (
    "the quick brown fox\n"
    "jumps\t\tover the lazy dog\n"
    "\n"
    "a second paragraph, with punctuation: and a dash — and an ellipsis …\n"
)

SCRIPTS = {
    "typing": [
        ("insert", "one"), ("insert", " two"), ("backspace", None), ("insert", "\nthree"),
        ("home", False), ("insert", "X"), ("end", False), ("delete", None),
        ("undo", None), ("undo", None), ("redo", None),
    ],
    "words": [
        ("word_left", False), ("word_left", False), ("delete_word_after", None),
        ("word_right", True), ("word_right", True), ("delete_word_before", None),
        ("select_word", 5), ("insert", "replaced"), ("undo", None),
    ],
    "columns": [
        ("down", False), ("down", False), ("down", False), ("up", False),
        ("set_caret_from", (1, 10)), ("down", False), ("up", False), ("page_down", False),
        ("page_up", True), ("left", False), ("right", False),
    ],
    "selection": [
        ("select_all", None), ("insert", "gone"), ("undo", None),
        ("select_word", 0), ("left", True), ("right", False), ("right", True),
        ("document_end", True), ("home", False), ("drop_selection", None),
    ],
    "overwrite": [
        ("set_caret", 0), ("overwrite", True), ("insert", "THE"), ("overwrite", False),
        ("insert", "!"), ("document_end", False), ("insert", "end"),
    ],
    "clipping": [
        ("limit", 12), ("document_end", False), ("insert", "more and more and more"),
        ("undo", None), ("select_all", None), ("insert", "abcdefghijklmnop"),
    ],
    "unicode": [
        ("document_end", False), ("insert", " 👍🏽"), ("word_left", False), ("backspace", None),
        ("set_caret_from", (0, 20)), ("insert", "x"),
    ],
    "empty": [
        ("insert", "a"), ("backspace", None), ("backspace", None), ("undo", None),
        ("redo", None), ("delete", None),
    ],
}

#: Starting texts, by script. A script may start from nothing at all.
START = {"empty": "", "clipping": "short text"}

#: The moves, which all take "and keep the selection growing" as a keyword.
MOVES = {
    "left", "right", "up", "down", "home", "end", "page_up", "page_down",
    "word_left", "word_right", "document_home", "document_end",
}


def main() -> int:
    out: dict[str, object] = {}
    for name, script in SCRIPTS.items():
        buffer = Buffer(START.get(name, PARAGRAPH))
        steps = []
        for op, argument in script:
            if op == "limit":
                buffer.limit = argument
            elif op == "overwrite":
                buffer.overwrite = argument
            elif op in MOVES:
                getattr(buffer, op)(extend=argument)
            elif op == "set_caret_from":
                buffer.set_caret_from(*argument)
            elif argument is None:
                getattr(buffer, op)()
            else:
                getattr(buffer, op)(argument)
            steps.append(
                {
                    "op": op,
                    "argument": list(argument) if isinstance(argument, tuple) else argument,
                    "text": buffer.text,
                    "caret": buffer.caret,
                    "selection": list(buffer.selection()) if buffer.selection() else None,
                }
            )
        out[name] = {"start": START.get(name, PARAGRAPH), "steps": steps}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(OUT.parents[3])}: {sum(len(v['steps']) for v in out.values())} steps")
    return 0


if __name__ == "__main__":
    sys.exit(main())
