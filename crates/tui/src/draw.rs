//! The picture and the camera, from a session: what the screen is made of.
//!
//! Kept out of the loop so that a test can ask for it: the loop is keys and a terminal, and none of
//! that is needed to answer "where does the caret land".

use spoider_core::picture::{Editing, Frame};
use spoider_session::Session;

use crate::camera::Camera;

/// How many columns the stack takes: as many as its widest entry needs, up to 62 in a hundred of the
/// screen, and never so few that the title does not fit.
///
/// A narrow window gets the worse of the two rules: 62 in a hundred of 100 columns is 61, and an entry
/// that needs 80 is cut for no reason a reader chose. So under 130 columns the column may take up to
/// 80, never more than the window itself. The map keeps the rest: the column is a look at the stack,
/// and the map it was cut from is still the thing being worked on.
#[must_use]
pub fn stack_column(panel_width: i32, width: i32) -> i32 {
    const TITLE: &str = "LIFO cut/paste stack";
    if width <= 0 {
        return 0;
    }
    let wanted = (panel_width + 3).max(i32::try_from(TITLE.chars().count()).unwrap_or(0) + 3);
    let mut share = ((width * 62 - 1) / 100).max(1);
    if width < 130 {
        share = width.min(share.max(80));
    }
    wanted.min(share).min(width)
}

/// The panel's picture and the camera that shows its cursor.
#[must_use]
pub fn draw_panel(
    session: &Session,
    width: i32,
    height: i32,
) -> Option<(spoider_core::grid::Grid, Camera)> {
    // while one of its cells is open the panel is drawn from the words typed so far, exactly as the
    // map is
    let preview = session.preview_panel();
    let panel = preview.as_ref().or(session.panel.as_ref())?;
    let layout = panel.layout();
    let editing = session
        .editing
        .as_ref()
        .filter(|editing| editing.target == spoider_session::editing::Target::Panel);
    let typed = editing.map(|editing| editing.buffer.text());
    let frame = Frame {
        selected: vec![panel.selection.selected.clone()],
        lead: Some(panel.selection.selected.clone()),
        editing: editing.zip(typed.as_ref()).map(|(editing, text)| Editing {
            id: &editing.id,
            text,
            caret: editing.buffer.caret,
            selection: editing.buffer.selection(),
            overwrite: editing.buffer.overwrite,
        }),
        ..Frame::default()
    };
    let grid = spoider_core::picture::build(&panel.document, &layout, &frame);
    // the panel is a list: it starts at its own top and scrolls down, rather than floating in the
    // middle of a tall column with air above and below the entries. A stack taller than the column
    // follows its own selection, which is the one rule here that is not yet the reference's: the
    // reference remembers the top it was showing and moves only when the selection leaves the
    // window, while this centres the selection every frame, so a long stack scrolled past the
    // middle of the window shows a different part of it. Written down in known-differences.
    let camera = match layout.box_of(&panel.selection.selected) {
        Some(box_) => Camera::centred_on(
            box_.x + box_.w / 2,
            box_.y + box_.h / 2,
            (width, height),
            (layout.width, layout.height),
        )
        .moved(0, 0, (width, height), (layout.width, layout.height)),
        None => Camera::default(),
    };
    Some((grid, camera))
}

/// Build the picture and the camera that shows the cursor's cell in the middle.
pub fn draw(session: &Session, width: i32, height: i32) -> (spoider_core::grid::Grid, Camera) {
    // while a cell is open the map is drawn from a copy that already has the words typed so far, so
    // the box grows with them; the document itself waits for the visit to end
    let preview = session.preview_document();
    let document = preview.as_ref().unwrap_or(&session.document);
    let layout = spoider_core::compute_taking(
        &document.root,
        document.spacing,
        document.layout,
        &session.taken,
    );
    // while the panel has the keys the map is a picture of the document and nothing more: its own
    // cursor would be a second highlight claiming to be where the keys are, and they are not there
    let awaiting_panel = session.panel.is_some();
    let selected = if awaiting_panel {
        Vec::new()
    } else {
        session.selection.chosen(&session.tree)
    };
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
        lead: if awaiting_panel {
            None
        } else {
            Some(session.selection.selected.clone())
        },
        editing,
        query: &session.query,
        taken: session.taken.clone(),
        lock: session.lock_lit,
        ..Frame::default()
    };
    let grid = spoider_core::picture::build(document, &layout, &frame);

    // while the panel has the keys the map's cursor is not where the reader is looking, so the
    // picture is shown whole and centred rather than aimed at a cell that is not the point
    let focus = if session.panel.is_some() {
        None
    } else {
        layout.box_of(&session.selection.selected)
    };
    let camera = match focus {
        Some(box_) => {
            // while typing, the camera follows the caret rather than the cell: a cell can be wider
            // than the screen, and a caret past its right edge has to stay on screen
            let aimed = frame
                .editing
                .zip(session.find_any(&session.selection.selected))
                .and_then(|(editing, node)| {
                    spoider_core::picture::caret_cell(box_, node, editing, layout.walls)
                });
            let (aim_x, aim_y) = aimed.unwrap_or((box_.x + box_.w / 2, box_.y + box_.h / 2));
            let room = if aimed.is_some() { width / 3 } else { 0 };
            Camera::aimed(
                aim_x,
                aim_y,
                (width, height),
                (layout.width, layout.height),
                room,
            )
        }
        // a map nobody is standing on is shown whole and centred: air on both sides, rather than a
        // corner of it with the rest off the screen
        None => Camera::centred_on(
            layout.width / 2,
            layout.height / 2,
            (width, height),
            (layout.width, layout.height),
        ),
    };
    (grid, camera)
}
