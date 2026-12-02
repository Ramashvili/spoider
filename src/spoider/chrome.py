"""Footer chrome: key hints on the left, the config and help pinned to the right.

The pinned cluster is drawn from the right edge inwards and is never truncated;
the hints yield their space to it, dropping whole entries from the end so a cap is
never cut in half.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, cast

from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.widget import Widget

if TYPE_CHECKING:
    from .app import SpoiderApp
from .keys import BINDINGS, WANTED

#: nano's shorthand: ctrl is ^, meta (alt) is M-, and shift gets the Sh- that
#: nano never needed, in the same shape. Letters and dashes, not glyphs nobody
#: can name.
BINDING_LEGEND = {"ctrl+": "^", "alt+": "M-", "shift+": "Sh-"}

#: The caret is not a character: it inverts the cell it is on, here and in the
#: inline editor alike, so it never widens what it is sitting in.
CARET_STYLE = "reverse"

#: The one line that says the program cannot go on: red, filled, unmissable. ANSI names
#: only, like every other colour here.
ERROR_STYLE = "black on red"

#: What just happened wears a reversed band in the colour of its meaning: the same reverse
#: the prompts use, so the terminal's own background is what shows through the letters, with
#: the palette's bright tone behind them.
NOTICE_STYLES = {
    "information": "bright_green reverse",
    "warning": "bright_yellow reverse",
    "error": "bright_red reverse",
}

#: Caps are coloured text, never a block: the colour comes from the terminal
#: palette like everything else in the app.
CAP_STYLE = "cyan"

KEY_GLYPHS = {
    "tab": "⇥",
    "enter": "⏎",
    "space": "␣",
    "escape": "esc",
    "ctrl+/": "^/",
}

#: The bar shows its hints in this order, and that is a ranking: a narrow
#: terminal drops the tail of the bar first. Making cells comes first because it
#: is what you do most; leaving is next, so a cramped bar never strands you;
#: nudging the air comes last of all.
BAR_ORDER: tuple[str, ...] = (
    "add_child",
    "add_sibling",
    "quit",
    "save",
    "write",
    "undo",
    "redo",
    "copy",
    "search",
    "edit",
    "mark",
    "set_marks",
    "justify",
    "delete",
    "cut",
    "paste",
    "toggle_stack",
    "fold",
    "select_all",
    "layout",
    "colours",
    "spacing_more",
    "spacing_less",
)

#: Bare keys need their own caps: `=` and `-` do not spell themselves.
BAR_GLYPHS = {
    # a punctuation key is drawn as itself, whichever name the table carries it by
    "equals_sign": "=",
    "minus": "-",
    "grave_accent": "`",
    "comma": ",",
    "question_mark": "?",
    "full_stop": ".",
    "ctrl+slash": "^/",
    # named keys keep the spelling a keyboard uses, not the terminal's
    "home": "Home",
    "end": "End",
    "pageup": "PgUp",
    "pagedown": "PgDn",
    "delete": "Del",
    "insert": "Ins",
    "escape": "esc",
}

#: Always visible, flush right: binding id, the chord it has by default, and its
#: label. Order matters — the last one sits closest to the edge. Rebinding either in
#: the config moves the label with it: a pinned key that no longer exists is worse
#: than no hint at all.
PINNED: tuple[tuple[str, str, str], ...] = (
    ("toggle_properties", ",", "info"),
    ("settings", ".", "config"),
    ("help", "?", "help"),
)

#: How long a notice stays on the line, in seconds — three lengths and no more. `QUICK` is
#: an acknowledgement of a key you just pressed, `NOTE` is the outcome of what you did,
#: `FAILURE` is something that did not work and has to be read. Config complaints are the
#: one thing with no lifetime: they wait until the file is fixed.
QUICK = 2.0
NOTE = 6.0
FAILURE = 10.0

DIVIDER = "│"


ARROWS = {"up": "↑", "down": "↓", "left": "←", "right": "→"}


class Hint(Text):
    """A footer entry that remembers the key it shows.

    The bar is a picture of the keyboard, so a press on a word is a press on the key beside it.
    The key is kept in the Textual spelling the binding uses, and an entry drawn from something
    that is not one key — `esc/^C` — keeps none, because there is no one key to press.
    """

    #: The key this entry stands for, in Textual's spelling; "" when it stands for none.
    key: str = ""


def key_cap(key: str) -> str:
    """One chord as it appears in the bar: ⇥, ⏎, ^D, M-↑, h …

    It takes one chord and never a list: the keymap spells a chord the way it is
    pressed, so a comma in there is the key itself. Splitting it here emptied the cap
    of the info box and left the bar reading "info" with nothing in front of it.
    `chord_of` is what picks the chord out of a binding.
    """
    if key in KEY_GLYPHS:
        return KEY_GLYPHS[key]
    if key in BAR_GLYPHS:
        return BAR_GLYPHS[key]
    # one modifier at a time, the longest name first, so a chord with two or three of them
    # reads `M-^Z` instead of leaving the rest of the chord spelled out in capitals
    for prefix, glyph in sorted(BINDING_LEGEND.items(), key=lambda pair: -len(pair[0])):
        if key.startswith(prefix):
            rest = key[len(prefix) :]
            # a single character behind a modifier is a capital: ^Z, M-x keeps its case
            return glyph + (rest.upper() if len(rest) == 1 else key_cap(rest))
    if len(key) == 1 and key.isalpha():
        return key  # h/j/k/l are letters, not shifted capitals
    return ARROWS.get(key, key.upper())


def unbound(label: str) -> Text:
    """A bar entry for an action with no key: its name alone, dimmed."""
    return Text(f" {label} ", style="dim")


def entry(key: str, label: str, *, literal: bool = False, press: str = "") -> Text:
    """`literal` prints the string as given — for caps like "esc/^C" that are not
    single keys and cannot be derived from a binding.

    `press` is the key such a cap stands for when a pointer lands on it: a cap that names two
    keys says which one a press should send, and one that names a shape rather than a key takes
    no press at all.
    """
    chunk = Hint()
    # the cap is what a person reads; the key is what a press hands over, in the spelling a
    # terminal uses: `?` is `question_mark`, `,` is `comma`. A hand-written cap stands for the
    # key it names, if it names one at all
    pressed = press if literal else key
    chunk.key = WANTED.get(pressed, pressed)
    chunk.append(f" {key if literal else key_cap(key)} ", style=CAP_STYLE)
    chunk.append(f"{label} ")
    return chunk


def chord_of(binding, keymap: dict[str, str] | None = None) -> str:
    """The chord to show for a binding: the keymap's, else the first of its own.

    A keymap value is one chord in the spelling a person presses, so a comma there is
    the key itself and must not be split. A binding's own key is Textual's spelling,
    where a comma separates several keys, so that one is split — a comma key is
    written `comma` there and has no other way to be said.
    """
    ident = binding.id or ""
    if keymap is not None and ident in keymap:
        # "" is an action whose chords were refused: it has no cap because it has no
        # key, and the caller drops the entry rather than printing a default it lost
        return str(keymap[ident])
    return str(binding.key).split(",")[0]


def hint_chunks(
    bindings: Iterable[Binding],
    skip: frozenset[str] = frozenset(),
    keymap: dict[str, str] | None = None,
    *,
    rename: dict[str, str] | None = None,
    first: str | None = None,
) -> list[Text]:
    """`skip` drops whole actions from the bar — autosave hides ^S, for instance.
    `keymap` holds the chords in force after the config has had its say."""

    keymap = keymap or {}
    shown: list[tuple[str, Text]] = []
    for binding in bindings:
        if not binding.show or binding.action in skip:
            continue
        key = chord_of(binding, keymap)
        label = (rename or {}).get(binding.action, binding.description)
        if not key:
            # an action whose chords were refused keeps its place, greyed and without a
            # cap, so the reader sees what went missing instead of it vanishing
            shown.append((binding.id or "", unbound(label)))
            continue
        shown.append((binding.id or "", entry(key, label)))

    def rank(pair: tuple[str, Text]) -> int:
        # anything missing from the ranking goes after it, in binding order
        return BAR_ORDER.index(pair[0]) if pair[0] in BAR_ORDER else len(BAR_ORDER)

    shown.sort(key=rank)
    if first is not None:  # stable: the rest keep their ranking
        shown.sort(key=lambda pair: 0 if pair[0] == first else 1)
    return [chunk for _, chunk in shown]


def pinned_chunks(keymap: dict[str, str] | None = None) -> list[Text]:
    keymap = keymap or {}
    chunks: list[Text] = []
    for ident, default, label in PINNED:
        key = keymap.get(ident, default)
        chunks.append(entry(key, label) if key else unbound(label))
    return chunks


def pinned_bar(keymap: dict[str, str] | None = None) -> Text:
    bar = Text()
    for chunk in pinned_chunks(keymap):
        bar.append_text(chunk)
    return bar


def _split(chunk: Text) -> tuple[Text, Text]:
    """A hint split into its cap and its name: `entry` gives the cap a style of its own, so the
    first span is the cap and the rest is the word after it."""
    if not chunk.spans:
        return chunk, Text("")
    end = chunk.spans[0].end
    return chunk[:end], chunk[end:]


def _aligned(chunk: Text, cap_width: int, label_width: int) -> Text:
    """One hint with its cap widened to the column's and its name padded to the column's."""
    cap, label = _split(chunk)
    out = Hint()
    out.key = getattr(chunk, "key", "")
    out.append_text(cap)
    out.append(" " * max(0, cap_width - cap.cell_len))
    out.append_text(label)
    out.append(" " * max(0, label_width - label.cell_len))
    return out


def _column_widths(top: Sequence[Text], bottom: Sequence[Text]) -> list[tuple[int, int]]:
    """Each column's cap width and name width: the widest of the two hints in it.

    Aligning on the caps rather than on the hints is what lines the names up: a `⇥` and an `M-6`
    are different widths, and the word after them should still start in one column.
    """
    widths: list[tuple[int, int]] = []
    for index in range(max(len(top), len(bottom))):
        caps: list[int] = []
        labels: list[int] = []
        for row in (top, bottom):
            if index < len(row):
                cap, label = _split(row[index])
                caps.append(cap.cell_len)
                labels.append(label.cell_len)
        widths.append((max(caps), max(labels) + 1))
    return widths


def footer_layout(
    width: int, hints: Sequence[Text], pinned: Text | None = None
) -> list[list[tuple[Text, int]]]:
    """The hints as one row, or as two rows of columns when one will not hold them.

    Packed from the left, never spread: the space a row does not need stays at its end. Two rows
    are cut in pairs — the first p hints above the p under them — with the odd hint on the bottom,
    and a column is as wide as its widest cap and its widest name, so the names line up under one
    another. The visible hints are always the first ones.
    """
    pinned = pinned if pinned is not None else pinned_bar()
    cluster_width = pinned.cell_len + len(DIVIDER) + 1 if pinned.cell_len else 0
    avail = max(1, width - cluster_width - 1)
    if sum(chunk.cell_len for chunk in hints) <= avail:
        return [[(chunk, chunk.cell_len) for chunk in hints]]

    count = len(hints)
    balance = count // 2
    pairs = balance
    widths: list[tuple[int, int]] = []
    while pairs > 0:
        top = list(hints[:pairs])
        bottom = list(hints[pairs : 2 * pairs])
        if pairs == balance and count % 2:
            bottom.append(hints[-1])
        widths = _column_widths(top, bottom)
        if sum(sum(column) for column in widths) <= avail:
            break
        pairs -= 1
    if pairs == 0:
        # not even one pair fits: one hint, and that is the whole bar
        kept = [chunk for chunk in hints if chunk.cell_len <= avail][:1]
        return [[(chunk, chunk.cell_len) for chunk in kept]]

    top = list(hints[:pairs])
    bottom = list(hints[pairs : 2 * pairs])
    if pairs == balance and count % 2:
        bottom.append(hints[-1])
    rows: list[list[tuple[Text, int]]] = []
    for row in (top, bottom):
        rows.append(
            [
                (_aligned(chunk, widths[index][0], widths[index][1]), sum(widths[index]))
                for index, chunk in enumerate(row)
            ]
        )
    return rows


def footer_rows(width: int, hints: Sequence[Text]) -> list[list[Text]]:
    """Just the rows, for counting them."""
    return [[chunk for chunk, _column in row] for row in footer_layout(width, hints)]


def footer_spans(
    width: int, hints: Sequence[Text], pinned: Text | None = None
) -> list[tuple[int, int, int, Text]]:
    """Where every entry of the bar sits: the row, its first column, its last, and the entry.

    The bar is drawn by `compose_footer`, which packs the hints and puts the pinned cluster hard
    against the right edge of the last row; this walks the same layout to say what a press at a
    point in the bar has landed on.
    """
    pinned = pinned if pinned is not None else pinned_bar()
    rows = footer_layout(width, hints, pinned)
    spans: list[tuple[int, int, int, Text]] = []
    for row_index, row in enumerate(rows):
        x = 0
        for chunk, column in row:
            spans.append((row_index, x, x + chunk.cell_len - 1, chunk))
            x += column
    if pinned.cell_len:
        x = max(0, width - pinned.cell_len)
        for chunk in pinned_chunks():
            spans.append((len(rows) - 1, x, x + chunk.cell_len - 1, chunk))
            x += chunk.cell_len
    return spans


def compose_footer(width: int, hints: Sequence[Text], pinned: Text | None = None) -> Text:
    """Left hints first, then the pinned cluster hard against the right edge.

    When the hints do not fit one row they take two, both padded to the same length, and the
    cluster keeps the bottom right corner of the second.
    """
    pinned = pinned if pinned is not None else pinned_bar()
    # a bar with nothing pinned spends the whole width on what the mode has to say
    cluster_width = pinned.cell_len + len(DIVIDER) + 1 if pinned.cell_len else 0
    rows = footer_layout(width, hints, pinned)
    line = Text()
    for index, row in enumerate(rows):
        if index:
            line.append("\n")
        used = 0
        for chunk, column in row:
            line.append_text(chunk)
            used += chunk.cell_len
            pad = column - chunk.cell_len
            if pad > 0:
                line.append(" " * pad)
                used += pad
        if index == len(rows) - 1:
            if not cluster_width:
                line.append(" " * max(0, width - used))
                continue
            line.append(" " * max(1, width - cluster_width - used))
            line.append(f"{DIVIDER} ", style="dim")
            line.append_text(pinned)
        else:
            line.append(" " * max(0, width - used))
    return line


#: Ranked, like the map's bar: finishing the cell first, then the keys that do
#: something the arrows cannot. A narrow bar drops the tail.
#: What the bar offers while a cell holds the text, as input actions with one label per row.
#:
#: Actions rather than caps, so a chord the reader has rebound shows the chord they press. The keys
#: a reader can guess are not here: Backspace needs no reminder.
EDIT_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    # enter and esc both keep the text and leave; only ^C leaves without it
    (("finish_cell",), "done"),
    (("insert_line_break",), "new line"),
    (("discard_cell",), "cancel"),
    (("cut",), "cut"),
    (("paste",), "paste"),
    (("justify",), "justify"),
    (("toggle_overwrite",), "overwrite"),
    (("caret_left", "caret_right"), "move"),
)


#: What the bar offers while the search prompt has the keys.
SEARCH_HINTS = (
    ("⏎", "search"),
    ("esc/^C", "cancel"),
    ("↑↓", "earlier searches"),
)


def edit_chunks(chords: dict[str, list[str]] | None = None) -> list[Text]:
    """The bar while typing, with every cap read from the input table.

    All the chords of an action are shown, so a key that can be left two ways reads as both of them.
    A row whose actions all lost their chords is dropped: the bar says what can be pressed, and a
    label with no key in front of it reads as furniture.
    """
    chords = chords or {}
    chunks: list[Text] = []
    for actions, label in EDIT_HINTS:
        listed = [chord for action in actions for chord in chords.get(action) or []]
        if listed:
            # the cap names every way out; a press takes the first, as the bar's own entries do
            chunks.append(entry("/".join(key_cap(chord) for chord in listed), label, literal=True, press=listed[0]))
    return chunks


#: The search bar's caps and the key a press on each of them sends.
SEARCH_PRESS = {"⏎": "enter", "esc/^C": "escape", "↑↓": "up"}


def search_chunks() -> list[Text]:
    return [
        entry(key, label, literal=True, press=SEARCH_PRESS.get(key, ""))
        for key, label in SEARCH_HINTS
    ]


def prompt_chunks(verb: str, undo: str = "", redo: str = "") -> list[Text]:
    """The keys of a one-line prompt: answer it, back out, take a run, undo the typing.

    Undo and redo come from the keymap, which is the one place either chord is written: a chord
    that arrives empty is unbound, and an action with no key gets no cap rather than a guess.
    """
    keys = [
        entry("⏎", verb, literal=True, press="enter"),
        entry("esc/^C", "cancel", literal=True, press="escape"),
    ]
    keys += [entry(chord, name) for chord, name in ((undo, "undo"), (redo, "redo")) if chord]
    keys.append(entry("Sh-←→", "select", literal=True, press="shift+left"))
    return keys


#: The one action autosave takes off the bar, for as long as it can be trusted to write.
SAVE_IS_REDUNDANT = frozenset({"save"})


def save_is_redundant(app) -> bool:
    """Whether ^S can leave the bar: autosave writes for the reader until it cannot.

    The bar has to keep the key while a buffer holds work autosave refused, since the reader is
    told to save it by hand and then has to be able to see where.
    """
    return bool(getattr(app, "autosave", False)) and not getattr(app, "needs_manual_save", False)


def ask_chunks(affirm: str = "save", deny: str = "discard", cancel: str | None = "cancel") -> list[Text]:
    """The keys a yes/no question accepts, worded the way that question asked it.

    `cancel` is None when escaping does what saying no does: one answer keeps one entry, and
    both keys are named on it, rather than the same word promised twice.
    """
    keys = [entry("y", affirm, literal=True, press="y")]
    if cancel is None:
        keys.append(entry("esc/n", deny, literal=True, press="n"))
    else:
        keys.append(entry("n", deny, literal=True, press="n"))
        keys.append(entry("esc", cancel, literal=True, press="escape"))
    return keys


def find_chunks(next_chord: str = "", previous_chord: str = "") -> list[Text]:
    """The keys of an open find: walk the matches, or leave and forget them."""
    keys = [
        entry(chord, name)
        for chord, name in ((next_chord, "next"), (previous_chord, "prev"))
        if chord
    ]
    keys.append(entry("esc", "done", literal=True, press="escape"))
    return keys


def error_chunks() -> list[Text]:
    """The bar while an error is up: one way out, and nothing else to press."""
    return [entry("⏎/esc", "close", literal=True, press="enter")]


def help_chunks(scrollable: bool = False, wide: bool = False) -> list[Text]:
    """The bar while help is open: how to close it, and how to read the rest.

    Any key closes it, so the closing word is always there; the scroll keys are named
    only when the page runs past the screen, and the side keys only when it runs past
    the window.
    """
    chunks = [entry("esc", "close", literal=True, press="escape")]
    # the key a reader cannot guess comes before the one they already know: a page that scrolls
    # sideways says so first, and only then does the bar spend its width on page keys
    if wide:
        chunks.append(entry("←/→", "across", literal=True, press="right"))
    if scrollable:
        chunks.append(entry("pgup/pgdn", "scroll", literal=True, press="pagedown"))
    return chunks


def stack_chunks(bindings: Iterable, keymap: dict[str, str] | None = None) -> list[Text]:
    """The bar while the cut stack has the keys: the map's own bar.

    The panel is the map with one difference, so its bar is the map's with one word
    changed: the key that closes it says "hide stack". It keeps its place next to cut and
    paste, because a key that moves around the bar is a key the reader has to find twice.
    """
    return hint_chunks(bindings, keymap=keymap, rename={"toggle_stack": "hide stack"})


class FooterBar(Widget):
    """The bottom line, which never goes away.

    Whatever has the keys, the bar says what can be done right now: the map's
    keys, the keys of the cell being typed into, the keys of the search prompt.
    A mode that hid it would leave the reader with no way out.
    """

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.mode = "keys"
        #: hints for the drawer modes, which know their own keys
        self.custom: list[Text] = []
        #: whether the pinned cluster of keys belongs beside them: a drawer that answers every
        #: key has nothing to pin, and its own keys need the width more
        self.pinned = True
        #: the rows the bar asked for, kept where placement can read it before layout runs
        self.rows_needed = 1
        #: where each entry sat when the bar was last drawn: a press reads it to know what it hit
        self._spans: list[tuple[int, int, int, Text]] = []

    def render(self) -> Text:
        width = self.size.width
        if width <= 0:
            return Text("")
        spoider = cast("SpoiderApp", self.app)
        if self.mode == "edit":
            hints = edit_chunks(spoider.input_chords)
        elif self.mode == "stack":
            spoider = cast("SpoiderApp", self.app)
            hints = stack_chunks(BINDINGS, spoider.keymap)
        elif self.mode == "search":
            hints = search_chunks()
        elif self.mode == "custom":
            hints = self.custom
        else:
            skip = SAVE_IS_REDUNDANT if save_is_redundant(spoider) else frozenset()
            hints = hint_chunks(BINDINGS, skip, spoider.keymap)
        # the pinned cluster is two keys the user may have rebound: it reads the
        # same keymap the hints do, in every mode
        pins = pinned_bar(spoider.keymap) if self.pinned else Text("")
        self._spans = footer_spans(width, hints, pins)
        return compose_footer(width, hints, pins)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """A press on the bar presses the key it shows.

        The bar is a picture of the keyboard, and a reader who reaches for it with a pointer means
        the key, so the press is handed to the app as that key: the bindings, the prompts and the
        panels all see the same thing they see when the key is typed, and nothing here needs to
        know what any key does.
        """
        if event.button != 1:
            return
        for row, first, last, chunk in self._spans:
            if row == event.y and first <= event.x <= last:
                key = getattr(chunk, "key", "")
                if key:
                    event.stop()
                    self.app.post_message(events.Key(key, None))
                return

    def needed_rows(self) -> int:
        """How many rows the bar takes: the map's own keys decide, in every mode.

        A prompt's keys are shorter than the map's, and a bar that shrank when a drawer opened
        would resize the map under it. So the bar is as tall as the map needs it, and a shorter
        mode simply draws in fewer rows of it.
        """
        width = self.size.width
        if width <= 0:
            return 1
        spoider = cast("SpoiderApp", self.app)
        skip = SAVE_IS_REDUNDANT if save_is_redundant(spoider) else frozenset()
        return len(footer_rows(width, hint_chunks(BINDINGS, skip, spoider.keymap)))

    def fit(self) -> None:
        """Ask for the rows the bar needs; the map gives up what the bar takes.

        A bar that grows pushes the one-row bars above it out of its way, and only the app knows
        where those sit, so it is asked again once the new height is in place: a bar that grew
        into the row the notice was on would be a bar with its top line hidden.
        """
        wanted = self.needed_rows()
        self.rows_needed = wanted
        if self.styles.height != wanted:
            self.styles.height = wanted
            cast("SpoiderApp", self.app).call_after_refresh(
                cast("SpoiderApp", self.app)._place_bars
            )

    def on_resize(self, event: events.Resize) -> None:
        self.fit()
