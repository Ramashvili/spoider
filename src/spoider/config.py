"""Per-user editor settings: a flat rc file.

One `key = value` per line, `#` starts a comment, no sections and no quoting —
the shape of /etc/os-release or a .nanorc. The map file holds what makes a map
look the same everywhere; how the *editor* behaves lives here.

```
autosave = false
marks_default = ⭐ 💡 ❓ ⚠️ ✅ 📌 ⌛ 🤡

# add a child and type its name
# add_child = tab
```
"""

from __future__ import annotations

import os
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .files import write_atomic
from .model import MARKS, marks_of

TRUE_WORDS = frozenset({"1", "true", "yes", "on"})

#: The vim keymap for text being typed, written commented out like the other block. Vim's insert
#: mode keeps a few emacs keys; the letters themselves have to type themselves, so they are absent.
VIM_INPUT_BINDS: tuple[tuple[str, str], ...] = (
    ("delete_char_back", "ctrl+h backspace"),
    ("caret_left", "ctrl+b left"),
    ("caret_right", "ctrl+f right"),
)

#: The vim keymap, written into the file commented out so switching is a matter of
#: uncommenting a block. The arrow keys stay on the movement lines: they are not a
#: vim or a nano convention but what every keyboard has, and dropping them would
#: take a hand off the home row for nothing.
VIM_BINDS: tuple[tuple[str, str], ...] = (
    # movement: vim's letters, and the arrows and hjkl beside them
    ("go_up", "k up"),
    ("go_down", "j down"),
    ("go_left", "h left"),
    ("go_right", "l right"),
    # cells
    ("add_child", "O tab"),
    ("add_sibling", "o enter"),
    ("edit", "i"),
    ("delete", "x"),
    ("copy_cell", "y"),
    ("cut_cell", "d"),
    ("paste_cell", "p"),
    ("undo_map", "u"),
    ("redo_map", "ctrl+r"),
    # search, and walking what it found
    ("search", "/"),
    ("next_match", "n"),
    ("previous_match", "N"),
    # the tree and the shape of the map: no vim convention, so the default stands
    ("go_home", "home"),
    ("go_end", "G end"),
    ("top_sibling", "pageup"),
    ("bottom_sibling", "pagedown"),
    ("fold", "z t"),
    ("mark", "w"),
    ("set_marks", "ctrl+w"),
    ("justify_cell", "ctrl+j"),
    ("layout", "ctrl+l"),
    ("colours", "c"),
    ("spacing_more", "="),
    ("spacing_less", "-"),
    ("move_up", "alt+up"),
    ("move_down", "alt+down"),
    ("select_all_cells", "ctrl+a"),
    ("clear_selection", "escape"),
    ("extend_prev", "shift+up"),
    ("extend_next", "shift+down"),
    ("extend_left", "shift+left"),
    ("extend_right", "shift+right"),
    # the stack keeps a chord of its own, because vim has no stack and `p` is paste
    ("toggle_stack", "ctrl+b"),
    # files and the two drawers: no vim convention either
    ("save", "ctrl+s"),
    ("write", "ctrl+o"),
    ("quit", "ctrl+q"),
    ("toggle_properties", ","),
    ("settings", "."),
    ("help", "?"),
)


@dataclass
class Config:
    autosave: bool = False
    #: What ^J asks for by default: the width last used, or this. Named apart from
    #: the `justify` binding, which may also live in this file as a chord.
    justify_width_default: int = 40
    #: Hide the bar along the bottom. Drawers bring it back while they are open.
    hide_footer: bool = False
    #: Blink the caret while it sits still in a cell, the way an editor does.
    blink_cursor: bool = True
    #: How wide a tab is drawn in a cell: spaces up to the next stop, in cells.
    tab_width: int = 4
    #: How many lines PgUp and PgDn move inside a cell, when the cell is taller than
    #: the screen and those keys are the only way through it.
    page_lines: int = 10
    marks_default: tuple[str, ...] = field(default_factory=lambda: tuple(MARKS))
    #: Whether the first-run question about registering .spoider with the desktop has
    #: been answered. Asking once is the point: a "no" is an answer, not a delay.
    desktop_asked: bool = False
    #: Follow the file: when another instance or another program writes it, the screen takes the
    #: change instead of asking whether to overwrite it. Implies autosave, since a buffer that
    #: follows the file and does not write back is the fork this setting exists to avoid.
    hot_reload: bool = False
    #: The spoider version that wrote this file, so a later one can tell whether the
    #: settings in it still mean what they meant. Empty in a file written by hand.
    created_by: str = ""
    # binding id -> chord(s). Only what was actually changed; the defaults live in
    # the app, and the file shows them commented out.
    keys: dict[str, str] = field(default_factory=dict)
    #: Lines that said the same thing twice. The last one stands, as in any rc file,
    #: and each of these is said out loud rather than silently swallowed.
    repeated: tuple[str, ...] = ()
    #: (action, chord) pairs whose chord could never be pressed, so the line lost it.
    #: Kept so the app can say so instead of dropping a key in silence.
    bad: tuple[tuple[str, str], ...] = ()
    #: What is wrong with the file itself when it could not be read at all, phrased to follow its
    #: path. A file full of typos still says what it can; a file that cannot be read says nothing,
    #: and every setting quietly going back to its default is the one failure a reader cannot see
    #: in the file, because the file is the thing that stopped them.
    unreadable: str | None = None


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "spoider"


