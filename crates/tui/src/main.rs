//! The map, on a terminal.

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEventKind};
use crossterm::{cursor, execute, terminal};

use spoider_core::{Document, Node};
use spoider_session::Session;
use spoider_tui::config;
use spoider_tui::shell::{Outcome, Shell};
use spoider_tui::{chord_of, draw, paint};

const USAGE: &str = "\
usage: spoider [--print [ADDRESS|ID]] [--render] [--cursor ADDRESS|ID] [path]

A mind map in a terminal: one map, one bar of keys, the terminal's own colours.

  path                  the map to open
  --print [ADDRESS|ID]  print the map as JSON and exit: the whole map, or the cell an address
                        names and everything under it. 0 is the root, 7.4.9 a path of child
                        numbers, s2.1 a cell on the cut stack, or the id of a cell
  --render              draw the map as plain text and exit, the way the terminal would show it
  --cursor ADDRESS|ID   open with the cursor on this cell
  --version             print the version and exit
  -h, --help            print this and exit
";

/// What the command line asked for.
enum Job {
    Open {
        path: PathBuf,
        at: Option<String>,
    },
    Print {
        path: PathBuf,
        at: Option<String>,
    },
    Render(PathBuf),
    Export {
        path: PathBuf,
        format: String,
        out: PathBuf,
        with_stack: bool,
        force: bool,
    },
    Version,
    Help,
}

fn main() -> ExitCode {
    match parse(std::env::args().skip(1)) {
        Ok(Job::Version) => {
            println!("spoider {}", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        Ok(Job::Help) => {
            print!("{USAGE}");
            ExitCode::SUCCESS
        }
        Ok(Job::Print { path, at }) => print_map(&path, at.as_deref()),
        Ok(Job::Render(path)) => render(&path),
        Ok(Job::Export {
            path,
            format,
            out,
            with_stack,
            force,
        }) => export(&path, &format, &out, with_stack, force),
        Ok(Job::Open { path, at }) => open(path, at),
        Err(problem) => {
            eprintln!("spoider: {problem}\n\n{USAGE}");
            ExitCode::from(2)
        }
    }
}

fn parse(mut args: impl Iterator<Item = String>) -> Result<Job, String> {
    let mut path: Option<PathBuf> = None;
    let mut print = false;
    let mut at: Option<String> = None;
    let mut render = false;
    let mut format: Option<String> = None;
    let mut out: Option<PathBuf> = None;
    let mut with_stack = true;
    let mut force = false;
    while let Some(argument) = args.next() {
        match argument.as_str() {
            "-h" | "--help" => return Ok(Job::Help),
            "--version" => return Ok(Job::Version),
            "--render" | "--once" => render = true,
            "--print" => {
                print = true;
                // the address is optional; a word that is a file is the map, and `spoider <map>
                // --print <address>` reads the same way round as `spoider --print <address> <map>`
                if let Some(next) = args.next() {
                    if next.starts_with('-') {
                        return Err(format!("{next} is not an address"));
                    }
                    let looks_like_a_file = next.contains('/')
                        || next.contains('\\')
                        || next.ends_with(".spoider")
                        || (path.is_none() && !is_address(&next));
                    if looks_like_a_file && path.is_none() {
                        path = Some(PathBuf::from(next));
                    } else {
                        at = Some(next);
                    }
                }
            }
            "--export" => match args.next() {
                Some(name) => format = Some(name),
                None => return Err("--export wants a format: markdown, text or mermaid".to_owned()),
            },
            "-o" | "--output" => match args.next() {
                Some(where_) => out = Some(PathBuf::from(where_)),
                None => return Err("-o wants a path".to_owned()),
            },
            "--no-stack" => with_stack = false,
            "-f" | "--force" => force = true,
            "--cursor" => match args.next() {
                Some(address) => at = Some(address),
                None => return Err("--cursor wants an address".to_owned()),
            },
            other if other.starts_with('-') => {
                return Err(format!("{other} is not a key this build has"));
            }
            other if path.is_none() => path = Some(PathBuf::from(other)),
            // `--print <map> <address>` is the other way round from the usual order, and it means
            // what it says: the map was taken, so this word is the address
            other if print && at.is_none() => at = Some(other.to_owned()),
            other => return Err(format!("{other}: one map at a time")),
        }
    }
    let Some(path) = path else {
        return Err("which map? give it a file: spoider <map.spoider>".to_owned());
    };
    if print {
        return Ok(Job::Print { path, at });
    }
    if render {
        return Ok(Job::Render(path));
    }
    if let Some(format) = format {
        let Some(out) = out else {
            return Err("--export writes to a file: give it one with -o <path>".to_owned());
        };
        return Ok(Job::Export {
            path,
            format,
            out,
            with_stack,
            force,
        });
    }
    Ok(Job::Open { path, at })
}

/// True when a word can only be an address: child numbers, or an `s` and child numbers.
fn is_address(word: &str) -> bool {
    let word = word.trim().to_lowercase();
    let word = word.strip_prefix('s').unwrap_or(&word);
    !word.is_empty()
        && word
            .split('.')
            .all(|part| !part.is_empty() && part.chars().all(|ch| ch.is_ascii_digit()))
}

/// The cell a word names, by address first and id second, as the reference does: ids are hex, so
/// anything that parses as an address is one, and everything else is looked up as an id.
fn named<'a>(document: &'a Document, where_: &str) -> Option<&'a Node> {
    document.cell_at(where_).or_else(|| {
        document
            .walk()
            .into_iter()
            .chain(document.cut.iter().flat_map(Node::walk))
            .find(|node| node.id == where_.trim())
    })
}

