"""The binding table and the keymap built from it.

Every chord each action answers to lives here, so a config line, the bar and the help
screen all read the same source.
"""

from __future__ import annotations

from textual.binding import Binding

#: The seven keys that mean the same thing either way: on the map they act on the selected
#: cells, in a cell on the text under the caret. One line in the config, one key to learn, and no
#: second spelling to keep in step.
SHARED_BINDINGS: list[Binding] = [
    Binding("ctrl+k", "cut", "cut", id="cut"),
    Binding("alt+6", "copy", "copy", id="copy"),
    Binding("ctrl+u", "paste", "paste", id="paste"),
    Binding("ctrl+a", "select_all", show=False, id="select_all"),
    Binding("ctrl+j", "justify", "justify", id="justify"),
    Binding("ctrl+z,f3", "undo", "undo", id="undo"),
    Binding("ctrl+r,ctrl+shift+z", "redo", "redo", id="redo"),
]

#: The map's own keys, which only a map can answer.
COMMAND_BINDINGS: list[Binding] = [
    # tab/enter are the primary keys here; the ctrl chords stay as aliases.
    # tab needs priority to beat Textual's focus-next binding.
    Binding("tab", "add_child", "child", priority=True, id="add_child"),
    Binding("enter", "add_sibling", "sib", id="add_sibling"),
    # Seven of these have earned a bare key: they are reached for constantly and collide with
    # nothing, since h/j/k/l are the only bare letters spoken for. The stack is `p` because ^I is
    # Tab on a terminal without the kitty protocol. Marks are `m` for vim's own reason, and setting
    # them answers to ^M where the terminal reports it apart from Return, and to M-m everywhere.
    #
    # One binding per action, carrying every chord it answers to: an alias is a
    # second chord on this line, not a second line. Textual splits the list on commas
    # itself, which is also why the punctuation keys are spelled by name here — a
    # bare comma would read as a separator.
    Binding("e,ctrl+e,i", "edit", "edit", id="edit"),
    Binding("p", "toggle_stack", "show stack", id="toggle_stack"),
    Binding("ctrl+d,delete,f8", "delete", "del", id="delete"),
    # the label matches the help screen, which has always called this the file's properties:
    # "debug" read as developer internals, and half of what it shows is where the cursor stands
    Binding("comma,grave_accent", "toggle_properties", "info", show=False,
            id="toggle_properties"),
    Binding("t,ctrl+t", "fold", "fold", id="fold"),
    Binding("m", "mark", "mark", id="mark"),
    Binding("ctrl+m,alt+m", "set_marks", "set marks", id="set_marks"),
    # search sits with the other editing keys: it is what you reach for while
    # reading a map, and the bar has room for one more
    Binding("ctrl+f,/", "search", "search", id="search"),
    Binding("alt+f", "next_match", "next match", show=False, id="next_match"),
    Binding("alt+b", "previous_match", "prev match", show=False, id="previous_match"),
    # rendered as the pinned cluster at the right edge, not among the hints
    Binding("full_stop,f9", "settings", "config", show=False, id="settings"),
    # `?` is what people press to ask for help. There was a ^/ beside it for terminals
    # whose keyboard protocol cannot tell ? from /, but that is most of them and the
    # chord never arrived: a key that is listed and does nothing is worse than no key.
    Binding("question_mark,f1", "help", "help", show=False, id="help"),
    # nano's cursor keys, kept spatial: ^P/^N walk the branch, ^B/^F move away
    # from the root or towards it — whichever way that happens to be drawn.
    # Arrows, and the vim letters further down, are chords of the same bindings.
    Binding("up,ctrl+p,k", "go_up", "prev", show=False, id="go_up"),
    Binding("down,ctrl+n,j", "go_down", "next", show=False, id="go_down"),
    # the six keys that move by the tree rather than by the picture: they never care
    # where a cell happens to be drawn
    Binding("home", "go_home", "main cell", show=False, id="go_home"),
    Binding("end", "go_end", "deepest", show=False, id="go_end"),
    Binding("pageup", "top_sibling", "first sibling", show=False, id="top_sibling"),
    Binding("pagedown", "bottom_sibling", "last sibling", show=False, id="bottom_sibling"),
    # h/j/k/l are chords here rather than bindings of their own; hidden from the bar
    # because the ctrl chords already own those labels, and nothing else on any
    # screen binds a bare h/j/k/l.
    Binding("left,ctrl+b,h", "go_left", "left", show=False, id="go_left"),
    Binding("right,l", "go_right", "right", show=False, id="go_right"),
    # shift walks the same arrows the layout uses for siblings, so the run grows
    # in the direction the cells are drawn
    Binding("shift+up", "extend_prev", "select", show=False, id="extend_prev"),
    Binding("shift+down", "extend_next", "select", show=False, id="extend_next"),
    Binding("shift+left", "extend_left", "select", show=False, id="extend_left"),
    Binding("shift+right", "extend_right", "select", show=False, id="extend_right"),
    Binding("escape", "clear_selection", "clear", show=False, id="clear_selection"),
    Binding("alt+up", "move_up", "reorder up", show=False, id="move_up"),
    Binding("alt+down", "move_down", "reorder down", show=False, id="move_down"),
    # The spacing keys are bare = and -: the key names Textual produces for them
    # are the ones nobody would guess, and binding every spelling a terminal might
    # send made the bar, help and config list six keys for two jobs. If a terminal
    # cannot send these, rebind them in the config.
    Binding("equals_sign", "spacing_more", "looser", id="spacing_more"),
    Binding("minus", "spacing_less", "tighter", id="spacing_less"),

    # file first, history last: on a narrow terminal the bar clips its tail,
    # and ^X matters more than ^Z
    Binding("ctrl+s,f2", "save", "save", id="save"),
    Binding("ctrl+o,f12", "write", "write", id="write"),
    Binding("ctrl+x,f10", "quit", "quit", id="quit"),
    # Last on purpose: the bar drops its tail on a narrow terminal, and a shape
    # toggle matters less than saving or quitting. Help still lists it.
    Binding("ctrl+l", "layout", "layout", id="layout"),
    # how the cells are coloured is a property of the document, so it sits with the
    # shape rather than in the settings
    Binding("c", "colours", "colours", id="colours"),
]

