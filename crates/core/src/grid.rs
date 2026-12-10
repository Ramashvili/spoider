//! Characters and, underneath them, the geometry that produced them.
//!
//! A box border is stored as the set of directions that cell connects to — the bits the glyph table
//! is keyed by — rather than as a finished glyph. Two boxes that share a border row then merge the way walls
//! really would: `╰` and `╭` in one cell become `├`, instead of one box's rounded corner overwriting
//! the other's and leaving a notch.
//!
//! A style is a string of terminal words — `cyan`, `reverse` — because that is what the picture is
//! made of: names the terminal's own palette decides the colour of. Nothing here knows a hex value,
//! and a picture that did would come out wrong on somebody else's screen.

use std::collections::{HashMap, HashSet};

use crate::text::{cluster_width, clusters};

/// Right, down, left, up: what a border cell connects to.
pub const RIGHT: u8 = 1;
pub const DOWN: u8 = 2;
pub const LEFT: u8 = 4;
pub const UP: u8 = 8;

/// The glyph a set of connections is drawn with.
#[must_use]
pub fn box_glyph(bits: u8) -> Option<char> {
    let glyph = match bits {
        bits if bits == RIGHT | LEFT => '─',
        bits if bits == UP | DOWN => '│',
        bits if bits == RIGHT | DOWN => '╭',
        bits if bits == LEFT | DOWN => '╮',
        bits if bits == RIGHT | UP => '╰',
        bits if bits == LEFT | UP => '╯',
        bits if bits == RIGHT | LEFT | DOWN => '┬',
        bits if bits == RIGHT | LEFT | UP => '┴',
        bits if bits == UP | DOWN | RIGHT => '├',
        bits if bits == UP | DOWN | LEFT => '┤',
        bits if bits == RIGHT | LEFT | UP | DOWN => '┼',
        RIGHT | LEFT => '─',
        UP | DOWN => '│',
        _ => return None,
    };
    Some(glyph)
}

/// One drawn glyph: what it says, and how the terminal is told to draw it.
pub type Cell = (String, String);

/// A row of a picture: the glyphs, left to right.
pub type Row = Vec<Cell>;

#[derive(Debug, Clone, Default)]
pub struct Grid {
    /// The glyphs, by position.
    pub cells: HashMap<(i32, i32), Cell>,
    /// Borders, as the connections each cell makes, with the style of whoever claimed it first.
    pub edges: HashMap<(i32, i32), (u8, String)>,
    /// Links between a cell and its parent, which may pass through an empty cell.
    pub links: HashMap<(i32, i32), u8>,
    /// The columns a wide glyph takes up besides its first.
    pub wide: HashSet<(i32, i32)>,
    /// Cells a letter or a mark stands in. A border may join another border, and a link may pass
    /// through an empty cell, but neither may paint out what a cell says.
    pub text: HashSet<(i32, i32)>,
    /// The left wall of a cell being typed into, drawn as a solid block in the cell's own colour:
    /// a filled column says "this is the cell you are in".
    pub edited: HashMap<(i32, i32), String>,
    /// The cells a picture is worth keeping, as (left, top, right, bottom): a write outside it is
    /// dropped, so the picture costs the screen rather than the document. None keeps everything.
    pub window: Option<(i32, i32, i32, i32)>,
    /// Where the caret hangs, as (x, y, overwrite). The caret is a style rather than a character,
    /// so it is applied while the window is assembled, not drawn into the picture: moving it then
    /// costs a repaint instead of a whole map.
    pub caret: Option<(i32, i32, bool)>,
    pub width: i32,
    pub height: i32,
}

impl Grid {
    #[must_use]
    pub fn new(width: i32, height: i32) -> Self {
        Self {
            width,
            height,
            ..Self::default()
        }
    }

    fn seen(&self, x: i32, y: i32) -> bool {
        match self.window {
            None => true,
            Some((left, top, right, bottom)) => left <= x && x < right && top <= y && y < bottom,
        }
    }

    /// Put one glyph down.
    pub fn put(&mut self, x: i32, y: i32, ch: &str, style: &str) {
        if !self.seen(x, y) {
            return;
        }
        self.cells.insert((x, y), (ch.to_owned(), style.to_owned()));
    }

