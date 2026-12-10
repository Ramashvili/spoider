//! Where every cell sits, in cells.
//!
//! Six shapes, all of them a packing of the same tree: the root's children fan out both sides
//! (`spider`), hang to the right (`branch`), hang to the left (`branch-left`), stack below with the
//! root on top (`pyramid`), stack above with the root at the bottom (`bush`), or read as an
//! indented outline (`column`).
//!
//! Positions are integers and the unit is a character cell, so a map is laid out by arithmetic
//! alone: the same document gives the same picture on every machine, in every shell, and in an
//! export. Nothing here measures a font.

use std::collections::HashMap;

use crate::document::{Node, Shape};
use crate::text::text_width;

/// Columns between a box and what hangs off it, and rows between siblings.
pub const GAP_X: i32 = 5;
/// Stacked shapes put siblings side by side, where a column is expensive.
pub const STACK_GAP_X: i32 = 2;
pub const GAP_Y: i32 = 1;
/// Space inside a box, between its wall and its text.
pub const PAD: i32 = 1;
/// Columns a column layout steps right per level at the default spacing.
pub const COLUMN_STEP: i32 = 3;
/// The tightest and loosest the spacing control goes.
pub const MIN_SPACING: i32 = -5;
pub const MAX_SPACING: i32 = 12;
/// From here down a cell is its text: no walls, one row per line.
pub const BARE_SPACING: i32 = -3;
/// What an empty cell says instead of nothing.
pub const EMPTY: &str = "(empty)";
/// What a cell wears while another instance has it open.
pub const LOCK: &str = "🔒";

/// Which way a box's children hang.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Flow {
    Right,
    Left,
    Down,
    Up,
    /// An outline's children hang below and to the right, off one trunk.
    Column,
}

/// Blank columns between neighbours and blank rows between levels.
///
/// A negative `x` means neighbours share a column: at the tightest settings a run of siblings is
/// drawn as one wall with partitions, which is what marks them as siblings.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Gaps {
    pub x: i32,
    pub y: i32,
    pub walls: bool,
}

/// The gaps for a spacing setting in a given shape.
///
/// Zero is the default look. Tightening a sideways shape takes a column out each time; the stacked
/// ones go from two columns straight to a shared wall, because one column between two boxes is just
/// two walls standing apart, and the last step takes the blank row out from between the levels.
#[must_use]
pub fn gaps_for(spacing: i32, shape: Shape) -> Gaps {
    let spacing = spacing.clamp(MIN_SPACING, MAX_SPACING);
    // The tight end is written out rather than computed: four steps, four pictures, because a
    // connector needs a column to be read in and a bare cell reads tighter than its gaps suggest.
    // (spacing, sideways shapes, stacked shapes)
    const TIGHT: [(i32, i32, i32); 5] = [
        (-1, GAP_X - 1, 1),
        (-2, GAP_X - 2, 0),
        (-3, GAP_X - 2, 2),
        (-4, GAP_X - 3, 1),
        (-5, GAP_X - 4, 0),
    ];
    let tight = TIGHT.iter().find(|(step, _, _)| *step == spacing);

    if shape == Shape::Column {
        // The indent is the step a level takes to the right, not a gap between two boxes.
        let bare = spacing <= BARE_SPACING;
        let mut x = if bare { 2 } else { 1 }.max(COLUMN_STEP + spacing);
        if spacing >= BARE_SPACING {
            x += 1;
        }
        if spacing >= -2 {
            x += 1;
        }
        // Rows are the shape's own ladder, because a trunk needs a row to stand in.
        let y = match spacing {
            -5 => 0,
            -4 | -3 => 1,
            -2 => -1,
            _ => (GAP_Y + spacing).max(-1),
        };
        return Gaps { x, y, walls: !bare };
    }

    let stacked = matches!(shape, Shape::Pyramid | Shape::Bush);
    let x = if stacked {
        if spacing >= 0 {
            STACK_GAP_X + spacing
        } else {
            tight.map_or(0, |(_, _, stack)| *stack)
        }
    } else {
        tight.map_or_else(|| (GAP_X + spacing).max(1), |(_, sideways, _)| *sideways)
    };
    Gaps {
        x,
        // -1 lets two boxes share a border row: they touch, but each keeps its own text row. With
        // the walls gone a cell is a single row, so the floor needs a row of its own instead.
        y: if spacing <= BARE_SPACING {
            if spacing == -3 { 1 } else { 0 }
        } else {
            (GAP_Y + spacing).max(-1)
        },
        walls: spacing > BARE_SPACING,
    }
}

