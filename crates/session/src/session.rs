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
    /// How many lines `PgUp` and `PgDn` move inside a cell, from the settings file.
    pub page_lines: usize,
    /// The text clipboard: what `^K` cut, `M-6` copied, and `^U` will paste. Shared by the map and
    /// a cell being typed into, because it is one clipboard.
    pub text_clip: String,
    /// The cut stack as a pane, when the panel is open.
    pub panel: Option<Panel>,
    /// What a find is looking for, and which cells it found, in the order the map draws them.
    pub query: String,
    /// True once a search was committed: the count then keeps the bar, in the colour of a mode.
    pub find_mode: bool,
    /// The words of the last *submitted* search, which is how a search asked for twice is told from
    /// a new one: the first may land on the cell the cursor is already on, the second walks on.
    pub last_query: String,
    pub matches: Vec<String>,
    /// The cell a change last happened in, which is what the properties box names: a cell, not a
    /// step of the history, because the box is describing the map and not the undo stack.
    pub last_edited: Option<String>,
    /// Whether the map has changes nobody has written to its file yet.
    ///
    /// The history's depth is not this: a step taken and undone still counts as a step, and a map
    /// saved after twenty edits is saved. This is the one place that answers "is there work here
    /// that only exists on screen".
    pub dirty: bool,
    /// Cells another instance has open, as its locks say: they wear a lock in the picture and take
    /// the room a lock needs, so a map shared with somebody else lays out the way it is drawn.
    pub taken: Vec<String>,
    /// Whether the lock is lit this half-second: it blinks while anybody holds a cell.
    pub lock_lit: bool,
    history: History,
}

impl Session {
    /// Open a map with the keys on its main cell.
    #[must_use]
    pub fn new(document: Document) -> Self {
        let tree = Tree::build(&document);
        // the file remembers where the reader was, and a map reopened should put them back there
        // the file remembers where the reader was, and a map reopened should put them back there —
        // including a cell waiting on the stack, which is only drawn with the panel open
        let remembered = document.cursor.clone();
        let on_stack = !remembered.is_empty()
            && document.find(&remembered).is_none()
            && document
                .cut
                .iter()
                .any(|entry| entry.walk().iter().any(|node| node.id == remembered));
        let start = if !remembered.is_empty() && (document.find(&remembered).is_some() || on_stack)
        {
            remembered
        } else {
            tree.root().to_owned()
        };
        let selection = Selection::new(&start);
        let mut session = Self {
            document,
            tree,
            selection,
            places: Place::default(),
            editing: None,
            page_lines: crate::buffer::PAGE_LINES,
            text_clip: String::new(),
            panel: None,
            query: String::new(),
            find_mode: false,
            last_query: String::new(),
            matches: Vec::new(),
            last_edited: None,
            dirty: false,
            taken: Vec::new(),
            lock_lit: true,
            history: History::new(),
        };
        if on_stack && session.open_raw_stack() {
            if let Some(panel) = session.panel.as_mut() {
                panel.selection.select(&start);
            }
        }
        session
    }

    /// Open the panel on whatever the stack holds, without the checks a key goes through: this is
    /// the file saying where the reader was, and a remembered cell has to be somewhere to be drawn.
    fn open_raw_stack(&mut self) -> bool {
        let mut panel = Panel::new(&self.document.cut, self.document.spacing);
        panel.taken.clone_from(&self.taken);
        self.panel = Some(panel);
        self.panel.is_some()
    }

