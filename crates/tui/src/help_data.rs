//! The help page's rows, generated from the Python implementation.
//!
//! Do not edit by hand: run `python3 tools/help_rs.py`. The page is a list of decisions, and
//! a second copy typed by hand is a second source of truth with a typo in it.

/// One row of the page: the actions it lists, and the words beside them.
pub type Row = (&'static [&'static str], &'static str);

/// One section: its heading, which may be empty, and its rows.
pub type Section = (&'static str, &'static [Row]);

pub const HELP: &[Section] = &[
    (
        "",
        &[
            (&["help"], "this help"),
            (
                &["settings"],
                "the editor's settings, opened in your editor",
            ),
            (
                &["toggle_properties"],
                "the file's properties and where the cursor stands",
            ),
        ],
    ),
    (
        "Shared by both modes",
        &[
            (
                &["cut"],
                "cut the selected cells into the stack, or the selected text",
            ),
            (
                &["copy"],
                "copy the cell's text to the clipboard, or the selected text",
            ),
            (&["paste"], "paste the newest cut, or the clipboard text"),
            (
                &["select_all"],
                "every sibling of the selected cell, or all the text",
            ),
            (
                &["justify"],
                "reflow to a width you type: the cell's text, or the text in one",
            ),
            (
                &["undo", "redo"],
                "undo or redo the last edit: the map, or the text",
            ),
        ],
    ),
    (
        "Making cells",
        &[
            (&["add_child"], "add a child and type its name"),
            (&["add_sibling"], "add a sibling after the selection"),
            (&["edit"], "rename the selected cell in place"),
            (&["delete"], "delete the cell and everything under it"),
        ],
    ),
    (
        "Marks and folds",
        &[
            (&["mark"], "cycle the mark, then off"),
            (&["set_marks"], "set the marks this map cycles, in order"),
            (&["fold"], "fold or unfold the branch"),
        ],
    ),
    (
        "Navigation",
        &[
            (&["go_up"], "previous sibling"),
            (&["go_down"], "next sibling"),
            (
                &["go_left"],
                "left: out to parent, or deeper on a left branch",
            ),
            (&["go_right"], "right: the mirror of the above"),
            (
                &["extend_prev", "extend_next", "extend_left", "extend_right"],
                "hold shift and an arrow: select a run of siblings",
            ),
            (
                &["clear_selection"],
                "back to a single cell, without moving",
            ),
            (&["go_home"], "the main cell of this tree"),
            (&["go_end"], "the deepest cell below this one"),
            (&["top_sibling"], "the first sibling under the same parent"),
            (
                &["bottom_sibling"],
                "the last sibling under the same parent",
            ),
            (
                &["search"],
                "find cells by their words, in the map and on the stack",
            ),
            (
                &["next_match", "previous_match"],
                "the next or previous hit, wrapping; the panel opens for a cut",
            ),
        ],
    ),
    (
        "Arrangement",
        &[
            (
                &["layout"],
                "cycle the shape: spider, branch right, branch left, column, pyramid, bush",
            ),
            (
                &["colours"],
                "colour by depth, or by family, one colour per branch",
            ),
            (
                &["spacing_more"],
                "more air between cells, saved with the map",
            ),
            (
                &["spacing_less"],
                "less air, down to cells sharing a border row",
            ),
            (&["move_up"], "move the cell up among its siblings"),
            (&["move_down"], "move it down"),
        ],
    ),
    (
        "The cut stack",
        &[(
            &["toggle_stack"],
            "open the cut stack: its keys are the map's own",
        )],
    ),
    (
        "File",
        &[
            (&["save"], "write straight back to the current file"),
            (&["write"], "write out: asks which file, so it saves as"),
            (&["quit"], "quit; asks y / n / esc if unsaved"),
        ],
    ),
    (
        "Input mode: applies to all places where user edits text",
        &[
            (
                &["finish_cell"],
                "done: keep the text and leave; a cell left empty goes away",
            ),
            (
                &["discard_cell"],
                "cancel: discard the current cell edit and leave the cell",
            ),
            (&["insert_line_break"], "start a new line"),
            (&["insert_tab"], "type a tab"),
            (
                &["toggle_overwrite"],
                "overwrite: typing replaces the character under the caret",
            ),
            (
                &["delete_char_back", "delete_char_forward"],
                "erase a character back, or forward",
            ),
            (
                &["delete_word_back", "delete_word_forward"],
                "erase a word back, or forward",
            ),
            (
                &["caret_left", "caret_right", "caret_up", "caret_down"],
                "move the caret",
            ),
            (
                &["caret_home", "caret_end"],
                "to the start or the end of the line",
            ),
            (&["caret_page_up", "caret_page_down"], "a page up or down"),
            (
                &["caret_document_home", "caret_document_end"],
                "to the start or the end of the text",
            ),
            (&["caret_word_left", "caret_word_right"], "move by a word"),
            (
                &["select_left", "select_right", "select_up", "select_down"],
                "select by character",
            ),
            (&["select_word_left", "select_word_right"], "select by word"),
            (
                &["select_home", "select_end"],
                "select to the ends of the line",
            ),
            (&["select_page_up", "select_page_down"], "select a page"),
        ],
    ),
];

pub const LEGEND: &str = "'^' stands for Ctrl, 'M-' for meta (Alt, or Cmd where the keyboard has one) and 'Sh-' for shift. A chord in brackets is another way to press the same thing. A terminal that cannot tell some chords apart sends the nearest thing it has, so a shifted letter or a three-key chord may arrive as something else.";

pub const NARROWEST_DESCRIPTION: usize = 25;
pub const KEY_COLUMN_SHARE: usize = 40;
pub const KEY_COLUMN_FLOOR: usize = 16;
pub const WIDEST_PARAGRAPH: usize = 75;
