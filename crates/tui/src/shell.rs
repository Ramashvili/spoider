//! The shell: a session, a file, and what the keys do to them.
//!
//! The loop is a key event and a redraw; everything a key *means* is here, so a script of keys can be
//! replayed with no terminal in the tree — which is what makes the shell comparable with the program
//! it replaces.

use std::path::PathBuf;

use spoider_session::Session;
use spoider_session::keys;

use crate::{chrome, draw, draw_panel, paint};

/// What a key press asked the shell to do next.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Redraw,
    Quit,
    Nothing,
    /// Hand the terminal to the editor on the config file, then reload it.
    Config,
}

/// A page over the map: help, the file's properties, the settings.
pub struct Page {
    pub title: String,
    pub lines: Vec<(String, String)>,
}

impl Page {
    /// The keys that are live, as the help page lists them: one line per action, the chord first.
    #[must_use]
    pub fn help() -> Self {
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
}

/// A one-line prompt: a question on the bottom bar, with the answer typed into it.
pub struct Prompt {
    pub kind: PromptKind,
    pub label: String,
    pub text: String,
    /// True when the answer offered is already chosen, so the first key typed replaces it.
    pub preselect: bool,
}

#[derive(PartialEq, Eq, Clone, Copy)]
pub enum PromptKind {
    Search,
    Write,
    Marks,
    Quit,
    Justify,
}

impl Prompt {
    #[must_use]
    pub fn new(kind: PromptKind, label: &str, text: &str) -> Self {
        Self {
            kind,
            label: label.to_owned(),
            text: text.to_owned(),
            preselect: false,
        }
    }
}

/// The map, the file it came from, and whatever is open over it.
pub struct Shell {
    pub session: Session,
    /// Where the map lives; empty while it is a buffer with no file yet, which is what `spoider`
    /// with no argument opens.
    pub path: PathBuf,
    pub prompt: Option<Prompt>,
    pub page: Option<Page>,
    /// True while the file's properties are drawn over the top-left of the map.
    pub show_properties: bool,
    /// The width `^J` offers before the map has one of its own.
    pub justify_width: u32,
    /// Whether the settings asked for autosave: the properties box says so.
    pub autosave: bool,
    /// Where the help page is scrolled to, in rows from its top.
    pub page_top: usize,
}

impl Shell {
    /// A buffer with no file behind it: `spoider` with no argument.
    #[must_use]
    pub fn new_buffer(session: Session) -> Self {
        Self::new(session, PathBuf::new())
    }

    /// Whether this map has a file yet.
    #[must_use]
    pub fn named(&self) -> bool {
        !self.path.as_os_str().is_empty()
    }

    #[must_use]
    pub fn new(session: Session, path: PathBuf) -> Self {
        Self {
            session,
            path,
            prompt: None,
            page: None,
            show_properties: false,
            page_top: 0,
            justify_width: 40,
            autosave: false,
        }
    }

    /// One key, as the tables spell it: `ctrl+k`, `shift+down`, `enter`, `=`, `e`.
    ///
    /// `character` is the character the key types, when it types one.
    pub fn press(&mut self, chord: &str, character: Option<char>) -> Outcome {
        if self.page.is_some() {
            // the page scrolls like a pager; any other key closes it, so a reader who opened it to
            // look is never stuck in it
            match chord {
                "pagedown" | "ctrl+f" => self.page_top += 8,
                "pageup" => self.page_top = self.page_top.saturating_sub(8),
                "down" | "j" => self.page_top += 1,
                "up" | "k" => self.page_top = self.page_top.saturating_sub(1),
                "end" => self.page_top = usize::MAX,
                "home" => self.page_top = 0,
                _ => {
                    self.page = None;
                    self.page_top = 0;
                }
            }
            return Outcome::Redraw;
        }
        if self.prompt.is_some() {
            return self.answer(chord, character);
        }
        self.act(chord, character)
    }

    // -- prompts ---------------------------------------------------------------

