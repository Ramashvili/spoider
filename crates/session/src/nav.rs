//! Selection movement over the tree.
//!
//! The arrows answer the hierarchy first: a parent, a child, a sibling. Where the hierarchy has
//! nothing to say, the picture does, which is `canvas.rs`. Everything here is a question about the
//! tree, so everything here is checkable without a screen.

use spoider_core::{Layout, Shape};

use crate::tree::Tree;

/// The parent, or the cell itself when it has none.
#[must_use]
pub fn to_parent(tree: &Tree, id: &str) -> String {
    tree.parent_of(id)
        .map_or_else(|| id.to_owned(), str::to_owned)
}

/// The first child, or the cell itself when it has none.
#[must_use]
pub fn to_child(tree: &Tree, id: &str) -> String {
    tree.children_of(id)
        .first()
        .map_or_else(|| id.to_owned(), Clone::clone)
}

/// The first child drawn on the requested side, or the cell itself when that side is empty.
///
/// The split is always the spider's, whatever shape draws the map: this answers the root, the one
/// cell with children on both sides, and the single-sided shapes reach their sideways arrows through
/// the parent and child rules first. A branch map asking this question at its root gets the same
/// half-and-half answer the spider would, which is the answer it has always got.
#[must_use]
pub fn to_child_on_side(tree: &Tree, id: &str, want: i32) -> String {
    for child in tree.children_of(id) {
        if split_side(tree, child) == want {
            return child.clone();
        }
    }
    id.to_owned()
}

/// Which half of the root's children this cell hangs in: +1 for the first half, -1 for the rest.
#[must_use]
pub fn split_side(tree: &Tree, id: &str) -> i32 {
    let chain = tree.path_to(id);
    if chain.len() < 2 {
        return 1;
    }
    let owner = chain[1];
    let children = tree.children_of(tree.root());
    let split = children.len().div_ceil(2);
    for (index, child) in children.iter().enumerate() {
        if child == owner {
            return if index < split { 1 } else { -1 };
        }
    }
    1
}

/// The previous or next sibling, climbing to the parent's siblings when at an edge.
///
/// The climb is the point: at the last child of a branch, "next" is the next cell the map reads,
/// which is a cousin rather than nothing.
#[must_use]
pub fn to_sibling(tree: &Tree, id: &str, delta: i32) -> String {
    let mut current = id.to_owned();
    loop {
        let Some(parent) = tree.parent_of(&current) else {
            return id.to_owned();
        };
        let siblings = tree.children_of(parent);
        let Some(index) = siblings.iter().position(|child| child == &current) else {
            return id.to_owned();
        };
        let target = i64::try_from(index).unwrap_or(0) + i64::from(delta);
        if target >= 0 && (target as usize) < siblings.len() {
            return siblings[target as usize].clone();
        }
        current = parent.to_owned();
    }
}

/// +1 when the cell hangs off the right of the root, -1 when off the left.
///
/// The spider splits the root's children between the two sides; the branch shapes are single-sided,
/// `branch-left` hanging everything off the left; the stacked shapes and the outline hang everything
/// off the right, where the side decides nothing.
#[must_use]
pub fn side(tree: &Tree, shape: Shape, id: &str) -> i32 {
    if shape == Shape::BranchLeft {
        return -1;
    }
    if shape != Shape::Spider {
        return 1;
    }
    split_side(tree, id)
}

/// Whether one cell is a parent, a child or a sibling of the other.
///
/// These are the moves the arrows made before the canvas had a say, so they keep priority: a reader
/// who learned that up walks the siblings should not have it climb out of the branch because some
/// unrelated cell happens to sit above.
#[must_use]
pub fn is_direct_relative(tree: &Tree, here: &str, there: &str) -> bool {
    if here == there {
        return false;
    }
    let parent_here = tree.parent_of(here);
    let parent_there = tree.parent_of(there);
    if parent_there == Some(here) {
        return true;
    }
    if parent_here == Some(there) {
        return true;
    }
    parent_here.is_some() && parent_here == parent_there
}

/// The cell `delta` places away in the drawn order, which in an outline is reading order.
///
/// An outline stacks its cells one under the next, so "below" and "next in the document" are the
/// same question. Sorting on the box's own corner answers it for any drawing: the order is the
/// order the rows were placed in, and a cell that is not drawn is simply not in the list.
#[must_use]
pub fn by_row(layout: &Layout, here: &str, delta: i32) -> String {
    let mut order: Vec<&spoider_core::Placed> = layout.boxes.iter().collect();
    order.sort_by_key(|box_| (box_.y, box_.x));
    let Some(index) = order.iter().position(|box_| box_.id == here) else {
        return here.to_owned();
    };
    let target = i64::try_from(index).unwrap_or(0) + i64::from(delta);
    if target < 0 || target as usize >= order.len() {
        return here.to_owned();
    }
    order[target as usize].id.clone()
}

