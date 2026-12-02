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
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .files import write_atomic
from .model import MARKS, marks_of

TRUE_WORDS = frozenset({"1", "true", "yes", "on"})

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
    #: Follow the pointer: a click moves the cursor, Ctrl+click picks a cell, double-click edits,
    #: the wheel moves the picture. False hands the terminal its own drag-to-select back, which is
    #: the one thing a program that turns mouse reporting on takes away.
    mouse_enabled: bool = True
    #: A wheel notch that reads further down on most terminals reads further up on a few, and a
    #: reader whose terminal is one of the few has no other way to say so.
    invert_mouse_scroll: bool = False
    #: A middle press grabs the picture and it follows the hand, one cell per cell, anywhere in the
    #: pane. True makes the press a pull instead — the browser's gesture: the picture moves away
    #: from where the button went down, faster the further the pointer is pulled.
    middle_button_autoscroll: bool = False
    #: What the pull's own speed curve is multiplied by: 1 is the built-in pace, and the file may
    #: ask for anything from 0.1 to 10 — a value outside that is brought to the edge.
    autoscroll_speed_multiplier: float = 1.0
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
        elif name == "mouse_enabled":
            config.mouse_enabled = value.lower() in TRUE_WORDS
        elif name == "invert_mouse_scroll":
            config.invert_mouse_scroll = value.lower() in TRUE_WORDS
        elif name == "middle_button_autoscroll":
            config.middle_button_autoscroll = value.lower() in TRUE_WORDS
        elif name == "autoscroll_speed_multiplier":
            try:
                # two places, because that is how the file writes it back: a value the writer
                # would round is a value the file would not keep
                config.autoscroll_speed_multiplier = round(max(0.1, min(float(value), 10.0)), 2)
            except ValueError:
                pass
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


#: Settings that changed their name, oldest first: a line under an old name is carried to the
#: current one when the file is migrated. `justify` was a *setting* before ^J became a key, so a
#: number there is a width, not a chord, and `justify_width` was the name between the two.
RENAMED_SETTINGS: tuple[tuple[str, str], ...] = (
    ("justify", "justify_width_default"),
    ("justify_width", "justify_width_default"),
)


def carry_renamed_settings(config: Config, path: Path) -> None:
    """0.7.0: an old setting name is carried to the one it became, before the file is rewritten."""
    _carry_old_settings(path, config)


@dataclass(frozen=True)
class Migration:
    """What a rewrite of the settings file changed: the version it carried, and the one it got."""

    was: str
    now: str

    def said(self) -> str:
        """The sentence the command line prints, and the one the editor says after it starts."""
        return f"settings migrated from {self.was or 'an older build'} to {self.now}"


#: The versions at which the *file* changed shape, oldest first: a version, a line on what changed,
#: and the step that carries a file written before it across.
#:
#: Add an entry only when an old file would otherwise come out wrong: a setting or a binding renamed
#: or removed, or a new layout. Adding a key or a setting is not a shape change (an old file reads
#: the default, and the line appears the next time the file is written), so it adds nothing here:
#: a file is rewritten when it must be, not once per release.
def carry_mouse_settings(config: Config, path: Path) -> None:
    """0.7.1: the pointer is followed, the wheel turns the reader's way, and the file says so.

    Both settings are new together, so they arrive together: one step rewrites the file once and
    the template writes both lines. There is nothing to carry, and that is the point — a file
    without them gets this build's defaults when the template is written back, and a file that
    already has one keeps what it says. Setting them here would flip a reader's `false` to `true`
    on the way past.
    """


MIGRATIONS: tuple[tuple[str, str, Callable[[Config, Path], None]], ...] = (
    (
        "0.7.0",
        "the file is ordered and grouped, and the seven shared keys lead it",
        carry_renamed_settings,
    ),
    (
        "0.7.1",
        "the pointer is followed, the wheel turns the reader's way, and the file says so",
        carry_mouse_settings,
    ),
)


def due_steps(created_by: str) -> tuple[tuple[str, str, Callable[[Config, Path], None]], ...]:
    """The steps a file written by `created_by` still needs, oldest first.

    `created_by` is the version, so a file at a version already covered is left exactly as it is, and
    a file from a build newer than every step is left alone too: this build cannot know what it meant.
    """
    was = version_key(created_by)
    return tuple(step for step in MIGRATIONS if was < version_key(step[0]))


def version_key(text: str) -> tuple[int, ...]:
    """`0.6.1+8be4af7` and `0.6.1` compare alike; anything unreadable sorts below every release.

    Only the numbers up to the first thing that is not one: a build's suffix names a commit, not an
    order of releases.
    """
    numbers: list[int] = []
    for part in text.split("+")[0].split("."):
        if not part.isdigit():
            break
        numbers.append(int(part))
    return tuple(numbers)


