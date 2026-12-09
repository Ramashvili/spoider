//! A cell being typed into is as wide as what has been typed, not as wide as a placeholder.
//!
//! A settled cell with no words says `(empty)` so it keeps its place in the drawing. A cell opened a
//! moment ago has said nothing yet: its box is the padding and nothing else, and it grows a letter at
//! a time. The two must not be confused, or every new cell is born the size it would be if it had
//! already given up.

use std::path::Path;

use spoider_core::layout::{box_width, lines_of_node};
use spoider_core::{Document, Node, compute};

fn fixture() -> Document {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/corpus/maps/spacing-default.spoider");
    Document::load(&path).expect("the fixture loads")
}

fn node(text: &str) -> Node {
    Node {
        id: "cell".to_owned(),
        text: text.to_owned(),
        ..Node::default()
    }
}

#[test]
fn a_settled_empty_cell_says_so() {
    assert_eq!(lines_of_node(&node("")), vec!["(empty)".to_owned()]);
}

#[test]
fn an_open_empty_cell_says_nothing() {
    let mut open = node("");
    open.preview = Some(String::new());
    assert_eq!(lines_of_node(&open), vec![String::new()]);
}

#[test]
fn an_open_cell_is_as_wide_as_what_was_typed() {
    let mut open = node("hi");
    open.preview = Some("hi".to_owned());
    assert_eq!(box_width(&open, true), box_width(&node("hi"), true));
    assert!(
        box_width(&open, true) < box_width(&node(""), true),
        "an open cell holding two letters is narrower than a cell saying it is empty"
    );
}

#[test]
fn the_map_is_laid_out_from_the_preview_while_a_cell_is_open() {
    let mut document = fixture();
    let before = compute(&document.root, document.spacing, document.layout).width;
    document.root.preview = Some("x".repeat(60));
    let after = compute(&document.root, document.spacing, document.layout).width;
    assert!(
        after > before,
        "a long preview widens the map: {after} against {before}"
    );
}
