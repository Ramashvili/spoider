//! The map, on a terminal.

use std::io::{self, Write};
use std::path::PathBuf;
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEventKind};
use crossterm::{cursor, execute, terminal};

use spoider_core::{Document, Node};
use spoider_session::Session;
use spoider_tui::config;
use spoider_tui::desktop;
use spoider_tui::shell::{self, Outcome, Shell};
use spoider_tui::{chord_of, draw, paint};

/// The three things a script may ask of a map.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Verb {
    AddChild,
    AddToStack,
    Change,
}

/// What a script may say about a cell: an omitted field is left alone.
#[derive(Default)]
struct Edits {
    set_id: Option<String>,
    text: Option<String>,
    mark: Option<String>,
    collapsed: Option<String>,
    justify: Option<String>,
}

const USAGE: &str = "\
usage: spoider [--print [ADDRESS|ID]] [--render] [--cursor ADDRESS|ID] [path]

A mind map in a terminal: one map, one bar of keys, the terminal's own colours.

  path                  the map to open
  --print [ADDRESS|ID]  print the map as JSON and exit: the whole map, or the cell an address
                        names and everything under it. 0 is the root, 7.4.9 a path of child
                        numbers, s2.1 a cell on the cut stack, or the id of a cell
  --render              draw the map as plain text and exit, the way the terminal would show it
  --cursor ADDRESS|ID   open with the cursor on this cell
  --demo                open the manual as a map, in a buffer of its own
  --install-desktop     tell the desktop about .spoider: the type, the launcher and the icon
  --version             print the version and exit
  -h, --help            print this and exit

editing a map without opening it:
  --add-child-to ADDRESS|ID   add a cell under this one, print its id and exit
  --add-to-cut-stack          add a cell to the cut stack, print its id and exit
  --edit ADDRESS|ID           change this cell and exit
  --set-id ID                 the id a new cell wears
  --text TEXT                 the words of a new cell, or the new words of one being edited
  --mark MARK                 its mark; an empty value takes the mark away
  --collapsed true|false      whether its branch is folded
  --justify WIDTH             reflow its words to this width, the way ^J does

exporting a map:
  --export FORMAT             markdown, text, mermaid, or svg; the last is a picture of the map
  -o, --output PATH           where to write it; the map's own name with the format's ending
  --palette NAME              paper, coloured-paper, coloured-ink or ink; svg only, paper by itself
  --font NAME                 the face an svg is drawn in, by slug or by name; svg only
  --no-stack                  leave the cut stack out
  -f, --force                 write over a file that is already there
";

/// The manual, carried inside the binary: `--demo` opens the map it was written as, on a machine
/// with no package on disk and no network.
const MANUAL: &str = include_str!("../../../src/spoider/data/manual.spoider");

/// What the command line asked for.
enum Job {
    Open {
        path: Option<PathBuf>,
        at: Option<String>,
    },
    Print {
        path: PathBuf,
        at: Option<String>,
    },
    Render(PathBuf),
    /// One of the three edits a script makes without opening the editor.
    Edit {
        path: PathBuf,
        verb: Verb,
        where_: String,
        flags: Edits,
    },
    Export {
        path: PathBuf,
        format: String,
        out: Option<PathBuf>,
        with_stack: bool,
        force: bool,
        palette: Option<String>,
        font: Option<String>,
    },
    /// The manual, opened as a map of its own.
    Demo,
    /// The MIME type, the launcher and the icons, written where the desktop looks for them.
    InstallDesktop,
    Version,
    Help,
}

/// Say what this program will not do, the way the reference says it: `spoider: ERROR: …`, the
/// word red where a terminal can show it, and the colour dropped when stderr is not a terminal or
/// `NO_COLOR` is set. It is stderr that decides, not stdout: a refusal is read by the shell and by
/// a log.
fn refused(message: &str) {
    use std::io::IsTerminal;
    let red = io::stderr().is_terminal() && std::env::var_os("NO_COLOR").is_none();
    let word = if red {
        "\u{1b}[31mERROR\u{1b}[39m"
    } else {
        "ERROR"
    };
    eprintln!("spoider: {word}: {message}");
}

