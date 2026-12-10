//! The picture: a layout turned into styled cells.
//!
//! This is where a tree stops being a tree and becomes a drawing. Everything it needs is already
//! decided — where the boxes are, how wide, which side their children hang from — so the work here is
//! the two things a drawing has that a layout does not: the walls, and the lines between them.
//!
//! A border is drawn as four connections rather than four characters, and a link is drawn into the
//! empty cells between two boxes; `Grid::finalize` decides what a cell with three connections looks
//! like. That is what lets a shared wall read as a wall and a crossing as a crossing.

use crate::grid::{DOWN, Grid, LEFT, RIGHT, UP};
use crate::layout::{
    Flow, LOCK, Layout, PAD, Placed, clean_mark, fold_note, lines_of_node, mark_cells,
};
use crate::text::text_width;
use crate::{Colours, Document, Node};

/// Where each parent's vertical spine runs, by parent and column: the top and bottom row it covers.
pub type Spines = std::collections::HashMap<(String, i32), (i32, i32)>;

/// The ANSI colours a cell may wear, in the order a depth walks them.
pub const DEPTH_COLOURS: [&str; 6] = ["cyan", "green", "yellow", "magenta", "blue", "red"];

/// The colour a link is drawn in.
pub const LINK_COLOUR: &str = "bright_black";

/// The arrow that points at each wall of a cell.
pub const DROP_ARROWS: [(&str, char); 4] =
    [("top", '^'), ("bottom", 'v'), ("left", '<'), ("right", '>')];

/// A cell being typed into, as the picture needs it: the words, where the caret is, and what is
/// selected.
///
/// The document holds what a map says; this holds what one reader is doing to one cell right now,
/// which is why it comes in through `Frame` rather than living on a node.
#[derive(Debug, Clone, Copy)]
pub struct Editing<'a> {
    pub id: &'a str,
    /// The text as typed so far.
    pub text: &'a str,
    /// Where the caret stands in the text, in characters.
    pub caret: usize,
    /// The selected span in the text, in characters.
    pub selection: Option<(usize, usize)>,
    /// Whether the caret overwrites the letter under it.
    pub overwrite: bool,
}

/// Everything the picture needs that is not in the document.
#[derive(Debug, Clone)]
pub struct Frame<'a> {
    /// The cells drawn as selected.
    pub selected: Vec<String>,
    /// The one of those the cursor is on.
    pub lead: Option<String>,
    /// What a find is looking for.
    pub query: &'a str,
    /// How far the colours are shifted, which is what tells two panes apart.
    pub depth_shift: i32,
    /// Cells another instance has open: they wear a lock where their mark would go.
    pub taken: Vec<String>,
    /// Whether a lock is drawn at all.
    pub lock: bool,
    /// The cell a drag would land on.
    pub drop: Option<String>,
    /// The wall of that cell its connector comes through.
    pub drop_side: Option<&'a str>,
    /// The cells a picture is worth keeping, as (left, top, right, bottom).
    pub window: Option<(i32, i32, i32, i32)>,
    pub editing: Option<Editing<'a>>,
}

impl Default for Frame<'_> {
    fn default() -> Self {
        Self {
            selected: Vec::new(),
            lead: None,
            query: "",
            depth_shift: 0,
            taken: Vec::new(),
            lock: true,
            drop: None,
            drop_side: None,
            window: None,
            editing: None,
        }
    }
}

/// The ANSI colour a cell wears, or None for the terminal's default foreground.
///
/// `depth` colours a whole level alike: everything at the same depth matches. `family` colours a
/// whole subtree alike: every cell under the nth first-level branch wears one colour, so cells of
/// different depths in one branch agree and cells at the same depth in different branches do not.
/// The root and the first level read the same either way, and a family is offset past the first
/// level's colour so no branch wears the colour of its own parent row.
#[must_use]
pub fn cell_colour(mode: Colours, depth: usize, family: i32) -> Option<&'static str> {
    if depth == 0 {
        return None;
    }
    if mode == Colours::Family && depth >= 2 && family >= 0 {
        let index = (family as usize + 1) % DEPTH_COLOURS.len();
        return Some(DEPTH_COLOURS[index]);
    }
    Some(DEPTH_COLOURS[(depth - 1) % DEPTH_COLOURS.len()])
}

