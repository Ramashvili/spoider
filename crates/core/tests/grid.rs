//! A script of grid operations draws the same cells the old renderer draws.
//!
//! The grid is the bottom of the renderer, and the place where a picture stops being a tree and
//! becomes glyphs: borders kept as connections so two boxes merge instead of one overwriting the
//! other's corner, links that pass through empty cells but never through a letter, a window that
//! drops writes outside it, and `finalize` turning the geometry into characters.

use std::collections::HashMap;
use std::path::Path;

use serde::Deserialize;
use spoider_core::grid::{DOWN, Grid, LEFT, RIGHT, UP};

#[derive(Deserialize)]
struct Cell {
    x: i32,
    y: i32,
    ch: String,
    style: String,
}

fn golden() -> HashMap<String, Vec<(i32, i32, String, String)>> {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/corpus/golden/grid.json");
    let raw: HashMap<String, Vec<Vec<serde_json::Value>>> =
        serde_json::from_str(&std::fs::read_to_string(&path).expect("the golden exists"))
            .expect("the golden parses");
    raw.into_iter()
        .map(|(name, cells)| {
            let cells = cells
                .into_iter()
                .map(|cell| Cell {
                    x: cell[0].as_i64().unwrap_or(0) as i32,
                    y: cell[1].as_i64().unwrap_or(0) as i32,
                    ch: cell[2].as_str().unwrap_or("").to_owned(),
                    style: cell[3].as_str().unwrap_or("").to_owned(),
                })
                .collect();
            (name, cells)
        })
        .map(|(name, cells): (String, Vec<Cell>)| {
            (
                name,
                cells
                    .into_iter()
                    .map(|cell| (cell.x, cell.y, cell.ch, cell.style))
                    .collect(),
            )
        })
        .collect()
}

/// A rounded box drawn as connections, the way `build_grid` draws one.
fn box_(grid: &mut Grid, x: i32, y: i32, w: i32, h: i32, style: &str) {
    for i in 0..w {
        grid.add_edge(x + i, y, RIGHT | LEFT, style);
        grid.add_edge(x + i, y + h - 1, RIGHT | LEFT, style);
    }
    for j in 0..h {
        grid.add_edge(x, y + j, UP | DOWN, style);
        grid.add_edge(x + w - 1, y + j, UP | DOWN, style);
    }
    grid.add_edge(x, y, RIGHT | DOWN, style);
    grid.add_edge(x + w - 1, y, LEFT | DOWN, style);
    grid.add_edge(x, y + h - 1, RIGHT | UP, style);
    grid.add_edge(x + w - 1, y + h - 1, LEFT | UP, style);
}

fn ours(name: &str) -> Vec<(i32, i32, String, String)> {
    let mut grid = Grid::new(16, 6);
    match name {
        "boxes" => {
            box_(&mut grid, 0, 0, 8, 3, "cyan");
            box_(&mut grid, 7, 1, 6, 3, "green");
            grid.finalize();
        }
        "text_wins" => {
            box_(&mut grid, 0, 0, 10, 3, "cyan");
            grid.put_text(2, 1, "a word", "reverse", None);
            grid.put_text(8, 1, "x", "cyan", None);
            grid.finalize();
        }
        "wide" => {
            grid.put_text(0, 0, "a 👍🏽 and ⚠️ after", "cyan", None);
            grid.put_text(
                0,
                1,
                "found here",
                "cyan",
                Some(&[false, true, true, true, true]),
            );
            grid.finalize();
        }
        "links" => {
            grid.add_link(0, 0, RIGHT);
            grid.add_link(1, 0, RIGHT | LEFT);
            grid.put_text(1, 0, "x", "cyan", None);
            grid.add_link(3, 0, LEFT);
            grid.finalize();
        }
        "window" => {
            grid.window = Some((1, 1, 4, 3));
            grid.put(0, 0, "#", "red");
            grid.put(2, 2, "@", "red");
            grid.put_text(0, 1, "abcdef", "cyan", None);
            grid.finalize();
        }
        "edited" => {
            box_(&mut grid, 0, 0, 9, 3, "cyan");
            grid.edited.insert((0, 1), "cyan".to_owned());
            grid.finalize();
        }
        other => panic!("a script this test does not know: {other}"),
    }
    let mut cells: Vec<(i32, i32, String, String)> = grid
        .cells
        .iter()
        .map(|((x, y), (ch, style))| (*x, *y, ch.clone(), style.clone()))
        .collect();
    cells.sort();
    cells
}

#[test]
fn every_scripted_grid_draws_the_same_cells() {
    let want = golden();
    let mut names: Vec<&String> = want.keys().collect();
    names.sort();
    assert!(!names.is_empty(), "the golden holds scripts");
    for name in names {
        let theirs = &want[name];
        let got = ours(name);
        assert_eq!(&got, theirs, "{name}: the picture differs");
    }
}