#: What Textual binds: the map's keys and the shared ones, which the map answers through it.
BINDINGS: list[Binding] = [*SHARED_BINDINGS, *COMMAND_BINDINGS]


def _input(ident: str, chords: str, label: str, *, show: bool = False) -> Binding:
    """One key of the text editing mode. Its id is its action: no app method answers it."""
    return Binding(chords, ident, label, show=show, id=ident)


#: **Input mode**: every key that belongs to a piece of text being edited, wherever that text is.
#:
#: These are not Textual bindings: while a cell (or a prompt) holds the text, the buffer answers them
#: itself, and a binding here would need an `action_*` method that could only ever say "not now".
#: They are data so that the config can name them, the bar can print them and one table says what a
#: key means while somebody types `applies to all places where user edits text`.
#:
#: Only the keys that cannot be guessed are shown on the bar: a reader who is typing already knows
#: what Backspace does.
INPUT_BINDINGS: list[Binding] = [
    # leaving the text
    # enter and esc are one act: keep the text and leave. A cell that was made and left empty
    # goes away with either key, because there is nothing in it to keep
    _input("finish_cell", "enter,escape", "done", show=True),
    _input("discard_cell", "ctrl+c", "cancel", show=True),
    _input("insert_line_break", "shift+enter", "new line", show=True),
    _input("insert_tab", "tab", "tab"),
    # deleting
    _input("delete_char_back", "backspace", "erase"),
    _input("delete_char_forward", "delete", "erase forward"),
    _input("delete_word_back", "ctrl+w,alt+backspace", "erase word"),
    _input("delete_word_forward", "alt+d,alt+delete", "erase word forward"),
    _input("toggle_overwrite", "insert", "overwrite", show=True),
    # moving the caret
    _input("caret_left", "left", "move", show=True),
    _input("caret_right", "right", "move"),
    _input("caret_up", "up", "move"),
    _input("caret_down", "down", "move"),
    _input("caret_home", "home", "line start"),
    _input("caret_end", "end,ctrl+e", "line end"),
    _input("caret_page_up", "pageup", "page up"),
    _input("caret_page_down", "pagedown", "page down"),
    _input("caret_document_home", "ctrl+home", "text start"),
    _input("caret_document_end", "ctrl+end", "text end"),
    _input("caret_word_left", "ctrl+left", "word left"),
    _input("caret_word_right", "ctrl+right", "word right"),
    # selecting: the same moves, with the run growing
    _input("select_left", "shift+left", "select"),
    _input("select_right", "shift+right", "select"),
    _input("select_up", "shift+up", "select"),
    _input("select_down", "shift+down", "select"),
    _input("select_home", "shift+home", "select to start"),
    _input("select_end", "shift+end", "select to end"),
    _input("select_page_up", "shift+pageup", "select a page up"),
    _input("select_page_down", "shift+pagedown", "select a page down"),
    _input("select_word_left", "ctrl+shift+left", "select a word left"),
    _input("select_word_right", "ctrl+shift+right", "select a word right"),
    # the clipboard, the history and the fill are not here: they are shared with the map
]

