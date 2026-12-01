"""The command line is one function with three jobs: a path, a flag, and no mouse.

Tested by standing a stub in for the app, so nothing waits for a terminal.
"""

from pathlib import Path

import pytest

from spoider import app as module
from spoider.config import Config
from spoider.model import MindMap, Node


def _run(monkeypatch, argv: list[str]) -> dict:
    seen: dict = {}

    class Stub:
        def __init__(
            self,
            path: Path | None,
            demo: bool = False,
            cursor: str | None = None,
            migration: object = None,
        ) -> None:
            seen["path"] = path
            seen["demo"] = demo
            seen["cursor"] = cursor
            # an app whose config already holds the desktop answer, so no question
            self.config = Config(desktop_asked=True)
            self.load_error = None
            self.config_path = Path("/nonexistent/spoider.conf")

        def _key_entries(self, mode: str = "command") -> list[tuple[str, str, str]]:
            return []

        def run(self, **kwargs) -> None:
            seen["run"] = kwargs

    monkeypatch.setattr(module, "SpoiderApp", Stub)
    module.main(argv)
    return seen


def test_a_path_on_the_command_line_is_the_map_to_open(monkeypatch, tmp_path: Path):
    seen = _run(monkeypatch, [str(tmp_path / "map.json")])
    assert seen["path"] == tmp_path / "map.json"
    assert seen["demo"] is False
    assert seen["run"] == {"mouse": True}, "the pointer is followed unless the config says otherwise"


def test_no_argument_starts_a_new_buffer(monkeypatch):
    seen = _run(monkeypatch, [])
    assert seen["path"] is None
    assert seen["demo"] is False


def test_the_cursor_flag_is_handed_to_the_app(monkeypatch):
    assert _run(monkeypatch, [])["cursor"] is None, "the file's own cursor, when nothing is asked"
    assert _run(monkeypatch, ["--cursor", "7.4.9"])["cursor"] == "7.4.9"
    assert _run(monkeypatch, ["--cursor", "s2.1"])["cursor"] == "s2.1"
    assert _run(monkeypatch, ["--cursor=7.4"])["cursor"] == "7.4"
    assert _run(monkeypatch, ["--cursor", "037a6ad4a54d"])["cursor"] == "037a6ad4a54d"


def test_the_demo_flag_has_a_short_form(monkeypatch):
    assert _run(monkeypatch, ["-d"])["demo"] is True
    assert _run(monkeypatch, ["--demo"])["demo"] is True


def test_the_help_lists_the_options(monkeypatch, capsys):
    printed = _help(monkeypatch, capsys)
    for option in (
        "-d, --demo",
        "--cursor ADDRESS|ID",
        "--print [ADDRESS|ID]",
        "--add-child-to ADDRESS|ID",
        "--install-desktop",
    ):
        assert option in printed, option


def _help(monkeypatch, capsys) -> str:
    try:
        module.main(["--help"])
    except SystemExit:
        pass
    return capsys.readouterr().out


def test_the_help_sorts_the_options_into_sections(monkeypatch, capsys):
    """Five jobs, five places: start it, open a map at a cell, read one, edit one, export one."""
    printed = _help(monkeypatch, capsys)

    sections = (
        "opening a map at a cell:",
        "reading a map without opening it:",
        "editing a map without opening it:",
        "exporting a map:",
    )
    for heading in sections:
        assert heading in printed, heading
    assert printed.index("-d, --demo") < printed.index(sections[0])
    assert [printed.index(heading) for heading in sections] == sorted(
        printed.index(heading) for heading in sections
    ), "the sections run in the order a program uses them"
    assert printed.count("open the map with the cursor on") == 1, "one flag opens a map at a cell"

    exporting = printed.index("exporting a map:")
    # the long name, because the short one is written differently by 3.11 ("-o PATH, --output
    # PATH") and by 3.14 ("-o, --output PATH"), and both are the same flag
    for option in ("--export FORMAT", "--output PATH", "--palette [NAME]", "--font [NAME]",
                   "--no-stack", "--force"):
        # searched from the heading: the usage line at the top names them all as well
        assert printed.index(option, exporting) > exporting, f"{option} belongs under exporting"