/// The same, spelled as the line of text that says it.
macro_rules! refuse {
    ($($arg:tt)*) => {
        refused(&format!($($arg)*))
    };
}

fn main() -> ExitCode {
    match parse(std::env::args().skip(1)) {
        Ok(Job::Demo) => open_demo(),
        Ok(Job::InstallDesktop) => ExitCode::from(u8::try_from(desktop::install()).unwrap_or(1)),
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
        Ok(Job::Edit {
            path,
            verb,
            where_,
            flags,
        }) => edit(&path, verb, &where_, &flags),
        Ok(Job::Export {
            path,
            format,
            out,
            with_stack,
            force,
            palette,
            font,
        }) => export(
            &path,
            &format,
            out.as_deref(),
            with_stack,
            force,
            palette,
            font,
        ),
        Ok(Job::Open { path, at }) => match path {
            Some(path) => open(path, at),
            None => open_new(at),
        },
        Err(problem) => {
            eprintln!("{USAGE}");
            refuse!("{problem}");
            ExitCode::from(2)
        }
    }
}

fn parse(peeking: impl Iterator<Item = String>) -> Result<Job, String> {
    let mut args = peeking.peekable();
    let mut path: Option<PathBuf> = None;
    let mut print = false;
    let mut at: Option<String> = None;
    let mut render = false;
    let mut format: Option<String> = None;
    let mut out: Option<PathBuf> = None;
    let mut with_stack = true;
    let mut force = false;
    let mut palette: Option<String> = None;
    let mut font: Option<String> = None;
    let mut demo = false;
    let mut install = false;
    let mut verb: Option<Verb> = None;
    let mut where_: Option<String> = None;
    let mut edits = Edits::default();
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
            "--demo" => demo = true,
            "--install-desktop" => install = true,
            // a bare flag asks which ones there are, so an empty name is the question
            "--palette" => palette = Some(take_name(&mut args)),
            "--font" => font = Some(take_name(&mut args)),
            "-f" | "--force" => force = true,
            "--add-child-to" => {
                verb = Some(Verb::AddChild);
                where_ = args.next();
            }
            "--add-to-cut-stack" => verb = Some(Verb::AddToStack),
            "--edit" => {
                verb = Some(Verb::Change);
                where_ = args.next();
            }
            "--set-id" => edits.set_id = args.next(),
            "--text" => edits.text = args.next(),
            "--mark" => edits.mark = args.next(),
            "--collapsed" => edits.collapsed = args.next(),
            "--justify" => edits.justify = args.next(),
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
    if install {
        // the registration is the whole command: the rest of the line is not looked at, as it is
        // not in the reference, where a flag that has no meaning here cannot stop the install
        return Ok(Job::InstallDesktop);
    }
    if demo {
        // the manual is a map like any other, so every other way of naming one is a mistake
        if path.is_some() || at.is_some() || print || format.is_some() || verb.is_some() {
            return Err("--demo opens the manual and nothing else: give it no map".to_owned());
        }
        if render {
            return Err("--demo opens the manual; --render draws a file".to_owned());
        }
        return Ok(Job::Demo);
    }
    // reading and editing need a file; opening does not, and a new buffer is what `spoider` with
    // no argument has always been
    if path.is_none() && (print || format.is_some() || verb.is_some()) {
        return Err("reading or editing a map needs one: spoider <map.spoider>".to_owned());
    }
    let Some(path) = path else {
        return Ok(Job::Open { path: None, at });
    };
    if print {
        return Ok(Job::Print { path, at });
    }
    if render {
        return Ok(Job::Render(path));
    }
    if let Some(verb) = verb {
        let Some(where_) = where_ else {
            if verb == Verb::AddToStack {
                return Ok(Job::Edit {
                    path,
                    verb,
                    where_: String::new(),
                    flags: edits,
                });
            }
            return Err("that verb wants an address".to_owned());
        };
        return Ok(Job::Edit {
            path,
            verb,
            where_,
            flags: edits,
        });
    }
    if let Some(format) = format {
        return Ok(Job::Export {
            path,
            format,
            out,
            with_stack,
            force,
            palette,
            font,
        });
    }
    Ok(Job::Open {
        path: Some(path),
        at,
    })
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
            refuse!("{error}");
            return ExitCode::from(1);
        }
    };
    let Some(view) = document.print_view(address.filter(|where_| !where_.trim().is_empty())) else {
        refuse!(
            "unknown cell; the map has no cell at {:?}",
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
            refuse!("{error}");
            ExitCode::from(1)
        }
    }
}

