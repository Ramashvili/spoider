//! The text inside a cell being renamed: lines, a caret, a selection, overwrite.
//!
//! Deliberately small and text-only. It knows nothing about cells, keys or the screen: a shell hands
//! it characters and commands, and it says what the text looks like now. That keeps the awkward
//! parts — line joins, word boundaries, a caret that keeps its column through short lines — in one
//! place, where they can be tested with no terminal in the tree.
//!
//! Positions are plain indices in characters, so a newline is one character like any other and a
//! selection is a pair of them. Cells, not bytes: the text a reader sees is the text the caret moves
//! through.

use spoider_core::text::{tab_width, text_width, text_width_at};

/// How much text a cell may hold, which the document's loader refuses beyond.
pub const MAX_CELL_CHARS: usize = 10_000;

/// How many undo steps a buffer keeps.
///
/// Every step holds a full copy of the text, so a cell at its cap costs about 10 KB per step: two
/// hundred of them is 2 MB, which is the difference between an editor and a leak.
pub const MAX_UNDO: usize = 200;

/// One step of the fine history: the text as it was, and where the caret stood.
pub type Fine = (Vec<char>, usize);

/// Where a word ends, for a jump as well as for a deletion: a space, a mark of punctuation, or a sign
/// a line of code leans on. Anything else is part of the word, which is what a person means by
/// "word" either way round: `don't` is two words, and `welcome.` is one word and a full stop.
const BREAK: &[char] = &[
    ' ', '\t', '\n', '.', ',', ';', ':', '!', '?', '(', ')', '[', ']', '{', '}', '<', '>', '"',
    '\'', '`', '/', '\\', '|', '-', '—', '…', '_', '=', '+', '*', '&', '%', '$', '@', '~', '^',
    '#',
];

fn is_word_char(ch: char) -> bool {
    !BREAK.contains(&ch)
}

/// How many lines a page key moves before the settings file says otherwise.
///
/// A cell does not know the screen it is drawn on, so this is a fixed, comfortable jump rather than
/// a measured one.
pub const PAGE_LINES: usize = 10;

#[derive(Debug, Clone)]
pub struct Buffer {
    pub chars: Vec<char>,
    /// Where the caret stands, as an index into `chars`.
    pub caret: usize,
    /// Where a run started, when one is being drawn.
    pub anchor: Option<usize>,
    /// Whether a letter replaces the one under the caret, as the Insert key says.
    pub overwrite: bool,
    /// The column up and down try to keep, so a run of vertical moves through short lines does not
    /// drift left.
    pub goal: Option<usize>,
    /// How much text a cell may hold.
    pub limit: usize,
    /// True when the last insert dropped text because the cell was full.
    pub clipped: bool,
    /// How many lines `PgUp` and `PgDn` move, which the settings file names.
    pub page_lines: usize,
    undo: Vec<Fine>,
    redo: Vec<Fine>,
    run: Option<&'static str>,
}

impl Buffer {
    /// Open a cell's text with the caret at its end, where a visit starts.
    #[must_use]
    pub fn new(text: &str) -> Self {
        let chars: Vec<char> = text.chars().collect();
        let caret = chars.len();
        Self {
            chars,
            caret,
            anchor: None,
            overwrite: false,
            goal: None,
            limit: MAX_CELL_CHARS,
            clipped: false,
            page_lines: PAGE_LINES,
            undo: Vec::new(),
            redo: Vec::new(),
            run: None,
        }
    }

    /// What the text says now.
    #[must_use]
    pub fn text(&self) -> String {
        self.chars.iter().collect()
    }

    /// Every line, as the text splits them.
    #[must_use]
    pub fn lines(&self) -> Vec<String> {
        self.text().split('\n').map(str::to_owned).collect()
    }

    // -- geometry --------------------------------------------------------------

    /// The start and end of the line holding an index, the end excluding the newline.
    #[must_use]
    pub fn line_bounds(&self, index: usize) -> (usize, usize) {
        let start = self.chars[..index]
            .iter()
            .rposition(|ch| *ch == '\n')
            .map_or(0, |at| at + 1);
        let end = self.chars[index..]
            .iter()
            .position(|ch| *ch == '\n')
            .map_or(self.chars.len(), |at| index + at);
        (start, end)
    }

