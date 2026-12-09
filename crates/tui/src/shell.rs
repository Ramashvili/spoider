//! The shell: a session, a file, and what the keys do to them.
//!
//! The loop is a key event and a redraw; everything a key *means* is here, so a script of keys can be
//! replayed with no terminal in the tree — which is what makes the shell comparable with the program
//! it replaces.

use std::path::{Path, PathBuf};

use spoider_session::Session;
use spoider_session::keys;

use crate::{chrome, draw, draw_panel, paint};

/// What a key press asked the shell to do next.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    Redraw,
    Quit,
    Nothing,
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

    /// What the map is, where the cursor is, and what is picked.
    #[must_use]
    pub fn properties(session: &Session, path: &Path) -> Self {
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
            ("line".to_owned(), format!("{}", line + 1)),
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
    #[must_use]
    pub fn settings(session: &Session) -> Self {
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
pub struct Prompt {
    pub kind: PromptKind,
    pub label: String,
    pub text: String,
}

#[derive(PartialEq, Eq, Clone, Copy)]
pub enum PromptKind {
    Search,
    Write,
    Marks,
    Quit,
}

impl Prompt {
    #[must_use]
    pub fn new(kind: PromptKind, label: &str, text: &str) -> Self {
        Self {
            kind,
            label: label.to_owned(),
            text: text.to_owned(),
        }
    }
}

/// The map, the file it came from, and whatever is open over it.
pub struct Shell {
    pub session: Session,
    pub path: PathBuf,
    pub prompt: Option<Prompt>,
    pub page: Option<Page>,
}

impl Shell {
    #[must_use]
    pub fn new(session: Session, path: PathBuf) -> Self {
        Self {
            session,
            path,
            prompt: None,
            page: None,
        }
    }

    /// One key, as the tables spell it: `ctrl+k`, `shift+down`, `enter`, `=`, `e`.
    ///
    /// `character` is the character the key types, when it types one.
    pub fn press(&mut self, chord: &str, character: Option<char>) -> Outcome {
        if self.page.is_some() {
            // any key closes a page: a reader who opened it to look should never be stuck in it
            self.page = None;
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
                self.session.set_query(&prompt.text);
                if self.session.enter_search() > 0 {
                    self.session.jump_to_match(1);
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
                    // escape leaves the innermost thing: a find running in the panel goes first, and
                    // only then does the panel itself close
                    if self.session.find_mode || !self.session.query.is_empty() {
                        self.session.leave_search();
                    } else {
                        self.session.close_stack();
                    }
                    return Outcome::Redraw;
                }
                Some(name @ ("go_left" | "go_right" | "go_up" | "go_down" | "delete" | "cut")) => {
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
                self.page = Some(Page::properties(&self.session, &self.path));
                true
            }
            Some("settings") => {
                self.page = Some(Page::settings(&self.session));
                true
            }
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
                let here = self.path.to_string_lossy().into_owned();
                self.prompt = Some(Prompt::new(PromptKind::Write, "Write to:", &here));
                true
            }
            Some("go_left") => self.session.go(-1, 0),
            Some("go_right") => self.session.go(1, 0),
            Some("go_up") => self.session.go(0, -1),
            Some("go_down") => self.session.go(0, 1),
            Some("extend_left") => self.session.extend(-1, 0),
            Some("extend_right") => self.session.extend(1, 0),
            Some("extend_prev") => self.session.extend(0, -1),
            Some("extend_next") => self.session.extend(0, 1),
            Some("clear_selection") => {
                // escaping leaves the innermost thing: the find first, then the picks
                if !self.session.query.is_empty() || self.session.find_mode {
                    self.session.leave_search();
                    true
                } else {
                    let mut place = self.session.places.clone();
                    let mut selection = self.session.selection.clone();
                    let left = spoider_session::place::leave_sub_state(&mut place, &mut selection);
                    self.session.places = place;
                    self.session.selection = selection;
                    left
                }
            }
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

    /// Write the map where the shell says it lives.
    pub fn save(&self) -> std::io::Result<()> {
        let text = self.session.document.to_json();
        std::fs::write(&self.path, text)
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
        chrome::top_bar(
            width,
            env!("CARGO_PKG_VERSION"),
            &self.path.to_string_lossy(),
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
                let page_rows = chrome::page(width, picture, &page.title, &page.lines);
                for (index, row) in page_rows.iter().enumerate() {
                    paint::paint_segments(out, row, 1 + u16::try_from(index).unwrap_or(0), width)?;
                }
                for index in page_rows.len()..usize::try_from(picture).unwrap_or(0) {
                    paint::paint_line(out, "", 1 + u16::try_from(index).unwrap_or(0), width, "")?;
                }
            }
            None => self.picture(out, width, picture)?,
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