/// What a cell measures, worked out once.
#[derive(Debug, Clone, Copy)]
struct Metrics {
    w: i32,
    h: i32,
    /// The height of the whole subtree, or the cell's own height when it has none on show.
    subtree: i32,
}

/// Measure every cell once, children before parents.
///
/// The sideways shapes need the height of each subtree to stack children, and asking for it at
/// every level walks the subtree again for every ancestor: a thousand cells that way costs more
/// than the layout itself. One post-order pass answers every question from a table.
fn measure(root: &Node, gaps: Gaps, taken: &[String]) -> HashMap<String, Metrics> {
    let mut out: HashMap<String, Metrics> = HashMap::new();
    for node in root.walk().into_iter().rev() {
        let w = box_width_taken(node, gaps.walls, is_taken(node, taken));
        let h = box_height(node, gaps.walls);
        let subtree = if node.collapsed || node.children.is_empty() {
            h
        } else {
            let stacked: i32 = node
                .children
                .iter()
                .map(|child| out[&child.id].subtree)
                .sum();
            let total = stacked + gaps.y * i32::try_from(node.children.len() - 1).unwrap_or(0);
            h.max(total)
        };
        out.insert(node.id.clone(), Metrics { w, h, subtree });
    }
    out
}

/// One cell, placed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Placed {
    pub id: String,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
    pub depth: usize,
    /// +1 when the box hangs off the right of the root, -1 when off the left.
    pub side: i32,
    pub flow: Flow,
}

impl Placed {
    #[must_use]
    pub const fn right(&self) -> i32 {
        self.x + self.w - 1
    }

    #[must_use]
    pub const fn bottom(&self) -> i32 {
        self.y + self.h - 1
    }

    #[must_use]
    pub const fn cy(&self) -> i32 {
        self.y + self.h / 2
    }
}

/// The picture: every box, the size of it, and the bands the stacked shapes read.
#[derive(Debug, Clone, Default)]
pub struct Layout {
    pub boxes: Vec<Placed>,
    index: HashMap<String, usize>,
    pub width: i32,
    pub height: i32,
    /// id -> the index of the first-level branch it hangs under (-1 for the root).
    pub families: HashMap<String, i32>,
    pub walls: bool,
    /// For the stacked shapes: the first and last row each level occupies.
    pub bands: HashMap<usize, (i32, i32)>,
}

impl Layout {
    #[must_use]
    pub fn box_of(&self, id: &str) -> Option<&Placed> {
        self.index.get(id).map(|index| &self.boxes[*index])
    }

    /// The cell drawn at this point, or None where the picture is empty.
    ///
    /// A box keeps its edges inside itself, so two cells on neighbouring rows both claim the seam
    /// between them. The deeper one is drawn over the other, so it is the one the point belongs to.
    #[must_use]
    pub fn hit(&self, x: i32, y: i32) -> Option<&str> {
        let mut found: Option<&Placed> = None;
        for box_ in &self.boxes {
            if box_.x <= x
                && x <= box_.right()
                && box_.y <= y
                && y <= box_.bottom()
                && found.is_none_or(|seen| box_.depth > seen.depth)
            {
                found = Some(box_);
            }
        }
        found.map(|box_| box_.id.as_str())
    }

    fn insert(&mut self, placed: Placed) {
        self.index.insert(placed.id.clone(), self.boxes.len());
        self.boxes.push(placed);
    }
}

