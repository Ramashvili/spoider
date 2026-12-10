//! Each corpus map is drawn as the same picture the old renderer draws.
//!
//! A picture is every glyph and the style it wears: walls, the text inside them, the links between a
//! cell and its children, the folded count, the mark, and the cursor's own cell in reverse. Seventeen
//! maps, cell by cell, with nothing about a screen in it.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;
use spoider_core::picture::{Frame, build};
use spoider_core::{Document, compute};

#[derive(Deserialize)]
struct Golden {
    width: i32,
    height: i32,
    cells: Vec<(i32, i32, String, String)>,
    caret: Option<(i32, i32, bool)>,
}

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn every_corpus_map_is_drawn_as_it_was() {
    let mut failures = Vec::new();
    let maps = root().join("tests/corpus/maps");
    let mut paths: Vec<PathBuf> = std::fs::read_dir(&maps)
        .expect("the corpus exists")
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .filter(|path| path.extension().is_some_and(|ext| ext == "spoider"))
        .collect();
    paths.sort();
    let mut compared = 0;
    for path in paths {
        let name = path
            .file_stem()
            .expect("a name")
            .to_string_lossy()
            .into_owned();
        let golden_path = root()
            .join("tests/corpus/golden")
            .join(&name)
            .join("picture.json");
        if !golden_path.exists() {
            continue; // the two giant fixtures are left out on purpose
        }
        let golden: Golden = serde_json::from_str(
            &std::fs::read_to_string(&golden_path)
                .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display())),
        )
        .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display()));
        let document = Document::load(&path).expect("the fixture loads");
        let layout = compute(&document.root, document.spacing, document.layout);
        let frame = Frame {
            selected: vec![document.root.id.clone()],
            lead: Some(document.root.id.clone()),
            ..Frame::default()
        };
        let grid = build(&document, &layout, &frame);
        compared += 1;

        if layout.width != golden.width || layout.height != golden.height {
            failures.push(format!(
                "{name}: the picture is {}x{}, the golden {}x{}",
                layout.width, layout.height, golden.width, golden.height
            ));
            continue;
        }
        let mut ours: Vec<(i32, i32, String, String)> = grid
            .cells
            .iter()
            .map(|((x, y), (ch, style))| (*x, *y, ch.clone(), style.clone()))
            .collect();
        ours.sort();
        let theirs: HashMap<(i32, i32), (String, String)> = golden
            .cells
            .iter()
            .map(|(x, y, ch, style)| ((*x, *y), (ch.clone(), style.clone())))
            .collect();
        let mut differences = Vec::new();
        for (x, y, ch, style) in &ours {
            match theirs.get(&(*x, *y)) {
                Some((their_ch, their_style)) if their_ch == ch && their_style == style => {}
                Some((their_ch, their_style)) => differences.push(format!(
                    "({x},{y}) golden {their_ch:?} {their_style:?}, ours {ch:?} {style:?}"
                )),
                None => differences.push(format!("({x},{y}) ours alone: {ch:?} {style:?}")),
            }
        }
        let ours_at: HashMap<(i32, i32), ()> =
            ours.iter().map(|(x, y, _, _)| ((*x, *y), ())).collect();
        for (x, y, ch, style) in &golden.cells {
            if !ours_at.contains_key(&(*x, *y)) {
                differences.push(format!("({x},{y}) golden alone: {ch:?} {style:?}"));
            }
        }
        // One difference is expected and documented: a family emoji is three glyphs joined by zero
        // width joiners, and the old renderer splits at the joiner — three glyphs of two columns each
        // where this one keeps the one glyph the reader typed, so everything after it on that row
        // sits two columns left. The rows that hold one are therefore not compared; every other
        // difference is a picture that drew something else.
        let joined: Vec<i32> = golden
            .cells
            .iter()
            .filter(|(_, _, ch, _)| ch.contains('\u{200d}'))
            .map(|(_, y, _, _)| *y)
            .collect();
        differences.retain(|line| {
            line.split_once(',')
                .and_then(|(_, rest)| rest.split(')').next())
                .and_then(|y| y.trim().parse::<i32>().ok())
                .is_none_or(|y| !joined.contains(&y))
        });
        if !differences.is_empty() {
            failures.push(format!(
                "{name}: {} cells differ\n  {}",
                differences.len(),
                differences
                    .iter()
                    .take(6)
                    .cloned()
                    .collect::<Vec<String>>()
                    .join("\n  ")
            ));
        }
        assert_eq!(
            grid.caret, golden.caret,
            "{name}: the caret hangs elsewhere"
        );
    }
    assert!(compared >= 17, "the corpus was drawn: {compared} maps");
    assert!(
        failures.is_empty(),
        "the pictures differ:\n{}",
        failures.join("\n")
    );
}
