//! Undo: the document as it stood, one step per edit.
//!
//! A step is a whole document rather than a description of what changed. That sounds wasteful and
//! is the opposite: a description has to be exact for every action in the program, and one that is
//! not exact does not fail loudly, it fails three edits later, on a map somebody cares about.
//! Copying the tree is cheap enough at this size, and a step cannot be wrong.
//!
//! The history is bounded by steps rather than by the session: the oldest step goes when the limit
//! is reached, so `^Z` can walk back that far and no further, which is what a reader expects of a
//! number they never see.

use spoider_core::Document;

/// How many steps back `^Z` can walk.
pub const MAX_UNDO: usize = 200;

#[derive(Debug, Default)]
pub struct History {
    /// Steps behind the document, oldest first.
    undo: Vec<Document>,
    /// Steps ahead of it, oldest first.
    redo: Vec<Document>,
}

impl History {
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Remember the document as it is, before a change goes into it.
    ///
    /// A new step is a new direction of travel, so it forgets where a redo would have gone: a
    /// reader who edits and then presses `^Y` expects the edit they just made to be redone, never
    /// the branch they abandoned.
    pub fn record(&mut self, document: &Document) {
        self.undo.push(document.clone());
        if self.undo.len() > MAX_UNDO {
            self.undo.remove(0);
        }
        self.redo.clear();
    }

    /// Forget the newest step without walking back: a cell made and taken away again is not a step.
    pub fn drop_newest(&mut self) {
        self.undo.pop();
    }

    /// Take the newest step off the stack and hand back the document it holds.
    ///
    /// The caller's document goes onto the redo stack first, so the step is reversible in both
    /// directions from one record.
    pub fn undo(&mut self, now: &Document) -> Option<Document> {
        let step = self.undo.pop()?;
        self.redo.push(now.clone());
        Some(step)
    }

    /// Put back the document a redo was holding.
    pub fn redo(&mut self, now: &Document) -> Option<Document> {
        let step = self.redo.pop()?;
        self.undo.push(now.clone());
        Some(step)
    }

    /// How many steps back the history can walk.
    #[must_use]
    pub fn undo_depth(&self) -> usize {
        self.undo.len()
    }

    /// How many steps forward it can walk.
    #[must_use]
    pub fn redo_depth(&self) -> usize {
        self.redo.len()
    }

    /// Forget both directions, as a reader who loaded another file expects.
    pub fn forget(&mut self) {
        self.undo.clear();
        self.redo.clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn document(text: &str) -> Document {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../tests/corpus/maps/tabs.spoider");
        let mut document = Document::load(&path).expect("the fixture loads");
        document.root.text = text.to_owned();
        document
    }

    #[test]
    fn a_step_walks_back_and_forward_again() {
        let before = document("before");
        let after = document("after");
        let mut history = History::new();
        history.record(&before);
        assert_eq!(history.undo_depth(), 1);
        let back = history.undo(&after).expect("a step to walk back");
        assert_eq!(back.root.text, "before");
        assert_eq!(history.redo_depth(), 1);
        let forward = history.redo(&back).expect("a step to walk forward");
        assert_eq!(forward.root.text, "after");
        assert_eq!(history.undo_depth(), 1);
    }

    #[test]
    fn an_edit_forgets_where_a_redo_would_have_gone() {
        let before = document("before");
        let after = document("after");
        let mut history = History::new();
        history.record(&before);
        history.undo(&after).expect("a step");
        assert_eq!(history.redo_depth(), 1);
        history.record(&before);
        assert_eq!(history.redo_depth(), 0, "a new step is a new direction");
    }

    #[test]
    fn there_is_nothing_to_undo_from_nothing() {
        let mut history = History::new();
        assert!(history.undo(&document("x")).is_none());
        assert!(history.redo(&document("x")).is_none());
    }

    #[test]
    fn the_oldest_step_goes_when_the_history_is_full() {
        let mut history = History::new();
        for step in 0..MAX_UNDO + 10 {
            history.record(&document(&format!("step {step}")));
        }
        assert_eq!(
            history.undo_depth(),
            MAX_UNDO,
            "the history is bounded by steps"
        );
        let now = document("now");
        let mut back = history.undo(&now).expect("a step");
        for _ in 1..MAX_UNDO {
            back = history.undo(&back).expect("a step");
        }
        assert_eq!(back.root.text, "step 10", "the ten oldest steps are gone");
        assert!(
            history.undo(&back).is_none(),
            "and there is nothing older left"
        );
    }
}
