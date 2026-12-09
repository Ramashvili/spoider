//! Every corpus map answers every arrow the way the implementation being replaced answers it.
//!
//! The golden is the table the old navigation wrote out, one entry per cell: parent, children,
//! the cell above and below it in reading order, the ends of its level, its side of the root and
//! its place in its level. A difference here is a key that leads somewhere else.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;
use spoider_core::{Document, Shape};
use spoider_session::{Tree, nav};

#[derive(Deserialize)]
struct Golden {
    layout: String,
    nodes: HashMap<String, Answer>,
}

#[derive(Deserialize)]
struct Answer {
    parent: String,
    first_child: String,
    child_on_right: String,
    child_on_left: String,
    next: String,
    previous: String,
    home: String,
    end: String,
    first_sibling: String,
    last_sibling: String,
    side: i32,
    level_index: usize,
    level_size: usize,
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
fn every_corpus_map_answers_every_arrow_as_it_did() {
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
            .join("nav.json");
        let golden: Golden = serde_json::from_str(
            &std::fs::read_to_string(&golden_path)
                .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display())),
        )
        .unwrap_or_else(|error| panic!("{}: {error}", golden_path.display()));
        let shape = Shape::named(&golden.layout);
        assert_eq!(document.layout, shape, "{name}: shape");
        let tree = Tree::build(&document);

        for node in document.root.walk() {
            let Some(want) = golden.nodes.get(&node.id) else {
                failures.push(format!("{name}: {} is not in the golden", node.id));
                continue;
            };
            let level = tree.level_of(&node.id);
            let here = node.id.as_str();
            let got = [
                ("parent", nav::to_parent(&tree, here), want.parent.clone()),
                (
                    "first_child",
                    nav::to_child(&tree, here),
                    want.first_child.clone(),
                ),
                (
                    "child_on_right",
                    nav::to_child_on_side(&tree, here, 1),
                    want.child_on_right.clone(),
                ),
                (
                    "child_on_left",
                    nav::to_child_on_side(&tree, here, -1),
                    want.child_on_left.clone(),
                ),
                ("next", nav::to_sibling(&tree, here, 1), want.next.clone()),
                (
                    "previous",
                    nav::to_sibling(&tree, here, -1),
                    want.previous.clone(),
                ),
                ("home", nav::to_home(&tree, here), want.home.clone()),
                ("end", nav::to_end(&tree, here), want.end.clone()),
                (
                    "first_sibling",
                    nav::to_extreme_sibling(&tree, here, false),
                    want.first_sibling.clone(),
                ),
                (
                    "last_sibling",
                    nav::to_extreme_sibling(&tree, here, true),
                    want.last_sibling.clone(),
                ),
            ];
            for (what, ours, theirs) in got {
                if ours != theirs {
                    failures.push(format!(
                        "{name} {} {what}: golden {theirs}, ours {ours}",
                        node.id
                    ));
                }
            }
            let our_side = nav::side(&tree, shape, here);
            if our_side != want.side {
                failures.push(format!(
                    "{name} {} side: golden {}, ours {our_side}",
                    node.id, want.side
                ));
            }
            let index = level.iter().position(|id| *id == here);
            if index != Some(want.level_index) || level.len() != want.level_size {
                failures.push(format!(
                    "{name} {} level: golden {}/{}, ours {:?}/{}",
                    node.id,
                    want.level_index,
                    want.level_size,
                    index,
                    level.len()
                ));
            }
        }
    }
    assert!(
        failures.is_empty(),
        "navigation differs from the goldens:\n{}",
        failures
            .iter()
            .take(20)
            .cloned()
            .collect::<Vec<String>>()
            .join("\n")
    );
}