/// Write the map in one of the four formats: three documents, which need no font, and a drawing.
#[allow(clippy::too_many_arguments)]
fn export(
    path: &PathBuf,
    format: &str,
    out: Option<&std::path::Path>,
    with_stack: bool,
    force: bool,
    palette: Option<String>,
    font: Option<String>,
) -> ExitCode {
    let document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            refuse!("{error}");
            return ExitCode::from(1);
        }
    };
    let suffix = match format {
        "markdown" => "md",
        "text" => "txt",
        "mermaid" => "mmd",
        "svg" => "svg",
        other => {
            refuse!("{other} is not a format; markdown, text, mermaid or svg");
            return ExitCode::from(2);
        }
    };
    let target = out.map_or_else(|| path.with_extension(suffix), std::path::Path::to_path_buf);
    // A palette or a face is settled before the destination is: a person who misnamed one is
    // told about that, not about a file they were going to write next.
    let body = match format {
        "markdown" => spoider_core::export::markdown(&document, with_stack),
        "text" => spoider_core::export::plain(&document, with_stack),
        "mermaid" => spoider_core::export::mermaid(&document),
        _ => match drawing(&document, with_stack, palette, font) {
            Ok(body) => body,
            Err(said) => {
                refuse!("{said}");
                return ExitCode::from(2);
            }
        },
    };
    // a command that writes wherever it is pointed can write over the map it just read, or over a
    // person's notes, and the mistake would be silent
    if same_file(&target, path) {
        refuse!(
            "unusable destination; {} is the map itself: choose another name",
            target.to_string_lossy()
        );
        return ExitCode::from(2);
    }
    if target.is_dir() {
        refuse!(
            "unusable destination; {} is a directory: -o names the file to write, not the folder to put it in",
            target.to_string_lossy()
        );
        return ExitCode::from(2);
    }
    if target.exists() && !force {
        refuse!(
            "unusable destination; {} already exists: use --force to allow replacing it",
            target.to_string_lossy()
        );
        return ExitCode::from(2);
    }
    if let Some(folder) = target.parent() {
        if !folder.as_os_str().is_empty() && !folder.is_dir() {
            // the atomic writer would build the road; an export writes the file and no more
            refuse!("{}: no such file or directory", target.to_string_lossy());
            return ExitCode::from(1);
        }
    }
    match std::fs::write(&target, body) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            refuse!("{}: {error}", target.to_string_lossy());
            ExitCode::from(1)
        }
    }
}

