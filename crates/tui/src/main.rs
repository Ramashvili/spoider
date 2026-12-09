//! The map, on a terminal, from the first line of it.

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use crossterm::{cursor, execute, terminal};

use spoider_core::Document;
use spoider_session::Session;
use spoider_session::keys;
use spoider_tui::{chord_of, draw, paint};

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
    match run(&mut session, path) {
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

fn run(session: &mut Session, path: PathBuf) -> io::Result<()> {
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
    let result = loop_there(session, &path, &mut out);
    if enhanced {
        execute!(out, event::PopKeyboardEnhancementFlags)?;
    }
    execute!(out, cursor::Show, terminal::LeaveAlternateScreen)?;
    terminal::disable_raw_mode()?;
    result
}

fn loop_there(session: &mut Session, path: &PathBuf, out: &mut impl Write) -> io::Result<()> {
    let mut dirty = true;
    loop {
        let (width, height) = terminal::size()?;
        // a terminal too small to hold a picture still has to be told something sensible: a size of
        // zero leaves no room for the footer and moves the cursor past the end of the screen
        let width = i32::from(width).max(1);
        let height = i32::from(height).max(2) - 1;
        if dirty {
            let (grid, camera) = draw(session, width, height);
            paint::paint(out, &grid, camera, width, height)?;
            crossterm::queue!(out, cursor::MoveTo(0, height as u16))?;
            crossterm::queue!(
                out,
                crossterm::style::Print(format!(
                    " {}{}",
                    path.file_name()
                        .map_or_else(String::new, |name| name.to_string_lossy().into_owned()),
                    if session.depth() > 0 {
                        "  ·  edited"
                    } else {
                        ""
                    }
                ))
            )?;
            out.flush()?;
            dirty = false;
        }
        if let Event::Key(key) = event::read()? {
            if key.kind != KeyEventKind::Press {
                continue;
            }
            match act(session, key, path) {
                Act::Quit => return Ok(()),
                Act::Redraw => dirty = true,
                Act::Nothing => {}
            }
        }
    }
}

enum Act {
    Quit,
    Redraw,
    Nothing,
}

fn act(session: &mut Session, key: KeyEvent, path: &PathBuf) -> Act {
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

fn save(session: &Session, path: &PathBuf) -> io::Result<()> {
    let text = session.document.to_json();
    std::fs::write(path, text)
}
