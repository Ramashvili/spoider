//! The map, on a terminal, from the first line of it.

use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use crossterm::{cursor, execute, terminal};

use spoider_core::Document;
use spoider_session::Session;
use spoider_session::keys;
use spoider_tui::{chord_of, chrome, draw, paint};

fn main() -> ExitCode {
    let mut args = std::env::args().skip(1);
    let mut once = false;
    let mut path: Option<PathBuf> = None;
    for argument in args.by_ref() {
        match argument.as_str() {
            "--once" | "--print" => once = true,
            other => path = Some(PathBuf::from(other)),
        }
    }
    let Some(path) = path else {
        eprintln!("spoider: which map? give it a file: spoider <map.spoider>");
        return ExitCode::from(2);
    };
    let document = match Document::load(&path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("spoider: {error}");
            return ExitCode::from(1);
        }
    };
    let mut session = Session::new(document);
    if once {
        let (width, height) = (80, 24);
        return match standalone(&mut session, width, height) {
            Ok(text) => {
                println!("{text}");
                ExitCode::SUCCESS
            }
            Err(error) => {
                eprintln!("spoider: {error}");
                ExitCode::from(1)
            }
        };
    }
    match run(&mut session, &path) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("spoider: {error}");
            ExitCode::from(1)
        }
    }
}

/// The whole map as plain text, for a pipe: the same picture the terminal would get.
fn standalone(session: &mut Session, width: i32, height: i32) -> io::Result<String> {
    let (grid, camera) = draw(session, width, height);
    Ok(paint::screen_text(&grid, camera, width, height))
}

fn run(session: &mut Session, path: &Path) -> io::Result<()> {
    let mut out = io::stdout();
    terminal::enable_raw_mode()?;
    execute!(out, terminal::EnterAlternateScreen, cursor::Hide)?;
    // Ask the terminal to say a modified key apart from a plain one. Without this, `shift+enter`
    // arrives as `enter` and finishes the cell instead of starting a line, and `ctrl+shift+left` is
    // `ctrl+left`. A terminal that cannot answer simply ignores the request.
    let enhanced = terminal::supports_keyboard_enhancement().unwrap_or(false);
    if enhanced {
        execute!(
            out,
            event::PushKeyboardEnhancementFlags(
                event::KeyboardEnhancementFlags::DISAMBIGUATE_ESCAPE_CODES
            )
        )?;
    }
    let result = loop_there(session, path, &mut out);
    if enhanced {
        execute!(out, event::PopKeyboardEnhancementFlags)?;
    }
    execute!(out, cursor::Show, terminal::LeaveAlternateScreen)?;
    terminal::disable_raw_mode()?;
    result
}

fn loop_there(session: &mut Session, path: &Path, out: &mut impl Write) -> io::Result<()> {
    let mut dirty = true;
    loop {
        let (width, height) = terminal::size()?;
        // a terminal too small to hold a picture still has to be told something sensible: a size of
        // zero leaves no room for the bars and puts the cursor past the end of the screen
        let width = i32::from(width).max(1);
        let height = height.max(3);
        if dirty {
            // the bar is built first: it decides how many rows it needs, and the picture gives
            // them up rather than being drawn under them
            let rows = footer_bar(session, width);
            let bars = u16::try_from(rows.len()).unwrap_or(1) + 1;
            let picture = i32::from(height.max(bars + 1) - bars);
            let (grid, camera) = draw(session, width, picture);
            paint::paint(out, &grid, camera, width, picture, 1)?;
            top_bar(session, path, width, out)?;
            let first = height.saturating_sub(u16::try_from(rows.len()).unwrap_or(1));
            for (index, row) in rows.iter().enumerate() {
                paint::paint_segments(out, row, first + u16::try_from(index).unwrap_or(0), width)?;
            }
            dirty = false;
        }
        match event::read()? {
            Event::Resize(_, _) => dirty = true,
            Event::Key(key) => {
                if key.kind != KeyEventKind::Press {
                    continue;
                }
                match act(session, key, path) {
                    Act::Quit => return Ok(()),
                    Act::Redraw => dirty = true,
                    Act::Nothing => {}
                }
            }
            _ => {}
        }
    }
}

enum Act {
    Quit,
    Redraw,
    Nothing,
}