/// Where the cursor goes when the cells at `index` and above are gone: the one that slid into the
/// gap, else the last one before it, else the parent.
#[must_use]
pub fn standing_after(tree: &Tree, parent: &str, index: usize) -> String {
    let children = tree.children_of(parent);
    if let Some(child) = children.get(index) {
        return child.clone();
    }
    if let Some(child) = children.last() {
        return child.clone();
    }
    parent.to_owned()
}

/// The top of the tree this cell belongs to: the map's root.
#[must_use]
pub fn tree_root(tree: &Tree, id: &str) -> String {
    let mut current = id;
    for _ in 0..400 {
        match tree.parent_of(current) {
            None => return current.to_owned(),
            Some(parent) => current = parent,
        }
    }
    id.to_owned()
}

/// The entry this cell belongs to: the top of a cut's own tree.
///
/// The cut stack is one document whose root nothing draws, so the climb stops at the entry rather
/// than at that root: each entry is a tree with a main cell of its own.
#[must_use]
pub fn to_entry(tree: &Tree, id: &str) -> String {
    let mut current = id;
    loop {
        match tree.parent_of(current) {
            None => return current.to_owned(),
            Some(parent) if parent == tree.root() => return current.to_owned(),
            Some(parent) => current = parent,
        }
    }
}

/// The main cell of the tree the cursor is in.
#[must_use]
pub fn to_home(tree: &Tree, id: &str) -> String {
    tree_root(tree, id)
}

/// The deepest cell below this one: follow last children while the branch is open.
///
/// A folded branch is where the walk stops, because that is as deep as the map currently shows.
#[must_use]
pub fn to_end(tree: &Tree, id: &str) -> String {
    let mut current = id.to_owned();
    let mut steps = 0;
    loop {
        let children = tree.children_of(&current);
        if children.is_empty() || tree.is_folded(&current) || steps >= 400 {
            return current;
        }
        current = children[children.len() - 1].clone();
        steps += 1;
    }
}

/// The first or last sibling under the same parent.
#[must_use]
pub fn to_extreme_sibling(tree: &Tree, id: &str, last: bool) -> String {
    let Some(parent) = tree.parent_of(id) else {
        return id.to_owned();
    };
    let children = tree.children_of(parent);
    if children.is_empty() {
        return id.to_owned();
    }
    if last {
        children[children.len() - 1].clone()
    } else {
        children[0].clone()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn tree(name: &str) -> (spoider_core::Document, Tree) {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        let document = spoider_core::Document::load(&path).expect("the fixture loads");
        let tree = Tree::build(&document);
        (document, tree)
    }

    #[test]
    fn relatives_are_parents_children_and_siblings() {
        let (document, tree) = tree("shape-spider");
        let root = tree.root().to_owned();
        let first = tree.children_of(&root)[0].clone();
        let second = tree.children_of(&root)[1].clone();
        assert!(
            !is_direct_relative(&tree, &root, &root),
            "a cell is not its own relative"
        );
        assert!(is_direct_relative(&tree, &root, &first), "a child is");
        assert!(is_direct_relative(&tree, &first, &root), "a parent is");
        assert!(is_direct_relative(&tree, &first, &second), "a sibling is");
        let grandchild = tree.children_of(&first)[0].clone();
        assert!(
            !is_direct_relative(&tree, &root, &grandchild),
            "a grandchild is not"
        );
        assert!(
            !is_direct_relative(&tree, &grandchild, &second),
            "a cousin is not"
        );
        assert_eq!(document.layout, spoider_core::Shape::Spider);
    }

    #[test]
    fn the_cursor_stands_where_the_gap_closed() {
        let (_, tree) = tree("shape-spider");
        let root = tree.root().to_owned();
        let children = tree.children_of(&root);
        assert_eq!(standing_after(&tree, &root, 0), children[0]);
        assert_eq!(
            standing_after(&tree, &root, children.len()),
            children[children.len() - 1],
            "past the end is the last one"
        );
        let leaf = children[children.len() - 1].clone();
        assert!(tree.children_of(&leaf).is_empty());
        assert_eq!(
            standing_after(&tree, &leaf, 0),
            leaf,
            "an empty branch is its own answer"
        );
    }

    #[test]
    fn a_sibling_at_an_edge_climbs_out() {
        let (_, tree) = tree("shape-spider");
        let root = tree.root().to_owned();
        let children = tree.children_of(&root);
        let middle = children[1].clone();
        let mid_last = tree.children_of(&middle)[1].clone();
        let deep = tree.children_of(&mid_last)[0].clone();
        let siblings = tree.children_of(&middle);
        assert_eq!(
            to_sibling(&tree, &deep, 1),
            siblings[2],
            "the only child's next is its parent's next"
        );
        assert_eq!(
            to_sibling(&tree, &deep, -1),
            siblings[0],
            "and its previous is its parent's previous"
        );
        assert_eq!(
            to_sibling(&tree, &root, 1),
            root,
            "the root has no siblings"
        );
        assert_eq!(
            to_sibling(&tree, &children[2], 1),
            children[2],
            "the last branch under the root has nowhere further to climb"
        );
    }
}
