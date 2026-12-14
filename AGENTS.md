# Notes for whoever edits spoider

The README is for people using it. This is for people — and coding agents — changing it: the layout, the
rules the code is held to, and the traps that have already cost time once.

**This branch is the Python program.** The Rust port is the program from 1.0.0 and lives on `main`; it was
ported from this tree, and every golden under `tests/corpus/` was written by the scripts in `tools/` here.
Bug fixes only, and a release from this branch builds the zipapp as it always did.

Python 3.11, one runtime dependency (Textual), `src/` layout, tests in `tests/`.

`requires-python` says `>=3.11`, and the checks run on both ends of that: 3.11 because it is
the oldest a person might have installed, 3.14 because it is what the runner offers today.
There is no pin, here or in CI, so `uv run` on this machine uses the interpreter it was
installed with, and the matrix is what keeps the two honest. The versions do differ where
it matters: argparse lays an invocation out differently from 3.13 on, and a test that
reads a rendering passes on one and fails on the other. Write assertions against the
property, and run the version you are not on when the assertion touches output.

## Rendering

The map is drawn a line at a time. `MindMapView.render_line(y)` gives Textual one row, and the view
marks only the rows that changed dirty (`refresh(Region(0, row, width, 1))`): Textual keeps the
lines it holds and asks again only for those. A caret move is two rows, a cursor move is the rows of
the two cells, a letter is the rows of the cells that moved.

Four rules that cost time to learn:

- a row is cut from a picture of the window, never drawn on its own. The connectors between two
  cells resolve from the rows above and below them, so a row built with a window one row tall
  breaks every junction and every corner;
- the rows of a frame are drawn *without* the caret, and the caret is applied to one glyph when the
  row is handed over. A caret move then costs a copied row rather than a rebuilt picture;
- **a border cell keeps the style of whichever box claims it first**, so the cells the cursor is on
  are drawn before the others (`build_grid` sorts on that, then on the row and column). At the tight
  spacings their borders run through their neighbours', and a highlighted cell has to carry its
  whole perimeter in its own colour rather than in whichever box happened to be drawn before it;
- **a folded cell's count is a decoration of the box, not a word in its text.** `lines_of` returns
  the text alone, `box_width` reserves the count's columns at the right, and the renderer writes it
  once: right-aligned with one column of breath before the wall, on the row the mark wears, which is
  the middle of the text. It stays while the cell is edited, because editing does not open it.

What the numbers say, 541 cells at 200x50 in a terminal: a caret move 2.3 ms, an arrow on the map
9.7 ms, a letter 19 ms. The letter is barely better than it was because a smooth camera pans one
column per letter, so every row is a different row: what dominates a letter is Textual chopping ten
thousand columns, not our drawing. A window that held still while a cell was typed into, or a map
cut into bands, is what would move that number, and both cost something the reader can see.

## Commands

```bash
uv run spoider                                          # run it
uv run pytest                                           # asyncio_mode=auto, no markers needed
uv run ruff check src tests                             # lint
uvx pyright --pythonpath .venv/bin/python src/spoider    # types
```

A change is not done until all three are clean and there is a test that fails without
it. `ruff check --fix` leaves what it will not fix on its own and still says so in its last
line: read the exit code, not the tail of the output.

No test may name a face that the machine has to provide: the SVG tests draw in the one that
ships (`bundled()`), which is the face an export takes by itself. To see a machine with
different fonts, `FONTCONFIG_FILE` names a fontconfig *file* of one's own, and the `<dir>` in
it a folder of faces: one face reproduces a bare desktop, an empty folder the runner, which
has no monospace at all.

## Versions and tags

The version is the only thing a frozen install knows about where it came from: a wheel carries no
`.git`, no branch and no working tree. So the tier that says *which build this is* is the version's
local label, and the top bar prints it without any other machinery.

- `0.5.3` is the version: what would be published, numbered by the rule above — a minor only when
  something about files or config changes.
- **A local label appears when the copy is not the release the number names**, and not otherwise.
  `0.5.14` from the tag's own clean tree is the release, and the tag already names its commit;
  `0.5.15+2f1c9ab` is commits on top of the last release, and `+2f1c9ab.dirty` says the source holds
  changes no commit has. A release that printed a commit would claim to be something beyond itself.
  `version_string()` in `build.py` settles this once per process, and the top bar and `--version`
  both print the result, so a reader has one string to quote in a bug report.
- The commit and the tag are learned, in this order, from `_commit.py` (which `scripts/build-pyz`
  writes into the archive, tag included), from `direct_url.json` (which uv and pip write for an
  install from a repository; `requested_revision` is the revision asked for, so a tag install is the
  release and a branch install never is), and from git itself when the module runs out of a working
  tree (`describe --exact-match` prints nothing unless HEAD is the tagged commit). A wheel with none
  of the three prints the plain version, which is honest: it cannot name its commit.
- A candidate that wants a label of its own (`+redraw`) keeps it, and the commit joins it with a dot,
  because PEP 440 allows one local label: `0.5.13+redraw.3f2a1bc`.

The branch is never derived and never printed: a branch name is a claim about something that moves,
and two different trees can carry the same one.


A version marks a state whose checks passed here. Bump and tag in the same breath, once the
run here is green, and push the commit and its tag together:

```
change → commit → checks green here → bump + tag → push --follow-tags
```

`scripts/tag <message file>` is the tagging half of that: it commits `issues-and-plans.spoider` if
it changed, refuses while anything else in the tree is uncommitted, and then makes the signed tag
named after the version in `pyproject.toml`. Signing is the maintainer's, so the script ends by
asking for it rather than doing it quietly. The notes file is the one document this commits without
being asked, because a release and the notes about it belong in the same history; everything else
has to be committed deliberately.

The runner confirms after the fact rather than before: a red run is answered in the next commit,
not by holding the tag back.

- **Repairing the check is not a version.** A test that failed on the runner, and a test
  rewritten so it stops failing, are a fix to the check rather than a change anyone can
  notice. Such a commit joins the next version instead of taking one of its own.
- **Repairing the app is a version**, even when a test is what found the fault, because a
  user can see the difference.
- **Patch, unless the saved map format changes, a setting that used to work stops working,
  or a default chord changes meaning for a config that already exists.** Those are the
  breaks that earn a minor, because each is something an existing file notices. A line that
  used to do something and now does nothing counts, even for a reader who never wrote it.
  The test is compatibility, not the word "config": a name a newer spoider adds and an older
  one ignores costs the reader nothing, so `created_by` was a patch and `0.5.0` was one number
  too many. Text takes no version of its own either: a comment in the config, a sentence in
  the docs, a test repaired to match the code. When such a change does need a number, it is a
  patch. While the major number is 0 the distinction promises nothing to anyone, so keep it
  simple and consistent rather than clever.
- **The tag message is the release notes, and the whole of them.** The workflow reads the
  annotation (`git tag -l --format='%(contents:body)'`, which leaves the signature out) and
  puts it in the release body with nothing added: no hash block, no line saying which commit or
  which workflow produced the bytes, no paragraph about what to trust. The page a reader lands
  on says exactly what the tagger wrote there, once. A second telling is a second thing that
  can disagree with the first, and the hash was being read as a promise it never was. That makes the message a published document: a first line naming the version, then
  bullet points under headings (`Bug fixes`, `UI`, `Behavior`, and a heading of its own when
  a batch wants one), written from what a user would notice rather than from commit
  subjects. Never a date: the date is already on the commit below it, and a tag that reads
  `v0.4.9 — 2026-11-09` gives a reader nothing a `git show` would not.
- **`pyproject` names the last released version.** Unreleased work sits in the tree under
  that number, which is why the bump is the release act and not the first act. Two builds
  in one session cannot be told apart by the number; that is accepted.

A tag push runs `.github/workflows/release.yml`, in two jobs. The first holds `contents: read`,
`id-token: write` and `attestations: write`: it checks out the tag without persisting the token, builds
the archive, attests it, and uploads it as an artifact, so the repository's own build script never runs
next to a token that could write. The second holds `contents: write`, downloads the artifact and
creates a **draft** release whose body is the tag's annotation, and nothing else. Nothing
publishes itself. Actions are pinned to commit hashes, not tags.

A draft is the handover point: the archive gains its detached signature before a person publishes,
and a build of the same tag on another machine is compared with it (`cmp`, since the build is
reproducible) rather than with a hash printed on the page. The signature is what a reader is meant to
trust: a checksum proves a download is intact and nothing about who made it, which is why the page
carries neither. `gh attestation verify <file> --repo Ramashvili/spoider` checks the build's
provenance without a key.

That makes a tag placed before the checks agreed the one mistake that costs something, since it now
also builds and attests: `v0.4.7` went out red on the runner, and `0.4.8` was spent repairing it
instead of shipping anything.

**Since 1.0.0 nothing is built from the Python tree**: the release job builds `spoider` and
`spoider-gui` from the Rust workspace, gates the tag against `Cargo.toml`, and attaches the two binaries.
The paragraph below describes what the Python program's release did, and is history.

`scripts/build-pyz` built the archive a release handed out: `dist/spoider-<version>-pyc.pyz`, a
zipapp holding every dependency and the compiled form of every module, so `zipimport` compiles
nothing at startup and nothing is written to disk. It builds a wheel first and installs it with
`--no-deps`, then takes the dependencies from `uv export --frozen` with `--require-hashes`, so a
build made months later carries the versions `uv.lock` names. The `.pyc` files are made by the
interpreter in `PYTHON` (3.14.10 by default), taken from uv's own managed build because that build
carries its own zlib inside it; only that minor version can use them, and every other version falls
back to compiling the sources, four times slower and still correct. The archive is run with
`--version` before the script reports its size and hash, and the script warns when HEAD is not the
tag the version names, and when the tree is dirty, and builds anyway.

`[build-system] requires` pins hatchling by version, because the backend writes its own version into
the wheel's `WHEEL` file, which travels into the archive: an unpinned backend would be a fifth input to
the bytes.

Given one toolchain the bytes repeat, which was not free to arrange: the install's `RECORD` and
`direct_url.json` are dropped (they name the temp path), every file time is 1980-01-01 in `TZ=UTC`
(a zip stores a local time, which is how a runner in UTC and a machine in CET came to differ by an
hour in every entry), file modes are fixed at 0755 and 0644 so a build does not remember the
builder's umask, `compileall` strips the staging path out of `co_filename` and validates `.pyc`
files by hash rather than by a timestamp, and `zipapp` sorts its entries. When two hashes disagree
the question is whether the program or only the packing changed, answered by comparing contents:
`diffoscope a.pyz b.pyz`, or unzip both and `diff -r`.

The self-unpacking archive is gone. It was 2.6 MB against 7.3, and it started in 0.28 s on any
Python, but the tool that made it wrote its entries in directory order, which belongs to the
filesystem and not to the build, so two machines produced the same files in a different sequence and
therefore different bytes. One artifact that can be checked seemed worth more than two where one
could not.

## Layout