#: The order the config file reads in, and the words that group it: what is reached for most, first.
#:
#: A structure of its own rather than the table's order: the table carries the comments that belong
#: to the code, while this is how the file is read, and neighbouring lines that answer the same
#: question share one comment above them. A test asserts every id is here exactly once, so a new
#: binding cannot be left out of the file.
GROUPS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "shared": (
        (
            "shared by both modes: the same key acts on the cells, or on the text in one",
            ("cut", "copy", "paste", "select_all", "justify", "undo", "redo"),
        ),
    ),
    "command": (
        (
            "making cells and typing into them",
            ("add_sibling", "add_child", "edit"),
        ),
        (
            "moving around the map",
            (
                "go_up",
                "go_down",
                "go_left",
                "go_right",
                "go_home",
                "go_end",
                "top_sibling",
                "bottom_sibling",
            ),
        ),
        (
            "selecting several cells",
            (
                "extend_prev",
                "extend_next",
                "extend_left",
                "extend_right",
                "clear_selection",
            ),
        ),
        ("the cut stack, and deleting", ("toggle_stack", "delete")),
        ("marks and folds", ("mark", "set_marks", "fold")),
        ("searching", ("search", "next_match", "previous_match")),
        (
            "reordering and spacing",
            ("move_up", "move_down", "spacing_more", "spacing_less", "layout"),
        ),
        ("saving and leaving", ("save", "write", "quit")),
        ("the drawers and the look", ("toggle_properties", "settings", "help", "colours")),
    ),
    "input": (
        (
            "leaving the cell: Enter, Esc and ^C",
            ("finish_cell", "discard_cell", "insert_line_break", "insert_tab"),
        ),
        (
            "erasing",
            (
                "delete_char_back",
                "delete_char_forward",
                "delete_word_back",
                "delete_word_forward",
                "toggle_overwrite",
            ),
        ),
        (
            "moving the caret",
            (
                "caret_left",
                "caret_right",
                "caret_up",
                "caret_down",
                "caret_home",
                "caret_end",
                "caret_page_up",
                "caret_page_down",
                "caret_document_home",
                "caret_document_end",
                "caret_word_left",
                "caret_word_right",
            ),
        ),
        (
            "selecting text",
            (
                "select_left",
                "select_right",
                "select_up",
                "select_down",
                "select_home",
                "select_end",
                "select_page_up",
                "select_page_down",
                "select_word_left",
                "select_word_right",
            ),
        ),
    ),
}

#: The tables, by the name a config section and the help screen use. The shared seven stand in
#: both modes, so one line of the file binds the key wherever it is pressed.
TABLES: dict[str, list[Binding]] = {
    "shared": SHARED_BINDINGS,
    "command": BINDINGS,
    "input": [*SHARED_BINDINGS, *INPUT_BINDINGS],
}

#: What a pressed key and a config line have in common, and what Textual needs.
#:
#: A person writes the character they press, so the config says `,`. Textual calls that
#: key "comma" in an event and reads a bare comma in a binding as the separator between
#: two keys, so the name is what the table and the keymap must carry. This is the only
#: place the two vocabularies meet: `PRESSED` for what arrives, `WANTED` for what is set.
#: Given to a binding whose chords were all refused, so Textual releases the keys it
#: was born with. An empty string will not do: Textual reads `keymap.get(id)` for
#: truthiness and quietly leaves the binding on its default. No key event can ever be
#: this string, so the binding exists and is unreachable, which is what unbound means.
UNBOUND = "<unbound>"

