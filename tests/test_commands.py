"""The verbs that work on a map without opening it: naming a cell, printing it, changing it.

Everything goes through the model, so what these tests check is both the change and what the
change leaves alone: the presentation state a hand-written file would lose.
"""

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from spoider import app as module
from spoider import claims
from spoider.addressing import find
from spoider.commands import (
    CommandError,
    add_child,
    add_to_cut_stack,
    document,
    edit,
    flag_collapsed,
    flag_justify,
    locked,
)
from spoider.model import MindMap, Node


def run_cli(argv: list[str]) -> None:
    """`main` leaves the process when a verb is done; a zero exit is the verb working."""
    try:
        module.main(argv)
    except SystemExit as done:
        if done.code not in (0, None):
            raise


def a_map(tmp_path: Path) -> tuple[Path, MindMap]:
    mm = MindMap(Node("root"), layout="column", colours="family", marks=("one", "two"))
    mm.add_child(mm.root.id, "alpha")
    path = tmp_path / "map.spoider"
    mm.save(path)
    return path, mm


# -- naming a cell ---------------------------------------------------------


def test_a_cell_is_named_by_address_or_by_id(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]

    assert find(mm, "1")[0] is alpha
    assert find(mm, "0")[0] is mm.root
    assert find(mm, alpha.id)[0] is alpha
    assert find(mm, "9.9") is None
    assert find(mm, "nosuchcell") is None