    /// Which line the caret is on, counted from zero.
    #[must_use]
    pub fn line_number(&self) -> usize {
        self.chars[..self.caret]
            .iter()
            .filter(|ch| **ch == '\n')
            .count()
    }

    /// How far into its line the caret sits, in cells, so a tab counts as its width.
    #[must_use]
    pub fn column(&self) -> usize {
        let (start, _) = self.line_bounds(self.caret);
        text_width_at(
            &self.chars[start..self.caret].iter().collect::<String>(),
            tab_width(),
        )
    }

    // -- selection -------------------------------------------------------------

    /// The selected span, or None when nothing is selected.
    #[must_use]
    pub fn selection(&self) -> Option<(usize, usize)> {
        match self.anchor {
            Some(anchor) if anchor != self.caret => {
                Some((anchor.min(self.caret), anchor.max(self.caret)))
            }
            _ => None,
        }
    }

    /// The selected text, which is what a copy takes.
    #[must_use]
    pub fn selected_text(&self) -> String {
        match self.selection() {
            Some((low, high)) => self.chars[low..high].iter().collect(),
            None => String::new(),
        }
    }

    pub fn start_selection(&mut self) {
        if self.anchor.is_none() {
            self.anchor = Some(self.caret);
        }
    }

    pub fn drop_selection(&mut self) {
        self.anchor = None;
    }

    /// Put the caret at a place in the text and let go of any selection: a press in the text.
    pub fn set_caret(&mut self, index: usize) {
        self.caret = index.min(self.chars.len());
        self.anchor = None;
        self.goal = None;
    }

    /// The word around a place: from its first letter to the place after its last.
    ///
    /// Words are runs between spaces, which is what a reader means by double-clicking. A place
    /// inside a word takes that word; a place on a space takes the word after it; and a place at the
    /// very end of the text takes the word the text ends with, which is where a press past the last
    /// letter lands.
    #[must_use]
    pub fn word_bounds(&self, index: usize) -> (usize, usize) {
        let place = index.min(self.chars.len());
        let before = |stop: usize| {
            let mut start = stop;
            while start > 0 && !self.chars[start - 1].is_whitespace() {
                start -= 1;
            }
            start
        };
        let after = |from: usize| {
            let mut end = from;
            while end < self.chars.len() && self.chars[end].is_whitespace() {
                end += 1;
            }
            let start = end;
            while end < self.chars.len() && !self.chars[end].is_whitespace() {
                end += 1;
            }
            (start, end)
        };
        if place == self.chars.len() {
            if place > 0 && !self.chars[place - 1].is_whitespace() {
                return (before(place), place);
            }
            return (place, place);
        }
        if place > 0 && !self.chars[place].is_whitespace() {
            let mut end = place;
            while end < self.chars.len() && !self.chars[end].is_whitespace() {
                end += 1;
            }
            return (before(place), end);
        }
        after(place)
    }

    /// Double-click: the word under the place becomes the selection.
    pub fn select_word(&mut self, index: usize) {
        let (start, end) = self.word_bounds(index);
        self.anchor = Some(start);
        self.caret = end;
        self.goal = None;
    }

    pub fn select_all(&mut self) {
        self.anchor = Some(0);
        self.caret = self.chars.len();
    }

    fn replace_selection(&mut self, replacement: &[char]) -> bool {
        let Some((low, high)) = self.selection() else {
            return false;
        };
        self.chars.splice(low..high, replacement.iter().copied());
        self.caret = low + replacement.len();
        self.anchor = None;
        true
    }

    // -- history ---------------------------------------------------------------

    /// Snapshot before a change.
    ///
    /// A burst of one kind of change is one step, so holding backspace across a word is undone by
    /// one `^Z` rather than one per letter.
    fn remember(&mut self, run: Option<&'static str>) {
        if run.is_some() && run == self.run {
            return;
        }
        self.undo.push((self.chars.clone(), self.caret));
        if self.undo.len() > MAX_UNDO {
            self.undo.remove(0);
        }
        self.redo.clear();
        self.run = run;
    }

    /// End the burst in progress, so the next change is a step of its own.
    ///
    /// A visit that starts in a cell is not the continuation of the one that ended there, or the
    /// typing of a whole visit would merge into the step before it.
    pub fn break_run(&mut self) {
        self.run = None;
    }

    /// Both histories as they stand, for a step of the document's to carry.
    #[must_use]
    pub fn stacks(&self) -> (Vec<Fine>, Vec<Fine>) {
        (self.undo.clone(), self.redo.clone())
    }

