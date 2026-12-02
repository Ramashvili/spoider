"""The pointer: what a press lands on, and what a press does once it lands."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual import events

from spoider.app import SpoiderApp
from spoider.layout import compute_with, gaps_for
from spoider.model import MindMap, Node
from spoider.widgets import MindMapView


@pytest.fixture
def app(tmp_path: Path) -> SpoiderApp:
    return SpoiderApp(tmp_path / "map.json", demo=False, config_path=tmp_path / "c.conf")


def a_branch(app: SpoiderApp) -> tuple[Node, Node, Node, Node]:
    """root → A → a1, a2, and root → B."""
    branch = app.mm.add_child(app.mm.root.id, "A")
    first = app.mm.add_child(branch.id, "a1")
    second = app.mm.add_child(branch.id, "a2")
    other = app.mm.add_child(app.mm.root.id, "B")
    app.view.refresh_map()
    return branch, first, second, other


def test_a_point_on_the_seam_belongs_to_the_cell_drawn_over_it():
    """Boxes keep their edges inside themselves, so neighbours claim the row between them."""
    document = MindMap(Node("root"))
    parent = document.add_child(document.root.id, "A")
    child = document.add_child(parent.id, "a1")
    gaps = gaps_for(document.spacing)
    layout = compute_with(document.root, gaps)

    parent_box, child_box = layout.box(parent.id), layout.box(child.id)
    assert parent_box is not None and child_box is not None
    seam = (child_box.cx, parent_box.bottom)
    assert parent_box.y <= seam[1] <= parent_box.bottom
    assert child_box.y <= seam[1] <= child_box.bottom, "both boxes hold the point"

    assert layout.hit(*seam) == child.id, "the deeper cell is the one drawn over the other"


def test_a_point_outside_every_box_is_no_cell():
    document = MindMap(Node("root"))
    gaps = gaps_for(document.spacing)
    layout = compute_with(document.root, gaps)

    assert layout.hit(-50, -50) is None
    assert layout.hit(layout.width + 50, layout.height + 50) is None


async def test_a_click_moves_the_cursor_to_the_cell_under_it(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        app.select(other.id)
        await pilot.pause()

        point = app.query_one(MindMapView).point_of(first.id)
        assert point is not None
        await pilot.click(MindMapView, offset=point)
        await pilot.pause()

        assert app.selected == first.id
        assert app.selected_ids == [first.id], "one cell, as a key would have left it"


async def test_ctrl_click_picks_cells_wherever_they_are(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)

        await pilot.click(MindMapView, offset=view.point_of(first.id))
        await pilot.pause()
        await pilot.click(MindMapView, offset=view.point_of(other.id), control=True)
        await pilot.pause()

        assert app.picks == {first.id, other.id}, "the press added to what was on screen"
        assert app.selected == other.id, "the caret went with the cell just picked"
        assert app.selected_ids == [first.id, other.id], "in the order the map draws them"

        await pilot.click(MindMapView, offset=view.point_of(branch.id), control=True)
        await pilot.pause()
        assert app.selected_ids == [branch.id, first.id, other.id]

        await pilot.click(MindMapView, offset=view.point_of(other.id), control=True)
        await pilot.pause()
        assert app.selected_ids == [branch.id, first.id], "a second press takes it out again"


async def test_the_root_is_never_picked(app: SpoiderApp):
    """It is the map: it cannot be moved or cut, so it is not something a selection may hold."""
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.query_one(MindMapView)

        await pilot.click(MindMapView, offset=view.point_of(app.mm.root.id), control=True)
        await pilot.pause()

        assert app.picks == set()
        assert app.selected_ids == [app.mm.root.id]


async def test_a_second_click_on_the_same_cell_opens_it(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        point = app.query_one(MindMapView).point_of(first.id)
        assert point is not None

        await pilot.click(MindMapView, offset=point)
        await pilot.pause()
        assert app.mode == "keys"

        await pilot.click(MindMapView, offset=point)
        await pilot.pause()

        assert app.editing, "the second press opens the cell"


async def test_a_click_where_the_map_is_empty_lets_go_of_the_selection(app: SpoiderApp):
    """A click away is how a reader says they are done with a set picked by hand."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, _other = a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        await pilot.click(MindMapView, offset=view.point_of(first.id))
        await pilot.click(MindMapView, offset=view.point_of(branch.id), control=True)
        await pilot.pause()
        assert app.picks

        await pilot.click(MindMapView, offset=(0, 0))
        await pilot.pause()

        assert app.picks == set(), "the set is let go"
        assert app.selected == branch.id, "and the cursor stays where it was"


