//! Selection movement over the picture.
//!
//! The hierarchy answers first (`nav`). These three are what is left when it does not: the cell an
//! arrow should reach when the branch has nothing in that direction, which is a question about
//! where boxes are drawn rather than about who is whose child.
//!
//! Distance is the gap between boxes, never the distance between middles. A cell is as far away as
//! the space you have to cross, so a long cell next door is close however wide it is, and a small
//! one across the map is not.

use spoider_core::Layout;

use crate::tree::Tree;

/// The cell an arrow should reach when the hierarchy has nothing to offer.
///
/// Closest in the direction pressed, measured between the boxes' nearest edges. Two preferences
/// outrank distance: a cell at our own level, and among those a cell whose parent sits beside our
/// parent. Crossing a gap means reaching the branch next door, not one across the map.
#[must_use]
pub fn towards(tree: &Tree, layout: &Layout, here: &str, dx: i32, dy: i32) -> Option<String> {
    let start = layout.box_of(here)?;
    let (start_cx, start_cy) = centre(start);

    // the parents of the cells that are "next door" to us: our parent's siblings
    let mut neighbours: Vec<&str> = Vec::new();
    if let Some(parent) = tree.parent_of(here) {
        if let Some(grandparent) = tree.parent_of(parent) {
            neighbours = tree
                .children_of(grandparent)
                .iter()
                .map(String::as_str)
                .filter(|child| *child != parent)
                .collect();
        }
    }

    let mut best: Option<(&str, (i32, i32, i32))> = None;
    for box_ in &layout.boxes {
        if box_.id == here {
            continue;
        }
        let (cx, cy) = centre(box_);
        let ahead = if dx != 0 {
            (cx - start_cx) * dx
        } else {
            (cy - start_cy) * dy
        };
        if ahead <= 0 {
            continue;
        }
        let distance = gap(start, box_);
        let beside = tree
            .parent_of(&box_.id)
            .is_some_and(|parent| neighbours.contains(&parent));
        let same_level = box_.depth == start.depth;
        let key = (
            if same_level { 0 } else { 1 },
            if beside { 0 } else { 1 },
            distance,
        );
        if best.is_none_or(|(_, seen)| key < seen) {
            best = Some((box_.id.as_str(), key));
        }
    }
    best.map(|(id, _)| id.to_owned())
}

/// The cell a step reaches when it has to cross the picture rather than the tree.
///
/// Wholly ahead first, because a cell beside us that starts in our own column is not to the right of
/// us. Then the closest line, measured between the boxes' bands across that way — rows for a
/// sideways step, columns for one up or down — so a wide cell shares a line with a narrow one beside
/// it and a tall cell shares a column with a short one; bands that touch or overlap are one line.
/// Then the shorter gap, and a cell on our own level of the tree breaks an exact tie.
#[must_use]
pub fn nearest(layout: &Layout, here: &str, dx: i32, dy: i32) -> Option<String> {
    let start = layout.box_of(here)?;
    let mut best: Option<(&str, (i32, i32, i32))> = None;
    for box_ in &layout.boxes {
        if box_.id == here {
            continue;
        }
        let ahead = if dx > 0 {
            box_.x - start.right()
        } else if dx < 0 {
            start.x - box_.right()
        } else if dy > 0 {
            box_.y - start.bottom()
        } else {
            start.y - box_.bottom()
        };
        if ahead < 0 {
            continue;
        }
        let across = if dx != 0 {
            band(start.y, start.bottom(), box_.y, box_.bottom())
        } else {
            band(start.x, start.right(), box_.x, box_.right())
        };
        let same_level = if box_.depth == start.depth { 0 } else { 1 };
        let key = (across, ahead, same_level);
        if best.is_none_or(|(_, seen)| key < seen) {
            best = Some((box_.id.as_str(), key));
        }
    }
    best.map(|(id, _)| id.to_owned())
}

/// The child the canvas puts nearest in the direction pressed.
///
/// A parent with several children is a row of them, and which one you meant is a question about
/// where they sit, not about the order they were made in. Distance is the gap between the boxes, so
/// a wide child beside us is close, and a child level with us wins over one a row away.
#[must_use]
pub fn child_towards(
    layout: &Layout,
    children: &[String],
    here: &str,
    dx: i32,
    dy: i32,
) -> Option<String> {
    let start = layout.box_of(here)?;
    if children.is_empty() {
        return None;
    }
    let (start_cx, start_cy) = centre(start);
    let mut best: Option<(&str, (i32, i32))> = None;
    for child in children {
        let Some(box_) = layout.box_of(child) else {
            continue;
        };
        let (cx, cy) = centre(box_);
        let ahead = if dx != 0 {
            (cx - start_cx) * dx
        } else {
            (cy - start_cy) * dy
        };
        if ahead <= 0 {
            continue;
        }
        let sideways = if dx != 0 {
            (cy - start_cy).abs()
        } else {
            (cx - start_cx).abs()
        };
        let key = (gap(start, box_), sideways);
        if best.is_none_or(|(_, seen)| key < seen) {
            best = Some((box_.id.as_str(), key));
        }
    }
    best.map(|(id, _)| id.to_owned())
}

fn centre(box_: &spoider_core::Placed) -> (i32, i32) {
    (box_.x + box_.w / 2, box_.y + box_.h / 2)
}

/// The space between two boxes: how far you have to travel to get from one to the other.
fn gap(a: &spoider_core::Placed, b: &spoider_core::Placed) -> i32 {
    let across = (a.x - b.right()).max(b.x - a.right()).max(0);
    let down = (a.y - b.bottom()).max(b.y - a.bottom()).max(0);
    across + down
}

/// How far apart two spans are: zero when they touch or overlap.
fn band(a_low: i32, a_high: i32, b_low: i32, b_high: i32) -> i32 {
    (a_low - b_high).max(b_low - a_high).max(0)
}
