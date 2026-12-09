//! The map, on a terminal.

use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use crossterm::event::{self, Event, KeyCode, KeyEvent, KeyEventKind, KeyModifiers};
use crossterm::{cursor, execute, terminal};

use spoider_core::Document;
use spoider_session::Session;
use spoider_session::keys;
use spoider_tui::{chord_of, chrome, config, draw, draw_panel, paint};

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
        return match standalone(&mut session, 80, 24) {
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
    let settings = config::load();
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
    let result = loop_there(session, path, &settings, &mut out);
    if enhanced {
        execute!(out, event::PopKeyboardEnhancementFlags)?;
    }
    execute!(out, cursor::Show, terminal::LeaveAlternateScreen)?;
    terminal::disable_raw_mode()?;
    result
}

/// What a key press asked the loop to do next.
enum Act {
    Redraw,
    Quit,
    Nothing,
}

/// The whole screen, once, at the size it was asked for.
fn frame(
    session: &Session,
    path: &Path,
    prompt: Option<&Prompt>,
    page: Option<&Page>,
    out: &mut impl Write,
    size: (u16, u16),
) -> io::Result<()> {
    let width = i32::from(size.0.max(1));
    let height = size.1.max(3);
    // the bar is built first: it decides how many rows it needs, and the picture gives them up
    let mut rows = footer_bar(session, width);
    if prompt.is_some() {
        rows.pop();
    }
    let bars = u16::try_from(rows.len()).unwrap_or(1) + 1;
    let picture = i32::from(height.max(bars + 1) - bars);
    match page {
        Some(page) => {
            let rows = chrome::page(width, picture, &page.title, &page.lines);
            for (index, row) in rows.iter().enumerate() {
                paint::paint_segments(out, row, 1 + u16::try_from(index).unwrap_or(0), width)?;
            }
            // the rows the page did not reach are cleared, so the map is not read through it
            for index in rows.len()..usize::try_from(picture).unwrap_or(0) {
                paint::paint_line(out, "", 1 + u16::try_from(index).unwrap_or(0), width, "")?;
            }
        }
        None => picture_of(session, out, width, picture)?,
    }
    top_bar(session, path, width, out)?;
    let first = height.saturating_sub(u16::try_from(rows.len()).unwrap_or(1));
    for (index, row) in rows.iter().enumerate() {
        paint::paint_segments(out, row, first + u16::try_from(index).unwrap_or(0), width)?;
    }
    if let Some(prompt) = prompt {
        prompt_line(prompt, out, height - 1, width)?;
    }
    Ok(())
}

fn loop_there(
    session: &mut Session,
    mut path: PathBuf,
    settings: &config::Settings,
    out: &mut impl Write,
) -> io::Result<()> {
    let mut prompt: Option<Prompt> = None;
    let mut page: Option<Page> = None;
    let mut dirty = true;
    loop {
        if dirty {
            frame(
                session,
                &path,
                prompt.as_ref(),
                page.as_ref(),
                out,
                terminal::size()?,
            )?;
            dirty = false;
        }
        match event::read()? {
            Event::Resize(_, _) => dirty = true,
            Event::Key(key) => {
                if key.kind != KeyEventKind::Press {
                    continue;
                }
                let outcome = if page.is_some() {
                    // any key closes a page: a reader who opened it to look at something should
                    // never be stuck in it
                    page = None;
                    Act::Redraw
                } else if prompt.is_some() {
                    answer(session, &mut path, &mut prompt, key)
                } else {
                    act(session, &mut path, key, &mut prompt, &mut page)
                };
                match outcome {
                    Act::Quit => return Ok(()),
                    Act::Redraw => {
                        // autosave writes straight after the key that changed the map: a reader who
                        // turned it on asked not to think about saving any more
                        if settings.autosave && session.dirty && save(session, &path).is_ok() {
                            session.mark_saved();
                        }
                        dirty = true;
                    }
                    Act::Nothing => {}
                }
            }
            _ => {}
        }
    }
}