    /// Put both histories back, which is what an undo or a redo of the document does to a cell.
    ///
    /// The text is left alone: the document has already been restored, and the caller sets the text
    /// from it, so the last step of a history and the words in the cell agree.
    pub fn set_stacks(&mut self, undo: Vec<Fine>, redo: Vec<Fine>) {
        self.undo = undo;
        self.redo = redo;
        self.anchor = None;
        self.run = None;
    }

    pub fn undo(&mut self) -> bool {
        let Some((chars, caret)) = self.undo.pop() else {
            return false;
        };
        self.redo.push((self.chars.clone(), self.caret));
        self.chars = chars;
        self.caret = caret;
        self.anchor = None;
        self.run = None;
        true
    }

    pub fn redo(&mut self) -> bool {
        let Some((chars, caret)) = self.redo.pop() else {
            return false;
        };
        self.undo.push((self.chars.clone(), self.caret));
        self.chars = chars;
        self.caret = caret;
        self.anchor = None;
        self.run = None;
        true
    }

    /// How many characters a typed chunk would replace.
    #[must_use]
    pub fn selection_length(&self) -> usize {
        self.selection().map_or(0, |(low, high)| high - low)
    }

    // -- editing ---------------------------------------------------------------

    /// Type or paste a chunk.
    ///
    /// Line endings are normalised and nothing else: cleaning is the caller's job, because a paste
    /// must be cleaned before it arrives or the map would save text it cannot read back, and a
    /// single typed letter must not pay for that walk.
    pub fn insert(&mut self, chunk: &str) {
        let normalised = chunk.replace("\r\n", "\n").replace('\r', "\n");
        let mut incoming: Vec<char> = normalised.chars().collect();
        // a selection is room that typing gives back, and a full cell has none left
        let room = (self.limit + self.selection_length()).saturating_sub(self.chars.len());
        if room == 0 {
            self.clipped = !incoming.is_empty();
            return;
        }
        if incoming.len() > room {
            incoming.truncate(room);
            self.clipped = true;
        }
        let single = incoming.len() == 1 && incoming[0] != '\n';
        self.remember(if single { Some("typing") } else { None });
        if self.replace_selection(&incoming) {
            return;
        }
        if self.overwrite && self.caret < self.chars.len() && self.chars[self.caret] != '\n' {
            self.chars
                .splice(self.caret..self.caret + 1, incoming.iter().copied());
        } else {
            self.chars
                .splice(self.caret..self.caret, incoming.iter().copied());
        }
        self.caret += incoming.len();
    }

    pub fn backspace(&mut self) {
        if self.selection().is_none() && self.caret == 0 {
            return; // nothing to delete, so nothing for ^Z to take back
        }
        self.remember(Some("backspace"));
        if self.replace_selection(&[]) {
            return;
        }
        self.chars.remove(self.caret - 1);
        self.caret -= 1;
    }

    pub fn delete(&mut self) {
        if self.selection().is_none() && self.caret >= self.chars.len() {
            return;
        }
        self.remember(Some("delete"));
        if self.replace_selection(&[]) {
            return;
        }
        self.chars.remove(self.caret);
    }

    fn word_before(&self) -> usize {
        let mut index = self.caret;
        while index > 0 && !is_word_char(self.chars[index - 1]) {
            index -= 1;
        }
        while index > 0 && is_word_char(self.chars[index - 1]) {
            index -= 1;
        }
        index
    }

    fn word_after(&self) -> usize {
        let mut index = self.caret;
        while index < self.chars.len() && !is_word_char(self.chars[index]) {
            index += 1;
        }
        while index < self.chars.len() && is_word_char(self.chars[index]) {
            index += 1;
        }
        index
    }

    pub fn delete_word_before(&mut self) {
        if self.selection().is_some() {
            self.remember(None);
            self.replace_selection(&[]);
            return;
        }
        let start = self.word_before();
        if start == self.caret {
            return;
        }
        self.remember(None);
        self.chars.drain(start..self.caret);
        self.caret = start;
    }

    pub fn delete_word_after(&mut self) {
        if self.selection().is_some() {
            self.remember(None);
            self.replace_selection(&[]);
            return;
        }
        let end = self.word_after();
        if end == self.caret {
            return;
        }
        self.remember(None);
        self.chars.drain(self.caret..end);
    }

