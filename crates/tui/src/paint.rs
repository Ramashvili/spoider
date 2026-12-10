//! The picture on a terminal: crop it to the screen and say what each cell looks like.

use crossterm::style::{
    Attribute, Print, ResetColor, SetAttribute, SetBackgroundColor, SetForegroundColor,
};
use spoider_core::grid::Grid;
use spoider_core::text::cluster_width;
use std::io::{self, Write};

use crate::camera::Camera;
use crate::style;

/// One screen row of the picture, as plain text: what a pipe or a test can read.
#[must_use]
pub fn row_text(grid: &Grid, camera: Camera, row: i32, width: i32) -> String {
    let mut line = String::new();
    let mut column = 0;
    while column < width {
        let (x, y) = camera.at(column, row);
        match grid.at(x, y) {
            Some((ch, _)) => {
                line.push_str(ch);
                // a wide glyph is drawn across two columns by the terminal, so the column it covers
                // carries no character of its own — whatever was put there before it was drawn over
                column += i32::try_from(cluster_width(ch)).unwrap_or(1).max(1);
            }
            None => {
                line.push(' ');
                column += 1;
            }
        }
    }
    line
}

/// The whole screen as plain text, one line per row.
#[must_use]
pub fn screen_text(grid: &Grid, camera: Camera, width: i32, height: i32) -> String {
    (0..height)
        .map(|row| row_text(grid, camera, row, width))
        .collect::<Vec<String>>()
        .join("\n")
}

/// The attribute that turns another one off again.
fn off(attribute: Attribute) -> Attribute {
    match attribute {
        Attribute::Reverse => Attribute::NoReverse,
        Attribute::Underlined => Attribute::NoUnderline,
        Attribute::Bold => Attribute::NoBold,
        Attribute::Dim => Attribute::NormalIntensity,
        other => other,
    }
}

/// Paint one row into a terminal, moving the cursor to its start first.
pub fn paint_row(
    out: &mut impl Write,
    grid: &Grid,
    camera: Camera,
    row: i32,
    y: u16,
    width: i32,
) -> io::Result<()> {
    crossterm::queue!(out, crossterm::cursor::MoveTo(0, y))?;
    let mut current = style::Paint::default();
    let mut column = 0;
    while column < width {
        let (x, y) = camera.at(column, row);
        let (ch, word) = match grid.at(x, y) {
            Some((ch, style)) => (ch.as_str(), style.as_str()),
            None => (" ", ""),
        };
        let paint = match grid.caret {
            // the caret is a style rather than a character: it is applied here, so moving it costs a
            // repaint instead of a new picture
            Some((caret_x, caret_y, overwrite)) if caret_x == x && caret_y == y => style::parse(
                &format!("{word} {}", if overwrite { "underline" } else { "reverse" }),
            ),
            _ => style::parse(word),
        };
        if paint != current {
            if paint.foreground != current.foreground {
                match paint.foreground {
                    Some(colour) => crossterm::queue!(out, SetForegroundColor(colour))?,
                    None => crossterm::queue!(out, crossterm::style::ResetColor)?,
                }
            }
            if paint.background != current.background {
                match paint.background {
                    Some(colour) => crossterm::queue!(out, SetBackgroundColor(colour))?,
                    None => {
                        crossterm::queue!(out, SetBackgroundColor(crossterm::style::Color::Reset))?
                    }
                }
            }
            for attribute in &current.attributes {
                if !paint.attributes.contains(attribute) {
                    crossterm::queue!(out, SetAttribute(off(*attribute)))?;
                }
            }
            for attribute in &paint.attributes {
                if !current.attributes.contains(attribute) {
                    crossterm::queue!(out, SetAttribute(*attribute))?;
                }
            }
            current = paint;
        }
        crossterm::queue!(out, Print(ch))?;
        // the terminal advances its own cursor by the glyph's width, so the columns it covered are
        // not walked over a second time
        column += i32::try_from(cluster_width(ch)).unwrap_or(1).max(1);
    }
    crossterm::queue!(out, ResetColor)?;
    out.flush()
}

/// Paint the whole screen.
pub fn paint(
    out: &mut impl Write,
    grid: &Grid,
    camera: Camera,
    width: i32,
    height: i32,
    top: u16,
) -> io::Result<()> {
    for row in 0..height {
        let y = top + u16::try_from(row).unwrap_or(0);
        paint_row(out, grid, camera, row, y, width)?;
    }
    Ok(())
}

