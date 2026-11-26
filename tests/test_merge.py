"""What a reload does when two people changed the same map.

Each case is one line of the table in AGENTS: a cell changed on one side, on both, added, deleted,
moved, or a setting. The merge is pure, so these are rules rather than screens.
"""

from __future__ import annotations

from spoider.merge import merge, mind_map_of
from spoider.model import MindMap, Node


def map_of(*names: str) -> MindMap:
    mm = MindMap(Node("root"))
    for name in names:
        mm.add_child(mm.root.id, name)
    return mm


def again(mm: MindMap) -> MindMap:
    """The same map as a second instance would have it: separate objects, same ids and text."""
    return mind_map_of(mm.to_dict())


def texts(mm: MindMap) -> list[str]:
    return [child.text for child in mm.root.children]


def test_a_cell_only_the_file_changed_comes_from_the_file():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    theirs.find(theirs.root.children[0].id).text = "alpha, edited on disk"

    result = merge(base, ours, theirs)
    merged = mind_map_of(result.document)

    assert texts(merged) == ["alpha, edited on disk", "beta"]
    assert result.conflicts == ()
    assert result.taken == (theirs.root.children[0].id,)


def test_a_cell_only_the_buffer_changed_stays_ours():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    ours.find(ours.root.children[1].id).text = "beta, edited here"

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert texts(merged) == ["alpha", "beta, edited here"]


def test_both_sides_changed_one_cell_differently_and_ours_is_kept():
    """The rule from the design: ours stays in the buffer, and the fact that both moved is said."""
    base = map_of("alpha")
    ours = again(base)
    theirs = again(base)
    cell = ours.root.children[0].id
    ours.find(cell).text = "mine"
    theirs.find(cell).text = "theirs"

    result = merge(base, ours, theirs)

    assert texts(mind_map_of(result.document)) == ["mine"]
    assert result.conflicts == (cell,)


def test_both_sides_made_the_same_change_and_there_is_nothing_to_say():
    base = map_of("alpha")
    ours = again(base)
    theirs = again(base)
    cell = ours.root.children[0].id
    ours.find(cell).text = "same"
    theirs.find(cell).text = "same"

    result = merge(base, ours, theirs)

    assert texts(mind_map_of(result.document)) == ["same"]
    assert result.conflicts == ()


def test_a_cell_the_file_added_arrives_where_it_stands_there():
    base = map_of("alpha", "beta", "gamma")
    ours = again(base)
    theirs = again(base)
    alpha, _, gamma = [child.id for child in theirs.root.children]
    theirs.add_child(alpha, "inside alpha")

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert texts(merged) == ["alpha", "beta", "gamma"]
    assert [child.text for child in merged.find(alpha).children] == ["inside alpha"]
    assert merge(base, ours, theirs).added == 1
    del gamma


def test_each_side_adding_a_cell_keeps_both():
    """Ids are random, so two instances adding at once is not a collision."""
    base = map_of("alpha")
    ours = again(base)
    theirs = again(base)
    ours.add_child(ours.root.id, "from the buffer")
    theirs.add_child(theirs.root.id, "from the file")

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert sorted(texts(merged)) == ["alpha", "from the buffer", "from the file"]


def test_a_cell_the_file_deleted_goes_unless_the_buffer_touched_it():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    gone = theirs.root.children[0].id
    theirs.root.children.remove(theirs.find(gone))

    result = merge(base, ours, theirs)
    merged = mind_map_of(result.document)

    assert texts(merged) == ["beta"]
    assert result.dropped == 1
    assert result.conflicts == ()


def test_a_cell_the_file_deleted_and_the_buffer_changed_stays_and_is_a_conflict():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    cell = ours.root.children[0].id
    ours.find(cell).text = "kept here"
    theirs.root.children.remove(theirs.find(cell))

    result = merge(base, ours, theirs)

    assert texts(mind_map_of(result.document)) == ["kept here", "beta"]
    assert result.conflicts == (cell,)


def test_a_cell_the_buffer_deleted_and_the_file_changed_stays_deleted():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    cell = ours.root.children[0].id
    ours.root.children.remove(ours.find(cell))
    theirs.find(cell).text = "changed there"

    result = merge(base, ours, theirs)

    assert texts(mind_map_of(result.document)) == ["beta"]
    assert result.conflicts == (cell,)


def test_the_buffers_order_leads_and_the_files_new_cell_keeps_its_place():
    base = map_of("one", "two", "three")
    ours = again(base)
    theirs = again(base)
    one, two, three = [child.id for child in ours.root.children]
    ours.root.children = [ours.find(three), ours.find(one), ours.find(two)]
    theirs.add_child(one, "added after one")

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert texts(merged) == ["three", "one", "two"]
    assert [child.text for child in merged.find(one).children] == ["added after one"]


def test_settings_merge_field_by_field():
    base = map_of("alpha")
    ours = again(base)
    theirs = again(base)
    ours.spacing = 3
    theirs.layout = "column"

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert merged.spacing == 3, "the buffer moved the spacing"
    assert merged.layout == "column", "the file moved the shape"


def test_the_cut_stack_merges_as_a_list_of_entries():
    base = map_of("alpha")
    ours = again(base)
    theirs = again(base)
    theirs.cut_stack.append(Node("cut in the file"))
    ours.cut_stack.append(Node("cut in the buffer"))

    merged = mind_map_of(merge(base, ours, theirs).document)

    assert sorted(entry.text for entry in merged.cut_stack) == ["cut in the buffer", "cut in the file"]


def test_a_merge_with_an_unchanged_file_changes_nothing():
    base = map_of("alpha", "beta")
    ours = again(base)
    ours.find(ours.root.children[0].id).text = "edited here"

    result = merge(base, ours, base)

    assert result.document == ours.to_dict()
    assert result.conflicts == () and result.taken == ()


def test_a_merge_of_an_untouched_buffer_is_the_file():
    base = map_of("alpha", "beta")
    ours = again(base)
    theirs = again(base)
    theirs.find(theirs.root.children[0].id).text = "from the file"

    assert merge(base, ours, theirs).document == theirs.to_dict()