    // -- movement --------------------------------------------------------------

    /// Anchor the selection before the caret moves, or drop it.
    fn begin_move(&mut self, extend: bool) {
        if extend {
            if self.anchor.is_none() {
                self.anchor = Some(self.caret);
            }
        } else {
            self.anchor = None;
        }
        // a move ends the run: the next change is a new step
        self.run = None;
    }

    pub fn left(&mut self, extend: bool) {
        let span = self.selection();
        self.begin_move(extend);
        self.caret = match span {
            Some((low, _)) if !extend => low,
            _ => self.caret.saturating_sub(1),
        };
        self.goal = None;
    }

    pub fn right(&mut self, extend: bool) {
        let span = self.selection();
        self.begin_move(extend);
        self.caret = match span {
            Some((_, high)) if !extend => high,
            _ => (self.caret + 1).min(self.chars.len()),
        };
        self.goal = None;
    }

    pub fn up(&mut self, extend: bool) {
        let (start, _) = self.line_bounds(self.caret);
        if start == 0 {
            return;
        }
        let column = self.goal.unwrap_or_else(|| self.column());
        self.begin_move(extend);
        let previous_end = start - 1;
        let previous_start = self.chars[..previous_end]
            .iter()
            .rposition(|ch| *ch == '\n')
            .map_or(0, |at| at + 1);
        self.caret = self.clamp_to_column(previous_start, previous_end, column);
        self.goal = Some(column);
    }

    pub fn down(&mut self, extend: bool) {
        let (_, end) = self.line_bounds(self.caret);
        if end >= self.chars.len() {
            return;
        }
        let column = self.goal.unwrap_or_else(|| self.column());
        self.begin_move(extend);
        let next_start = end + 1;
        let next_end = self.chars[next_start..]
            .iter()
            .position(|ch| *ch == '\n')
            .map_or(self.chars.len(), |at| next_start + at);
        self.caret = self.clamp_to_column(next_start, next_end, column);
        self.goal = Some(column);
    }

    /// The index in `start..=end` closest to `column` cells in.
    ///
    /// A tab is as wide here as it is drawn, expanding to the next stop of the tab width from the
    /// line's start, so a caret that goes down a line keeps the column it had rather than one
    /// counted without the tabs.
    fn clamp_to_column(&self, start: usize, end: usize, column: usize) -> usize {
        let mut used = 0;
        let mut index = start;
        while index < end && used < column {
            let tab = tab_width();
            let width = if self.chars[index] == '\t' {
                tab - used % tab
            } else {
                text_width(&self.chars[index].to_string())
            };
            used += width;
            index += 1;
        }
        index
    }

    pub fn home(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = self.line_bounds(self.caret).0;
        self.goal = None;
    }

    pub fn end(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = self.line_bounds(self.caret).1;
        self.goal = None;
    }

    pub fn page_up(&mut self, extend: bool) {
        for _ in 0..self.page_lines.max(1) {
            let before = self.caret;
            self.up(extend);
            if self.caret == before {
                break;
            }
        }
    }

    pub fn page_down(&mut self, extend: bool) {
        for _ in 0..self.page_lines.max(1) {
            let before = self.caret;
            self.down(extend);
            if self.caret == before {
                break;
            }
        }
    }

    pub fn word_left(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = self.word_before();
        self.goal = None;
    }

    pub fn word_right(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = self.word_after();
        self.goal = None;
    }

    pub fn document_home(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = 0;
        self.goal = None;
    }

    pub fn document_end(&mut self, extend: bool) {
        self.begin_move(extend);
        self.caret = self.chars.len();
        self.goal = None;
    }

    // -- caret position in lines ----------------------------------------------

    /// The line the caret is on and how far into it, in cells, for drawing.
    #[must_use]
    pub fn caret_position(&self) -> (usize, usize) {
        (self.line_number(), self.column())
    }

    /// Put the caret at a drawn position: a press in the cell.
    pub fn set_caret_from(&mut self, line: usize, column: usize) {
        let lines = self.lines();
        let line = line.min(lines.len().saturating_sub(1));
        let start: usize = lines[..line]
            .iter()
            .map(|part| part.chars().count() + 1)
            .sum();
        let end = start + lines[line].chars().count();
        self.caret = self.clamp_to_column(start, end, column);
        self.goal = None;
    }
}