/// Paint runs of text at a column, not at the left edge: the seam and the panel's title live in the
/// middle of the screen.
pub fn paint_at(
    out: &mut impl Write,
    segments: &[(String, String)],
    x: u16,
    y: u16,
    width: i32,
) -> io::Result<()> {
    crossterm::queue!(out, crossterm::cursor::MoveTo(x, y))?;
    let mut used = 0;
    for (text, style) in segments {
        let paint = style::parse(style);
        crossterm::queue!(out, ResetColor)?;
        if let Some(colour) = paint.foreground {
            crossterm::queue!(out, SetForegroundColor(colour))?;
        }
        if let Some(colour) = paint.background {
            crossterm::queue!(out, SetBackgroundColor(colour))?;
        }
        for attribute in &paint.attributes {
            crossterm::queue!(out, SetAttribute(*attribute))?;
        }
        let shown = truncate(text, width - used.max(0));
        used += i32::try_from(text_width(&shown)).unwrap_or(0);
        crossterm::queue!(out, Print(shown))?;
    }
    crossterm::queue!(out, ResetColor)?;
    out.flush()
}

/// Paint titled lines as a box at the top-left of the picture, over whatever is there.
///
/// The one thing in the program that floats: a panel that pushed the cells around would cost the
/// space it exists to describe. It is opaque, because text behind a wall of text is noise.
pub fn paint_box(
    out: &mut impl Write,
    lines: &[String],
    width: i32,
    height: i32,
    top: i32,
    style: &str,
) -> io::Result<()> {
    if lines.is_empty() || width < 4 || height < 3 {
        return Ok(());
    }
    // one column of air each side, and the one the wall text itself starts after: the box is a
    // picture of the space its words need, not of the room they would fit in
    let inside = lines
        .iter()
        .map(|line| i32::try_from(text_width(line)).unwrap_or(i32::MAX))
        .max()
        .unwrap_or(0)
        + 3;
    let across = inside.min(width - 1).max(2);
    let mut rows: Vec<String> = Vec::new();
    rows.push(format!(
        "╭{}╮",
        "─".repeat(usize::try_from(across - 2).unwrap_or(0))
    ));
    for line in lines {
        if rows.len() + 2 > usize::try_from(height).unwrap_or(0) {
            break;
        }
        // the room a line has is measured in cells, not characters: a mark is one character and two
        // columns, and a fill counted in characters leaves the row wider than the box and its right
        // wall off the end of it
        let room = across - 3;
        let shown = truncate(line, room);
        let fill = room - i32::try_from(text_width(&shown)).unwrap_or(0);
        rows.push(format!(
            "│ {shown}{}│",
            " ".repeat(usize::try_from(fill.max(0)).unwrap_or(0))
        ));
    }
    rows.push(format!(
        "╰{}╯",
        "─".repeat(usize::try_from(across - 2).unwrap_or(0))
    ));
    for (index, row) in rows.iter().enumerate() {
        paint_at(
            out,
            &[(row.clone(), style.to_owned())],
            0,
            u16::try_from(top + i32::try_from(index).unwrap_or(0)).unwrap_or(1),
            across,
        )?;
    }
    Ok(())
}

/// Paint a rectangle of the picture: `width` cells from `x0`, `height` rows from `top`.
pub fn paint_region(
    out: &mut impl Write,
    grid: &Grid,
    camera: Camera,
    x0: u16,
    width: i32,
    top: u16,
    height: i32,
) -> io::Result<()> {
    for row in 0..height {
        let y = top + u16::try_from(row).unwrap_or(0);
        crossterm::queue!(out, crossterm::cursor::MoveTo(x0, y))?;
        let mut current = style::Paint::default();
        let mut column = 0;
        while column < width {
            let (x, y) = camera.at(column, row);
            let (ch, word) = match grid.at(x, y) {
                Some((ch, style)) => (ch.as_str(), style.as_str()),
                None => (" ", ""),
            };
            let paint = match grid.caret {
                Some((caret_x, caret_y, overwrite)) if caret_x == x && caret_y == y => {
                    style::parse(&format!(
                        "{word} {}",
                        if overwrite { "underline" } else { "reverse" }
                    ))
                }
                _ => style::parse(word),
            };
            if paint != current {
                crossterm::queue!(out, ResetColor)?;
                if let Some(colour) = paint.foreground {
                    crossterm::queue!(out, SetForegroundColor(colour))?;
                }
                if let Some(colour) = paint.background {
                    crossterm::queue!(out, SetBackgroundColor(colour))?;
                }
                for attribute in &paint.attributes {
                    crossterm::queue!(out, SetAttribute(*attribute))?;
                }
                current = paint;
            }
            crossterm::queue!(out, Print(ch))?;
            column += i32::try_from(spoider_core::text::cluster_width(ch))
                .unwrap_or(1)
                .max(1);
        }
        crossterm::queue!(out, ResetColor)?;
    }
    out.flush()
}