def default_config_path() -> Path:
    return config_dir() / "spoider.conf"


def _without_comment(line: str) -> str:
    """`#` starts a comment at the start of a line or after whitespace, so a
    value may still contain one (a chord like `f#` would survive)."""
    for index, char in enumerate(line):
        if char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index].strip()
    return line.strip()


_MODIFIERS = frozenset({"ctrl", "alt", "shift", "meta", "super", "hyper"})
_KEYS = frozenset(
    {
        "tab", "enter", "escape", "space", "up", "down", "left", "right",
        "home", "end", "insert", "delete", "backspace", "pageup", "pagedown",
        "pause", "print_screen", "scroll_lock", "menu", "caps_lock", "num_lock",
        *(f"f{number}" for number in range(1, 25)),
    }
)


def is_chord(text: str) -> bool:
    """Whether the right-hand side of a line could ever be pressed.

    A chord is a single character, a key by name, or either behind modifiers. This
    keeps a line that was once a setting — `justify = 12`, from before that setting
    was named `justify_width` — from silently rebinding a key to "12", which no
    keyboard sends, and then writing itself back into the file on every save.
    """
    parts = text.strip().lower().split("+")
    *modifiers, key = parts
    if not all(modifier in _MODIFIERS for modifier in modifiers):
        return False
    return len(key) == 1 or key in _KEYS


def parse(text: str, known: Collection[str] | None = None) -> Config:
    """Read the rc file. `known` is the set of binding ids this build has: a name
    that is neither a setting nor one of them is a leftover, not a chord, and must
    not be read back and written out again."""
    config = Config()
    seen: set[str] = set()
    repeated: list[str] = []
    bad: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = _without_comment(raw)
        if not line or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not name:
            continue
        if name in seen:
            # the last line stands, as it would in a shell rc; say so, because the
            # first line dying quietly is the kind of thing a reader never finds
            repeated.append(name)
        seen.add(name)
        if name == "page_lines":
            try:
                config.page_lines = max(1, min(int(value), 200))
            except ValueError:
                pass
        elif name == "tab_width":
            try:
                config.tab_width = max(1, min(int(value), 16))
            except ValueError:
                pass
        elif name == "justify_width_default":
            try:
                config.justify_width_default = max(10, min(int(value), 400))
            except ValueError:
                pass
        elif name == "autosave":
            config.autosave = value.lower() in TRUE_WORDS
        elif name == "desktop_asked":
            config.desktop_asked = value.lower() in TRUE_WORDS
        elif name == "created_by":
            # provenance rather than a setting: one token, kept exactly as it stands
            config.created_by = value if value and " " not in value else ""
        elif name == "hide_footer":
            config.hide_footer = value.lower() in TRUE_WORDS
        elif name == "blink_cursor":
            config.blink_cursor = value.lower() in TRUE_WORDS
        elif name == "hot_reload":
            config.hot_reload = value.lower() in TRUE_WORDS
        elif name == "marks_default":
            marks = marks_of(value.split())
            if marks:
                config.marks_default = marks
        elif value and (known is None or name in known):
            # a line lists every chord for that action, separated by spaces; one
            # that is not a key at all is dropped rather than read as a chord
            chords = []
            for token in value.split():
                if is_chord(token):
                    chords.append(token)
                else:
                    bad.append((name, token))
            if chords:
                config.keys[name] = " ".join(chords)
    config.repeated = tuple(repeated)
    config.bad = tuple(bad)
    return config


