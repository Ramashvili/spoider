//! spoider's core: the document, its layout, its text rules and its exports.
//!
//! Nothing here draws anything or opens anything. A shell turns events into actions and paints a
//! cell grid; this crate decides what the document is, how it is stored, and where its cells sit.

pub mod canonical;
pub mod claims;
pub mod document;
pub mod export;
pub mod grid;
pub mod layout;
pub mod merge;
pub mod palette;
pub mod picture;
pub mod svg;
pub mod text;
pub mod wrap;

pub use document::new_id;
pub use document::{Colours, Document, MapError, Node, ParseError, Shape};
pub use layout::{
    Gaps, Layout, Placed, compute, compute_stack_taking, compute_taking, compute_with, gaps_for,
};
pub use text::{clean_text, clip_head, clusters, expand_tabs, text_width, text_width_at};
