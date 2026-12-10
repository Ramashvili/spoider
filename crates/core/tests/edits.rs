//! A script of edits does the same thing to the map the old program does.
//!
//! Ids are random, so the two programs cannot be compared cell by cell by id. They are compared by
//! what the map looks like after each step — every cell's text, its mark, whether its branch is
//! folded — and by the path the cursor lands on, which is where an edit's second decision is. The
//! targets are index paths, so a step means the same thing on both sides as long as the shapes agree.

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use serde::Deserialize;
use spoider_core::{Document, Node};

#[derive(Deserialize, Debug, PartialEq)]
struct Shape {
    text: String,
    mark: String,
    folded: bool,
    children: Vec<Shape>,
}

#[derive(Deserialize)]
struct Step {
    op: String,
    shape: Shape,
    #[serde(default)]
    cursor: Option<Vec<usize>>,
    #[serde(default)]
    moved: Option<bool>,
}

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn shape(node: &Node) -> Shape {
    Shape {
        text: node.text.clone(),
        mark: node.mark.clone(),
        folded: node.collapsed,
        children: node.children.iter().map(shape).collect(),
    }
}

fn path_to(document: &Document, id: &str) -> Option<Vec<usize>> {
    fn walk(node: &Node, id: &str, path: &mut Vec<usize>) -> bool {
        if node.id == id {
            return true;
        }
        for (index, child) in node.children.iter().enumerate() {
            path.push(index);
            if walk(child, id, path) {
                return true;
            }
            path.pop();
        }
        false
    }
    let mut path = Vec::new();
    walk(&document.root, id, &mut path).then_some(path)
}

fn id_at<'a>(document: &'a Document, path: &[usize]) -> Option<&'a Node> {
    let mut node = &document.root;
    for index in path {
        node = node.children.get(*index)?;
    }
    Some(node)
}

#[test]
fn every_scripted_edit_lands_where_it_did() {
    let fixture_steps: HashMap<&str, Vec<Step>> = ["notes", "shape-spider", "spacing-tight"]
        .into_iter()
        .map(|name| {
            let path = root()
                .join("tests/corpus/golden")
                .join(name)
                .join("edits.json");
            let body = std::fs::read_to_string(&path)
                .unwrap_or_else(|error| panic!("{}: {error}", path.display()));
            let parsed: serde_json::Value = serde_json::from_str(&body).expect("the golden parses");
            let steps: Vec<Step> =
                serde_json::from_value(parsed["steps"].clone()).expect("the steps parse");
            (name, steps)
        })
        .collect();

    for (name, steps) in fixture_steps {
        let mut document = Document::load(
            root()
                .join("tests/corpus/maps")
                .join(format!("{name}.spoider")),
        )
        .expect("the fixture loads");
        for (index, step) in steps.iter().enumerate() {
            let mut cursor: Option<Vec<usize>> = None;
            let mut moved: Option<bool> = None;
            match step.op.as_str() {
                "add_child" => {
                    let made = document.add_child(&document.root.id.clone(), "made on the root");
                    cursor = path_to(&document, &made);
                }
                "add_sibling" => {
                    let Some(first) = id_at(&document, &[0]) else {
                        continue;
                    };
                    let Some(grandchild) = first.children.first() else {
                        continue;
                    };
                    let grandchild = grandchild.id.clone();
                    let made = document.add_sibling(&grandchild, "made beside a grandchild");
                    cursor = made.as_deref().and_then(|id| path_to(&document, id));
                }
                "delete" | "delete_middle" => {
                    let target = id_at(&document, &[0, 1])
                        .or_else(|| id_at(&document, &[0, 0]))
                        .filter(|_| step.op == "delete")
                        .map(|node| node.id.clone())
                        .or_else(|| {
                            (step.op == "delete_middle")
                                .then(|| id_at(&document, &[0]).map(|node| node.id.clone()))
                                .flatten()
                        });
                    let Some(target) = target else { continue };
                    if let Some((_, successor)) = document.delete(&target) {
                        cursor = path_to(&document, &successor);
                    }
                }
                "reparent" => {
                    let branch = id_at(&document, &[1])
                        .or_else(|| id_at(&document, &[0]))
                        .map(|node| node.id.clone());
                    let host = id_at(&document, &[0, 0]).map(|node| node.id.clone());
                    if let (Some(branch), Some(host)) = (branch, host) {
                        moved = Some(!document.reparent(&[branch], &host).is_empty());
                    }
                }
                "move_sibling" => {
                    let Some(trunk) = id_at(&document, &[0]).map(|node| node.id.clone()) else {
                        continue;
                    };
                    moved = Some(document.move_sibling(&trunk, 1));
                }
                other => panic!("{name}: the script has a step this test does not know: {other}"),
            }
            let ours = shape(&document.root);
            assert_eq!(
                ours, step.shape,
                "{name}: step {index} ({}) changed the map differently",
                step.op
            );
            if let Some(want) = &step.cursor {
                assert_eq!(
                    cursor.as_ref(),
                    Some(want),
                    "{name}: step {index} ({}) put the cursor elsewhere",
                    step.op
                );
            }
            if let Some(want) = step.moved {
                assert_eq!(
                    moved,
                    Some(want),
                    "{name}: step {index} ({}) moved differently",
                    step.op
                );
            }
        }
    }
}