/// The map as a script wants it: the whole tree with its stack, or one cell's subtree.
fn print_map(path: &PathBuf, address: Option<&str>) -> ExitCode {
    let document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("spoider: {error}");
            return ExitCode::from(1);
        }
    };
    let Some(view) = document.print_view(address.filter(|where_| !where_.trim().is_empty())) else {
        eprintln!(
            "spoider: unknown cell; the map has no cell at {:?}",
            address.unwrap_or_default()
        );
        return ExitCode::from(2);
    };
    match serde_json::to_string_pretty(&view) {
        Ok(text) => {
            println!("{text}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("spoider: {error}");
            ExitCode::from(1)
        }
    }
}

/// Write the map in a document format: the text three, which need no font and no palette.
fn export(path: &PathBuf, format: &str, out: &PathBuf, with_stack: bool, force: bool) -> ExitCode {
    let document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("spoider: {error}");
            return ExitCode::from(1);
        }
    };
    let body = match format {
        "markdown" => spoider_core::export::markdown(&document, with_stack),
        "text" => spoider_core::export::plain(&document, with_stack),
        "mermaid" => spoider_core::export::mermaid(&document),
        "svg" => {
            // a drawing needs a typeface and a palette and the machinery that lays one out; the
            // three document formats are the ones this build writes
            eprintln!("spoider: svg is not written by this build; markdown, text or mermaid");
            return ExitCode::from(2);
        }
        other => {
            eprintln!("spoider: {other} is not a format; markdown, text or mermaid");
            return ExitCode::from(2);
        }
    };
    if out.exists() && !force {
        eprintln!(
            "spoider: {} is already there; -f writes over it",
            out.to_string_lossy()
        );
        return ExitCode::from(2);
    }
    match std::fs::write(out, body) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("spoider: {}: {error}", out.to_string_lossy());
            ExitCode::from(1)
        }
    }
}

fn render(path: &PathBuf) -> ExitCode {
    let document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("spoider: {error}");
            return ExitCode::from(1);
        }
    };
    match standalone(&Session::new(document), 80, 24) {
        Ok(text) => {
            println!("{text}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("spoider: {error}");
            ExitCode::from(1)
        }
    }
}

fn open(path: PathBuf, at: Option<String>) -> ExitCode {
    let document = match Document::load(&path) {
        Ok(document) => document,
        Err(error) => {
            eprintln!("spoider: {error}");
            return ExitCode::from(1);
        }
    };
    let mut session = Session::new(document);
    if let Some(address) = at {
        // an address that names nothing is still an opening: the root always exists
        let found = named(&session.document, &address).map(|node| node.id.clone());
        if let Some(id) = found {
            if session.document.find(&id).is_some() {
                session.selection.select(&id);
            } else {
                // a cell on the stack is only drawn where the stack is drawn
                session.open_stack();
                if let Some(panel) = session.panel.as_mut() {
                    panel.selection.select(&id);
                }
            }
        }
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