    /// A key pressed while a prompt is open: the answer, the way out, or nothing.
    fn answer(&mut self, chord: &str, character: Option<char>) -> Outcome {
        let Some(mut prompt) = self.prompt.take() else {
            return Outcome::Nothing;
        };
        match chord {
            "escape" => {
                if prompt.kind == PromptKind::Search {
                    self.session.leave_search();
                }
            }
            "enter" => {
                let outcome = self.submit(&prompt);
                if prompt.kind == PromptKind::Quit {
                    return outcome;
                }
            }
            "backspace" => {
                prompt.preselect = false;
                prompt.text.pop();
                self.look(&prompt);
                self.prompt = Some(prompt);
            }
            "ctrl+u" => {
                prompt.text.clear();
                self.look(&prompt);
                self.prompt = Some(prompt);
            }
            _ => {
                if let Some(ch) = character {
                    // a yes/no question is answered by the key itself
                    if prompt.kind == PromptKind::Quit && matches!(ch, 'y' | 'n' | 'Y' | 'N') {
                        prompt.text = ch.to_string();
                        return self.submit(&prompt);
                    }
                    // the value offered was drawn selected: typing replaces it
                    if prompt.preselect {
                        prompt.text.clear();
                        prompt.preselect = false;
                    }
                    prompt.text.push(ch);
                    self.look(&prompt);
                }
                self.prompt = Some(prompt);
            }
        }
        Outcome::Redraw
    }

    /// A find narrows on every keystroke: the words typed so far are the words searched for, and
    /// the count in the bar follows them.
    fn look(&mut self, prompt: &Prompt) {
        if prompt.kind == PromptKind::Search {
            self.session.set_query(&prompt.text);
        }
    }

    /// The answer was given: do what the prompt was for.
    fn submit(&mut self, prompt: &Prompt) -> Outcome {
        match prompt.kind {
            PromptKind::Search => {
                let repeat = !self.session.matches.is_empty()
                    && prompt.text.eq_ignore_ascii_case(&self.session.last_query);
                self.session.last_query.clone_from(&prompt.text);
                self.session.set_query(&prompt.text);
                if self.session.enter_search() > 0 {
                    // a search the reader asked for again walks on; a new one may land on the cell
                    // the cursor is already on
                    if repeat {
                        self.session.jump_to_match(1);
                    } else {
                        self.session.find_matches();
                    }
                }
                Outcome::Redraw
            }
            PromptKind::Write => {
                let target = PathBuf::from(prompt.text.trim());
                if target.as_os_str().is_empty() {
                    return Outcome::Redraw;
                }
                self.path = target;
                if self.save().is_ok() {
                    self.session.mark_saved();
                }
                Outcome::Redraw
            }
            PromptKind::Marks => {
                let marks: Vec<String> =
                    prompt.text.split_whitespace().map(str::to_owned).collect();
                if marks.is_empty() {
                    return Outcome::Redraw;
                }
                self.session.document.marks = marks;
                Outcome::Redraw
            }
            PromptKind::Justify => {
                let width = prompt
                    .text
                    .trim()
                    .parse::<i64>()
                    .unwrap_or(i64::from(self.justify_width));
                self.session.justify(width);
                Outcome::Redraw
            }
            PromptKind::Quit => {
                if prompt.text.trim().eq_ignore_ascii_case("y") && self.save().is_ok() {
                    self.session.mark_saved();
                }
                Outcome::Quit
            }
        }
    }

    // -- the map's keys --------------------------------------------------------

