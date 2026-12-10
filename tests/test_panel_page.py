"""Where the stack's page stands: the rule on its own, without a screen.

A cell is visible or it is not: half a cell behind the stack's own title is a cell the reader cannot
read, and the page moves when any part of the chosen cell leaves the window. It moves by half a
window, so the entries just read stay in view.
"""

from __future__ import annotations

from types import SimpleNamespace

from spoider.widgets import panel_page

HEIGHT = 27
#: the first row the stack may stand on, and its last
START, LAST = 2, HEIGHT - 3
#: half of the rows between them, which is how far the page moves at a time
STEP = (LAST - START) // 2
#: how far a tall stack can travel: its own last row, one row short of the picture's end
REACH = -400


def entry(y: int, h: int = 3) -> SimpleNamespace:
    """A cell of the panel at a row of the stack, with the height it needs."""
    return SimpleNamespace(y=y, h=h)


def test_a_cell_whose_top_is_behind_the_title_moves_the_page_up():
    # the cell's top border is one row above the first row the column may use
    top = START - 60
    cell = entry(START - top - 1)
    moved = panel_page(top, cell, HEIGHT, REACH)
    assert moved == top + STEP, "the page moved up by half a window"
    assert moved + cell.y >= START, "and the top of the cell is inside the window"


def test_a_cell_whose_foot_leaves_the_bottom_moves_the_page_down():
    top = START
    foot = LAST + 1
    moved = panel_page(top, entry(foot - 3), HEIGHT, REACH)
    assert moved == top - STEP, "the page moved down by half a window"
    assert moved + foot - 1 <= LAST, "and the foot of the cell is inside the window"


def test_a_cell_inside_the_window_leaves_the_page_where_it_is():
    top = START - 40
    # a cell that fits between the first and last rows, with air on both sides
    assert panel_page(top, entry(50), HEIGHT, REACH) == top


def test_the_page_never_goes_higher_than_the_stacks_first_row():
    moved = panel_page(START, entry(-1), HEIGHT, REACH)
    assert moved == START, "there is nothing above the stack's first row to show"


def test_the_page_never_goes_past_the_stacks_last_row():
    moved = panel_page(REACH, entry(-REACH + LAST + 2), HEIGHT, REACH)
    assert moved == REACH, "the end of the stack is the end of the page"


def test_a_caret_below_a_tall_cell_brings_the_page_to_it():
    # a cell taller than the window: its own edges are both outside, and the caret is what the
    # reader is looking at
    top = START
    moved = panel_page(top, entry(0, h=60), HEIGHT, REACH, caret=LAST + 3)
    assert moved == top - STEP


def test_a_cell_with_no_selection_leaves_the_page_alone():
    assert panel_page(START - 7, None, HEIGHT, REACH) == START - 7