def test_the_help_ends_with_an_example_of_each_format(monkeypatch, capsys):
    printed = _help(monkeypatch, capsys)
    tail = [line.strip() for line in printed.rstrip().splitlines() if line.strip()]

    assert "EXAMPLES" in tail, "the block has a name"
    examples = tail[tail.index("EXAMPLES") + 1 :]
    assert examples[:6] == [
        "spoider notes.spoider --export svg -o notes.svg",
        'spoider notes.spoider --export svg -o notes.svg --palette ink --font "JetBrainsMono Nerd Font"',
        "spoider notes.spoider --export markdown -o notes.md",
        "spoider notes.spoider --export text -o notes.txt",
        "spoider notes.spoider --export mermaid -o notes.mmd",
        "spoider notes.spoider --export markdown > notes.md",
    ]

    scripting = examples[examples.index("SCRIPTING A MAP") + 1 :]
    assert scripting == [
        "spoider notes.spoider --print",
        "spoider notes.spoider --print 9f2c1a8b",
        'spoider notes.spoider --add-child-to 9f2c1a8b --text "new idea" --set-id idea-1',
        'spoider notes.spoider --add-to-cut-stack --text "parked" --set-id parked-1',
        'spoider notes.spoider --edit 9f2c1a8b --text "renamed"',
        "spoider notes.spoider --edit 9f2c1a8b --mark 📌 --collapsed true",
        "spoider notes.spoider --edit 9f2c1a8b --justify 24",
    ]


def test_the_demo_flag_is_what_asks_for_the_demo_map(monkeypatch):
    assert _run(monkeypatch, ["--demo"])["demo"] is True
    assert _run(monkeypatch, [])["demo"] is False, "and it is off unless asked for"


def test_a_tilde_in_the_path_is_the_home_directory(monkeypatch):
    seen = _run(monkeypatch, ["~/maps/one.json"])
    assert seen["path"] == Path.home() / "maps" / "one.json"


def test_an_empty_cursor_is_refused(monkeypatch, capsys):
    """Quoting nothing must not silently throw away the cursor the file remembers."""
    try:
        module.main(["--cursor", ""])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("an empty name should be refused")
    assert "--cursor needs a cell" in capsys.readouterr().err


def test_the_version_flag_names_the_build(capsys):
    from spoider.build import version_string

    try:
        module.main(["--version"])
    except SystemExit as exit_code:
        assert exit_code.code == 0
    else:
        raise AssertionError("--version should print and leave")
    assert capsys.readouterr().out.strip() == f"spoider {version_string()}"


def test_a_document_can_be_written_to_a_pipe(tmp_path, capsys):
    """No -o means stdout is the document: the note about what it holds goes to stderr, so a
    pipe carries the document and nothing else."""
    path = tmp_path / "map.spoider"
    document = MindMap(Node("root"))
    document.add_child(document.root.id, "alpha")
    document.save(path)

    try:
        module.main([str(path), "--export", "markdown"])
    except SystemExit as exit_code:
        assert exit_code.code == 0
    else:
        raise AssertionError("an export to stdout should leave")

    captured = capsys.readouterr()
    assert captured.out.startswith("# root"), captured.out
    assert "## alpha" in captured.out
    assert "wrote" not in captured.out, "the note about the file is not part of the document"
    assert "cells" in captured.err, "and what it holds goes to stderr"


def test_a_picture_still_needs_a_file(tmp_path, capsys):
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    try:
        module.main([str(path), "--export", "svg"])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("svg without -o should be refused")
    assert "destination for svg is missing" in capsys.readouterr().err