/// The map, or the map and the stack beside it when the panel is open.
fn picture_of(session: &Session, out: &mut impl Write, width: i32, height: i32) -> io::Result<()> {
    let panel_width = session
        .panel
        .as_ref()
        .map_or(0, |panel| draw::stack_column(panel.layout().width, width));
    if panel_width <= 0 {
        let (grid, camera) = draw(session, width, height);
        return paint::paint(out, &grid, camera, width, height, 1);
    }
    let Some((panel_grid, panel_camera)) = draw_panel(session, panel_width - 1, height) else {
        let (grid, camera) = draw(session, width, height);
        return paint::paint(out, &grid, camera, width, height, 1);
    };
    // the map keeps the rest of the columns: the panel is a look at the stack, and the map it was cut
    // from is still the thing being worked on
    let wall = width - panel_width - 1;
    let (grid, camera) = draw(session, wall.max(1), height);
    paint::paint_region(out, &grid, camera, 0, wall.max(1), 1, height)?;
    let seam: chrome::Row = vec![("│".to_owned(), "dim".to_owned())];
    for row in 0..height {
        let y = u16::try_from(1 + row).unwrap_or(1);
        paint::paint_at(out, &seam, u16::try_from(wall).unwrap_or(0), y, 1)?;
    }
    // the title row is padded to the panel's width: nothing painted there is cleared by the columns
    // under it, so a shorter title would leave the last frame's words beside it
    let title_text = "LIFO cut/paste stack";
    let pad = usize::try_from(panel_width - i32::try_from(title_text.chars().count()).unwrap_or(0))
        .unwrap_or(0);
    let title: chrome::Row = vec![
        (title_text.to_owned(), "dim".to_owned()),
        (" ".repeat(pad), String::new()),
    ];
    paint::paint_at(
        out,
        &title,
        u16::try_from(wall + 1).unwrap_or(0),
        1,
        panel_width,
    )?;
    paint::paint_region(
        out,
        &panel_grid,
        panel_camera,
        u16::try_from(wall + 1).unwrap_or(0),
        panel_width,
        2,
        height - 1,
    )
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
    let pinned: Vec<(&str, &str)> = if session.dirty {
        vec![("ctrl+s", "save")]
    } else {
        Vec::new()
    };
    chrome::footer(width, &hints, &pinned)
}