async def test_the_wheel_moves_the_picture_under_a_still_caret(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.select(first.id)
        await pilot.pause()
        view = app.query_one(MindMapView)
        before = view.point_of(first.id)

        await pilot.click(MindMapView, offset=(1, 1))  # a click on empty ground: nothing moves
        view.post_message(
            events.MouseScrollDown(
                widget=view,
                x=1,
                y=1,
                delta_x=0,
                delta_y=1,
                button=0,
                shift=False,
                meta=False,
                ctrl=False,
            )
        )
        await pilot.pause()

        assert view.point_of(first.id) != before, "the cell moved on the screen"
        assert app.selected == first.id, "and the cursor stayed where it was"


async def test_a_key_puts_the_picture_back_in_the_middle(app: SpoiderApp):
    """A key says where the reader wants to be; a pan is the reader steering something else."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.select(first.id)
        await pilot.pause()
        view = app.query_one(MindMapView)
        view.pan_by(0, 5)
        await pilot.pause()
        assert view._pan_y == 5

        await pilot.press("down")
        await pilot.pause()

        assert view._pan_y == 0, "the keyboard put the caret back in the middle"


def test_a_branch_moves_under_another_cell():
    document = MindMap(Node("root"))
    a = document.add_child(document.root.id, "A")
    moved = document.add_child(a.id, "a1")
    b = document.add_child(document.root.id, "B")

    assert document.reparent([moved.id], b.id) == [moved.id]
    assert document.parent(moved.id).id == b.id
    assert [child.id for child in b.children] == [moved.id]
    assert a.children == [], "it left the branch it hung from"


def test_a_cell_cannot_go_inside_itself_or_its_own_branch():
    document = MindMap(Node("root"))
    a = document.add_child(document.root.id, "A")
    deep = document.add_child(a.id, "a1")

    assert document.movable_under([a.id], a.id) == [], "onto itself"
    assert document.movable_under([a.id], deep.id) == [], "into its own subtree"
    assert document.movable_under([document.root.id], a.id) == [], "the root stays where it is"
    assert document.reparent([a.id], deep.id) == []
    assert document.parent(a.id).id == document.root.id, "nothing moved"


def test_a_set_delivers_the_cells_that_can_go():
    """A drag that carried three cells and landed on one of them still moves the other two."""
    document = MindMap(Node("root"))
    a = document.add_child(document.root.id, "A")
    first = document.add_child(a.id, "a1")
    second = document.add_child(a.id, "a2")

    assert document.movable_under([first.id, a.id, second.id], a.id) == [first.id, second.id]


async def test_a_drag_can_put_the_selection_under_another_cell(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, other = a_branch(app)
        app.select(first.id)
        await pilot.pause()

        app.move_under(other.id)
        await pilot.pause()

        assert app.mm.parent(first.id).id == other.id
        assert app.selected_ids == [first.id], "what moved stays picked"
        assert app.dirty, "a move is a change the file has not got"

        await pilot.press("ctrl+z")
        await pilot.pause()
        assert app.mm.parent(first.id).id == branch.id, "and it can be undone"


def a_press(view: MindMapView, x: int, y: int, **held) -> events.MouseDown:
    return events.MouseDown(
        widget=view, x=x, y=y, delta_x=0, delta_y=0, button=1,
        shift=False, meta=False, ctrl=False, **held,
    )


def a_move(view: MindMapView, x: int, y: int, button: int = 1, **held) -> events.MouseMove:
    return events.MouseMove(
        widget=view, x=x, y=y, delta_x=0, delta_y=0, button=button,
        shift=False, meta=False, ctrl=False, **held,
    )


def a_release(view: MindMapView, x: int, y: int, button: int = 1, **held) -> events.MouseUp:
    return events.MouseUp(
        widget=view, x=x, y=y, delta_x=0, delta_y=0, button=button,
        shift=False, meta=False, ctrl=False, **held,
    )


async def test_a_drag_from_a_cell_carries_the_selection_to_where_it_lands(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        start, landing = view.point_of(first.id), view.point_of(other.id)
        assert start is not None and landing is not None

        await view.on_mouse_down(a_press(view, *start))
        await pilot.pause()
        view.on_mouse_move(a_move(view, *landing))
        view.on_mouse_up(a_release(view, *landing))
        await pilot.pause()

        assert app.mm.parent(first.id).id == other.id


async def test_a_drag_from_empty_ground_does_nothing(app: SpoiderApp):
    """The left button carries cells: with no cell under it a drag has nothing to do."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        view = app.query_one(MindMapView)
        before = app.mm.parent(first.id).id

        await view.on_mouse_down(a_press(view, 0, 0))
        view.on_mouse_move(a_move(view, 0, 6))
        view.on_mouse_up(a_release(view, 0, 6))
        await pilot.pause()

        assert view._pan_x == 0 and view._pan_y == 0, "the picture stayed where it was"
        assert app.mm.parent(first.id).id == before, "and nothing was carried"


async def test_a_press_that_does_not_travel_is_still_a_click(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        start = view.point_of(other.id)
        assert start is not None
        app.select(first.id)
        await pilot.pause()

        await view.on_mouse_down(a_press(view, *start))
        view.on_mouse_move(a_move(view, start[0] + 1, start[1]))
        view.on_mouse_up(a_release(view, start[0] + 1, start[1]))
        await pilot.pause()

        assert app.selected == other.id, "the click landed"
        assert app.mm.parent(other.id).id == app.mm.root.id, "and nothing moved"


async def test_a_drag_carries_every_cell_picked_by_hand(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, second, other = a_branch(app)
        view = app.query_one(MindMapView)
        places = {name: view.point_of(node_id) for name, node_id in
                  (("first", first.id), ("second", second.id), ("other", other.id))}

        await pilot.click(MindMapView, offset=places["first"])
        await pilot.click(MindMapView, offset=places["second"], control=True)
        await pilot.pause()
        assert app.selected_ids == [first.id, second.id]

        await view.on_mouse_down(a_press(view, *places["first"]))
        await pilot.pause()
        assert app.selected_ids == [first.id, second.id], "the press kept the set it found"

        view.on_mouse_move(a_move(view, *places["other"]))
        view.on_mouse_up(a_release(view, *places["other"]))
        await pilot.pause()

        assert app.mm.parent(first.id).id == other.id
        assert app.mm.parent(second.id).id == other.id
        assert [child.id for child in app.mm.find(other.id).children] == [first.id, second.id]


async def test_a_grab_moves_the_picture_with_the_hand_in_both_axes(app: SpoiderApp):
    """With autoscroll off the middle button holds the picture: six cells right is six right."""
    async with app.run_test(size=(60, 20)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.config.middle_button_autoscroll = False
        view = app.query_one(MindMapView)
        before = view.point_of(first.id)
        assert before is not None

        await view.on_mouse_down(middle_press_at(view, 10, 6))
        view.on_mouse_move(a_move(view, 16, 9, button=2))
        view.on_mouse_up(a_release(view, 16, 9, button=2))
        await pilot.pause()

        after = view.point_of(first.id)
        assert after is not None
        assert after[0] - before[0] == 6, "right is right"
        assert after[1] - before[1] == 3, "down is down"


async def test_a_wheel_notch_down_reads_further_down(app: SpoiderApp):
    """The view follows the wheel, which means the picture goes the other way."""
    async with app.run_test(size=(60, 20)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        view = app.query_one(MindMapView)
        before = view.point_of(first.id)
        assert before is not None

        view.post_message(
            events.MouseScrollDown(
                widget=view, x=1, y=1, delta_x=0, delta_y=1,
                button=0, shift=False, meta=False, ctrl=False,
            )
        )
        await pilot.pause()

        after = view.point_of(first.id)
        assert after is not None
        assert after[1] < before[1], "the picture moved up, so what was below is on the screen"


async def test_a_press_in_the_stack_moves_the_stack_cursor(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.select(first.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()  # the stack panel, with the cut branch in it
        await pilot.pause()
        assert app.stack_open

        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        left, top = view._panel_origin(panel, *view.size)
        box = panel.box(first.id)
        assert box is not None
        await pilot.click(MindMapView, offset=(left + box.cx, top + box.cy))
        await pilot.pause()

        assert app.selected == first.id, "the press landed on the entry"


async def test_a_press_on_the_map_is_ignored_while_the_stack_is_open(app: SpoiderApp):
    """The reader is in the stack until it shuts, so the map beside it does not answer."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, second, _other = a_branch(app)
        app.select(first.id)
        await pilot.pause()
        app.action_cut()
        app.action_toggle_stack()
        await pilot.pause()
        assert app.stack_open
        app.select(first.id)
        await pilot.pause()

        view = app.query_one(MindMapView)
        point = view.point_of(second.id)
        assert point is not None
        await pilot.click(MindMapView, offset=point)
        await pilot.pause()

        assert app.selected == first.id, "the map did not take the press"


def a_span(bar, key: str) -> tuple[int, int, int]:
    """Where the entry for a key sits: (row, first column, last column)."""
    for row, first, last, chunk in bar._spans:
        if getattr(chunk, "key", "") == key:
            return row, first, last
    raise AssertionError(f"no entry for {key} in {[getattr(c, 'key', '') for *_, c in bar._spans]}")


async def test_a_press_on_the_bar_presses_the_key_it_shows(app: SpoiderApp):
    async with app.run_test(size=(120, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        from spoider.chrome import FooterBar

        bar = app.query_one(FooterBar)
        bar.refresh()
        await pilot.pause()
        row, first, last = a_span(bar, "e")

        await pilot.click(FooterBar, offset=((first + last) // 2, row))
        await pilot.pause()

        assert app.editing, "the press on `e edit` opened the cell"


async def test_a_press_on_the_pinned_cluster_opens_what_it_names(app: SpoiderApp):
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause()
        from spoider.chrome import FooterBar

        bar = app.query_one(FooterBar)
        bar.refresh()
        await pilot.pause()
        row, first, last = a_span(bar, "question_mark")

        await pilot.click(FooterBar, offset=((first + last) // 2, row))
        await pilot.pause()

        assert app.mode == "help", "the press asked for the help"


async def test_a_drag_lights_the_cell_it_would_drop_on(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        start, landing = view.point_of(first.id), view.point_of(other.id)

        await view.on_mouse_down(a_press(view, *start))
        await pilot.pause()
        view.on_mouse_move(a_move(view, *landing))
        await pilot.pause()

        assert view.hold.drop == other.id, "the place it would land on is lit"
        assert app.selected_ids == [first.id], "and nothing has moved yet"

        view.on_mouse_up(a_release(view, *landing))
        await pilot.pause()
        assert view.hold.drop is None
        assert app.mm.parent(first.id).id == other.id


def stack_ready(app: SpoiderApp, node_id: str) -> None:
    """Cut a cell so the stack has something in it, and open the panel."""
    app.select(node_id)
    app.action_cut()
    app.action_toggle_stack()


def a_tall_stack(app: SpoiderApp, count: int = 12) -> None:
    """Cut enough cells that the stack runs past the column, and open the panel."""
    for number in range(count):
        node = app.mm.add_child(app.mm.root.id, f"cut {number}")
        app.view.refresh_map()
        app.select(node.id)
        app.action_cut()
    app.action_toggle_stack()


async def test_the_wheel_over_the_stack_moves_the_stack(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None and view.in_stack(99), "the last column belongs to the stack"
        assert panel.height > view.size.height - 1, "the stack runs past the column"

        before = view._panel_origin(panel, *view.size)[1]
        view.on_mouse_scroll_down(
            events.MouseScrollDown(
                widget=view, x=95, y=5, delta_x=0, delta_y=1,
                button=0, shift=False, meta=False, ctrl=False,
            )
        )
        await pilot.pause()

        assert view._panel_pan_y == -view.WHEEL_STEP, "the stack moved, not the map"
        assert view._panel_origin(panel, *view.size)[1] == before - view.WHEEL_STEP
        assert view._pan_y == 0


async def test_the_stack_stops_at_its_own_two_ends(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None

        for _ in range(40):
            view.pan_panel_by(-5)
            view._panel_origin(panel, *view.size)
        top = view._panel_origin(panel, *view.size)[1]
        assert top == view.size.height - 1 - panel.height, "no further than the stack's last row"

        for _ in range(40):
            view.pan_panel_by(5)
            view._panel_origin(panel, *view.size)
        assert view._panel_origin(panel, *view.size)[1] == 2, "and no higher than its first"


async def test_a_grab_on_the_stack_moves_the_stack(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        a_tall_stack(app)
        app.config.middle_button_autoscroll = False
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        top_before = view._panel_origin(panel, *view.size)[1]

        await view.on_mouse_down(middle_press_at(view, 95, 25))
        view.on_mouse_move(a_move(view, 95, 21, button=2))
        view.on_mouse_up(a_release(view, 95, 21, button=2))
        await pilot.pause()

        assert view._panel_origin(panel, *view.size)[1] == top_before - 4, (
            "the stack followed the hand"
        )
        assert view._pan_y == 0, "and the map did not"


async def test_a_right_press_marks_the_cell_under_it(app: SpoiderApp):
    """A press on a cell gives it a mark; folding stays with the keys."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        point = view.point_of(branch.id)
        assert point is not None

        await pilot.click(MindMapView, offset=point, button=3)
        await pilot.pause()

        assert branch.mark, "the mark the map cycles through landed on the cell"
        assert not branch.collapsed, "and nothing was folded"
        assert app.selected == branch.id


async def test_a_middle_press_on_a_cell_moves_the_picture_and_leaves_the_cell_alone(app: SpoiderApp):
    """The button does nothing to a cell, so it works over one as well as over empty ground."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        _branch, first, _second, _other = a_branch(app)
        view = app.query_one(MindMapView)
        cursor = app.selected
        await pilot.pause()
        point = view.point_of(first.id)
        assert point is not None

        await view.on_mouse_down(middle_press_at(view, *point))
        await pilot.pause()

        assert not first.mark, "no mark"
        assert app.selected == cursor, "and the cursor did not go there"
        assert view.hold.scroll_from is not None, "but the picture is ready to be pulled"

        app.mouse_position = Offset(view.region.x + point[0], view.region.y + point[1] + 12)
        for _ in range(3):  # twelve cells off is under thirty a second: a cell takes a few ticks
            view._scroll_step()
        assert view._pan_y < 0, "and it is pulled"

        view.on_mouse_up(
            events.MouseUp(
                widget=view, x=point[0], y=point[1], delta_x=0, delta_y=0, button=2,
                shift=False, meta=False, ctrl=False,
            )
        )


async def test_the_bar_answers_while_a_cell_is_being_typed_into(app: SpoiderApp):
    """The bar is the same bar in every mode, so it takes presses in every mode."""
    async with app.run_test(size=(120, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_edit()
        await pilot.pause()
        assert app.editing
        from spoider.chrome import FooterBar

        bar = app.query_one(FooterBar)
        bar.refresh()
        await pilot.pause()
        row, first, last = a_span(bar, "ctrl+c")

        await pilot.click(FooterBar, offset=((first + last) // 2, row))
        await pilot.pause()

        assert not app.editing, "the press on the cancel key left the cell"
        assert app.mm.find(branch.id) is not None, "and the cell is still there"


async def test_the_bar_answers_while_the_stack_has_the_keys(app: SpoiderApp):
    async with app.run_test(size=(120, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        stack_ready(app, branch.id)
        await pilot.pause()
        assert app.stack_open
        from spoider.chrome import FooterBar

        bar = app.query_one(FooterBar)
        bar.refresh()
        await pilot.pause()
        row, first, last = a_span(bar, "e")

        await pilot.click(FooterBar, offset=((first + last) // 2, row))
        await pilot.pause()

        assert app.editing, "the press on `e edit` opened the cell in the stack"
        assert app.selected in app.stack_cells()


async def test_a_press_in_the_stack_picks_a_cell_and_another_press_opens_it(app: SpoiderApp):
    """The panel is the map with another document in it, so its gestures are the map's."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        view = app.query_one(MindMapView)
        assert app.stack_open

        def place(node_id: str) -> tuple[int, int]:
            panel = app.stack_layout()
            assert panel is not None
            left, top = view._panel_origin(panel, *view.size)
            box = panel.box(node_id)
            assert box is not None
            return left + box.cx, top + box.cy

        await pilot.click(MindMapView, offset=place(first.id))
        await pilot.pause()
        assert app.selected == first.id

        await pilot.click(MindMapView, offset=place(second.id), control=True)
        await pilot.pause()
        assert app.picks == {first.id, second.id}, "Ctrl+press picks inside the stack too"

        await pilot.click(MindMapView, offset=place(second.id))
        await pilot.pause()
        await pilot.click(MindMapView, offset=place(second.id))
        await pilot.pause()
        assert app.editing, "a second press opens the cell where it stands"
        assert app.selected in app.stack_cells()


async def test_a_drag_in_the_stack_moves_a_cell_inside_the_stack(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        view = app.query_one(MindMapView)

        def place(node_id: str) -> tuple[int, int]:
            panel = app.stack_layout()
            assert panel is not None
            left, top = view._panel_origin(panel, *view.size)
            box = panel.box(node_id)
            assert box is not None
            return left + box.cx, top + box.cy

        await view.on_mouse_down(a_press(view, *place(first.id)))
        await pilot.pause()
        view.on_mouse_move(a_move(view, *place(second.id)))
        view.on_mouse_up(a_release(view, *place(second.id)))
        await pilot.pause()

        document = app._stack_doc()
        assert document.parent(first.id) is not None
        assert document.parent(first.id).id == second.id, "the cell moved inside the stack"


async def open_cell(app: SpoiderApp, node_id: str, pilot) -> MindMapView:
    app.select(node_id)
    await pilot.pause()
    app.action_edit()
    await pilot.pause()
    assert app.editing
    return app.query_one(MindMapView)


def text_place(view: MindMapView, node, row: int = 0, column: int = 0) -> tuple[int, int]:
    """The point in the widget where a character of a cell's text stands.

    The box is laid out in the picture's coordinates and drawn through the camera, so the point on
    the screen is the box's own less where the camera is: the other way round from `text_point`.
    """
    view._settle()
    box = view.layout_.box(node.id)
    assert box is not None
    walls = view.layout_.walls
    from spoider.layout import PAD

    return (
        box.x + (1 if walls else 0) + PAD + column - view._offset_x,
        box.y + (1 if walls else 0) + row - view._offset_y,
    )


async def test_a_press_in_the_text_puts_the_caret_there(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        first.text = "hello world"
        view = await open_cell(app, first.id, pilot)
        view._settle()

        x, y = text_place(view, first, 0, 6)
        await view.on_mouse_down(a_press(view, x, y))
        await pilot.pause()

        assert app._buffer.caret == 6, "the caret stands where the press landed"
        assert app._buffer.selection() is None
        assert app.editing, "and the cell is still open"


async def test_presses_in_a_row_take_a_word_then_all_of_it(app: SpoiderApp):
    """Once, twice, three times: a place, a word, the whole cell, as a text field does it."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        first.text = "hello wide world"
        view = await open_cell(app, first.id, pilot)
        view._settle()
        x, y = text_place(view, first, 0, 8)  # inside "wide"

        await view.on_mouse_down(a_press(view, x, y))
        await pilot.pause()
        assert app._buffer.selection() is None, "one press is a place, not a selection"

        await view.on_mouse_down(a_press(view, x, y))
        await pilot.pause()
        assert app._buffer.selected_text() == "wide", "two take the word under the press"

        await view.on_mouse_down(a_press(view, x, y))
        await pilot.pause()
        assert app._buffer.selected_text() == "hello wide world", "three take all of it"


async def test_a_press_outside_the_cell_leaves_it(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        first.text = "kept"
        view = await open_cell(app, first.id, pilot)
        view._settle()
        away = view.point_of(other.id)
        assert away is not None

        await view.on_mouse_down(a_press(view, *away))
        await pilot.pause()

        assert not app.editing, "the press outside left the cell"
        assert app.mm.find(first.id).text == "kept", "and the text was kept"


async def test_a_held_middle_press_pulls_the_picture_away_from_it(app: SpoiderApp):
    """Faster the further off it is, and away from the point it went down on."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        _branch, _first, _second, _other = a_branch(app)
        view = app.query_one(MindMapView)

        view.hold.scroll_from = (10, 10)
        app.mouse_position = Offset(40, 10)  # thirty cells to the right: about a hundred a second
        view._pan_x = 0
        view._scroll_step()
        await pilot.pause()
        assert view._pan_x == -(view._pull(30) // 1000), "a tick of that is six cells"

        view._pan_x = 0
        app.mouse_position = Offset(12, 10)  # two cells right: barely anything
        view._scroll_step()
        assert view._pan_x == 0, "and two cells off is slower than a cell a tick"

        view._pan_x = 0
        view.hold.leftover_x = 0  # one tick on its own, with nothing left over from the last
        view.hold.scroll_from = (60, 10)
        app.mouse_position = Offset(30, 10)  # thirty cells to the left: the other way
        view._scroll_step()
        assert view._pan_x == (view._pull(30) // 1000), "left pulls as well, and the other way"

        view._stop_scrolling()
        assert view.hold.scroll_from is None


async def test_the_buttons_mean_the_same_inside_the_stack(app: SpoiderApp):
    """The panel is a document of its own, so the buttons that change a cell work there too."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        view = app.query_one(MindMapView)

        def place(node_id: str) -> tuple[int, int]:
            panel = app.stack_layout()
            assert panel is not None
            left, top = view._panel_origin(panel, *view.size)
            box = panel.box(node_id)
            assert box is not None
            return left + box.cx, top + box.cy

        await pilot.click(MindMapView, offset=place(first.id), button=2)
        await pilot.pause()
        assert not first.mark, "the middle press did nothing on a cell in the stack"

        await pilot.click(MindMapView, offset=place(branch.id), button=3)
        await pilot.pause()
        assert branch.mark, "the right press marked it in the stack"
        assert not branch.collapsed, "and folded nothing"


async def test_the_counts_at_the_top_are_tabs(app: SpoiderApp):
    """The cells go to the map and the cuts open the stack: the two pictures, one screen."""
    async with app.run_test(size=(120, 30)) as pilot:
        _branch, _first, _second, _other = a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        from spoider.widgets import TopBar

        bar = app.query_one(TopBar)
        line = bar.render()
        place = {(first + last) // 2: role for first, last, role in line.regions}
        cuts = next(x for x, role in place.items() if role == "cuts")
        cells = next(x for x, role in place.items() if role == "cells")

        app.action_toggle_stack()
        await pilot.pause()
        assert not app.stack_open
        await pilot.click(TopBar, offset=(cuts, 0))
        await pilot.pause()
        assert app.stack_open, "the cuts count opened the stack"

        await pilot.click(TopBar, offset=(cells, 0))
        await pilot.pause()
        assert not app.stack_open, "the cells count went back to the map"


async def test_a_picked_set_shows_a_count_and_esc_lets_it_go(app: SpoiderApp):
    """A selection made by hand is a mode of the pane, and it says so where a find says so."""
    async with app.run_test(size=(120, 30)) as pilot:
        _branch, first, second, _other = a_branch(app)
        view = app.query_one(MindMapView)
        await pilot.click(MindMapView, offset=view.point_of(first.id))
        await pilot.click(MindMapView, offset=view.point_of(second.id), control=True)
        await pilot.pause()

        assert app.pick_stat() == "2 picked", "the count is still the count"
        assert app.place == "main pane · multi-selection", "and the place names the state"
        assert "2 picked" in app.query_one("TopBar").render().plain
        assert "multi-selection" in str(app.view._property_sections())

        await pilot.press("escape")
        await pilot.pause()

        assert app.picks == set()
        assert app.pick_stat() == ""
        assert app.place == "main pane"


async def test_a_press_on_the_scrollbar_goes_to_that_part_of_the_stack(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None

        await view.on_mouse_down(a_press(view, view.size.width - 1, 4))
        await pilot.pause()
        near_top = view._panel_origin(panel, *view.size)[1]

        await view.on_mouse_down(a_press(view, view.size.width - 1, view.size.height - 2))
        await pilot.pause()
        near_bottom = view._panel_origin(panel, *view.size)[1]

        assert near_bottom < near_top, "the lower the press on the bar, the further down the stack"
        assert near_bottom == view.size.height - 1 - panel.height, "the end of the bar is the end"


async def test_the_scrollbar_can_be_grabbed_and_dragged(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None

        await view.on_mouse_down(a_press(view, view.size.width - 1, 3))
        await pilot.pause()
        first = view._panel_origin(panel, *view.size)[1]

        view.on_mouse_move(a_move(view, view.size.width - 1, 12))
        await pilot.pause()
        dragged = view._panel_origin(panel, *view.size)[1]

        view.on_mouse_up(a_release(view, view.size.width - 1, 12))
        assert dragged < first, "the picture followed the button down the bar"
        assert not view.hold.scrubbing, "and the bar let go when the button did"


async def test_the_speed_is_a_fifth_of_the_distance_squared_plus_a_step(app: SpoiderApp):
    """Ten cells off is twenty-two a second, thirty-five is the ceiling, and each axis is its own."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as _pilot:
        a_branch(app)
        view = app.query_one(MindMapView)
        per_tick = 1000 / view.AUTOSCROLL_TICKS

        assert view._pull(0) == 0, "a pointer back on the press point stops"
        assert view._pull(1) == round(2.0 * per_tick), "a cell off creeps at two a second"
        assert view._pull(10) == round(21.8 * per_tick), "ten cells off is twenty-two a second"
        assert view._pull(40) == round(view.AUTOSCROLL_SPEED_CEILING * per_tick), (
            "forty is the ceiling"
        )
        assert view._pull(60) == view._pull(40), "a ceiling, not a slope"
        across = view.AUTOSCROLL_SPEED_CEILING * view.AUTOSCROLL_WIDE_FACTOR
        assert view._pull(40, across=True) > view._pull(40), "which is twice as far across"
        assert view._pull(80, across=True) == round(across * per_tick), "and doubles the ceiling"
        assert view._pull(-10) == -view._pull(10), "a pull the other way is the same speed"

        app.config.autoscroll_speed_multiplier = 2.5
        assert view._pull(10) == round(21.8 * 2.5 * per_tick), "the reader's pace is applied"
        assert view._pull(80, across=True) == round(across * 2.5 * per_tick), (
            "to the ceiling as much as to the rest"
        )

        app.config.autoscroll_speed_multiplier = 0.0
        assert view._pull(10) == 0, "and nothing at all is a pace too"
        app.config.autoscroll_speed_multiplier = 1.0  # back to the built-in pace for the rest

        view.hold.scroll_from = (10, 10)
        view._pan_x = view._pan_y = 0
        app.mouse_position = Offset(40, 10)  # thirty cells to the right, none below
        view._scroll_step()
        assert view._pan_x < 0, "the view goes the way the pointer is"
        assert view._pan_y == 0, "and the other axis does not move at all"


async def test_a_wide_entry_in_the_stack_can_be_pulled_sideways(app: SpoiderApp):
    """An entry wider than the column has a tail, and the wheel with shift reaches it."""
    async with app.run_test(size=(100, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "MARKERWIDE " + "x" * 120)
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        assert panel.width + 3 > view.size.width - stack_column_of(view), "wider than the column"
        assert view._panel_pan_x == 0

        view.on_mouse_scroll_down(
            events.MouseScrollDown(
                widget=view, x=95, y=5, delta_x=0, delta_y=1,
                button=0, shift=True, meta=False, ctrl=False,
            )
        )
        await pilot.pause()

        assert view._panel_pan_x == view.WHEEL_STEP, "the page moved along the entry"
        assert view._panel_shift(panel, view.size.width) > 0


def stack_column_of(view: MindMapView) -> int:
    from spoider.widgets import stack_column

    return stack_column(view.spoider.stack_layout(), view.size.width)


async def test_the_stack_never_writes_over_the_map(app: SpoiderApp):
    """A picture wider than its column is cut at the wall, not laid over the map beside it."""
    async with app.run_test(size=(100, 30)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "MARKERWIDE " + "y" * 120)
        other = app.mm.add_child(app.mm.root.id, "beside it")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        app.select(other.id)
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        wall = view.size.width - stack_column_of(view)
        view.pan_panel_by(0, 40)  # pull it as far sideways as it will go

        rows = ["".join(char for char, _style in row[:wall]) for row in view.screen_cells()]
        assert not any("MARKERWIDE" in row for row in rows), "the stack stayed in its column"


async def test_the_pointer_leaving_the_pane_lets_go_of_everything(app: SpoiderApp):
    """A press held past the edge has nothing to scroll and nowhere to land."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        point = view.point_of(first.id)
        assert point is not None

        await view.on_mouse_down(a_press(view, *point))
        view.on_mouse_move(a_move(view, *view.point_of(other.id)))
        await pilot.pause()
        assert view.hold.press is not None and view.hold.drop == other.id

        from textual.geometry import Offset

        view.hold.scroll_from = (5, 5)
        app.mouse_position = Offset(0, 0)  # above the picture: outside it
        view._scroll_step()
        await pilot.pause()

        assert view.hold.press is None and view.hold.drop is None, "the press is let go"
        assert view.hold.scroll_from is None and view.hold.timer is None
        assert app.mm.parent(first.id).id == branch.id, "and nothing was dropped"


async def test_the_power_is_worked_out_once_while_the_hand_is_still(app: SpoiderApp):
    """A held button whose hand has not moved pays for the power once, not thirty times a second."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        view = app.query_one(MindMapView)
        asked: list[int] = []
        was = MindMapView._pull

        def counted(self, away: int, *, across: bool = False) -> int:
            asked.append(away)
            return was(self, away, across=across)

        MindMapView._pull = counted  # type: ignore[method-assign]
        try:
            view.hold.scroll_from = (10, 10)
            app.mouse_position = Offset(40, 20)
            for _ in range(10):
                view._scroll_step()
            assert len(asked) == 2, "one per axis, for ten ticks"

            app.mouse_position = Offset(41, 20)  # the hand moved: worked out again
            view._scroll_step()
            assert len(asked) == 4
        finally:
            MindMapView._pull = was  # type: ignore[method-assign]
        await pilot.pause()


async def test_a_pan_that_cannot_move_redraws_nothing(app: SpoiderApp):
    """A wheel held against the edge keeps the rows the screen already has."""
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        view = app.query_one(MindMapView)
        view._settle()
        forgotten: list[int] = []
        was = view._forget
        view._forget = lambda: forgotten.append(1)  # type: ignore[method-assign]
        try:
            view._pan_x = view.layout_.width  # already as far as it goes
            view.pan_by(5, 0)
            assert forgotten == [], "nothing moved, so nothing was thrown away"

            view.pan_by(-5, 0)
            assert forgotten == [1], "and a pan that moves asks for a new picture"
        finally:
            view._forget = was  # type: ignore[method-assign]
        await pilot.pause()


def middle_press_at(view: MindMapView, x: int, y: int) -> events.MouseDown:
    return events.MouseDown(
        widget=view, x=x, y=y, delta_x=0, delta_y=0, button=2,
        shift=False, meta=False, ctrl=False,
    )


async def test_the_pull_measures_the_pointer_where_it_is_reported(app: SpoiderApp):
    """The press is kept on the screen, which is the space the pointer is reported in."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        assert view.region.y > 0, "the picture does not start at the top of the screen"

        await view.on_mouse_down(middle_press_at(view, 10, 10))
        app.mouse_position = Offset(view.region.x + 55, view.region.y + 10)
        view._scroll_step()

        assert view.hold.speed_for == (45, 0), "forty-five cells across, none down"
        assert view._pan_x == -(view._pull(45, across=True) // 1000)

        # and straight down, still inside the picture: ten rows, not eight or twelve
        view._stop_scrolling()
        await view.on_mouse_down(middle_press_at(view, 10, 5))
        app.mouse_position = Offset(view.region.x + 10, view.region.y + 15)
        view._scroll_step()
        assert view.hold.speed_for == (0, 10)


async def test_a_middle_press_that_does_not_move_scrolls_nothing(app: SpoiderApp):
    """A click is a click: pressing the button and letting go moves nothing."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)

        await view.on_mouse_down(middle_press_at(view, 10, 10))
        app.mouse_position = Offset(view.region.x + 10, view.region.y + 10)  # exactly where it went down
        assert view.hold.timer is None, "nothing to do until the hand moves"
        for _ in range(5):
            view._scroll_step()
        await pilot.pause()

        assert view._pan_x == 0 and view._pan_y == 0
        assert view.hold.speed_for == (0, 0)


async def test_a_held_middle_press_leaves_a_mark_where_it_started(app: SpoiderApp):
    """A ring of arrows, inverted, at the point the pull is measured from."""
    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        await view.on_mouse_down(middle_press_at(view, 12, 8))
        await pilot.pause()

        rows = view.render().plain.split("\n")
        assert rows[7][12] == "^", f"no ^ above the place: {rows[7]!r}"
        assert rows[8][11:14] == "<█>", f"no block between the arms: {rows[8]!r}"
        assert rows[9][12] == "v", f"no v below it: {rows[9]!r}"

        view.on_mouse_up(
            events.MouseUp(
                widget=view, x=12, y=8, delta_x=0, delta_y=0, button=2,
                shift=False, meta=False, ctrl=False,
            )
        )
        await pilot.pause()

        assert view.hold.scroll_from is None
        assert "v" not in view.render().plain.split("\n")[9][11:14], "and the mark went with it"


async def test_the_wheel_can_be_turned_round_in_the_settings(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        a_branch(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        app.config.invert_mouse_scroll = True

        view.on_mouse_scroll_down(
            events.MouseScrollDown(
                widget=view, x=5, y=5, delta_x=0, delta_y=1,
                button=0, shift=False, meta=False, ctrl=False,
            )
        )
        await pilot.pause()

        assert view._pan_y == view.WHEEL_STEP, "the same notch, the other way round"


async def test_a_drag_that_crosses_the_wall_lands_nowhere(app: SpoiderApp):
    """The map and the stack are two documents: a press that left one was let go of it."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        left, top = view._panel_origin(panel, *view.size)
        box = panel.box(first.id)
        assert box is not None

        app.select(app._stack_entries()[0].id)
        await pilot.pause()

        await view.on_mouse_down(a_press(view, left + box.cx, top + box.cy))
        view.on_mouse_move(a_move(view, 5, 5))  # over the map, across the wall
        await pilot.pause()
        assert view.hold.press is None, "the drag let go at the wall"

        view.on_mouse_up(a_release(view, 5, 5))
        await pilot.pause()
        assert app._stack_doc().parent(first.id) is not None, "nothing was dropped away"


async def test_a_pull_started_in_the_stack_stops_at_the_wall(app: SpoiderApp):
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        app.config.middle_button_autoscroll = True
        a_branch(app)
        a_tall_stack(app)
        await pilot.pause()
        view = app.query_one(MindMapView)
        assert view.region.y >= 0

        await view.on_mouse_down(middle_press_at(view, 95, 6))
        assert view.hold.pane == "stack"
        app.mouse_position = Offset(view.region.x + 95, view.region.y + 20)
        view._scroll_step()
        moved = view._panel_pan_y
        assert moved < 0, "the stack answered the pull"

        app.mouse_position = Offset(view.region.x + 5, view.region.y + 20)  # over the map
        view._scroll_step()
        await pilot.pause()

        assert view.hold.scroll_from is None, "the pull let go at the wall"
        assert view._pan_y == 0, "and the map never moved"


async def test_escape_leaves_the_picks_before_it_closes_the_stack(app: SpoiderApp):
    """A set picked by hand is a state of the pane, and the pane's own escape comes after it."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        assert app.stack_open

        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None

        def place(node_id: str) -> tuple[int, int]:
            left, top = view._panel_origin(panel, *view.size)
            box = panel.box(node_id)
            assert box is not None
            return left + box.cx, top + box.cy

        await pilot.click(MindMapView, offset=place(first.id))
        await pilot.click(MindMapView, offset=place(second.id), control=True)
        await pilot.pause()
        assert app.picks, "two cells are picked"

        await pilot.press("escape")
        await pilot.pause()
        assert app.picks == set(), "the first escape let the set go"
        assert app.stack_open, "and the column is still there"

        await pilot.press("escape")
        await pilot.pause()
        assert not app.stack_open, "the second escape closed it"


async def test_escape_leaves_a_find_and_a_set_one_at_a_time(app: SpoiderApp):
    """Both sub-states can run at once, and each escape leaves the first of them."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, first, second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()

        view = app.query_one(MindMapView)
        panel = app.stack_layout()
        assert panel is not None
        left, top = view._panel_origin(panel, *view.size)
        box = panel.box(first.id)
        assert box is not None
        await pilot.click(MindMapView, offset=(left + box.cx, top + box.cy))
        await pilot.pause()
        await pilot.press("ctrl+f")
        await pilot.pause()
        await pilot.press("a")
        await pilot.press("enter")
        await pilot.pause()
        other_box = panel.box(second.id)
        assert other_box is not None
        await pilot.click(
            MindMapView, offset=(left + other_box.cx, top + other_box.cy), control=True
        )
        await pilot.pause()

        assert app.finding and app.picks, "a find and a set, both"
        assert app.place == "cut stack · find · multi-selection", "named in the order they leave"

        await pilot.press("escape")
        await pilot.pause()
        assert app.picks == set(), "the innermost one, on the right, leaves first"
        assert app.finding and app.stack_open
        assert app.place == "cut stack · find"

        await pilot.press("escape")
        await pilot.pause()
        assert not app.finding and app.stack_open
        assert app.place == "cut stack"

        await pilot.press("escape")
        await pilot.pause()
        assert not app.stack_open
        assert app.place == "main pane"


async def test_the_info_says_where_autosave_comes_from(app: SpoiderApp):
    """Following the file writes back, so the line says which setting forced it on."""
    async with app.run_test(size=(100, 30)) as pilot:
        await pilot.pause()
        rows = dict(app.view._property_sections()[1][1])

        assert rows["autosave"] == "off", "nothing is on to begin with"
        assert rows["hot_reload"] == "off"

        app.config.hot_reload = True
        rows = dict(app.view._property_sections()[1][1])
        assert rows["autosave"] == "forced on by hot_reload"
        assert rows["hot_reload"] == "on"
        assert list(rows).index("hot_reload") == list(rows).index("autosave") + 1, (
            "the setting that forces it sits under the one it forces"
        )


async def test_a_grab_works_over_a_cell_too(app: SpoiderApp):
    """With autoscroll off the press is a grab wherever it lands, and it marks nothing."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.config.middle_button_autoscroll = False
        view = app.query_one(MindMapView)
        cursor = app.selected
        point = view.point_of(first.id)
        assert point is not None

        await view.on_mouse_down(middle_press_at(view, *point))
        view.on_mouse_move(a_move(view, point[0] + 4, point[1], button=2))
        view.on_mouse_up(a_release(view, point[0] + 4, point[1], button=2))
        await pilot.pause()

        assert view._pan_x == 4, "the picture came with the hand"
        assert not first.mark and app.selected == cursor, "and the cell was left alone"


async def test_a_drag_inside_an_open_cell_selects_what_it_crosses(app: SpoiderApp):
    """A cell is a text field while it is open: a drag in it selects, as shift+arrow does."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        first.text = "hello wide world"
        view = await open_cell(app, first.id, pilot)
        view._settle()
        start = text_place(view, first, 0, 0)
        end = text_place(view, first, 0, 5)

        await view.on_mouse_down(a_press(view, *start))
        view.on_mouse_move(a_move(view, *end))
        await pilot.pause()
        assert app._buffer.selected_text() == "hello", "the run from the press to the pointer"

        further = text_place(view, first, 0, 10)
        view.on_mouse_move(a_move(view, *further))
        await pilot.pause()
        assert app._buffer.selected_text() == "hello wide", "and it grows as the hand goes on"

        view.on_mouse_up(a_release(view, *further))
        await pilot.pause()
        assert view.hold.text_from is None


def top_bar(app: SpoiderApp) -> str:
    from spoider.widgets import TopBar

    return app.query_one(TopBar).render().plain


async def test_the_count_of_picked_cells_follows_every_press(app: SpoiderApp):
    """The top bar says what is picked, and it says it after each press that changes it."""
    async with app.run_test(size=(120, 30)) as pilot:
        _branch, first, second, other = a_branch(app)
        view = app.query_one(MindMapView)
        await pilot.click(MindMapView, offset=view.point_of(first.id))
        await pilot.pause()
        assert app.pick_stat() == "", "one cell is not a set"
        assert "2 picked" not in top_bar(app)

        for node, said in ((second, "2 picked"), (other, "3 picked")):
            await pilot.click(MindMapView, offset=view.point_of(node.id), control=True)
            await pilot.pause()
            assert said in top_bar(app), f"{said} after the press that made it"

        await pilot.press("escape")
        await pilot.pause()
        assert app.pick_stat() == ""
        assert "3 picked" not in top_bar(app), "and it goes when the set does"


async def test_an_abandoned_cell_is_taken_off_the_count(app: SpoiderApp):
    """A new cell that is escaped was never a cell: the count comes back with it gone."""
    async with app.run_test(size=(120, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        app.select(first.id)
        await pilot.pause()
        before = app.stat_text()

        await pilot.press("enter")  # a new sibling, opened for typing
        await pilot.pause()
        assert app.mm.count() > 1

        await pilot.press("escape")  # leave it without words: it was only a promise
        await pilot.pause()

        assert app.stat_text() == before, "the count is back"
        assert before in top_bar(app)


async def test_a_cell_opened_in_the_stack_does_not_light_the_map_count(app: SpoiderApp):
    """The cells counted at the top are the map's, and a stack cell is not one of them."""
    async with app.run_test(size=(100, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        assert app.in_main_pane, "the map has the keys"

        app.action_cut()
        await pilot.pause()
        app.action_toggle_stack()
        await pilot.pause()
        assert not app.in_main_pane

        app.action_edit()  # a cell opened in the column
        await pilot.pause()
        assert app.editing and app.stack_open
        assert not app.in_main_pane, "editing in the stack is still the stack"


async def test_a_setting_turned_round_between_presses_is_the_one_that_counts(app: SpoiderApp):
    """The gesture belongs to the press, not to the session: no leftover grab after a pull."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        view = app.query_one(MindMapView)
        point = view.point_of(first.id)
        assert point is not None

        # a grab, let go of
        await view.on_mouse_down(middle_press_at(view, *point))
        assert view.hold.grabbed
        view.on_mouse_up(a_release(view, *point, button=2))
        assert not view.hold.grabbed, "letting go ends the grab"

        # the setting is turned round, as a reload from the file would
        app.config.middle_button_autoscroll = True
        await view.on_mouse_down(middle_press_at(view, *point))
        assert not view.hold.grabbed, "the press is a pull now"
        assert view.hold.scroll_from is not None, "with its marker"

        view.on_mouse_move(a_move(view, point[0] + 12, point[1], button=2))
        await pilot.pause()
        assert view._pan_x == 0, "a moving press pulls on its timer, it does not drag the picture"

        view.on_mouse_up(a_release(view, point[0] + 12, point[1], button=2))


async def test_a_single_dragged_cell_is_not_a_multi_selection(app: SpoiderApp):
    """A set of one is the cursor: it draws, counts and reads as one cell, not as a set."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        await view.on_mouse_down(a_press(view, *view.point_of(first.id)))
        view.on_mouse_move(a_move(view, *view.point_of(other.id)))
        view.on_mouse_up(a_release(view, *view.point_of(other.id)))
        await pilot.pause()

        assert app.mm.parent(first.id).id == other.id, "the cell moved"
        assert app.picks == set(), "and it is the cursor, not a set of one"
        assert app.pick_stat() == ""
        assert app.place == "main pane"


async def test_the_text_of_an_open_cell_is_found_where_it_is_drawn(app: SpoiderApp):
    """A cell opened in the map is drawn through the camera, and the pointer must go through it."""
    from textual.geometry import Offset

    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, _other = a_branch(app)
        first.text = "hello wide world"
        view = await open_cell(app, first.id, pilot)

        for column in (0, 6, 10):
            point = text_place(view, first, 0, column)
            assert view.text_point(*point) == column, f"column {column} is where it is drawn"

        # and again with the picture moved under a still caret, which is where the old arithmetic
        # drifted by whole cells
        view.pan_by(7, 3)
        await pilot.pause()
        point = text_place(view, first, 0, 6)
        assert view.text_point(*point) == 6, "the camera is part of the answer"

        await view.on_mouse_down(a_press(view, *point))
        await pilot.pause()
        assert app._buffer.caret == 6, "and a press there puts the caret there"
        assert app.editing, "inside the cell, not outside it"

        app.mouse_position = Offset(view.region.x + point[0], view.region.y + point[1])


async def test_the_mouse_setting_reaches_the_terminal_on_a_reload(app: SpoiderApp):
    """`mouse_enabled` is the terminal's, and Textual reads it once: a reload must say it again."""
    async with app.run_test(size=(100, 30)) as pilot:
        written: list[str] = []
        driver = app._driver
        assert driver is not None
        was = driver.write
        driver.write = lambda data: (written.append(data), was(data))[1]  # type: ignore[method-assign]
        try:
            assert app._mouse_on is True, "on unless the file says otherwise"

            app.config_path.write_text(
                app.config_path.read_text(encoding="utf-8").replace(
                    "    mouse_enabled = true", "    mouse_enabled = false"
                ),
                encoding="utf-8",
            )
            app._reload_config()
            await pilot.pause()

            assert app._mouse_on is False
            assert app.MOUSE_OFF in written, "the terminal was told to stop reporting"

            written.clear()
            app.config_path.write_text(
                app.config_path.read_text(encoding="utf-8").replace(
                    "    mouse_enabled = false", "    mouse_enabled = true"
                ),
                encoding="utf-8",
            )
            app._reload_config()
            await pilot.pause()
            assert app._mouse_on is True
            assert app.MOUSE_ON in written, "and told again to report"
        finally:
            driver.write = was  # type: ignore[method-assign]


async def test_the_cell_a_drag_would_land_on_goes_white(app: SpoiderApp):
    """The destination is lit in the terminal's own foreground, not reversed like a carried cell."""
    async with app.run_test(size=(100, 30)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        await view.on_mouse_down(a_press(view, *view.point_of(first.id)))
        view.on_mouse_move(a_move(view, *view.point_of(other.id)))
        await pilot.pause()
        assert view.hold.drop == other.id

        view._settle()
        board = view.screen_cells()

        def styles_of(node_id: str) -> set[str]:
            """The corner and a letter of a cell: the arrow in a destination's wall is its own case."""
            box = view.layout_.box(node_id)
            assert box is not None
            x, y = box.x - view._offset_x, box.y - view._offset_y
            return {board[y][x][1], board[y + 1][x + 1][1]}

        landed = styles_of(other.id)
        assert landed == {""}, f"the destination is plain, not coloured: {landed}"

        carried = styles_of(first.id)
        assert any("reverse" in style for style in carried), (
            f"the cell being carried keeps its block: {carried}"
        )
        assert other.id not in view._chosen(), "and the destination is not part of the set"


def test_each_wall_says_which_way_its_children_hang():
    from spoider.render import CHILD_WALL, DROP_ARROWS

    assert DROP_ARROWS == {"top": "^", "bottom": "v", "left": "<", "right": ">"}
    assert CHILD_WALL == {
        "right": "right",
        "left": "left",
        "down": "bottom",
        "up": "top",
        "column": "bottom",
    }


async def test_the_destination_wall_is_blocks_with_an_arrow_in_the_middle(app: SpoiderApp):
    """The wall a new child would hang from turns solid, and its middle says which wall it is."""
    async with app.run_test(size=(70, 20)) as pilot:
        _branch, first, _second, other = a_branch(app)
        view = app.query_one(MindMapView)
        await view.on_mouse_down(a_press(view, *view.point_of(first.id)))
        view.on_mouse_move(a_move(view, *view.point_of(other.id)))
        await pilot.pause()
        assert view.hold.drop == other.id

        view._settle()
        box = view.layout_.box(other.id)
        assert box is not None
        side = view.drop_side(view.layout_)
        assert side == "left", "this cell's children hang to its left"

        cells = view.screen_cells()
        column = box.x - view._offset_x
        rows = [box.y + index - view._offset_y for index in range(box.h)]
        wall = [cells[row][column] for row in rows]

        assert wall[box.h // 2][0] == "<", f"the middle says which wall: {wall}"
        assert wall[0][0] == "█" and wall[-1][0] == "█", f"and the ends are blocks: {wall}"
        assert wall[box.h // 2][1] == "reverse", "the arrow is the one cell turned round"
        assert {style for index, (_char, style) in enumerate(wall) if index != box.h // 2} == {
            ""
        }, "the rest of the wall is white, not reversed"


async def test_the_pull_says_its_speed_in_cells_a_second(app: SpoiderApp):
    """The units of the curve, before any ticks or signs are put on them."""
    async with app.run_test(size=(80, 24)):
        view = app.query_one(MindMapView)

        assert view.autoscroll_speed(0) == pytest.approx(1.8), "the offset, where a thin pull starts"
        assert view.autoscroll_speed(10) == pytest.approx(21.8)
        assert view.autoscroll_speed(80) == pytest.approx(240), "capped down"
        assert view.autoscroll_speed(80, across=True) == pytest.approx(480), "twice that across"

        app.config.autoscroll_speed_multiplier = 0.5
        assert view.autoscroll_speed(10) == pytest.approx(10.9), "the reader's pace, half of it"


async def test_a_destination_that_would_refuse_is_not_lit(app: SpoiderApp):
    """A drop that will be refused is not promised: the cell it refuses stays as it was."""
    async with app.run_test(size=(90, 26)) as pilot:
        outer = app.mm.add_child(app.mm.root.id, "outer")
        inner = app.mm.add_child(outer.id, "inner")
        beside = app.mm.add_child(app.mm.root.id, "beside")
        app.view.refresh_map()
        app.select(outer.id)
        await pilot.pause()
        view = app.query_one(MindMapView)

        await view.on_mouse_down(a_press(view, *view.point_of(outer.id)))
        view.on_mouse_move(a_move(view, *view.point_of(inner.id)))
        await pilot.pause()
        assert view.hold.drop is None, "a cell cannot go inside its own branch"

        view.on_mouse_move(a_move(view, *view.point_of(beside.id)))
        await pilot.pause()
        assert view.hold.drop == beside.id, "a cell it can go under is lit"


async def test_a_reload_redraws_the_picture(app: SpoiderApp):
    """A setting the picture reads — a tab stop, say — is one the picture is given back."""
    async with app.run_test(size=(90, 26)) as pilot:
        node = app.mm.add_child(app.mm.root.id, "a\tb c")
        app.view.refresh_map()
        app.select(node.id)
        await pilot.pause()

        def drawn() -> str:
            point = app.view.point_of(node.id)
            assert point is not None
            return "".join(ch for ch, _ in app.view.screen_cells()[point[1]]).rstrip()

        before = drawn()
        app._save_config()
        text = app.config_path.read_text()
        line = next(row for row in text.splitlines() if row.strip().startswith("tab_width"))
        width = int(line.split("=")[1])
        app.config_path.write_text(
            text.replace(line, f"    tab_width = {4 if width == 12 else 12}", 1)
        )
        app._reload_config()
        await pilot.pause()
        assert drawn() != before, "the map is drawn again with the new tab stop"
