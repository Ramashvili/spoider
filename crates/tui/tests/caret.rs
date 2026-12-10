//! Where the caret is drawn while a cell is open.
//!
//! The caret is a style on one cell of the picture, so "is it in the right place" is a question about
//! the picture rather than about a terminal: this asks the same `draw` the loop asks, and reads where
//! it hung the caret.

use std::path::Path;

use spoider_core::Document;
use spoider_session::Session;

fn session(name: &str) -> Session {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/corpus/maps")
        .join(format!("{name}.spoider"));
    Session::new(Document::load(&path).expect("the fixture loads"))
}

#[test]
fn the_caret_stands_after_the_words_typed_so_far() {
    let mut session = session("shape-spider");
    let root = session.tree.root().to_owned();
    session.selection.select(&root);
    assert!(session.begin_edit());
    let start = session.editing.as_ref().expect("open").buffer.caret;
    let (grid, _) = spoider_tui::draw(&session, 80, 24);
    let (opened_x, opened_y, _) = grid.caret.expect("the caret is drawn");
    assert_eq!(
        opened_x,
        start as i32 + {
            // the box's text origin: its left wall, the padding, and the mark's columns
            let layout = session.layout();
            let box_ = layout.box_of(&root).expect("the cell is drawn");
            box_.x
                + 1
                + spoider_core::layout::PAD
                + spoider_core::layout::mark_cells(&session.document.root)
        },
        "opening a cell puts the caret at the end of its words, not at the start"
    );

    for ch in " there".chars() {
        session.type_char(ch);
    }
    let (grid, _) = spoider_tui::draw(&session, 80, 24);
    let (moved_x, moved_y, _) = grid.caret.expect("the caret is drawn");
    assert_eq!(moved_y, opened_y, "the caret stays on the line it was on");
    assert_eq!(
        moved_x,
        opened_x + 6,
        "each character typed moves it one column along"
    );
}
