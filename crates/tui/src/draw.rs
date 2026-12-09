//! The picture and the camera, from a session: what the screen is made of.
//!
//! Kept out of the loop so that a test can ask for it: the loop is keys and a terminal, and none of
//! that is needed to answer "where does the caret land".

use spoider_core::compute;
use spoider_core::picture::{Editing, Frame};
use spoider_session::Session;

use crate::camera::Camera;

/// Build the picture and the camera that shows the cursor's cell in the middle.
pub fn draw(session: &Session, width: i32, height: i32) -> (spoider_core::grid::Grid, Camera) {
    // while a cell is open the map is drawn from a copy that already has the words typed so far, so
    // the box grows with them; the document itself waits for the visit to end
    let preview = session.preview_document();
    let document = preview.as_ref().unwrap_or(&session.document);
    let layout = compute(&document.root, document.spacing, document.layout);
    let selected = session.selection.chosen(&session.tree);
    // the words live in the buffer; the picture borrows them for as long as it is being built
    let typed = session
        .editing
        .as_ref()
        .map(|editing| editing.buffer.text());
    let editing = session
        .editing
        .as_ref()
        .zip(typed.as_ref())
        .map(|(editing, text)| Editing {
            id: &editing.id,
            text,
            caret: editing.buffer.caret,
            selection: editing.buffer.selection(),
            overwrite: editing.buffer.overwrite,
        });
    let frame = Frame {
        selected,
        lead: Some(session.selection.selected.clone()),
        editing,
        query: &session.query,
        ..Frame::default()
    };
    let grid = spoider_core::picture::build(document, &layout, &frame);
    let camera = match layout.box_of(&session.selection.selected) {
        Some(box_) => Camera::centred_on(
            box_.x + box_.w / 2,
            box_.y + box_.h / 2,
            (width, height),
            (layout.width, layout.height),
        ),
        None => Camera::default(),
    };
    (grid, camera)
}