/// ANSI colour names only — the terminal palette decides the actual colour.
///
/// `colour` is None for the root, which keeps the terminal's default foreground; selection is a
/// reverse video block, which inverts whatever fg/bg the terminal is already using. No bold
/// anywhere: a terminal fakes it by emboldening the user's own face, which smears the glyphs.
#[must_use]
pub fn node_style(colour: Option<&str>, selected: bool) -> String {
    let mut parts: Vec<&str> = colour.into_iter().collect();
    if selected {
        parts.push("reverse");
    }
    parts.join(" ")
}

/// Build the picture of a whole map.
#[must_use]
pub fn build(document: &Document, layout: &Layout, frame: &Frame) -> Grid {
    let mut grid = Grid::new(layout.width, layout.height);
    grid.window = frame.window;

    // who is whose parent, and what each cell says: the layout carries boxes, the document carries
    // the words, and the picture needs both at once
    let mut nodes: std::collections::HashMap<&str, &Node> = std::collections::HashMap::new();
    let mut parents: std::collections::HashMap<&str, &str> = std::collections::HashMap::new();
    fn walk<'a>(
        node: &'a Node,
        parent: Option<&'a str>,
        nodes: &mut std::collections::HashMap<&'a str, &'a Node>,
        parents: &mut std::collections::HashMap<&'a str, &'a str>,
    ) {
        nodes.insert(node.id.as_str(), node);
        if let Some(parent) = parent {
            parents.insert(node.id.as_str(), parent);
        }
        for child in &node.children {
            walk(child, Some(node.id.as_str()), nodes, parents);
        }
    }
    walk(&document.root, None, &mut nodes, &mut parents);

    let chosen: Vec<&str> = frame.selected.iter().map(String::as_str).collect();
    let drop = frame.drop.as_deref();

    // A wall two boxes share keeps the style of whoever claims the cell first, so the cells the
    // cursor is on go first: at the tight spacings their walls run through their neighbours', and a
    // highlighted cell has to carry its whole perimeter in its own colour rather than in whichever
    // box happened to be drawn before it.
    let mut boxes: Vec<&Placed> = layout
        .boxes
        .iter()
        .filter(|box_| frame.window.is_none_or(|window| visible(box_, window)))
        .collect();
    boxes.sort_by_key(|box_| (!chosen.contains(&box_.id.as_str()), box_.y, box_.x));

    for box_ in boxes {
        let editing = frame.editing.filter(|editing| editing.id == box_.id);
        let colour = cell_colour(
            document.colours,
            box_.depth,
            layout.families.get(&box_.id).copied().unwrap_or(-1),
        );
        let chosen_here = chosen.contains(&box_.id.as_str()) && editing.is_none();
        let lead_here = frame.lead.as_deref() == Some(box_.id.as_str());
        let mut frame_style = node_style(colour, chosen_here);
        // Selection is a block around the cell, never over its text: inverting the letters fights
        // the terminal's own colours, and an emoji mark comes out as a block of reversed picture
        // instead of a star. With the walls gone there is no block left to draw, so the cursor's
        // cell inverts and nothing else does. A run of selected cells is filled in, all but the one
        // the cursor is on: that one keeps the walls reversed and its text plain.
        let inside = node_style(
            colour,
            if !layout.walls {
                chosen_here
            } else {
                chosen_here && !lead_here
            },
        );
        if Some(box_.id.as_str()) == drop {
            // the cell the press would land on: the terminal's default foreground, walls and text,
            // with no reverse and no depth colour — a lit destination, not a member of the set
            frame_style = node_style(None, false);
        }
        let inside = if Some(box_.id.as_str()) == drop {
            frame_style.clone()
        } else {
            inside
        };
        draw_box(
            &mut grid,
            box_,
            nodes[box_.id.as_str()],
            (&frame_style, &inside),
            frame,
            editing,
            layout.walls,
        );
    }

    // The destination's wall: blocks, and a reversed arrow in the middle of it. Held until after the
    // links are drawn, because a link is drawn into that same wall and would paint over the arrow it
    // is supposed to point at.
    let mut wall: Vec<(i32, i32, char, bool)> = Vec::new();
    if let (Some(drop), Some(side)) = (drop, frame.drop_side) {
        if layout.walls {
            if let Some(landed) = layout.box_of(drop) {
                wall = drop_wall(landed, side);
            }
        }
    }

    // One vertical spine per parent per side, shared by all its children: drawing a separate line
    // from the parent down to each child costs n(n+1)/2 cells for n children.
    let mut spines: std::collections::HashMap<(String, i32), (i32, i32)> =
        std::collections::HashMap::new();
    for box_ in &layout.boxes {
        if nodes[box_.id.as_str()].collapsed {
            continue;
        }
        if box_.flow == Flow::Column {
            // an outline hangs every child off one trunk, so the fan is drawn once for the parent
            let below: Vec<&Placed> = layout
                .boxes
                .iter()
                .filter(|child| parents.get(child.id.as_str()).copied() == Some(box_.id.as_str()))
                .collect();
            if frame
                .window
                .is_some_and(|window| !below.iter().any(|child| link_visible(box_, child, window)))
            {
                continue;
            }
            draw_column_links(&mut grid, box_, &below, layout.walls);
            continue;
        }
        for child in &layout.boxes {
            if parents.get(child.id.as_str()).copied() != Some(box_.id.as_str()) {
                continue;
            }
            if frame
                .window
                .is_some_and(|window| !link_visible(box_, child, window))
            {
                continue;
            }
            draw_link(
                &mut grid,
                box_,
                child,
                layout.walls,
                Some(&mut spines),
                &layout.bands,
            );
        }
    }
    for ((_, column), (top, bottom)) in &spines {
        vertical(&mut grid, *top, *bottom, *column);
    }
    grid.finalize(); // the edges become glyphs here, and would paint over the wall if it came first
    for (x, y, ch, reversed) in wall {
        // the arrow is the one cell turned round, so the eye finds the middle of the wall at once
        grid.put(x, y, &ch.to_string(), &node_style(None, reversed));
    }
    grid
}

