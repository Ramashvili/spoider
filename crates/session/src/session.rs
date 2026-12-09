//! The session: a document, where the keys are, and the steps behind them.
//!
//! Every action here is one step of history and one cursor rule, in that order: remember the map as
//! it stands, change it, then put the cursor where the reader expects to be. A caller that wants to
//! say something about a change it refused asks first (`movable_under`), because an action that
//! quietly takes an undo step for nothing makes `^Z` walk through edits that never happened.

use spoider_core::Document;

use crate::history::History;
use crate::place::Place;
use crate::selection::Selection;
use crate::tree::Tree;

pub struct Session {
    pub document: Document,
    pub tree: Tree,
    pub selection: Selection,
    pub places: Place,
    history: History,
}

impl Session {
    /// Open a map with the keys on its main cell.
    #[must_use]
    pub fn new(document: Document) -> Self {
        let tree = Tree::build(&document);
        let selection = Selection::new(tree.root());
        Self {
            document,
            tree,
            selection,
            places: Place::default(),
            history: History::new(),
        }
    }

    /// The index again, after the document changed.
    fn rebuild(&mut self) {
        self.tree = Tree::build(&self.document);
    }

    /// Remember the map before an edit, so `^Z` can put it back.
    fn record(&mut self) {
        self.history.record(&self.document);
    }

    /// Make a cell under the selected one and leave the cursor on it.
    ///
    /// The new cell is empty and the shell opens it for typing: a cell is made to hold words, and a
    /// key that made one and left it closed would be a key that did nothing visible.
    pub fn add_child(&mut self) -> String {
        self.record();
        let id = self
            .document
            .add_child(&self.selection.selected.clone(), "");
        self.rebuild();
        self.selection.select(&id);
        id
    }

    /// Make a cell after the selected one, among its siblings.
    pub fn add_sibling(&mut self) -> Option<String> {
        let selected = self.selection.selected.clone();
        // the map's root has no siblings, and asking the document to make one answers None
        self.tree.parent_of(&selected)?;
        self.record();
        let id = self.document.add_sibling(&selected, "")?;
        self.rebuild();
        self.selection.select(&id);
        Some(id)
    }

    /// Delete everything selected as one step, and say whether anything went.
    ///
    /// The cursor never lands on nothing: one cell leaves it on the cell that took its place, a set
    /// leaves it on the parent the set hung from.
    pub fn delete(&mut self) -> bool {
        let ids = self.selection.chosen(&self.tree);
        if ids.iter().any(|id| id == self.tree.root()) {
            return false; // the root is the map
        }
        self.record();
        let mut landings: Vec<String> = Vec::new();
        for id in &ids {
            if let Some((_, successor)) = self.document.delete(id) {
                landings.push(successor);
            }
        }
        if landings.is_empty() {
            self.history.undo(&self.document);
            return false;
        }
        self.rebuild();
        let landing = if ids.len() == 1 {
            landings.remove(0)
        } else {
            ids.first()
                .and_then(|id| self.tree.parent_of(id))
                .map_or_else(|| self.tree.root().to_owned(), str::to_owned)
        };
        let landing = if self.tree.contains(&landing) {
            landing
        } else {
            self.tree.root().to_owned()
        };
        self.selection.anchor = None;
        self.selection.hold(std::iter::empty());
        self.selection.select(&landing);
        true
    }

    /// Fold or open the selected cell's branch, if it has one.
    pub fn toggle_fold(&mut self) -> bool {
        let id = self.selection.selected.clone();
        let Some(node) = self.document.find(&id) else {
            return false;
        };
        if node.children.is_empty() {
            return false;
        }
        let folded = !node.collapsed;
        self.record();
        self.document.set_folded(&id, folded);
        true
    }

    /// Move the selection under another cell: what a drag that ends on one means.
    ///
    /// Asked before the step is taken, because a drag onto itself or into its own branch says so and
    /// changes nothing, and a refused drag must not leave a step behind for `^Z` to walk through.
    pub fn move_under(&mut self, target: &str) -> bool {
        let ids = self.selection.chosen(&self.tree);
        if self.document.movable_under(&ids, target).is_empty() {
            return false;
        }
        self.record();
        self.document.reparent(&ids, target);
        self.rebuild();
        self.selection.hold(ids);
        true
    }

