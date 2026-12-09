//! The map, on a terminal.

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEventKind};
use crossterm::{cursor, execute, terminal};

use spoider_core::Document;
use spoider_session::Session;
use spoider_tui::config;
use spoider_tui::shell::{Outcome, Shell};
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
    let session = Session::new(document);
    if once {
        return match standalone(&session, 80, 24) {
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
    match run(Shell::new(session, path)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("spoider: {error}");
            ExitCode::from(1)
        }
    }
}

/// The whole map as plain text, for a pipe: the same picture the terminal would get.
fn standalone(session: &Session, width: i32, height: i32) -> io::Result<String> {
    let (grid, camera) = draw::draw(session, width, height);
    Ok(paint::screen_text(&grid, camera, width, height))
}

fn run(mut shell: Shell) -> io::Result<()> {
    let settings = config::load();
    shell.autosave = settings.autosave;
    shell.justify_width = settings.justify_width;
    let mut out = io::stdout();
    terminal::enable_raw_mode()?;
    execute!(out, terminal::EnterAlternateScreen, cursor::Hide)?;
    // Ask the terminal to say a modified key apart from a plain one. Without this, `shift+enter`
    // arrives as `enter` and finishes the cell instead of starting a line. A terminal that cannot
    // answer simply ignores the request.
    let enhanced = terminal::supports_keyboard_enhancement().unwrap_or(false);
    if enhanced {
        execute!(
            out,
            event::PushKeyboardEnhancementFlags(
                event::KeyboardEnhancementFlags::DISAMBIGUATE_ESCAPE_CODES
            )
        )?;
    }
    let result = loop_there(&mut shell, &settings, &mut out);
    if enhanced {
        execute!(out, event::PopKeyboardEnhancementFlags)?;
    }
    execute!(out, cursor::Show, terminal::LeaveAlternateScreen)?;
    terminal::disable_raw_mode()?;
    result
}

/// Hand the terminal to the editor on the config file, and write the defaults first if there is no
/// file yet: a file that does not exist is not a thing an editor opens.
fn edit_config(settings: &config::Settings) -> io::Result<()> {
    let Some(path) = config::config_path() else {
        return Ok(());
    };
    if !path.exists() {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        std::fs::write(
            &path,
            "# spoider's settings: key = value, one per line\nautosave = false\n",
        )?;
    }
    let editor = std::env::var("VISUAL")
        .or_else(|_| std::env::var("EDITOR"))
        .unwrap_or_else(|_| "vi".to_owned());
    let _ = settings;
    terminal::disable_raw_mode()?;
    execute!(io::stdout(), terminal::LeaveAlternateScreen)?;
    let status = std::process::Command::new(&editor).arg(&path).status();
    execute!(io::stdout(), terminal::EnterAlternateScreen, cursor::Hide)?;
    terminal::enable_raw_mode()?;
    match status {
        Ok(_) => Ok(()),
        Err(error) => {
            eprintln!("spoider: could not start {editor}: {error}");
            Ok(())
        }
    }
}

fn loop_there(
    shell: &mut Shell,
    settings: &config::Settings,
    out: &mut impl Write,
) -> io::Result<()> {
    let mut dirty = true;
    loop {
        if dirty {
            shell.frame(out, terminal::size()?)?;
            dirty = false;
        }
        match event::read()? {
            Event::Resize(_, _) => dirty = true,
            Event::Key(key) => {
                if key.kind != KeyEventKind::Press {
                    continue;
                }
                let chord = chord_of(key);
                let character = if let KeyCode::Char(ch) = key.code {
                    Some(ch)
                } else {
                    None
                };
                match shell.press(&chord, character) {
                    Outcome::Quit => return Ok(()),
                    Outcome::Config => {
                        // the settings are the config file, and the settings are edited where the
                        // reader edits files: the terminal is handed over and taken back
                        edit_config(settings)?;
                        dirty = true;
                    }
                    Outcome::Redraw => {
                        // autosave writes straight after the key that changed the map: a reader who
                        // turned it on asked not to think about saving any more
                        if settings.autosave && shell.session.dirty && shell.save().is_ok() {
                            shell.session.mark_saved();
                        }
                        dirty = true;
                    }
                    Outcome::Nothing => {}
                }
            }
            _ => {}
        }
    }
}