| File | Role |
| --- | --- |
| `model.py` | `Node`, `MindMap`: the tree, mutations by id, the cut stack, JSON load/save |
| `layout.py` | places every visible node on a character grid |
| `render.py` | grid → styled cells (boxes, connectors, the two colourings) → `rich.Text` |
| `nav.py` | selection movement rules |
| `addressing.py` | naming a cell: an address of 1-based children (`7.4.9`, `s2.1` for the
  stack) or an id, in either document |
| `commands.py` | `--print`, the map or one subtree as a tree of cells, and the three edits:
  one cell, named either way, changed through the model |
| `claims.py` | who has which cell open: one small file per instance in a directory beside the
  map, liveness by pid and start time on this machine and by the file's own time for another, and
  the sweep that keeps a crashed instance's file from staying |
| `properties.py` | the `,` info overlay: the file's own values, the cursor's address and id |
| `widgets.py` | `MindMapView`: camera, hit-testing, the stack column, clicks |
| `editing.py` | `Buffer`: the text inside a cell or a prompt, its caret, its selection,
  its undo runs, and the justify fill |
| `drawers.py` | bottom drawers: prompt, question, panel, and the notice line |
| `screens.py` | the text the help shows |
| `chrome.py` | the shortcut bar: ranking, chunks, pinned cluster |
| `config.py` | editor preferences in `~/.config/spoider/spoider.conf` |
| `keys.py` | `BINDINGS` and the keymap built from it |
| `desktop.py` | registering `.spoider`: the MIME type, the entry, the default |
| `actions_map.py` | `MapActions`: cells, marks, folding, navigation, spacing, shape, ordering |
| `actions_stack.py` | `StackActions`: cut, paste, the panel, and the stack's own history |
| `actions_edit.py` | `EditActions`: typing in a cell, the clipboard, justify |
| `app.py` | the app object: lifecycle, focus and the document, chrome, files, search |
| `text.py`, `files.py` | cleaning untrusted text; atomic writes |

`SpoiderApp` is three action mixins plus the app itself. The mixins hold no state and no
bindings: they read `self.mm`, `self.selected`, `self.focus` and the helpers the app
keeps, which is why each one opens with a pyright note that the rest of the object comes
from `SpoiderApp`. A new key's action goes in the mixin that owns that area and its
binding goes in `keys.py`; a binding that lives anywhere else is invisible to the bar and
to help.

## Rules the code is held to

- **No palette.** Textual's `ansi` theme, ANSI colour names, reverse video for
  selection, search hits and the drawer bands. No hex, no RGB, no fixed named colour —
  `orange1` does not parse at all and `orange` is a hard-coded RGB.
- **Reverse says "you are here", one place at a time.** The cursor's cell wears it while
  the map has the keys; a prompt or the stack panel takes it over and the cell's frame
  steps aside. The top line is plain, except the cut count, which turns yellow while the
  panel is open.
- **Document vs editor state.** The map file holds the tree, text, `collapsed`,
  `mark`, `marks`, `spacing`, `layout`, `colours` and `cut_stack`. `spoider.conf` holds
  autosave, `marks_default` and chord overrides. Anything that changes how a map looks belongs to the
  document, so a file looks the same wherever it is opened.
- **Chords are spelled nano's way** everywhere — `^` ctrl, `M-` alt, `Sh-` shift — never
  `⌥`/`⇧` glyphs. Ctrl chords first; a bare key only where it collides with nothing
  and the action is used constantly. One chord per job.
- **The bar describes what has the keys, and comes back for it.** It can be hidden from
  the config file (`hide_footer`); it returns whenever something is asking for keys —
  a prompt, a question, help, the stack panel, or a cell being typed into. No modal
  screens: prompts, questions, help and the stack are drawers or columns.
  Panels keep one blank line above the bar. The one thing that floats is the `,`
  info overlay in the top-left corner, drawn over cells: it is read-only and costs no
  space, where a drawer or a column would take the space it exists to describe.
- **The help is a table that never loses a key.** One item per line, its keys in a column
  as wide as the widest row that fits a share of the window; a longer list of keys takes a
  line of its own and the words follow under it. The words wrap beside the keys in blocks no
  wider than 75 cells, and never narrower than 25: when the window cannot afford a column and
  a block both, the column goes and each row keeps two spaces after its own keys, and below
  that the page keeps its width and scrolls sideways, with a reversed chevron in the margin of
  each row that is cut. The bar names the side keys before the page keys, because PgDn is
  guessed and a page that moves sideways is not. Help pins nothing in the bar — every key
  closes it.
- **A notification's colour is its meaning.** Green when something worked, yellow for a
  neutral note (a cut, a paste, an empty stack), red when something did not: a refusal, a
  paste cut short, a file that would not write.
- **A notification's length is one of three.** `QUICK` (2 s) acknowledges a key, `NOTE`
  (6 s) reports what it did, `FAILURE` (10 s) is something that has to be read; the config
  complaints have no length at all and wait for the file to be fixed. The constants live
  in `chrome.py` and a test refuses a bare number at a call site, because a duration
  written where it is used is a duration nobody can retune.
- **Same words everywhere.** Bar labels come from the binding table and chords from
  the keymap, so `^K` says "cut" on the map, in the panel and in help.
- **No compatibility shims.** Young project: no legacy key aliases, no old config
  readers, no migration paths. Ask before adding one.
- **A tab is content.** `clean_text` keeps `\t`; `expand_tabs` turns it into spaces to the
  next stop of `tab_width` from the config, and `lines_of` expands once so the box is
  measured and drawn against the same columns. Nothing may measure a cell with a bare
  `cell_len` on text that can hold a tab.
- **A prompt edits with a cell's buffer.** `PromptBar` holds an `editing.Buffer`, so a word
  jump, a word deletion, an undo and a paste answer to the same code as a cell, and
  `MAX_PROMPT_CHARS` (512) is its limit rather than the cell's 10 000. The keys that would
  need a second line are simply not offered, and a prompt that cannot keep all of a paste
  says so.
- **One word rule.** `_BREAK` in `editing.py` decides where a word ends for both a jump
  (`ctrl+left`) and a deletion (`alt+backspace`). Two rules make the two disagree, which is
  what `_word_start` and `_word_end` did with a whitespace test until they were deleted.
- **Untrusted input.** Clean text at ingest *and* at draw (`spoider.text.clean`), cap
  nesting at `MAX_DEPTH`, regenerate duplicate ids, write through
  `spoider.files.write_atomic`. A map that cannot be read is reported, never half
  loaded.
- **Don't invent scope.** Build what was asked for; propose the rest and wait.
- **The README is written by its maintainer, not by an agent.** Its prose, its structure and its
  examples are his, and a change to it is a change he approves before it is committed, however
  obviously it seems to follow from the code. Editing it to match a commit that was already agreed
  is still editing it: propose the sentence, do not write the paragraph.
- **Nothing is left behind.** A mechanism that is removed or renamed takes its name with
  it in the same change: the function, its import, the test that pinned it, the sentence
  in the docs that promised it, and the glyph table entry that only it used. This project
  changes its mind quickly, so the debris is real — `_fit_tokens` outlived the settings
  screen by weeks, and `FALLBACKS` outlived its own meaning by an afternoon. Sweep for
  the identifier across `src`, `tests` and the docs before committing, and for a module
  function run this, which finds anything referenced only where it is defined:

  ```bash
  uv run python - <<'PY'
  import ast, pathlib, re
  src = pathlib.Path("src/spoider")
  texts = {p: p.read_text() for p in src.glob("*.py")}
  every = "\n".join(texts.values()) + "\n" + "\n".join(
      p.read_text() for p in pathlib.Path("tests").glob("*.py"))
  for path, text in texts.items():
      for node in ast.parse(text).body:
          if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
              if len(re.findall(rf"\b{node.name}\b", every)) <= 1:
                  print(f"{path.name}:{node.lineno} {node.name}")
  PY
  ```

  Two leftovers from a batch are a smell that the batch was not finished, not bad luck.

## The map and the stack panel are one document

The panel is an ordinary `MindMap` built over the same `Node` objects, not a list view
beside the map. Actions therefore ask `SpoiderApp.document` (the panel's view of the
cuts while it is open, else the map) and `SpoiderApp.focus` (the cell the keys are on
in whichever of them has them) instead of reaching for `self.mm` and `self.selected`.
Anything that only knows about `self.mm` works on the map and silently does nothing in
the panel, which is exactly how the panel came to be missing justify, copy and new
cells while editing happened to work. The bars are one bar too: `stack_chunks` is
`hint_chunks` with the toggle renamed and moved to the head. `check_action` must not
block the app's bindings while the panel is open: the panel consumes the keys it
implements in `handle_stack_key`, and whatever is left (save, quit, colours, shape,
spacing, help) means the same thing in both places. Keep the *actions* document-aware
rather than the key routing, because `Tab` and `Return` reach the app bindings without
passing through `MindMapView.on_key` at all.

The column's width is `widgets.stack_column`: as wide as its widest entry needs, capped at 62 in a
hundred of the window, and at 80 columns outright when the window is narrow enough that 62 in a
hundred is fewer columns than an entry needs to be read (`STACK_NARROW`, below 130). Above that
width the percentage is the stricter rule. The map keeps what is left, which in a very narrow window
is nothing: the panel is a look at the stack, and the look is what opening it asked for.

In the Rust tree `Session::parts()` is the document, the tree and the selection the keys are in, and
`Session::settle()` carries the panel's tree back into the cut. A key that acts on a *cell* goes
through those (`live()` when it only reads); a key that changes a *setting* is the map's, never the
live one, because spacing, shape and colours belong to the whole map and a value written into the
panel's copy dies with the panel. Reaching for `self.document` and `self.selection` in a cell action
works on the map behind the panel, and reaching for `live_mut()` in a setting writes nowhere: both
holes existed at once, which is how `=`, `-`, `^L` and `c` came to do nothing in the stack while
`^C` and `^J` acted on cells nobody could see. Decide which of the two a new action is before it
reaches for a field.

## One cursor, one selection

`selected` is the cursor's cell and `picks` is everything else the reader has picked. A keyboard
run and a Ctrl+click fill the same set, and `selected_ids` reads it in the map's order, so `^A`,
shift+arrows, mark, fold, cut and delete behave identically on the map and inside a cut, and the
panel draws the selection through the same `build_grid`. `selected` is always in `picks` when
`picks` is not empty, so the caret is never outside what an action would take; a plain move, a
click or esc empties the set. `anchor` is only where the next shift+arrow grows from, and
shift+arrow *replaces* the picks rather than adding to them: two ways of growing a selection at
once is a shape nobody can predict.

A find and a set picked by hand are sub-states of the pane rather than places of their own: both
can run at once, and `place` names them left to right with the innermost last
(`cut stack · find · multi-selection`). `leave_sub_state` is the one place that peels them, and esc
backs out from the right: the picks go, then the find, and only then does esc do anything to the pane
itself. The count of a multi-selection is not in `place` — it is on the `cursor` line of the info,
which already says how many cells a run holds.

