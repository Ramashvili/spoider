//! The session: where the keys are, who has them, and what a step of the map undoes.
//!
//! A shell translates an event into an action and paints what it is given; this crate decides what
//! an action means. Nothing here draws, opens a window or reads the clock at a resolution that
//! matters, so behaviour can be tested with no screen in the tree.

pub mod buffer;
pub mod canvas;
pub mod editing;
pub mod history;
pub mod keys;
pub mod nav;
pub mod panel;
pub mod place;
pub mod properties;
pub mod selection;
pub mod session;
pub mod tree;

pub use buffer::Buffer;
pub use editing::Editing;
pub use history::History;
pub use place::{Mode, Place};
pub use selection::Selection;
pub use session::Session;
pub use tree::Tree;