fn act(session: &mut Session, key: KeyEvent, path: &Path) -> Act {
    let chord = chord_of(key);
    if session.editing.is_some() {
        return typing(session, key, &chord);
    }
    let actions = keys::action_chords(&[], "command");
    let action = keys::action_for(&actions, &chord);
    let moved = match action.as_deref() {
        Some("quit") | Some("cancel") => return Act::Quit,
        Some("go_left") => session.go(-1, 0),
        Some("go_right") => session.go(1, 0),
        Some("go_up") => session.go(0, -1),
        Some("go_down") => session.go(0, 1),
        Some("extend_left") => session.extend(-1, 0),
        Some("extend_right") => session.extend(1, 0),
        Some("extend_prev") => session.extend(0, -1),
        Some("extend_next") => session.extend(0, 1),
        Some("clear_selection") => spare::leave(session),
        Some("go_home") => session.go_home(),
        Some("go_end") => session.go_end(),
        Some("top_sibling") => session.go_sibling_edge(false),
        Some("bottom_sibling") => session.go_sibling_edge(true),
        Some("move_up") => session.reorder(-1),
        Some("move_down") => session.reorder(1),
        Some("cut") => session.cut(),
        Some("paste") => session.paste(),
        Some("fold") => session.toggle_fold(),
        Some("spacing_more") => session.adjust_spacing(1),
        Some("spacing_less") => session.adjust_spacing(-1),
        Some("layout") => session.cycle_layout(),
        Some("colours") => session.cycle_colours(),
        Some("add_child") => {
            // a new cell is a cell to type into: making one and leaving it shut would be a key that
            // did nothing visible
            let made = session.add_child();
            session.begin_edit_fresh(&made);
            true
        }
        Some("add_sibling") => match session.add_sibling() {
            Some(made) => {
                session.begin_edit_fresh(&made);
                true
            }
            None => false,
        },
        Some("edit") => session.begin_edit(),
        Some("delete") => session.delete(),
        Some("undo") => session.undo(),
        Some("redo") => session.redo(),
        Some("save") => save(session, path).is_ok(),
        _ => {
            if key.code == KeyCode::Char('q') {
                return Act::Quit;
            }
            false
        }
    };
    if moved { Act::Redraw } else { Act::Nothing }
}

/// A key pressed while a cell is open: the cell's own keys, and nothing else.
///
/// The input table answers first — a move, a deletion, the end of the visit — and a key no action
/// claims types its own character if it has one. A text field that let the map's keys through would
/// not be a text field.
fn typing(session: &mut Session, key: KeyEvent, chord: &str) -> Act {
    let actions = keys::action_chords(&[], "input");
    match keys::action_for(&actions, chord) {
        Some(action) => {
            session.edit_action(&action);
            Act::Redraw
        }
        None => {
            if let KeyCode::Char(ch) = key.code {
                if !key
                    .modifiers
                    .intersects(KeyModifiers::CONTROL | KeyModifiers::ALT)
                {
                    session.type_char(ch);
                    return Act::Redraw;
                }
            }
            Act::Nothing
        }
    }
}

/// The line above the map: what this is, where it is, and how much of it there is.
fn top_bar(session: &Session, path: &Path, width: i32, out: &mut impl Write) -> io::Result<()> {
    let mut counts = vec![worded(session.document.count(), "cell")];
    if session.stack_depth() > 0 {
        counts.push(format!("{} cuts", session.stack_depth()));
    }
    if session.selection.is_set() {
        counts.push(format!("{} picked", session.selection.picks.len()));
    }
    let location = path.to_string_lossy().into_owned();
    let line = chrome::top_bar(
        width,
        env!("CARGO_PKG_VERSION"),
        &location,
        &counts,
        session.depth() > 0,
    );
    paint::paint_line(out, &line, 0, width, "")
}

/// `1 cell`, `2 cells`: a count that reads "1 cells" reads like a bug.
fn worded(number: usize, word: &str) -> String {
    if number == 1 {
        format!("{number} {word}")
    } else {
        format!("{number} {word}s")
    }
}

/// The keys that are live in the place the keys are, as one row or two.
fn footer_bar(session: &Session, width: i32) -> Vec<chrome::Row> {
    let mode = if session.editing.is_some() {
        "input"
    } else {
        "command"
    };
    let chords = keys::action_chords(&[], mode);
    let table = if mode == "input" {
        keys::INPUT
    } else {
        keys::COMMAND
    };
    let mut hints: Vec<(String, String)> = Vec::new();
    for binding in table {
        if !binding.show {
            continue;
        }
        if let Some(first) = chords.get(binding.action).and_then(|listed| listed.first()) {
            hints.push((first.clone(), binding.label.to_owned()));
        }
    }
    let pinned: Vec<(&str, &str)> = if session.depth() > 0 {
        vec![("ctrl+s", "save")]
    } else {
        Vec::new()
    };
    chrome::footer(width, &hints, &pinned)
}

/// What escaping on the map does: leave the innermost sub-state, if the pane is in one.
mod spare {
    use spoider_session::Session;

    pub fn leave(session: &mut Session) -> bool {
        let mut place = session.places.clone();
        let mut selection = session.selection.clone();
        let left = spoider_session::place::leave_sub_state(&mut place, &mut selection);
        session.places = place;
        session.selection = selection;
        left
    }
}

fn save(session: &Session, path: &Path) -> io::Result<()> {
    let text = session.document.to_json();
    std::fs::write(path, text)
}