/// Lay a document out at a spacing, in a shape.
#[must_use]
pub fn compute(root: &Node, spacing: i32, shape: Shape) -> Layout {
    compute_with(root, gaps_for(spacing, shape), shape)
}

/// Lay a document out at a spacing, in a shape, with the cells another instance has open taking the
/// room a lock needs: a cell with no mark of its own grows to hold it.
#[must_use]
pub fn compute_taking(root: &Node, spacing: i32, shape: Shape, taken: &[String]) -> Layout {
    compute_full(root, gaps_for(spacing, shape), shape, taken)
}

/// Lay a document out with gaps already decided.
#[must_use]
pub fn compute_with(root: &Node, gaps: Gaps, shape: Shape) -> Layout {
    compute_full(root, gaps, shape, &[])
}

/// The layout itself, once the gaps and the locks are known.
fn compute_full(root: &Node, gaps: Gaps, shape: Shape, taken: &[String]) -> Layout {
    let measured = measure(root, gaps, taken);
    let mut layout = Layout {
        walls: gaps.walls,
        ..Layout::default()
    };
    match shape {
        Shape::Column => place_column(&mut layout, &measured, root, gaps),
        Shape::Pyramid | Shape::Bush => {
            let flow = if shape == Shape::Pyramid {
                Flow::Down
            } else {
                Flow::Up
            };
            place_stack(&mut layout, &measured, root, gaps, flow);
        }
        Shape::Spider | Shape::Branch | Shape::BranchLeft => {
            let w = box_width_taken(root, gaps.walls, is_taken(root, taken));
            let h = box_height(root, gaps.walls);
            let root_box = Placed {
                id: root.id.clone(),
                x: -floor_div(w, 2),
                y: -floor_div(h, 2),
                w,
                h,
                depth: 0,
                side: 1,
                flow: Flow::Right,
            };
            layout.insert(root_box.clone());
            if !root.children.is_empty() && !root.collapsed {
                match shape {
                    Shape::Spider => {
                        // The first half hangs to the right and the second to the left, so reading
                        // order matches document order and the jump across the root happens once.
                        let split = root.children.len().div_ceil(2);
                        place_children(
                            &mut layout,
                            &measured,
                            &root_box,
                            &root.children[..split],
                            1,
                            gaps,
                            Flow::Right,
                        );
                        place_children(
                            &mut layout,
                            &measured,
                            &root_box,
                            &root.children[split..],
                            -1,
                            gaps,
                            Flow::Left,
                        );
                    }
                    Shape::BranchLeft => {
                        place_children(
                            &mut layout,
                            &measured,
                            &root_box,
                            &root.children,
                            -1,
                            gaps,
                            Flow::Left,
                        );
                    }
                    _ => place_children(
                        &mut layout,
                        &measured,
                        &root_box,
                        &root.children,
                        1,
                        gaps,
                        Flow::Right,
                    ),
                }
            }
        }
    }

    // Bring the picture to the origin: the shapes grow around a root that may sit before it.
    let min_x = layout.boxes.iter().map(|box_| box_.x).min().unwrap_or(0);
    let min_y = layout.boxes.iter().map(|box_| box_.y).min().unwrap_or(0);
    if min_x != 0 || min_y != 0 {
        for box_ in &mut layout.boxes {
            box_.x -= min_x;
            box_.y -= min_y;
        }
    }
    layout.width = layout
        .boxes
        .iter()
        .map(|box_| box_.right() + 1)
        .max()
        .unwrap_or(0);
    layout.height = layout
        .boxes
        .iter()
        .map(|box_| box_.bottom() + 1)
        .max()
        .unwrap_or(0);
    layout.families = families_of(root);
    if matches!(shape, Shape::Pyramid | Shape::Bush) {
        for box_ in &layout.boxes {
            let entry = layout
                .bands
                .entry(box_.depth)
                .or_insert((box_.y, box_.bottom()));
            entry.0 = entry.0.min(box_.y);
            entry.1 = entry.1.max(box_.bottom());
        }
    }
    layout
}