/// The map as an SVG, in the palette and the face asked for.
///
/// A palette or a face that is not there is said and refused rather than quietly replaced: a person
/// who asked for one face and got another would rightly call that a bug.
fn drawing(
    document: &Document,
    with_stack: bool,
    palette: Option<String>,
    font: Option<String>,
) -> Result<String, String> {
    use spoider_core::palette;
    let known: Vec<&str> = palette::PALETTES.iter().map(|item| item.name).collect();
    let chosen = palette.unwrap_or_else(|| "paper".to_owned());
    if chosen.is_empty() {
        return Err(format!(
            "unknown palette; a --palette needs a name: there is {}",
            known.join(", ")
        ));
    }
    let Some(paper) = palette::palette_by_name(&chosen) else {
        return Err(format!(
            "unknown palette; no palette called {chosen}: there is {}",
            known.join(", ")
        ));
    };
    let face = match font {
        Some(name) if name.is_empty() => {
            return Err(format!(
                "unknown typeface; a --font needs a name: there is {}",
                palette::offered()
            ));
        }
        Some(name) => {
            let Some(found) = palette::font_by_name(&name) else {
                return Err(format!(
                    "unknown typeface; no typeface called {name}: there is {}",
                    palette::offered()
                ));
            };
            if !found.available() {
                return Err(format!(
                    "unusable typeface; {} is not here: there is {}",
                    found.label,
                    palette::offered()
                ));
            }
            if !found.is_truetype() {
                return Err(format!(
                    "unusable typeface; {} is not a TrueType face, so a viewer would draw nothing: there is {}",
                    found.label,
                    palette::offered()
                ));
            }
            found
        }
        // the face that ships with spoider, so the same map and palette make the same picture on a
        // machine with no fonts, a machine with a hundred, and the runner that has neither
        None => palette::bundled(),
    };
    let sheet = spoider_core::svg::compose(document, *paper, face, with_stack);
    Ok(spoider_core::svg::sheet(&sheet))
}

/// Whether two paths name the same file on disk.
fn same_file(left: &std::path::Path, right: &std::path::Path) -> bool {
    match (left.canonicalize(), right.canonicalize()) {
        (Ok(left), Ok(right)) => left == right,
        _ => left == right,
    }
}

/// The name after a flag, or an empty one when the next word is a flag or there is none: a bare
/// `--palette` is a question, not a typo, and `--palette --force` still keeps its `--force`.
fn take_name(args: &mut std::iter::Peekable<impl Iterator<Item = String>>) -> String {
    match args.peek() {
        Some(next) if !next.starts_with('-') => args.next().unwrap_or_default(),
        _ => String::new(),
    }
}

/// A width from the flags, clamped and checked the way `^J` clamps it.
fn justify_width(text: &str) -> Result<usize, String> {
    let width: i64 = text.trim().parse().map_err(|_| {
        format!("wrong value; --justify takes a width from 10 to 400, not {text:?}")
    })?;
    if !(10..=400).contains(&width) {
        return Err(format!(
            "wrong value; --justify takes a width from 10 to 400, not {width}"
        ));
    }
    Ok(width as usize)
}

/// `true`/`1` or `false`/`0`, the two ways the same switch is typed.
fn folded(text: &str) -> Result<bool, String> {
    match text.trim().to_lowercase().as_str() {
        "true" | "1" => Ok(true),
        "false" | "0" => Ok(false),
        _ => Err(format!(
            "wrong value; --collapsed takes true or false, not {text:?}"
        )),
    }
}

/// The words a cell should hold, reflowed when a width was asked for.
fn words(edits: &Edits, from: &str) -> Result<String, String> {
    let text = edits.text.as_deref().unwrap_or(from);
    match edits.justify.as_deref() {
        Some(width) => Ok(spoider_core::wrap::reflow(text, justify_width(width)?)),
        None => Ok(spoider_core::text::clean_text(text)),
    }
}

