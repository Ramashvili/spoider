//! Write a map as an SVG: the picture the renderer already drew, as a file.
//!
//! Nothing here decides layout, colour or wording. `compose` takes the cells the renderer produced,
//! gives the cut stack a column of its own when asked, adds a caption, and moves the origin to zero
//! so a left branch is inside the picture rather than hanging off it. `sheet` turns that into text.

use crate::document::{Colours, Document, Node};
use crate::grid::Grid;
use crate::layout::{compute, compute_stack};
use crate::palette::{Font, Ink, Palette, ink};
use crate::picture::{Frame, build};
use crate::text::text_width;

/// Cell size in multiples of the type size, used only when a face will not say. A face that does
/// say gets its own advance and line height, so the boxes and the text agree.
pub const CELL_WIDTH: f64 = 0.6;
pub const CELL_HEIGHT: f64 = 1.4;

/// The type size a picture is drawn at. Not a question worth asking: every coordinate is a multiple
/// of it, so a different size writes the same drawing with bigger numbers.
pub const FONT_SIZE: f64 = 12.0;

/// Blank cells around the picture, and between the map and the stack column. Two, so a box edge is
/// visibly inside the picture rather than a hairline from its border.
pub const MARGIN: i32 = 5;
pub const GAP: i32 = 3;

/// One picture: the cells, the caption under them, and how to draw them.
pub struct Sheet {
    pub grid: Grid,
    pub caption: String,
    pub palette: Palette,
    pub font: Font,
}

impl Sheet {
    #[must_use]
    pub fn width(&self) -> i32 {
        self.grid.width
    }

    #[must_use]
    pub fn height(&self) -> i32 {
        self.grid.height
    }
}

/// The map, the stack beside it when asked for, and a caption counting what it holds.
///
/// There is no cursor and no search highlight: this is a picture of the document, so what a person
/// was doing when they asked for it leaves no trace in it.
#[must_use]
pub fn compose(document: &Document, palette: Palette, font: Font, with_stack: bool) -> Sheet {
    let layout = compute(&document.root, document.spacing, document.layout);
    let mut main = build(document, &layout, &Frame::default());
    normalise(&mut main);

    let entries: Vec<Node> = document.cut.iter().rev().cloned().collect();
    let panel = if with_stack && !entries.is_empty() {
        let mut stack = Document::empty(Node {
            id: "\u{0}stack".to_owned(),
            text: String::new(),
            children: entries.clone(),
            ..Node::default()
        });
        // the stack is drawn by depth, as the panel draws it
        stack.colours = Colours::Depth;
        let layer = compute_stack(&entries, document.spacing);
        let mut grid = build(&stack, &layer, &Frame::default());
        normalise(&mut grid);
        Some(grid)
    } else {
        None
    };

    let width = MARGIN * 2 + main.width + panel.as_ref().map_or(0, |panel| GAP + panel.width);
    let caption = counted(document.count(), "cell", "cells")
        + &panel.as_ref().map_or_else(String::new, |_| {
            format!(", {}", counted(entries.len(), "cut", "cuts"))
        });

    let mut picture = Grid::new(width, main.height + MARGIN * 3);
    paste(&mut picture, &main, MARGIN, MARGIN);
    if let Some(panel) = panel.as_ref() {
        paste(&mut picture, panel, MARGIN + main.width + GAP, MARGIN);
    }
    picture.put_text(
        MARGIN,
        MARGIN + main.height + MARGIN,
        &caption,
        "bright_black",
        None,
    );
    picture.finalize();
    // the canvas is measured from the cells that are really there, not from the arithmetic that
    // placed them: a picture whose right edge touches a box is a picture that lost its margin
    // somewhere no one was looking
    let grid = framed(&picture);
    Sheet {
        grid,
        caption,
        palette,
        font,
    }
}