/// The cut stack as a picture: newest at the top, one blank row between entries, and each entry's
/// branch hanging to the right of it.
///
/// Every entry is laid out on its own — with the branch shape, so its children read left to right —
/// and then stacked, which is what makes the panel a list of bubbles rather than a tree with an
/// invisible root.
#[must_use]
pub fn compute_stack(entries: &[Node], spacing: i32) -> Layout {
    compute_stack_taking(entries, spacing, &[])
}

/// The same, with the cells another instance has open taking a lock's room.
#[must_use]
pub fn compute_stack_taking(entries: &[Node], spacing: i32, taken: &[String]) -> Layout {
    let mut boxes: Vec<Placed> = Vec::new();
    let mut families: HashMap<String, i32> = HashMap::new();
    let mut width = 0;
    let mut height = 0;
    let walls = gaps_for(spacing, Shape::Branch).walls;
    for entry in entries {
        let layer = compute_taking(entry, spacing, Shape::Branch, taken);
        for box_ in &layer.boxes {
            boxes.push(Placed {
                id: box_.id.clone(),
                x: box_.x,
                y: box_.y + height,
                w: box_.w,
                h: box_.h,
                depth: box_.depth,
                side: 1,
                flow: Flow::Right,
            });
        }
        width = width.max(layer.width);
        height += layer.height + 1;
        families.extend(
            layer
                .families
                .iter()
                .map(|(id, family)| (id.clone(), *family)),
        );
    }
    let mut layout = Layout {
        boxes: Vec::new(),
        index: HashMap::new(),
        width,
        height: (height - 1).max(0),
        families,
        walls,
        bands: HashMap::new(),
    };
    for box_ in boxes {
        layout.insert(box_);
    }
    layout
}

/// Which branch under the root each cell belongs to, by id: the root is -1.
#[must_use]
pub fn families_of(root: &Node) -> HashMap<String, i32> {
    let mut families = HashMap::new();
    families.insert(root.id.clone(), -1);
    for (index, child) in root.children.iter().enumerate() {
        for node in child.walk() {
            families.insert(node.id.clone(), i32::try_from(index).unwrap_or(-1));
        }
    }
    families
}

/// What the cell says, one entry per row, without the mark.
///
/// A cell may hold several lines, so the box grows downwards with them. Tabs are expanded here,
/// once, so the box is drawn and measured against the same columns the reader sees. An empty cell
/// is a cell: it says `(empty)`, the way an empty cut always has.
#[must_use]
pub fn lines_of(text: &str) -> Vec<String> {
    let cleaned = crate::text::clean_text(text);
    let trimmed = cleaned.trim();
    let body = if trimmed.is_empty() { EMPTY } else { trimmed };
    crate::text::expand_tabs(body, crate::text::tab_width())
        .split('\n')
        .map(str::to_owned)
        .collect()
}

/// The widest line of a cell's text, in columns, and never wider than the cell can hold.
///
/// What a cell says, one entry per row, with the one difference an open cell makes.
///
/// A settled cell with no words says `(empty)`: it keeps its place in the drawing and says so. A cell
/// being typed into says exactly what has been typed, which for a cell opened a moment ago is nothing
/// at all — an empty box, not a box announcing that it is empty.
#[must_use]
pub fn lines_of_node(node: &Node) -> Vec<String> {
    if let Some(preview) = node.preview.as_deref() {
        let text = crate::text::clean_text(preview);
        return crate::text::expand_tabs(&text, crate::text::tab_width())
            .split('\n')
            .map(str::to_owned)
            .collect();
    }
    lines_of(&node.text)
}

/// The children count a folded cell wears, `"+3"`, or nothing when it is open.
#[must_use]
pub fn fold_note(node: &Node) -> String {
    if node.children.is_empty() || !node.collapsed {
        return String::new();
    }
    format!("+{}", node.children.len())
}