/// The three edits a script makes: the same flags, the same refusals, the same printed id.
fn edit(path: &PathBuf, verb: Verb, where_: &str, edits: &Edits) -> ExitCode {
    let mut document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            refuse!("{error}");
            return ExitCode::from(1);
        }
    };
    // an address names the cell; everything below writes by id
    let target = match verb {
        Verb::AddToStack => None,
        _ => match named(&document, where_) {
            Some(node) => Some(node.id.clone()),
            None => {
                refuse!("unknown cell; the map has no cell at {where_:?}");
                return ExitCode::from(2);
            }
        },
    };
    let id = match verb {
        Verb::AddChild | Verb::AddToStack => {
            let id = match edits.set_id.as_deref() {
                Some(wanted) => {
                    if wanted.trim().is_empty() || wanted.chars().any(char::is_whitespace) {
                        refuse!(
                            "wrong id; an id cannot be {wanted:?}: an id is at least one character and holds no spaces"
                        );
                        return ExitCode::from(2);
                    }
                    if document.holds_id(wanted) {
                        refuse!(
                            "duplicate id; the map already has a cell with id {wanted:?}: choose another value, or use --edit to change the cell that has it"
                        );
                        return ExitCode::from(2);
                    }
                    wanted.to_owned()
                }
                None => spoider_core::new_id(),
            };
            let text = match words(edits, "") {
                Ok(text) => text,
                Err(problem) => {
                    refuse!("{problem}");
                    return ExitCode::from(2);
                }
            };
            let folded = match edits.collapsed.as_deref().map(folded).transpose() {
                Ok(folded) => folded.unwrap_or(false),
                Err(problem) => {
                    refuse!("{problem}");
                    return ExitCode::from(2);
                }
            };
            let cell = Node {
                id: id.clone(),
                text,
                mark: edits.mark.clone().unwrap_or_default(),
                collapsed: folded,
                ..Node::default()
            };
            let placed = match verb {
                Verb::AddToStack => {
                    document.push_cut(vec![cell]);
                    true
                }
                _ => target
                    .as_deref()
                    .is_some_and(|parent| document.insert(parent, cell)),
            };
            if !placed {
                refuse!("unknown cell; the map has no cell at {where_:?}");
                return ExitCode::from(2);
            }
            id
        }
        Verb::Change => {
            let Some(id) = target.clone() else {
                refuse!("unknown cell; the map has no cell at {where_:?}");
                return ExitCode::from(2);
            };
            let Some(node) = find_in(&mut document, &id) else {
                return ExitCode::from(2);
            };
            if edits.text.is_some() || edits.justify.is_some() {
                match words(edits, &node.text) {
                    Ok(text) => node.text = text,
                    Err(problem) => {
                        refuse!("{problem}");
                        return ExitCode::from(2);
                    }
                }
            }
            if let Some(mark) = edits.mark.as_deref() {
                node.mark = mark.to_owned();
            }
            if let Some(flag) = edits.collapsed.as_deref() {
                match folded(flag) {
                    Ok(folded) => node.collapsed = folded,
                    Err(problem) => {
                        refuse!("{problem}");
                        return ExitCode::from(2);
                    }
                }
            }
            id
        }
    };
    if let Err(error) = document.save(path) {
        refuse!("{}: {error}", path.to_string_lossy());
        return ExitCode::from(1);
    }
    // the id says which cell changed, and a script that asked for an add needs it to name the cell
    // it just made
    println!("{id}");
    ExitCode::SUCCESS
}

/// A cell anywhere in the map or on its stack, for a change that has to write into it.
fn find_in<'a>(document: &'a mut Document, id: &str) -> Option<&'a mut Node> {
    fn walk<'a>(node: &'a mut Node, wanted: &str) -> Option<&'a mut Node> {
        if node.id == wanted {
            return Some(node);
        }
        for child in &mut node.children {
            if let Some(found) = walk(child, wanted) {
                return Some(found);
            }
        }
        None
    }
    if let Some(found) = walk(&mut document.root, id) {
        return Some(found);
    }
    for entry in &mut document.cut {
        if let Some(found) = walk(entry, id) {
            return Some(found);
        }
    }
    None
}

fn render(path: &PathBuf) -> ExitCode {
    let document = match Document::load(path) {
        Ok(document) => document,
        Err(error) => {
            refuse!("{error}");
            return ExitCode::from(1);
        }
    };
    match standalone(&Session::new(document), 80, 24) {
        Ok(text) => {
            println!("{text}");
            ExitCode::SUCCESS
        }
        Err(error) => {
            refuse!("{error}");
            ExitCode::from(1)
        }
    }
}

/// A buffer with no file: a root with a name, and `^S` asks where it goes.
fn open_new(at: Option<String>) -> ExitCode {
    let settings = config::load();
    let document = Document::empty_with(
        Node {
            id: spoider_core::new_id(),
            text: "Mind map".to_owned(),
            ..Node::default()
        },
        &settings.marks_default,
    );
    let _ = at;
    match run(Shell::new_buffer(Session::new(document))) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            refuse!("{error}");
            ExitCode::from(1)
        }
    }
}