def test_a_cell_on_the_stack_is_named_too(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    entry = Node("parked", children=[Node("inside")])
    mm.push_cut([entry])

    assert find(mm, "s1")[0] is entry
    assert find(mm, "s1.1")[0] is entry.children[0]
    assert find(mm, entry.children[0].id) == (entry.children[0], True), "by id, and it is on the stack"


def test_a_twelve_digit_id_is_not_mistaken_for_an_address(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    counted = Node("countable", id="123456789012")
    mm.insert(mm.root, counted)

    assert find(mm, "123456789012") == (counted, False)


# -- printing a map --------------------------------------------------------


def test_the_whole_map_is_a_tree_with_the_stack_beside_it(tmp_path: Path):
    """`--print` with no cell is the document: every cell, its children, and what is parked."""
    _path, mm = a_map(tmp_path)
    parked = Node("parked", mark="*")
    mm.push_cut([parked])

    told = document(mm)

    assert told["path"] == "0"
    assert told["id"] == mm.root.id
    assert told["text"] == "root"
    assert [child["id"] for child in told["children"]] == [mm.root.children[0].id]
    assert told["children"][0]["children"] == [], "a leaf says it has none"
    assert "mark" not in told, "a field is there when it is set, and absent when it is not"
    assert told["stack"] == [
        {"id": parked.id, "text": "parked", "mark": "*", "children": []}
    ]


def test_the_whole_map_says_stack_even_when_nothing_is_parked(tmp_path: Path):
    """The key is what tells a document print from a cell print, the way `children` does."""
    _path, mm = a_map(tmp_path)

    told = document(mm)

    assert told["stack"] == []
    assert "stack" not in document(mm, "1")


def test_a_named_cell_is_that_subtree_and_says_where_it_sits(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    first = mm.root.children[0]
    told = document(mm, "1")

    assert told["path"] == "1"
    assert told["id"] == first.id
    assert told["children"] == [], "the cell and what hangs off it, not its siblings"


def test_a_cell_on_the_stack_prints_itself_and_not_the_stack(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    parked = Node("parked", mark="*")
    mm.push_cut([parked])
    told = document(mm, "s1")

    assert told["path"] == "s1"
    assert told["mark"] == "*"
    assert "stack" not in told, "the stack is the map's, and this is one cell of it"


def test_a_fold_does_not_change_what_is_printed(tmp_path: Path):
    """A folded cell prints like an open one: the fold is what the reader sees, not what it says."""
    _path, mm = a_map(tmp_path)
    first = mm.root.children[0]
    add_child(mm, "1", text="hidden by the fold")
    open_print = document(mm)

    first.collapsed = True
    folded_print = document(mm)

    assert folded_print == open_print
    assert folded_print["children"][0]["children"] == [
        {"id": first.children[0].id, "text": "hidden by the fold", "children": []}
    ]


def test_children_keep_the_order_the_map_shows(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    add_child(mm, "1", text="second")
    third = add_child(mm, "1", text="third")

    told = document(mm, "1")
    assert [child["text"] for child in told["children"]] == ["second", "third"]
    assert [child["id"] for child in told["children"]] == [
        child.id for child in mm.root.children[0].children
    ]
    assert told["children"][-1]["id"] == third.id


def test_a_cell_that_is_not_there_is_a_sentence_not_a_crash(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    with pytest.raises(CommandError, match="no cell at"):
        document(mm, "9.9")


# -- adding cells ----------------------------------------------------------


def test_a_new_child_goes_last_and_takes_the_defaults(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    made = add_child(mm, "1")

    assert mm.root.children[0].children[-1] is made
    assert made.text == ""
    assert made.mark is None
    assert made.collapsed is False
    assert document(mm, made.id)["path"] == "1.1"


def test_a_new_child_takes_what_was_asked_for(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    made = add_child(mm, "0", set_id="abc123abc123", text="named", mark="!", collapsed="1")

    assert made.id == "abc123abc123"
    assert made.text == "named"
    assert made.mark == "!"
    assert made.collapsed is True
    assert document(mm, "2")["id"] == "abc123abc123"


def test_a_child_can_go_under_a_cell_on_the_stack(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    entry = Node("parked")
    mm.push_cut([entry])
    made = add_child(mm, "s1", text="inside")

    assert entry.children == [made]
    assert document(mm, "s1.1")["path"] == "s1.1"


def test_an_id_that_is_taken_is_refused(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    taken = mm.root.children[0].id
    with pytest.raises(CommandError, match="already has a cell"):
        add_child(mm, "0", set_id=taken)


def test_an_id_that_is_empty_or_spaced_is_refused(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    for bad in ("", "  ", "with space"):
        with pytest.raises(CommandError):
            add_child(mm, "0", set_id=bad)


def test_a_new_cut_goes_on_top_of_the_stack_and_not_into_the_map(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    older = Node("older")
    mm.push_cut([older])
    made = add_to_cut_stack(mm, text="newest", mark="?")

    assert mm.cut_stack[-1] is made
    assert document(mm, "s1")["id"] == made.id
    assert document(mm, "s2")["id"] == older.id
    assert mm.find(made.id) is None, "a cut is not a cell of the map"


# -- changing a cell -------------------------------------------------------


def test_editing_keeps_what_was_not_named(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    alpha.mark = "one"
    alpha.collapsed = True

    edit(mm, alpha.id, text="renamed")

    assert alpha.text == "renamed"
    assert alpha.mark == "one"
    assert alpha.collapsed is True


def test_an_empty_text_or_mark_clears_the_field(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    alpha.mark = "one"

    edit(mm, "1", text="", mark="")

    assert alpha.text == ""
    assert alpha.mark is None


def test_editing_can_fold_and_unfold(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]

    edit(mm, "1", collapsed="true")
    assert alpha.collapsed is True
    edit(mm, "1", collapsed="0")
    assert alpha.collapsed is False


def test_editing_a_cell_that_is_not_there_is_a_sentence(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    with pytest.raises(CommandError, match="no cell at"):
        edit(mm, "7.7", text="nowhere")


# -- the two flags that take words ----------------------------------------


def test_collapsed_takes_the_two_ways_it_is_written():
    assert flag_collapsed("true") is True
    assert flag_collapsed("1") is True
    assert flag_collapsed("FALSE") is False
    assert flag_collapsed("0") is False
    with pytest.raises(CommandError, match="true or false"):
        flag_collapsed("maybe")


def test_justify_takes_a_width_the_editor_would_offer():
    assert flag_justify("60") == 60
    assert flag_justify("10") == 10
    assert flag_justify("400") == 400
    for bad in ("0", "9", "401", "4001", "wide", "none", ""):
        with pytest.raises(CommandError, match="10 to 400"):
            flag_justify(bad)


# -- and through the command line -----------------------------------------


def test_print_writes_one_cell_as_json(tmp_path: Path, capsys):
    path, mm = a_map(tmp_path)
    run_cli([str(path), "--print", "1"])

    told = json.loads(capsys.readouterr().out)
    assert told["id"] == mm.root.children[0].id
    assert told["path"] == "1"
    assert list(told) == ["path", "id", "text", "children"]


def test_print_joins_the_line_breaks_a_cell_was_drawn_with(tmp_path: Path):
    """A wrap is where the width ran out, not a break the writer asked for: a script wants words."""
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    alpha.text = "the keys in there colored exactly\nlike the keys in the footer"
    beta = mm.add_child(alpha.id, "one paragraph\n\nand then another")
    mm.add_child(beta.id, "  a space-led line\n   and another  ")
    mm.save(path)

    told = document(mm)
    alpha_out, beta_out = told["children"][0], told["children"][0]["children"][0]

    assert alpha_out["text"] == "the keys in there colored exactly like the keys in the footer"
    assert beta_out["text"] == "one paragraph\n\nand then another"
    assert beta_out["children"][0]["text"] == "a space-led line and another"


def test_a_run_of_breaks_is_one_paragraph_break(tmp_path: Path):
    """Three line breaks are one break between paragraphs: the extra rows never meant more."""
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    alpha.text = "first\n\n\nsecond\n \nthird"

    assert document(mm)["children"][0]["text"] == "first\n\nsecond\n\nthird"


def test_printing_a_map_leaves_its_line_breaks_where_they_were(tmp_path: Path, capsys):
    """The print reads a cell's text as prose; the file keeps the breaks the width wrote."""
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    alpha.text = "wrapped by a narrow window\nand this line follows it"
    mm.save(path)

    run_cli([str(path), "--print", "0"])
    told = json.loads(capsys.readouterr().out)
    assert told["children"][0]["text"] == "wrapped by a narrow window and this line follows it"

    assert MindMap.load(path).root.children[0].text == alpha.text, "the file is untouched"


def test_print_with_no_cell_writes_the_whole_map(tmp_path: Path, capsys):
    """The verb a script opens with: one call, the document, indented so a diff reads it."""
    path, mm = a_map(tmp_path)
    parked = Node("parked")
    mm.push_cut([parked])
    mm.save(path)

    run_cli([str(path), "--print"])
    out = capsys.readouterr().out

    told = json.loads(out)
    assert told["id"] == mm.root.id
    assert told["stack"] == [{"id": parked.id, "text": "parked", "children": []}]
    assert out.startswith("{\n  \"path\"") and out.endswith("\n"), "indented, one per line"


def test_an_edit_prints_the_id_it_touched_and_keeps_the_rest_of_the_file(tmp_path: Path, capsys):
    path, mm = a_map(tmp_path)
    mm.cursor = mm.root.children[0].id
    mm.save(path)

    run_cli([str(path), "--add-child-to", "0", "--text", "written by a script"])
    made = capsys.readouterr().out.strip()
    assert len(made) == 12

    again = MindMap.load(path)
    assert again.layout == "column"
    assert again.colours == "family"
    assert list(again.marks) == ["one", "two"]
    assert again.cursor == mm.root.children[0].id
    assert again.justify is None, "a cell is not the document"
    assert again.root.children[-1].id == made


def test_justify_reflows_the_text_the_cell_is_given(tmp_path: Path):
    path, _mm = a_map(tmp_path)
    words = "one two three four five six seven eight nine ten eleven twelve"

    run_cli([str(path), "--add-child-to", "0", "--text", words, "--justify", "20"])
    made = MindMap.load(path).root.children[-1]

    assert "\n" in made.text, "the width came as line breaks"
    assert max(len(line) for line in made.text.splitlines()) <= 20
    assert made.text.replace("\n", " ") == words, "the words are kept, only the breaks move"


def test_justify_rewraps_text_that_is_already_there(tmp_path: Path):
    path, _mm = a_map(tmp_path)
    loaded = MindMap.load(path)
    loaded.root.children[0].text = "alpha beta gamma delta epsilon zeta"
    loaded.justify = 42
    loaded.save(path)

    run_cli([str(path), "--edit", "1", "--justify", "12"])
    after = MindMap.load(path)

    assert after.root.children[0].text.splitlines()[0] == "alpha beta"
    assert after.justify == 42, "the map's own width is nobody's business here"


def test_a_width_outside_the_range_is_refused(tmp_path: Path, capsys):
    path, _mm = a_map(tmp_path)
    try:
        module.main([str(path), "--edit", "1", "--justify", "500"])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("a width the editor would never offer should be refused")
    assert "10 to 400" in capsys.readouterr().err


def test_a_map_that_is_not_there_is_a_sentence_and_a_code(tmp_path: Path, capsys):
    with pytest.raises(SystemExit) as gone:
        module.main([str(tmp_path / "missing.spoider"), "--print", "0"])
    assert gone.value.code == 2
    assert "cannot read" in capsys.readouterr().err


# -- the lock another instance writes into the file -----------------------


def _claimed(tmp_path: Path, node_id: str) -> tuple[Path, MindMap]:
    path, mm = a_map(tmp_path)
    mm.editing = {"elsewhere:4242:1795717962": {"cell": node_id, "at": 1795717966}}
    mm.save(path)
    return path, MindMap.load(path)


def test_editing_a_locked_cell_is_refused(tmp_path: Path):
    path, mm = _claimed(tmp_path, "000000000000")
    alpha = mm.root.children[0]
    claims.write(path, "elsewhere:4242:1795717962", alpha.id)
    loaded = MindMap.load(path)

    with pytest.raises(CommandError, match=f"locked cell; {alpha.id} is open in another instance"):
        edit(loaded, alpha.id, path=path, text="under their hands")

    assert MindMap.load(path).root.children[0].text == "alpha", "nothing was written"


def test_a_child_can_be_added_under_a_locked_cell(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    mm.editing = {"elsewhere:4242:1795717962": {"cell": alpha.id, "at": time.time()}}
    mm.save(path)

    run_cli([str(path), "--add-child-to", alpha.id, "--text", "while they type"])

    loaded = MindMap.load(path)
    assert loaded.root.children[0].children[-1].text == "while they type"


def test_reading_a_locked_cell_is_allowed(tmp_path: Path, capsys):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    mm.editing = {"elsewhere:4242:1795717962": {"cell": alpha.id, "at": time.time()}}
    mm.save(path)

    run_cli([str(path), "--print", alpha.id])

    assert json.loads(capsys.readouterr().out)["text"] == "alpha"


def test_a_lock_on_one_cell_does_not_refuse_another(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    mm.editing = {"elsewhere:4242:1795717962": {"cell": alpha.id, "at": time.time()}}
    mm.save(path)

    loaded = MindMap.load(path)
    edit(loaded, "0", text="the root is nobody's")
    loaded.save(path)

    assert MindMap.load(path).root.text == "the root is nobody's"


def test_the_refusal_says_which_cell_and_whose(tmp_path: Path, capsys):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    claims.write(path, "elsewhere:4242:1795717962", alpha.id)

    try:
        module.main([str(path), "--edit", alpha.id, "--text", "x"])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("a locked cell should be refused")

    said = capsys.readouterr().err
    assert f"locked cell; {alpha.id} is open in another instance" in said
    assert "4242" not in said, "the pid is nobody's business"


# -- the file moving under a verb -----------------------------------------


def test_a_file_that_changed_meanwhile_is_not_written_over(tmp_path: Path, capsys, monkeypatch):
    """Two scripts on one map: the second must not bury what the first just wrote."""
    path, _mm = a_map(tmp_path)
    real_load = MindMap.load.__func__

    def load_then_another_writes(cls, target, marks=None):
        document = real_load(cls, target, marks)
        other = real_load(cls, target, marks)
        other.root.children[0].text = "written by the other script"
        other.save(target)
        return document

    monkeypatch.setattr(MindMap, "load", classmethod(load_then_another_writes))
    try:
        module.main([str(path), "--edit", "1", "--text", "ours"])
    except SystemExit as exit_code:
        assert exit_code.code == 2
    else:
        raise AssertionError("a file that moved should not be written over")
    assert "changed while this was being written" in capsys.readouterr().err
    monkeypatch.undo()
    assert MindMap.load(path).root.children[0].text == "written by the other script"


def test_a_lock_from_a_dead_instance_does_not_lock_the_cell(tmp_path):
    """A crashed editor used to lock its cell against every script until an editor saved again."""
    path, mm = a_map(tmp_path)
    cell = mm.root.children[0]
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()

    # a lock from a process that has exited, on this host: nobody's
    claims.write(path, f"{socket.gethostname()}:{gone.pid}:1", cell.id)
    assert locked(path, cell.id) is False

    # and one from a process that is running: somebody's
    from spoider.app import INSTANCE

    claims.write(path, INSTANCE, cell.id)
    assert locked(path, cell.id) is True

    # a lock from another machine is never called dead here
    claims.write(path, "elsewhere:1:1", cell.id)
    assert locked(path, cell.id) is True


def test_a_leading_zero_names_the_cell_the_plain_address_names(tmp_path):
    """`0.1.1` and `1.1` are one cell: the zero is the root, and the path leaves it either way."""
    from spoider.commands import one_cell
    from spoider.model import MindMap, Node

    mm = MindMap(Node("root"))
    one = mm.add_child(mm.root.id, "one")
    two = mm.add_child(one.id, "two")

    plain = document(mm, one_cell(mm, "1.1")[0].id)
    written = document(mm, one_cell(mm, "0.1.1")[0].id)
    assert plain == written
    assert plain["text"] == "two"
    assert two.id == plain["id"]