/// The columns a mark takes at the left of its cell: the glyph and a space after it.
///
/// A cell another instance has open wears a lock in that place instead, so it takes the room the
/// wider of the two needs: a cell whose mark is one letter grows to hold the lock, and one with an
/// emoji mark already has the room.
#[must_use]
pub fn mark_cells(node: &Node) -> i32 {
    mark_cells_taken(node, false)
}

/// The same, with a lock standing where the mark would go.
#[must_use]
pub fn mark_cells_taken(node: &Node, taken: bool) -> i32 {
    let mark = if node.mark.is_empty() {
        0
    } else {
        i32::try_from(text_width(&clean_mark(&node.mark)) + 1).unwrap_or(0)
    };
    if taken {
        let lock = i32::try_from(text_width(LOCK) + 1).unwrap_or(0);
        return mark.max(lock);
    }
    mark
}

/// Whether this cell is one another instance has open.
fn is_taken(node: &Node, taken: &[String]) -> bool {
    taken.iter().any(|id| id == &node.id)
}

/// A mark with the control characters removed, which is what a word processor puts in by accident.
#[must_use]
pub fn clean_mark(mark: &str) -> String {
    mark.chars().filter(|ch| !ch.is_control()).collect()
}

/// How wide a cell's box is.
#[must_use]
pub fn box_width(node: &Node, walls: bool) -> i32 {
    box_width_taken(node, walls, false)
}

/// The same, with a lock standing in the cell's mark column when another instance has it open.
#[must_use]
pub fn box_width_taken(node: &Node, walls: bool, taken: bool) -> i32 {
    let edge = if walls { 2 } else { 0 };
    let widest = lines_of_node(node)
        .iter()
        .map(|line| i32::try_from(text_width(line)).unwrap_or(0))
        .max()
        .unwrap_or(0);
    let mut width = widest + 2 * PAD + edge + mark_cells_taken(node, taken);
    let note = fold_note(node);
    if !note.is_empty() {
        width += i32::try_from(text_width(&note)).unwrap_or(0) + PAD;
    }
    width
}

/// How tall a cell's box is: a border, the text, and a border, or only the text without walls.
#[must_use]
pub fn box_height(node: &Node, walls: bool) -> i32 {
    i32::try_from(lines_of_node(node).len()).unwrap_or(1) + if walls { 2 } else { 0 }
}

/// How tall a subtree is when its children stack vertically (the sideways shapes).
#[must_use]
pub fn subtree_height(node: &Node, gap_y: i32, walls: bool) -> i32 {
    let own = box_height(node, walls);
    if node.collapsed || node.children.is_empty() {
        return own;
    }
    let total: i32 = node
        .children
        .iter()
        .map(|child| subtree_height(child, gap_y, walls))
        .sum::<i32>()
        + gap_y * i32::try_from(node.children.len() - 1).unwrap_or(0);
    own.max(total)
}

fn place_children(
    layout: &mut Layout,
    measured: &HashMap<String, Metrics>,
    parent: &Placed,
    children: &[Node],
    side: i32,
    gaps: Gaps,
    flow: Flow,
) {
    if children.is_empty() {
        return;
    }
    let near_x = if side > 0 {
        parent.x + parent.w + gaps.x
    } else {
        parent.x - gaps.x
    };
    let heights: Vec<i32> = children
        .iter()
        .map(|child| measured[&child.id].subtree)
        .collect();
    let total: i32 =
        heights.iter().sum::<i32>() + gaps.y * i32::try_from(heights.len() - 1).unwrap_or(0);
    let mut top = parent.cy() - floor_div(total, 2);
    for (child, height) in children.iter().zip(heights.iter()) {
        place_subtree(
            layout,
            measured,
            child,
            near_x,
            top + height / 2,
            side,
            parent.depth + 1,
            gaps,
            flow,
        );
        top += height + gaps.y;
    }
}

