//! The map on a terminal.
//!
//! Three small things and one loop: a style string turned into what a terminal understands, a camera
//! that decides which part of the picture is on screen, and the paints themselves. The loop reads a
//! key, asks the session what it means, and draws again.

pub mod camera;
pub mod chrome;
pub mod config;
pub mod desktop;
pub mod draw;
pub mod help;
pub mod help_data;
pub mod keys;
pub mod paint;
pub mod shell;
pub mod style;

pub use camera::Camera;
pub use draw::{draw, draw_panel, stack_column};
pub use keys::chord_of;
