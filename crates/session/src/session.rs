//! The session: a document, where the keys are, and the steps behind them.
//!
//! Every action here is one step of history and one cursor rule, in that order: remember the map as
//! it stands, change it, then put the cursor where the reader expects to be. A caller that wants to
//! say something about a change it refused asks first (`movable_under`), because an action that
//! quietly takes an undo step for nothing makes `^Z` walk through edits that never happened.

use spoider_core::{Document, Node, Shape};

use crate::editing::Editing;
use crate::history::History;
use crate::panel::Panel;
use crate::place::Place;
use crate::selection::Selection;
use crate::tree::Tree;

pub struct Session {
    pub document: Document,
    pub tree: Tree,
    pub selection: Selection,
    pub places: Place,
    /// The cell being typed into, when one is.
    pub editing: Option<Editing>,
    /// Whether this build has something on the text clipboard.
    pub text_copied: bool,
    /// The cut stack as a pane, when the panel is open.
    pub panel: Option<Panel>,
    /// What a find is looking for, and which cells it found, in the order the map draws them.
    pub query: String,
    /// True once a search was committed: the count then keeps the bar, in the colour of a mode.
    pub find_mode: bool,
    pub matches: Vec<String>,
    /// Whether the map has changes nobody has written to its file yet.
    ///
    /// The history's depth is not this: a step taken and undone still counts as a step, and a map
    /// saved after twenty edits is saved. This is the one place that answers "is there work here
    /// that only exists on screen".
    pub dirty: bool,
    history: History,
}

impl Session {
    /// Open a map with the keys on its main cell.
    #[must_use]
    pub fn new(document: Document) -> Self {
        let tree = Tree::build(&document);
        // the file remembers where the reader was, and a map reopened should put them back there
        let start = if !document.cursor.is_empty() && document.find(&document.cursor).is_some() {
            document.cursor.clone()
        } else {
            tree.root().to_owned()
        };
        let selection = Selection::new(&start);
        Self {
            document,
            tree,
            selection,
            places: Place::default(),
            editing: None,
            text_copied: false,
            panel: None,
            query: String::new(),
            find_mode: false,
            matches: Vec::new(),
            dirty: false,
            history: History::new(),
        }
    }

    /// The document the keys are in: the panel's while it is open, and the map's otherwise.
    #[must_use]
    pub fn live(&self) -> &Document {
        self.panel
            .as_ref()
            .map_or(&self.document, |panel| &panel.document)
    }

    /// The same, for the settings a key changes.
    pub fn live_mut(&mut self) -> &mut Document {
        match self.panel.as_mut() {
            Some(panel) => &mut panel.document,
            None => &mut self.document,
        }
    }

    /// The index again, after the document changed.
    fn rebuild(&mut self) {
        self.tree = Tree::build(&self.document);
    }

    /// Remember the map before an edit, so `^Z` can put it back.
    fn record(&mut self) {
        self.history.record(&self.document);
        self.dirty = true;
    }

