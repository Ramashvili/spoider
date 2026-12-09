//! The canvas half of navigation, checked against the old implementation's answers.
//!
//! Hierarchy first: `nav.rs` answers the arrows that walk the tree, and is proven separately. These
//! are the three questions that need boxes — which cell an arrow crosses a gap to, which cell a step
//! crosses the picture to, and which of several children you meant — so the golden carries the boxes
//! the old layout drew and the answers the old navigation gave for each of them.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;
use spoider_core::{Document, compute};
use spoider_session::{Tree, canvas};

#[derive(Deserialize)]
struct Golden {
    #[allow(dead_code)]
    boxes: HashMap<String, (i32, i32, i32, i32)>,
    cells: HashMap<String, HashMap<String, Direction>>,
}

#[derive(Deserialize)]
struct Direction {
    towards: Option<String>,
    nearest: Option<String>,
    child: Option<String>,
}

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

#[test]
fn every_corpus_map_crosses_the_picture_as_it_did() {
    let mut failures = Vec::new();
    for path in maps() {
        let name = path
            .file_stem()
            .expect("a name")
            .to_string_lossy()
            .into_owned();
        let document = Document::load(&path).expect("the fixture loads");
        let golden_path = root()
            .join("tests/corpus/golden")
            .join(&name)
            .join("canvas.json");
        let golden: Golden = serde_json::from_str(
            &std::fs::read_to_string(&golden_path)
                .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display())),
        )
        .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display()));
        let layout = compute(&document.root, document.spacing, document.layout);
        let tree = Tree::build(&document);

        for (id, want) in &golden.cells {
            for (direction, (dx, dy)) in [
                ("right", (1, 0)),
                ("left", (-1, 0)),
                ("down", (0, 1)),
                ("up", (0, -1)),
            ] {
                let Some(answer) = want.get(direction) else {
                    failures.push(format!("{name} {id}: no {direction} in the golden"));
                    continue;
                };
                let children = tree.children_of(id);
                let got = [
                    (
                        "towards",
                        canvas::towards(&tree, &layout, id, dx, dy),
                        answer.towards.clone(),
                    ),
                    (
                        "nearest",
                        canvas::nearest(&layout, id, dx, dy),
                        answer.nearest.clone(),
                    ),
                    (
                        "child",
                        canvas::child_towards(&layout, children, id, dx, dy),
                        answer.child.clone(),
                    ),
                ];
                for (what, ours, theirs) in got {
                    if ours != theirs {
                        failures.push(format!(
                            "{name} {id} {direction} {what}: golden {theirs:?}, ours {ours:?}"
                        ));
                    }
                }
            }
        }
    }
    assert!(
        failures.is_empty(),
        "the canvas differs from the goldens ({} differences):\n{}",
        failures.len(),
        failures
            .iter()
            .take(12)
            .cloned()
            .collect::<Vec<String>>()
            .join("\n")
    );
}