    /// Draw a run of text, advancing by each cluster's own width.
    ///
    /// A glyph and its selectors are one thing on screen: drawn a code point at a time, a variation
    /// selector takes a column of its own and every glyph after an emoji is out by one. `mask` marks
    /// the clusters a search found.
    pub fn put_text(&mut self, mut x: i32, y: i32, text: &str, style: &str, mask: Option<&[bool]>) {
        for (index, cluster) in clusters(text).into_iter().enumerate() {
            let width = cluster_width(cluster).max(1) as i32;
            let found = mask.is_some_and(|mask| mask.get(index).copied().unwrap_or(false));
            if self.seen(x, y) {
                let painted = if found {
                    marked(style)
                } else {
                    style.to_owned()
                };
                self.cells.insert((x, y), (cluster.to_owned(), painted));
                let says_something = !cluster.trim().is_empty();
                if says_something {
                    self.text.insert((x, y));
                }
                for extra in 1..width {
                    self.wide.insert((x + extra, y));
                    if says_something {
                        self.text.insert((x + extra, y));
                    }
                }
            }
            x += width;
        }
    }

    /// Join this cell to its neighbours in the given directions.
    ///
    /// Whoever claims a cell first keeps its style, so a wall that a link later joins stays in the
    /// colour of the box that owns it.
    pub fn add_edge(&mut self, x: i32, y: i32, bits: u8, style: &str) {
        if !self.seen(x, y) {
            return;
        }
        let entry = self
            .edges
            .entry((x, y))
            .or_insert_with(|| (0, style.to_owned()));
        entry.0 |= bits;
    }

    /// A link from a cell towards its parent: drawn where nothing else is drawn.
    pub fn add_link(&mut self, x: i32, y: i32, bits: u8) {
        if !self.seen(x, y) {
            return;
        }
        *self.links.entry((x, y)).or_insert(0) |= bits;
    }

    /// Turn the borders into glyphs, after everything has been drawn.
    pub fn finalize(&mut self) {
        // Borders first: a link never overwrites a wall it only meets. A border is one box's edge;
        // a letter is a cell saying something, and no edge paints it out.
        let edges: Vec<((i32, i32), (u8, String))> = self
            .edges
            .iter()
            .map(|(at, held)| (*at, held.clone()))
            .collect();
        for ((x, y), (bits, style)) in edges {
            if self.text.contains(&(x, y)) {
                continue;
            }
            if let Some(glyph) = box_glyph(bits) {
                self.cells.insert((x, y), (glyph.to_string(), style));
            }
        }
        for ((x, y), colour) in self.edited.clone() {
            self.cells.insert((x, y), ("█".to_owned(), colour));
        }
        for ((x, y), bits) in self.links.clone() {
            if self.cells.contains_key(&(x, y)) {
                continue;
            }
            if let Some(glyph) = box_glyph(bits) {
                self.cells
                    .insert((x, y), (glyph.to_string(), LINK_COLOR.to_owned()));
            }
        }
    }

    /// One glyph and its style, or nothing where the picture is empty.
    #[must_use]
    pub fn at(&self, x: i32, y: i32) -> Option<&Cell> {
        self.cells.get(&(x, y))
    }

    /// The style of one place, which is what a shell paints.
    #[must_use]
    pub fn style_at(&self, x: i32, y: i32) -> &str {
        self.cells
            .get(&(x, y))
            .map_or("", |(_, style)| style.as_str())
    }

    /// One row of the picture, left to right, as wide as the picture says.
    #[must_use]
    pub fn row(&self, y: i32) -> Row {
        (0..self.width)
            .map(|x| {
                self.cells
                    .get(&(x, y))
                    .cloned()
                    .unwrap_or_else(|| (" ".to_owned(), String::new()))
            })
            .collect()
    }
}

/// The colour a link between a cell and its parent is drawn in.
pub const LINK_COLOR: &str = "bright_black";

/// A found word is drawn as a block, like a selection.
///
/// Inside the selected cell the two blocks cancel out: the reader still sees the cell they picked,
/// and a search that found something there is reported by the counter instead.
fn marked(style: &str) -> String {
    if style.contains("reverse") {
        style.to_owned()
    } else if style.is_empty() {
        "reverse".to_owned()
    } else {
        format!("{style} reverse")
    }
}