/// The manual as a map, in a buffer with no file: an edit is the reader's, and `^S` asks where to
/// put it, as it does for a buffer that has never been written.
fn open_demo() -> ExitCode {
    let document = match Document::parse(MANUAL) {
        Ok(document) => document,
        Err(error) => {
            refuse!("the manual this build carries cannot be read: {error:?}");
            return ExitCode::from(1);
        }
    };
    match run(Shell::new_buffer(Session::new(document))) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            refuse!("{error}");
            ExitCode::from(1)
        }
    }
}

fn open(path: PathBuf, at: Option<String>) -> ExitCode {
    // the marks a file that records none of its own takes, which is the palette the settings name
    let settings = config::load();
    let document = match Document::load_with(&path, &settings.marks_default) {
        Ok(document) => document,
        Err(error) => {
            refuse!("{error}");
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
            refuse!("{error}");
            ExitCode::from(1)
        }
    }
}

/// The whole map as plain text, for a pipe: the same picture the terminal would get.
fn standalone(session: &Session, width: i32, height: i32) -> io::Result<String> {
    let (grid, camera) = draw::draw(session, width, height);
    Ok(paint::screen_text(&grid, camera, width, height))
}

/// What the settings say, handed to the shell that reads them.
fn apply(shell: &mut Shell, settings: &config::Settings) {
    // following the file implies writing back: a buffer that takes the file's changes and keeps its
    // own to itself is the fork that `hot_reload` exists to avoid
    shell.autosave = settings.autosave || settings.hot_reload;
    shell.hot_reload = settings.hot_reload;
    shell.justify_width = settings.justify_width;
    shell.hide_footer = settings.hide_footer;
    shell.blink_cursor = settings.blink_cursor;
    // a tab is measured wherever text is measured, so the stop is set here rather than passed
    // through the layout: the settings are read once, and the whole program agrees
    spoider_core::text::set_tab_width(settings.tab_width);
    shell.session.page_lines = settings.page_lines;
    // the file is read once here, so what it had to refuse is said once, as a line that stays
    shell.check_config(settings);
}

/// The first run: the settings file, and then the question about `.spoider`.
///
/// Both happen before the screen exists, in front of somebody who did not ask for a debugging
/// session, so the sentences are printed and the answers are read on the plain terminal. Nothing is
/// asked of a machine that has no terminal to ask, and nothing about the desktop on one whose
/// desktop would not read the files: the test is the tool, not the platform.
fn first_run(settings: &mut config::Settings) {
    use std::io::BufRead;
    if settings.desktop_asked || !desktop_available() || !at_a_terminal() {
        return;
    }
    let Some(path) = config::config_path() else {
        return;
    };
    settings_file(settings, &path);
    let (lines, any_present) = desktop::plan();
    println!();
    for line in &lines {
        println!("{line}");
    }
    // the word says which answer is being given: nothing there is an install, anything there is a
    // reinstall over what the machine already has
    let question = if any_present {
        "Reinstall? [y/N] "
    } else {
        "Install? [y/N] "
    };
    print!("{question}");
    let _ = io::stdout().flush();
    let mut answer = String::new();
    match io::stdin().lock().read_line(&mut answer) {
        Ok(0) | Err(_) => return, // nobody there to answer, and nothing recorded for a question unasked
        Ok(_) => {}
    }
    if matches!(answer.trim().to_lowercase().as_str(), "y" | "yes") {
        desktop::install();
    }
    // recorded either way: the question has been put, and asking it again every start is a
    // program that does not listen
    let _ = config::update(&path, &[("desktop_asked", "true")]);
    settings.desktop_asked = true;
}

