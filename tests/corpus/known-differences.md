# Where this port is deliberately not the old program

The corpus is the contract, and a difference here is a decision rather than a bug. Each entry says
what differs, what it costs, and why the new behaviour was chosen.

## Nothing, in geometry

All twenty-one corpus maps place every box on exactly the column and row the old implementation
places it, at every spacing and in every shape. That includes `joined`, a map whose text holds
`👨‍👩‍👧`: box widths are measured with a cluster-aware count in both programs, so a joined emoji is
two columns in both and the picture is identical.

## One width, where the old code had two

The old program measures a box's width with Rich's `cell_len`, which keeps a joined emoji together,
but measures a caret and a clip with its own `text_width`, which splits at the joiner: the same
family emoji is **2 columns** for the box and **6 columns** for the caret inside it. A caret placed
after such an emoji therefore sits four columns right of where the glyph ends.

This port has one count, used by boxes, carets, clipping and wrapping alike, so the caret agrees
with the box it is drawn in. Cost: nothing in the corpus changes, because no fixture's geometry
depends on the old caret arithmetic. The difference is visible only as a caret in a cell holding a
joined emoji, and it is the old behaviour that looks wrong.

## The shell, compared key by key

`tests/corpus/golden/scenarios.json` is written by `tools/scenario_golden.py`, which replays twenty
scripts of keys through the old program and records the state after every key: the cells and their
words, marks and folds, the cursor, the picks, the stack, the settings, and whether a find is
running. `crates/tui/tests/scenarios.rs` replays the same scripts through the Rust shell and compares
every state. Every one of them agrees.

A script entry that is not a key name is a word, and it is pressed one character at a time, so the
golden holds a state after every keystroke — a cell typed into is compared letter by letter, with the
box growing under it. Four of the scripts are long on purpose: a run cut and pasted under another
branch then undone and redone; a panel entry renamed, marked, folded, moved and given a child; a cut
rearranged inside the panel and deleted from it; three cells typed one after another and taken back
one at a time. Those found that making a cell and typing its name were two steps here and one step in
the old program, which is what `^Z` a reader presses is about.

Two things are compared in the old program's vocabulary rather than ours, and both are spelling:

- An unmarked cell's mark is `null` there and `""` here. An empty mark is no mark; the picture does
  not tell them apart.
- Cells are recorded by their path from the root (`1.2`), because a new cell's id is random in both
  programs and an id is not behaviour.

What the scripts do not reach, and so do not hold this port to anything: the drawing itself, the text
clipboard inside a cell, the pointer, and two instances sharing one map. The first three are the same
behaviour on both sides, read out of the reference and checked on a terminal; sharing has a script of
its own, because a lock is a file that appears, a glyph that blinks and a sentence in the bar rather
than a state a key leaves behind.

## What the scripts still do not reach

The clipboard and handing the terminal to the editor are the same behaviours on both sides but the
scripts cannot see them: they compare the map, the cursor, the picks, the stack and the settings, not
what a box of words says. The three things that say words are held elsewhere: the properties box and
the help page by goldens of their own — `tools/box_golden.py` with `crates/tui/tests/box.rs`, and
`tools/page_golden.py` with `crates/tui/tests/pages.rs` — and every prompt by `tools/prompts.sh`,
which puts each one beside the old program's, answer typed in, because a label's trailing space only
shows when something follows it.

One thing the scripts *do* hold, and it is the shape of the whole port: in the panel the keys are the
panel's, and a key the panel does not answer acts on the document that has the keys. `enter` used to
make a cell on the main panel while the stack was in front, which is exactly the bug the comparison
with the old program exists to catch.

## The command line

`--print` is what a script reads, so it is a golden of its own: `tools/print_golden.py` runs it over
every corpus map and a handful of addresses, and `crates/core/tests/print.rs` compares. The three
document exports were already compared byte for byte by `crates/core/tests/exports.rs`, and the three
scripting edits — `--add-child-to`, `--add-to-cut-stack`, `--edit` — by `tools/verbs_golden.py` and
`crates/tui/tests/verbs.rs`, which run the real binary and compare what it prints, what it exits with
and the file it leaves behind.

