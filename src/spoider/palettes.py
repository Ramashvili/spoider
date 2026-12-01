"""Colours for an export, and the typefaces it can carry.

The editor has no palette: every style it draws is an ANSI name, resolved by whichever terminal
is looking. A file has no terminal, so an export chooses, and this is where the choosing
happens. Four palettes ship, complete in themselves.
"""

from __future__ import annotations

import base64
import hashlib
import os
import struct
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path

#: The ANSI order: the eight ordinary colours, then the eight bright ones.
ANSI_NAMES = (
    "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
    "bright_black", "bright_red", "bright_green", "bright_yellow",
    "bright_blue", "bright_magenta", "bright_cyan", "bright_white",
)

_VIVID = (
    "#1c1c1c", "#c0392b", "#1f8a4c", "#a97b00", "#2a5fd0", "#8e44ad", "#0e7c86", "#8a8a8a",
    "#5c5c5c", "#e05a4b", "#2fae63", "#c99700", "#4a7ef0", "#a868cd", "#17a2ad", "#d0d0d0",
)

_INK_ON_PAPER = (
    "#000000", "#9b1c1c", "#12662f", "#7a5600", "#1b3fa0", "#6b1e8a", "#0a5b63", "#555555",
    "#3a3a3a", "#c02a2a", "#1a8442", "#9c7000", "#2a55c0", "#8a35a8", "#0e7480", "#777777",
)

_GREYS_ON_PAPER = (
    "#000000", "#222222", "#1b1b1b", "#2a2a2a", "#151515", "#262626", "#1f1f1f", "#333333",
    "#555555", "#3a3a3a", "#444444", "#4e4e4e", "#303030", "#474747", "#404040", "#666666",
)

_GREYS_ON_INK = (
    "#f2f2f2", "#d8d8d8", "#e0e0e0", "#cfcfcf", "#e8e8e8", "#d2d2d2", "#dcdcdc", "#b8b8b8",
    "#9a9a9a", "#c4c4c4", "#b0b0b0", "#a6a6a6", "#cccccc", "#aeaeae", "#b6b6b6", "#8e8e8e",
)


@dataclass(frozen=True)
class Palette:
    """Sixteen colours, a background, and a default foreground."""

    name: str
    label: str
    background: str
    foreground: str
    ansi: tuple[str, ...] = field(default_factory=lambda: _VIVID)

    def colour(self, name: str) -> str | None:
        """The hex a style name means, or None for the palette's own foreground."""
        if name in ANSI_NAMES:
            return self.ansi[ANSI_NAMES.index(name)]
        return None


PALETTES: tuple[Palette, ...] = (
    Palette("paper", "black on white", "#ffffff", "#111111", _GREYS_ON_PAPER),
    Palette("coloured-paper", "coloured on white", "#ffffff", "#111111", _INK_ON_PAPER),
    Palette("coloured-ink", "coloured on black", "#101014", "#e6e6e6", _VIVID),
    Palette("ink", "white on black", "#000000", "#f2f2f2", _GREYS_ON_INK),
)


def by_name(name: str) -> Palette | None:
    """The palette a name means, or None when no palette is called that.

    The American spelling is answered and never listed: `colored-paper` finds `coloured-paper`, so
    a reader who types their own spelling is not sent back to the list to check it.
    """
    wanted = name.replace("colored", "coloured")
    return next((palette for palette in PALETTES if palette.name == wanted), None)


@dataclass(frozen=True)
class Ink:
    """What one cell is drawn with: a foreground, a background, and two attributes."""

    foreground: str
    background: str
    reverse: bool = False
    underline: bool = False

    def resolved(self) -> tuple[str, str]:
        """(text colour, fill colour), with `reverse` already applied."""
        return (self.background, self.foreground) if self.reverse else (self.foreground, self.background)


def ink(palette: Palette, style: str | None) -> Ink:
    """The colours a grid style means in this palette.

    Grid styles are what the renderer wrote: an ANSI name, `None` for the terminal's own
    foreground, and the words `reverse` and `underline`.
    """
    words = (style or "").split()
    foreground = palette.foreground
    for word in words:
        colour = palette.colour(word)
        if colour is not None:
            foreground = colour
    return Ink(
        foreground=foreground,
        background=palette.background,
        reverse="reverse" in words,
        underline="underline" in words,
    )


# -- typefaces --------------------------------------------------------------


#: Faces a map's marks may live in, in the order they are offered. The face a picture is drawn in
#: is a monospace, and a monospace almost never carries an emoji: without these in the chain the
#: cell a mark stands in comes out blank, which reads as a cell with nothing in it.
EMOJI_FAMILIES = ("Noto Color Emoji", "Noto Emoji", "Apple Color Emoji", "Segoe UI Emoji", "Emoji")

