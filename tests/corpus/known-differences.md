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
document exports were already compared byte for byte by `crates/core/tests/exports.rs`.

What this build's command line does not have, and the old one does: `--export svg` (a drawing needs a
typeface and a palette and the machinery that lays one out), the three editing verbs
(`--add-child-to`, `--add-to-cut-stack`, `--edit`), `--demo`, `--install-desktop`, `--palette` and
`--font`, and starting a *new* buffer when no path is given. The picture the old build never printed
is `--render` here, because `--print` means the document in both.

One difference that is spelling: the JSON `--print` writes has its keys in alphabetical order, where
the old program writes them in the order it builds them. A reader of JSON does not see the order; the
values, the shape and the exit codes are compared and agree.