A file saved by either program is the same file: same keys in the same order, same `null` for a cell
with no mark, same two-space indent. `tools/saved_golden.py` writes what the old program saves for
every corpus map, and `crates/core/tests/roundtrip.rs` compares the port's bytes against it. The
fixtures under `tests/corpus/maps/` are *inputs*, and some were written before a field existed, so
they do not match a save — which is the point of keeping the two apart.

A buffer with no file — `spoider` with no argument, the root named `Mind map` and `New Buffer` in the
bar — asks where to write on the first `^S`, as the old one does.

The help page is the old program's page, not a table of this build's keys: the legend, the
sections under their headings, the key column that folds a long row's keys onto a line of their own,
and the wrapping that never leaves one word alone on a line. Its words are generated from the old
program's table by `tools/help_rs.py`, so the two cannot drift apart, and the chords it shows are the
reader's own, because both programs read the keymap out of the settings file. `tools/page_golden.py`
writes the page the old program draws at nine widths and `crates/tui/tests/pages.rs` compares ours
with it line for line, narrow windows and folded columns included.

The page fills exactly the rows the old program's page fills, at every window height, and stops on
the same line when the reader asks for the end.

The properties box says the same things as the old program's, in the same order, at the same width,
with its right wall on every row: its padding is measured in cells rather than characters, which is
what a row of marks needs. The `edited` row names the last cell a change happened in, as the old one
does.

## The bars

The line above the map and the keys below it are compared with the old program on a terminal at
widths from 20 to 160, and they say the same thing in the same order: the same keys, ranked so that
making cells comes first and the layout keys last, the same rows with the names lined up under one
another, one column of air at each edge, and `info`, `config` and `help` in the corner whatever else
is showing — except a prompt, which takes every key and so has no corner, as the last section here
says. A count is lit while its own place has the keys: the cells while the map does, the cuts
while the panel does, the matches while the find does. The bar keeps the height the map's own keys
need, so a mode with one row of keys does not make the map jump, and the rows it does not use are
cleared rather than left showing the keys of the mode before.

The picture is centred while it is smaller than the screen, with air on both sides, so a map that
grows a cell does not jump across the screen; a bigger one is clamped to its own bounds, and a cell
being typed into is followed by its caret with a third of the screen of room past the map's right
edge. That is the old program's rule, and it is what puts the same cells in the same columns.

Two differences in what the bar prints are real and deliberate, and a third — the corner's absence
while a prompt is open — has a section of its own below:

- the version in the corner. The old program prints its package version with the commit it was built
  from; this build prints its own crate version, so the middle of the bar sits a few columns over.
- the escape a colour is written in: `38;5;6` here, `36` there. Both are the terminal's own palette,
  which is the point, and a terminal that themes colour 6 themes both.

The picture the old build never printed is `--render` here, because `--print` means the document in
both. `--demo` and `--install-desktop` are here, and the registration looks away from the rest of
the line as the old one does: `--install-desktop --force` installs, and `--force` has no meaning
there — its help names `-o`, which is where it belongs.

`--export svg`, `--palette` and `--font` are here, and the drawing is compared byte for byte:
`crates/core/tests/svg.rs` reads every fixture's `svg.svg` golden. Two things differ on purpose.

A joined emoji is one glyph in one cell, here as in the editor; the old program splits 👨‍👩‍👧 into
its three people and draws them in columns that run into the word after them, so `joined` and
`marks` are the two fixtures the drawing test does not compare. The cell the family stands in is
the one place the two programs have disagreed since the renderer was ported, and this is where it
shows.

A refusal from the command line reads `spoider: ERROR: <sentence>` in both, the word red where
stderr is a terminal and `NO_COLOR` is unset, with the usage above it; the sentences themselves are
the old ones, including `unknown typeface` for a `--font` that names nothing and the list of names it
could have meant. The usage block above a refusal is this build's own and shorter than argparse's.

The face itself is carried inside the binary rather than written to a cache folder first: the old
program unpacks its copy to `$XDG_CACHE_HOME/spoider` so a viewer and a font tool can find it, and
this one has the bytes already and only needs them as base64. The picture is the same either way,
which the drawing test proves — the payload it compares is the shipped file, byte for byte.

