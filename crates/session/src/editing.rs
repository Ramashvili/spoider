//! A cell open for typing: the buffer, what it will write back, and when it is over.
//!
//! The map has one history — a step per edit — and a cell being typed into has another, a step per
//! burst. They describe the same words, so the coarse step is taken when the visit ends and the
//! words actually changed: a visit that changed nothing leaves nothing for `^Z` to walk through, and
//! a cell that was made by mistake and left empty takes its making away with it.

use crate::buffer::Buffer;

/// Which document a visit is typing into.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Target {
    /// The map itself.
    Map,
    /// The cut stack, which the panel shows and which is part of the same document.
    Panel,
}

#[derive(Debug, Clone)]
pub struct Editing {
    /// Which of the two documents the words belong to.
    pub target: Target,
    /// The cell being typed into.
    pub id: String,
    /// Its text, with a caret and a fine history of its own.
    pub buffer: Buffer,
    /// Whether the cell was made a moment ago, which is what makes an empty one disposable.
    pub fresh: bool,
    /// The words the cell held when the visit began.
    pub before: String,
}

impl Editing {
    #[must_use]
    pub fn new(id: &str, text: &str, fresh: bool, target: Target) -> Self {
        Self {
            target,
            id: id.to_owned(),
            buffer: Buffer::new(text),
            fresh,
            before: text.to_owned(),
        }
    }

    /// What the visit would write back: the text without the space around it.
    #[must_use]
    pub fn typed(&self) -> String {
        self.buffer.text().trim().to_owned()
    }

    /// Whether anything was typed.
    #[must_use]
    pub fn changed(&self) -> bool {
        self.typed() != self.before.trim()
    }
}