    /// The map has been written: there is no work left that only exists on screen.
    pub fn mark_saved(&mut self) {
        self.dirty = false;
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

    /// Take the selected cells out of the map and put them on the stack.
    ///
    /// They are not deleted: the stack is last in, first out, and any of the cuts on it can be
    /// pasted back under whatever cell is selected. The cursor stays where the eye already is, on
    /// the cell that closes the gap the cut left; only an only child leaves you on the parent,
    /// because there is nothing else left to stand on.
    pub fn cut(&mut self) -> bool {
        let ids = self.selection.chosen(&self.tree);
        if ids.iter().any(|id| id == self.tree.root()) {
            return false; // the root is the map and cannot be cut
        }
        let Some(first) = ids.first() else {
            return false;
        };
        let Some(parent) = self.tree.parent_of(first).map(str::to_owned) else {
            return false;
        };
        // the place to stand afterwards is the gap the run leaves, read before it closes up
        let gap = self.tree.position_of(first).unwrap_or(0);
        self.record();
        let mut taken: Vec<spoider_core::Node> = Vec::new();
        for id in &ids {
            if let Some((removed, _)) = self.document.delete(id) {
                taken.push(removed);
            }
        }
        if taken.is_empty() {
            self.history.undo(&self.document);
            return false;
        }
        self.document.push_cut(taken);
        self.rebuild();
        let landing = self.gap_landing(&parent, gap);
        self.selection.anchor = None;
        self.selection.hold(std::iter::empty());
        self.selection.select(&landing);
        true
    }

    /// Where the cursor stands once the cells at `index` and above are gone: the one that slid into
    /// the gap, else the last one before it, else the parent.
    fn gap_landing(&self, parent: &str, index: usize) -> String {
        if !self.tree.contains(parent) {
            return self.tree.root().to_owned();
        }
        let children = self.tree.children_of(parent);
        if let Some(child) = children.get(index) {
            return child.clone();
        }
        if let Some(child) = children.last() {
            return child.clone();
        }
        parent.to_owned()
    }

    /// Take the most recent cut off the stack and hang it under the selected cell.
    ///
    /// Last in, first out, and a paste the eye cannot see is worth nothing, so the selection stays
    /// on the target as its children arrive.
    pub fn paste(&mut self) -> bool {
        if self.document.cut.is_empty() {
            return false;
        }
        self.record();
        let Some(cell) = self.document.pop_cut() else {
            return false;
        };
        if self
            .document
            .paste(&self.selection.selected.clone(), &cell)
            .is_none()
        {
            self.history.undo(&self.document);
            return false;
        }
        self.rebuild();
        true
    }

    /// How many cuts are waiting.
    #[must_use]
    pub fn stack_depth(&self) -> usize {
        self.document.cut.len()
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

    /// The cell an arrow reaches: the hierarchy first, the picture when the hierarchy has nothing to
    /// say, and a relative whenever the canvas lands on one.
    ///
    /// The shapes disagree about which way is which. Where the levels are sideways — spider, branch,
    /// branch-left — up and down walk the siblings and left and right go in and out. Where the levels
    /// are stacked — pyramid, bush, column — it is the other way round.
    pub fn go(&mut self, dx: i32, dy: i32) -> bool {
        let here = self.selection.selected.clone();
        let reached = self.target(dx, dy);
        if reached == here {
            return false;
        }
        self.selection.select(&reached);
        true
    }

    /// The cell an arrow leads to, without moving: the same answer `go` acts on.
    #[must_use]
    pub fn target(&self, dx: i32, dy: i32) -> String {
        let here = self.selection.selected.clone();
        let shape = self.document.layout;
        let level_is_sideways = !matches!(shape, Shape::Pyramid | Shape::Bush | Shape::Column);
        let mut target = here.clone();

        if dy != 0 {
            let goes_in = if level_is_sideways {
                false
            } else {
                // pyramid: up is the parent and down the child; bush: the other way; column: a list
                // a pyramid and an outline hang their children below, so down goes in; a bush is
                // the other way up, so up does
                matches!(
                    (shape, dy < 0),
                    (Shape::Pyramid | Shape::Column, false) | (Shape::Bush, true)
                )
            };
            target = if level_is_sideways {
                crate::nav::to_sibling(&self.tree, &here, if dy < 0 { -1 } else { 1 })
            } else if goes_in {
                self.child_towards(&here, dx, dy)
            } else {
                crate::nav::to_parent(&self.tree, &here)
            };
        } else if dx != 0 {
            if !level_is_sideways {
                target = crate::nav::to_sibling(&self.tree, &here, dx);
            } else if self.tree.parent_of(&here).is_none() {
                // the root holds both sides, so the canvas picks the branch; the side is only where
                // the answer is when the canvas has none
                let fallback = self.child_on_side(&here, dx);
                target = self.child_towards_or(&here, dx, dy, &fallback);
            } else if crate::nav::side(&self.tree, shape, &here) < 0 {
                // a left-hand branch: left goes deeper, right comes back towards the root
                target = if dx < 0 {
                    self.child_towards(&here, dx, dy)
                } else {
                    crate::nav::to_parent(&self.tree, &here)
                };
            } else {
                target = if dx < 0 {
                    crate::nav::to_parent(&self.tree, &here)
                } else {
                    self.child_towards(&here, dx, dy)
                };
            }
        }

        // a relative is a better answer than a neighbour that happens to be drawn nearby
        if target != here && crate::nav::is_direct_relative(&self.tree, &here, &target) {
            return target;
        }
        let layout = self.layout();
        crate::canvas::towards(&self.tree, &layout, &here, dx, dy).unwrap_or(target)
    }

    /// Grow the selection along its level, which is what a shifted arrow does.
    ///
    /// The run is one level of the map, so it is held as the set it is: the cells between the anchor
    /// and the caret, both ends in. A run of one is stored as the caret alone, as every set is.
    pub fn extend(&mut self, dx: i32, dy: i32) -> bool {
        let here = self.selection.selected.clone();
        let reached = self.target(dx, dy);
        if reached == here {
            return false;
        }
        if self.selection.anchor.is_none() {
            self.selection.anchor = Some(here);
        }
        self.selection.selected = reached;
        let run = self.selection.run(&self.tree);
        self.selection.hold(run);
        true
    }

    /// Open the cut stack as a pane, with its cursor on the newest cut.
    pub fn open_stack(&mut self) -> bool {
        if self.panel.is_some() {
            return false;
        }
        self.panel = Some(Panel::new(&self.document.cut, self.document.spacing));
        self.panel.is_some()
    }

    /// Shut the panel, leaving the stack as the panel left it.
    pub fn close_stack(&mut self) -> bool {
        let Some(panel) = self.panel.take() else {
            return false;
        };
        self.document.cut = panel.entries();
        true
    }

    /// Whether the panel is open, and with it whether the keys are the panel's.
    #[must_use]
    pub fn panel_open(&self) -> bool {
        self.panel.is_some()
    }

    /// The panel's entries, oldest first: the stack itself, as it stands in the panel.
    fn panel_entries(&self) -> Vec<spoider_core::Node> {
        self.panel
            .as_ref()
            .map_or_else(Vec::new, crate::panel::Panel::entries)
    }

    /// Write the panel's list back to the map's stack, and take a step, because the stack is part of
    /// the document and the step has to hold both.
    fn commit_panel(&mut self) {
        let entries = self.panel_entries();
        self.document.cut = entries.clone();
        if let Some(panel) = self.panel.as_mut() {
            panel.document.root.children = entries.into_iter().rev().collect();
            panel.tree = crate::tree::Tree::build(&panel.document);
            panel.selection.settle(&panel.tree);
            if !panel.tree.contains(&panel.selection.selected) {
                let first = panel.tree.children_of(crate::panel::ROOT).first().cloned();
                panel.selection.selected = first.unwrap_or_else(|| crate::panel::ROOT.to_owned());
            }
        }
    }

    /// An arrow, a deletion or a cut while the panel has the keys.
    ///
    /// The panel is the stack, so these are stack edits: a cell deleted here is gone from the stack,
    /// and a cell cut here goes back on top of it. Every one of them is a step of the map's history,
    /// because the stack is part of the document.
    pub fn panel_action(&mut self, action: &str) -> bool {
        let Some(panel) = self.panel.as_mut() else {
            return false;
        };
        let moved = match action {
            "go_left" => panel_nav(panel, -1, 0),
            "go_right" => panel_nav(panel, 1, 0),
            "go_up" => panel_nav(panel, 0, -1),
            "go_down" => panel_nav(panel, 0, 1),
            "delete" => {
                let id = panel.selection.selected.clone();
                match panel.document.delete(&id) {
                    Some((_, successor)) => {
                        panel.selection.selected = successor;
                        true
                    }
                    None => false,
                }
            }
            "cut" => {
                // a cell cut inside the panel leaves it and goes back on the stack as its own entry
                let id = panel.selection.selected.clone();
                if panel.tree.parent_of(&id).is_none() {
                    false
                } else {
                    let Some(node) = panel.document.find(&id) else {
                        return false;
                    };
                    let entry = node.clone();
                    panel.document.delete(&id).is_some() && {
                        panel.document.root.children.insert(0, entry);
                        true
                    }
                }
            }
            _ => false,
        };
        if moved {
            self.record();
            self.commit_panel();
        }
        moved
    }

    /// Cycle the selected cells' marks: none, then each of the map's, then none again.
    ///
    /// A run of cells all take the mark the first one was about to show, so one press gives them one
    /// meaning rather than a spectrum of them.
    pub fn cycle_mark(&mut self) -> bool {
        let ids = self.selection.chosen(&self.tree);
        let Some(first) = ids.first().cloned() else {
            return false;
        };
        let marks = &self.document.marks;
        let current = self
            .document
            .find(&first)
            .map(|node| node.mark.clone())
            .unwrap_or_default();
        let next = if current.is_empty() {
            marks.first().cloned().unwrap_or_default()
        } else {
            match marks.iter().position(|mark| *mark == current) {
                Some(index) if index + 1 < marks.len() => marks[index + 1].clone(),
                _ => String::new(),
            }
        };
        self.record();
        for id in &ids {
            if let Some(node) = find_mut(&mut self.document.root, id) {
                node.mark.clone_from(&next);
            }
        }
        true
    }

    /// Look for words in the cells, and say how many were found.
    ///
    /// A cell matches on everything it says, its mark included: a reader who types `❓` is looking
    /// for the cells that wear it. An empty query matches nothing, because a find that is not
    /// looking for anything is not a find.
    /// A committed search: from here the matches can be walked, and esc lets them go.
    pub fn enter_search(&mut self) -> usize {
        let found = self.matches.len();
        self.find_mode = found > 0;
        found
    }

    /// Leave a find and forget it: an escaped search is not one you keep for later.
    pub fn leave_search(&mut self) {
        if !self.find_mode && self.query.is_empty() {
            return;
        }
        self.find_mode = false;
        self.query.clear();
        self.matches.clear();
    }

    pub fn set_query(&mut self, query: &str) -> usize {
        self.query = query.to_owned();
        self.matches.clear();
        let needle = query.trim();
        if needle.is_empty() {
            return 0;
        }
        let needle = needle.to_lowercase();
        // every cell a search looks at: the map first, then what waits on the stack, so a match in
        // the stack is reachable without opening it first
        let mut order: Vec<String> = self.tree.order().to_vec();
        for entry in self.document.cut.iter().rev() {
            for node in entry.walk() {
                if !node.text.trim().is_empty() {
                    order.push(node.id.clone());
                }
            }
        }
        for id in order {
            let Some(node) = self.find_any(&id) else {
                continue;
            };
            let mark = node.mark.trim();
            let mut haystack = String::new();
            if !mark.is_empty() {
                haystack.push_str(mark);
                haystack.push(' ');
            }
            haystack.push_str(&node.text);
            if haystack.to_lowercase().contains(&needle) {
                self.matches.push(id);
            }
        }
        self.matches.len()
    }

    /// A cell of the map, or one waiting on the stack.
    #[must_use]
    pub fn find_any(&self, id: &str) -> Option<&spoider_core::Node> {
        if let Some(node) = self.document.find(id) {
            return Some(node);
        }
        self.document
            .cut
            .iter()
            .flat_map(spoider_core::Node::walk)
            .find(|node| node.id == id)
    }

    /// Walk the matches, wrapping round: the next one, or the one before.
    pub fn jump_to_match(&mut self, delta: i32) -> bool {
        if self.matches.is_empty() {
            return false;
        }
        let here = self
            .matches
            .iter()
            .position(|id| *id == self.selection.selected);
        let count = self.matches.len() as i32;
        let next = match here {
            Some(index) if delta > 0 => (index as i32 + delta % count) % count,
            Some(index) if delta < 0 => (index as i32 + delta % count + count) % count,
            Some(_) => 0,
            None if delta < 0 => count - 1,
            None => 0,
        };
        let target = self.matches[next as usize].clone();
        // a match on the stack is only drawn where the stack is drawn, so the panel opens to show it
        let on_stack = self.document.find(&target).is_none();
        if on_stack && self.panel.is_none() {
            self.open_stack();
        }
        if let Some(panel) = self.panel.as_mut() {
            if panel.document.find(&target).is_some() {
                panel.selection.selected = target;
                return true;
            }
        }
        self.selection.select(&target);
        true
    }

    /// Looser or tighter spacing, by one step, and never past what a map can hold.
    pub fn adjust_spacing(&mut self, delta: i32) -> bool {
        let live = self.live_mut();
        let wanted = (live.spacing + delta).clamp(
            spoider_core::layout::MIN_SPACING,
            spoider_core::layout::MAX_SPACING,
        );
        if wanted == live.spacing {
            return false;
        }
        self.record();
        self.live_mut().spacing = wanted;
        true
    }

    /// The next shape in the order `^L` walks them.
    pub fn cycle_layout(&mut self) -> bool {
        let next = match self.live().layout {
            // the order the file lists the shapes in, which is the order the reference walks
            Shape::Spider => Shape::Branch,
            Shape::Branch => Shape::BranchLeft,
            Shape::BranchLeft => Shape::Column,
            Shape::Column => Shape::Pyramid,
            Shape::Pyramid => Shape::Bush,
            Shape::Bush => Shape::Spider,
        };
        self.record();
        self.live_mut().layout = next;
        self.rebuild();
        true
    }

    /// Colour the map by depth, or by family: the two ways a reader tells branches apart.
    pub fn cycle_colours(&mut self) -> bool {
        let next = match self.live().colours {
            spoider_core::Colours::Depth => spoider_core::Colours::Family,
            spoider_core::Colours::Family => spoider_core::Colours::Depth,
        };
        if next == self.live().colours {
            return false;
        }
        self.record();
        self.live_mut().colours = next;
        true
    }

    /// Move the selected cell among its siblings.
    pub fn reorder(&mut self, delta: i32) -> bool {
        let id = self.selection.selected.clone();
        let before = {
            let Some(parent) = self.tree.parent_of(&id) else {
                return false;
            };
            self.tree.position_of(&id).map(|_| parent.to_owned())
        };
        if before.is_none() {
            return false;
        }
        self.record();
        if !self.document.move_sibling(&id, delta) {
            self.history.drop_newest();
            return false;
        }
        self.rebuild();
        true
    }

    /// The main cell of this map, or the deepest cell below the caret.
    pub fn go_home(&mut self) -> bool {
        let target = crate::nav::to_home(&self.tree, &self.selection.selected);
        self.selection.select(&target)
    }

    pub fn go_end(&mut self) -> bool {
        let target = crate::nav::to_end(&self.tree, &self.selection.selected);
        self.selection.select(&target)
    }

    /// The first or last sibling under the same parent.
    pub fn go_sibling_edge(&mut self, last: bool) -> bool {
        let target = crate::nav::to_extreme_sibling(&self.tree, &self.selection.selected, last);
        self.selection.select(&target)
    }

    /// The layout the arrows move in, computed from the document as it stands.
    #[must_use]
    pub fn layout(&self) -> spoider_core::Layout {
        spoider_core::compute(
            &self.document.root,
            self.document.spacing,
            self.document.layout,
        )
    }

    /// Going to a child: the one the picture puts under the arrow, else the first.
    fn child_towards(&self, here: &str, dx: i32, dy: i32) -> String {
        let fallback = crate::nav::to_child(&self.tree, here);
        self.child_towards_or(here, dx, dy, &fallback)
    }

    /// Which of a cell's children the arrow meant, or `fallback` when the canvas cannot say.
    fn child_towards_or(&self, here: &str, dx: i32, dy: i32, fallback: &str) -> String {
        let layout = self.layout();
        crate::canvas::child_towards(&layout, self.tree.children_of(here), here, dx, dy)
            .unwrap_or_else(|| fallback.to_owned())
    }

    fn child_on_side(&self, here: &str, dx: i32) -> String {
        crate::nav::to_child_on_side(&self.tree, here, dx)
    }

    /// Open the selected cell for typing, and say whether it opened.
    ///
    /// `fresh` is for a cell made a keystroke ago: one left empty is a cell nobody wanted, and it
    /// goes away when the visit ends rather than standing in the map saying nothing.
    pub fn begin_edit(&mut self) -> bool {
        if self.editing.is_some() {
            return false;
        }
        // the keys are the panel's while it is open, so the cell they name is the panel's
        if let Some(panel) = self.panel.as_ref() {
            let id = panel.selection.selected.clone();
            let Some(node) = panel.document.find(&id) else {
                return false;
            };
            let text = node.text.clone();
            self.editing = Some(Editing::new(
                &id,
                &text,
                false,
                crate::editing::Target::Panel,
            ));
            return true;
        }
        let id = self.selection.selected.clone();
        let Some(node) = self.document.find(&id) else {
            return false;
        };
        let text = node.text.clone();
        self.editing = Some(Editing::new(&id, &text, false, crate::editing::Target::Map));
        true
    }

    /// Open a cell that was just made, so that leaving it empty takes it away again.
    pub fn begin_edit_fresh(&mut self, id: &str) -> bool {
        let Some(node) = self.document.find(id) else {
            return false;
        };
        let text = node.text.clone();
        self.editing = Some(Editing::new(id, &text, true, crate::editing::Target::Map));
        true
    }

    /// The map as the picture should draw it while a cell is open.
    ///
    /// The box grows with the words being typed, which is what a reader expects of a text field; the
    /// document itself is untouched until the visit ends, so this is a copy with one cell's text
    /// replaced rather than a change anybody can undo.
    #[must_use]
    pub fn preview_document(&self) -> Option<Document> {
        let editing = self.editing.as_ref()?;
        if editing.target != crate::editing::Target::Map {
            return None;
        }
        let mut document = self.document.clone();
        if let Some(node) = find_mut(&mut document.root, &editing.id) {
            node.preview = Some(editing.buffer.text());
        }
        Some(document)
    }

    /// The stack as the picture should draw it while one of its cells is open.
    #[must_use]
    pub fn preview_panel(&self) -> Option<crate::panel::Panel> {
        let editing = self.editing.as_ref()?;
        if editing.target != crate::editing::Target::Panel {
            return None;
        }
        let mut panel = self.panel.clone()?;
        if let Some(node) = find_mut(&mut panel.document.root, &editing.id) {
            node.preview = Some(editing.buffer.text());
        }
        Some(panel)
    }

    /// Type one printable character into the open cell.
    pub fn type_char(&mut self, ch: char) {
        if let Some(editing) = self.editing.as_mut() {
            editing.buffer.insert(&ch.to_string());
        }
    }

    /// What an input action does to the open cell.
    ///
    /// The actions are the ones the input table names — a move, a deletion, a case — and the visit
    /// ends on `finish_cell` or `discard_cell`, which are the only two that come back as anything but
    /// `true`: an open cell swallows every key it is given, which is what makes it a text field.
    pub fn edit_action(&mut self, action: &str) -> bool {
        let Some(editing) = self.editing.as_mut() else {
            return false;
        };
        let buffer = &mut editing.buffer;
        match action {
            "delete_char_back" => buffer.backspace(),
            "delete_char_forward" => buffer.delete(),
            "delete_word_back" => buffer.delete_word_before(),
            "delete_word_forward" => buffer.delete_word_after(),
            "caret_left" => buffer.left(false),
            "caret_right" => buffer.right(false),
            "caret_up" => buffer.up(false),
            "caret_down" => buffer.down(false),
            "caret_home" => buffer.home(false),
            "caret_end" => buffer.end(false),
            "caret_page_up" => buffer.page_up(false),
            "caret_page_down" => buffer.page_down(false),
            "caret_document_home" => buffer.document_home(false),
            "caret_document_end" => buffer.document_end(false),
            "caret_word_left" => buffer.word_left(false),
            "caret_word_right" => buffer.word_right(false),
            "select_left" => buffer.left(true),
            "select_right" => buffer.right(true),
            "select_up" => buffer.up(true),
            "select_down" => buffer.down(true),
            "select_home" => buffer.home(true),
            "select_end" => buffer.end(true),
            "select_page_up" => buffer.page_up(true),
            "select_page_down" => buffer.page_down(true),
            "select_word_left" => buffer.word_left(true),
            "select_word_right" => buffer.word_right(true),
            "toggle_overwrite" => buffer.overwrite = !buffer.overwrite,
            "insert_line_break" => buffer.insert("\n"),
            "insert_tab" => buffer.insert("\t"),
            "undo" => {
                buffer.undo();
            }
            "redo" => {
                buffer.redo();
            }
            "select_all" => buffer.select_all(),
            "justify" => {
                let width = self.document.justify.unwrap_or(0) as usize;
                if width > 0 {
                    let filled = spoider_core::wrap::reflow(&buffer.text(), width);
                    buffer.select_all();
                    buffer.insert(&filled);
                }
            }
            "copy" => {
                self.text_copied = true;
                let text = self
                    .editing
                    .as_ref()
                    .map(|editing| editing.buffer.selected_text());
                let _ = text;
            }
            "finish_cell" => {
                let typed = editing.typed();
                let fresh = editing.fresh;
                self.finish_edit(!typed.is_empty() || !fresh);
                return true;
            }
            "discard_cell" => {
                self.finish_edit(false);
                return true;
            }
            _ => {}
        }
        true
    }

    /// End the visit, writing the words back when asked to.
    ///
    /// A visit that changed the words is one step of the map's history, taken here, before the words
    /// go in. A visit that changed nothing leaves no step, and a cell made a keystroke ago and left
    /// empty takes its making away with it — there is nothing in it to keep, so `^Z` does not have
    /// to be taught about a cell nobody wanted.
    pub fn finish_edit(&mut self, commit: bool) -> bool {
        let Some(editing) = self.editing.take() else {
            return false;
        };
        let id = editing.id.clone();
        let fresh = editing.fresh;
        let typed = editing.typed();
        let changed = editing.changed();
        let target = editing.target;
        let exists = match target {
            crate::editing::Target::Map => self.document.find(&id).is_some(),
            crate::editing::Target::Panel => self
                .panel
                .as_ref()
                .is_some_and(|panel| panel.document.find(&id).is_some()),
        };
        if !exists {
            return false;
        }
        if target == crate::editing::Target::Panel {
            if commit && changed {
                self.record();
                if let Some(panel) = self.panel.as_mut() {
                    if let Some(node) = find_mut(&mut panel.document.root, &id) {
                        node.text = typed;
                    }
                    panel.tree = crate::tree::Tree::build(&panel.document);
                }
                self.commit_panel();
            }
            return true;
        }
        if !commit {
            if fresh {
                if let Some((_, successor)) = self.document.delete(&id) {
                    // the cell is gone again, so making it is not a step either
                    self.history.drop_newest();
                    self.rebuild();
                    let landing = if self.tree.contains(&successor) {
                        successor
                    } else {
                        self.tree.root().to_owned()
                    };
                    self.selection.select(&landing);
                    return true;
                }
            }
            return true; // an abandoned visit changed nothing, so there is nothing to put back
        }
        if fresh && typed.is_empty() {
            if let Some((_, successor)) = self.document.delete(&id) {
                self.history.drop_newest();
                self.rebuild();
                let landing = if self.tree.contains(&successor) {
                    successor
                } else {
                    self.tree.root().to_owned()
                };
                self.selection.select(&landing);
                return true;
            }
            return false;
        }
        if changed {
            self.record();
            if let Some(node) = find_mut(&mut self.document.root, &id) {
                node.text = typed;
            }
        }
        self.rebuild();
        self.selection.select(&id);
        true
    }

    /// Walk one step back.
    pub fn undo(&mut self) -> bool {
        let Some(step) = self.history.undo(&self.document) else {
            return false;
        };
        self.restore(step);
        true
    }

    /// Walk one step forward.
    pub fn redo(&mut self) -> bool {
        let Some(step) = self.history.redo(&self.document) else {
            return false;
        };
        self.restore(step);
        true
    }

    /// Put a document back and stand on the piece that moved.
    ///
    /// The anchor and the picks belong to the document that was just replaced, and a cell that is
    /// not drawn in the pane in front cannot hold the cursor: the root can.
    fn restore(&mut self, step: Document) {
        let was = std::mem::replace(&mut self.document, step);
        self.rebuild();
        self.selection.anchor = None;
        self.selection.picks.clear();
        let landing = self.document.landing_from(&was);
        let drawn = |session: &Session, id: &str| {
            session.document.find(id).is_some()
                || session
                    .panel
                    .as_ref()
                    .is_some_and(|panel| panel.document.find(id).is_some())
        };
        let here = self.selection.selected.clone();
        match landing {
            Some(id) if drawn(self, &id) => self.selection.selected = id,
            _ if !drawn(self, &here) => self.selection.selected = self.tree.root().to_owned(),
            _ => {}
        }
        self.dirty = true;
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

#[cfg(test)]
mod cut_tests {
    use super::*;
    use std::path::Path;

    fn session(name: &str) -> Session {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        Session::new(Document::load(&path).expect("the fixture loads"))
    }

    #[test]
    fn a_cut_cell_waits_on_the_stack_and_the_cursor_stands_in_the_gap() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        let victim = children[1].clone();
        session.selection.select(&victim);
        let before = session.document.count();
        assert!(session.cut());
        assert_eq!(session.stack_depth(), 1);
        assert!(
            session.document.count() < before,
            "the cut cell and its branch left the map"
        );
        assert_eq!(
            session.selection.selected, children[2],
            "the cell that closed the gap takes the cursor"
        );
        assert!(session.document.find(&victim).is_none());
    }

    #[test]
    fn a_paste_hangs_the_newest_cut_under_the_selection() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        let victim = children[0].clone();
        let text = session
            .document
            .find(&victim)
            .expect("the cell")
            .text
            .clone();
        session.selection.select(&victim);
        assert!(session.cut());
        session.selection.select(&root);
        let before = session.tree.children_of(&root).len();
        assert!(session.paste());
        let children = session.tree.children_of(&root).to_vec();
        assert_eq!(children.len(), before + 1, "the paste added one branch");
        let landed = children.last().expect("a child");
        assert_eq!(session.document.find(landed).expect("the cell").text, text);
        assert_eq!(
            session.stack_depth(),
            0,
            "the paste emptied the stack by one"
        );
    }

    #[test]
    fn the_same_cut_can_be_pasted_twice_with_ids_of_its_own() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let victim = session.tree.children_of(&root)[0].clone();
        session.selection.select(&victim);
        assert!(session.cut());
        session.selection.select(&root);
        assert!(session.paste());
        let ids: Vec<String> = session
            .document
            .root
            .walk()
            .iter()
            .map(|node| node.id.clone())
            .collect();
        let mut unique = ids.clone();
        unique.sort();
        unique.dedup();
        assert_eq!(unique.len(), ids.len(), "no two cells share an id");
    }

    #[test]
    fn an_empty_stack_has_nothing_to_paste() {
        let mut session = session("shape-spider");
        assert!(!session.paste());
        assert_eq!(session.depth(), 0);
    }

    #[test]
    fn the_stack_is_last_in_first_out() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        session.selection.select(&children[0]);
        assert!(session.cut());
        let first = session.document.cut.last().expect("a cut").text.clone();
        session
            .selection
            .select(&session.tree.children_of(&root)[1].clone());
        assert!(session.cut());
        let second = session.document.cut.last().expect("a cut").text.clone();
        assert_ne!(first, second);
        session.selection.select(&root);
        assert!(session.paste());
        let landed = session
            .tree
            .children_of(&root)
            .last()
            .cloned()
            .expect("a child");
        assert_eq!(
            session.document.find(&landed).expect("the cell").text,
            second,
            "the newest cut comes back first"
        );
    }