#: The face an export is drawn in when the writer names none, shipped inside the package. A machine
#: may have no monospace at all, and two machines rarely have the same one: a picture that depends
#: on which is installed is a picture nobody can compare, and the grid it is built on would move
#: with it.
BUNDLED_FAMILY = "DejaVu Sans Mono"
BUNDLED_FONT = "DejaVuSansMono.ttf"


@dataclass(frozen=True)
class Font:
    """A typeface an export can carry: a family name, and the file behind it."""

    name: str
    label: str
    path: Path | None
    family: str = ""

    @property
    def available(self) -> bool:
        return self.path is not None and self.path.exists()

    @property
    def families(self) -> str:
        """What a `font-family` should say: this face, a generic monospace, then the emoji faces.

        The generic comes before the last of them so a machine without the face still gets a
        monospace rather than the default sans, which would pull every cell off the grid it was
        drawn on. The emoji faces come after it for the same kind of reason: a monospace face
        carries no mark, and a mark nobody can draw is a cell that reads as empty.
        """
        names = self.named
        return ", ".join([*names, "monospace", *EMOJI_FAMILIES])

    @property
    def named(self) -> list[str]:
        """The face's own family names, as fontconfig spells them, without the fallbacks."""
        return [part.strip() for part in self.family.split(",") if part.strip()]

    @property
    def mark_families(self) -> str:
        """What a mark's own element should say: the emoji faces first, then the text faces.

        A mark is a wide glyph, and the face a map is drawn in is a monospace with no mark in it.
        A viewer that takes the first family it is offered would draw that face's empty box, so the
        emoji faces come first here, and the face itself is still there for whatever else the cell
        may hold.
        """
        return ", ".join([*EMOJI_FAMILIES, *self.named, "monospace"])