def test_a_cell_that_is_not_in_the_map_is_refused(tmp_path, capsys):
    """A program launching a map wants a code it can test, not a map in the wrong place."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    for asked in ("nosuchcell", "9.9"):
        try:
            module.main(["--cursor", asked, str(path)])
        except SystemExit as exit_code:
            assert exit_code.code == 2, "the refusal must be visible to a caller"
        else:
            raise AssertionError(f"{asked} should be refused")
        assert "not a cell in this map" in capsys.readouterr().err


def test_a_knob_without_a_verb_is_refused(tmp_path, capsys):
    """`--text` on its own changes nothing: it says what an edit is about."""
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    try:
        module.main(["--text", "hello", str(path)])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("a knob without a verb should be refused")
    assert "to an edit" in capsys.readouterr().err


def test_printing_and_editing_together_are_refused(tmp_path, capsys):
    path = tmp_path / "map.spoider"
    MindMap(Node("root")).save(path)
    try:
        module.main(["--print", "0", "--edit", "0", "--text", "x", str(path)])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("reading and writing at once should be refused")
    assert "not both" in capsys.readouterr().err


# -- the desktop question, before the screen exists ------------------------


class _FakeTTY:
    def isatty(self) -> bool:
        return True


class _FakePipe:
    def isatty(self) -> bool:
        return False


def _launch(monkeypatch, tmp_path: Path, answers: list[str], *, tty: bool = True) -> dict:
    """Run main() as far as the question, without starting the screen."""
    seen: dict = {"installed": 0, "printed": ""}
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setattr(module.sys, "stdin", _FakeTTY() if tty else _FakePipe())
    monkeypatch.setattr(module.SpoiderApp, "run", lambda self, **kwargs: None)
    monkeypatch.setattr(
        module, "install_desktop", lambda: seen.__setitem__("installed", seen["installed"] + 1) or 0
    )
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(replies, ""))
    module.main([str(tmp_path / "map.spoider")])
    return seen


def _config(tmp_path: Path) -> Path:
    return tmp_path / "config" / "spoider" / "spoider.conf"


def test_the_desktop_question_runs_before_the_screen(monkeypatch, tmp_path: Path):
    seen = _launch(monkeypatch, tmp_path, ["n"])
    config = _config(tmp_path)
    assert config.exists(), "the answer needs a file to live in"
    text = config.read_text(encoding="utf-8")
    assert "desktop_asked = true" in text
    assert "editor settings" in text, "written as the template, not a single line"
    assert seen["installed"] == 0


def test_answering_yes_installs_the_desktop_files(monkeypatch, tmp_path: Path):
    seen = _launch(monkeypatch, tmp_path, ["y"])
    assert seen["installed"] == 1


def test_the_question_says_what_it_will_write(capsys, monkeypatch, tmp_path: Path):
    _launch(monkeypatch, tmp_path, ["n"])
    out = capsys.readouterr().out
    for line in (
        str(_config(tmp_path)),
        "spoider.desktop",
        "x-spoider.xml",
    ):
        assert line in out, f"the question should name {line}"


def test_a_pipe_is_not_asked_and_nothing_is_recorded(monkeypatch, tmp_path: Path):
    """A program launching a map gets no question, and the question survives."""
    _launch(monkeypatch, tmp_path, [], tty=False)
    config = _config(tmp_path)
    assert not config.exists() or "desktop_asked = true" not in config.read_text()


def test_a_config_that_holds_the_answer_is_not_asked(monkeypatch, tmp_path: Path):
    config = _config(tmp_path)
    config.parent.mkdir(parents=True)
    config.write_text("desktop_asked = true\n", encoding="utf-8")
    seen = _launch(monkeypatch, tmp_path, [])
    assert seen["installed"] == 0
    # a file with no version in it is as old as it gets, so it is rewritten in this build's shape
    # once; the answer it carries survives the rewrite, and the next start leaves it alone
    text = config.read_text(encoding="utf-8")
    assert "desktop_asked = true" in text
    assert "created_by = " in text
    _launch(monkeypatch, tmp_path, [])
    assert config.read_text(encoding="utf-8") == text


def test_deleting_the_config_brings_the_question_back(monkeypatch, tmp_path: Path):
    entry = tmp_path / "data" / "applications"
    entry.mkdir(parents=True)
    (entry / "spoider.desktop").write_text("[Desktop Entry]\nName=spoider\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    config = _config(tmp_path)
    config.parent.mkdir(parents=True)
    config.write_text("# mine\ndesktop_asked = true\n", encoding="utf-8")

    _launch(monkeypatch, tmp_path, [])
    assert "desktop_asked = true" in config.read_text()

    config.unlink()
    seen = _launch(monkeypatch, tmp_path, ["y"])
    assert seen["installed"] == 1, "the record was deleted, so the question returns"


def test_a_file_that_is_not_a_map_leaves_a_code_behind(monkeypatch, tmp_path: Path):
    """A launcher gets a failure, not a map that quietly turned into an empty buffer."""
    bad = tmp_path / "notes.txt"
    bad.write_text("my notes\n", encoding="utf-8")
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: False)
    app_holder: dict = {}

    def fake_run(self, **kwargs) -> None:
        app_holder["message"] = self.load_error

    monkeypatch.setattr(module.SpoiderApp, "run", fake_run)
    try:
        module.main([str(bad)])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("an unreadable file should end with a failure code")
    assert app_holder["message"] is not None, "and it had a reason to give"


def test_export_writes_an_svg_and_says_what_it_holds(tmp_path: Path, capsys):
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"
    target = tmp_path / "picture.svg"
    with pytest.raises(SystemExit) as done:
        main([str(source), "--export", "svg", "-o", str(target), "--palette", "ink"])
    assert done.value.code == 0
    assert target.read_text(encoding="utf-8").startswith("<?xml")
    assert str(target) in capsys.readouterr().out


def test_export_refuses_names_it_does_not_have(tmp_path: Path, capsys):
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"
    with pytest.raises(SystemExit) as done:
        main([str(source), "--export", "svg", "-o", str(tmp_path / "x.svg"), "--palette", "purple"])
    assert done.value.code == 2
    assert "unknown palette; no palette called purple" in capsys.readouterr().err


def test_a_bare_palette_or_font_asks_which_ones_there_are(tmp_path: Path, capsys):
    """Naming the flag and no value is a question, and the answer is the list of names."""
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"
    for flag, told in (
        ("--palette", ("unknown palette; a --palette needs a name: there is paper, coloured-paper, coloured-ink, ink",)),
        # the palettes are the same four everywhere; the faces differ by machine, so only the
        # sentence and the shipped one are asked for
        ("--font", ("unknown typeface; a --font needs a name: there is ", "dejavu-sans-mono (the default)")),
    ):
        with pytest.raises(SystemExit) as done:
            main([str(source), "--export", "svg", "-o", str(tmp_path / "x.svg"), flag])
        assert done.value.code == 2
        err = capsys.readouterr().err
        assert all(part in err for part in told), err
        assert not (tmp_path / "x.svg").exists(), "and nothing is written"


def test_a_document_refuses_a_bare_palette_or_font_too(tmp_path: Path, capsys):
    """A document has no colours and no face, named or asked for."""
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"
    for flag in ("--palette", "--font"):
        with pytest.raises(SystemExit) as done:
            main([str(source), "--export", "markdown", "-o", str(tmp_path / "x.md"), flag])
        assert done.value.code == 2
        assert f"{flag} flag not allowed for markdown" in capsys.readouterr().err


def test_export_needs_a_map(tmp_path: Path):
    from spoider.app import main

    with pytest.raises(SystemExit) as done:
        main(["--export", "svg", "-o", str(tmp_path / "x.svg")])
    assert done.value.code == 2


def test_the_format_and_the_file_are_two_flags(tmp_path: Path, capsys):
    """`--export` chooses what to write and `-o` where: a second format is a name, not a parser."""
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"

    with pytest.raises(SystemExit) as without_file:
        main([str(source), "--export", "svg"])
    assert without_file.value.code == 2
    assert "destination for svg is missing; name the destination with -o/--output PATH" in capsys.readouterr().err

    with pytest.raises(SystemExit) as without_format:
        main([str(source), "-o", str(tmp_path / "x.svg")])
    assert without_format.value.code == 2
    assert "-o/--output names where a map is written" in capsys.readouterr().err

    with pytest.raises(SystemExit) as unknown:
        main([str(source), "--export", "pdf", "-o", str(tmp_path / "x.svg")])
    assert unknown.value.code == 2
    assert "invalid choice: 'pdf'" in capsys.readouterr().err, "and it says what it takes"


def test_the_formats_on_the_command_line_are_the_ones_the_writer_lists():
    """The parser's choices are `formats.EXPORT_FORMATS`, so a writer cannot be half-added."""
    from spoider import formats

    assert formats.EXPORT_FORMATS == ("svg", "markdown", "text", "mermaid"), "add a format here"
    assert formats.TEXT_FORMATS < set(formats.EXPORT_FORMATS), "and say if it is a document"


def test_force_has_both_spellings(tmp_path: Path, capsys):
    from spoider.app import main

    source = Path(__file__).parent.parent / "src/spoider/data/manual.spoider"
    target = tmp_path / "x.svg"
    target.write_text("something valuable", encoding="utf-8")
    with pytest.raises(SystemExit) as refused:
        main([str(source), "--export", "svg", "-o", str(target)])
    assert refused.value.code == 2
    capsys.readouterr()
    for flag in ("-f", "--force"):
        with pytest.raises(SystemExit) as done:
            main([str(source), "--export", "svg", "-o", str(target), flag])
        assert done.value.code == 0, flag