/// The same picture with its top-left cell at (0, 0).
///
/// A layout is free to place a left branch at negative coordinates, which is right while a camera
/// decides what to show and wrong for a file: everything left of zero would be cut off the picture
/// instead of sitting in the margin.
fn normalise(grid: &mut Grid) {
    let mut points: Vec<(i32, i32)> = grid.cells.keys().copied().collect();
    points.extend(grid.edges.keys().copied());
    points.extend(grid.links.keys().copied());
    let Some(left) = points.iter().map(|(x, _)| *x).min() else {
        return;
    };
    let top = points.iter().map(|(_, y)| *y).min().unwrap_or(0);
    if left == 0 && top == 0 {
        return;
    }
    let right = points.iter().map(|(x, _)| *x).max().unwrap_or(0);
    let bottom = points.iter().map(|(_, y)| *y).max().unwrap_or(0);
    let mut out = Grid::new(right - left + 1, bottom - top + 1);
    for (at, cell) in &grid.cells {
        out.cells.insert((at.0 - left, at.1 - top), cell.clone());
    }
    for (at, edge) in &grid.edges {
        out.edges.insert((at.0 - left, at.1 - top), edge.clone());
    }
    for (at, link) in &grid.links {
        out.links.insert((at.0 - left, at.1 - top), *link);
    }
    for at in &grid.wide {
        out.wide.insert((at.0 - left, at.1 - top));
    }
    for at in &grid.text {
        out.text.insert((at.0 - left, at.1 - top));
    }
    *grid = out;
}

fn paste(target: &mut Grid, source: &Grid, at_x: i32, at_y: i32) {
    for (at, cell) in &source.cells {
        target
            .cells
            .insert((at_x + at.0, at_y + at.1), cell.clone());
    }
    for (at, edge) in &source.edges {
        target
            .edges
            .insert((at_x + at.0, at_y + at.1), edge.clone());
    }
    for (at, link) in &source.links {
        target.links.insert((at_x + at.0, at_y + at.1), *link);
    }
    for at in &source.wide {
        target.wide.insert((at_x + at.0, at_y + at.1));
    }
}

/// The picture with `MARGIN` cells of air on all four sides, measured from its content.
fn framed(grid: &Grid) -> Grid {
    let Some(widest) = grid.cells.keys().map(|(x, _)| *x).max() else {
        return grid.clone();
    };
    let deepest = grid.cells.keys().map(|(_, y)| *y).max().unwrap_or(0);
    let mut out = Grid::new(
        grid.width.max(widest + 1 + MARGIN),
        grid.height.max(deepest + 1 + MARGIN),
    );
    for (at, cell) in &grid.cells {
        out.cells.insert(*at, cell.clone());
    }
    for (at, edge) in &grid.edges {
        out.edges.insert(*at, edge.clone());
    }
    for (at, link) in &grid.links {
        out.links.insert(*at, *link);
    }
    for at in &grid.wide {
        out.wide.insert(*at);
    }
    out
}

/// One drawn glyph: where it stands, what it says, and what it is drawn with.
type Glyph = (i32, String, Ink);

/// A row's glyphs, left to right.
type Row = Vec<Glyph>;

/// The sheet's cells grouped by row, each row left to right.
///
/// Grouping once is what keeps an export from costing more than the map: sorting the whole cell
/// dictionary for every row is rows times the work, and the file may hold thousands of cells.
fn rows(sheet: &Sheet) -> Vec<(i32, Row)> {
    let mut by_row: std::collections::BTreeMap<i32, Row> = std::collections::BTreeMap::new();
    for ((x, y), (ch, style)) in &sheet.grid.cells {
        by_row.entry(*y).or_default().push((
            *x,
            ch.clone(),
            ink(
                &sheet.palette,
                if style.is_empty() {
                    None
                } else {
                    Some(style.as_str())
                },
            ),
        ));
    }
    for cells in by_row.values_mut() {
        cells.sort_by_key(|(x, _, _)| *x);
    }
    by_row.into_iter().collect()
}

