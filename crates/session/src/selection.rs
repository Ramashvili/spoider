//! The selection: the cursor's cell, the cells picked beside it, and the run's other end.
//!
//! Three things can be on screen at once and only two of them are a set. The cursor is always one
//! cell; `picks` is either empty or holds more than one, because a set of one draws, counts and is
//! acted on exactly as the cursor alone, so storing one would be storing the same thing twice; and
//! `anchor` is where a run started, which is not a selection of its own.
//!
//! Every path that fills the selection goes through `hold`, so nothing can leave a set of one behind.

use std::collections::HashSet;

use crate::tree::Tree;

#[derive(Debug, Clone, Default)]
pub struct Selection {
    /// The caret's cell: the one an action applies to when nothing is picked.
    pub selected: String,
    /// The cells picked besides the caret. Empty, or more than one.
    pub picks: HashSet<String>,
    /// Where a run started, when one is being drawn.
    pub anchor: Option<String>,
}

impl Selection {
    #[must_use]
    pub fn new(selected: &str) -> Self {
        Self {
            selected: selected.to_owned(),
            ..Self::default()
        }
    }

    /// Whether a set is being held, as opposed to just the caret.
    #[must_use]
    pub fn is_set(&self) -> bool {
        !self.picks.is_empty()
    }

    /// What an action applies to: the cells picked, in the order the map draws them.
    ///
    /// Anything picked wins, because it is the more deliberate act: a keyboard run, or cells picked
    /// one at a time in any order. With nothing picked it is the cursor's own cell, which is how
    /// every action behaved before there was a set to have. The order is the map's and not the
    /// reader's, so cutting a set parks its cells in the stack in document order however they were
    /// picked.
    #[must_use]
    pub fn chosen(&self, tree: &Tree) -> Vec<String> {
        if self.picks.is_empty() {
            return vec![self.selected.clone()];
        }
        let picked: Vec<String> = tree
            .order()
            .iter()
            .filter(|id| self.picks.contains(*id))
            .cloned()
            .collect();
        if picked.is_empty() {
            vec![self.selected.clone()]
        } else {
            picked
        }
    }

    /// Move the cursor; a plain move gives up the run and anything picked by hand.
    #[must_use]
    pub fn select(&mut self, id: &str) -> bool {
        if id == self.selected && self.anchor.is_none() && self.picks.is_empty() {
            return false; // a key that could not move it changes nothing on screen
        }
        self.anchor = None;
        self.picks.clear();
        self.selected = id.to_owned();
        true
    }

    /// Add a cell to the selection, or take it out of it.
    ///
    /// What is on screen is what the press adds to, whether it came from a click or from a keyboard
    /// run: a press is one more hand on a set that is already there. The caret goes with a cell being
    /// added, so the camera follows what the reader just chose; taking a cell out leaves the caret
    /// where it is, unless that was the cell removed, in which case the caret steps into what is
    /// left. The root is never picked: it is the map, and it cannot be moved or cut.
    pub fn pick(&mut self, tree: &Tree, root: &str, id: &str) -> bool {
        let mut chosen: HashSet<String> = self.chosen(tree).into_iter().collect();
        if chosen.contains(id) {
            if chosen.len() == 1 {
                return false; // the selection would be empty, and a caret is never nowhere
            }
            chosen.remove(id);
            if id == self.selected {
                // the caret steps into what is left, in the order the map draws it
                if let Some(next) = tree.order().iter().find(|other| chosen.contains(*other)) {
                    self.selected = next.clone();
                }
            }
        } else {
            if id == root {
                return false; // the map's root, or the stack's invisible one
            }
            chosen.insert(id.to_owned());
            self.selected = id.to_owned();
        }
        self.hold(chosen);
        true
    }

    /// Keep a set of cells as the selection, one cell being no set at all.
    pub fn hold(&mut self, chosen: impl IntoIterator<Item = String>) -> bool {
        let picked: HashSet<String> = chosen.into_iter().collect();
        let before = self.picks.clone();
        self.picks = if picked.len() > 1 {
            picked
        } else {
            HashSet::new()
        };
        before != self.picks
    }

    /// Forget picks whose cells are no longer in the document.
    ///
    /// A cut, a delete or a merge can take the cells a reader picked: an id that names nothing would
    /// leave the selection holding a cell that cannot be drawn, and an action over the picks would
    /// take an empty list and do nothing without saying so.
    pub fn settle(&mut self, tree: &Tree) {
        self.picks.retain(|id| tree.contains(id));
    }

