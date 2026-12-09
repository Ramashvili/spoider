//! The picture on a terminal: crop it to the screen and say what each cell looks like.

use crossterm::style::{
    Attribute, Print, ResetColor, SetAttribute, SetBackgroundColor, SetForegroundColor,
};
use spoider_core::grid::Grid;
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
        // a wide glyph covers the column after it: the terminal draws it across both, so the column
        // it already covers is not given a character of its own
        if grid.wide.contains(&(x, y)) && grid.at(x, y).is_none() {
            column += 1;
            continue;
        }
        match grid.at(x, y) {
            Some((ch, _)) => line.push_str(ch),
            None => line.push(' '),
        }
        column += 1;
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
        if grid.wide.contains(&(x, y)) && grid.at(x, y).is_none() {
            // the column a wide glyph already covers: skipped, not printed over
            column += 1;
            continue;
        }
        let (ch, word) = match grid.at(x, y) {
            Some((ch, style)) => (ch.as_str(), style.as_str()),
            None => (" ", ""),
        };
        let paint = style::parse(word);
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
        column += 1;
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
) -> io::Result<()> {
    for row in 0..height {
        paint_row(
            out,
            grid,
            camera,
            row,
            u16::try_from(row).unwrap_or(0),
            width,
        )?;
    }
    Ok(())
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
    fn a_whole_screen_is_one_line_per_row() {
        let text = screen_text(&small(), Camera::default(), 3, 2);
        assert_eq!(text, "ab \n   ");
    }
}
