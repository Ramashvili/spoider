//! The tree, indexed: who is whose parent, who stands where, and what a level holds.
//!
//! A document is a nested value, which is the right shape for a file and the wrong shape for a
//! cursor: arrows ask for a parent, a sibling and the cell above, and answering those by walking
//! the nesting every time is how a map of a thousand cells feels slow. The index is built from the
//! document once and rebuilt when the document changes, which is cheaper than keeping it in step.

use std::collections::{HashMap, HashSet};

use spoider_core::Document;

/// Where a cell sits in the tree, and what sits around it.
#[derive(Debug, Clone, Default)]
pub struct Tree {
    root: String,
    parent: HashMap<String, Option<String>>,
    children: HashMap<String, Vec<String>>,
    depth: HashMap<String, usize>,
    /// Document order: the root, then each branch's cells before the next branch's.
    order: Vec<String>,
    /// One entry per depth, in document order: the row a run walks.
    levels: HashMap<usize, Vec<String>>,
    /// Cells whose branches are folded, so nothing below them is on show.
    folded: HashSet<String>,
}

impl Tree {
    /// Index a document.
    #[must_use]
    pub fn build(document: &Document) -> Self {
        let mut tree = Self {
            root: document.root.id.clone(),
            ..Self::default()
        };
        tree.visit(&document.root, None, 0);
        tree
    }

    fn visit(&mut self, node: &spoider_core::Node, parent: Option<&str>, depth: usize) {
        let id = node.id.clone();
        self.parent.insert(id.clone(), parent.map(str::to_owned));
        self.depth.insert(id.clone(), depth);
        self.levels.entry(depth).or_default().push(id.clone());
        self.order.push(id.clone());
        if node.collapsed {
            self.folded.insert(id.clone());
        }
        self.children.insert(
            id.clone(),
            node.children.iter().map(|child| child.id.clone()).collect(),
        );
        for child in &node.children {
            self.visit(child, Some(&id), depth + 1);
        }
    }

    /// The map's main cell.
    #[must_use]
    pub fn root(&self) -> &str {
        &self.root
    }

    /// Whether this id belongs to the tree.
    #[must_use]
    pub fn contains(&self, id: &str) -> bool {
        self.depth.contains_key(id)
    }

    /// The parent's id, or None for the root.
    #[must_use]
    pub fn parent_of(&self, id: &str) -> Option<&str> {
        self.parent.get(id).and_then(|parent| parent.as_deref())
    }

    /// The children's ids, in the order they were made.
    #[must_use]
    pub fn children_of(&self, id: &str) -> &[String] {
        self.children.get(id).map_or(&[], Vec::as_slice)
    }

    /// How deep the cell is, the root being zero.
    #[must_use]
    pub fn depth_of(&self, id: &str) -> Option<usize> {
        self.depth.get(id).copied()
    }

    /// Every cell at this cell's depth, in the order the map reads.
    ///
    /// A level is the row a run walks: its own siblings first, and when they run out, the children
    /// of the next branch along, which are cousins at the same depth.
    #[must_use]
    pub fn level_of(&self, id: &str) -> Vec<&str> {
        let Some(depth) = self.depth_of(id) else {
            return Vec::new();
        };
        self.levels
            .get(&depth)
            .map(|row| row.iter().map(String::as_str).collect())
            .unwrap_or_default()
    }

    /// Root-first chain of ancestors, ending at the cell itself.
    #[must_use]
    pub fn path_to<'a>(&'a self, id: &'a str) -> Vec<&'a str> {
        let mut chain = vec![id];
        let mut current = id;
        while let Some(parent) = self.parent_of(current) {
            chain.push(parent);
            current = parent;
        }
        chain.reverse();
        chain
    }

    /// Whether this cell's branch is folded shut.
    #[must_use]
    pub fn is_folded(&self, id: &str) -> bool {
        self.folded.contains(id)
    }

    /// The cell's place among its siblings, or None for the root.
    #[must_use]
    pub fn position_of(&self, id: &str) -> Option<usize> {
        let parent = self.parent_of(id)?;
        self.children_of(parent)
            .iter()
            .position(|child| child == id)
    }

    /// Every cell in document order.
    #[must_use]
    pub fn order(&self) -> &[String] {
        &self.order
    }
}