/// Draw a box as four walls that know which way they continue.
fn draw_box(
    grid: &mut Grid,
    box_: &Placed,
    node: &Node,
    styles: (&str, &str),
    frame: &Frame,
    editing: Option<Editing>,
    walls: bool,
) {
    let (style, inside) = styles;
    let left = box_.x;
    let right = box_.x + box_.w - 1;
    let top = box_.y;
    let bottom = box_.y + box_.h - 1;

    if walls {
        for x in (left + 1)..right {
            grid.add_edge(x, top, LEFT | RIGHT, style);
        }
        grid.add_edge(left, top, RIGHT | DOWN, style);
        grid.add_edge(right, top, LEFT | DOWN, style);
        for y in (top + 1)..bottom {
            grid.add_edge(left, y, UP | DOWN, style);
            grid.add_edge(right, y, UP | DOWN, style);
        }
        for x in (left + 1)..right {
            grid.add_edge(x, bottom, LEFT | RIGHT, style);
        }
        grid.add_edge(left, bottom, RIGHT | UP, style);
        grid.add_edge(right, bottom, LEFT | UP, style);

        if editing.is_some() {
            // the cell being typed into: its left wall becomes one solid column, in the colour the
            // cell wears rather than in reversed video
            let colour = style.replace(" reverse", "").trim().to_owned();
            for y in top..=bottom {
                grid.edited.insert((left, y), colour.clone());
            }
        }
    }

    let inner = if walls { box_.w - 2 } else { box_.w };
    // the row carries its own padding, so the run starts at the first inner column
    let text_x = if walls { left + 1 } else { left };
    let text_y = if walls { top + 1 } else { top };
    let taken = frame.taken.contains(&box_.id);
    let shift = mark_cells_taken(node, taken);
    // an inverted cell keeps its mark out of the inversion: a picture has no colours to swap, only
    // colours to ruin
    let plain: String = inside
        .split_whitespace()
        .filter(|part| *part != "reverse" && *part != "underline")
        .collect::<Vec<&str>>()
        .join(" ");

    let lines = lines_of_node(node);
    for (index, text) in lines.iter().enumerate() {
        let pad = PAD + shift;
        let width = i32::try_from(text_width(text)).unwrap_or(0);
        let fill = (inner - pad - width).max(0);
        let row = format!(
            "{}{}{}",
            " ".repeat(pad.max(0) as usize),
            text,
            " ".repeat(fill as usize)
        );
        let mut mask = mask_of(&row, frame.query);
        if let Some(span) = selection_span(editing, index as i32, shift) {
            let start = (PAD + span.0) as usize;
            let end = (PAD + span.1).min(i32::try_from(mask.len()).unwrap_or(0));
            for column in start..(end.max(0) as usize) {
                if column < mask.len() {
                    mask[column] = true;
                }
            }
        }
        grid.put_text(text_x, text_y + index as i32, &row, inside, Some(&mask));
    }

    // The folded count stands at the far right of the box, on the row the mark would wear: the middle
    // of the text, so a cell of three lines says it from its own centre. It wears the link colour,
    // which is what makes it read as a number about the structure rather than part of the text.
    let note = fold_note(node);
    if !note.is_empty() {
        let note_width = i32::try_from(text_width(&note)).unwrap_or(0);
        grid.put_text(
            text_x + inner - note_width - PAD,
            text_y + mark_row(node),
            &note,
            LINK_COLOUR,
            None,
        );
    }
    if taken {
        // the lock stands where the mark would, and says what the map is doing rather than what
        // somebody decided, so it wears the colour a note about the structure wears
        if frame.lock {
            grid.put_text(
                text_x + PAD,
                text_y + mark_row(node),
                LOCK,
                LINK_COLOUR,
                None,
            );
        }
    } else if !node.mark.is_empty() {
        let mark = clean_mark(&node.mark);
        let style = if inside.contains("reverse") {
            plain.as_str()
        } else {
            inside
        };
        grid.put_text(text_x + PAD, text_y + mark_row(node), &mark, style, None);
    }

    if let Some(editing) = editing {
        if let Some(at) = caret_cell(box_, node, editing, walls) {
            grid.caret = Some((at.0, at.1, editing.overwrite));
        }
    }
}