/// The line above the map: what this is, where it is, and how much of it there is.
fn top_bar(session: &Session, path: &Path, width: i32, out: &mut impl Write) -> io::Result<()> {
    let mut counts = vec![worded(session.document.count(), "cell")];
    if session.stack_depth() > 0 {
        counts.push(worded(session.stack_depth(), "cut"));
    }
    if session.selection.is_set() {
        counts.push(format!("{} picked", session.selection.picks.len()));
    }
    if !session.query.trim().is_empty() {
        counts.push(format!(
            "{} {}",
            session.matches.len(),
            if session.matches.len() == 1 {
                "match"
            } else {
                "matches"
            }
        ));
    }
    let location = path.to_string_lossy().into_owned();
    let line = chrome::top_bar(
        width,
        env!("CARGO_PKG_VERSION"),
        &location,
        &counts,
        session.dirty,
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

// -- prompts -------------------------------------------------------------------

/// A page over the map: help, the file's properties, the settings, or the cut stack.
struct Page {
    title: String,
    lines: Vec<(String, String)>,
}

impl Page {
    /// The keys that are live, as the help page lists them: one line per action, the chord first.
    fn help() -> Self {
        let mut lines = Vec::new();
        lines.push(("keys".to_owned(), "the map".to_owned()));
        let chords = keys::action_chords(&[], "command");
        for binding in keys::COMMAND {
            if !binding.show {
                continue;
            }
            if let Some(first) = chords.get(binding.action).and_then(|listed| listed.first()) {
                lines.push((chrome::key_cap(first), binding.label.to_owned()));
            }
        }
        lines.push((String::new(), String::new()));
        lines.push(("typing".to_owned(), "a cell".to_owned()));
        let typing = keys::action_chords(&[], "input");
        for binding in keys::INPUT {
            if !binding.show {
                continue;
            }
            if let Some(first) = typing.get(binding.action).and_then(|listed| listed.first()) {
                lines.push((chrome::key_cap(first), binding.label.to_owned()));
            }
        }
        lines.push((String::new(), String::new()));
        lines.push(("any key".to_owned(), "closes this page".to_owned()));
        Self {
            title: "help".to_owned(),
            lines,
        }
    }

    /// What the map is, where the cursor is, and what is picked.
    fn properties(session: &Session, path: &Path) -> Self {
        let node = session.document.find(&session.selection.selected);
        let line = node.map_or(0, |node| node.text.matches('\n').count());
        let shape = format!("{:?}", session.document.layout).to_lowercase();
        let colours = match session.document.colours {
            spoider_core::Colours::Depth => "depth",
            spoider_core::Colours::Family => "family",
        };
        let lines = vec![
            ("file".to_owned(), path.to_string_lossy().into_owned()),
            ("cells".to_owned(), worded(session.document.count(), "cell")),
            ("cursor".to_owned(), session.selection.selected.clone()),
            (
                "line".to_owned(),
                format!("{} ({} lines)", line + 1, line + 1),
            ),
            ("place".to_owned(), session.places.words(&session.selection)),
            (
                "picked".to_owned(),
                if session.selection.is_set() {
                    worded(session.selection.picks.len(), "cell")
                } else {
                    "-".to_owned()
                },
            ),
            ("spacing".to_owned(), session.document.spacing.to_string()),
            ("shape".to_owned(), shape),
            ("colours".to_owned(), colours.to_owned()),
            (
                "marks".to_owned(),
                worded(session.document.marks.len(), "mark"),
            ),
            ("stack".to_owned(), worded(session.stack_depth(), "cut")),
            (
                "matches".to_owned(),
                if session.query.is_empty() {
                    "-".to_owned()
                } else {
                    format!("{} for {:?}", session.matches.len(), session.query)
                },
            ),
            (
                "saved".to_owned(),
                if session.dirty { "no" } else { "yes" }.to_owned(),
            ),
            (String::new(), String::new()),
            ("any key".to_owned(), "closes this page".to_owned()),
        ];
        Self {
            title: "properties".to_owned(),
            lines,
        }
    }

    /// The settings that change the drawing, with the key that changes each.
    fn settings(session: &Session) -> Self {
        let shape = format!("{:?}", session.document.layout).to_lowercase();
        let colours = match session.document.colours {
            spoider_core::Colours::Depth => "by depth",
            spoider_core::Colours::Family => "by family",
        };
        let lines = vec![
            (
                "=  -".to_owned(),
                format!("spacing  ({})", session.document.spacing),
            ),
            ("^L".to_owned(), format!("shape  ({shape})")),
            ("c".to_owned(), format!("colours  ({colours})")),
            ("^W".to_owned(), "the marks a cell may wear".to_owned()),
            (String::new(), String::new()),
            ("any key".to_owned(), "closes this page".to_owned()),
        ];
        Self {
            title: "settings".to_owned(),
            lines,
        }
    }
}

/// A one-line prompt: a question on the bottom bar, with the answer typed into it.
struct Prompt {
    kind: PromptKind,
    label: String,
    text: String,
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum PromptKind {
    Search,
    Write,
    Marks,
    Quit,
}

impl Prompt {
    fn new(kind: PromptKind, label: &str, text: &str) -> Self {
        Self {
            kind,
            label: label.to_owned(),
            text: text.to_owned(),
        }
    }
}

/// The prompt, as a line with the answer and a caret after it.
fn prompt_line(prompt: &Prompt, out: &mut impl Write, y: u16, width: i32) -> io::Result<()> {
    let mut row: chrome::Row = vec![(format!(" {} ", prompt.label), chrome::CAP_STYLE.to_owned())];
    if prompt.text.is_empty() {
        row.push((" ".to_owned(), "reverse".to_owned()));
    } else {
        row.push((prompt.text.clone(), String::new()));
        row.push((" ".to_owned(), "reverse".to_owned()));
    }
    paint::paint_segments(out, &row, y, width)
}

/// A key pressed while a prompt is open: the answer, the way out, or nothing.
///
/// The prompt is taken out of its slot for the length of the call, so an answer that ends it leaves
/// the slot empty and one that does not puts it back. A find filters as it is typed, which is what
/// makes the matches count move while the word is still being spelled.
fn answer(
    session: &mut Session,
    path: &mut PathBuf,
    slot: &mut Option<Prompt>,
    key: KeyEvent,
) -> Act {
    let Some(mut prompt) = slot.take() else {
        return Act::Nothing;
    };
    match key.code {
        KeyCode::Esc => {
            if prompt.kind == PromptKind::Search {
                session.set_query("");
            }
        }
        KeyCode::Enter => {
            let outcome = submit(session, path, &prompt);
            if prompt.kind == PromptKind::Quit {
                return outcome;
            }
        }
        KeyCode::Backspace => {
            prompt.text.pop();
            look(session, &prompt);
            *slot = Some(prompt);
        }
        KeyCode::Char('u') if key.modifiers.contains(KeyModifiers::CONTROL) => {
            prompt.text.clear();
            look(session, &prompt);
            *slot = Some(prompt);
        }
        // a yes/no question is answered by the key itself: there is nothing to type into it
        KeyCode::Char(ch)
            if prompt.kind == PromptKind::Quit && matches!(ch, 'y' | 'n' | 'Y' | 'N') =>
        {
            prompt.text = ch.to_string();
            return submit(session, path, &prompt);
        }
        KeyCode::Char(ch) if !key.modifiers.contains(KeyModifiers::CONTROL) => {
            prompt.text.push(ch);
            look(session, &prompt);
            *slot = Some(prompt);
        }
        _ => *slot = Some(prompt),
    }
    Act::Redraw
}

/// A find looks for the words typed so far, on every keystroke.
fn look(session: &mut Session, prompt: &Prompt) {
    if prompt.kind == PromptKind::Search {
        session.set_query(&prompt.text);
    }
}

/// The answer was given: do what the prompt was for.
fn submit(session: &mut Session, path: &mut PathBuf, prompt: &Prompt) -> Act {
    match prompt.kind {
        PromptKind::Search => {
            let found = session.set_query(&prompt.text);
            if found > 0 {
                session.jump_to_match(1);
            }
            Act::Redraw
        }
        PromptKind::Write => {
            let target = PathBuf::from(prompt.text.trim());
            if target.as_os_str().is_empty() {
                return Act::Redraw;
            }
            *path = target;
            if save(session, path).is_ok() {
                session.mark_saved();
            }
            Act::Redraw
        }
        PromptKind::Marks => {
            let marks: Vec<String> = prompt.text.split_whitespace().map(str::to_owned).collect();
            if marks.is_empty() {
                return Act::Redraw;
            }
            session.document.marks = marks;
            Act::Redraw
        }
        PromptKind::Quit => {
            if prompt.text.trim().eq_ignore_ascii_case("y") && save(session, path).is_ok() {
                session.mark_saved();
            }
            Act::Quit
        }
    }
}

// -- keys ----------------------------------------------------------------------

// the path is a `PathBuf` rather than a `Path` because one prompt writes the map somewhere else,
// and a shell that cannot name its file cannot answer "save as"
#[allow(clippy::ptr_arg)]
fn act(
    session: &mut Session,
    path: &mut PathBuf,
    key: KeyEvent,
    prompt: &mut Option<Prompt>,
    page: &mut Option<Page>,
) -> Act {
    let chord = chord_of(key);
    if session.editing.is_some() {
        return typing(session, key, &chord);
    }
    let actions = keys::action_chords(&[], "command");
    let action = keys::action_for(&actions, &chord);
    // while the panel is open the arrows, the deletion and the cut are the stack's, not the map's
    if session.panel_open() {
        match action.as_deref() {
            Some("toggle_stack") | Some("clear_selection") => {
                session.close_stack();
                return Act::Redraw;
            }
            Some(name @ ("go_left" | "go_right" | "go_up" | "go_down" | "delete" | "cut")) => {
                let name = name.to_owned();
                return if session.panel_action(&name) {
                    Act::Redraw
                } else {
                    Act::Nothing
                };
            }
            _ => {}
        }
    }
    let moved = match action.as_deref() {
        Some("quit") | Some("cancel") => {
            if session.dirty {
                *prompt = Some(Prompt::new(PromptKind::Quit, "save changes? y/n:", ""));
                return Act::Redraw;
            }
            return Act::Quit;
        }
        Some("help") => {
            *page = Some(Page::help());
            true
        }
        Some("toggle_properties") => {
            *page = Some(Page::properties(session, path));
            true
        }
        Some("settings") => {
            *page = Some(Page::settings(session));
            true
        }
        Some("toggle_stack") => session.open_stack(),
        Some("search") => {
            *prompt = Some(Prompt::new(PromptKind::Search, "Search:", ""));
            true
        }
        Some("next_match") => session.jump_to_match(1),
        Some("previous_match") => session.jump_to_match(-1),
        Some("mark") => session.cycle_mark(),
        Some("set_marks") => {
            let marks = session.document.marks.join(" ");
            *prompt = Some(Prompt::new(PromptKind::Marks, "Marks:", &marks));
            true
        }
        Some("write") => {
            let here = path.to_string_lossy().into_owned();
            *prompt = Some(Prompt::new(PromptKind::Write, "Write to:", &here));
            true
        }
        Some("go_left") => session.go(-1, 0),
        Some("go_right") => session.go(1, 0),
        Some("go_up") => session.go(0, -1),
        Some("go_down") => session.go(0, 1),
        Some("extend_left") => session.extend(-1, 0),
        Some("extend_right") => session.extend(1, 0),
        Some("extend_prev") => session.extend(0, -1),
        Some("extend_next") => session.extend(0, 1),
        Some("clear_selection") => {
            // escaping leaves the innermost thing: the find first, then the picks
            if !session.query.is_empty() {
                session.set_query("");
                true
            } else {
                spare::leave(session)
            }
        }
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
        Some("save") => {
            let wrote = save(session, path).is_ok();
            if wrote {
                session.mark_saved();
            }
            wrote
        }
        _ => {
            // `q` is the key a reader reaches for without being told, and it leaves the same way
            // the table's quit does: a map with changes nobody saved asks first
            if key.code == KeyCode::Char('q') {
                if session.dirty {
                    *prompt = Some(Prompt::new(PromptKind::Quit, "save changes? y/n:", ""));
                    return Act::Redraw;
                }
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