/// The settings file, before the desktop files: written when missing, replaced only if asked.
///
/// Every sentence here is in the past tense and comes after the write it names.
fn settings_file(settings: &config::Settings, path: &std::path::Path) {
    use std::io::BufRead;
    if !path.exists() {
        match config::write(settings, path) {
            Ok(()) => println!("wrote {}", path.display()),
            Err(error) => println!("spoider: cannot write {}: {error}", path.display()),
        }
        return;
    }
    println!("{} already exists", path.display());
    print!("Replace it? [y/N] ");
    let _ = io::stdout().flush();
    let mut answer = String::new();
    if !matches!(io::stdin().lock().read_line(&mut answer), Ok(1..)) {
        return;
    }
    if !matches!(answer.trim().to_lowercase().as_str(), "y" | "yes") {
        return;
    }
    match config::write(settings, path) {
        Ok(()) => println!("wrote {}", path.display()),
        Err(error) => println!("spoider: cannot write {}: {error}", path.display()),
    }
}

/// Whether the desktop tools that would honour the registration are on this machine.
fn desktop_available() -> bool {
    std::env::var_os("PATH").is_some_and(|paths| {
        std::env::split_paths(&paths).any(|dir| dir.join("update-mime-database").is_file())
    })
}

/// Whether a person is there to answer a question.
fn at_a_terminal() -> bool {
    use std::io::IsTerminal;
    io::stdin().is_terminal()
}

fn run(mut shell: Shell) -> io::Result<()> {
    let mut settings = config::load();
    // a file written by an older build is brought to this shape before anything reads it, and the
    // sentence says so on the command line, where the reader is looking
    let mut migrated: Option<String> = None;
    if let Some(path) = settings.path.clone() {
        if let Ok(Some(migration)) = config::migrate(&path, &mut settings) {
            let said = migration.said();
            println!("spoider: {said}: {}", path.display());
            migrated = Some(said);
        }
    }
    first_run(&mut settings);
    apply(&mut shell, &settings);
    // a map's first reader clears the locks a crash left behind: the directory is the only thing
    // that grows without anybody asking, and this is the one moment nobody is looking at it
    if shell.named() {
        let _ = spoider_core::claims::sweep(&shell.path, spoider_core::claims::now());
    }
    if let Some(said) = migrated {
        // said here as well as on the command line: that line is gone once the screen takes the
        // terminal, and a file rewritten under the reader should not be silent
        shell.say(said, shell::Severity::Information, shell::NOTE);
    }
    let mut out = io::stdout();
    terminal::enable_raw_mode().map_err(|error| {
        io::Error::new(
            error.kind(),
            format!("a terminal is needed to open a map ({error}); --print and --render work without one"),
        )
    })?;
    execute!(out, terminal::EnterAlternateScreen, cursor::Hide)?;
    // Ask the terminal to say a modified key apart from a plain one. Without this, `shift+enter`
    // arrives as `enter` and finishes the cell instead of starting a line. A terminal that cannot
    // answer simply ignores the request.
    let enhanced = terminal::supports_keyboard_enhancement().unwrap_or(false);
    if enhanced {
        push_keys(&mut out)?;
    }
    let result = loop_there(&mut shell, &mut settings, &mut out, enhanced);
    if enhanced {
        pop_keys(&mut out)?;
    }
    execute!(out, cursor::Show, terminal::LeaveAlternateScreen)?;
    terminal::disable_raw_mode()?;
    result
}

/// Hand the terminal to the editor on the config file, and write the defaults first if there is no
/// file yet: a file that does not exist is not a thing an editor opens.
/// Ask the terminal to stop reporting keys the way this program asked for, and start again after.
///
/// The keyboard-enhancement protocol is a *mode of the terminal*, not of our screen: it stays on
/// while another program holds the terminal, and that program then receives `CSI u` sequences
/// where it wanted a plain arrow. `nano` calls them "Unknown sequence" and stops moving. So the
/// flags come out before the editor starts and go back in when it is done.
fn pop_keys(out: &mut impl Write) -> io::Result<()> {
    execute!(out, event::PopKeyboardEnhancementFlags)
}

fn push_keys(out: &mut impl Write) -> io::Result<()> {
    execute!(
        out,
        event::PushKeyboardEnhancementFlags(
            event::KeyboardEnhancementFlags::DISAMBIGUATE_ESCAPE_CODES
        )
    )
}