/// Which row of the text the mark stands beside: the middle one, upper when even.
#[must_use]
pub fn mark_row(node: &Node) -> i32 {
    i32::try_from(lines_of_node(node).len().saturating_sub(1) / 2).unwrap_or(0)
}

/// The columns a mark takes at the left of its cell, with a lock standing in for it when the cell is
/// open in another instance.
fn mark_cells_taken(node: &Node, taken: bool) -> i32 {
    let mark = mark_cells(node);
    if taken {
        let lock = i32::try_from(text_width(LOCK) + 1).unwrap_or(0);
        return mark.max(lock);
    }
    mark
}

/// The grid cell the caret of a cell being typed into hangs in.
#[must_use]
pub fn caret_cell(box_: &Placed, node: &Node, editing: Editing, walls: bool) -> Option<(i32, i32)> {
    let text = editing.text;
    let caret = editing.caret.min(text.chars().count());
    let before: String = text.chars().take(caret).collect();
    let line = before.matches('\n').count();
    // how far into its line the caret sits, in cells: the column the words before it take up
    let column = match before.rfind('\n') {
        Some(at) => text_width(&before[at + 1..]),
        None => text_width(&before),
    };
    let left = if walls { box_.x + 1 } else { box_.x };
    let top = if walls { box_.y + 1 } else { box_.y };
    Some((
        left + PAD + mark_cells(node) + i32::try_from(column).unwrap_or(0),
        top + i32::try_from(line).unwrap_or(0),
    ))
}