def load_config(path: Path | None = None, known: Collection[str] | None = None) -> Config:
    """The flat rc file, or the defaults when there is none to read.

    A file that exists and cannot be read is not the same as no file: the settings are gone from the
    screen for a reason the reader cannot see by looking at their config, so the reason comes back
    with the defaults.
    """
    path = Path(path) if path is not None else default_config_path()
    text: str
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        config = Config()
        reason = exc.strerror or str(exc)
        config.unreadable = f"the config cannot be read: {reason}"
        return config
    except UnicodeDecodeError:
        config = Config()
        config.unreadable = "the config is not UTF-8 text"
        return config
    return parse(text, known)


def render_config(
    config: Config,
    key_entries: Sequence[tuple[str, str, str]],
    input_entries: Sequence[tuple[str, str, str]] = (),
) -> str:
    """The file as the user reads it: overrides live, everything else commented."""
    from . import __version__

    lines = [
        "# spoider — editor settings",
        "#",
        "# One setting per line. Text after # is a comment, so a line that starts",
        "# with # is doing nothing.",
        "",
        "# the version of spoider that wrote this file; do not edit, a migration reads it",
        "# to tell what these settings meant",
        f"created_by = {config.created_by or __version__}",
        "",
        "# true or false: save after every edit, and when quitting",
        f"autosave = {'true' if config.autosave else 'false'}",
        "# the marks a new map starts with, in order: up to 64 of them, each up to 16",
        "# characters long, separated by spaces; a saved map keeps its own, which set_marks",
        "# (^W by default) sets in the editor",
        "marks_default = " + " ".join(config.marks_default),
        "# the column width ^J wraps to by default; a whole number, 10 to 400",
        f"justify_width_default = {config.justify_width_default}",
        "# how wide a tab is drawn in a cell: the next stop of this many cells; 1 to 16",
        f"tab_width = {config.tab_width}",
        "# how far PgUp and PgDn move inside a cell; a whole number, 1 to 200",
        f"page_lines = {config.page_lines}",
        "# true or false: hide the bar of keys along the bottom",
        f"hide_footer = {'true' if config.hide_footer else 'false'}",
        "# true or false: blink the caret once it has sat still in a cell for a moment",
        f"blink_cursor = {'true' if config.blink_cursor else 'false'}",
        "# true or false: follow the file when another instance or another program writes it,",
        "# merging what both sides changed and writing the result back; this also turns autosave on",
        f"hot_reload = {'true' if config.hot_reload else 'false'}",
        "# true or false: whether the first-run question about .spoider was answered",
        f"desktop_asked = {'true' if config.desktop_asked else 'false'}",
        "",
        "# Command mode: overview navigation and cell manipulation",
        "# An action can have more than one chord: they are separated by a space.",
        "# Uncomment a line to change it.",
    ]
    for ident, default, description in key_entries:
        lines.append("")
        lines.append(f"# {description}")
        if ident in config.keys:
            lines.append(f"{ident} = {config.keys[ident]}")
        else:
            lines.append(f"# {ident} = {default}")
    lines.append("")
    lines.append("# --- vim binds: uncomment these to switch ---")
    lines.extend(f"# {ident} = {chords}" for ident, chords in VIM_BINDS)

    lines.append("")
    lines.append("# Input mode: applies to all places where user edits text")
    lines.append("# The same rule: space-separated chords, and a line left commented keeps its default.")
    for ident, default, description in input_entries:
        lines.append("")
        lines.append(f"# {description}")
        if ident in config.keys:
            lines.append(f"{ident} = {config.keys[ident]}")
        else:
            lines.append(f"# {ident} = {default}")
    lines.append("")
    lines.append("# --- vim binds for typing: uncomment these to switch ---")
    lines.extend(f"# {ident} = {chords}" for ident, chords in VIM_INPUT_BINDS)
    return "\n".join(lines).rstrip() + "\n"


def write_config(
    config: Config,
    path: Path | None = None,
    key_entries: Sequence[tuple[str, str, str]] = (),
    input_entries: Sequence[tuple[str, str, str]] = (),
) -> None:
    path = Path(path) if path is not None else default_config_path()
    write_atomic(path, render_config(config, key_entries, input_entries))


def update_config(path: Path, changes: dict[str, str]) -> None:
    """Set the given keys, leaving every other line in the file exactly as it was.

    A config is the user's text: comments, ordering and commented-out blocks survive an
    editor setting here. Missing keys are appended, not regenerated.
    """
    path = Path(path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        # a file that is there but not readable text is the reader's file, not ours to replace: the
        # app has already said it is unreadable, and one setting is not worth the rest of it
        if path.exists():
            return
        lines = []
    pending = dict(changes)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key in pending:
            lines[index] = f"{key} = {pending.pop(key)}"
    for key, value in pending.items():
        lines.append(f"{key} = {value}")
    write_atomic(path, "\n".join(lines).rstrip() + "\n")
