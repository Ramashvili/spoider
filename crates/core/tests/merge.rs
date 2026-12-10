//! What a reload does when two people changed the same map.
//!
//! Each case is one line of the reference implementation's table: a cell changed on one side, on
//! both, added, deleted, moved, or a setting. The merge is pure, so these are rules rather than
//! screens — and they are the rules the old program applies, case for case.

use spoider_core::document::{Document, Node};
use spoider_core::merge::{conflicts_word, merge};

/// A map with a root and one child per name, each with an id of its own.
fn map_of(names: &[&str]) -> Document {
    let mut document = Document::empty(Node {
        id: "root".to_owned(),
        text: "root".to_owned(),
        ..Node::default()
    });
    for (index, name) in names.iter().enumerate() {
        let id = format!("cell-{index}");
        document.root.children.push(Node {
            id,
            text: (*name).to_owned(),
            ..Node::default()
        });
    }
    document
}

/// The same map as a second instance would have it: same ids, same text, separate object.
fn again(document: &Document) -> Document {
    document.clone()
}

fn texts(document: &Document) -> Vec<String> {
    document
        .root
        .children
        .iter()
        .map(|child| child.text.clone())
        .collect()
}

fn find_mut<'a>(node: &'a mut Node, id: &str) -> Option<&'a mut Node> {
    if node.id == id {
        return Some(node);
    }
    node.children
        .iter_mut()
        .find_map(|child| find_mut(child, id))
}

fn set_text(document: &mut Document, id: &str, text: &str) {
    find_mut(&mut document.root, id).expect("a cell").text = text.to_owned();
}

fn find<'a>(document: &'a Document, id: &str) -> &'a Node {
    let mut found = None;
    fn walk<'a>(node: &'a Node, id: &str, found: &mut Option<&'a Node>) {
        if node.id == id {
            *found = Some(node);
        }
        for child in &node.children {
            walk(child, id, found);
        }
    }
    walk(&document.root, id, &mut found);
    found.expect("a cell")
}

#[test]
fn a_cell_only_the_file_changed_comes_from_the_file() {
    let base = map_of(&["alpha", "beta"]);
    let ours = again(&base);
    let mut theirs = again(&base);
    set_text(&mut theirs, "cell-0", "alpha, edited on disk");

    let result = merge(&base, &ours, &theirs);

    assert_eq!(
        texts(&result.document),
        vec!["alpha, edited on disk", "beta"]
    );
    assert!(result.conflicts.is_empty());
    assert_eq!(result.taken, vec!["cell-0"]);
}

#[test]
fn a_cell_only_the_buffer_changed_stays_ours() {
    let base = map_of(&["alpha", "beta"]);
    let mut ours = again(&base);
    let theirs = again(&base);
    set_text(&mut ours, "cell-1", "beta, edited here");

    let merged = merge(&base, &ours, &theirs).document;

    assert_eq!(texts(&merged), vec!["alpha", "beta, edited here"]);
}