/// The selected columns of display line `line`, in cells, or None.
fn selection_span(editing: Option<Editing>, line: i32, shift: i32) -> Option<(i32, i32)> {
    let editing = editing?;
    let (start, end) = editing.selection?;
    let text = editing.text;
    let rows: Vec<&str> = text.split('\n').collect();
    let line = usize::try_from(line).ok()?;
    if line >= rows.len() {
        return None;
    }
    let offset: usize = rows[..line].iter().map(|row| row.chars().count() + 1).sum();
    let end_of_line = offset + rows[line].chars().count();
    let low = start.max(offset);
    let high = end.min(end_of_line);
    if low >= high {
        return None;
    }
    let left = text_width(
        &text
            .chars()
            .skip(offset)
            .take(low - offset)
            .collect::<String>(),
    );
    let right = text_width(
        &text
            .chars()
            .skip(offset)
            .take(high - offset)
            .collect::<String>(),
    );
    Some((
        i32::try_from(left).unwrap_or(0) + shift,
        i32::try_from(right).unwrap_or(0) + shift,
    ))
}

/// The clusters a find matched in one row.
fn mask_of(row: &str, query: &str) -> Vec<bool> {
    let mut mask = vec![false; row.chars().count()];
    if query.is_empty() {
        return mask;
    }
    let haystack: Vec<char> = row.chars().flat_map(|ch| ch.to_lowercase()).collect();
    let needle: Vec<char> = query.chars().flat_map(|ch| ch.to_lowercase()).collect();
    if needle.len() > haystack.len() {
        return mask;
    }
    let mut at = 0;
    while at + needle.len() <= haystack.len() {
        if haystack[at..at + needle.len()] == needle[..] {
            for index in at..at + needle.len() {
                if index < mask.len() {
                    mask[index] = true;
                }
            }
            at += needle.len();
        } else {
            at += 1;
        }
    }
    mask
}

fn visible(box_: &Placed, window: (i32, i32, i32, i32)) -> bool {
    let (left, top, right, bottom) = window;
    box_.x < right && box_.x + box_.w > left && box_.y < bottom && box_.y + box_.h > top
}

/// How far a link reaches outside the two boxes it joins: it leaves one wall and arrives at the
/// other, and its elbow stands up to three columns past a wall.
const LINK_REACH_X: i32 = 3;
const LINK_REACH_Y: i32 = 1;

fn link_visible(parent: &Placed, child: &Placed, window: (i32, i32, i32, i32)) -> bool {
    let (left, top, right, bottom) = window;
    let x0 = parent.x.min(child.x) - LINK_REACH_X;
    let x1 = (parent.x + parent.w).max(child.x + child.w) + LINK_REACH_X;
    let y0 = parent.y.min(child.y) - LINK_REACH_Y;
    let y1 = (parent.y + parent.h).max(child.y + child.h) + LINK_REACH_Y;
    x0 < right && x1 > left && y0 < bottom && y1 > top
}