fn edit_config(
    settings: &config::Settings,
    enhanced: bool,
    out: &mut impl Write,
) -> io::Result<()> {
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
    // the terminal is handed over in the state a program started from a shell expects
    if enhanced {
        pop_keys(out)?;
    }
    execute!(out, cursor::Show)?;
    terminal::disable_raw_mode()?;
    execute!(out, terminal::LeaveAlternateScreen)?;
    let status = std::process::Command::new(&editor).arg(&path).status();
    execute!(out, terminal::EnterAlternateScreen, cursor::Hide)?;
    terminal::enable_raw_mode()?;
    if enhanced {
        push_keys(out)?;
    }
    out.flush()?;
    match status {
        Ok(_) => Ok(()),
        Err(error) => {
            refuse!("could not start {editor}: {error}");
            Ok(())
        }
    }
}

fn loop_there(
    shell: &mut Shell,
    settings: &mut config::Settings,
    out: &mut impl Write,
    enhanced: bool,
) -> io::Result<()> {
    let mut dirty = true;
    let mut before_lit = shell.caret_lit();
    loop {
        if dirty {
            shell.frame(out, terminal::size()?)?;
            dirty = false;
            before_lit = shell.caret_lit();
        }
        // A notice with a time on it and a caret that blinks are both deadlines the loop has to wake
        // for: without the first the line would stay until the next key, and a confirmation would
        // outlive the thing it confirmed; without the second the caret would sit solid until the
        // reader typed, which is not a blink at all.
        let mut wake = shell.notice_deadline();
        if let Some(tick) = shell.blink_deadline() {
            wake = Some(wake.map_or(tick, |until| until.min(tick)));
        }
        if let Some(tick) = shell.tick_deadline() {
            wake = Some(wake.map_or(tick, |until| until.min(tick)));
        }
        if let Some(until) = wake {
            let left = until.saturating_duration_since(std::time::Instant::now());
            if !event::poll(left)? {
                // the locks, the file being followed and the blink of a lock all run on their own
                // clocks: a tick is where the editor looks at what nobody told it about
                let mut redraw = shell.tick() | shell.expire_notice();
                // the blink is drawn from the clock, so a tick only matters if it turned the caret
                // over; without this the caret would be repainted ten times a second for nothing
                if shell.caret_lit() != before_lit {
                    redraw = true;
                }
                if redraw {
                    dirty = true;
                }
                continue;
            }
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
                        // reader edits files: the terminal is handed over and taken back, and the
                        // file is read again on the way in, because that is what was just edited
                        edit_config(settings, enhanced, out)?;
                        *settings = config::load();
                        apply(shell, settings);
                        shell.say("config reloaded", shell::Severity::Information, shell::NOTE);
                        dirty = true;
                    }
                    Outcome::Redraw => {
                        // autosave writes straight after the key that changed the map: a reader who
                        // turned it on asked not to think about saving any more
                        if shell.autosave && shell.session.dirty {
                            shell.autosave();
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

#[cfg(test)]
mod tests {
    use super::*;

    /// The keyboard-enhancement flags are a mode of the *terminal*, not of our screen: they stay on
    /// while another program holds it, and that program then gets `CSI u` where it wanted an arrow,
    /// which is how nano ends up saying "Unknown sequence" and refusing to move. So the pair below
    /// is what hands the terminal over and takes it back, and it is asserted on the bytes because
    /// the ordering is the whole point.
    #[test]
    fn the_editor_is_handed_a_plain_terminal() {
        let mut popped: Vec<u8> = Vec::new();
        pop_keys(&mut popped).unwrap();
        let mut pushed: Vec<u8> = Vec::new();
        push_keys(&mut pushed).unwrap();
        let popped = String::from_utf8_lossy(&popped).into_owned();
        let pushed = String::from_utf8_lossy(&pushed).into_owned();
        assert!(
            popped.starts_with("\u{1b}[<"),
            "the pop sequence: {popped:?}"
        );
        assert!(
            pushed.starts_with("\u{1b}[>"),
            "the push sequence: {pushed:?}"
        );
        assert_ne!(popped, pushed);
    }
}
