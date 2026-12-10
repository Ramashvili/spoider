//! Every corpus map places its cells exactly where the implementation being replaced places them.
//!
//! The golden is the geometry table the Python layout wrote out, box by box, in document order, so
//! a difference here is a difference a reader would see: a box a column too wide, a level a row too
//! low, a shape packed differently.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;
use spoider_core::{Document, Layout, Shape, compute};

#[derive(Deserialize)]
struct Golden {
    layout: String,
    spacing: i32,
    walls: bool,
    picture: Picture,
    boxes: Vec<Boxed>,
}

#[derive(Deserialize)]
struct Picture {
    width: i32,
    height: i32,
}

#[derive(Deserialize)]
struct Boxed {
    id: String,
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    depth: usize,
    side: i32,
    flow: String,
}

/// Fixtures allowed to differ, with the reason recorded in `tests/corpus/known-differences.md`.
///
/// Empty on purpose: every map in the corpus places its cells exactly where the implementation
/// being replaced places them, and a name added here is a decision to look at rather than a way to
/// make a red test green.
const KNOWN: &[&str] = &[];

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn maps() -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(root().join("tests/corpus/maps"))
        .expect("the corpus exists")
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .filter(|path| path.extension().is_some_and(|ext| ext == "spoider"))
        .collect();
    found.sort();
    found
}

fn shape_of(word: &str) -> Shape {
    Shape::named(word)
}

fn flow_of(flow: &str) -> String {
    flow.to_owned()
}

fn differences(golden: &Golden, ours: &Layout) -> Vec<String> {
    let mut out = Vec::new();
    if golden.walls != ours.walls {
        out.push(format!(
            "walls: golden {}, ours {}",
            golden.walls, ours.walls
        ));
    }
    if golden.picture.width != ours.width || golden.picture.height != ours.height {
        out.push(format!(
            "picture: golden {}x{}, ours {}x{}",
            golden.picture.width, golden.picture.height, ours.width, ours.height
        ));
    }
    if golden.boxes.len() != ours.boxes.len() {
        out.push(format!(
            "boxes: golden {}, ours {}",
            golden.boxes.len(),
            ours.boxes.len()
        ));
    }
    let mut ours_by_id: HashMap<&str, &spoider_core::Placed> = HashMap::new();
    for placed in &ours.boxes {
        ours_by_id.insert(placed.id.as_str(), placed);
    }
    for want in &golden.boxes {
        let Some(have) = ours_by_id.get(want.id.as_str()) else {
            out.push(format!("{} is missing", want.id));
            continue;
        };
        if (want.x, want.y, want.w, want.h) != (have.x, have.y, have.w, have.h) {
            out.push(format!(
                "{}: golden {}x{} at {},{} ours {}x{} at {},{}",
                want.id, want.w, want.h, want.x, want.y, have.w, have.h, have.x, have.y
            ));
        }
        if want.depth != have.depth || want.side != have.side {
            out.push(format!(
                "{}: golden depth {} side {}, ours depth {} side {}",
                want.id, want.depth, want.side, have.depth, have.side
            ));
        }
        if want.flow
            != flow_of(match have.flow {
                spoider_core::layout::Flow::Right => "right",
                spoider_core::layout::Flow::Left => "left",
                spoider_core::layout::Flow::Down => "down",
                spoider_core::layout::Flow::Up => "up",
                spoider_core::layout::Flow::Column => "column",
            })
        {
            out.push(format!("{}: flow differs", want.id));
        }
    }
    out
}

#[test]
fn every_corpus_map_lays_out_as_it_did() {
    let mut failures = Vec::new();
    for path in maps() {
        let name = path
            .file_stem()
            .expect("a name")
            .to_string_lossy()
            .into_owned();
        let golden_path = root()
            .join("tests/corpus/golden")
            .join(&name)
            .join("layout.json");
        let golden: Golden = serde_json::from_str(
            &std::fs::read_to_string(&golden_path)
                .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display())),
        )
        .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display()));
        let document = Document::load(&path).expect("the fixture loads");
        assert_eq!(document.layout, shape_of(&golden.layout), "{name}: shape");
        assert_eq!(document.spacing, golden.spacing, "{name}: spacing");
        let ours = compute(&document.root, document.spacing, document.layout);
        let found = differences(&golden, &ours);
        if found.is_empty() {
            continue;
        }
        if KNOWN.contains(&name.as_str()) {
            println!(
                "{name}: {} differences, expected ({}):\n  {}",
                found.len(),
                KNOWN.join(", "),
                found.join("\n  ")
            );
            continue;
        }
        failures.push(format!("{name}: {}\n  {}", found.len(), found.join("\n  ")));
    }
    assert!(
        failures.is_empty(),
        "geometry differs from the golden:\n\n{}",
        failures.join("\n\n")
    );
}