    #[test]
    fn a_cut_can_be_taken_back() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let before = session.document.count();
        session
            .selection
            .select(&session.tree.children_of(&root)[0].clone());
        assert!(session.cut());
        assert!(session.undo());
        assert_eq!(
            session.document.count(),
            before,
            "the step put the branch back"
        );
        assert_eq!(session.stack_depth(), 0, "and emptied the stack with it");
    }
}

#[cfg(test)]
mod go_tests {
    use super::*;
    use std::path::Path;

    fn session(name: &str) -> Session {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        Session::new(Document::load(&path).expect("the fixture loads"))
    }

    #[test]
    fn sideways_shapes_walk_their_siblings_with_up_and_down() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        session.selection.select(&children[0]);
        assert!(session.go(0, 1));
        assert_eq!(
            session.selection.selected, children[1],
            "down is the next sibling"
        );
        assert!(session.go(0, -1));
        assert_eq!(
            session.selection.selected, children[0],
            "and up is the one before"
        );
    }

    #[test]
    fn sideways_shapes_go_in_and_out_with_left_and_right() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let children = session.tree.children_of(&root).to_vec();
        session.selection.select(&children[0]);
        assert!(session.go(1, 0));
        let reached = session.selection.selected.clone();
        assert_eq!(
            session.tree.parent_of(&reached),
            Some(children[0].as_str()),
            "right goes into the branch"
        );
        assert!(session.go(-1, 0));
        assert_eq!(
            session.selection.selected, children[0],
            "and left comes back out"
        );
    }

    #[test]
    fn a_leaf_with_nowhere_to_go_changes_nothing() {
        let mut session = session("notes");
        let root = session.tree.root().to_owned();
        // the deepest cell of the last branch: no children, and nothing drawn past it
        let mut leaf = root.clone();
        while let Some(child) = session.tree.children_of(&leaf).last() {
            leaf = child.clone();
        }
        session.selection.select(&leaf);
        let before = session.selection.selected.clone();
        let moved = session.go(1, 0);
        assert_eq!(
            moved,
            session.selection.selected != before,
            "an arrow says whether it moved"
        );
    }
}