def config_entries(config: Config, mode: str = "command") -> list[tuple[str, str, str]]:
    """(id, every chord it answers to, the words that group it), in the order the file reads.

    `mode` picks the table. The third element is the sentence shared by neighbouring lines, so the
    file says once what a run of lines is for: forty-three separate sentences is a wall, and most of
    them only repeated the label. The order is `keys.GROUPS`, most used first.
    """
    from .keys import GROUPS, chords_by_id

    chords = chords_by_id(config.keys, mode=mode)
    entries: list[tuple[str, str, str]] = []
    for group, members in GROUPS[mode]:
        for ident in members:
            listed = chords.get(ident) or []
            if not listed:
                continue  # refused by a collision, so it has no chord to offer
            entries.append((ident, " ".join(listed), group))
    return entries


def config_sections(config: Config) -> dict[str, list[tuple[str, str, str]]]:
    """The three sections of the file, in the order it reads them."""
    return {mode: config_entries(config, mode) for mode in ("shared", "command", "input")}


def _carry_old_settings(path: Path, config: Config) -> None:
    """A line under a name a setting used to have is read as the setting it became.

    Only a number is taken: `justify = ctrl+g` is a chord for the key that now carries the name, and
    guessing a width from it would be inventing a setting nobody wrote.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    named = {
        _without_comment(line).partition("=")[0].strip() for line in text.splitlines()
    }
    for old, new in RENAMED_SETTINGS:
        if new in named or old not in named:
            continue
        for line in text.splitlines():
            name, _, value = _without_comment(line).partition("=")
            if name.strip() != old:
                continue
            try:
                number = int(value.strip())
            except ValueError:
                continue
            if new == "justify_width_default":
                config.justify_width_default = max(10, min(number, 400))
            return


def migrate(
    path: Path | None = None, known: Collection[str] | None = None
) -> Migration | None:
    """Bring a settings file through the shape changes it predates, or leave it alone.

    Which changes it needs is `MIGRATIONS`, and `created_by` is the version that answers: a file at a
    version already covered by every step is not opened for writing, and neither is one from a build
    newer than every step. A file with no version at all is as old as it gets, so it goes through
    them all. The steps run oldest first, and the file is written once at the end as the current
    template with the reader's live lines in it. A line nothing recognises is dropped, which is what
    it was doing all along.
    """

    path = Path(path) if path is not None else default_config_path()
    if not path.exists():
        return None
    config = load_config(path, known)
    if config.unreadable is not None:
        return None
    steps = due_steps(config.created_by)
    if not steps:
        return None

    was = config.created_by
    for _version, _note, step in steps:
        step(config, path)
    # the file is in the shape of the newest change this build knows, which between releases is
    # ahead of the build's own number; stamping that number would leave the file due again on the
    # very next start, and rewrite it every time until the release catches up
    now = shape_version()
    config.created_by = now
    write_config(config, path)
    return Migration(was=was, now=now)


def shape_version() -> str:
    """The version of the file this build writes: the newest shape change, or the build's number.

    Between releases the build is behind its own newest entry, and a file stamped with the build's
    number would be due again on the very next start.
    """
    from . import __version__

    if not MIGRATIONS:
        return __version__
    newest = MIGRATIONS[-1][0]
    return __version__ if version_key(__version__) >= version_key(newest) else newest


#: The step a setting sits in from the margin, in the template and in a line the app edits later.
#: A comment puts its # in the first column and keeps this step behind it, so an editor's uncomment
#: leaves a live line where the file keeps live lines.
INDENT = "    "


def render_config(
    config: Config,
    entries: Mapping[str, Sequence[tuple[str, str, str]]],
) -> str:
    """The file as the reader sees it: overrides live, everything else commented.

    Sections run from what is reached for most to what is least, each under a rule so the parts are
    told apart at a glance, and the lines a section holds are indented one step under its comments.
    A key line has no note of its own: the help screen describes every one, and the run it belongs to
    is named once above it.

    Every comment puts its # in the first column, and the text under it keeps its indent. A reader
    who reaches for their editor's uncomment (nano's M-3) then wakes one line up and changes nothing
    else: what comes back is a setting, in the place the file keeps settings.
    """

    def yes(value: bool) -> str:
        return "true" if value else "false"

    def banner(*heading: str) -> list[str]:
        """A heading between two rules, drawn the way the reader drew them.

        A one-line heading gets a rule one dash wider than itself; a heading of several lines is
        ruled to the width of its longest line. That is what his own file does, twice over, so it
        is the shape to keep rather than a rule to tidy.
        """
        width = max(len(line) for line in heading) + (1 if len(heading) == 1 else 0)
        rule = "#" + "-" * width
        return [rule, *heading, rule]

    def setting_lines(section: Sequence[tuple[str, str, str]]) -> list[str]:
        """The lines of one run, indented, live where the reader has a value and commented where not."""
        return [
            f"{INDENT}{ident} = {config.keys[ident]}"
            if ident in config.keys
            else f"#{INDENT}{ident} = {default}"
            for ident, default, _group in section
        ]

    def key_lines(section: Sequence[tuple[str, str, str]]) -> list[str]:
        """A run of keys under the sentence that names it, one blank line between runs."""
        lines: list[str] = []
        shown = ""
        for index, (ident, default, group) in enumerate(section):
            if group != shown:
                lines.append("")
                lines.append(f"# {group}")
                shown = group
            lines.append(setting_lines([(ident, default, group)])[0])
        return lines

    lines = [
        "# spoider — editor settings",
        "",
        "# One setting per line. Text after # is a comment, so a line that starts",
        "# with # is doing nothing.",
        "# Undefined settings will fall back onto their defaults.",
        "",
        "# An action can have more than one chord: they are separated by a space.",
        "# Uncomment a line to change it.",
        "",
        "# the version of spoider that wrote this file; do not edit",
        f"{INDENT}created_by = {config.created_by or shape_version()}",
        "",
        "# true or false: whether the first-run question about .spoider was answered",
        f"{INDENT}desktop_asked = {yes(config.desktop_asked)}",
        "",
        *banner("# Editor behavior"),
        "# true or false: save after every edit, and when quitting",
        f"{INDENT}autosave = {yes(config.autosave)}",
        "",
        "# true or false: keep an eye on the file and synchronize changes that were made in it",
        "# by another instance of spoider or by another program. Two programs can work on a",
        "# file at the same time. Implies autosave.",
        f"{INDENT}hot_reload = {yes(config.hot_reload)}",
        "",
        *banner("# Mouse"),
        "# true or false: click, drag, double-click, scroll, move view.",
        f"{INDENT}mouse_enabled = {yes(config.mouse_enabled)}",
        "# true or false: turn the wheel the other way round. Most terminals scroll down when the",
        "# wheel goes down; a few come out backwards, and this is the switch that puts them right",
        f"{INDENT}invert_mouse_scroll = {yes(config.invert_mouse_scroll)}",
        "# true or false: if 'true', you can hold the middle mouse button down and the picture view",
        "# moves smoothly under it in a direction of the pointer.",
        "# If 'false', middle mouse button grabs the view",
        f"{INDENT}middle_button_autoscroll = {yes(config.middle_button_autoscroll)}",
        "# value between 0.1 and 10; else it will be capped",
        f"{INDENT}autoscroll_speed_multiplier = {config.autoscroll_speed_multiplier:.2f}",
        "",
        *banner("# Appearance"),
        "# true or false: hide the bar of keys along the bottom",
        f"{INDENT}hide_footer = {yes(config.hide_footer)}",
        "# true or false: blink the caret once it has sat still in a cell for a moment",
        f"{INDENT}blink_cursor = {yes(config.blink_cursor)}",
        "",
        *banner("# Global action keys"),
        *(
            [f"# {shared[0][2]}", "", *setting_lines(shared)]
            if (shared := entries.get("shared", ()))
            else []
        ),
        "",
        *banner("# Command mode: overview navigation and cell manipulation"),
        "# Marks:",
        "# characters with which a cell can be marked; these are defaults for a new mind map",
        "# up to 64 of them, each up to 16 characters long, separated by spaces; a saved map",
        "# keeps its own, which set_marks (^W by default) sets in the editor.",
        f"{INDENT}marks_default = {' '.join(config.marks_default)}",
        *key_lines(entries.get("command", ())),
        "",
        *banner(
            "# Input mode: applies to all places where user edits text",
            "# The same rule: space-separated chords, and a line left commented keeps its default.",
        ),
        "# how wide a tab is drawn in a cell: the next stop of this many cells; 1 to 16",
        f"{INDENT}tab_width = {config.tab_width}",
        "# how far PgUp and PgDn move inside a cell; a whole number, 1 to 200",
        f"{INDENT}page_lines = {config.page_lines}",
        "# the column width ^J wraps to by default; a whole number, 10 to 400",
        f"{INDENT}justify_width_default = {config.justify_width_default}",
        *key_lines(entries.get("input", ())),
    ]
    return "\n".join(lines).rstrip() + "\n"


def write_config(
    config: Config,
    path: Path | None = None,
    entries: Mapping[str, Sequence[tuple[str, str, str]]] | None = None,
) -> None:
    path = Path(path) if path is not None else default_config_path()
    write_atomic(path, render_config(config, entries if entries is not None else config_sections(config)))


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
            indent = line[: len(line) - len(line.lstrip())]
            lines[index] = f"{indent}{key} = {pending.pop(key)}"
    for key, value in pending.items():
        lines.append(f"{INDENT}{key} = {value}")
    write_atomic(path, "\n".join(lines).rstrip() + "\n")