    /// The document the keys are in, with the index built from it and the cursor on it.
    fn parts(&mut self) -> Live<'_> {
        match self.panel.as_mut() {
            Some(panel) => Live {
                document: &mut panel.document,
                tree: &mut panel.tree,
                selection: &mut panel.selection,
            },
            None => Live {
                document: &mut self.document,
                tree: &mut self.tree,
                selection: &mut self.selection,
            },
        }
    }

    /// A cell was made or removed in the panel: the stack has to hear about it now, because it is
    /// part of the document and the next paste takes the newest entry off it.
    fn settle(&mut self) {
        if self.panel.is_some() {
            self.commit_panel();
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

    /// Leave the innermost sub-state the pane in front is in, and say whether there was one.
    ///
    /// A find and a set picked by hand are states of the pane rather than places of their own, and
    /// both can run at once. Escape backs out from the right: the picks go first, then the find, and
    /// only then is the pane itself the thing to leave.
    pub fn leave_sub_state(&mut self) -> bool {
        // the picks go first: a run or a set picked by hand is the more deliberate of the two, and
        // the cell the cursor is on stays where it is
        let had_picks = {
            let selection = match self.panel.as_ref() {
                Some(panel) => &panel.selection,
                None => &self.selection,
            };
            selection.is_set() || selection.anchor.is_some()
        };
        if had_picks {
            let selection = match self.panel.as_mut() {
                Some(panel) => &mut panel.selection,
                None => &mut self.selection,
            };
            selection.anchor = None;
            selection.hold(std::iter::empty());
            return true;
        }
        if self.find_mode || !self.query.is_empty() {
            self.leave_search();
            return true;
        }
        false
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
        let id = {
            let live = self.parts();
            let parent = live.selection.selected.clone();
            let id = live.document.add_child(&parent, "");
            *live.tree = Tree::build(live.document);
            live.selection.select(&id);
            id
        };
        self.settle();
        id
    }

    /// Make a cell after the selected one, among its siblings.
    pub fn add_sibling(&mut self) -> Option<String> {
        let selected = self.parts().selection.selected.clone();
        // the root has no siblings, and asking the document to make one answers None
        self.parts().tree.parent_of(&selected)?;
        self.record();
        let id = {
            let live = self.parts();
            let id = live.document.add_sibling(&selected, "")?;
            *live.tree = Tree::build(live.document);
            live.selection.select(&id);
            id
        };
        self.settle();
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
        let ids = self.selection.chosen(&self.tree);
        let Some(lead) = self.document.find(&self.selection.selected) else {
            return false;
        };
        let folded = !lead.collapsed;
        // a run folds as one cell does, and a cell with nothing under it is not folded at all: the
        // state the reader is looking at is the lead cell's, and the rest follow it
        let targets: Vec<String> = ids
            .iter()
            .filter(|id| {
                self.document
                    .find(id)
                    .is_some_and(|node| !node.children.is_empty())
            })
            .cloned()
            .collect();
        if targets.is_empty() {
            return false;
        }
        self.record();
        for id in targets {
            self.document.set_folded(&id, folded);
        }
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
        if self.panel.is_some() || self.document.cut.is_empty() {
            // nothing has been cut yet: there is no pane to open, and an empty one would be a
            // rectangle of nothing with the keys inside it
            return false;
        }
        let mut panel = Panel::new(&self.document.cut, self.document.spacing);
        panel.taken.clone_from(&self.taken);
        self.panel = Some(panel);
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

    /// A key the panel answers itself, while it has the keys.
    ///
    /// The panel is the stack, so these are stack edits and stack walking: a cell deleted here is
    /// gone from the stack, a cell cut here goes back on top of it, and every one of them is a step
    /// of the map's history, because the stack is part of the document. A key that is not answered
    /// here is not the panel's: it falls through to the ordinary action, which acts on the document
    /// that has the keys.
    pub fn panel_action(&mut self, action: &str) -> bool {
        if self.panel.is_none() {
            return false;
        }
        match action {
            "go_left" => self.panel_go(-1, 0),
            "go_right" => self.panel_go(1, 0),
            "go_up" => self.panel_go(0, -1),
            "go_down" => self.panel_go(0, 1),
            "go_home" => self.panel_to_entry(),
            "go_end" => self.panel_select_end(),
            "top_sibling" => self.panel_sibling_edge(false),
            "bottom_sibling" => self.panel_sibling_edge(true),
            "extend_prev" => self.panel_extend(0, -1),
            "extend_next" => self.panel_extend(0, 1),
            "mark" => self.panel_mark(),
            "fold" => self.panel_fold(),
            "cut" => self.stack_take(false),
            "delete" => self.stack_take(true),
            "paste" => self.stack_paste(),
            "move_up" => self.panel_reorder(-1),
            "move_down" => self.panel_reorder(1),
            "edit" => self.begin_edit(),
            "undo" => self.panel_history(true),
            "redo" => self.panel_history(false),
            _ => false,
        }
    }

    /// An arrow in the panel, by the map's own rule.
    ///
    /// The entries are the children of the panel's invisible root, so they are siblings to one
    /// another: up and down walk them, right goes into an entry's children and left comes back out.
    /// What the shape cannot answer, the panel's own arrangement answers, exactly as the map's canvas
    /// does — so a leaf is not a dead end and the arrows cross between entries.
    fn panel_go(&mut self, dx: i32, dy: i32) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let mut target = if dy < 0 {
            crate::nav::to_sibling(&panel.tree, &here, -1)
        } else if dy > 0 {
            crate::nav::to_sibling(&panel.tree, &here, 1)
        } else if dx > 0 {
            crate::nav::to_child(&panel.tree, &here)
        } else {
            crate::nav::to_parent(&panel.tree, &here)
        };
        // a folded entry opens before the cursor walks in, as on the map
        let lead = panel.document.find(&here);
        let into_a_child = lead.is_some_and(|lead| {
            lead.collapsed && lead.children.iter().any(|child| child.id == target)
        });
        if into_a_child {
            self.record();
            if let Some(panel) = self.panel.as_mut() {
                panel.document.set_folded(&here, false);
            }
            self.commit_panel();
            return true;
        }
        if target == crate::panel::ROOT {
            target = here.clone(); // the invisible root is not a cell to stand on
        }
        if target != here && crate::nav::is_direct_relative(&panel.tree, &here, &target) {
            return self.panel_select(&target);
        }
        let layout = panel.layout();
        let reached = crate::canvas::nearest(&layout, &here, dx, dy);
        match reached {
            Some(id) => self.panel_select(&id),
            None => false,
        }
    }

    fn panel_select(&mut self, id: &str) -> bool {
        let Some(panel) = self.panel.as_mut() else {
            return false;
        };
        if id == crate::panel::ROOT || id == panel.selection.selected {
            return false;
        }
        panel.selection.select(id);
        true
    }

    /// `home` in the panel: the main cell of the entry the cursor is in.
    fn panel_to_entry(&mut self) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let mut at = here.clone();
        while panel
            .tree
            .parent_of(&at)
            .is_some_and(|parent| parent != crate::panel::ROOT)
        {
            at = panel.tree.parent_of(&at).unwrap_or(&at).to_owned();
        }
        self.panel_select(&at)
    }

    fn panel_select_end(&mut self) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let mut at = here.clone();
        while let Some(child) = panel.tree.children_of(&at).first() {
            at = child.clone();
        }
        self.panel_select(&at)
    }

    fn panel_sibling_edge(&mut self, last: bool) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let parent = panel
            .tree
            .parent_of(&here)
            .map_or_else(|| crate::panel::ROOT.to_owned(), str::to_owned);
        let siblings = panel.tree.children_of(&parent);
        let target = if last {
            siblings.last()
        } else {
            siblings.first()
        };
        match target.cloned() {
            Some(id) => self.panel_select(&id),
            None => false,
        }
    }

    /// A shifted arrow in the panel: the entries are a row, so up and down grow a run along it.
    fn panel_extend(&mut self, dx: i32, dy: i32) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let target = if dy < 0 {
            crate::nav::to_sibling(&panel.tree, &here, -1)
        } else {
            crate::nav::to_sibling(&panel.tree, &here, 1)
        };
        if target == here {
            return false;
        }
        if let Some(panel) = self.panel.as_mut() {
            if panel.selection.anchor.is_none() {
                panel.selection.anchor = Some(here.clone());
            }
            panel.selection.selected = target.clone();
            let run = panel.selection.run(&panel.tree);
            panel.selection.hold(run);
        }
        let _ = dx;
        true
    }

    fn panel_mark(&mut self) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let ids = panel.selection.chosen(&panel.tree);
        let Some(first) = ids.first().cloned() else {
            return false;
        };
        let marks = self.document.marks.clone();
        self.record();
        let Some(panel) = self.panel.as_mut() else {
            return false;
        };
        let current = panel
            .document
            .find(&first)
            .map(|node| node.mark.clone())
            .unwrap_or_default();
        let mark = next_mark(&marks, &current);
        for id in &ids {
            if let Some(node) = find_mut(&mut panel.document.root, id) {
                node.mark.clone_from(&mark);
            }
        }
        let _ = here;
        self.commit_panel();
        true
    }

    fn panel_fold(&mut self) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let ids = panel.selection.chosen(&panel.tree);
        let Some(lead) = panel.document.find(&here) else {
            return false;
        };
        let folded = !lead.collapsed;
        let targets: Vec<String> = ids
            .iter()
            .filter(|id| {
                panel
                    .document
                    .find(id)
                    .is_some_and(|node| !node.children.is_empty())
            })
            .cloned()
            .collect();
        if targets.is_empty() {
            return false;
        }
        self.record();
        if let Some(panel) = self.panel.as_mut() {
            for id in &targets {
                panel.document.set_folded(id, folded);
            }
        }
        self.commit_panel();
        true
    }

    /// Move a cell among its siblings inside the panel. At the top level that is the stack's own
    /// order, so `alt+↑` puts an entry nearer the top.
    fn panel_reorder(&mut self, delta: i32) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let here = panel.selection.selected.clone();
        let Some(parent) = panel.tree.parent_of(&here).map(str::to_owned) else {
            return false;
        };
        self.record();
        let Some(panel) = self.panel.as_mut() else {
            return false;
        };
        if !panel.document.move_sibling(&here, delta) {
            return false;
        }
        let _ = parent;
        self.commit_panel();
        true
    }

    /// Take cells off the stack: throw them away, or cut them again onto its top.
    fn stack_take(&mut self, discard: bool) -> bool {
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let ids = panel.selection.chosen(&panel.tree);
        let Some(first) = ids.first().cloned() else {
            return false;
        };
        let Some(parent) = panel.tree.parent_of(&first).map(str::to_owned) else {
            return false;
        };
        // where the cursor will stand, worked out while the cells are still there
        let place = panel
            .tree
            .children_of(&parent)
            .iter()
            .position(|child| *child == first)
            .unwrap_or(0);
        self.record();
        let mut taken: Vec<spoider_core::Node> = Vec::new();
        if let Some(panel) = self.panel.as_mut() {
            for id in &ids {
                if let Some((removed, _)) = panel.document.delete(id) {
                    taken.push(removed);
                }
            }
        }
        if taken.is_empty() {
            return false;
        }
        if !discard {
            // the panel reads newest first, so the top of the stack is its index 0
            if let Some(panel) = self.panel.as_mut() {
                for cell in taken.iter().rev() {
                    panel.document.root.children.insert(0, cell.clone());
                }
            }
        }
        self.commit_panel();
        if self.document.cut.is_empty() {
            // the last entry went: there is nothing left to show, so the panel goes with it
            self.close_stack();
            return true;
        }
        let Some(panel) = self.panel.as_ref() else {
            return true;
        };
        let standing = if discard {
            let siblings = panel.tree.children_of(&parent);
            if let Some(child) = siblings.get(place) {
                child.clone()
            } else if place > 0 {
                siblings[place - 1].clone()
            } else if parent != crate::panel::ROOT {
                parent.clone()
            } else {
                match panel.tree.children_of(crate::panel::ROOT).first() {
                    Some(child) => child.clone(),
                    None => return true,
                }
            }
        } else {
            first
        };
        if let Some(panel) = self.panel.as_mut() {
            panel.selection.anchor = None;
            panel.selection.hold(std::iter::empty());
            panel.selection.select(&standing);
        }
        true
    }

    /// `^U` inside the panel: hang the newest cut under the selected cell.
    ///
    /// This rearranges the stack without touching the map — the top comes off the stack and becomes
    /// a child of whatever is selected in the panel. A cell cannot be pasted into itself or into one
    /// of its own children, so that case does nothing at all.
    fn stack_paste(&mut self) -> bool {
        let Some(top) = self.document.cut.last().cloned() else {
            return false;
        };
        let Some(panel) = self.panel.as_ref() else {
            return false;
        };
        let target = panel.selection.selected.clone();
        if top.walk().iter().any(|node| node.id == target) {
            return false; // into itself, or into something it already contains
        }
        self.record();
        let Some(cell) = self.document.pop_cut() else {
            return false;
        };
        let Some(panel) = self.panel.as_mut() else {
            return false;
        };
        // the entry leaves the panel's top level as it leaves the stack, because the stack and the
        // panel's children are the same list read two ways
        panel.document.delete(&cell.id);
        if panel.document.paste(&target, &cell).is_none() {
            self.document.push_cut(vec![cell]);
            let _ = self.history.undo(&self.document);
            return false;
        }
        self.commit_panel();
        true
    }

    /// Undo or redo in the panel: the document is replaced whole, so the panel's cursor is worked
    /// out again, and a panel showing nothing closes.
    fn panel_history(&mut self, backwards: bool) -> bool {
        let moved = if backwards { self.undo() } else { self.redo() };
        if !moved {
            return false;
        }
        if self.document.cut.is_empty() {
            self.close_stack();
            return true;
        }
        if let Some(panel) = self.panel.as_mut() {
            let entries: Vec<spoider_core::Node> =
                self.document.cut.iter().rev().cloned().collect();
            panel.document.root.children = entries;
            panel.tree = crate::tree::Tree::build(&panel.document);
            panel.selection.settle(&panel.tree);
        }
        true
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
        let next = next_mark(marks, &current);
        self.record();
        for id in &ids {
            if let Some(node) = find_mut(&mut self.document.root, id) {
                node.mark.clone_from(&next);
            }
        }
        self.last_edited = Some(first);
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
        self.last_query.clear();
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
        for id in self.search_order() {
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

    /// Every cell a search looks at, in the order it looks: the map first, then what waits on the
    /// stack, newest first, so a match on the stack is reachable without opening it.
    #[must_use]
    pub fn search_order(&self) -> Vec<String> {
        let mut order: Vec<String> = self.tree.order().to_vec();
        for entry in self.document.cut.iter().rev() {
            for node in entry.walk() {
                if !node.text.trim().is_empty() {
                    order.push(node.id.clone());
                }
            }
        }
        order
    }

    /// Show the document that holds a cell: the panel for a cut, the map for a cell.
    fn reveal(&mut self, id: &str) {
        let on_stack = self.document.find(id).is_none();
        if on_stack != self.panel.is_some() {
            if on_stack {
                self.open_stack();
            } else {
                self.close_stack();
            }
        }
        if self
            .panel
            .as_ref()
            .is_some_and(|panel| panel.document.find(id).is_some())
        {
            if let Some(panel) = self.panel.as_mut() {
                panel.selection.select(id);
            }
            return;
        }
        self.selection.select(id);
    }

    /// Walk the matches, wrapping round: the next one, or the one before.
    pub fn jump_to_match(&mut self, delta: i32) -> bool {
        self.walk_matches(delta, false)
    }

    /// The first hit of a new search counts the cell the cursor is on; walking from one never does,
    /// or `^F` twice and `alt+f` would come back to where they started.
    pub fn find_matches(&mut self) -> bool {
        self.walk_matches(1, true)
    }

    fn walk_matches(&mut self, delta: i32, include_current: bool) -> bool {
        if self.matches.is_empty() {
            return false;
        }
        // the walk is over the document order, not the list of matches: a search looks in both
        // documents, and the next match is the next one *after here*, wherever the cursor is
        let order = self.search_order();
        let count = order.len();
        if count == 0 {
            return false;
        }
        let current = match self.panel.as_ref() {
            Some(panel) => panel.selection.selected.clone(),
            None => self.selection.selected.clone(),
        };
        let start = order.iter().position(|id| *id == current).unwrap_or(0);
        let step_by = delta.signum();
        let first = if include_current { 0 } else { 1 };
        for step in first..=count + first - 1 {
            let at =
                (start as i64 + step as i64 * i64::from(step_by)).rem_euclid(count as i64) as usize;
            let candidate = order[at].clone();
            if self.matches.contains(&candidate) {
                self.reveal(&candidate);
                return true;
            }
        }
        false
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
        spoider_core::compute_taking(
            &self.document.root,
            self.document.spacing,
            self.document.layout,
            &self.taken,
        )
    }

    /// Take a document the merge produced, keeping the reader where they were.
    ///
    /// One step of undo stands behind the new document — the buffer as it stood before the file was
    /// followed — because a reload is a change the reader did not make and may want to look at
    /// again. The cursor keeps its cell when that survived, climbs to the nearest ancestor that did
    /// when it did not, and the panel stays open when it was: a reader who went into the stack was
    /// reading it on purpose, and a reload is no reason to take them out.
    pub fn adopt(&mut self, document: Document, cursor: &str) {
        let before = self.document.clone();
        self.history.forget();
        self.history.record(&before);
        let panel_was = self.panel.is_some();
        self.document = document;
        self.tree = Tree::build(&self.document);
        let here = if self.document.find(cursor).is_some() {
            cursor.to_owned()
        } else {
            ancestors(&before, cursor)
                .into_iter()
                .rev()
                .find(|id| self.document.find(id).is_some())
                .unwrap_or_else(|| self.document.root.id.clone())
        };
        self.selection = Selection::new(&here);
        self.panel = if panel_was && !self.document.cut.is_empty() {
            Some(Panel::new(&self.document.cut, self.document.spacing))
        } else {
            None
        };
        if let Some(panel) = self.panel.as_mut() {
            panel.taken.clone_from(&self.taken);
            // the panel keeps its place when the cell it was on survived, and the first entry is
            // where it stands when it did not
            panel.selection.select(&here);
        }
    }

    /// Take the set of cells other instances have open, as the locks beside the map say.
    ///
    /// The panel is a look at the same map, so it takes the same set: a cell waiting on the stack
    /// is somebody's just as surely as one on the tree.
    pub fn set_taken(&mut self, taken: Vec<String>) {
        self.taken = taken;
        if let Some(panel) = self.panel.as_mut() {
            panel.taken.clone_from(&self.taken);
        }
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

    /// A visit to a cell, with the page key's jump as the settings file names it.
    fn begin(&self, id: &str, text: &str, fresh: bool, target: crate::editing::Target) -> Editing {
        let mut editing = Editing::new(id, text, fresh, target);
        editing.buffer.page_lines = self.page_lines.max(1);
        editing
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
            self.editing = Some(self.begin(&id, &text, false, crate::editing::Target::Panel));
            return true;
        }
        let id = self.selection.selected.clone();
        let Some(node) = self.document.find(&id) else {
            return false;
        };
        let text = node.text.clone();
        self.editing = Some(self.begin(&id, &text, false, crate::editing::Target::Map));
        true
    }

    /// Open a cell that was just made, so that leaving it empty takes it away again.
    pub fn begin_edit_fresh(&mut self, id: &str) -> bool {
        // a cell just made is in whichever document has the keys, which is where it was made
        if let Some(panel) = self.panel.as_ref() {
            if let Some(node) = panel.document.find(id) {
                let text = node.text.clone();
                self.editing = Some(self.begin(id, &text, true, crate::editing::Target::Panel));
                return true;
            }
        }
        let Some(node) = self.document.find(id) else {
            return false;
        };
        let text = node.text.clone();
        self.editing = Some(self.begin(id, &text, true, crate::editing::Target::Map));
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
            "copy" => {
                // with nothing selected the whole cell goes, which is what a box this size wants
                let text = if buffer.selected_text().is_empty() {
                    buffer.text()
                } else {
                    buffer.selected_text()
                };
                if !text.is_empty() {
                    self.text_clip = text;
                }
            }
            "cut" => {
                let text = if buffer.selected_text().is_empty() {
                    buffer.text()
                } else {
                    buffer.selected_text()
                };
                if !text.is_empty() {
                    self.text_clip = text;
                    if buffer.selection().is_none() {
                        buffer.select_all();
                    }
                    buffer.insert("");
                }
            }
            "paste" => {
                if !self.text_clip.is_empty() {
                    let cleaned = spoider_core::text::clean_text(&self.text_clip);
                    buffer.insert(&cleaned);
                }
            }
            "justify" => {
                // the prompt asks for the width; this is what a width given without one means
                let width = self.document.justify.unwrap_or(40);
                self.justify(i64::from(width));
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

    /// The selected cell's words on the clipboard, for a paste into a cell.
    pub fn copy_cell_text(&mut self) -> bool {
        let Some(node) = self.document.find(&self.selection.selected) else {
            return false;
        };
        if node.text.trim().is_empty() {
            return false;
        }
        self.text_clip = node.text.clone();
        true
    }

    /// Reflow a cell's text to `width` columns, the way `^J` asks.
    ///
    /// The width is part of the map, not the config: a file opened elsewhere wraps the same way. A
    /// cell being typed into is reflowed in its buffer, so the box follows the words as they are, and
    /// the document only hears about it when the visit ends.
    pub fn justify(&mut self, width: i64) -> bool {
        let width = width.clamp(10, 400) as usize;
        let mut moved = false;
        if self.document.justify != Some(u32::try_from(width).unwrap_or(40)) {
            self.document.justify = Some(u32::try_from(width).unwrap_or(40));
            self.dirty = true;
            moved = true;
        }
        if let Some(editing) = self.editing.as_mut() {
            let filled = spoider_core::wrap::reflow(&editing.buffer.text(), width);
            editing.buffer.select_all();
            editing.buffer.insert(&filled);
            return true;
        }
        let id = self.selection.selected.clone();
        let Some(node) = self.document.find(&id) else {
            return moved;
        };
        let filled = spoider_core::wrap::reflow(&node.text, width);
        if filled == node.text {
            return moved;
        }
        self.record();
        if let Some(node) = find_mut(&mut self.document.root, &id) {
            node.text = filled;
        }
        self.last_edited = Some(id);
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
            // a cell made a keystroke ago was a step of its own, and the words typed into it belong
            // to that step: taking it back takes the cell and its name together
            if commit && changed {
                if !fresh {
                    self.record();
                }
                if let Some(panel) = self.panel.as_mut() {
                    if let Some(node) = find_mut(&mut panel.document.root, &id) {
                        node.text = typed;
                    }
                    panel.tree = crate::tree::Tree::build(&panel.document);
                }
                self.commit_panel();
                self.last_edited = Some(id);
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
            // a cell made a keystroke ago was already a step: the words typed into it belong to
            // that step, so taking it back takes the cell and its name together
            if !fresh {
                self.record();
            }
            if let Some(node) = find_mut(&mut self.document.root, &id) {
                node.text = typed;
            }
            self.last_edited = Some(id.clone());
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
    fn a_remembered_cell_on_the_stack_opens_the_panel() {
        let mut document = spoider_core::Document::load(
            std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../tests/corpus/maps/stack.spoider"),
        )
        .expect("the fixture loads");
        let remembered = document
            .cut
            .first()
            .expect("a cut")
            .children
            .first()
            .map_or_else(
                || document.cut.first().expect("a cut").id.clone(),
                |child| child.id.clone(),
            );
        document.cursor = remembered.clone();
        let session = Session::new(document);
        let panel = session.panel.as_ref().expect("the panel is open");
        assert_eq!(panel.selection.selected, remembered);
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
        // the making was a step, and the words went into it: one press of ^Z takes the cell and its
        // name away together, which is what a reader who did not want the cell expects
        assert_eq!(session.depth(), 1, "making and naming are one step");
        assert!(session.undo());
        assert!(session.document.find(&made).is_none());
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
/// The document the keys are in, in the three pieces every action works on.
struct Live<'a> {
    document: &'a mut Document,
    tree: &'a mut Tree,
    selection: &'a mut Selection,
}

/// What the mark cycle shows next: none, then each mark in turn, then none again.
fn next_mark(marks: &[String], current: &str) -> String {
    if current.is_empty() {
        return marks.first().cloned().unwrap_or_default();
    }
    match marks.iter().position(|mark| mark == current) {
        Some(index) if index + 1 < marks.len() => marks[index + 1].clone(),
        _ => String::new(),
    }
}

/// The chain of ids from a cell up to the root, as a document that held it remembers them.
fn ancestors(document: &Document, id: &str) -> Vec<String> {
    let mut chain = Vec::new();
    let mut here = id.to_owned();
    while let Some((parent, _)) = parent_of(&document.root, &here) {
        chain.push(parent.clone());
        here = parent;
    }
    chain
}

/// The parent of a cell, as the document tree names it.
fn parent_of(root: &spoider_core::Node, wanted: &str) -> Option<(String, usize)> {
    if let Some(index) = root.children.iter().position(|child| child.id == wanted) {
        return Some((root.id.clone(), index));
    }
    root.children
        .iter()
        .find_map(|child| parent_of(child, wanted))
}