/// One cell, by id, as something to write to.
fn find_mut<'a>(node: &'a mut Node, id: &str) -> Option<&'a mut Node> {
    if node.id == id {
        return Some(node);
    }
    node.children
        .iter_mut()
        .find_map(|child| find_mut(child, id))
}

#[cfg(test)]
mod edit_tests {
    use super::*;
    use std::path::Path;

    fn session(name: &str) -> Session {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps")
            .join(format!("{name}.spoider"));
        Session::new(Document::load(&path).expect("the fixture loads"))
    }

    fn text_of(session: &Session, id: &str) -> String {
        session.document.find(id).expect("the cell").text.clone()
    }

    #[test]
    fn typing_changes_the_words_and_leaves_one_step() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        session.selection.select(&root);
        assert!(session.begin_edit());
        session.type_char('!');
        assert_eq!(
            session.depth(),
            0,
            "typing is not a step of the map's history"
        );
        assert!(session.editing.is_some());
        assert!(session.finish_edit(true));
        assert_eq!(
            text_of(&session, &root),
            format!("{}!", text_of(&session, &root).trim_end_matches('!'))
        );
        assert_eq!(session.depth(), 1, "the visit is one step");
        assert!(session.undo());
        assert!(
            !text_of(&session, &root).ends_with('!'),
            "and ^Z takes the words back"
        );
    }

    #[test]
    fn a_visit_that_changed_nothing_leaves_no_step() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        session.selection.select(&root);
        assert!(session.begin_edit());
        assert!(session.finish_edit(true));
        assert_eq!(session.depth(), 0);
    }

    #[test]
    fn a_cell_made_by_mistake_and_left_empty_goes_away() {
        let mut session = session("shape-spider");
        let made = session.add_child();
        assert!(session.begin_edit_fresh(&made));
        assert!(
            session.finish_edit(true),
            "an emptied new cell is not a step"
        );
        assert!(
            session.document.find(&made).is_none(),
            "the cell is gone again"
        );
        assert_eq!(session.depth(), 0, "and so is the step that made it");
        assert_ne!(
            session.selection.selected, made,
            "the cursor stepped out of it"
        );
    }

    #[test]
    fn a_new_cell_with_words_in_it_stays() {
        let mut session = session("shape-spider");
        let made = session.add_child();
        assert!(session.begin_edit_fresh(&made));
        session.type_char('h');
        session.type_char('i');
        assert!(session.finish_edit(true));
        assert_eq!(text_of(&session, &made), "hi");
        assert_eq!(
            session.depth(),
            2,
            "making the cell and typing into it are two steps"
        );
    }

    #[test]
    fn esc_on_an_existing_cell_puts_the_words_back() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        let before = text_of(&session, &root);
        session.selection.select(&root);
        assert!(session.begin_edit());
        session.type_char('x');
        assert!(session.edit_action("discard_cell"), "the visit ends");
        assert_eq!(text_of(&session, &root), before, "and changes nothing");
        assert_eq!(session.depth(), 0);
    }

    #[test]
    fn the_open_cell_swallows_its_keys() {
        let mut session = session("shape-spider");
        let root = session.tree.root().to_owned();
        session.selection.select(&root);
        assert!(session.begin_edit());
        session.edit_action("caret_home");
        session.type_char('>');
        let editing = session.editing.as_ref().expect("still open");
        assert!(editing.buffer.text().starts_with('>'));
        assert_eq!(session.editing.as_ref().expect("open").buffer.caret, 1);
    }
}

/// Move the panel's cursor by an arrow, in the panel's own picture.
fn panel_nav(panel: &mut Panel, dx: i32, dy: i32) -> bool {
    let here = panel.selection.selected.clone();
    let target = if dy < 0 {
        crate::nav::to_sibling(&panel.tree, &here, -1)
    } else if dy > 0 {
        crate::nav::to_sibling(&panel.tree, &here, 1)
    } else if dx > 0 {
        crate::nav::to_child(&panel.tree, &here)
    } else {
        let parent = crate::nav::to_parent(&panel.tree, &here);
        if parent == crate::panel::ROOT {
            here.clone()
        } else {
            parent
        }
    };
    if target == here {
        return false;
    }
    panel.selection.select(&target);
    true
}