PRESSED = {"comma": ",", "full_stop": ".", "question_mark": "?", "equals_sign": "=",
           "minus": "-", "grave_accent": "`", "ctrl+slash": "ctrl+/"}
WANTED = {value: name for name, value in PRESSED.items()}


#: The order a terminal names a chord's modifiers in, read off Textual's own terminal parser:
#: `ctrl+alt+shift+e` arrives as `alt+ctrl+shift+e`. A config line written the other way is a
#: different string and can never match a key event, so chords are put in this order when read.
MODIFIER_ORDER = ("alt", "ctrl", "shift", "super", "hyper", "meta")


def ordered(chord: str) -> str:
    """A chord with its modifiers in the order the terminal will report them."""
    *modifiers, key = chord.split("+")
    if not modifiers:
        return chord
    ranked = sorted(
        modifiers,
        key=lambda word: MODIFIER_ORDER.index(word)
        if word in MODIFIER_ORDER
        else len(MODIFIER_ORDER),
    )
    return "+".join([*ranked, key])


def shown(chord: str) -> str:
    """A chord as a person would write it: `,` rather than `comma`, modifiers in their order."""
    return ordered(PRESSED.get(chord, chord))


#: The words that name a modifier rather than a key.
MODIFIERS = ("ctrl", "shift", "alt", "meta")


def pressable(chord: str) -> bool:
    """True when a chord is a shape a terminal can actually send.

    Modifiers first, then exactly one key: `ctrl+alt+r` is fine, `e+r` is two keys with
    nothing holding them together, and `r+alt` puts the modifier where the key belongs.
    Both of those are stored happily by the parser and can never match a key event, so a
    line that carries one silently loses a key. This is where they are caught.
    """
    parts = chord.split("+")
    if not all(parts) or parts[-1] in MODIFIERS:
        return False
    return all(part in MODIFIERS for part in parts[:-1])


def spellings(chord: str) -> list[str]:
    """The ways a terminal may name one chord.

    Shift with a letter is one event with two spellings: a terminal speaking the kitty protocol
    says `shift+w`, and one that does not says the capital, `W`. Both are the same key, so a
    binding answers to either.
    """
    if chord.startswith("shift+") and len(chord.removeprefix("shift+")) == 1:
        letter = chord.removeprefix("shift+")
        if letter.isalpha():
            return [chord, letter.upper()]
    if len(chord) == 1 and chord.isalpha() and chord.isupper():
        return [chord, f"shift+{chord.lower()}"]
    return [chord]


def action_for(chords: dict[str, list[str]], key: str) -> str | None:
    """Which action a pressed chord belongs to, in whatever spelling the terminal used."""
    wanted = set(spellings(shown(key)))
    for action, listed in chords.items():
        if wanted & {spelling for chord in listed for spelling in spellings(chord)}:
            return action
    return None


def action_chords(
    overrides: dict[str, str] | None = None, *, mode: str = "command"
) -> dict[str, list[str]]:
    """Every chord each action answers to, in the order the bindings list them.

    A config line names one action and lists the chords it answers to, so the line
    is the whole truth for that action: a chord left off it stops working, which is
    what "the file says what the keys are" means. Defaults come from the binding
    table, split where a single binding already carries several keys ("ctrl+p,up").

    `mode` picks the table: command mode for the map, input mode for text being edited. A chord
    may mean one thing in each, which is why clashes are refused within a mode and not across them.
    """
    return resolve(overrides, mode=mode)[0]


