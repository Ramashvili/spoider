"""Write what the old keymap answers, so the port can be checked against it.

  python3 tools/keys_golden.py

Three things are written: the spelling rules a terminal forces on a chord (`ordered`, `shown`,
`pressable`, `spellings`), the resolved keymaps for a default file and for one that overrides two
lines and clashes once, and the lookup of a pressed key to its action in both modes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider import keys  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "keys.json"

CHORDS = [
    "ctrl+k", "shift+w", "W", "comma", "full_stop", "question_mark", "grave_accent",
    "ctrl+alt+shift+e", "shift+ctrl+e", "alt+ctrl+r", "e+r", "r+alt", "ctrl+", "ctrl+/",
    "shift+enter", "enter", "tab", "up", "pageup", "insert", "f9", "alt+backspace",
]

OVERRIDES = {
    "cut": "ctrl+x",
    "undo": "alt+z",
    "mark": "ctrl+x",  # clashes with the line above it: the first claim stands
    "nothing_is_called_this": "ctrl+q",
}

KEYS = ["ctrl+k", "K", "k", "comma", ",", "full_stop", ".", "w", "W", "question_mark", "?", "f1",
        "ctrl+w", "ctrl+shift+left", "shift+left", "left", "enter", "escape", "tab", "backspace"]


def main() -> int:
    body = {
        "ordered": {chord: keys.ordered(chord) for chord in CHORDS},
        "shown": {chord: keys.shown(chord) for chord in CHORDS},
        "pressable": {chord: keys.pressable(chord) for chord in CHORDS},
        "spellings": {chord: keys.spellings(chord) for chord in CHORDS},
        "keymap": keys.build_keymap(),
        "keymap_input": keys.build_keymap(mode="input"),
        "keymap_overridden": keys.build_keymap(OVERRIDES),
        "binding_keymap": keys.build_binding_keymap(),
        "chords_by_id": keys.chords_by_id(),
        "clashes": keys.resolve(OVERRIDES)[1],
        "action_for": {key: keys.action_for(keys.action_chords(), key) for key in KEYS},
        "input_for": {key: keys.input_action(key) for key in KEYS},
    }
    OUT.write_text(json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(OUT.parents[3])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
