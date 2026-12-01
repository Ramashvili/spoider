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

        assert app.picks == {other.id}
        assert app.selected_ids == [other.id], "the caret went with the cell just picked"

        await pilot.click(MindMapView, offset=view.point_of(branch.id), control=True)
        await pilot.pause()
        assert app.selected_ids == [branch.id, other.id], "in the order the map draws them"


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


async def test_a_click_where_the_map_is_empty_changes_nothing(app: SpoiderApp):
    async with app.run_test(size=(100, 30)) as pilot:
        branch, _first, _second, _other = a_branch(app)
        app.select(branch.id)
        await pilot.pause()
        app.picks = {branch.id}

        await pilot.click(MindMapView, offset=(0, 0))
        await pilot.pause()

        assert app.selected == branch.id
        assert app.picks == {branch.id}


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