/// The row's cells joined into spans that share an ink and touch each other.
///
/// A span comes with the number of *cells* it covers, not the number of characters: an emoji is one
/// character and two cells, and a span measured in characters would come up a cell short for every
/// one of them. Spans are what reverse video is painted on.
fn spans(cells: &[Glyph]) -> Vec<(i32, i32, Ink)> {
    let mut out: Vec<(i32, i32, Ink)> = Vec::new();
    let mut end = 0;
    for (x, ch, current) in cells {
        let width = i32::try_from(text_width(ch)).unwrap_or(1);
        match out.last_mut() {
            Some(held) if held.2 == *current && end == *x => held.1 += width,
            _ => out.push((*x, width, *current)),
        }
        end = *x + width;
    }
    out
}

/// The sheet as an SVG document: text where the text is, rectangles under reverse video.
#[must_use]
pub fn sheet(sheet: &Sheet) -> String {
    let (advance, line) = sheet.font.metrics();
    let cell_w = FONT_SIZE * advance;
    let cell_h = FONT_SIZE * line;
    let width = f64::from(sheet.width()) * cell_w;
    let height = f64::from(sheet.height()) * cell_h;
    let baseline = cell_h * 0.78;

    let mut family = sheet.font.families();
    let mut face = String::new();
    if sheet.font.is_truetype() {
        if let Some(payload) = sheet.font.embedded() {
            face = format!(
                "<style>@font-face{{font-family:'Spoider Export';src:url(data:font/ttf;base64,{payload}) format('truetype')}}</style>"
            );
            family = format!("Spoider Export, {family}");
        }
    }

    let mut parts: Vec<String> = Vec::new();
    parts.push("<?xml version=\"1.0\" encoding=\"UTF-8\"?>".to_owned());
    parts.push(outer(width, height));
    if !face.is_empty() {
        parts.push(face);
    }
    parts.push(format!(
        "<rect width=\"{width:.2}\" height=\"{height:.2}\" fill=\"{}\"/>",
        sheet.palette.background
    ));
    parts.push(format!(
        "<g font-family=\"{}\" font-size=\"{FONT_SIZE:.2}\" xml:space=\"preserve\">",
        attribute(&family)
    ));

    for (row_number, cells) in rows(sheet) {
        let y = f64::from(row_number) * cell_h;
        for (start, covered, current) in spans(&cells) {
            if current.reverse && covered > 0 {
                // a reversed cell draws its text in the background colour, so the rectangle under
                // it must be the colour the text is in, not the one it is leaving behind
                let (_text, fill) = current.resolved();
                let x = f64::from(start) * cell_w;
                let across = f64::from(covered) * cell_w;
                parts.push(format!(
                    "<rect x=\"{x:.2}\" y=\"{y:.2}\" width=\"{across:.2}\" height=\"{cell_h:.2}\" fill=\"{fill}\"/>"
                ));
            }
        }
        // One glyph per cell element, each pinned to its own column. A run of text with a
        // textLength is only as good as the viewer's idea of what a cell is wide: a viewer that
        // draws a glyph narrower than its cell, or cannot draw it at all, has to put the difference
        // somewhere, and where it goes moves every letter after it. Pinning the column takes that
        // decision away from the viewer, so the grid in the file is the grid in the terminal.
        for (x, ch, current) in &cells {
            if ch == " " {
                continue; // nothing to draw: the columns around it say where it is
            }
            let (foreground, _fill) = current.resolved();
            let decoration = if current.underline {
                " text-decoration=\"underline\""
            } else {
                ""
            };
            // A wide glyph is a mark, and the face the map is drawn in carries no mark. Naming the
            // emoji families first on that one element keeps the embedded face out of its way: a
            // viewer that takes the first family it is given would otherwise draw its empty box.
            let family_here = if text_width(ch) > 1 {
                format!(
                    " font-family=\"{}\"",
                    attribute(&sheet.font.mark_families())
                )
            } else {
                String::new()
            };
            let at = f64::from(*x) * cell_w;
            let down = y + baseline;
            parts.push(format!(
                "<text x=\"{at:.2}\" y=\"{down:.2}\" text-anchor=\"start\"{family_here} fill=\"{foreground}\"{decoration}>{}</text>",
                escaped(ch)
            ));
        }
    }

    parts.push("</g>".to_owned());
    parts.push("</svg>".to_owned());
    let mut out = parts.join("\n");
    out.push('\n');
    out
}