    /// Walk one step back.
    pub fn undo(&mut self) -> bool {
        let Some(step) = self.history.undo(&self.document) else {
            return false;
        };
        self.document = step;
        self.rebuild();
        self.selection.settle(&self.tree);
        true
    }

    /// Walk one step forward.
    pub fn redo(&mut self) -> bool {
        let Some(step) = self.history.redo(&self.document) else {
            return false;
        };
        self.document = step;
        self.rebuild();
        self.selection.settle(&self.tree);
        true
    }

    /// How far back `^Z` can walk.
    #[must_use]
    pub fn depth(&self) -> usize {
        self.history.undo_depth()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn session(name: &str) -> Session {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        Session::new(Document::load(&path).expect("the fixture loads"))
    }

    #[test]
    fn a_new_cell_is_empty_and_the_cursor_stands_in_it() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let made = session.add_child();
        assert_eq!(session.selection.selected, made);
        assert_eq!(session.document.find(&made).expect("the cell").text, "");
        assert_eq!(session.tree.parent_of(&made), Some(&root[..]));
        assert_eq!(session.depth(), 1, "making a cell is a step");
    }

    #[test]
    fn a_sibling_cannot_be_made_for_the_root() {
        let mut session = session("shape-spider");
        assert!(session.add_sibling().is_none());
        assert_eq!(session.depth(), 0, "a refused action leaves no step behind");
    }

    #[test]
    fn a_cell_made_by_mistake_can_be_taken_back() {
        let mut session = session("shape-spider");
        let before = session.document.count();
        let made = session.add_child();
        assert_eq!(session.document.count(), before + 1);
        assert!(session.undo());
        assert_eq!(
            session.document.count(),
            before,
            "the step put the map back"
        );
        assert!(session.document.find(&made).is_none());
        assert!(session.redo());
        assert_eq!(session.document.count(), before + 1);
    }

    #[test]
    fn deleting_a_leaf_lands_on_the_neighbour() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        let victim = children[children.len() - 1].clone();
        session.selection.select(&victim);
        assert!(session.delete());
        assert_eq!(
            session.selection.selected,
            children[children.len() - 2],
            "the cell before it takes the cursor"
        );
    }

    #[test]
    fn deleting_a_set_lands_on_the_parent() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        session.selection.hold(children.iter().take(2).cloned());
        assert!(session.delete());
        assert_eq!(
            session.selection.selected, root,
            "a run leaves you on the branch it hung from"
        );
        assert!(
            !session.selection.is_set(),
            "and the set is gone with its cells"
        );
    }

    #[test]
    fn the_root_is_never_deleted() {
        let mut session = session("shape-spider");
        assert!(!session.delete());
        assert_eq!(session.depth(), 0);
    }

    #[test]
    fn folding_says_whether_the_branch_had_anything_to_fold() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let leaf = session.tree.children_of(&root)[0].clone();
        let deeper = session.tree.children_of(&leaf)[0].clone();
        let _ = deeper;
        session.selection.select(&root);
        assert!(session.toggle_fold(), "the root has a branch");
        assert!(session.document.find(&root).expect("the root").collapsed);
        assert!(session.undo());
        assert!(
            !session.document.find(&root).expect("the root").collapsed,
            "a fold is a step"
        );
    }

    #[test]
    fn a_drag_onto_itself_changes_nothing_and_leaves_no_step() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let branch = session.tree.children_of(&root)[0].clone();
        session.selection.select(&branch);
        assert!(
            !session.move_under(&branch),
            "a cell cannot go inside itself"
        );
        assert_eq!(session.depth(), 0);
    }

    #[test]
    fn a_drag_carries_the_set_and_keeps_it_picked() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        let host = children[0].clone();
        let mover = children[2].clone();
        session.selection.selected = host.clone();
        session.selection.hold([host.clone(), mover.clone()]);
        let moved = session.selection.chosen(&session.tree);
        assert_eq!(moved.len(), 2, "two cells are going");
        assert!(
            session.move_under(&children[1]),
            "a sibling is a fine place to go"
        );
        assert_eq!(session.tree.parent_of(&moved[1]), Some(&children[1][..]));
    }
}