    fn act(&mut self, chord: &str, character: Option<char>) -> Outcome {
        if self.session.editing.is_some() {
            return self.typing(chord, character);
        }
        let actions = keys::action_chords(&[], "command");
        let action = keys::action_for(&actions, chord);
        // while the panel is open the arrows, the deletion and the cut are the stack's, not the map's
        if self.session.panel_open() {
            match action.as_deref() {
                Some("toggle_stack") => {
                    self.session.close_stack();
                    return Outcome::Redraw;
                }
                Some("clear_selection") => {
                    // escape leaves the innermost thing first: a run or a set picked by hand, then a
                    // find, and only then the panel itself
                    if !self.session.leave_sub_state() {
                        self.session.close_stack();
                    }
                    return Outcome::Redraw;
                }
                Some(name) if PANEL_KEYS.contains(&name) => {
                    // the panel answers these itself, and a key it answers counts as taken even
                    // when it changed nothing; the rest fall through and act on the live document
                    let name = name.to_owned();
                    return if self.session.panel_action(&name) {
                        Outcome::Redraw
                    } else {
                        Outcome::Nothing
                    };
                }
                _ => {}
            }
        }
        let moved = match action.as_deref() {
            Some("quit" | "cancel") => {
                if self.session.dirty {
                    self.prompt = Some(Prompt::new(PromptKind::Quit, "save changes? y/n:", ""));
                    return Outcome::Redraw;
                }
                return Outcome::Quit;
            }
            Some("help") => {
                self.page = Some(Page::help());
                true
            }
            Some("toggle_properties") => {
                self.show_properties = !self.show_properties;
                true
            }
            Some("settings") => return Outcome::Config,
            Some("toggle_stack") => self.session.open_stack(),
            Some("search") => {
                self.prompt = Some(Prompt::new(PromptKind::Search, "Search:", ""));
                true
            }
            Some("next_match") => self.session.jump_to_match(1),
            Some("previous_match") => self.session.jump_to_match(-1),
            Some("mark") => self.session.cycle_mark(),
            Some("set_marks") => {
                let marks = self.session.document.marks.join(" ");
                self.prompt = Some(Prompt::new(PromptKind::Marks, "Marks:", &marks));
                true
            }
            Some("write") => {
                let here = if self.named() {
                    self.path.to_string_lossy().into_owned()
                } else {
                    String::new()
                };
                self.prompt = Some(Prompt::new(PromptKind::Write, "Write to:", &here));
                true
            }
            Some("justify") => {
                let width = self.session.document.justify.unwrap_or(self.justify_width);
                self.prompt = Some(Prompt::new(
                    PromptKind::Justify,
                    "Justify to width:",
                    &width.to_string(),
                ));
                self.prompt.as_mut().is_some_and(|prompt| {
                    prompt.preselect = true;
                    true
                })
            }
            Some("copy") => self.session.copy_cell_text(),
            Some("go_left") => self.session.go(-1, 0),
            Some("go_right") => self.session.go(1, 0),
            Some("go_up") => self.session.go(0, -1),
            Some("go_down") => self.session.go(0, 1),
            Some("extend_left") => self.session.extend(-1, 0),
            Some("extend_right") => self.session.extend(1, 0),
            Some("extend_prev") => self.session.extend(0, -1),
            Some("extend_next") => self.session.extend(0, 1),
            Some("clear_selection") => self.session.leave_sub_state(),
            Some("go_home") => self.session.go_home(),
            Some("go_end") => self.session.go_end(),
            Some("top_sibling") => self.session.go_sibling_edge(false),
            Some("bottom_sibling") => self.session.go_sibling_edge(true),
            Some("move_up") => self.session.reorder(-1),
            Some("move_down") => self.session.reorder(1),
            Some("cut") => self.session.cut(),
            Some("paste") => self.session.paste(),
            Some("fold") => self.session.toggle_fold(),
            Some("spacing_more") => self.session.adjust_spacing(1),
            Some("spacing_less") => self.session.adjust_spacing(-1),
            Some("layout") => self.session.cycle_layout(),
            Some("colours") => self.session.cycle_colours(),
            Some("add_child") => {
                let made = self.session.add_child();
                self.session.begin_edit_fresh(&made);
                true
            }
            Some("add_sibling") => match self.session.add_sibling() {
                Some(made) => {
                    self.session.begin_edit_fresh(&made);
                    true
                }
                None => false,
            },
            Some("edit") => self.session.begin_edit(),
            Some("delete") => self.session.delete(),
            Some("undo") => self.session.undo(),
            Some("redo") => self.session.redo(),
            Some("save") => {
                // a buffer with no file asks for one, the way nano does
                if !self.named() {
                    self.prompt = Some(Prompt::new(PromptKind::Write, "Write to:", ""));
                    return Outcome::Redraw;
                }
                let wrote = self.save().is_ok();
                if wrote {
                    self.session.mark_saved();
                }
                wrote
            }
            _ => {
                // `q` is the key a reader reaches for without being told, and it leaves the same way
                // the table's quit does
                if character == Some('q') {
                    if self.session.dirty {
                        self.prompt = Some(Prompt::new(PromptKind::Quit, "save changes? y/n:", ""));
                        return Outcome::Redraw;
                    }
                    return Outcome::Quit;
                }
                false
            }
        };
        if moved {
            Outcome::Redraw
        } else {
            Outcome::Nothing
        }
    }