/// Paint one line of chrome, in one style, across the whole width.
pub fn paint_line(
    out: &mut impl Write,
    text: &str,
    y: u16,
    width: i32,
    style: &str,
) -> io::Result<()> {
    let paint = style::parse(style);
    crossterm::queue!(out, crossterm::cursor::MoveTo(0, y))?;
    if let Some(colour) = paint.foreground {
        crossterm::queue!(out, SetForegroundColor(colour))?;
    }
    if let Some(colour) = paint.background {
        crossterm::queue!(out, SetBackgroundColor(colour))?;
    }
    for attribute in &paint.attributes {
        crossterm::queue!(out, SetAttribute(*attribute))?;
    }
    // a line of chrome is drawn to the edge of the screen, so a shorter sentence does not leave the
    // last frame's words behind it
    let shown = truncate(text, width);
    let pad = width - i32::try_from(text_width(&shown)).unwrap_or(0);
    crossterm::queue!(
        out,
        Print(shown),
        Print(" ".repeat(pad.max(0) as usize)),
        ResetColor
    )?;
    out.flush()
}

/// Paint a row of runs, each with its own style, padded to the width of the screen.
pub fn paint_segments(
    out: &mut impl Write,
    segments: &[(String, String)],
    y: u16,
    width: i32,
) -> io::Result<()> {
    crossterm::queue!(out, crossterm::cursor::MoveTo(0, y))?;
    let mut used = 0;
    let mut current = String::new();
    for (text, style) in segments {
        if *style != current {
            crossterm::queue!(out, ResetColor)?;
            let paint = style::parse(style);
            if let Some(colour) = paint.foreground {
                crossterm::queue!(out, SetForegroundColor(colour))?;
            }
            if let Some(colour) = paint.background {
                crossterm::queue!(out, SetBackgroundColor(colour))?;
            }
            for attribute in &paint.attributes {
                crossterm::queue!(out, SetAttribute(*attribute))?;
            }
            current.clone_from(style);
        }
        let shown = truncate(text, width - used.max(0));
        used += i32::try_from(text_width(&shown)).unwrap_or(0);
        crossterm::queue!(out, Print(shown))?;
    }
    crossterm::queue!(out, ResetColor)?;
    let pad = width - used;
    if pad > 0 {
        crossterm::queue!(out, Print(" ".repeat(pad as usize)))?;
    }
    out.flush()
}

/// `text` cut to `width` cells, at a cluster boundary.
#[must_use]
pub fn truncate(text: &str, width: i32) -> String {
    let mut out = String::new();
    let mut used = 0;
    for cluster in spoider_core::text::clusters(text) {
        let size = i32::try_from(spoider_core::text::cluster_width(cluster)).unwrap_or(1);
        if used + size > width {
            break;
        }
        out.push_str(cluster);
        used += size;
    }
    out
}

/// How many cells a line of chrome takes.
#[must_use]
pub fn text_width(text: &str) -> usize {
    spoider_core::text::text_width(text)
}

#[cfg(test)]
mod tests {
    use super::*;
    use spoider_core::grid::Grid;

    fn small() -> Grid {
        let mut grid = Grid::new(10, 4);
        grid.put(0, 0, "a", "cyan");
        grid.put(1, 0, "b", "");
        grid.put(9, 3, "z", "reverse");
        grid
    }

    #[test]
    fn a_row_reads_left_to_right_and_pads_what_is_empty() {
        let text = row_text(&small(), Camera::default(), 0, 5);
        assert_eq!(text, "ab   ");
    }

    #[test]
    fn the_camera_decides_which_part_of_the_picture_is_read() {
        // the camera's corner is (8, 3): the three columns are 8, 9 and 10 of that row
        let text = row_text(&small(), Camera { x: 8, y: 3 }, 0, 3);
        assert_eq!(text, " z ");
    }

    #[test]
    fn a_wide_glyph_keeps_the_column_it_covers() {
        // a mark of two columns, with the space the row was padded with left underneath its second
        // column: the space is not a column of its own, and printing it would shift the row right
        // the row is padded by one column and the mark's own three, and the mark stands one column
        // in, so exactly one space is left between the glyph and the words
        let mut grid = Grid::new(12, 1);
        grid.put_text(0, 0, "    text", "", None);
        grid.put_text(1, 0, "❓", "", None);
        assert_eq!(row_text(&grid, Camera::default(), 0, 12), " ❓ text    ");
    }

    #[test]
    fn a_whole_screen_is_one_line_per_row() {
        let text = screen_text(&small(), Camera::default(), 3, 2);
        assert_eq!(text, "ab \n   ");
    }
}