fn draw_link(
    grid: &mut Grid,
    parent: &Placed,
    child: &Placed,
    walls: bool,
    mut spines: Option<&mut Spines>,
    bands: &std::collections::HashMap<usize, (i32, i32)>,
) {
    if child.flow == Flow::Down || child.flow == Flow::Up {
        draw_stack_link(grid, parent, child, child.flow, walls, bands);
        return;
    }
    let (start, end, leave_from, arrive_at, leaves, arrives, mid) = if child.flow == Flow::Right {
        let start = parent.x + parent.w;
        let end = child.x - 1;
        let mid = (start + 2).min((start + 1).max(end));
        (
            start,
            end,
            parent.x + parent.w - 1,
            child.x,
            RIGHT,
            LEFT,
            mid,
        )
    } else {
        let start = parent.x - 1;
        let end = child.x + child.w;
        let mid = (start - 2).max((start - 1).min(end));
        (
            start,
            end,
            parent.x,
            child.x + child.w - 1,
            LEFT,
            RIGHT,
            mid,
        )
    };

    let points = [
        (start, centre_y(parent)),
        (mid, centre_y(parent)),
        (mid, centre_y(child)),
        (end, centre_y(child)),
    ];
    for pair in points.windows(2) {
        let ((x1, y1), (x2, y2)) = (pair[0], pair[1]);
        if y1 == y2 {
            horizontal(grid, x1, x2, y1);
        } else if let Some(spines) = spines.as_deref_mut() {
            // the vertical is shared with every sibling: widen this parent's spine
            let key = (parent.id.clone(), mid);
            let (top, bottom) = spines
                .get(&key)
                .copied()
                .unwrap_or((centre_y(parent), centre_y(parent)));
            spines.insert(key, (top.min(y1).min(y2), bottom.max(y1).max(y2)));
        } else {
            vertical(grid, y1, y2, x1);
        }
    }

    // The line leaves one wall and arrives at the other, and both become a T pointing at it — the
    // same treatment the stacked shapes get. Without this the connector stops a column short of the
    // box and reads as unattached.
    if walls {
        grid.add_edge(leave_from, centre_y(parent), leaves, LINK_COLOUR);
        grid.add_edge(arrive_at, centre_y(child), arrives, LINK_COLOUR);
    }
}

fn draw_column_links(grid: &mut Grid, parent: &Placed, children: &[&Placed], walls: bool) {
    let Some(first) = children.first() else {
        return;
    };
    let trunk = parent.x + i32::from(walls);
    let top = parent.y + parent.h;
    let bottom = children
        .iter()
        .map(|child| centre_y(child))
        .max()
        .unwrap_or(top);
    let clearance = children
        .iter()
        .map(|child| centre_y(child))
        .min()
        .unwrap_or(top)
        - top;
    for row in top..=bottom {
        let mut bits = 0;
        if row > top || clearance <= 0 {
            bits |= UP;
        }
        if row < bottom {
            bits |= DOWN;
        }
        grid.add_link(trunk, row, bits);
    }
    let _ = first;
    for child in children {
        if child.x - 1 > trunk {
            horizontal(grid, trunk, child.x - 1, centre_y(child));
        }
        if walls {
            grid.add_edge(child.x, centre_y(child), LEFT, LINK_COLOUR);
        }
    }
    if walls && clearance > 0 {
        // a shared row already carries the child's top wall; an edge there would bend it
        grid.add_edge(trunk, parent.y + parent.h - 1, DOWN, LINK_COLOUR);
    }
}