Both belong to whichever document has the keys: opening the panel stashes the map's pair and
closing puts it back. Anything that reaches for `self.mm` instead of `self.document` is a bug in
the panel.

That pair is also a promise: **the cursor is always on a cell the pane in front draws**. Undo, a
reload, a cut, a paste and a delete all move or remove cells, and a cursor left on a cell no pane
holds is invisible while every key after it still acts on something the reader cannot see. So
`_cursor_home` is asked at the end of every path that changes either document, and it never leaves
without the cursor somewhere real: the panel closes itself when its stack is empty, the cursor takes
the first entry when the entry under it went, and the map's root stands in when even the cell it had
is gone. `_drawn` means "the pane in front draws it", not "the map holds it", and the panel has one
way out, `_close_stack`, which is where a parked map cursor that no longer names a cell gets replaced.

`tests/test_cursor.py` holds the guarantee rather than a list of paths: fixed-seed key sequences over
the map and over the panel assert after every keystroke that the cursor is somewhere the pane in front
draws it. A path nobody thought of shows up there.

`_drawer_owner` answers "who holds the keys" by asking which drawer is *displayed*,
never by matching mode names: a new prompt mode keeps the keys on return without anyone
remembering to list it, which is how `justify` came to be left open with the map taking
its keys after the terminal regained focus.

The pointer is followed unless the settings file says `mouse_enabled = false`, and it is a second
way into the same pair: a press moves the cursor, Ctrl+press fills the picks, a second press opens
the cell, a right press marks. The left button carries cells and nothing else — a drag that starts
on empty ground does nothing, because a picture is not something you drag with the hand that
selects. The middle button is the picture's: it grabs, and the picture follows the pointer one cell for one,
anywhere in the pane. `middle_button_autoscroll` turns the press into a pull instead — a marker at
the point it went down on, and the view moving away from it at `0.2 * distance ** 2` cells a second
up to a ceiling. A grab is the default because it is the one that needs no explaining.

`mouse_enabled` is a setting of the terminal rather than of the screen, so Textual takes it once at
startup and has no way to change its mind: `_apply_mouse` writes the reporting sequences itself on
every reload, and keeps the driver's own flag in step so its shutdown undoes the right thing. A
setting that only took effect after a restart looked broken, and this was the one that did.

A drag lights the cell it would land on, and lights it differently from the cells it is carrying:
the carried cells wear the reverse block, the destination wears the terminal's own foreground with no
colour and no reverse (`build_grid(drop=...)`). The wall its children hang from is drawn in full blocks with a
reversed arrow in the middle of it — the side comes from the box's flow, so a branch hangs children
beside a cell, a pyramid below it, a bush above it, and an outline off the trunk. Those cells are
written after `Grid.finalize()`, because finalize turns the box's edges into glyphs and would paint
over them. One means "this is coming with me", the other means
"this is where it goes", and a reader who cannot tell them apart is being shown one highlight twice.

A press belongs to the picture it went down in: the map, or the stack's column beside it. That is
`hold.pane`, and a pointer that has wandered into the other picture has left the thing it pressed
on, so `pointer_in_pane` is asked by every held gesture and a drag that reaches the wall lets go
rather than dropping a cell of one document onto a cell of another. Everything that is down lives
in one `Hold`, and letting go is one assignment; a fourth gesture added beside `press`, `scroll_from`
and `scrubbing` belongs in that object, not in a fourth set of view fields.

`wall()` is the one place that decides where the two pictures meet. Anything that recomputes
`width - stack_column(...)` is a second answer to a question that already has one.

## The map file, the config file

A new map is coloured by family (`DEFAULT_COLOURS` in `model.py`); depth is the other
choice and the key cycles between them, saving the choice in the file.

**Every editor-facing choice is a setting, with the bindings beside it.** Nothing a person
might want to change stays a constant in the code, because a constant is a choice they
cannot reach: the page size inside a cell is `page_lines`, the tab stop is `tab_width`, and the
caret's blink is `blink_cursor` (on by default, measured from the moment it last moved in
`_caret_moved_at`, so a keypress puts it back solid without the timer keeping a phase). What
is not a preference (a safety cap, the shape of the format) stays a constant.
`examples/spoider.conf` is the template verbatim, and `test_docs.py` keeps the two
identical, so a setting added in a release is visible to a reader whose own file predates it.

**A file is migrated only when the file's shape changed**, and `created_by` is the version that says
so. `MIGRATIONS` in `config.py` lists the versions at which the shape moved, each with the step that
carries a file written before it across; `due_steps` answers which of them a file still needs, and
`migrate` runs them oldest first and writes the file once. A file at a version already covered is not
opened for writing, and neither is one from a newer build. A file with no version is as old as it
gets, so it goes through them all.

**Adding a key or a setting adds nothing to `MIGRATIONS`.** An old file reads the default, and the
line appears the next time the file is written - so the table grows only for a rename, a removal, or a
new layout, which is what keeps it from being a rewrite once per release. The 0.7.0 entry is the first:
the ordered, grouped file with the shared seven in front, and the step that carries `justify = 24` to
`justify_width_default = 24` (only a number is taken, because the name is also a shared key now).

**The stamp is the shape's version, not the build's.** Between releases `__version__` is behind the
newest entry, and stamping it would leave the file due again on the very next start; `migrate` stamps
`max(__version__, MIGRATIONS[-1][0])` for that reason. The command line prints
`spoider: settings migrated from X to Y: <path>`, and the app puts the same sentence on the notice
line through `call_after_refresh`: a notification posted while the screen is still being built is
cleared before anyone reads it, and the command line's line scrolls away under the alt screen. A line
nothing recognises is dropped, as it already was; a migration must change the shape of the file, never
what the editor does.

