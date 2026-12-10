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

What the scripts do not reach, and so do not hold this port to anything: the words a prompt shows,
the pages, the drawing itself, the mouse, hot reload, and the text clipboard inside a cell.

## What the scripts still do not reach

The clipboard, `^J`'s prompt, the properties box, the help page and handing the terminal to the
editor are the same behaviours on both sides but the scripts cannot see them: they compare the map,
the cursor, the picks, the stack and the settings, not what a box of words says. They were checked on
a terminal and by reading the reference's code, and they are the next thing to put under a golden if
they ever move.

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

The help page is the one of those that still says something different: the old program prints prose
under headings — what a chord looks like, what the marks mean, then the keys grouped by where they
work — and this build draws a table of the key tables, one row per action with its chord on the left
and its place on the right. The keys are the same keys and the bar under the page is the same bar;
the page itself is written twice. Replacing the table with the old program's words is a piece of work
of its own, and worth doing before the cut-over.

The properties box says the same things as the old program's, in the same order and the same
width, with two gaps: its `edited` row always reads `-`, because a step of this build's undo history
is a whole document rather than a cell and there is no last-changed cell to name yet; and on a
machine whose terminal draws the marks row with a different width than the box measured, that one
row's right wall goes missing.

## The bars

The line above the map and the keys below it are compared with the old program on a terminal at
widths from 20 to 160, and they say the same thing in the same order: the same keys, ranked so that
making cells comes first and the layout keys last, the same rows with the names lined up under one
another, one column of air at each edge, and `info`, `config` and `help` in the corner whatever else
is showing. A count is lit while its own place has the keys: the cells while the map does, the cuts
while the panel does, the matches while the find does. The bar keeps the height the map's own keys
need, so a mode with one row of keys does not make the map jump, and the rows it does not use are
cleared rather than left showing the keys of the mode before.

The picture is centred while it is smaller than the screen, with air on both sides, so a map that
grows a cell does not jump across the screen; a bigger one is clamped to its own bounds, and a cell
being typed into is followed by its caret with a third of the screen of room past the map's right
edge. That is the old program's rule, and it is what puts the same cells in the same columns.

Three differences are real and deliberate:

- the version in the corner. The old program prints its package version with the commit it was built
  from; this build prints its own crate version, so the middle of the bar sits a few columns over.
- the escape a colour is written in: `38;5;6` here, `36` there. Both are the terminal's own palette,
  which is the point, and a terminal that themes colour 6 themes both.
- at exactly forty columns, where not even one pair of keys fits, the single key that stays sits one
  space nearer the divider than the old program's. Every other width is identical.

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

A refusal from the command line reads `spoider: <sentence>` here and `spoider: ERROR: <sentence>`
there; the sentences themselves are the old ones, including `unknown typeface` for a `--font` that
names nothing and the list of names it could have meant.

The face itself is carried inside the binary rather than written to a cache folder first: the old
program unpacks its copy to `$XDG_CACHE_HOME/spoider` so a viewer and a font tool can find it, and
this one has the bytes already and only needs them as base64. The picture is the same either way,
which the drawing test proves — the payload it compares is the shipped file, byte for byte.

## The help page's last row

A page here fills every row of the map's area; the old program leaves the row directly above the
keys blank and scrolls within the rest. Both stop at the same place when the reader asks for the
end, so the only difference is one line of the page visible in a window shorter than about thirty
rows.