fn draw_stack_link(
    grid: &mut Grid,
    parent: &Placed,
    child: &Placed,
    flow: Flow,
    walls: bool,
    bands: &std::collections::HashMap<usize, (i32, i32)>,
) {
    let down = flow == Flow::Down;
    let step = if down { 1 } else { -1 };
    let parent_edge = if down {
        parent.y + parent.h - 1
    } else {
        parent.y
    };
    let child_edge = if down { child.y } else { child.y + child.h - 1 };
    let pband = bands.get(&parent.depth);
    let cband = bands.get(&child.depth);
    // the row the trunk turns in, and the last row it may reach: past the parent's band and before
    // the child's, so a cousin standing in its own band is never in the way
    let turn = match pband {
        None => parent_edge + step,
        Some(band) => {
            if down {
                band.1 + 1
            } else {
                band.0 - 1
            }
        }
    };
    let limit = match cband {
        None => child_edge - step,
        Some(band) => {
            if down {
                band.0 - 1
            } else {
                band.1 + 1
            }
        }
    };
    let room = (limit - turn) * step;

    if room < -1 {
        return; // the bands leave no room between them: nothing to draw
    }
    if room == -1 {
        // the boxes are a row apart: their borders point at each other
        if walls {
            grid.add_edge(
                centre_x(parent),
                parent_edge,
                if down { DOWN } else { UP },
                LINK_COLOUR,
            );
            grid.add_edge(
                centre_x(child),
                child_edge,
                if down { UP } else { DOWN },
                LINK_COLOUR,
            );
        }
        return;
    }

    let mid = turn + step * room.min(1);

    if room == 0 && centre_x(parent) == centre_x(child) {
        // one row between two cells whose centres line up: that row is the whole line
        if walls {
            grid.add_edge(centre_x(parent), turn, UP | DOWN, LINK_COLOUR);
        } else {
            grid.add_link(centre_x(parent), turn, UP | DOWN);
        }
    } else {
        // down the cell's own column to the turn, across, then down the child's column
        let points = [
            (centre_x(parent), parent_edge + step),
            (centre_x(parent), mid),
            (centre_x(child), mid),
            (centre_x(child), child_edge - step),
        ];
        for pair in points.windows(2) {
            let ((x1, y1), (x2, y2)) = (pair[0], pair[1]);
            if y1 == y2 {
                horizontal(grid, x1, x2, y1);
            } else {
                vertical(grid, y1, y2, x1);
            }
        }
    }

    if walls {
        grid.add_edge(
            centre_x(parent),
            parent_edge,
            if down { DOWN } else { UP },
            LINK_COLOUR,
        );
        grid.add_edge(
            centre_x(child),
            child_edge,
            if down { UP } else { DOWN },
            LINK_COLOUR,
        );
    }
}

fn horizontal(grid: &mut Grid, x1: i32, x2: i32, y: i32) {
    if x1 == x2 {
        return;
    }
    let step = if x2 > x1 { 1 } else { -1 };
    let (mut low, mut high) = (x1.min(x2), x1.max(x2));
    if let Some(window) = grid.window {
        if !(window.1 <= y && y < window.3) {
            return;
        }
        let Some((from, to)) = clip(x1, x2, window.0, window.2) else {
            return;
        };
        low = from;
        high = to;
        // A run the window cut short still leaves its line going, so the cell at the cut keeps that
        // direction: one more step at each cut end writes it, and the picture drops the cell outside.
        if low > x1.min(x2) {
            low -= 1;
        }
        if high < x1.max(x2) {
            high += 1;
        }
    }
    let (from, to) = if step > 0 { (low, high) } else { (high, low) };
    let mut x = from;
    while x != to {
        grid.add_link(x, y, if step > 0 { RIGHT } else { LEFT });
        grid.add_link(x + step, y, if step > 0 { LEFT } else { RIGHT });
        x += step;
    }
}

fn vertical(grid: &mut Grid, y1: i32, y2: i32, x: i32) {
    if y1 == y2 {
        return;
    }
    let step = if y2 > y1 { 1 } else { -1 };
    let (mut low, mut high) = (y1.min(y2), y1.max(y2));
    if let Some(window) = grid.window {
        if !(window.0 <= x && x < window.2) {
            return;
        }
        let Some((from, to)) = clip(y1, y2, window.1, window.3) else {
            return;
        };
        low = from;
        high = to;
        if low > y1.min(y2) {
            low -= 1;
        }
        if high < y1.max(y2) {
            high += 1;
        }
    }
    let (from, to) = if step > 0 { (low, high) } else { (high, low) };
    let mut y = from;
    while y != to {
        grid.add_link(x, y, if step > 0 { DOWN } else { UP });
        grid.add_link(x, y + step, if step > 0 { UP } else { DOWN });
        y += step;
    }
}