    /// A key pressed while a cell is open: the cell's own keys, and nothing else.
    fn typing(&mut self, chord: &str, character: Option<char>) -> Outcome {
        let actions = keys::action_chords(&[], "input");
        match keys::action_for(&actions, chord) {
            Some(action) => {
                // a width is a question the shell asks, not something the cell can answer
                if action == "justify" {
                    let width = self.session.document.justify.unwrap_or(self.justify_width);
                    let mut prompt =
                        Prompt::new(PromptKind::Justify, "Justify to width:", &width.to_string());
                    prompt.preselect = true;
                    self.prompt = Some(prompt);
                    return Outcome::Redraw;
                }
                self.session.edit_action(&action);
                Outcome::Redraw
            }
            None => {
                if let Some(ch) = character {
                    if !chord.starts_with("ctrl+") && !chord.starts_with("alt+") {
                        self.session.type_char(ch);
                        return Outcome::Redraw;
                    }
                }
                Outcome::Nothing
            }
        }
    }

    // -- the file --------------------------------------------------------------

    /// Write the map where the shell says it lives, with the cursor where the reader left it.
    ///
    /// The file carries the cursor, so a map reopened puts the reader back: the live one, which is
    /// the panel's while the panel has the keys. A buffer with no file yet cannot be written, and
    /// says so rather than writing a file called nothing.
    pub fn save(&self) -> std::io::Result<()> {
        if !self.named() {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidInput,
                "this map has no file yet",
            ));
        }
        let mut document = self.session.document.clone();
        document.cursor = match self.session.panel.as_ref() {
            Some(panel) => panel.selection.selected.clone(),
            None => self.session.selection.selected.clone(),
        };
        std::fs::write(&self.path, document.to_json())
    }

    /// The keys that are live in the place the keys are, as one row or two.
    #[must_use]
    pub fn footer(&self, width: i32) -> Vec<chrome::Row> {
        let mode = if self.session.editing.is_some() {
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
        let pinned: Vec<(&str, &str)> = if self.session.dirty {
            vec![("ctrl+s", "save")]
        } else {
            Vec::new()
        };
        chrome::footer(width, &hints, &pinned)
    }

    /// The line above the map: what this is, where it is, and how much of it there is.
    #[must_use]
    pub fn top(&self, width: i32) -> String {
        let mut counts = vec![worded(self.session.document.count(), "cell")];
        if self.session.stack_depth() > 0 {
            counts.push(worded(self.session.stack_depth(), "cut"));
        }
        if self.session.selection.is_set() {
            counts.push(format!("{} picked", self.session.selection.picks.len()));
        }
        if !self.session.query.trim().is_empty() {
            counts.push(worded_as(self.session.matches.len(), "match", "matches"));
        }
        let where_ = if self.named() {
            self.path.to_string_lossy().into_owned()
        } else {
            "New Buffer".to_owned()
        };
        chrome::top_bar(
            width,
            env!("CARGO_PKG_VERSION"),
            &where_,
            &counts,
            self.session.dirty,
        )
    }

    /// The picture, the panel beside it and the bars, at the size the terminal gave.
    pub fn frame(&self, out: &mut impl std::io::Write, size: (u16, u16)) -> std::io::Result<()> {
        let width = i32::from(size.0.max(1));
        let height = size.1.max(3);
        let mut rows = self.footer(width);
        if self.prompt.is_some() {
            rows.pop();
        }
        let bars = u16::try_from(rows.len()).unwrap_or(1) + 1;
        let picture = i32::from(height.max(bars + 1) - bars);
        match self.page.as_ref() {
            Some(page) => {
                let top = self.page_top.min(page.lines.len().saturating_sub(1));
                let shown: Vec<(String, String)> = page.lines[top..].to_vec();
                let page_rows = chrome::page(width, picture, &page.title, &shown);
                for (index, row) in page_rows.iter().enumerate() {
                    paint::paint_segments(out, row, 1 + u16::try_from(index).unwrap_or(0), width)?;
                }
                for index in page_rows.len()..usize::try_from(picture).unwrap_or(0) {
                    paint::paint_line(out, "", 1 + u16::try_from(index).unwrap_or(0), width, "")?;
                }
            }
            None => self.picture(out, width, picture)?,
        }
        if self.show_properties && self.page.is_none() {
            // the one thing in the program that floats: a panel that pushed the cells around would
            // cost the space it exists to describe
            let sections =
                spoider_session::properties::sections(&self.session, &self.path, self.autosave);
            let body = spoider_session::properties::lines(&sections);
            paint::paint_box(out, &body, width, picture, "bright_black")?;
        }
        paint::paint_line(out, &self.top(width), 0, width, "")?;
        let first = height.saturating_sub(u16::try_from(rows.len()).unwrap_or(1));
        for (index, row) in rows.iter().enumerate() {
            paint::paint_segments(out, row, first + u16::try_from(index).unwrap_or(0), width)?;
        }
        if let Some(prompt) = self.prompt.as_ref() {
            let mut row: chrome::Row =
                vec![(format!(" {} ", prompt.label), chrome::CAP_STYLE.to_owned())];
            if prompt.text.is_empty() {
                row.push((" ".to_owned(), "reverse".to_owned()));
            } else {
                row.push((prompt.text.clone(), String::new()));
                row.push((" ".to_owned(), "reverse".to_owned()));
            }
            paint::paint_segments(out, &row, height - 1, width)?;
        }
        Ok(())
    }

    fn picture(
        &self,
        out: &mut impl std::io::Write,
        width: i32,
        height: i32,
    ) -> std::io::Result<()> {
        let panel_width = self
            .session
            .panel
            .as_ref()
            .map_or(0, |panel| draw::stack_column(panel.layout().width, width));
        if panel_width <= 0 {
            let (grid, camera) = crate::draw::draw(&self.session, width, height);
            return paint::paint(out, &grid, camera, width, height, 1);
        }
        let Some((panel_grid, panel_camera)) = draw_panel(&self.session, panel_width - 1, height)
        else {
            let (grid, camera) = crate::draw::draw(&self.session, width, height);
            return paint::paint(out, &grid, camera, width, height, 1);
        };
        // the map keeps the rest of the columns: the panel is a look at the stack, and the map it was
        // cut from is still the thing being worked on
        let wall = (width - panel_width - 1).max(1);
        let (grid, camera) = crate::draw::draw(&self.session, wall, height);
        paint::paint_region(out, &grid, camera, 0, wall, 1, height)?;
        let seam: chrome::Row = vec![("│".to_owned(), "dim".to_owned())];
        for row in 0..height {
            let y = u16::try_from(1 + row).unwrap_or(1);
            paint::paint_at(out, &seam, u16::try_from(wall).unwrap_or(0), y, 1)?;
        }
        let title_text = "LIFO cut/paste stack";
        let pad =
            usize::try_from(panel_width - i32::try_from(title_text.chars().count()).unwrap_or(0))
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
}

/// The keys the panel answers itself, exactly as the reference's stack handler does. Everything else
/// means the same thing it means on the map, and acts on the document that has the keys.
const PANEL_KEYS: &[&str] = &[
    "go_left",
    "go_right",
    "go_up",
    "go_down",
    "go_home",
    "go_end",
    "top_sibling",
    "bottom_sibling",
    "extend_prev",
    "extend_next",
    "mark",
    "fold",
    "cut",
    "paste",
    "delete",
    "move_up",
    "move_down",
    "edit",
    "undo",
    "redo",
];

/// `1 cell`, `2 cells`: a count that reads "1 cells" reads like a bug.
#[must_use]
pub fn worded(number: usize, word: &str) -> String {
    worded_as(number, word, &format!("{word}s"))
}

/// The same, for the words that do not take a plain `s`: one match, five matches.
#[must_use]
pub fn worded_as(number: usize, one: &str, many: &str) -> String {
    if number == 1 {
        format!("{number} {one}")
    } else {
        format!("{number} {many}")
    }
}
