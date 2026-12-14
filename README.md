# spoider

A mind map editor for the terminal.

I am aiming for a perfectly functioning, minimalistic editor. The best of its kind.

Distinct features of spoider, as compared to other mind mapping editors:

- the file is followed live: a script, an agent or another editor can change the map while
  you watch it
- keyboard-oriented navigation
- a LIFO stack carries parts of the map that were cut out
- all aspects of the mind map are saved, so the map renders identically everywhere
- the colour scheme is inherited from the terminal
- six mind map layouts
- the positioning of cells is automatic
- you can choose the spacing between cells
- export to mermaid, SVG, markdown, plain text

![a mind map in spoider](media/spoider.png)

![a two-minute tour of spoider](media/spoider-tour.webp)

## Get spoider

Three ways to obtain the program:

### Option 1: Install with uv

spoider needs [uv](https://docs.astral.sh/uv/), which also brings a matching Python. Install
it from your system's package manager:

```bash
sudo pacman -S uv     # for Arch
sudo dnf install uv   # for Fedora 43 and later
sudo apt install uv   # for Debian and Ubuntu
```

On releases without it, use the standalone installer:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then install spoider itself:

```bash
uv tool install git+https://github.com/Ramashvili/spoider
```

That puts `spoider` on your PATH. On first launch, spoider asks whether your desktop should
always recognise `.spoider` files and open them in spoider when you open one from your file
browser; `spoider --install-desktop` does the same thing by hand, without the question.

Either way it writes two files where your desktop looks for them, names them as it writes them,
and says whether a `.spoider` file will now open in spoider:

- `~/.local/share/applications/spoider.desktop`, the launcher that starts spoider on a map
- `~/.local/share/mime/packages/x-spoider.xml`, the MIME type that teaches the desktop what a `.spoider`
  file is

Both go under `XDG_DATA_HOME` when you have set one, and running the command twice is harmless.

The arrangement is freedesktop's, so it works on Linux and on the BSDs that package
shared-mime-info. Where that tool is absent, macOS and Windows among them, the first launch
leaves the question unasked and the flag says what is missing instead of writing files nothing reads.

### Option 2: Try without installing with uvx

```bash
uvx --from git+https://github.com/Ramashvili/spoider spoider --demo
```

`--demo` opens the built-in manual as a mind map you can explore and edit.

### Option 3: Download release

Every release carries one file you can run without installing anything. It only needs Python 3.11 or newer.

#### 1. Download release

Download from [the releases page](https://github.com/Ramashvili/spoider/releases).

`spoider-0.7.1-pyc.pyz` holds the whole program and every dependency, with the compiled form of each
module inside, so it loads straight out of the file and leaves nothing behind on your disk. It is
fastest on Python 3.14.

#### 2. Verify the signature

Each release signs the archive, so the signature sits beside it as
`spoider-0.7.1-pyc.pyz.asc`. Fetch the public key and import to your keyring.

```bash
curl -fsSL https://github.com/Ramashvili.gpg | gpg --import      # download with curl and import
```

Check if the signature matches the file:

```bash
gpg --verify spoider-0.7.1-pyc.pyz.asc spoider-0.7.1-pyc.pyz
```
That command will say `Good signature`.
It must display the fingerprint `2C0C9D7EC16A50D0E2130654B3125E08B4EF2741`.
If both are true, then verification was successful.

Note: The signature is the thing to trust, and it is the only thing here which says who made the file. A
sha256 sum does not, because anyone can compute one, including whoever maliciously replaced the files.

Note2: The archive build is reproducible: `scripts/build-pyz` in a clone of the tag, then
`sha256sum` in `dist/`, should return the same sha256sum for the pyz archive.

#### 3. Run it with python

```bash
python3 spoider-0.7.1-pyc.pyz
```

#### 4. (optional) Run it with `--install-desktop` flag

To have `.spoider` files open by clicking in your file browser, the file first has to be reachable as a
command named `spoider`; the `--install-desktop` flag then registers the MIME type, the launcher that starts it, and the
icon they wear.

```bash
chmod +x ~/Downloads/spoider-0.7.1-pyc.pyz                     # make archive executable
ln -s ~/Downloads/spoider-0.7.1-pyc.pyz ~/.local/bin/spoider   # create symlink in bin
spoider --install-desktop               # register the file type, the launcher and the icon
```

## Run in the terminal

Examples:

```bash
spoider                                 # start a new buffer
spoider file.spoider                    # open a map, or create one at that path
spoider --demo                          # open the interactive manual
spoider --cursor 9f2c1a8b file.spoider  # open and land on the cell with that id
spoider --cursor 7.4.3 file.spoider     # open and land on the 3rd child of the 4th child of the 7th
spoider --cursor s2.1 file.spoider      # open and land on the 1st child of the 2nd cut in the stack
```

`--cursor` takes an address (`0` for the root, `7.4.9` for a path down) or a cell's id, and
refuses one the map does not hold with exit code 2, so a program that launches a map can
tell. A cut's address or id opens the stack panel.

## Scripting it

A script need not open the editor to read or change a map: every verb takes a cell by its
address or id, and prints what it did. These commands are suitable for editing mind map
programmatically.

Examples:

```bash
spoider map.spoider --print                                       # the whole map as JSON
spoider map.spoider --print 9f2c1a8b                              # that cell and what hangs off it
spoider map.spoider --add-child-to 9f2c1a8b --text "new idea" --set-id idea-1
spoider map.spoider --add-to-cut-stack --text "parked" --set-id parked-1
spoider map.spoider --edit 9f2c1a8b --text "renamed"              # where it stands
spoider map.spoider --edit 9f2c1a8b --mark 📌 --collapsed true
spoider map.spoider --edit 9f2c1a8b --justify 24                  # reflow the cell's text
```

`--print` writes the map as indented JSON to standard output. Every cell carries its id and its
text, and its mark when it wears them, with children in the order the map shows. Name a cell with
`--print ID` and you get that cell and everything under it.

## Live editing

With `hot_reload = true` in `~/.config/spoider/spoider.conf`, spoider follows the map file instead of owning
it. Four times a second it looks at what is on disk, so a change another program makes appears in the map
within a quarter of a second, and spoider writes its own changes as they happen, so both ends of the same map
see each other. Nothing is taken in while you are in the middle of something (a prompt, a cell being typed
into, a page open), and the change arrives as soon as you are out of it.

Two sides editing at once are merged rather than one overwriting the other: a cell changed on both keeps
yours, and a line at the bottom says what came in. Instances also say which cell each has open, and a cell
somebody else holds is marked, so a second window on the same map does not quietly take the caret from the
first.

That is what it is for: a program can hold one end of a map while you hold the other. A script adds cells
under a branch while you write in another, an agent fills in a list you are reorganising, a second terminal
shows the same map as the first.

## Keys

Key bindings can be set in `~/.config/spoider/spoider.conf`. Every action is listed there
with the chords it answers by default, commented out: changing one is uncommenting its line
and writing the chord you want, and a line left commented keeps what the program ships. The
file offers no alternative keymap, only the defaults.

A chord is either the character you press (`,` `.` `?` `=` `-`), or a key by name
(`tab`, `enter`, `escape`, `space`, `home`, `end`, `pgup`, `pgdn`, `delete`, `f1` and the
rest), and either of those can take `ctrl+`, `alt+` or `shift+` in front of it. Nothing else
is read, and a line the program cannot read is left out rather than guessed at.

### Table of defaults

| Key | Does |
| --- | --- |
| `Tab` / `Return` | add a child, add a sibling |
| `e` `i` | edit the cell's text |
| `↑↓←→` `hjkl` | walk the tree |
| `Shift+↑↓←→` / `Esc` | select a run of cells, or drop the selection |
| `^A` | select the whole text in a cell, or every sibling of this one |
| `Alt+6` | copy the cell's text to the clipboard |
| `Alt+↑` / `Alt+↓` | reorder siblings |
| `^K` / `^U` | cut a branch to the stack, paste it under the current cell |
| `p` | open the cut stack panel to inspect or edit cut branches |
| `^D` | delete a branch |
| `w` / `^W` | cycle a cell's mark, or choose which marks this map uses |
| `t` | fold or unfold children |
| `,` | the file's properties and where the cursor stands |
| `Home` | the main cell of this tree |
| `End` | the deepest cell below this one |
| `PgUp` | the first sibling under the same parent |
| `PgDn` | the last sibling under the same parent |
| `Del` `F8` | delete the cell, as `^D` does |
| `^J` | wrap a cell's text to a chosen column width, keeping the blank line between paragraphs |
| `^F` `/` | search cells, in the map and on the stack |
| `Alt+F` / `Alt+B` | the next or previous hit; the stack panel opens for a cut |
| `^L` / `c` | cycle the layout shape, switch colour mode |
| `=` / `-` | loosen or tighten the spacing |
| `^Z` `F3` | undo |
| `^R` | redo |
| `^S` `F2` / `^O` `F12` / `^X` `F10` | save, save as, quit |
| `.` `F9` / `?` `F1` | your settings in your editor, the full key list |

## How it works

### Writing in cells

A cell grows to fit as many lines as you type. `Shift+Return` adds a new line,
`Shift` with the arrow keys selects text, and `^J` wraps long notes into clean
paragraphs at whatever width you prefer.

### Six ways to draw the tree

Press `^L` to cycle through six shapes for the same map. The arrow keys adapt
automatically to match the drawing on screen:

- **spider:** root in the centre, branches fanning out left and right.
- **branch right:** root on the left, unfolding to the right like an outline.
- **branch left:** the same outline from the other side, root on the right.
- **column:** what `tree` prints in a shell: every cell below its parent and one
  indent further right, so a deep map reads as an indented outline. Its arrows are
  positional rather than structural: `↓` and `↑` step through the cells in the order
  they are drawn, `→` enters the first child, and `←` comes back out to the parent.
- **pyramid:** root at the top, children stacked below.
- **bush:** root at the bottom, growing upwards.

Press `c` to colour either by family (one colour per main branch) or by depth
(one colour per level).

### Moving branches with the stack

Cutting with `^K` places a branch onto a stack, and `^U` pastes the most recent
cut under whichever cell you select next. If you are reorganising a large map,
press `p` to open the stack side-by-side: you can browse what you cut, edit or
fold items inside it, or reorder them before pasting them back.

![the cut stack beside a large map](media/spoider-stack.png)

On the right you can see the LIFO stack, holding branches cut from the map.

### Maps that look the same everywhere

Your layout shape, spacing, colour mode, custom marks, and even unpasted branches
on the stack are saved inside the `.spoider` file itself, along with the cell you
were last on. Opening the same file on another machine gives you the exact same view,
with the cursor where you left it.

Editor preferences like autosave, the tab width and custom keybindings live in
`~/.config/spoider/spoider.conf`. `.` opens that file in your editor and reloads it when you
come back, so changing a setting is changing a line.
A complete example sits in [`examples/spoider.conf`](examples/spoider.conf): it is the very
text a fresh install writes, so you can see what a newer release added without touching the
file you already have.

An action whose chords are all taken away keeps its place in the bar, greyed and without a
key, so you can see what went missing.

If a line gives a key to two actions, or names the same action twice, spoider says so in red
when it reads the file: the first claim on a key stands, the later one is refused, and a
repeated line keeps the last value. The warning does not fade — it waits until the line is
fixed, and a key Textual answers itself (`tab`, `ctrl+q`) is named too, since a line binding
one of those will not do what it says.
### Exporting a map

A map is a terminal picture, and a terminal is not always the thing you want to send someone.
`--export` names the format to write, `-o` names the file, and spoider exits without opening a
screen.

The picture is `svg`. Examples:

```bash
spoider notes.spoider --export svg -o notes.svg
spoider notes.spoider --export svg -o notes.svg --palette coloured-paper --font "JetBrainsMono Nerd Font"
spoider notes.spoider --export svg -o notes.svg --no-stack
```

The whole map is drawn, from its first cell to its last. The cut stack sits beside it unless
`--no-stack` asks otherwise, and a caption underneath counts what the file holds.

The picture is drawn in `dejavu-sans-mono`, a font that travels with spoider. `--font` picks a
font of your choice instead, by slug or by name.

The documents are the other three:

```bash
spoider notes.spoider --export markdown -o notes.md
spoider notes.spoider --export text -o notes.txt
spoider notes.spoider --export mermaid -o notes.mmd
```

Without `-o` a document goes to standard output, so
`spoider notes.spoider --export markdown > notes.md` works and the line about what the map holds
goes to stderr, out of the way of a pipe. A picture still needs a file: `svg` is written with `-o`.

`markdown` makes the map's first three levels headings — `#` for the root, `##` for its children,
`###` for theirs — and everything below them a nested list, with the cut stack under a heading of
its own at the end of the file. `text` is that same tree with no headings and no dashes, one tab
for every level down, which is the shape to paste into a note, a message or a comment. `mermaid`
writes a Mermaid mind map, for a page that renders Mermaid.

None of the three takes `--palette` or `--font`: a document has no colours and no face. Every
format prints a cell's mark before its text, the way the cell is drawn, so a map read on paper
says what it says on the screen.

| flag | what it takes |
|---|---|
| `--version` | print the version and exit |
| `--export` | `svg`, `markdown`, `text` or `mermaid` |
| `-o`, `--output` | the file to write; required with `--export` |
| `--palette` | `paper` (the default), `coloured-paper`, `coloured-ink` or `ink`; `svg` only |
| `--font` | a font of your choice, by slug or by name; `dejavu-sans-mono` when you name none; `svg` only |
| `--no-stack` | leave the cut stack out of `svg`, `markdown` and `text` |
| `-f`, `--force` | write over a file that is already there |

For font selection, only TrueType faces are allowed.

For those interested in having a high-quality PDF of a mind map, we recommend first exporting
to SVG and then converting it to PDF with another program, such as Inkscape.

The export is careful with the filesystem: it never replaces an existing file unless `-f` says
so, it refuses to write over the map it just read, it writes atomically so an interrupted
export leaves the old file rather than half a new one, and the folder you name has to exist.

## Development

```bash
git clone https://github.com/Ramashvili/spoider && cd spoider
uv sync && uv run spoider
uv run pytest
./scripts/build-pyz         # build pyz archive (reproducible build)
```

See [AGENTS.md](AGENTS.md) for the codebase layout and design notes.

## Inspired by

- [h-m-m](https://github.com/nadrad/h-m-m): a keyboard-first mind map that lives in the terminal.
- [Minder](https://github.com/phase1geo/Minder): a small, quiet mind-mapping app for the desktop.