/// The cells of a run from `first` to `second` that lie in [low, high), low end first.
fn clip(first: i32, second: i32, low: i32, high: i32) -> Option<(i32, i32)> {
    let (start, end) = if first <= second {
        (first, second)
    } else {
        (second, first)
    };
    let start = start.max(low);
    let end = end.min(high - 1);
    (start <= end).then_some((start, end))
}

/// The cells of a box's wall, as full blocks, with the arrow of its side in the middle.
fn drop_wall(box_: &Placed, side: &str) -> Vec<(i32, i32, char, bool)> {
    let arrow = DROP_ARROWS
        .iter()
        .find(|(name, _)| *name == side)
        .map_or('v', |(_, glyph)| *glyph);
    if side == "left" || side == "right" {
        let x = if side == "left" {
            box_.x
        } else {
            box_.x + box_.w - 1
        };
        let rows: Vec<i32> = (box_.y..=(box_.y + box_.h - 1)).collect();
        let middle = rows[(box_.h / 2) as usize];
        return rows
            .into_iter()
            .map(|y| (x, y, if y == middle { arrow } else { '█' }, y == middle))
            .collect();
    }
    let y = if side == "top" {
        box_.y
    } else {
        box_.y + box_.h - 1
    };
    let columns: Vec<i32> = (box_.x..=(box_.x + box_.w - 1)).collect();
    let middle = columns[(box_.w / 2) as usize];
    columns
        .into_iter()
        .map(|x| (x, y, if x == middle { arrow } else { '█' }, x == middle))
        .collect()
}

fn centre_x(box_: &Placed) -> i32 {
    box_.x + box_.w / 2
}

fn centre_y(box_: &Placed) -> i32 {
    box_.y + box_.h / 2
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::layout::{Flow, Placed};

    fn placed(x: i32, y: i32) -> Placed {
        Placed {
            id: "cell".to_owned(),
            x,
            y,
            w: 17,
            h: 3,
            depth: 0,
            side: 1,
            flow: Flow::Right,
        }
    }

    fn node(text: &str) -> Node {
        Node {
            id: "cell".to_owned(),
            text: text.to_owned(),
            ..Node::default()
        }
    }

    #[test]
    fn the_caret_hangs_where_the_words_before_it_end() {
        let box_ = placed(3, 2);
        let node = node("hello world");
        let editing = Editing {
            id: "cell",
            text: "hello world",
            caret: 5,
            selection: None,
            overwrite: false,
        };
        // the box's text origin, then the words before the caret: `hello`
        assert_eq!(caret_cell(&box_, &node, editing, true), Some((10, 3)));
    }

    #[test]
    fn the_caret_follows_the_line_it_is_on() {
        let box_ = placed(0, 0);
        let node = node("ab\ncd");
        let editing = Editing {
            id: "cell",
            text: "ab\ncd",
            caret: 4,
            selection: None,
            overwrite: false,
        };
        assert_eq!(
            caret_cell(&box_, &node, editing, true),
            Some((1 + PAD + 1, 1 + 1))
        );
    }

    #[test]
    fn a_wide_glyph_counts_for_the_columns_it_takes() {
        let box_ = placed(0, 0);
        let node = node("❓ x");
        let editing = Editing {
            id: "cell",
            text: "❓ x",
            caret: 2,
            selection: None,
            overwrite: false,
        };
        // the glyph takes two columns and the space after it one: the caret sits past both
        let (x, _) = caret_cell(&box_, &node, editing, true).expect("a caret");
        assert_eq!(x, 1 + PAD + mark_cells(&node) + 3);
    }
}