## The settings file

The file is written and read by the old program's rules: a setting the reader has not touched stays
commented with its default, one they have touched is live, the keys are grouped under the sentence
that names each run, and `created_by` says which build wrote it. First run is the same three
sentences in the same order — `wrote <path>`, the plan of desktop files, `Install? [y/N]` or
`Reinstall? [y/N]` — and the answer is recorded either way.

Every setting the reference has is honoured but the pointer's: `tab_width` measures and draws a tab
at the stop the file names, `page_lines` is the jump `PgUp` and `PgDn` make inside a cell,
`marks_default` is the palette a new map and a file that records none are given, `blink_cursor`
decides whether the caret sits solid or blinks after six tenths of a second, `autosave` writes the
map after each change, and `hot_reload` follows the file. `mouse_enabled`, `invert_mouse_scroll`,
`middle_button_autoscroll` and `autoscroll_speed_multiplier` are carried because the file has them,
and move nothing: the pointer is not in this build at all.

A file written by an older build is brought to this shape before it is read, and says so twice: on
the command line as `spoider: settings migrated from an older build to 1.0.0: <path>`, and in the
editor as a notice, because the command line's line is gone once the screen takes the terminal. A
line under a name a setting used to have is carried to the setting it became.

Of the complaints the old program makes about a settings file, one has no counterpart here: a chord
Textual answers to itself, which is a fact about that toolkit rather than about the file.

## Two instances on one map

`hot_reload` is the setting that says a map is shared, and with it on this build does what the old
one does: it follows the file every quarter second, merges rather than choosing when both sides wrote
(`core::merge`, cell by cell, ours winning where both moved), and says which cell it has open in a
hidden directory beside the map. The protocol is the reference's: one file per instance named
`host:pid:started` holding the cell id, beaten every fifteen seconds, trusted for forty-five, judged
by the kernel's own record of the process on this host and by the file's time for another. A cell
another instance has open wears the same blinker lock, refuses the first press with the same words,
and is taken by a second press within five seconds.

One thing differs. A reload keeps the panel open and its cell where it can, but it does not walk the
old stack to put the cursor on the cell that now stands where the old one stood: a cell that survived
keeps the cursor, anything else puts it on the last entry.

`tools/sharing.py` drives the same keys at the same moments through both programs — a lock taken and
released, a refused press, a reload followed, a merge, a conflict, the lock's blink — and compares the
map on disk, the lock directory and the words on the bar.

## A long stack, scrolled

The panel shows as much of the stack as its column holds, with a bar down the last column when the
stack is taller: a track for the whole of it, and a thumb as long a share of that track as the list
is of the stack, standing where the list stands between the stack's first row and its last.

Where the two part company is which part of the stack is on the screen. The old program keeps the
page it is showing and moves it by half a window when any part of the chosen cell leaves the column
— a cell whose top border stands behind the stack's own title counts as covered, which it did not
before. This build still centres the selection on every frame, so once the selection is past the
middle of the window the two show different entries; the half-page rule is the one to port.

## Prompts

A prompt's words are the old program's words, character for character: `Search: `, `File name to
write: ` with the name offered and the caret just before the suffix, `Justify to width: `,
`Marks, in the order w cycles: ` with the reader's own key, `Save modified buffer?` and
`<name> has changed on disk: overwrite it?`. Each label carries the trailing space it has there, so
the answer begins where the label ends. The bar under a prompt names the same keys with the same
words, `undo` and `redo` included, taken from the input keymap because that is where a reader
rebinds them. `tools/prompts.sh` puts each prompt side by side with the old program's.

## The corner, while a prompt is open

A prompt takes every key while it is up, so `info`, `config` and `help` cannot do anything there.
This build does not draw them beside a prompt: the three words would be three keys promising
something they cannot do, and the room they take is the room the prompt's own keys need. The old
program keeps them in the corner and drops a hint instead, which at about seventy columns leaves a
bar with a corner and without the key the prompt is asking for.

The bar keeps the height the map's own keys need, corner and all, so nothing moves when a prompt
opens or closes; the corner comes back when the prompt does.