#[test]
fn both_sides_changed_one_cell_differently_and_ours_is_kept() {
    // The rule from the design: ours stays in the buffer, and the fact that both moved is said.
    let base = map_of(&["alpha"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    set_text(&mut ours, "cell-0", "mine");
    set_text(&mut theirs, "cell-0", "theirs");

    let result = merge(&base, &ours, &theirs);

    assert_eq!(texts(&result.document), vec!["mine"]);
    assert_eq!(result.conflicts, vec!["cell-0"]);
}

#[test]
fn both_sides_made_the_same_change_and_there_is_nothing_to_say() {
    let base = map_of(&["alpha"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    set_text(&mut ours, "cell-0", "same");
    set_text(&mut theirs, "cell-0", "same");

    let result = merge(&base, &ours, &theirs);

    assert_eq!(texts(&result.document), vec!["same"]);
    assert!(result.conflicts.is_empty());
}

#[test]
fn a_cell_the_file_added_arrives_where_it_stands_there() {
    let base = map_of(&["alpha", "beta", "gamma"]);
    let ours = again(&base);
    let mut theirs = again(&base);
    theirs.root.children[0].children.push(Node {
        id: "inside".to_owned(),
        text: "inside alpha".to_owned(),
        ..Node::default()
    });

    let result = merge(&base, &ours, &theirs);
    let merged = result.document;

    assert_eq!(texts(&merged), vec!["alpha", "beta", "gamma"]);
    assert_eq!(
        find(&merged, "cell-0")
            .children
            .iter()
            .map(|child| child.text.as_str())
            .collect::<Vec<_>>(),
        vec!["inside alpha"]
    );
    assert_eq!(result.added, 1);
}

#[test]
fn each_side_adding_a_cell_keeps_both() {
    // Ids are random, so two instances adding at once is not a collision.
    let base = map_of(&["alpha"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    ours.root.children.push(Node {
        id: "from-buffer".to_owned(),
        text: "from the buffer".to_owned(),
        ..Node::default()
    });
    theirs.root.children.push(Node {
        id: "from-file".to_owned(),
        text: "from the file".to_owned(),
        ..Node::default()
    });

    let merged = merge(&base, &ours, &theirs).document;

    let mut shown = texts(&merged);
    shown.sort();
    assert_eq!(shown, vec!["alpha", "from the buffer", "from the file"]);
}

#[test]
fn a_cell_the_file_deleted_goes_unless_the_buffer_touched_it() {
    let base = map_of(&["alpha", "beta"]);
    let ours = again(&base);
    let mut theirs = again(&base);
    theirs.root.children.remove(0);

    let result = merge(&base, &ours, &theirs);

    assert_eq!(texts(&result.document), vec!["beta"]);
    assert_eq!(result.dropped, 1);
    assert!(result.conflicts.is_empty());
}

#[test]
fn a_cell_the_file_deleted_and_the_buffer_changed_stays_and_is_a_conflict() {
    let base = map_of(&["alpha", "beta"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    set_text(&mut ours, "cell-0", "kept here");
    theirs.root.children.remove(0);

    let result = merge(&base, &ours, &theirs);

    assert_eq!(texts(&result.document), vec!["kept here", "beta"]);
    assert_eq!(result.conflicts, vec!["cell-0"]);
}

#[test]
fn a_cell_the_buffer_deleted_and_the_file_changed_stays_deleted() {
    let base = map_of(&["alpha", "beta"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    ours.root.children.remove(0);
    set_text(&mut theirs, "cell-0", "changed there");

    let result = merge(&base, &ours, &theirs);

    assert_eq!(texts(&result.document), vec!["beta"]);
    assert_eq!(result.conflicts, vec!["cell-0"]);
}

#[test]
fn the_buffers_order_leads_and_the_files_new_cell_keeps_its_place() {
    let base = map_of(&["one", "two", "three"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    let three = ours.root.children.remove(2);
    ours.root.children.insert(0, three);
    theirs.root.children[0].children.push(Node {
        id: "added-after-one".to_owned(),
        text: "added after one".to_owned(),
        ..Node::default()
    });

    let merged = merge(&base, &ours, &theirs).document;

    assert_eq!(texts(&merged), vec!["three", "one", "two"]);
    assert_eq!(
        find(&merged, "cell-0")
            .children
            .iter()
            .map(|child| child.text.as_str())
            .collect::<Vec<_>>(),
        vec!["added after one"]
    );
}

#[test]
fn settings_merge_field_by_field() {
    let base = map_of(&["alpha"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    ours.spacing = 3;
    theirs.layout = spoider_core::document::Shape::Column;

    let merged = merge(&base, &ours, &theirs).document;

    assert_eq!(merged.spacing, 3, "the buffer moved the spacing");
    assert_eq!(
        merged.layout,
        spoider_core::document::Shape::Column,
        "the file moved the shape"
    );
}

#[test]
fn the_cut_stack_merges_as_a_list_of_entries() {
    let base = map_of(&["alpha"]);
    let mut ours = again(&base);
    let mut theirs = again(&base);
    theirs.cut.push(Node {
        id: "cut-file".to_owned(),
        text: "cut in the file".to_owned(),
        ..Node::default()
    });
    ours.cut.push(Node {
        id: "cut-buffer".to_owned(),
        text: "cut in the buffer".to_owned(),
        ..Node::default()
    });

    let merged = merge(&base, &ours, &theirs).document;

    let mut entries: Vec<String> = merged.cut.iter().map(|node| node.text.clone()).collect();
    entries.sort();
    assert_eq!(entries, vec!["cut in the buffer", "cut in the file"]);
}

#[test]
fn a_merge_with_an_unchanged_file_changes_nothing() {
    let base = map_of(&["alpha", "beta"]);
    let mut ours = again(&base);
    set_text(&mut ours, "cell-0", "edited here");

    let result = merge(&base, &ours, &base);

    assert_eq!(result.document, ours);
    assert!(result.conflicts.is_empty() && result.taken.is_empty());
}

#[test]
fn a_merge_of_an_untouched_buffer_is_the_file() {
    let base = map_of(&["alpha", "beta"]);
    let ours = again(&base);
    let mut theirs = again(&base);
    set_text(&mut theirs, "cell-0", "from the file");

    assert_eq!(merge(&base, &ours, &theirs).document, theirs);
}

#[test]
fn the_word_for_a_conflict_counts_cells() {
    assert_eq!(conflicts_word(1), "1 cell");
    assert_eq!(conflicts_word(3), "3 cells");
}
