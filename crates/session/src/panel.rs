//! The cut stack as a pane: its entries, stacked newest first, with keys of their own.
//!
//! The panel is not a window onto the stack, it *is* the stack: its top level is the list of cuts, so
//! a cell deleted here leaves the stack, a cell cut here goes back on it, and a name typed here is
//! the name the next paste carries. Nothing about the map changes while the panel has the keys — the
//! map keeps its own cursor, and the panel keeps its own.

use spoider_core::layout::compute_stack_taking;
use spoider_core::{Document, Layout, Node, compute_taking};

use crate::selection::Selection;
use crate::tree::Tree;

/// The id of the panel's invisible root: the list of cuts, which nothing draws.
pub const ROOT: &str = "\u{0}stack";

#[derive(Debug, Clone)]
pub struct Panel {
    /// The cuts as a document, newest first, under an invisible root.
    pub document: Document,
    pub tree: Tree,
    pub selection: Selection,
    /// The spacing the entries are drawn with: the map's, because the panel is a look at the map's
    /// own stack. The document holds the defaults a fresh map starts with, as the panel is a
    /// document of its own.
    pub spacing: i32,
    /// Cells another instance has open, which wear a lock and take the room it needs.
    pub taken: Vec<String>,
}

impl Panel {
    /// Build the panel from a stack: newest at the top, which is the order a paste takes them off.
    #[must_use]
    pub fn new(cut: &[Node], spacing: i32) -> Self {
        let document = Document::empty(Node {
            id: ROOT.to_owned(),
            text: String::new(),
            children: cut.iter().rev().cloned().collect(),
            ..Node::default()
        });
        let tree = Tree::build(&document);
        let first = tree
            .children_of(ROOT)
            .first()
            .cloned()
            .unwrap_or_else(|| ROOT.to_owned());
        Self {
            taken: Vec::new(),
            document,
            tree,
            selection: Selection::new(&first),
            spacing,
        }
    }

    /// The cuts, oldest first: the order the map keeps them in.
    #[must_use]
    pub fn entries(&self) -> Vec<Node> {
        let mut entries = self.document.root.children.clone();
        entries.reverse();
        entries
    }

    /// The panel's picture: one branch per entry, stacked with a blank row between them.
    #[must_use]
    pub fn layout(&self) -> Layout {
        let entries: Vec<Node> = self.document.root.children.clone();
        compute_stack_taking(&entries, self.spacing, &self.taken)
    }

    /// The box a cell of the panel would be drawn in, which the camera and the caret both need.
    #[must_use]
    pub fn layout_of_entry(&self, entry: &str) -> Layout {
        let Some(node) = self.document.find(entry) else {
            return compute_stack_taking(&[], 0, &[]);
        };
        compute_taking(node, self.spacing, spoider_core::Shape::Branch, &self.taken)
    }

    /// The id of the entry a cell belongs to, which is the cut the cell would be pasted as.
    #[must_use]
    pub fn entry_of<'a>(&'a self, id: &'a str) -> Option<&'a str> {
        let mut current = id;
        loop {
            match self.tree.parent_of(current) {
                Some(parent) if parent == ROOT => return Some(current),
                Some(parent) => current = parent,
                None => return None,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::Session;
    use std::path::Path;

    fn session(name: &str) -> Session {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        Session::new(Document::load(&path).expect("the fixture loads"))
    }

    #[test]
    fn the_newest_cut_is_the_top_entry() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        session.selection.select(&children[0]);
        assert!(session.cut());
        let first = session.document.cut.last().expect("a cut").text.clone();
        session.selection.select(&children[2]);
        assert!(session.cut());
        let second = session.document.cut.last().expect("a cut").text.clone();
        assert_ne!(first, second);

        session.open_stack();
        let panel = session.panel.as_ref().expect("the panel is open");
        let top = panel.document.root.children.first().expect("an entry");
        assert_eq!(top.text, second, "the newest cut is the entry at the top");
    }

    #[test]
    fn a_panel_entry_hangs_its_children_to_the_right() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let branch = session.tree.children_of(&root)[0].clone();
        session.selection.select(&branch);
        assert!(session.cut());
        session.open_stack();
        let panel = session.panel.as_ref().expect("the panel is open");
        let layout = panel.layout();
        assert!(layout.width > 0 && layout.height > 0);
        let entry = panel
            .document
            .root
            .children
            .first()
            .expect("an entry")
            .id
            .clone();
        let entry_box = layout.box_of(&entry).expect("the entry is drawn");
        assert_eq!(entry_box.x, 0, "entries start at the left of the panel");
        let child = panel.document.root.children[0].children.first();
        if let Some(child) = child {
            let child_box = layout.box_of(&child.id).expect("the child is drawn");
            assert!(child_box.x > entry_box.x, "a child hangs to the right");
        }
    }
}