#[allow(clippy::too_many_arguments)]
fn place_subtree(
    layout: &mut Layout,
    measured: &HashMap<String, Metrics>,
    node: &Node,
    x: i32,
    cy: i32,
    side: i32,
    depth: usize,
    gaps: Gaps,
    flow: Flow,
) {
    let Metrics { w, h, .. } = measured[&node.id];
    let left = if side > 0 { x } else { x - w };
    let box_ = Placed {
        id: node.id.clone(),
        x: left,
        y: cy - h / 2,
        w,
        h,
        depth,
        side,
        flow,
    };
    layout.insert(box_.clone());
    if !node.children.is_empty() && !node.collapsed {
        place_children(layout, measured, &box_, &node.children, side, gaps, flow);
    }
}

/// Place an outline: every cell below its parent, one indent to the right, depth first.
fn place_column(layout: &mut Layout, measured: &HashMap<String, Metrics>, root: &Node, gaps: Gaps) {
    let mut row = 0;
    let mut pending: Vec<(&Node, i32, usize)> = vec![(root, 0, 0)];
    while let Some((node, x, depth)) = pending.pop() {
        let Metrics { w, h, .. } = measured[&node.id];
        layout.insert(Placed {
            id: node.id.clone(),
            x,
            y: row,
            w,
            h,
            depth,
            side: 1,
            flow: Flow::Column,
        });
        row += h + gaps.y;
        if !node.children.is_empty() && !node.collapsed {
            // pushed reversed, because they come off the end of one stack
            for child in node.children.iter().rev() {
                pending.push((child, x + gaps.x, depth + 1));
            }
        }
    }
}

/// Place a whole pyramid (flow down) or bush (flow up).
fn place_stack(
    layout: &mut Layout,
    measured: &HashMap<String, Metrics>,
    root: &Node,
    gaps: Gaps,
    flow: Flow,
) {
    let mut offsets: HashMap<String, i32> = HashMap::new();
    let mut depths: HashMap<String, usize> = HashMap::new();
    stack_outline(root, 0, gaps, measured, &mut offsets, &mut depths);

    // A level is as tall as its tallest cell, so a cell with three lines does not overlap the
    // level below it.
    let mut level_height: HashMap<usize, i32> = HashMap::new();
    for node in root.walk() {
        let depth = depths.get(&node.id).copied().unwrap_or(0);
        let entry = level_height.entry(depth).or_insert(0);
        *entry = (*entry).max(measured[&node.id].h);
    }
    let deepest = level_height.keys().copied().max().unwrap_or(0);
    let mut top_of: HashMap<usize, i32> = HashMap::new();
    let mut running = 0;
    for depth in 0..=deepest {
        top_of.insert(depth, running);
        running += level_height.get(&depth).copied().unwrap_or(0) + gaps.y;
    }

    let mut centres: HashMap<String, i32> = HashMap::new();
    centres.insert(root.id.clone(), 0);
    let mut pending: Vec<&Node> = vec![root];
    while let Some(node) = pending.pop() {
        let centre = centres[&node.id];
        let Metrics { w, h, .. } = measured[&node.id];
        let depth = depths[&node.id];
        let top = top_of.get(&depth).copied().unwrap_or(0);
        // Downwards a level starts at its top, upwards it ends at its bottom.
        let y = if flow == Flow::Down {
            top
        } else {
            -(top + level_height.get(&depth).copied().unwrap_or(h))
        };
        layout.insert(Placed {
            id: node.id.clone(),
            x: centre - floor_div(w, 2),
            y,
            w,
            h,
            depth,
            side: 1,
            flow,
        });
        for child in &node.children {
            if let Some(offset) = offsets.get(&child.id) {
                centres.insert(child.id.clone(), centre + offset);
                pending.push(child);
            }
        }
    }
}

/// Distance from the right edge of one subtree to the left edge of the next.
fn separation(gaps: Gaps, level: usize) -> i32 {
    if gaps.x < 0 && level > 0 {
        return 2; // one blank column: enough to read as two walls, not one
    }
    gaps.x + 1
}

