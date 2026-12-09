//! The map, on a terminal, from the first line of it.

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use crossterm::{cursor, execute, terminal};
use spoider_core::picture::{Editing, Frame};
use spoider_core::{Document, compute};
use spoider_session::Session;
use spoider_session::keys;
use spoider_tui::{Camera, paint};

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

/// Build the picture and the camera that shows the cursor's cell in the middle.
fn draw(session: &Session, width: i32, height: i32) -> (spoider_core::grid::Grid, Camera) {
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

fn run(session: &mut Session, path: PathBuf) -> io::Result<()> {
    let mut out = io::stdout();
    terminal::enable_raw_mode()?;
    execute!(out, terminal::EnterAlternateScreen, cursor::Hide)?;
    let result = loop_there(session, &path, &mut out);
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

/// A key event as the name the tables use: `left`, `ctrl+k`, `W`.
fn chord_of(key: KeyEvent) -> String {
    let mut modifiers: Vec<&str> = Vec::new();
    if key.modifiers.contains(KeyModifiers::ALT) {
        modifiers.push("alt");
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) {
        modifiers.push("ctrl");
    }
    let name = match key.code {
        KeyCode::Char(' ') => "space".to_owned(),
        KeyCode::Char(ch) => {
            // shift with a letter is the capital as far as a terminal is concerned
            if key.modifiers.contains(KeyModifiers::SHIFT) && ch.is_alphabetic() {
                ch.to_uppercase().to_string()
            } else {
                ch.to_string()
            }
        }
        KeyCode::Enter => "enter".to_owned(),
        KeyCode::Tab => "tab".to_owned(),
        KeyCode::Esc => "escape".to_owned(),
        KeyCode::Backspace => "backspace".to_owned(),
        KeyCode::Delete => "delete".to_owned(),
        KeyCode::Insert => "insert".to_owned(),
        KeyCode::Left => "left".to_owned(),
        KeyCode::Right => "right".to_owned(),
        KeyCode::Up => "up".to_owned(),
        KeyCode::Down => "down".to_owned(),
        KeyCode::Home => "home".to_owned(),
        KeyCode::End => "end".to_owned(),
        KeyCode::PageUp => "pageup".to_owned(),
        KeyCode::PageDown => "pagedown".to_owned(),
        KeyCode::F(number) => format!("f{number}"),
        _ => String::new(),
    };
    if modifiers.is_empty() {
        name
    } else {
        format!("{}+{}", modifiers.join("+"), name)
    }
}