**A config that cannot be read says so, and is never rewritten.** `load_config` keeps the reason in
`Config.unreadable` (not UTF-8, or the errno's own words) and the app puts it first in the red line,
because every setting quietly back at its default is the one failure the reader cannot see in the
file: the file is the thing that stopped them. The reason leads and the path follows, since the
notice is one line that a narrow screen truncates. `update_config` refuses to line-edit a file it
could not read — one setting is not worth the rest of what is in there — so an unreadable config
stays exactly as it was rather than being replaced by the one line that was about to be written.

Anything that decides how a map *looks* goes in the map file: tree, text, marks,
folds, spacing, layout, colouring, the cut stack, and the width the map was last
justified to (`justify`). Anything about how the *editor* behaves goes in the rc file
(`autosave`, `marks`, `justify_width_default`, chord overrides). The rc file is read
through `parse(text, known)`: a name that is not a setting and not a binding id, or a
value that is not a chord (`is_chord`), is a leftover and is dropped, so a stale line
cannot silently rebind a key and cannot be written back.

## Two buffers, one file

Who has which cell open is not in the map and never was content: it is a file per instance in
`.‹map›.locks/` beside the map, so opening a cell writes 100 bytes and not a document, and writing the
map can never take a lock out with it. A consequence worth keeping: the file only moves when the map
moves, so nothing about a visit can make the watch adopt.

A save writes the cursor as well as the cells, so the file can differ in nothing but where the other
reader was. `_adopt_from_disk` compares documents without `cursor` and, when that is the only
difference, copies the cursor across and returns without a reload: no repaint, no notice, and the undo
history stays where it was. Comparing whole documents was taking three steps of history down to one
every time a peer saved.

`hot_reload = true` makes a buffer follow its file: another instance, or vim, or a script writes it,
and the screen takes the change without a question. It implies autosave, because a buffer that takes
the file's changes and keeps its own to itself is the fork the setting exists to avoid.

The look costs a stat: `(mtime_ns, size)` against `_disk_stamp` four times a second
(`HOT_RELOAD_SECONDS`), a read only when that moves, and the blake2b digest decides. A full read happens anyway every `HOT_RELOAD_BACKSTOP` seconds, because
some filesystems stamp a modification time to the second and two writes inside one second that keep
the size are invisible to the cheap half. A stat can never prove sameness, which is why it never
decides.

A clean buffer adopts the file. A buffer with work in it merges (`spoider.merge`), cell by cell over
ids: the file where only it changed a cell, ours where only we did, ours where both did with the
conflict named in the notice. Then the merged document goes back to the file, so the two agree
afterwards; `self.dirty` is set from comparing the merge with the file, never from the merge alone.

    cell in base   ours      theirs     answer
    -------------  --------  ---------  ----------------------------------
    changed        same      changed    theirs
    changed        changed   same       ours
    changed        changed   changed    conflict: ours kept, and said
    absent         added     absent     ours
    absent         absent    added      theirs
    absent         added     added      both, ids are random
    present        gone      changed    conflict: ours, the deletion, stands
    present        changed   gone       conflict: ours, the cell, stands

A reload is one undo step, the buffer as it stood before it and no older one, so `^Z` puts your
version back once. Nothing is adopted while a cell is being typed into or a drawer is open:
`_watch_disk` returns and the next tick tries again, because replacing the document under a caret
takes the text away from it.

With `hot_reload` on, `_ask_stale` never appears: `action_save` and `_autosave` call
`_adopt_from_disk` instead of asking whether to overwrite. Same mechanism, different trigger.

The cost worth knowing: a writer that saves constantly, another instance with autosave or a script in
a loop, turns every tick into a merge, a write and a repaint. A second is invisible to a human
typing; it is a slideshow for a chatty producer.

A cell open for typing is a lock, and a lock is a file: `.‹map›.locks/` holds one, named
`host:pid:started`, with the cell's id inside. Opening a cell writes it, closing the cell removes it
and the directory with the last one. Nothing merges it, because nothing shares a writer: each instance
touches only its own file, so there is no read-modify-write to guard and no way to bury a peer's save.

Liveness is asked where it can be answered exactly. On this host the pid must still be running
(`os.kill(pid, 0)`) *and* its start time, from `/proc/pid/stat` and `/proc/stat`'s `btime`, must agree
with the moment in the name, which is what a reused pid fails. That comparison is one-sided: a name
that puts the start later than the kernel does is a name written loosely, not a dead editor. For
another machine nothing can be asked, so the file's mtime is refreshed every `BEAT` (fifteen seconds)
and a stamp past `LEASE` (three beats) is nobody's; the mtime belongs to whoever holds the filesystem,
so it is one clock for every reader and no instance's own clock can lie about it.

It is advisory, and three things follow. Another instance's lock keeps this one out of the cell with
one line naming the host, and a second press within `LOCK_INSIST` (five seconds) takes it over,
because a lock that cannot be taken is a cell nobody can edit after a crash on another machine. A lock
whose process is gone is ignored and removed as it is read, so the directory never collects ghosts.
And the lock is written only when `hot_reload` is on: that setting is how a reader says the file is
shared, so a buffer that follows nothing is one whose reader has decided the map is theirs to work on,
and they know not to work on it from two places at once. The beat runs on the same terms, or a lock
would expire in forty-five seconds while its owner was still typing.

Reading is not gated the same way. A buffer that writes no lock still reads the directory and stays out
of a cell somebody else has open, because not being in the way is a decision about its own lock, not a
licence to walk into somebody else's cell.

The claim is drawn, not just recorded: the cell wears `LOCK` (🔒) where its mark would stand, in the
link colour, blinking at `LOCK_BLINK` (half a second). The layout reserves the columns whether the
lock is lit or not (`Gaps.taken`, threaded through `mark_cells`, `box_width` and `compute`), because a
box that widened and narrowed twice a second would reflow the map as it blinked. A cell whose mark is
an emoji already has the room; one whose mark is a letter grows a column. The blink is worked out from
the clock in the same tick as the caret, and it runs whether or not this instance is typing, since a
lock is exactly the state of a buffer with nothing open in it.

The panel draws the same claims: `compute_stack` takes `taken` the way `compute` does, `stack_layout`
keys its memo on the set, and `_with_stack` passes it into the panel's own picture, so an entry
somebody else is editing wears the lock where the map's cells do. And a reload leaves the reader where
they were: an adoption does not touch `stack_open`, `_stay_in_the_stack` keeps the cursor on its entry
and moves it to the cell now standing where it stood when that entry went, and the panel closes only
when the stack itself is empty and there is nothing left to show.

## Maps are `.spoider` files

Content stays plain JSON — strict, round-trips exactly, one parser — and the extension is
only the label that says what the JSON is. The app never looks at an extension, so any
path opens. Import and export in other formats are separate jobs from the file.

`src/spoider/data/` holds the MIME type, the desktop entry and the icon set, inside the package so a
wheel carries them; `spoider --install-desktop` copies all three into the XDG directories, runs the
cache rebuilders and sets the default. It writes nothing unless asked, and it resolves the launcher's
`Exec=` to the real binary path because a desktop session does not always have `~/.local/bin` on
PATH.

**The settings file comes first, and is settled before the files.** Both the first-run question and
`--install-desktop` run `settings_file`: a missing config is written and then named in the past
tense, an existing one is left alone unless the reader answers `Replace it? [y/N]` (asked only where
a terminal can answer). Nothing prints "wrote" before the write: a sentence in the past tense that
runs ahead of the file is how the question used to claim a config it never wrote. `--install-desktop`
records `desktop_asked = true` only after a registration that returned 0, so a failed one leaves the
question owed.

**The ask counts what is already there.** `desktop.plan()` lists the files a registration writes,
each marked `exists` (green) or `missing` (red), and a partly gone icon set says `missing 3 of 7`
rather than sending the reader after a file that is not wrong. Any of them present turns the
question into `Reinstall? [y/N]`. The two colours are palette slots 32 and 31 and are dropped when
stdout is not a terminal or `NO_COLOR` is set; the reset is `39`, which puts the foreground back
without stripping what the line was wearing.

- **An icon is a name the theme resolves**, never a path: `Icon=spoider` in the entry and
  `<icon name="spoider"/>` on the MIME type, with `spoider.png` installed at each size in
  `~/.local/share/icons/hicolor/<size>/apps/`. `ICON_SIZES` in `desktop.py` is the list, and the
  files it copies come from `data/icons/`, byte for byte, so the artwork is cut once and shipped
  rather than rendered at install time by a tool the reader may not have.
- **The sizes are the theme's, not the artist's**: 16 and 24 for menus and title bars, 32 for
  toolbars, 48 for launchers, 128 and 256 for the app grid. A desktop can scale, and a 256 scaled
  into a 16 px slot is the blur the separate files exist to avoid.
- **`gtk-update-icon-cache -f -t`** finishes the job, and `-t` is what makes it work on a machine
  whose per-user theme directory has no `index.theme`, which is the state every fresh home is in.
  A machine without the tool is no worse off; the files are where the lookup looks.
- **Two masters, and which sizes come from which.** `data/spoider.png` is the full drawing and gives
  32, 48, 64, 128 and 256; `data/spoider-borderless.png` is the same artwork without its border and
  gives 16 and 24, where a border is a couple of pixels of nothing and the drawing needs the room.
  Regenerating the two smallest is one command per size, from the repository root:
  `~/…/linux-app-icons/scripts/make-icon-set.sh src/spoider/data/spoider-borderless.png /tmp 16 24`,
  then the file renamed to `data/icons/spoider-<size>.png`, because the theme resolves the icon by
  that name and not by the master's.
- **The masters do not ship.** `pyproject.toml` excludes `src/spoider/data/spoider*.png`: they are
  the authoring assets the set is cut from, and a quarter of a megabyte per download that no desktop
  reads is not artwork, it is weight.

## Export

Three writers, all reachable from `--export` on the command line and nowhere else: there is no
key and no drawer, because a smaller surface is easier to keep honest. `svg.py` writes the
picture the renderer already drew, with `palettes.py` owning the four palettes and the
typefaces. `outline.py` writes the same map as a document, in markdown or plain text, from the
saved JSON alone: no palette, no face, nothing embedded, which is why a text export cannot come
out looking wrong on another machine.

The SVG is drawn in the face that ships with spoider (`data/DejaVuSansMono.ttf`) unless the
writer names another one, and that face is in `fonts()` on every machine, beside whatever
fontconfig found. A picture built from the machine's first monospace was a picture that
changed with the machine, and the grid moves with the face's own advance, so the bundled copy
is what makes an export comparable, and what lets an export happen at all on a box with no
fonts. Marks are still the reader's emoji face: no emoji font ships, they are too large and
too unevenly supported, and the export reserves their cells either way.

The face goes into the file as it is, base64, never compressed: woff2 is a third smaller and
was written only when `woff2_compress` was installed, which made the same map two different
files depending on the machine, and the smaller one readable only by a viewer that decodes
woff2. Size is the price of an export that is the same file everywhere.

Markdown gives the root and its children headings and everything below them a nested list,
two spaces a level; the cut stack is a second part of the document, so its heading sits at the
title's level and ends the file. Plain text is the same tree with no headings and no dashes,
one tab a level. A cell is flattened to one line on the way out, because a heading with a
newline in it stops being a heading, and a collapsed branch is still written: the file is the
map, not the screen. A mark is printed before its cell's text, as the cell is drawn, and a
mark with no text is the whole label.

`--export` names the format and `-o` the file. The names live in `formats.EXPORT_FORMATS`,
which the parser reads for its choices, so a writer and the flag that reaches it cannot drift
apart; adding a format is one name in that tuple, one branch in `main`, and a dialect in
`outline.py` if it is a document rather than a picture. `formats.TEXT_FORMATS` is what makes
`--palette` and `--font` an error there instead of a lie.

`compose` normalises the origin, because a layout may place a left branch at negative
coordinates and a file has no camera to follow it. Every glyph carries its own `x`, one element
per cell, so a face whose advance is not 0.6 em still lands on the grid: the column decides
where a letter goes, never a viewer's idea of how wide a run is. The face is embedded, because a named one
is a suggestion a viewer may decline. Cell metrics come from the face: `metrics()` reads the advance from `hmtx` and the line from
`hhea`, so the grid the boxes are built on and the glyphs inside them agree. 0.6 by 1.4 stands
in only when the tables cannot be read. `svg` is the only place the numbers are used, which is
why one test checks the canvas against them and nothing else needs to.

Only `glyf` faces are allowed (`is_truetype`): a CFF face delivered through `@font-face`
renders nothing at all in a browser, which was Spleen, and a bitmap face cannot be scaled. The
check reads the font's table directory rather than searching the bytes for `CFF `, which appear
in files that have no such table.

Still unguarded: a TrueType face with no letters (an icon font) draws nothing either. The
character check the other branch had needs `fc-query --format %{charset}` here, and it is not
built yet.

**A refusal names what was typed, never the rule it breaks.** `--font flag not allowed for
markdown` says which flag and which format; "markdown writes the map as a document: no
`--palette` and no `--font`" states a rule for a flag the reader may not have typed, and leaves
them looking for the part of it they broke. The same holds for a flag given no value: it answers
with the names that may be given, not with "expected one argument".

A refusal opens with the kind of mistake it is, in a few words and a semicolon, before the
sentence that explains it: `wrong value; …`, `incompatible arguments; …`, `unusable destination;
…`, `not a map; …`. Errors with the same reason share the same words, so a reader who has met one
knows what the next one is about before reading it. The categories are a help, not a taxonomy: a
message that fits none states its own reason, and a new one that fits an existing reason joins
that reason's words rather than inventing a near neighbour.

Every refusal is printed by one function, so they all read `spoider: ERROR: ` and the word is
red on a terminal that can show it, plain when stderr is a pipe or `NO_COLOR` is set. argparse
raises through the same function: its own `prog: error:` line would be a second shape for the
same kind of sentence.

## Export safety

`write_svg` and `outline.export_document` both refuse to replace an existing file without
`overwrite`, refuse a target that is the map itself, refuse a folder that is not there, and go
through `files.write_atomic`.
`write_atomic` creates parent folders, so the folder check has to happen first: an export
writes one file and builds no road to it.

Text is cleaned at ingest and escaped at write, so a map cannot inject XML. The embedded font
is the one in the package, or the one `--font` named from what fontconfig offers, and it must
carry a `glyf` table: a fontconfig entry pointing at something that is not a font cannot be
copied into a picture.
## Types

`pyright src/spoider` is clean and is part of the gate. `pyright tests` is **not**: about
ninety errors, almost all of them the checker asking "what if it is None?" about an
accessor a test already knows is not (`MindMap.find`, `Layout.get`, `_buffer`) or about
`.plain` on Textual's `RichCast`. They cost nothing at runtime and the whole file set
would have to be swept at once to clear them, so the choice is to keep the gate on
`src/` and say so here rather than leave it looking forgotten. One thing did get fixed
from that list: `BINDINGS` is `list[Binding]`, not Textual's union with the tuple form,
so `binding.id` and `binding.action` are strings everywhere in our code.

## The dependency window

`pyproject.toml` says `textual>=2,<8.2.5`, and that is a measurement rather than a preference: run
against this code, textual 1.0.0 fails 329 tests, every major from 2 to 8 passes all 742 on both
Python 3.11 and 3.14, and 8.2.5 is the release that replaced the `textual-ansi` theme `SpoiderApp`
starts with, so anything from there on fails on the app's first line with `InvalidThemeError`.

A new end means running the suite at that end first:

    uv venv /tmp/vt --python 3.14
    uv pip install --python /tmp/vt/bin/python --no-deps -e . pytest pytest-asyncio pytest-xdist
    uv pip install --python /tmp/vt/bin/python textual==8.2.4
    PYTHONPATH=src /tmp/vt/bin/python -m pytest -q

The lock carries 8.2.4, so that is the version the next archive ships. The pictures were judged on
6.12.0 and the two draw the same screen cell for cell, which is what makes it safe to build on one and
have been looking at the other. A tool install resolves the range rather than the lock, so a reader
gets 8.2.4 as well: what is built here and what somebody installs are the same version.

## Tests

`uv run pytest` runs twelve at a time (pytest-xdist): one test drives one app through
its message loop, so the suite waits far more than it computes — serially it spends 56 s
of wall clock on 10 s of CPU — and workers past the core count fill that waiting instead
of fighting over it. Twelve is twice the cores of the machine this is developed on, and
the curve is flat between 12 and 24. `-n 0` runs serially, under a debugger.

If two tests ever look like they are treading on each other, run `-n 0` before believing
it is a real failure: nothing is shared — every test gets its own `tmp_path` and, from
the autouse fixture, its own `XDG_CONFIG_HOME`.

Each test gets its own `XDG_CONFIG_HOME` from the autouse fixture in `conftest.py`, so
the suite neither reads nor writes the real `~/.config/spoider/spoider.conf`.

## Two modes: command and input

The keys come in three tables: `SHARED_BINDINGS` (the seven that mean the same thing either
way: cut, copy, paste, select_all, justify, undo, redo), `COMMAND_BINDINGS` (command mode:
overview navigation and cell manipulation) and `INPUT_BINDINGS` (input mode: everything that
belongs to a piece of text being edited, wherever that text is). `BINDINGS` is Textual's table,
the shared seven then the command ones; `keys.TABLES` names the three by mode;
`action_chords(mode=...)`, `build_keymap(mode=...)` and `input_action` pick one.

**A shared action is one line, one id, one key.** The seven act on the selected cells on the
map and on the text under the caret in a cell, and the file says so once, at the top, under
`# shared by both modes: the same key acts on the cells, or on the text in one`. They are in
both modes' tables, so a clash is refused against each mode's own chords as well. Their ids
are the action's name with no situation suffix: there is no second spelling to keep in step.

**Input actions are data, not Textual bindings.** While a cell or a prompt holds the text,
the buffer answers every key itself, so an input action needs no `action_*` method on the
app: its id *is* its action, and `handle_edit_key` asks `input_action` once per keystroke
instead of walking a chain of comparisons. `TEXT_MOVES` and `TEXT_STEPS` say which buffer
method an action calls; the rest are the few that are a step of their own.

**Enter and esc are one action.** `finish_cell` answers to both: the text is kept and the cell is
left. A cell that was made and left empty goes away with either key, because there is nothing in it
to keep, and a cell that was already there with nothing in it stays: it was made by something other
than this visit. The two used to be separate ids differing only in that rule, which read in the file
as two names for one act.

**The same chord is never five lines.** Before the split, `ctrl+k` was one binding and the
buffer looked it up itself; the split made it two ids with a situation each. It is one again:
`cut` is shared, and `handle_edit_key` answers it through `_run_input_action`, which cuts the
text when a cell holds the keys.

**One file, three blocks.** The template writes the shared lines first, under their own heading,
then the command lines under `# Command mode: overview navigation and cell manipulation`, then
the input lines under `# Input mode: applies to all places where user edits text`. His wording,
verbatim: the sections are how a reader tells which table a line lands in.

**The file reads from what is used most to what is used least**, and a run of lines that answer the
same question shares one comment above it. `keys.GROUPS` is that order for the keys (a structure of
its own, because the table carries the comments that belong to the code). A key line has no note of
its own: the help screen describes every one, and forty-three sentences in the file is a wall. A test
asserts every id appears in `GROUPS` exactly once, so a new binding cannot be left out of the file.
**The file holds defaults only.** No commented preset, no alternative keymap offered inside it: a
reader who wants vim writes the lines.

**The sections are his, drawn with rules.** Bookkeeping (`created_by`, `desktop_asked`) leads with no
banner, then `# Editor behavior` (autosave, and hot_reload on the branch), `# Appearance`
(hide_footer, blink_cursor), `# Global action keys` (the shared seven), `# Command mode: ...` (the
`# Marks:` block, then the map's groups) and `# Input mode: ...` (tab_width, page_lines,
justify_width_default, then the typing groups). A banner is `#` plus dashes: one dash wider than a
one-line heading, exactly the width of the longest line when the heading is several lines, because
that is how the reader drew the file he wanted. Everything the file holds is indented one step under
the comment it belongs to, commented keys included, so the prose keeps the margin and the settings
line up in a column. `test_every_settings_line_is_indented_under_its_comment` holds that, and a test
asserts a banner's two rules are the same width.

**A prompt is text.** The drawers read `input_action` too, so undo and redo in a prompt are the
shared `undo`/`redo`, and the bar names the chord that actually works there.

**The bar while typing is built from the table**, not from literal caps: `EDIT_HINTS` names
the actions, `edit_chunks` reads their chords from the input keymap, so a rebound chord shows
as the chord the reader presses.

## Chords: one line per action

The rc file names an action and lists *every* chord that action answers to, space
separated (`go_left = left ctrl+b h`). `action_chords` is the one table: the file is
rendered from it, `_action_for` matches a pressed key against it, the bars show the
first chord of the list, and `build_binding_keymap` joins them into the comma form
Textual's own `App.set_keymap` expects.

**One binding per action, carrying every chord.** An alias is a second chord on that
binding's key string (`Binding("e,ctrl+e", "edit", id="edit")`), never a binding of its
own: Textual splits the list on commas itself, so `"up,ctrl+p,k"` is legal even though a
bare comma would be read as the separator. The separate ids that used to carry the
aliases (`edit_alt`, `left_vim`, `delete_key`, …) are gone, and a config that still
names one has that line dropped as unknown.

**Every binding is named after its action, and after what it acts on when two modes
could both claim it.** `go_left` moves the cursor left, `go_up` walks to the previous
sibling, `go_end` goes to the deepest cell. The pair that used to disagree (`left` was
`go_left`, `prev` was `prev`) made the file read `left = left`; a test now asserts the id
is the action, alone or followed by its situation (`caret_left`, `finish_cell`), so neither can
drift; the seven shared ones carry the plain action name, because they have no situation.

**`action_chords` is keyed by action; `chords_by_id` is keyed by id.** Textual's keymap,
the config line and the help all name an id, so anything the reader sees goes through
`chords_by_id`; `action_chords` exists for `action_for`, which answers with the action to
run. Mixing the two is a KeyError, and the ids diverged from the action names the moment
the two modes split.

**The keymap is keyed by binding id**, because that is what `App.set_keymap` and
`BindingsMap.apply_keymap` look a binding up by (`keymap.get(binding.id)`) and what the
file names. An action-keyed map agrees with that only where an id happens to equal its
action name, so passing one left `left`, `right` and every alias line changing the bar
and nothing else — the bug that made a rebind look applied and do nothing.

**Two actions on one chord is refused, not resolved.** `keys.resolve` gives every chord
one owner. A *line* competes only with another line: between two lines the earlier one
wins — "the second line is refused" — and the loser keeps its other chords. A *default*
is a placeholder and gives way to any line without a word, which is what makes `cut = ,`
take the comma off the info key quietly; complaining there would make the ordinary case
noisy. The losing action keeps its other chords and loses that one, and
`SpoiderApp._report_clashes` says which two actions were fighting, in red, on every
reading of the file. Textual's own `handle_bindings_clash` is no use here: its body does
nothing and its set holds only the binding that was already there, one side of the story.

**A name given two lines** keeps the last, as any rc file does; `parse` records the
name in `Config.repeated` and the same report names it, because the first line dying
quietly is the kind of thing a reader never finds.

**The report does not fade.** That notice has `timeout=float("inf")`: a config that
fights itself is the reader's to fix, and a warning that expires is a warning nobody acts
on. Each reading of the file clears the line (`NoticeBar.close`) and says again only what
is still wrong, so a fixed mistake takes its warning with it.

**Notices are one line, not windows.** `NoticeBar` is a one-row band above the bar of
keys, where nano puts its messages, and it is placed by an offset on its own layer: it
takes no row from the map, so nothing moves when a notice comes or goes.

Two kinds of sentence share that row. A *temporary* notice has a time (`QUICK`, `NOTE`,
`FAILURE`) and goes when it is up. A *standing* one has none: `timeout=float("inf")`, and the
only thing that asks for it is a config that fights itself, because that is the reader's to
fix. A temporary notice steps in front of a standing one and the line goes back when its time
is up, so a warning is never lost to a later remark. The three words are `show` to say
something, `close` to lend the line to a question (which restores it when it closes), and
`forget` to drop what is standing when the file it complained about has been read again.

A prompt is placed the same way and takes the line while it is open. Textual's own toasts are
not used at all.

**Six actions carry a function key as a second chord** — help F1, save F2, undo F3,
settings F9, quit F10, write F12 — declared on the binding itself (`"ctrl+s,f2"`). They
are ordinary chords: the template lists them, the bar shows the first only, and a line
that names the action replaces the whole list, so `help = t` takes `F1` with it. There is
no net that survives a rebind; the point of the function keys is only that these six are
reachable without a chord at all.

**An unbound action keeps its place in the bar**, dimmed and without a cap (`unbound()`),
rather than vanishing: a key that was taken away is worth seeing.

**A chord Textual binds for itself** (`ctrl+q` for its quit, `tab` for focus) cannot be
handed to an action of ours: the widget or the app answers first. `_foreign_chords`
compares against Textual's own tables, minus the chords spoider already owns, and the
report names those too — a line that will not do what it says.

A search looks in both documents: `_search_order` puts the map first and then the stack, and
walking to a hit on the stack opens the panel to show it, which is what "switch between them"
means here. `matches` is a list of ids in that order, so `alt+f`/`alt+b` cross the boundary
in both directions.

A chord is written as the character a person presses: the file says `,` and `.` and `?`,
not `comma` and `full_stop`. Textual's own names stay in `keys.py`, and `PRESSED`/`WANTED`
there is the single place the two vocabularies meet — a comma cannot even be a Textual
binding, because its keymap reads a comma as the separator between two keys. A test takes
every line the template prints, in both sections alike, and asserts it parses
back unchanged; that is what keeps the file from offering a spelling the parser drops.

A chord left off the line stops working — the line is the truth, not a patch over the
defaults. The template therefore prints every action with its default chords and nothing
else; there is no commented preset in the file, because a preset is a second keymap to keep
in step with the tables and a half-kept one drops the chords it forgets. A test offers every
printed line back to the parser and asserts it reads the same chords, so a spelling the
parser would drop cannot reach the file. A token that is not a key is dropped from the line
rather than read as a chord, which is what keeps a leftover setting from rebinding a key.

## Traps

- `App.clipboard` already exists (Textual's OSC 52 bridge) — shadowing it raises at
  construction. The clipboard the editor uses is its own, under another name.
- `^M` arrives as `Return` wherever the kitty keyboard protocol is missing, which is most
  terminals, and `^I` as `Tab`. `Tab` is bound to `add_child` and `Enter` to `add_sibling`, and
  `ctrl+shift+z` is `^Z` there, so none of the three may carry an action: marks are `w` and
  `^W`, the stack panel is bare `p`, and redo is `^R` alone.
- Installing cannot do anything: `uv tool install` and a wheel run no code at install
  time, so the offer to register `.spoider` with the desktop happens on the first launch
  instead, once, recorded in the config as `desktop_asked`.
- `run_test` suppresses notifications unless you pass `notifications=True`.
- `Text.split("\n")` drops blank lines — pass `allow_blank=True` when splicing
  rendered text back together.
- A binding that is not in `BINDINGS` is invisible to the bar and to help.
- The stack panel is an ordinary `MindMap` built over the *same* `Node` objects, but
  its top-level list is a copy: mutations have to be written back to `cut_stack`.
- `MindMap.find()` rebuilds its index on a miss. That is what keeps paste and delete
  simple, and it means a stale id costs an index rebuild rather than raising.
- While a drawer or the stack panel has the keys, clicks and scrolls on the map are
  ignored, and `_restore_focus()` puts the keys back when the terminal regains focus.
- The map draws no cursor while the stack panel is open: one cursor on screen means
  one place the keys are.
- The caret is a style, not a character: `Node.preview` holds the plain buffer,
  `Node.caret` an index into it and `Node.overwrite` whether it replaces or inserts.
  The renderer inverts that one cell, underlining it in overwrite mode. Never insert a
  cursor glyph into the text: it splits the word it is sitting in.
- `Shift+Return` and `^J` are only separable from `Return` under the kitty keyboard
  protocol. In a plain terminal both arrive as Enter.
- A Rich `Text("x", style)` puts the style on the **base** of the text, which Textual's
  compositor does not paint: the notice band lost its colour to exactly that. A segment
  goes in as a span (`line.append(chunk, style)`) and is drawn.
- Textual's input thread busy-loops when stdin reaches end of file: the read returns
  empty, the inner loop `break`s, and `select` reports the dead descriptor ready again for
  ever, so a process whose terminal has gone burns a whole core. Probe apps left on a
  closed pseudo-terminal are how this is met in practice, and they are killed by PID. We
  do not work around it: a real terminal closing sends SIGHUP, and the case that survives
  is a pipe or a harness.
- `files.write_atomic` resolves a link before writing, refuses a target that is not a
  regular file or that its owner cannot write, and raises `WriteRefused`, an `OSError`
  carrying the sentence to print. A failed `MindMap.save` is therefore not always an
  errno, and the callers that catch `OSError` report it unchanged.
- Overwriting an existing map is a question, and it lives in `_write_submitted`
  (`_would_bury`), not in `_write`, which only refuses. "No path" means "not our own
  file", so a buffer that has never been saved asks too.

## What drawing costs

Measured, process CPU per keystroke at 120x40, and worth knowing before touching the
renderer again:

| cells | paint a kept picture | rebuild it | typed character | arrow key |
| --- | --- | --- | --- | --- |
| 55 | 1.3 ms | 5.4 ms | 12.4 ms | 15.0 ms |
| 105 | 1.3 ms | 6.4 ms | 13.7 ms | 16.0 ms |
| 211 | 1.3 ms | 8.8 ms | 16.0 ms | 16.5 ms |

The picture, therefore, is about six of the fourteen milliseconds a keystroke costs at a
typical size. The rest is Textual's compositor chopping and writing the screen, and no change
of ours reaches it, which is why picture work is worth doing only where it removes a whole
category of work rather than a constant.

Three rules keep it that way, and each came from a measured fault:

- **The picture is only worth the window.** `build_grid(..., window=)` drops every write
  outside it and skips boxes it cannot reach, so a screen costs the screen. Drawing the whole
  document cost 50 ms a change on a 541-cell map, against 3.4 ms for a window. A window is the
  camera's view rounded out to blocks of 32 by 16 (`cache_window`), so a caret moving a column
  does not rebuild a page.
- **The caret is a style, not a cell.** `Grid.caret` records where it hangs, `render_text`
  applies it. Moving the caret repaints (`view.refresh()`), and rebuilding the map for it was
  most of what holding a key in a cell cost.
- **An unchanged box moves nothing.** `_sync_preview` measures the edited box and asks for a
  new picture (`refresh_picture()`, the arrangement kept) when it is still the size the layout
  gave it, or a new arrangement (`refresh_map()`) when it has grown. A character typed inside
  a line that is not the longest went from 22 to 11 ms on a 541-cell map.

The selection is still part of the picture, which is the one false dependency left: it adds
reverse video to a box's frame, so every cursor move rebuilds a page even when the camera stays
inside its block. Moving it to the assembly the way the caret went would be a cleanup worth
about 3 ms on a move, and it needs the frame/inside rule, the `lead` underline and the
search-hit cancellation carried across, so it is a change to weigh rather than a tidy-up.

Do not reach for the tail of the table. A map over 500 cells is rare, the layout is honest work
there (9 ms of the 20 a character costs, because its siblings really do move), and an
incremental layout or a per-cell patch buys a few milliseconds where nobody types fast enough
to feel them.

## What a keystroke costs

Measured on this machine, a 120x40 terminal, process CPU per keystroke:

| map | picture repainted | picture rebuilt | typed character | arrow key |
| --- | --- | --- | --- | --- |
| 55 cells | 1.3 ms | 4.2 ms | 11.8 ms | 13.9 ms |
| 105 cells | 1.3 ms | 5.1 ms | 12.9 ms | 15.4 ms |
| 541 cells | 1.5 ms | 3.4 ms | 20.4 ms | 14.5 ms |

Those per-keystroke columns come from `run_test`, which awaits a message round trip per key
against a headless write and lands a third above a real window; they compare one change with
another. The picture columns are timed directly and are what they say.

### Measuring what a key costs

Take the pid from the pane, never from `pgrep -f`: a pattern that names the launcher also matches
the shell that started it, and timing that shell reports an idle process and makes the app look
free. A caret move measured that way read 0.3 ms; the real figure is 7.8 ms.

    tmux new-session -d -s m -x 200 -y 50 "XDG_CONFIG_HOME=/tmp/x spoider map.spoider"
    PID=$(tmux list-panes -t m -F '#{pane_pid}')          # the app, not its shell
    a=$(awk '{print $14+$15}' /proc/$PID/stat)
    # send the key sixty times, fifty milliseconds apart, with tmux send-keys
    b=$(awk '{print $14+$15}' /proc/$PID/stat)            # (b - a) ticks of 10 ms

Sixty caret moves inside a cell cost 47 ticks at 200x50 on a two-cell map and on a five-hundred
-cell map alike, so the cost of a key is the frame and not the document. At twenty presses a
second that is a sixth of one core, and a caret move that changed two cells should not rebuild
the window to show them.

The picture is the part we can make smaller:

- a picture is built only for the cells the camera can reach (`build_grid(..., window=...)`),
  so its cost is the screen rather than the document: 50 ms becomes 3.4 on 541 cells;
- the window is the screen rounded out to 32 by 4 cells, because typing creeps the caret
  sideways a column at a time and navigation moves it twenty rows at once. The camera itself
  stays where it is while the caret has a column and a row to spare, and may run a third of the
  window past the map, so the caret is never left standing against the frame; Tall blocks cost
  1.1 ms a rebuild (6.25 against 5.15 at 120x40) and are never hit;
- the caret is a style applied while the window is assembled (`Grid.caret`), not a cell in the
  picture, so moving it repaints instead of rebuilding;
- a box whose text changed without changing size keeps its arrangement: `refresh_picture`
  against `refresh_map`, decided in `_sync_preview` by measuring the box;
- a key that moves nothing repaints nothing: `_sync_preview` compares what the screen shows of
  the cell, and `select` returns when the cursor is already there. Marking only the two cells a
  caret leaves and reaches was tried and measured slower, because a repaint rebuilds the
  widget's whole content either way.

The stack panel is a document of its own, and it used to be the worst place in the app: holding
an arrow with a hundred and sixty entries in the stack cost 49.5 ms a key, a core per press at the
rate a held key repeats. Three things were wrong, and all three were the map's rules not being
applied to the panel:

- **The arrangement was not kept.** `stack_layout()` was `compute_stack` over every entry, and one
  arrow key asked for it four times — the walk that picks the next cell, the framing of the map
  beside the column, `_touch`, and the rows themselves. It is memoised on `App.revision`, which
  `_mark_dirty` bumps, so a key that changes nothing arranges nothing. A key that does change the
  document is a reflow anyone would pay for.
- **The picture was not cut to the column.** `_with_stack` built the whole stack and then copied
  out the seventy-odd columns on screen. It now passes `cache_window` of the column, in the
  panel's own coordinates: 26 ms becomes 1.6 on the same entries.
- **The map paid for every box and every link.** `build_grid` tested the window per box *after*
  sorting, and walked every edge in the document to have the window drop most of them. Boxes are
  filtered before the sort now, and `_link_visible` drops an edge whose reach (`LINK_REACH_X/Y`,
  because an elbow stands up to three columns outside the boxes it joins) misses the window.

Measured afterwards at 200x50, an arrow key with the panel open:

    panel, 160 entries    49.5 -> 12.0 ms      (5 entries: 3.0 -> 2.8)
    map, 2401 cells       16.2 -> 12.3 ms
    map, 641 cells        11.3 -> 10.3 ms

At 80x24 the same big map is 9.0 ms and the same panel 7.3, so what is left is the screen being
repainted, not the document being read: a five-cell map costs 3.8 ms a key at either size, which is
the floor for a key that changes what is on the screen at all.

Two tests hold the cutting to its promise: a picture built through a window has to say exactly what
the whole picture says inside it, for every shape and spacing and for the panel. They caught two
real bugs while this was built. A run clipped to a single cell walked nothing at all (a `╮` that
should have been `┤` at the edge of the window), and a run clipped in the middle lost the direction
it was still going in. Both are the same fix: a clipped run walks one step past each cut, and the
picture drops the cell that lies outside.

Two things were measured and deliberately not built. A layout that translates instead of
recomputing (`compute()` is 9.2 ms on 500 cells, 1.7 on 100) and a patch that redraws one box
inside the shared character grid (about 2 ms, and it has to re-merge the connectors that meet
the box's walls). Both pay off only on the very large maps, which are the rare ones, and both
live where the last two drawing bugs lived.

## Working on a map from a script

`--cursor`, `--print`, `--add-child-to`, `--add-to-cut-stack` and `--edit` all name a cell the same
two ways: an address (`0`, `7.4.9`, `s2.1`) or an id. `--print` writes what a cell says and wears,
not how it is being viewed: a fold is left out and its children are printed either way. A cell's
text is printed as prose, because the words are what a script wants: `text.unwrapped` joins a
single line break, which is where the cell ran out of width, into a space, and keeps two or more
as one paragraph break. The file keeps every break it had; only the print reads it that way. The whole map
always carries a `stack` key, empty when nothing is parked, so a script can tell a document print from
a cell print by its presence; naming the root (`--print 0`) is naming the whole map, and prints the
same document a bare `--print` does. `--print` hands back ids for the reason the
edits take them: an address moves when a sibling is inserted or deleted, so a script that read
addresses and wrote them back would edit the wrong cell after its own first write. `addressing.find` decides, address first,
because ids are twelve hex characters, so anything that parses and resolves is an address and an
address that names nothing falls through to the id lookup. A cell on the cut stack is found by
walking the stack: `MindMap.find` indexes the tree only, so an id sitting on the stack is invisible
to it.

The three edits load through `MindMap`, change it, and `save` it, which is what keeps `spacing`,
`layout`, `colours`, `marks`, `justify` and `cursor` intact. That is the
reason these verbs exist instead of a file format for writers: a program that rewrites the JSON by
hand silently resets everything it does not know about. A name that spells no cell exits 2 with a
sentence rather than opening at the root, and so does an id that is already taken, because a quiet
repair would tell a caller a lie it cannot see.

`--edit` refuses a cell an editor has open, and says so; `--add-child-to` does not, because a new
child changes the parent's list of children, which merges without a conflict, while a change to the
cell's own text is reverted by the other instance's next save. The lock is read from the directory
beside the map and nowhere else, so a script and an editor answer the same question from the same
file, and `claims.py` is the one authority on what "dead" means.

`--justify` is a reflow of the cell's text, not a setting of the document: `editing.reflow` fills it
to the width the way `^J` does, adding and removing line breaks, and the map's own `justify` field is
left exactly as it was. The width is the editor's range, 10 to 400, and a number outside it is
refused rather than clamped, since nobody typed it at a prompt. A verb also refuses to write when the
file changed between its read and its save: `files.digest` of the bytes it read is compared just
before the save, and two scripts on one map therefore take turns instead of burying each other.

## Navigating the map from a script

Driving spoider from a key sequence is how the tour video and its checks are built, and
the arrows are the part that surprises everyone. In the **branch** shape, which is where
a tree is easiest to build:

- `←` climbs to the parent, but on the root it goes **into the last child**. So never
  press `←` "until it stops": count the levels you came down and press exactly that many.
- `→` goes into the first child. On a leaf it stays put.
- `↑` and `↓` walk siblings, and climb out of the branch at either end.
- Building: `Tab` makes a child and starts typing, `Return` makes a sibling and starts
  typing, and one `Return` commits. Two Enters in a row therefore name a cell and then
  open another one.
- `^A` selects every sibling of the cell under the cursor and leaves the cursor on the
  last of the run; `esc` drops the run. A shift-arrow grows the run one cell at a time.
- `^D` deletes whatever is selected as a single undo step, and a run leaves the cursor on
  the parent it hung from. That parent is the most reliable anchor in the whole keymap.
- `^K` cuts the selection to the stack and leaves the cursor on the cell that closes the
  gap, or on the one before it when the run ended the branch, or on the parent when the
  cell was an only child.
- `^U` pastes under the selected cell and **keeps the selection there**, so a `Tab` right
  after a paste adds a child to the cell that received it.
- `p` opens the stack panel, which takes every key the map takes; closing it puts the
  map cursor back where it was before it opened.
- The arrows keep the hierarchy's answer when it names a parent, a child or a sibling.
  Otherwise the canvas decides: the closest cell in the direction pressed, measured
  between nearest edges (a wide neighbour is near, however long), preferring our own
  level, then a cell whose parent sits beside our parent. That is what crossing a gap
  means, and `nav.towards` is the only place it is decided.
- `^L` cycles the shape spider, branch right, branch left, column, pyramid, bush, spider. Build in
  branch right (stored as `branch`), show the
  others, and step back to branch to keep building.
- **`column` is the shape `tree(1)` prints**: a cell's children stand below it, one indent right,
  depth first. Its columns come from depth alone, which is what lets one trunk serve every child of
  a cell: all the cells of a level stand in the same column, so a trunk one column in from a
  parent's left edge cannot run over a cousin. Two consequences have to stay true. The indent is a
  fixed step rather than something measured from the parent's width, or a deep map walks off the
  right of the screen. From `-2` up the step grows once more, because the cells no longer share a
  border row and the trunk needs to clear the walls. And the rows follow the shape's own ladder: `-5`
  lets the texts touch, `-4` and `-3` keep one blank row, `-2` shares a border row like every other
  shape, and above that the blank rows grow with the spacing.
- **The outline's arrows are positional, not structural.** `↓` and `↑` walk the cells in the order
  they are drawn (`nav.by_row`, sorted on each box's corner, which in an outline is reading order),
  `→` goes into the first child and `←` back out to the parent. That is the one shape where an arrow
  does not consult the hierarchy, and the reason is that a cell's child and its next sibling sit the
  same way up the page. It also means the walk reads the *drawn* layout: anything that changes the
  map has to refresh the view before the arrows are asked, or they walk the picture from before the
  change.
- While a cell is being typed into, `Home` puts the caret at column 0, so `Home` then
  `BackSpace` clears nothing; send forward-delete (`\x1b[3~`) instead.

Two habits follow from this. Anchor every block on a known count of `←` from the place
the previous block left the cursor, and verify the map instead of the picture: the map is
ground truth for whether the keys did what the scene meant.

## The tour video

Screenshots and recordings are the last step, never part of a change: the human runs the
program first, says the change is good, and approves the picture before it is committed. A
still taken mid-work shows a state nobody asked for.

The tour is delivered as an uploaded attachment, so no video is committed: the mp4s are
ignored and live on disk only. `media/tour/record.py` records it from a real terminal
window, not repainted by hand: it runs the program in a kitty window on an empty desktop,
pins the tmux window to 150x50, captures that pane's pixel box and burns in the chords it
sent. `media/tour/check_scene.py` plays the same keys through a pty at reduced speed and
prints the map they build, which is how a mis-anchored scene is caught in twenty seconds.

The recording is lossless and the published file is the only encode. `wf-recorder -c
libx264rgb -p crf=0 -r 30 -D` writes the master (about 3.7 MB for 137 s of a 1197x802
pane), the chords are drawn and the mp4 encoded from it at crf 20. Every take's master goes to
`~/Videos/spoider/` with its timestamp in the name: the user watches candidates there, and
a later encode starts from them without re-filming. `-D` is required: with damage tracking a still
screen produces no frames at all. `media/tour/fidelity.py` measures how far a file is from
the screen, which is how the flag and the settings were settled: the master differs by 0 on
every pixel, while the gpu-screen-recorder path changed all of them, worst case 219 levels.

Run the check before recording, and read the map it prints: a fold on a leaf, a cell that
landed a level too high or a missing cell are all invisible in a thumbnail and obvious in
the tree.

## Two histories, coarse and fine

The document's history is coarse: one step per edit, the whole document packed with `zlib`, two
hundred of them. A cell's history is fine: one step per burst of typing, held in a `Buffer`, and it
outlives the visit that made it. When a visit ends the buffer is filed under the cell's id
(`_file_buffer`), and opening the cell again adopts that same buffer (`begin_edit`), so `^Z` walks
the steps of every earlier visit, up to the same two hundred, which count visits together. A visit
begins with `break_run`, or its first keystroke would coalesce into the burst that ended the last
one.

The two describe the same words, so they move together. Every step carries a `CellSteps` record
(`history.py`) for each cell it touched: the cell's undo and redo stacks as they stood before the
edit and after it, captured whole rather than as a difference, which costs a list copy and needs no
bookkeeping while the reader types. `action_undo` reads the record backwards and `action_redo`
forwards, and the cell's text is set from the restored document, so a history can never describe a
text the cell is not showing. Abandoning a visit (`^C`) puts the stacks back and takes the record
off the step, since nothing of that visit happened. A cell deleted and brought back by an undo finds
its history still filed under the id: ids are random and never reused.

## Cutting a release

1. Bump `version` in `pyproject.toml`, `uv lock` (which moves the same number in `uv.lock`), commit
   it. The workflow refuses a tag whose version and `pyproject.toml` disagree, and it does that
   before it builds anything, so a mismatch costs a red run and nothing else.
2. Tag it signed and push it: `git tag -s vX.Y.Z -m "spoider X.Y.Z"`, then `git push
   --follow-tags`. No assistant pushes, and a tag that was pushed is not moved onto later work.

   The annotation is the release page, and git splits an annotation at its **first blank line**:
   what comes before it is the subject, and `%(contents:body)` is everything after. The release job
   reads the body, so a notes file starts with the version line, then a blank line, then the notes:

   ```
   0.6.1

   Bug fixes
   - a cell's marks come from the config when the map records none
   ```

   Without that blank line the entire message counts as the subject, the body is empty, and the
   release page publishes blank. `release.yml` now refuses an annotation whose body is empty, the
   same way it refuses one whose signature leaked into the notes, so the mistake costs a red run
   rather than a published page with no words on it.
3. The tag push runs `release.yml`: it builds the archive from the tag, attests it and puts it in a
   **draft** release whose notes are the tag's annotation and nothing else. Nothing publishes itself.
4. The draft is the handover. A build of the same tag elsewhere has to produce the same hash (that
   is what the reproducibility work is for), and the archive is then signed, the detached signature
   uploaded as `spoider-X.Y.Z-pyc.pyz.asc`. Publishing is `gh release edit vX.Y.Z --draft=false`,
   done by the maintainer.
5. A reader verifies with `curl -fsSL https://github.com/Ramashvili.gpg | gpg --import`, then
   `gpg --fingerprint 2C0C9D7EC16A50D0E2130654B3125E08B4EF2741`, `gpg --verify
   spoider-X.Y.Z-pyc.pyz.asc spoider-X.Y.Z-pyc.pyz` and `git tag -v vX.Y.Z`. Nothing on the release
   page is a hash: a build of one's own is compared with `cmp` against the signed archive, and the
   signature is the trust argument. The README carries those commands and the fingerprint, so they do
   not live only here.

A copy running out of a `.pyz` is not an installation: `from_archive()` in `app.py` reads the loader
that imported the module, and `ask_desktop` asks such a copy nothing, since a launcher would name a
file the reader moves or replaces. `--install-desktop` still registers when asked by hand.

## Known limits

- A map wider than the terminal is clipped at the edges; there is no zoom out. (The window zooms,
  both panes, each by its own step.)
- No drag-to-reparent in the terminal — that is cut and paste. The window drags a cell onto
  another, and onto and off the cut stack.
- Undo history is in memory for the session, capped at 200 steps. A step is the whole document
  packed with `zlib` (`_pack` writes it, `_restore` reads it), which is 6.7 KB rather than 142 KB
  on a five hundred cell map, in exchange for 1.1 ms per push and 4 ms per `^Z`. If the history
  ever needs thousands of steps, the step becomes a difference keyed on cells: each step holds the
  whole dict of every cell it touched, the whole children list of every parent whose order moved,
  the document header as a whole, and the stack's list of entries. Keying on whole objects is what
  keeps it honest, since a field added to the format later travels inside those dicts, and it
  needs a fingerprint per step because applying a step can be subtly wrong in a way that unpacking
  a document cannot. A diff of the file's lines is the one design to refuse: its steps are patches
  against a text that a format change removes, so the reader's history dies at the version
  boundary.
- A prompt holds 512 characters, so a path longer than that cannot be typed or pasted into
  one.
- Autosave is off by default and there is no backup file.
- No file locking, but no silent burying either: `_seen` holds a 16-byte blake2b of the file as the buffer
  last read or wrote it, so a ^S over a file another instance wrote asks before overwriting, and an
  autosave over one refuses and says so. Two editors can still take turns; the second one is told.

## The Rust port

`crates/core` is the document, the layout, the picture and the exports, and the palettes and the
face an SVG is drawn in; `crates/session` is where the keys are (cursor, runs, the panel, undo) and
where a pane's placement lives; `crates/tui` is the terminal shell and the loop and the `spoider`
binary; `crates/gui` is the window — a library with a thin `spoider-gui` binary beside it, so a test
can name what the window does without opening one.

The face travels inside the binary (`include_bytes!` of the same
`src/spoider/data/DejaVuSansMono.ttf` the Python package ships: one copy in the repository, so the
two programs cannot drift into two pictures). Everything a drawing needs is therefore always
present, and `--font` is the only reason to ask fontconfig anything.
`unsafe_code` is forbidden once, in the workspace's lints, and every crate asks for it; a change is
not done until
`cargo clippy --workspace --all-targets -- -D warnings`, `cargo test --workspace` and
`cargo fmt --all --check` are clean.

The old program is the specification. Every golden under `tests/corpus/golden/` is written by a
script in `tools/` that runs the Python code, and the Rust tests compare against it: layout for all
twenty-one fixtures, the key tables, the text buffer's sixty-six steps, the canvas walks, and
`scenarios.json`, which is thirty-six scripts of keys replayed through the terminal and compared after
every key, and `editing.json`, which is nineteen scripts recorded on the cell being typed into and
the line a question is asked on: words, caret, bursts, a prompt's label and text, and the document as
each step left it. To regenerate, in this order, since each takes the map files as they are:

```bash
uv run python tools/corpus.py           # the fixtures themselves
uv run python tools/golden.py           # layout, pictures and the four exports, svg included
uv run python tools/keys_golden.py
uv run python tools/buffer_golden.py
uv run python tools/canvas_golden.py
uv run python tools/print_golden.py      # what --print says, whole maps and addresses
uv run python tools/saved_golden.py      # what a save writes, byte for byte
uv run python tools/verbs_golden.py      # the three scripting edits, with their files
uv run python tools/scenario_golden.py
uv run python tools/editing_golden.py   # the cell being typed into, key for key
uv run python tools/page_golden.py       # the help page itself, at nine widths
uv run python tools/box_golden.py        # the properties box, rows and all
```

A generator imports the old program, which lives on the Python branch, and this tree has no Python
environment of its own: run one from here with that tree's package on the path, so the golden lands
here and the interpreter is the one with textual in it.

```bash
PYTHONPATH=~/Projects/spoider-py/src ~/Projects/spoider-py/.venv/bin/python tools/editing_golden.py
```

A golden is about compatibility, and nothing else. Its job is to prove this program still reads and
writes what the old one read and wrote, and still shares a map the way the old one did: the file format
(`saved/`, the round trip, the three exports), what `--print` says, the key tables a config file is
written against, the layout and the picture, and two instances on one file (`tools/sharing.py`). What a
cell's text *feels* like while it is being typed is not a compatibility question: it is this program's
own, and the old program's answer is a reference, not a contract. That is why `editing.json` is a small
record of the field's semantics and why no more scripts go into it for feel alone — and why the field's
behaviour is held instead by the two front ends' own table, `crates/tui/tests/front_ends.rs`, which
presses one script into a terminal and into a window and compares the session after every key.

A red comparison is a bug in the port or a decision to write down in
`tests/corpus/known-differences.md`. It is never a reason to regenerate: the golden is what the old
program did.

That file holds differences between this program and the one it was ported from. Differences between
this program's **two front ends** — the terminal and the window — live in
`tests/corpus/tui-gui-differences.md`, because they are decisions rather than defects, and a reader
looking for "is this a bug?" should not have to sort one kind from the other.

## A frame owns every row it draws

The screen is not a canvas that takes care of itself: a row painted last frame keeps what it had
until something paints over it. Every row between the header and the bar belongs to the frame, and
the frame clears or paints each of them — the rows of air included, and the column the panel is
not using. A row left alone is a ghost waiting for the window to change shape, which is exactly
what resizing a window does: the air rows appear and disappear with the height, so a frame that
only paints what it has something for leaves the map showing through the air.

`tools/resize.sh` and `tools/states.sh` put both programs through the same sizes and the same
thirty-two state changes in tmux and diff every screen — the panel, the page, the box, the find, the
prompts at three widths, and the questions about unsaved work. Run them after touching the frame, the panel or
the page. The version line may differ, and so may the map's scrollbar column wherever the map is
taller than the rows: the reference has no map bar, and the counts `tools/resize.sh` prints for that
reason are written down in `tests/corpus/known-differences.md`. Everything else that differs is a
ghost the frame left behind.

## One pane, drawn twice

The map and the cut stack are drawn by one body of code, `crates/tui/src/pane.rs`. A `Pane` holds the
session, which pane it is, and the preview of the cell being typed into; `draw(layout, width, height,
pool)` returns the cells, the camera, the page and the pane's own height. The three differences are
data, not code: where the layout comes from (`Session::arrangement_of` against `Panel::layout`), the
`Look` (the stack forces depth colours and shifts the palette), and the `Page` (the map follows its
caret, the stack is shifted sideways and held at a remembered row). The shell only says where the
panes stand, and `bar`/`thumb` are the one scrollbar both use.

Two rules come with it. The stack's *column* is sized from the committed stack, never from the entry
being typed into (`pane::stack_column`), or the wall and the whole map swing on every letter. And a
frame asks a pane for its layout once and hands it to `draw`: asking again inside is a second walk of
the document, which on the largest map is a fifth of the frame.

## The keys are the terminal's table, not a second one

The window resolves a key through `spoider_session::keys` — the same table the terminal reads, from the
same settings file — so every action the terminal allows is an action the window allows, and a reader's
own line works in both. What only a window can do carries a `gui_` name in that same file
(`keys::WINDOW_ACTIONS`, read by the settings parser and written under `# The window`); the window
answers those first, so a chord bound to the zoom means the zoom.

A command the window cannot finish yet says so in the notice line. Never leave a key silently dead: a
dead key is indistinguishable from a broken window.

## The hand's policy is one module, not the window's fields

`crates/gui/src/input.rs` owns everything the window decides about the wheel, a pinch, the pointer and
the zoom's ends: what a notch is, what a gesture is, what a press may become, where the zoom stops. It
draws nothing and knows nothing about the session — `Feel::frame` takes one frame of raw input plus a
way to ask whether a cell is there, and gives back `Action`s for the window to carry out.

That separation exists because the same rules were patched five times while they lived in `Screen`'s
fields: each fix touched several of them and each regression was a field nobody had looked at. Every
rule here has a test with a clock that is moved by hand, so a change to how a wheel notch is read is
argued with a table of cases and not by rolling a wheel.

Two rules worth keeping in mind: a notch is a *distance* — the platform may spell one notch as several
ticks, so ticks are summed and a notch is spent whole — and the **scroll is never gated**, because a
scroll is movement, not a count. Keys are never gated either: a press is a press.

## A scene is the picture the window draws

`spoider_core::scene` turns a `layout` into shapes: a box is a rectangle, a link is a line between
cells, a word is text at a cell, and a block (a selection, a find, the caret) is a fill. Positions
are cells and inks are the map's own style names (`cyan`, `bright_black`), so the window resolves
them through the desktop's palette and an exporter will resolve them its own way. The window's
painter keeps a galley per (text, colour) and draws shapes in layers — fills, then walls and lines,
then words — so a frame is a few hundred shapes rather than thousands of cells.

The rules the scene repeats from `picture.rs` (where a box's words start, how many columns a mark
takes, which row it wears, where a fold's count stands) are the picture's own and are written twice
while the terminal still draws cells. When the exporter moves to shapes, the terminal is the last
caller of the cell copy and it goes.

## The screen is built, then diffed

A frame no longer paints rows. It fills a `Screen` — a grid of cells, each a glyph and a style,
numbered through a `Pool` kept across frames — and `render` sends only the cells the terminal does
not already hold, in one buffered write.

The picture is a step before that. `cells::rasterise` draws the boxes, their words, the links and the
verticals they share into a dense window of cells, numbering each glyph and style through the same
pool, and `paint` copies that window onto the screen. A cell of the picture is an index rather than
a hash of a pair of integers, and a wall is bits turned into a glyph once, at the end. At 200x50,
holding an arrow in an open cell, a frame went from 2.41 ms to 0.58 ms; the pictures are compared
cell for cell by `crates/tui/tests/cells.rs`. Two rules came out of the screen rewrite, both from a
bug that cost an afternoon:

- **A wide glyph owns the columns it covers.** The screen stores a blank in the column after a mark,
  and sending that blank erases the glyph on most terminals. The diff therefore advances by the
  glyph's width and copies the covered cells into the "what the terminal shows" screen without
  printing them. If a mark goes missing from a frame that looks right in a dump, look here first.
- **Read back what you built.** `crates/tui/tests/parity.rs` renders a real map through the screen
  path and compares it, cell for cell, with `paint::screen_text` — the reader the tests and the pipes
  already trust. A frame is worth nothing if it disagrees with the picture it came from.

Measured with `--example bench_frame` at 120x30: a frame that changed something costs 0.15 ms on
`marks.spoider` and 0.26 ms on `notes.spoider` (0.38 ms on `large.spoider`), and one that changed
nothing 46 µs. The bar's hints resolve the whole keymap once a frame; resolving it once per binding
was 1.2 ms of what a frame cost before the rasteriser landed, and the height that bar needs is kept
until one of its inputs moves rather than worked out again every beat.

## A paste is text, not keys

The terminal turns bracketed paste on with the alternate screen and hands the whole block to
`Shell::paste`: it comes off around the editor as the keyboard flags do, because the mode belongs to
the terminal. A cell takes the block through `Buffer::take_text`, which cleans it, cuts it to the
cell's room and answers whether it was cut; `Session::take_clipped` is the sentence for that, said by
whichever front end has the notice line. A prompt takes the block as one line, breaks folded into the
space between two words. The window's own paste takes the same door.

Never wire a paste as a run of `type_char` calls, which is what the window did: a control character
went in raw, and a paragraph pasted into the terminal pressed enter at its first line break.

## A direction is held, not repeated

Kitty's keyboard protocol is asked for `REPORT_EVENT_TYPES`, so a press, a repeat and a release are
three different things. A direction is one cell on the press and then the travel clock's business
(`session::travel`, the same one the window uses: a delay, then a rate); the release stops it. Repeats
are ignored, because counting a repeat as well as the clock steps twice for one hold.

A terminal without keyboard enhancement keeps the older behaviour — a step per press — because there
are no releases to read, and guessing where the finger is would be worse than the repeats it does
send. `Shell::travels` is set once, from `supports_keyboard_enhancement`.