    /// Everything the run covers, from the anchor to the caret along their level, both ends in.
    #[must_use]
    pub fn run(&self, tree: &Tree) -> Vec<String> {
        let Some(anchor) = self.anchor.as_deref() else {
            return vec![self.selected.clone()];
        };
        let level = tree.level_of(anchor);
        let Some(start) = level.iter().position(|id| *id == anchor) else {
            return vec![self.selected.clone()];
        };
        let Some(end) = level.iter().position(|id| *id == self.selected) else {
            return vec![self.selected.clone()];
        };
        let (low, high) = if start <= end {
            (start, end)
        } else {
            (end, start)
        };
        level[low..=high]
            .iter()
            .map(|id| (*id).to_owned())
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    fn fixture(name: &str) -> (spoider_core::Document, Tree, String) {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        let document = spoider_core::Document::load(&path).expect("the fixture loads");
        let tree = Tree::build(&document);
        let root = tree.root().to_owned();
        (document, tree, root)
    }

    #[test]
    fn a_set_of_one_is_the_cursor_alone() {
        let (_, tree, _) = fixture("shape-spider");
        let mut selection = Selection::new("x");
        selection.hold(["a".to_owned()]);
        assert!(selection.picks.is_empty());
        selection.hold(["a".to_owned(), "b".to_owned()]);
        assert_eq!(selection.picks.len(), 2);
        assert!(selection.is_set());
        let first = tree.order()[0].clone();
        let last = tree.order().last().expect("a cell").clone();
        selection.hold([last.clone(), first.clone()]);
        assert_eq!(
            selection.chosen(&tree),
            vec![first, last],
            "in the order the map draws them"
        );
    }

    #[test]
    fn moving_gives_up_the_set_and_the_run() {
        let (_, tree, root) = fixture("shape-spider");
        let children = tree.children_of(&root);
        let mut selection = Selection::new(&root);
        selection.hold([children[0].clone(), children[1].clone()]);
        selection.anchor = Some(children[0].clone());
        assert!(selection.select(&children[0]));
        assert!(selection.picks.is_empty(), "a plain move gives the set up");
        assert!(selection.anchor.is_none(), "and the run too");
        assert_eq!(selection.selected, children[0]);
        assert!(
            !selection.select(&children[0]),
            "a move that could not move changes nothing"
        );
    }

    #[test]
    fn picking_adds_moves_the_caret_and_never_leaves_nothing() {
        let (_, tree, root) = fixture("shape-spider");
        let children = tree.children_of(&root);
        let mut selection = Selection::new(&root);
        assert!(
            selection.pick(&tree, &root, &children[0]),
            "the first pick makes a set of two"
        );
        assert_eq!(
            selection.selected, children[0],
            "the caret follows what was added"
        );
        assert_eq!(
            selection.picks.len(),
            2,
            "the set holds the caret's cell too"
        );
        assert!(selection.pick(&tree, &root, &children[1]));
        assert_eq!(selection.picks.len(), 3);
        assert!(
            selection.pick(&tree, &root, &children[0]),
            "taking one out is allowed"
        );
        assert_eq!(selection.picks.len(), 2, "and the set is what is left");
        assert_eq!(
            selection.selected, children[1],
            "taking out a cell that is not the caret leaves the caret"
        );
        assert!(
            selection.pick(&tree, &root, &children[1]),
            "taking out the caret steps it out"
        );
        assert!(
            !selection.pick(&tree, &root, &root),
            "the root is never added, though a set holding it keeps it"
        );
    }

    #[test]
    fn the_caret_steps_into_what_is_left() {
        let (_, tree, root) = fixture("shape-spider");
        let children = tree.children_of(&root);
        let mut selection = Selection::new(&root);
        selection.pick(&tree, &root, &children[0]);
        selection.pick(&tree, &root, &children[1]);
        assert_eq!(selection.selected, children[1]);
        assert!(selection.pick(&tree, &root, &children[1]));
        assert_eq!(
            selection.selected, root,
            "the caret steps into the first cell the map draws of what is left"
        );
    }

    #[test]
    fn a_run_covers_both_ends_of_its_level() {
        let (_, tree, root) = fixture("shape-spider");
        let a_child = tree.children_of(&root)[0].clone();
        let deep = tree.children_of(&a_child)[0].clone();
        let level: Vec<String> = tree
            .level_of(&deep)
            .iter()
            .map(|id| (*id).to_owned())
            .collect();
        assert!(level.len() >= 4, "the fixture has a level of four at least");
        let mut selection = Selection::new(&root);
        assert_eq!(
            selection.run(&tree),
            vec![root.clone()],
            "no anchor is a run of one"
        );
        selection.selected = level[3].clone();
        selection.anchor = Some(level[1].clone());
        assert_eq!(selection.run(&tree), level[1..=3].to_vec());
        selection.anchor = Some(level[3].clone());
        selection.selected = level[1].clone();
        assert_eq!(
            selection.run(&tree),
            level[1..=3].to_vec(),
            "a run is the same both ways"
        );
    }

    #[test]
    fn picks_of_cells_that_are_gone_are_forgotten() {
        let (_, tree, root) = fixture("shape-spider");
        let children = tree.children_of(&root);
        let mut selection = Selection::new(&root);
        selection.hold([children[0].clone(), "not-a-cell".to_owned()]);
        selection.settle(&tree);
        assert_eq!(
            selection.picks.len(),
            1,
            "only the cell that is still there is kept"
        );
        assert!(selection.picks.contains(&children[0]));
    }

    #[test]
    fn a_pick_that_changes_nothing_says_so() {
        let (_, tree, root) = fixture("shape-spider");
        let mut selection = Selection::new(&root);
        assert!(
            !selection.pick(&tree, &root, &root),
            "picking the map's root does nothing"
        );
        assert!(selection.picks.is_empty());
    }
}