def _fontconfig(*args: str) -> list[tuple[str, str]]:
    """(family, file) for each answer from fontconfig, or nothing when it cannot be asked."""
    try:
        done = subprocess.run(
            ["fc-list" if args[0] == "list" else "fc-match", "-f", "%{family}\t%{file}\n", *args[1:]],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    answers = []
    for line in done.stdout.splitlines():
        family, _, file = line.partition("\t")
        if file.strip():
            answers.append((family.strip(), file.strip()))
    return answers


def cache_folder() -> Path:
    """The user's own cache folder, where a copy taken out of the package may live.

    `XDG_CACHE_HOME` when it is set, `~/.cache` otherwise. Not the shared temporary directory: a
    file anyone on the machine could have put there is not a file to carry inside a picture
    somebody else will open. The variable has to be absolute, as it does for the desktop's files:
    a relative one would unpack the face into whatever directory spoider was started from, which
    is the scattering the specification says to ignore it for.
    """
    given = os.environ.get("XDG_CACHE_HOME") or ""
    root = Path.home() / ".cache"
    if given:
        given_path = Path(given).expanduser()
        if given_path.is_absolute():
            root = given_path
    folder = root / "spoider"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@lru_cache(maxsize=1)
def bundled() -> Font:
    """The face that travels with spoider, as an ordinary `Font` pointing at the shipped copy.

    Read as a resource, because an installed package may be a zip and a zip member has no path a
    reader can open: when the resource is not a file on disk it is unpacked into the user's cache
    the first time it is wanted, and written again if the copy there is not the size it should be,
    so a write that was cut short cannot leave an export drawn in half a font. The file is put in
    place by a rename, so a reader never opens one that is still being written.
    """
    resource = resources.files("spoider").joinpath("data", BUNDLED_FONT)
    path = Path(str(resource))
    if not path.is_file():
        # the copy is named after what is in it, so a version of spoider that ships a different
        # face cannot be served the one an older version left behind, and two versions installed
        # side by side take turns without writing over each other. The name is the identity, so
        # nothing has to be compared: a file with that digest is that byte for byte.
        payload = resource.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()[:16]
        path = cache_folder() / f"{Path(BUNDLED_FONT).stem}-{digest}.ttf"
        if not path.is_file():
            scratch = path.with_name(path.name + ".part")
            scratch.write_bytes(payload)
            scratch.replace(path)
            for stale in path.parent.glob(f"{Path(BUNDLED_FONT).stem}-*.ttf"):
                if stale != path:
                    stale.unlink(missing_ok=True)
    return Font("dejavu-sans-mono", BUNDLED_FAMILY, path, BUNDLED_FAMILY)


@lru_cache(maxsize=1)
def fonts() -> tuple[Font, ...]:
    """Every monospace family this machine has, and the one that ships with spoider.

    Asking fontconfig what is installed beats naming a favourite and calling the rest "the
    system": the machine the export runs on is the one that knows which faces are there. The
    bundled face is in the list whatever fontconfig says, and it answers for its own family: a
    machine that also has DejaVu is not given the choice between two copies of it.
    """
    chosen: dict[str, tuple[int, Font]] = {}
    for family_field, file in _fontconfig("list", ":spacing=mono"):
        family = family_field.split(",")[0].strip()
        path = Path(file)
        if not family or not path.exists():
            continue
        styling = path.name.casefold()
        rank = 0 if "regular" in styling or not any(
            word in styling for word in ("bold", "italic", "light", "medium", "thin", "black")
        ) else 1
        if family not in chosen or rank < chosen[family][0]:
            chosen[family] = (
                rank,
                Font(family.casefold().replace(" ", "-"), family, path, family_field),
            )
    shipped = bundled()
    chosen[shipped.family] = (0, shipped)
    return tuple(sorted((font for _rank, font in chosen.values()), key=lambda f: f.label.casefold()))


def font_by_name(name: str) -> Font | None:
    """A face by its slug (`liberation-mono`) or by the family as fontconfig spells it."""
    wanted = name.strip().casefold()
    return next((font for font in fonts() if wanted in (font.name, font.label.casefold())), None)


def tables(path: str) -> set[bytes]:
    """The four-byte tags in a font file's table directory, which is all of it we need.

    A dozen bytes of header, then sixteen per table. Searched properly rather than by looking
    for the letters: `CFF ` appears inside the data of a file that has no CFF table at all,
    which is how a bitmap face came to be called scalable.
    """
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(12)
            if len(header) < 12:
                return set()
            count = int.from_bytes(header[4:6], "big")
            directory = handle.read(count * 16)
    except OSError:
        return set()
    return {
        directory[at : at + 4]
        for at in range(0, len(directory) - 3, 16)
        if directory[at : at + 4].strip()
    }


@lru_cache(maxsize=16)
def metrics(path: str) -> tuple[float, float]:
    """(advance, line height) of a face, in ems, read from its own tables.

    A cell is as wide as the glyphs the face draws and as tall as its lines, so the grid the
    boxes are built on and the text inside them cannot disagree. 0.6 and 1.4 stand in only
    when the tables cannot be read: those are the usual figures for a monospace face.
    """
    data = Path(path).read_bytes()
    count = int.from_bytes(data[4:6], "big")
    offsets: dict[bytes, int] = {}
    for index in range(count):
        at = 12 + index * 16
        offsets[data[at : at + 4]] = int.from_bytes(data[at + 8 : at + 12], "big")
    if not {b"head", b"hhea", b"hmtx"} <= offsets.keys():
        return 0.6, 1.4
    units = struct.unpack(">H", data[offsets[b"head"] + 18 : offsets[b"head"] + 20])[0]
    advance = struct.unpack(">H", data[offsets[b"hmtx"] : offsets[b"hmtx"] + 2])[0]
    ascent, descent = struct.unpack(">hh", data[offsets[b"hhea"] + 4 : offsets[b"hhea"] + 8])
    if not units or advance <= 0:
        return 0.6, 1.4
    return advance / units, (ascent - descent) / units


def is_truetype(path: str) -> bool:
    """Whether this is a TrueType face, which is the only kind that travels in an SVG.

    A CFF face (Spleen's `.otf` sizes, for instance) carries PostScript outlines: the file is
    a perfectly good font, and when it arrives through `@font-face` a browser draws nothing at
    all and the viewer substitutes a face nobody chose. A bitmap face cannot be scaled. Both
    are refused rather than embedded and hoped for.
    """
    return b"glyf" in tables(path)


@lru_cache(maxsize=8)
def embedded(path: str) -> str:
    """The font file as base64, carried inside the picture.

    A named font is a suggestion: viewers without it substitute one, which is how an export came
    to be drawn in a face nobody chose. Carrying the face inside the file removes the question.

    The file goes in as it is. Compressing it to woff2 would make it a third smaller, and would
    also make the export depend on whether `woff2_compress` happens to be installed: the same map
    would come out as two different files, and the smaller one would only be read by a viewer that
    can decode woff2. A TrueType face is the form everything can read, so every export is the same
    file, on every machine, in whatever viewer it reaches.
    """
    return base64.b64encode(Path(path).read_bytes()).decode("ascii")