def resolve(
    overrides: dict[str, str] | None = None, *, mode: str = "command"
) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """The chords each action answers to, and the ones that had to be refused.

    One chord belongs to one action. A file that gives `z` to both `mark` and `fold`
    is a mistake the format cannot express — the key would run whichever action the
    binding table happens to reach first — so the first claim stands, the later one
    is dropped from that action's list, and the pair is named. Refusing it is the
    point: a key that does one of two things silently is worse than one that does
    nothing and says so.
    """
    chords: dict[str, list[str]] = {}
    action_of: dict[str, str] = {}
    for binding in TABLES[mode]:
        if not binding.id:
            continue
        action_of[binding.id] = binding.action
        keys = [shown(part) for part in binding.key.split(",") if part]
        chords.setdefault(binding.action, []).extend(keys)
    for ident, value in (overrides or {}).items():
        action = action_of.get(ident)
        listed = [shown(part) for part in (value or "").split() if part]
        if action is not None and listed:
            chords[action] = listed

    owner: dict[str, str] = {}
    clashes: list[tuple[str, str]] = []
    # A line competes with another line; a default is a placeholder that gives way.
    # `cut = ,` takes the comma off the info key without a word, because nothing in
    # the file disagreed — the default did, and the file is the deliberate act. Two
    # lines claiming one chord is a real mistake, and that is what gets refused.
    from_file = [
        action
        for action in (action_of.get(ident) for ident in overrides or {})
        if action in chords
    ]
    for action in from_file:
        kept: list[str] = []
        for chord in chords[action]:
            held = owner.get(chord)
            if held is None:
                owner[chord] = action
                kept.append(chord)
            elif held != action:
                clashes.append((chord, f"{chord} is bound to both {held} and {action}"))
        chords[action] = kept
    for action, listed in chords.items():
        if action in from_file:
            continue
        kept = [chord for chord in listed if chord not in owner]
        for chord in kept:
            owner.setdefault(chord, action)
        chords[action] = kept
    return chords, clashes
def chords_by_id(
    overrides: dict[str, str] | None = None, *, mode: str = "command"
) -> dict[str, list[str]]:
    """id -> every chord that action answers to.

    What the config file, the help screen and the panel bar read. Ids are named after the action
    and the situation it acts on (`cut_cell`, `cut_selected_text`), so this is the only lookup that
    may be keyed by id: `action_chords` stays keyed by action because Textual's keymap is.
    """
    chords = action_chords(overrides, mode=mode)
    by_id: dict[str, list[str]] = {}
    for binding in TABLES[mode]:
        if not binding.id:
            continue
        by_id[binding.id] = chords.get(binding.action) or [
            part.strip() for part in binding.key.split(",") if part.strip()
        ]
    return by_id


def input_action(key: str, overrides: dict[str, str] | None = None) -> str | None:
    """Which input action a pressed key belongs to, or None while the key belongs to nobody.

    One call for the buffer: while text is open for editing, every key is asked here and nowhere
    else, so the config's input section is the whole truth for what typing does.
    """
    return action_for(action_chords(overrides, mode="input"), key)


def build_binding_keymap(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """binding id -> "a,b", which is the shape `App.set_keymap` wants.

    Keyed by id, because that is what Textual looks a binding up by (`keymap.get(
    binding.id)`) and what a config line names. An action-keyed map agrees with that
    only where an id happens to equal its action name, so `left` and `right` moved
    the bar and nothing else for as long as it was passed.
    """
    chords = action_chords(overrides)
    keymap: dict[str, str] = {}
    for binding in BINDINGS:
        if not binding.id:
            continue
        listed = chords.get(binding.action)
        if listed is None:
            listed = [binding.key]
        # an action that lost every chord is bound to a string no key can spell, so
        # Textual lets go of the key it was born with instead of keeping it silently
        keymap[binding.id] = (
            ",".join(
                spelling
                for chord in listed
                for spelling in (
                    WANTED.get(part, part) for part in spellings(chord)
                )
            )
            if listed
            else UNBOUND
        )
    return keymap
def default_keymap() -> dict[str, str]:
    """id -> the first chord that action was born with; the whole of it in
    `action_chords`, so the two cannot drift apart."""
    return build_keymap()
def build_keymap(
    overrides: dict[str, str] | None = None, *, mode: str = "command"
) -> dict[str, str]:
    """id -> the first chord its action answers to, which is what the bars show.

    Unknown ids and blank lines are ignored, so a typo in the config cannot take a
    key away from you. The whole list lives in `action_chords`."""
    chords = action_chords(overrides, mode=mode)
    keymap: dict[str, str] = {}
    for binding in TABLES[mode]:
        if not binding.id:
            continue
        listed = chords.get(binding.action, [binding.key])
        # a refused chord leaves its action with nothing to press: "" says unbound,
        # where a missing id would fall back to the default and lie about it
        keymap.setdefault(binding.id, listed[0] if listed else "")
    return keymap