fn outer(width: f64, height: f64) -> String {
    format!(
        "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"{width:.2}\" height=\"{height:.2}\" viewBox=\"0 0 {width:.2} {height:.2}\">"
    )
}

/// `&`, `<` and `>` in text, as XML wants them.
fn escaped(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            other => out.push(other),
        }
    }
    out
}

/// An attribute value, quoted. A value holding a double quote is quoted with single ones, as the
/// old program's `quoteattr` does, so the same family string writes the same bytes.
fn attribute(value: &str) -> String {
    if value.contains('"') {
        value.replace('\'', "&apos;").replace('"', "&quot;")
    } else {
        value.to_owned()
    }
}

/// `1 cell`, `2 cells`, with the plural spelled out when it is not a plain `s`.
fn counted(number: usize, one: &str, many: &str) -> String {
    if number == 1 {
        format!("{number} {one}")
    } else {
        format!("{number} {many}")
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::palette::{bundled, palette_by_name};

    fn map() -> Document {
        let text = r#"{"version":1,"spacing":0,"layout":"branch","colours":"family",
            "marks":["*"],"cursor":"","root":{"id":"r","text":"a map","children":[
            {"id":"a","text":"one","mark":"*","children":[]},
            {"id":"b","text":"two","children":[]}]},"cut":[]}"#;
        Document::parse(text).expect("a map")
    }

    #[test]
    fn a_sheet_is_a_picture_with_a_caption_and_a_margin() {
        let palette = *palette_by_name("paper").expect("a palette");
        let composed = compose(&map(), palette, bundled(), true);
        assert_eq!(composed.caption, "3 cells");
        assert!(
            composed.width() > 20 && composed.height() > 8,
            "a margin around it"
        );
        let text = sheet(&composed);
        assert!(text.starts_with("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"));
        assert!(text.contains("<style>@font-face{font-family:'Spoider Export';"));
        // one element per cell, each pinned to its column
        assert!(
            text.contains(">a</text>") && text.contains(">m</text>") && text.contains(">p</text>")
        );
        assert!(text.ends_with("</svg>\n"));
    }

    #[test]
    fn a_caption_counts_the_cuts_only_when_the_stack_is_drawn() {
        let palette = *palette_by_name("paper").expect("a palette");
        let mut document = map();
        document.cut.push(crate::document::Node {
            id: "cut1".to_owned(),
            text: "parked".to_owned(),
            ..crate::document::Node::default()
        });
        let with = compose(&document, palette, bundled(), true);
        let without = compose(&document, palette, bundled(), false);
        assert_eq!(with.caption, "3 cells, 1 cut");
        assert_eq!(without.caption, "3 cells");
    }

    #[test]
    fn a_left_branch_is_inside_the_picture_rather_than_hanging_off_it() {
        let text = r#"{"version":1,"spacing":0,"layout":"branch-left","colours":"family",
            "marks":["*"],"cursor":"","root":{"id":"r","text":"a map","children":[
            {"id":"a","text":"one","children":[]}]},"cut":[]}"#;
        let document = Document::parse(text).expect("a map");
        let palette = *palette_by_name("paper").expect("a palette");
        let composed = compose(&document, palette, bundled(), true);
        let left = composed
            .grid
            .cells
            .keys()
            .map(|(x, _)| *x)
            .min()
            .unwrap_or(0);
        let top = composed
            .grid
            .cells
            .keys()
            .map(|(_, y)| *y)
            .min()
            .unwrap_or(0);
        assert!(left >= 0 && top >= 0, "nothing at a negative coordinate");
    }
}