/// Pack a subtree with its own centre at column 0, and answer its outline.
fn stack_outline(
    node: &Node,
    depth: usize,
    gaps: Gaps,
    measured: &HashMap<String, Metrics>,
    offsets: &mut HashMap<String, i32>,
    depths: &mut HashMap<String, usize>,
) -> HashMap<usize, (i32, i32)> {
    let w = measured[&node.id].w;
    let half = floor_div(w, 2);
    depths.insert(node.id.clone(), depth);
    let own = (-half, w - 1 - half);

    if node.collapsed || node.children.is_empty() {
        return HashMap::from([(0, own)]);
    }

    let mut placed: HashMap<usize, (i32, i32)> = HashMap::new();
    let mut columns: Vec<i32> = Vec::new();
    for (index, child) in node.children.iter().enumerate() {
        let outline = stack_outline(child, depth + 1, gaps, measured, offsets, depths);
        let mut shift = 0;
        if index > 0 {
            for (level, (left, _right)) in &outline {
                if let Some(reached) = placed.get(level) {
                    shift = shift.max(reached.1 + separation(gaps, *level) - left);
                }
            }
        }
        columns.push(shift);
        for (level, (left, right)) in outline {
            let moved = (left + shift, right + shift);
            placed.insert(
                level,
                match placed.get(&level) {
                    None => moved,
                    Some(reached) => (reached.0.min(moved.0), reached.1.max(moved.1)),
                },
            );
        }
    }

    let middle = floor_div(columns[0] + columns[columns.len() - 1], 2);
    for (child, column) in node.children.iter().zip(columns.iter()) {
        offsets.insert(child.id.clone(), column - middle);
    }

    let mut outline = HashMap::from([(0, own)]);
    for (level, (left, right)) in placed {
        outline.insert(level + 1, (left - middle, right - middle));
    }
    outline
}

/// Python's `//` floors towards minus infinity; Rust's `/` truncates towards zero.
const fn floor_div(value: i32, by: i32) -> i32 {
    value.div_euclid(by)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn node(text: &str, children: Vec<Node>) -> Node {
        Node {
            id: String::new(),
            text: text.to_owned(),
            mark: String::new(),
            collapsed: false,
            preview: None,
            children,
        }
    }

    #[test]
    fn the_default_gaps_are_five_columns_and_one_row() {
        let gaps = gaps_for(0, Shape::Branch);
        assert_eq!((gaps.x, gaps.y, gaps.walls), (GAP_X, GAP_Y, true));
    }

    #[test]
    fn the_tight_end_takes_the_walls_away() {
        let gaps = gaps_for(-3, Shape::Branch);
        assert!(!gaps.walls);
    }

    #[test]
    fn a_box_is_its_longest_line_plus_its_edges() {
        let cell = node("hello", Vec::new());
        assert_eq!(
            box_width(&cell, true),
            5 + 2 * PAD + 2,
            "text, padding, two walls"
        );
        assert_eq!(box_height(&cell, true), 3);
        assert_eq!(
            box_width(&cell, false),
            5 + 2 * PAD,
            "the padding stays, the walls go"
        );
        assert_eq!(box_height(&cell, false), 1);
    }

    #[test]
    fn an_empty_cell_says_so_and_a_folded_one_wears_its_count() {
        let empty = node("   ", Vec::new());
        assert_eq!(lines_of(&empty.text), vec![EMPTY.to_owned()]);
        let mut folded = node("parent", vec![node("a", Vec::new()), node("b", Vec::new())]);
        folded.collapsed = true;
        assert_eq!(fold_note(&folded), "+2");
        assert!(box_width(&folded, true) > box_width(&node("parent", Vec::new()), true));
    }

    #[test]
    fn a_single_cell_lays_out_to_its_own_box() {
        let root = node("spoider", Vec::new());
        let layout = compute(&root, 0, Shape::Branch);
        assert_eq!((layout.width, layout.height), (box_width(&root, true), 3));
        assert_eq!(layout.boxes.len(), 1);
    }
}
