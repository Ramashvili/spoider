"""The README's key table is documentation, so it has to name chords that exist.

Help is checked against the binding table in test_app.py; this is the other surface a
newcomer reads first. A key that is renamed or removed here would otherwise go on being
advertised in the README until somebody tried it.
"""

from __future__ import annotations

import re
from pathlib import Path

from spoider.keys import action_chords

README = Path(__file__).resolve().parents[1] / "README.md"

#: How the README spells a key, and what the binding table calls it.
NAMED = {
    "Tab": "tab",
    "Return": "enter",
    "↑": "up",
    "↓": "down",
    "←": "left",
    "→": "right",
    "=": "equals_sign",
    "-": "minus",
    "^,": "ctrl+comma",
    ".": "full_stop",
    ",": "comma",
    "?": "question_mark",
    "Esc": "escape",
}
ARROWS = "↑↓←→"
VIM = "hjkl"


def key_names(token: str) -> list[str]:
    """The chords a backticked token in the table stands for.

    A token can hold several keys: `hjkl` is four, `↑↓←→` is four, `^K` is one ctrl
    chord spelled the way nano spells it. Anything else is prose and yields nothing.
    """
    if token in NAMED:
        return [NAMED[token]]
    if token and all(char in ARROWS for char in token):
        return [NAMED[char] for char in token]
    if token and all(char in VIM for char in token):
        return list(token)
    if len(token) == 2 and token.startswith("^"):
        return [f"ctrl+{token[1].lower()}"]
    if token == "`":
        return ["grave_accent"]
    if len(token) == 1 and token.isascii():
        return [token]
    if re.fullmatch(r"F(?:[1-9]|1[0-2])", token):
        return [token.lower()]
    if token.startswith("Alt+"):
        rest = token[len("Alt+") :]
        return [f"alt+{NAMED.get(rest, rest).lower()}"]
    if token.startswith("Shift+"):
        rest = token[len("Shift+") :]
        if rest and all(char in ARROWS for char in rest):
            return [f"shift+{NAMED[char]}" for char in rest]
    return []


def test_every_chord_in_the_readme_key_table_exists() -> None:
    section = README.read_text(encoding="utf-8").split("## Keys", 1)[1].split("\n## ", 1)[0]
    tokens = re.findall(r"`([^`]+)`", section)
    assert tokens, "the Keys section should have a table"

    from spoider.keys import shown

    known = {chord for chords in action_chords().values() for chord in chords}
    unknown = [
        (token, name)
        for token in tokens
        for name in (shown(name) for name in key_names(token))
        if name not in known
    ]
    assert not unknown, f"the README names keys nothing answers to: {unknown}"


def test_the_readme_key_table_still_covers_the_common_actions() -> None:
    """The table is a summary, not the whole keymap, but the everyday keys belong in it."""
    section = README.read_text(encoding="utf-8").split("## Keys", 1)[1].split("\n## ", 1)[0]
    chords = {name for token in re.findall(r"`([^`]+)`", section) for name in key_names(token)}
    for chord in ("tab", "enter", "e", "ctrl+k", "ctrl+u", "p", "ctrl+d", "w", "t", "ctrl+f"):
        assert chord in chords, f"the README key table no longer mentions {chord}"


def test_the_example_config_is_the_template(tmp_path: Path):
    """The example a reader looks at must be what this build writes, key for key."""
    from spoider.app import SpoiderApp
    from spoider.config import Config, render_config

    app = SpoiderApp(None, config_path=tmp_path / "c.conf", demo=False)
    expected = render_config(Config(), app._key_entries(), app._key_entries("input"))
    example = Path(__file__).resolve().parent.parent / "examples" / "spoider.conf"

    def without_the_version(text: str) -> list[str]:
        # the line records which spoider wrote the file, and the example was written by an
        # older build than the one under test: that difference is the line working
        return [line for line in text.splitlines() if not line.startswith("created_by = ")]

    shown = example.read_text(encoding="utf-8")
    assert without_the_version(shown) == without_the_version(expected)
    assert "created_by = " in shown


def test_the_readme_names_the_release_that_is_published() -> None:
    """Every step that names the download names it by version, so a bump that leaves the text
    behind sends a reader to a file no release page offers. The version lives in one place,
    `pyproject.toml`, and this is the second place a reader meets it."""
    from spoider import __version__

    text = README.read_text(encoding="utf-8")
    named = set(re.findall(r"spoider-(\d+\.\d+\.\d+)-pyc\.pyz", text))
    assert named, "the README should name the archive it tells a reader to download"
    assert named == {__version__}, (
        f"the README names {sorted(named)}, this build is {__version__}"
    )


def test_the_readme_shows_how_to_write_every_format() -> None:
    """A format a person cannot find in the README is one only its author knows about."""
    from spoider.formats import EXPORT_FORMATS

    text = README.read_text(encoding="utf-8")
    assert "### Exporting a map" in text, "the section a reader is sent to"
    section = text.split("### Exporting a map", 1)[1].split("\n### ", 1)[0]
    missing = [name for name in EXPORT_FORMATS if f"--export {name}" not in section]
    assert not missing, f"the README shows no way to write: {missing}"


def test_every_map_that_ships_loads():
    """The maps in the repository are documents a reader opens: the manual, the example, and the
    planning map this project uses. A broken one is a broken screen on first run."""
    from spoider.model import MindMap

    root = Path(__file__).resolve().parent.parent
    maps = [
        path
        for folder in (root, root / "examples", root / "src" / "spoider" / "data")
        for path in sorted(folder.glob("*.spoider"))
    ]
    assert maps, "the repository carries maps"
    for path in maps:
        mm = MindMap.load(path)
        assert mm.count() >= 1, f"{path.name} has no cells"
