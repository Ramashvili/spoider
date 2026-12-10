//! The shell: a session, a file, and what the keys do to them.
//!
//! The loop is a key event and a redraw; everything a key *means* is here, so a script of keys can be
//! replayed with no terminal in the tree — which is what makes the shell comparable with the program
//! it replaces.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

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

/// How long a notice stays: a confirmation is quick, a refusal is worth reading, and something that
/// went wrong stays longer still. The numbers are the reference's.
pub const QUICK: f64 = 2.0;
pub const NOTE: f64 = 6.0;
pub const FAILURE: f64 = 10.0;

/// How often the file is looked at when the settings say to follow it.
pub const WATCH: Duration = Duration::from_millis(250);
/// How often its bytes are read in full when the stat has not moved: a change that keeps the moment
/// and the size is the one a stat cannot see.
pub const BACKSTOP: Duration = Duration::from_secs(10);
/// How long a refusal of a cell somebody else has open stands before a second press takes it.
pub const LOCK_INSIST: Duration = Duration::from_secs(5);
/// How long the lock is lit, and then dark.
pub const LOCK_BLINK: Duration = Duration::from_millis(500);

/// What a notice means, which picks its colour: the terminal's own, never a named one.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Severity {
    Information,
    Warning,
    Error,
}

impl Severity {
    fn style(self) -> &'static str {
        match self {
            Self::Information => "bright_green reverse",
            Self::Warning => "bright_yellow reverse",
            Self::Error => "bright_red reverse",
        }
    }
}

/// What just happened, on one line above the bar of keys, where nano puts its messages.
#[derive(Debug, Clone)]
pub struct Notice {
    pub text: String,
    pub style: &'static str,
    /// When it is taken back. A notice with none is the one the reader has to act on.
    pub until: Option<Instant>,
}

/// One line, whatever was handed over: a notice is a row, and a line break in a cell's text would
/// join two words into a sentence nobody wrote.
#[must_use]
pub fn one_line(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// A page over the map: the help, which is a list of lines rather than a box, the way the
/// reference draws it.
pub struct Page {
    pub rows: Vec<crate::help::Line>,
    /// The width the rows were laid out for: a resize lays them out again.
    pub width: i32,
}

impl Page {
    /// The help page, laid out for the width it will be drawn at.
    #[must_use]
    pub fn help(width: i32, keymap: &[(String, String)]) -> Self {
        let pairs: Vec<(&str, &str)> = keymap
            .iter()
            .map(|(id, chords)| (id.as_str(), chords.as_str()))
            .collect();
        Self {
            rows: crate::help::page(usize::try_from(width).unwrap_or(80), &pairs),
            width,
        }
    }
}

/// A one-line prompt: a question on the bottom bar, with the answer typed into it.
pub struct Prompt {
    pub kind: PromptKind,
    pub label: String,
    /// The answer, as the cell editor holds text: a caret, a selection, and the same undo steps, so
    /// a word jump or a deletion behaves here exactly as it does in a cell.
    pub buffer: spoider_session::buffer::Buffer,
    /// True when the answer offered is already chosen, so the first key typed replaces it.
    pub preselect: bool,
    /// Earlier answers this prompt may be walked through with the up and down keys.
    pub recall: Vec<String>,
    /// Where in `recall` the line came from, or None while it is being typed.
    pub at: Option<usize>,
}

#[derive(PartialEq, Eq, Clone, Copy, Debug)]
pub enum PromptKind {
    Search,
    Write,
    Marks,
    Quit,
    Justify,
    /// The file under this buffer changed while it was open.
    Stale,
    /// Writing here would replace a map that is not the one being edited.
    Overwrite,
}

impl Prompt {
    #[must_use]
    pub fn new(kind: PromptKind, label: &str, text: &str) -> Self {
        Self {
            kind,
            label: label.to_owned(),
            buffer: spoider_session::buffer::Buffer::new(text),
            preselect: false,
            recall: Vec::new(),
            at: None,
        }
    }

    /// The answer as it stands.
    #[must_use]
    pub fn text(&self) -> String {
        self.buffer.text()
    }

    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.buffer.text().is_empty()
    }

    /// Replace the answer, as when a recalled line is put on the line.
    pub fn set_text(&mut self, text: &str) {
        self.buffer = spoider_session::buffer::Buffer::new(text);
        self.buffer.document_end(false);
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
    /// What just happened, if anything has and its time is not up.
    pub notice: Option<Notice>,
    /// How many things have been said: a key that only said something still changed the screen, and
    /// the loop redraws on that, because a notice nobody draws is a notice nobody reads.
    pub notice_seq: u64,
    /// Whether autosave refused and the reader has to save by hand: the bar keeps `^S` while it
    /// is true, because a reader who is told to save by hand then has to be able to see where.
    pub needs_manual_save: bool,
    /// The chords the reader gave an action, as the config file spells them. Empty is the tables
    /// as they are written.
    pub keymap: Vec<(String, String)>,
    /// Whether the bar of keys along the bottom is hidden, in which case the map has its rows.
    pub hide_footer: bool,
    /// Whether the caret blinks once it has sat still, as the settings say.
    pub blink_cursor: bool,
    /// When the caret last moved, which is where its blink is counted from.
    caret_moved_at: Instant,
    /// How many rows the last frame gave a page. A page's scrolling stops when its last row is on
    /// screen, so it needs to know the room it has rather than the lines it holds.
    pub page_room: usize,
    /// The width of the last frame, which is what a page opened now is laid out for.
    pub width: i32,
    /// The notice that does not fade, kept while a temporary one is in front of it: a confirmation
    /// lasts two seconds, and the warning it covered has to come back after it.
    pub standing: Option<Notice>,
    /// The row the notice band was last drawn on, so the frame can take it back: the band is a
    /// layer over whatever was there, and the thing underneath is not repainted while it is up.
    pub notice_row: Option<u16>,
    /// The file a `^O` would have written, held while the overwrite question is up.
    pending_write: Option<PathBuf>,
    /// The bytes of the file as this shell last read or wrote them. The comparison before a write is
    /// exact rather than a hash: a map is small, and "the same bytes" needs no argument.
    pub seen: Option<Vec<u8>>,
    /// Whether the settings asked the editor to follow the file. This is the setting that says the
    /// map is shared: a buffer that follows nothing is one whose reader has decided the file is
    /// theirs to work on, and it writes no lock beside a map nobody else is looking at.
    pub hot_reload: bool,
    /// The document as the file last stood, which is what a merge measures both sides against.
    pub base: Option<spoider_core::Document>,
    /// This instance's name in the lock directory: `host:pid:started`, as the claims module reads
    /// it. A pid alone would be taken over by whatever process gets that number next, which is why
    /// the moment it began travels with it.
    pub instance: String,
    /// The cell this instance told the others it has open.
    claimed: Option<String>,
    /// When the claim was last beaten, and when the other holders were last read.
    beat_at: Instant,
    held_at: Instant,
    /// When the set of held cells last became non-empty, which is where the lock's blink is counted.
    lock_since: Instant,
    /// When the file was last looked at, and when its bytes were last read in full.
    watched_at: Instant,
    hashed_at: Instant,
    /// The file's moment and size as the last look found them: a look costs a stat, and only a
    /// backstop read catches a change that leaves both as they were.
    stamp: Option<(u128, u64)>,
    /// Whether an adopt is under way, so a look does not start inside one.
    adopting: bool,
    /// Whether a lock could not be written, which is said once rather than on every beat.
    lock_trouble: bool,
    /// The cell a peer's lock refused, and when: a second press within [`LOCK_INSIST`] takes it,
    /// because a claim nobody can take is a cell nobody can edit after a crash on another machine.
    insisted: Option<(String, Instant)>,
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
        let seen = std::fs::read(&path).ok();
        // the document this shell opened with is the base the first merge measures both sides
        // against: a buffer opened from a file knows what that file said
        let base = if path.as_os_str().is_empty() {
            None
        } else {
            Some(session.document.clone())
        };
        Self {
            session,
            path,
            prompt: None,
            page: None,
            show_properties: false,
            page_top: 0,
            notice: None,
            notice_seq: 0,
            standing: None,
            keymap: Vec::new(),
            hide_footer: false,
            blink_cursor: true,
            caret_moved_at: Instant::now(),
            page_room: 1,
            width: 80,
            notice_row: None,
            needs_manual_save: false,
            pending_write: None,
            seen,
            hot_reload: false,
            base,
            instance: format!(
                "{}:{}:{}",
                spoider_core::claims::hostname(),
                std::process::id(),
                spoider_core::claims::began_at(std::process::id()).map_or(0, |at| at as i64)
            ),
            claimed: None,
            beat_at: Instant::now(),
            held_at: Instant::now(),
            lock_since: Instant::now(),
            watched_at: Instant::now(),
            hashed_at: Instant::now(),
            stamp: None,
            adopting: false,
            lock_trouble: false,
            insisted: None,
            justify_width: 40,
            autosave: false,
        }
    }

    /// Whether the file under this buffer is not the one it last read or wrote.
    ///
    /// A file that went away counts: something else has been at it. A buffer that never had a file
    /// of its own has nothing to compare, and never asks.
    #[must_use]
    pub fn disk_changed(&self) -> bool {
        if !self.named() {
            return false;
        }
        let Some(seen) = self.seen.as_ref() else {
            return false;
        };
        match std::fs::read(&self.path) {
            Ok(now) => &now != seen,
            Err(_) => true,
        }
    }

    /// The document as this buffer has it, with the cursor where the reader left it: what a save
    /// writes and what a merge compares.
    fn document_now(&self) -> spoider_core::Document {
        let mut document = self.session.document.clone();
        document.cursor = match self.session.panel.as_ref() {
            Some(panel) => panel.selection.selected.clone(),
            None => self.session.selection.selected.clone(),
        };
        document
    }

    /// The file's moment and size, which is what a look costs instead of a read.
    fn file_stamp(&self) -> Option<(u128, u64)> {
        let meta = std::fs::metadata(&self.path).ok()?;
        let when = meta
            .modified()
            .ok()?
            .duration_since(std::time::UNIX_EPOCH)
            .ok()?
            .as_nanos();
        Some((when, meta.len()))
    }

    /// Remember the file as it stands: its bytes, the moment and size a look reads cheaply, and the
    /// document they were read from, which is the base the next merge measures both sides against.
    fn remember_disk(&mut self) {
        self.seen = std::fs::read(&self.path).ok();
        self.base = Some(self.document_now());
        self.stamp = self.file_stamp();
        self.hashed_at = Instant::now();
    }

    /// Write the map when autosave is on, unless the file is somebody else's now.
    ///
    /// Following the file counts as autosave: a buffer that takes the file's changes and keeps its
    /// own to itself is the fork that `hot_reload` exists to avoid.
    pub fn autosave(&mut self) -> bool {
        if !self.named() {
            return false;
        }
        if self.disk_changed() {
            if self.hot_reload {
                // a buffer that follows the file has already taken it in, or takes it in now
                self.adopt();
                if !self.session.dirty {
                    return true;
                }
                // the adopt has read the file, merged it and written the result back; work left
                // dirty means it could not read the file at all, so the reader is asked to save
                self.needs_manual_save = true;
                return false;
            }
            // a silent write would bury whatever wrote that file: said every time it is tried, so
            // the reader is told on each change rather than once and left to wonder
            self.say(
                "autosave failed: the file has been altered by another instance, save it yourself",
                Severity::Error,
                FAILURE,
            );
            self.needs_manual_save = true;
            return false;
        }
        self.write_here()
    }

    /// Follow the file: take in what another instance wrote, merging rather than choosing.
    ///
    /// Returns true when the screen changes. Nothing here touches the filesystem except through the
    /// write-back, which happens only when the merge holds work the file does not: a buffer in step
    /// with its file writes nothing.
    pub fn adopt(&mut self) -> bool {
        if self.adopting {
            return false;
        }
        self.adopting = true;
        let changed = self.adopt_once();
        self.adopting = false;
        changed
    }

    fn adopt_once(&mut self) -> bool {
        if !self.named() {
            return false;
        }
        let Ok(theirs) = spoider_core::Document::load(&self.path) else {
            // a writer caught mid-write, or a path that stopped being a map: say nothing and look
            // again on the next tick, since a red line every quarter second is worse than a wait
            return false;
        };
        let ours = self.document_now();
        if same_map(&ours, &theirs) {
            // only the cursor moved: it is where that reader was, not what the map says
            let mut document = self.session.document.clone();
            document.cursor.clone_from(&theirs.cursor);
            self.session.document = document;
            self.remember_disk();
            return false;
        }
        let ours_changed = self.session.dirty;
        let base = self.base.clone().filter(|_| ours_changed);
        let (merged, conflicts, taken) = match base {
            Some(base) => {
                let result = spoider_core::merge::merge(&base, &ours, &theirs);
                (result.document, result.conflicts.len(), result.taken.len())
            }
            None => (theirs.clone(), 0, 0),
        };
        let same_on_screen = same_map(&merged, &ours);
        if same_on_screen && same_map(&merged, &theirs) {
            // the file said exactly what the buffer already had: nothing to redraw, nothing to say
            self.remember_disk();
            return false;
        }
        let cursor = merged.cursor.clone();
        // the comparison is the whole document, the cursor included, taken before the cursor is put
        // where the reader is: the reference decides this the same way, and a buffer whose merge
        // differs from the file even by its remembered cursor is one the file does not hold
        let dirty = merged != theirs;
        self.session.adopt(merged, &cursor);
        self.session.dirty = dirty;
        self.remember_disk();
        let name = self.path.file_name().map_or_else(
            || self.path.to_string_lossy().into_owned(),
            |name| name.to_string_lossy().into_owned(),
        );
        if !dirty {
            self.say(
                format!("reloaded {name} from disk"),
                Severity::Information,
                NOTE,
            );
            return true;
        }
        if conflicts > 0 {
            self.say(
                format!(
                    "{} changed on both sides, kept yours; the rest came from {name}",
                    spoider_core::merge::conflicts_word(conflicts)
                ),
                Severity::Warning,
                FAILURE,
            );
        } else if taken > 0 {
            self.say(
                format!("merged {taken} cells from {name}"),
                Severity::Information,
                NOTE,
            );
        } else {
            self.say(
                format!("merged your changes into {name}"),
                Severity::Information,
                NOTE,
            );
        }
        // the merged document is what has to go back: the file holds its own side and ours is not
        // in it, so a buffer that kept it to itself would be the fork this setting prevents
        if self.save().is_ok() {
            self.session.mark_saved();
            self.remember_disk();
        }
        true
    }

    /// One look at the file, for a buffer that follows it.
    ///
    /// Nothing is adopted while a reader is in the middle of something: a document replaced under an
    /// open prompt, or under a cell being typed into, would take the text away from the caret that
    /// is in it. The look resumes on the next tick, so the change arrives when they are out.
    pub fn watch(&mut self) -> bool {
        if !self.hot_reload || !self.named() || self.adopting {
            return false;
        }
        if self.prompt.is_some() || self.page.is_some() || self.session.editing.is_some() {
            return false;
        }
        let now = Instant::now();
        if now.duration_since(self.watched_at) < WATCH {
            return false;
        }
        self.watched_at = now;
        let stamp = self.file_stamp();
        if stamp.is_some() && stamp == self.stamp && now.duration_since(self.hashed_at) < BACKSTOP {
            return false;
        }
        if !self.disk_changed() {
            self.stamp = stamp;
            return false;
        }
        self.adopt()
    }

    /// The claim's own clock: beat it while a cell is open, read the others once a second, and
    /// blink the lock they wear.
    pub fn tick(&mut self) -> bool {
        let now = Instant::now();
        let mut redraw = false;
        if self.session.editing.is_some()
            && self.hot_reload
            && self.named()
            && now.duration_since(self.beat_at)
                >= Duration::from_secs_f64(spoider_core::claims::BEAT)
        {
            self.beat_at = now;
            self.beat_claim();
        }
        if now.duration_since(self.held_at) >= Duration::from_secs(1) {
            self.held_at = now;
            redraw |= self.read_holders();
        }
        // the lock stands lit for half a second and then dark: it says what the map is doing, and a
        // glyph that never moves reads as part of the map
        let lit = if self.session.taken.is_empty() {
            true
        } else {
            now.duration_since(self.lock_since).as_millis() / LOCK_BLINK.as_millis() % 2 == 0
        };
        if lit != self.session.lock_lit {
            self.session.lock_lit = lit;
            redraw = true;
        }
        redraw | self.watch()
    }

    /// When the loop next has to come back for the claim's clock alone.
    pub fn tick_deadline(&self) -> Option<Instant> {
        let mut soonest: Option<Instant> = None;
        let mut want = |at: Instant| {
            soonest = Some(soonest.map_or(at, |was: Instant| was.min(at)));
        };
        if !self.session.taken.is_empty() {
            // the next turn of the blink, counted from when the set arrived
            let phase = self.lock_since.elapsed().as_millis() % LOCK_BLINK.as_millis();
            let left = LOCK_BLINK.as_millis() - phase;
            want(Instant::now() + Duration::from_millis(u64::try_from(left).unwrap_or(500)));
        }
        if self.session.editing.is_some() && self.hot_reload {
            want(self.beat_at + Duration::from_secs_f64(spoider_core::claims::BEAT));
        }
        want(self.held_at + Duration::from_secs(1));
        if self.hot_reload && self.named() {
            want(self.watched_at + WATCH);
        }
        soonest
    }

    /// Cell -> instance, for every cell another live instance has open.
    ///
    /// Read from the directory beside the map on every ask, never kept: a buffer in the middle of a
    /// visit stops following the file, so a copy kept here would age a peer's lock while that peer
    /// was still typing.
    pub fn read_holders(&mut self) -> bool {
        if !self.named() {
            if self.session.taken.is_empty() {
                return false;
            }
            self.session.set_taken(Vec::new());
            return true;
        }
        let held = spoider_core::claims::holders(
            &self.path,
            Some(&self.instance),
            spoider_core::claims::now(),
        );
        let ids: Vec<String> = held.keys().cloned().collect();
        if ids == self.session.taken {
            return false;
        }
        if !ids.is_empty() && self.session.taken.is_empty() {
            // it arrives lit and blinks from there: a lock that spends its first half-second dark
            // reads as a cell that has nobody in it
            self.lock_since = Instant::now();
        }
        self.session.set_taken(ids);
        true
    }

    /// Tell the others which cell this instance has open, when the map is one of several.
    fn claim(&mut self, cell: &str) {
        if !self.hot_reload || !self.named() {
            return;
        }
        self.claimed = Some(cell.to_owned());
        self.beat_at = Instant::now();
        if let Err(error) = spoider_core::claims::write(&self.path, &self.instance, cell) {
            self.say_no_locks(&error);
        }
    }

    /// Take this instance's lock out, leaving every other instance's where it is.
    fn release_claim(&mut self) {
        if self.claimed.take().is_some() && self.named() {
            spoider_core::claims::release(&self.path, &self.instance);
        }
    }

    /// Refresh the claim: its time, or the whole file when it has gone missing.
    fn beat_claim(&mut self) {
        let Some(cell) = self.claimed.clone() else {
            return;
        };
        if let Err(error) = spoider_core::claims::beat(&self.path, &self.instance, &cell) {
            self.say_no_locks(&error);
        }
    }

    /// Whether this instance may take the cell, when another one has it open.
    ///
    /// The first press is refused and says whose the cell is. A press again within [`LOCK_INSIST`]
    /// takes the claim over, because a claim that cannot be taken is a cell nobody can edit after a
    /// crash on another machine.
    pub fn may_open(&mut self, id: &str) -> bool {
        let held = if self.named() {
            spoider_core::claims::holders(
                &self.path,
                Some(&self.instance),
                spoider_core::claims::now(),
            )
        } else {
            std::collections::BTreeMap::new()
        };
        let Some(who) = held.get(id) else {
            self.insisted = None;
            return true;
        };
        let now = Instant::now();
        if let Some((cell, when)) = self.insisted.clone() {
            if cell == id && now.duration_since(when) <= LOCK_INSIST {
                self.insisted = None;
                return true;
            }
        }
        self.insisted = Some((id.to_owned(), now));
        let host = who.split(':').next().unwrap_or_default();
        let whose = if host.is_empty() {
            "another instance".to_owned()
        } else {
            host.to_owned()
        };
        self.say(
            format!("open in {whose}; press again to take it"),
            Severity::Warning,
            NOTE,
        );
        false
    }

    /// Say once that locks cannot be written, since the next reader will see no lock at all.
    fn say_no_locks(&mut self, error: &std::io::Error) {
        if self.lock_trouble {
            return;
        }
        self.lock_trouble = true;
        self.say(
            format!(
                "cannot write a lock beside this map ({}): other instances will not see which cell is open",
                error
            ),
            Severity::Warning,
            FAILURE,
        );
    }

    /// Say one thing, and take it back after its time.
    /// Say something that does not fade: a warning the reader has to act on, kept on the line
    /// until the thing that caused it is gone. A notice with a lifetime is read once; a config that
    /// fights itself is the reader's to fix, and a warning that expires is a warning nobody read.
    pub fn say_standing(&mut self, text: impl AsRef<str>, severity: Severity) {
        let text = one_line(text.as_ref());
        if text.is_empty() {
            return;
        }
        self.notice_seq = self.notice_seq.wrapping_add(1);
        let notice = Notice {
            text,
            style: severity.style(),
            until: None,
        };
        self.standing = Some(notice.clone());
        self.notice = Some(notice);
    }

    /// Take the line back, whatever is on it: what the reference does when the config is re-read,
    /// because a complaint about the old file must go with the file it was about.
    pub fn forget_notice(&mut self) {
        self.standing = None;
        if self.notice.take().is_some() {
            self.notice_seq = self.notice_seq.wrapping_add(1);
        }
    }

    /// Say what the settings file had to refuse, as one standing line.
    ///
    /// One line holds one reading of the file: the complaints are said together rather than the
    /// last of them winning, because a reader who fixes one and restarts to find another has been
    /// told twice about the same file. The sentence names the mistake, not the rule.
    pub fn check_config(&mut self, settings: &crate::config::Settings) {
        const WARNING: &str = "Warning: ";
        self.forget_notice();
        let mut said: Vec<String> = Vec::new();
        if let Some(reason) = &settings.unreadable {
            let path = settings
                .path
                .as_ref()
                .map(|path| path.display().to_string())
                .unwrap_or_default();
            said.push(format!(
                "{WARNING}{reason}, so the defaults are in use ({path})."
            ));
        }
        let pairs: Vec<(&str, &str)> = settings
            .keymap
            .iter()
            .map(|(id, chords)| (id.as_str(), chords.as_str()))
            .collect();
        self.keymap.clone_from(&settings.keymap);
        for mode in ["command", "input"] {
            let (_, clashes) = keys::resolve(&pairs, mode);
            for (_, sentence) in clashes {
                let sentence = format!("{WARNING}collision in config. {sentence}.");
                if !said.contains(&sentence) {
                    said.push(sentence);
                }
            }
        }
        for name in &settings.repeated {
            let sentence = format!("{WARNING}{name} is set twice, the first line is ignored.");
            if !said.contains(&sentence) {
                said.push(sentence);
            }
        }
        // a chord that no keyboard can send is left out of its line, and the action keeps what it
        // had: saying so is the point, because the file looks right and the key is gone
        for (name, chord) in &settings.bad {
            let sentence =
                format!("{WARNING}{name}: {chord} cannot be pressed, so it was left out.");
            if !said.contains(&sentence) {
                said.push(sentence);
            }
        }
        if !said.is_empty() {
            self.say_standing(said.join(" "), Severity::Error);
        }
    }

    pub fn say(&mut self, text: impl AsRef<str>, severity: Severity, seconds: f64) {
        let text = one_line(text.as_ref());
        if text.is_empty() {
            return;
        }
        self.notice_seq = self.notice_seq.wrapping_add(1);
        self.notice = Some(Notice {
            text,
            style: severity.style(),
            until: Some(Instant::now() + Duration::from_secs_f64(seconds)),
        });
    }

    /// When the notice on the line runs out, if one is running.
    #[must_use]
    pub fn notice_deadline(&self) -> Option<Instant> {
        self.notice.as_ref().and_then(|notice| notice.until)
    }

    /// Take the notice back once its time is up, and say whether the screen has to be redrawn.
    pub fn expire_notice(&mut self) -> bool {
        let run_out = self
            .notice
            .as_ref()
            .and_then(|notice| notice.until)
            .is_some_and(|until| Instant::now() >= until);
        if run_out {
            // the line goes back to what was standing under it, if anything was
            self.notice = self.standing.clone();
        }
        run_out
    }

    /// One key, as the tables spell it: `ctrl+k`, `shift+down`, `enter`, `=`, `e`.
    ///
    /// `character` is the character the key types, when it types one.
    pub fn press(&mut self, chord: &str, character: Option<char>) -> Outcome {
        // a key is the caret moving, whether or not it moved the caret: solid from here
        self.caret_moved();
        let said = self.notice_seq;
        let outcome = self.answer_or_act(chord, character);
        if outcome == Outcome::Nothing && self.notice_seq != said {
            // a key that changed nothing but said something has still changed the screen
            return Outcome::Redraw;
        }
        outcome
    }

    fn answer_or_act(&mut self, chord: &str, character: Option<char>) -> Outcome {
        if self.page.is_some() {
            // the page scrolls like a pager; any other key closes it, so a reader who opened it to
            // look is never stuck in it
            match chord {
                "pagedown" | "ctrl+f" => {
                    self.page_top = self.page_top.saturating_add(8).min(self.page_max_top())
                }
                "pageup" => self.page_top = self.page_top.saturating_sub(8),
                "down" | "j" => {
                    self.page_top = self.page_top.saturating_add(1).min(self.page_max_top())
                }
                "up" | "k" => self.page_top = self.page_top.saturating_sub(1),
                // the end of the page is the last line at the bottom of the window, not at its top:
                // the window is one screenful, and scrolling past the end shows nothing at all
                "end" => self.page_top = self.page_max_top(),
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

    /// A key pressed while a prompt is open: the answer, the way out, or an edit of the line.
    ///
    /// The editing is the cell editor's: a prompt holds a buffer, so a word jump, a deletion, a run
    /// of text taken with shift, or an undo behaves here exactly as it does in a cell. Every other
    /// key is swallowed rather than passed on: a stray `^D` must not delete the cell behind the
    /// prompt, and a stray `^X` must not quit the program.
    fn answer(&mut self, chord: &str, character: Option<char>) -> Outcome {
        let Some(mut prompt) = self.prompt.take() else {
            return Outcome::Nothing;
        };
        match chord {
            "enter" => {
                let outcome = self.submit(&prompt);
                if prompt.kind == PromptKind::Quit {
                    return outcome;
                }
            }
            "escape" | "ctrl+c" => {
                if prompt.kind == PromptKind::Search {
                    self.session.leave_search();
                }
            }
            // a yes/no question is answered by the key itself
            "y" | "Y" | "n" | "N"
                if matches!(prompt.kind, PromptKind::Quit | PromptKind::Stale) =>
            {
                prompt.set_text(&chord.to_lowercase());
                return self.submit(&prompt);
            }
            _ => {
                edit_prompt(&mut prompt, chord, character);
                self.look(&prompt);
                self.prompt = Some(prompt);
            }
        }
        Outcome::Redraw
    }

    /// A find narrows on every keystroke: the words typed so far are the words searched for, and
    /// the count in the bar follows them.
    fn look(&mut self, prompt: &Prompt) {
        if prompt.kind == PromptKind::Search {
            self.session.set_query(&prompt.text());
        }
    }

    fn submit(&mut self, prompt: &Prompt) -> Outcome {
        match prompt.kind {
            PromptKind::Search => {
                let repeat = !self.session.matches.is_empty()
                    && prompt.text().eq_ignore_ascii_case(&self.session.last_query);
                let typed = prompt.text();
                self.session.last_query.clone_from(&typed);
                self.session.set_query(&prompt.text());
                if self.session.enter_search() > 0 {
                    // a search the reader asked for again walks on; a new one may land on the cell
                    // the cursor is already on
                    if repeat {
                        self.session.jump_to_match(1);
                    } else {
                        self.session.find_matches();
                    }
                } else if prompt.text().trim().is_empty() {
                    self.say("nothing to find", Severity::Warning, NOTE);
                } else {
                    let query = prompt.text();
                    self.say(format!("no match for '{query}'"), Severity::Warning, NOTE);
                }
                Outcome::Redraw
            }
            PromptKind::Write => {
                let target = PathBuf::from(prompt.text().trim());
                // a name with no words in it, and the suffix on its own, are the same mistake: the
                // reader has named nothing, and the suffix is not a name
                let bare = target.as_os_str().is_empty()
                    || target.file_name().is_none_or(|name| name == ".spoider");
                if bare {
                    self.say(
                        "name the file, then the suffix follows it",
                        Severity::Warning,
                        NOTE,
                    );
                    return Outcome::Redraw;
                }
                if target.is_dir() {
                    self.say(
                        format!("{} is a directory", target.display()),
                        Severity::Error,
                        FAILURE,
                    );
                    return Outcome::Redraw;
                }
                if self.would_bury(&target) {
                    self.pending_write = Some(target.clone());
                    self.prompt = Some(Prompt::new(
                        PromptKind::Overwrite,
                        &format!("overwrite {}?", name_of(&target)),
                        "",
                    ));
                    return Outcome::Redraw;
                }
                self.path = target;
                self.write_here();
                Outcome::Redraw
            }
            PromptKind::Overwrite => {
                let target = self.pending_write.take();
                if prompt.text().trim().eq_ignore_ascii_case("y") {
                    if let Some(target) = target {
                        self.path = target;
                        self.write_here();
                    }
                } else {
                    // nothing written either way, and the buffer keeps the file it had
                    self.say("nothing written", Severity::Warning, NOTE);
                }
                Outcome::Redraw
            }
            PromptKind::Marks => {
                let marks: Vec<String> = prompt
                    .text()
                    .split_whitespace()
                    .map(str::to_owned)
                    .collect();
                if marks.is_empty() {
                    return Outcome::Redraw;
                }
                self.session.document.marks = marks;
                Outcome::Redraw
            }
            PromptKind::Justify => {
                let width = prompt
                    .text()
                    .trim()
                    .parse::<i64>()
                    .unwrap_or(i64::from(self.justify_width));
                self.session.justify(width);
                Outcome::Redraw
            }
            PromptKind::Stale => {
                if prompt.text().trim().eq_ignore_ascii_case("y") {
                    self.write_here();
                } else {
                    // the buffer stays dirty, so a later ^S asks again rather than losing the work
                    self.say("nothing written", Severity::Warning, NOTE);
                }
                Outcome::Redraw
            }
            PromptKind::Quit => {
                if prompt.text().trim().eq_ignore_ascii_case("y") {
                    if let Some(refusal) = self.write_refusal() {
                        // the file stopped being a map while the buffer was open, so quitting
                        // would leave the work nowhere: said, and the exit called off
                        self.say(refusal, Severity::Error, FAILURE);
                        return Outcome::Redraw;
                    }
                    if self.save().is_ok() {
                        self.session.mark_saved();
                    }
                }
                // leaving takes the claim out here, where the exit can no longer be called off: a
                // lock taken out any earlier would free the cell for an exit that gets cancelled
                self.release_claim();
                Outcome::Quit
            }
        }
    }

    // -- the map's keys --------------------------------------------------------

    fn act(&mut self, chord: &str, character: Option<char>) -> Outcome {
        if self.session.editing.is_some() {
            return self.typing(chord, character);
        }
        let pairs = self.pairs();
        let actions = keys::action_chords(&pairs, "command");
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
                if self.autosave && self.named() {
                    // autosave could not write, so the reader is asked rather than held here
                    if self.session.dirty && !self.autosave() {
                        self.prompt =
                            Some(Prompt::new(PromptKind::Quit, "Save modified buffer?", ""));
                        return Outcome::Redraw;
                    }
                    self.release_claim();
                    return Outcome::Quit;
                }
                if self.session.dirty {
                    self.prompt = Some(Prompt::new(PromptKind::Quit, "Save modified buffer?", ""));
                    return Outcome::Redraw;
                }
                self.release_claim();
                return Outcome::Quit;
            }
            Some("help") => {
                // the page is laid out for the width it will be drawn at, which is the screen now:
                // a resize while it is open is a redraw, not a reflow
                self.page = Some(Page::help(self.width, &self.keymap));
                true
            }
            Some("toggle_properties") => {
                self.show_properties = !self.show_properties;
                true
            }
            Some("settings") => return Outcome::Config,
            Some("toggle_stack") => {
                let opened = self.session.open_stack();
                if !opened {
                    self.say("stack empty, nothing to see", Severity::Warning, NOTE);
                }
                opened
            }
            Some("search") => {
                // the label carries its trailing space: the answer begins where the label ends
                self.prompt = Some(Prompt::new(PromptKind::Search, "Search: ", ""));
                true
            }
            Some("next_match") => self.walk_match(1),
            Some("previous_match") => self.walk_match(-1),
            Some("mark") => self.session.cycle_mark(),
            Some("set_marks") => {
                let marks = self.session.document.marks.join(" ");
                let cycles = self
                    .chords("command")
                    .get("mark")
                    .and_then(|listed| listed.first())
                    .map_or_else(|| "?".to_owned(), |chord| chrome::key_cap(chord));
                let label = format!("Marks, in the order {cycles} cycles: ");
                self.prompt = Some(Prompt::new(PromptKind::Marks, &label, &marks));
                true
            }
            Some("write") => {
                self.open_write_prompt();
                true
            }
            Some("justify") => {
                let width = self.session.document.justify.unwrap_or(self.justify_width);
                self.prompt = Some(Prompt::new(
                    PromptKind::Justify,
                    "Justify to width: ",
                    &width.to_string(),
                ));
                self.prompt.as_mut().is_some_and(|prompt| {
                    prompt.preselect = true;
                    true
                })
            }
            Some("copy") => {
                let copied = self.session.copy_cell_text();
                if copied {
                    self.say("cell text copied", Severity::Information, QUICK);
                }
                copied
            }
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
            Some("cut") => {
                if self.cursor_is_root() {
                    self.say("the root node cannot be cut", Severity::Warning, NOTE);
                    false
                } else {
                    let before = self.session.stack_depth();
                    let moved = self.session.cut();
                    let taken = self.session.stack_depth().saturating_sub(before);
                    if moved {
                        if taken == 1 {
                            self.say("cut onto the stack", Severity::Information, NOTE);
                        } else {
                            self.say(
                                format!("{taken} cells cut onto the stack"),
                                Severity::Information,
                                NOTE,
                            );
                        }
                    }
                    moved
                }
            }
            Some("paste") => {
                let moved = self.session.paste();
                if moved {
                    self.say("pasted from the stack", Severity::Information, NOTE);
                } else {
                    self.say("nothing to paste", Severity::Warning, NOTE);
                }
                moved
            }
            Some("fold") => self.session.toggle_fold(),
            Some("spacing_more") => self.session.adjust_spacing(1),
            Some("spacing_less") => self.session.adjust_spacing(-1),
            Some("layout") => {
                let moved = self.session.cycle_layout();
                if moved {
                    let shape =
                        spoider_session::properties::shape_name(self.session.document.layout);
                    self.say(format!("layout: {shape}"), Severity::Information, QUICK);
                }
                moved
            }
            Some("colours") => {
                let moved = self.session.cycle_colours();
                if moved {
                    let by = match self.session.document.colours {
                        spoider_core::Colours::Depth => "depth",
                        spoider_core::Colours::Family => "family",
                    };
                    self.say(format!("colours by {by}"), Severity::Information, QUICK);
                }
                moved
            }
            Some("add_child") => {
                let made = self.session.add_child();
                if self.session.begin_edit_fresh(&made) {
                    self.claim(&made);
                }
                true
            }
            Some("add_sibling") => match self.session.add_sibling() {
                Some(made) => {
                    if self.session.begin_edit_fresh(&made) {
                        self.claim(&made);
                    }
                    true
                }
                None => false,
            },
            Some("edit") => {
                let here = self.session.selection.selected.clone();
                if !self.may_open(&here) {
                    return Outcome::Redraw;
                }
                let opened = self.session.begin_edit();
                if opened {
                    self.claim(&here);
                }
                opened
            }
            Some("delete") => {
                if self.cursor_is_root() {
                    self.say("the root node cannot be deleted", Severity::Warning, NOTE);
                    false
                } else {
                    self.session.delete()
                }
            }
            Some("undo") => {
                let moved = self.session.undo();
                if !moved {
                    self.say("nothing to undo", Severity::Warning, QUICK);
                }
                moved
            }
            Some("redo") => {
                let moved = self.session.redo();
                if !moved {
                    self.say("nothing to redo", Severity::Warning, QUICK);
                }
                moved
            }
            Some("save") => {
                // a buffer with no file asks for one, the way nano does
                if !self.named() {
                    self.open_write_prompt();
                    return Outcome::Redraw;
                }
                if self.disk_changed() {
                    if self.hot_reload {
                        // following the file leaves nothing to ask: merge with it, then write
                        self.adopt();
                        return Outcome::Redraw;
                    }
                    // writing would bury what somebody else put there, so the reader is asked
                    let name = self.path.file_name().map_or_else(
                        || self.path.to_string_lossy().into_owned(),
                        |name| name.to_string_lossy().into_owned(),
                    );
                    self.prompt = Some(Prompt::new(
                        PromptKind::Stale,
                        &format!("{name} has changed on disk: overwrite it?"),
                        "",
                    ));
                    return Outcome::Redraw;
                }
                self.write_here()
            }
            _ => {
                // `q` is the key a reader reaches for without being told, and it leaves the same way
                // the table's quit does
                if character == Some('q') {
                    if self.autosave && self.named() && !self.session.dirty {
                        self.release_claim();
                        return Outcome::Quit;
                    }
                    if self.session.dirty {
                        self.prompt =
                            Some(Prompt::new(PromptKind::Quit, "Save modified buffer?", ""));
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
        let pairs = self.pairs();
        let actions = keys::action_chords(&pairs, "input");
        match keys::action_for(&actions, chord) {
            Some(action) => {
                // a width is a question the shell asks, not something the cell can answer
                if action == "justify" {
                    let width = self.session.document.justify.unwrap_or(self.justify_width);
                    let mut prompt = Prompt::new(
                        PromptKind::Justify,
                        "Justify to width: ",
                        &width.to_string(),
                    );
                    prompt.preselect = true;
                    self.prompt = Some(prompt);
                    return Outcome::Redraw;
                }
                self.session.edit_action(&action);
                if self.session.editing.is_none() {
                    self.release_claim();
                }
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

    /// Write the map and say so, or say why it could not be written.
    fn write_here(&mut self) -> bool {
        // a file that is not a map is not a question but a refusal: saving over it would replace
        // whatever the reader has there with a map they never meant to put there
        if let Some(refusal) = self.write_refusal() {
            self.say(refusal, Severity::Error, FAILURE);
            return false;
        }
        match self.save() {
            Ok(()) => {
                self.session.mark_saved();
                let name = self.path.file_name().map_or_else(
                    || self.path.to_string_lossy().into_owned(),
                    |name| name.to_string_lossy().into_owned(),
                );
                self.say(
                    format!("wrote {} nodes to {name}", self.session.document.count()),
                    Severity::Information,
                    NOTE,
                );
                true
            }
            Err(error) => {
                self.say(
                    format!("could not write {}: {error}", self.path.to_string_lossy()),
                    Severity::Error,
                    FAILURE,
                );
                false
            }
        }
    }

    /// Walk the matches, and say why nothing happened when nothing does.
    fn walk_match(&mut self, delta: i32) -> bool {
        if self.session.query.trim().is_empty() {
            self.say(
                "nothing to find: ^F searches first",
                Severity::Warning,
                NOTE,
            );
            return false;
        }
        if self.session.matches.is_empty() {
            let query = self.session.query.clone();
            self.say(format!("no match for '{query}'"), Severity::Warning, NOTE);
            return false;
        }
        self.session.jump_to_match(delta)
    }

    /// Whether the cell the keys are on is the map's root, which cannot be cut or deleted.
    fn cursor_is_root(&self) -> bool {
        match self.session.panel.as_ref() {
            Some(panel) => panel.selection.selected == spoider_session::panel::ROOT,
            None => self.session.selection.selected == self.session.document.root.id,
        }
    }

    /// Why this map cannot be written to the path it names, in the words the bar uses, or `None`.
    ///
    /// The check is the reference's: only a file that exists and is a file is examined, so a name
    /// nothing lives at is written, and a directory is left for the filesystem to refuse.
    fn write_refusal(&self) -> Option<String> {
        if !self.named() || !self.path.exists() || !self.path.is_file() {
            return None;
        }
        let reason = not_a_map(&self.path)?;
        Some(format!(
            "{} {reason}; write somewhere else",
            name_of(&self.path)
        ))
    }

    /// Whether writing here would replace a map that is not the one being edited.
    ///
    /// Saving a map over its own file is what `^S` is for and never asks; replacing somebody's other
    /// map is a question, because a map is the most valuable file in reach.
    fn would_bury(&self, target: &Path) -> bool {
        if self.named() && same_file(&self.path, target) {
            return false;
        }
        if !target.is_file() || not_a_map(target).is_some() {
            return false;
        }
        true
    }

    /// Write the map where the shell says it lives, with the cursor where the reader left it.
    ///
    /// The file carries the cursor, so a map reopened puts the reader back: the live one, which is
    /// the panel's while the panel has the keys. A buffer with no file yet cannot be written, and
    /// says so rather than writing a file called nothing.
    pub fn save(&mut self) -> std::io::Result<()> {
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
        let text = document.to_json();
        std::fs::write(&self.path, &text)?;
        self.seen = Some(text.into_bytes());
        self.base = Some(document);
        self.stamp = self.file_stamp();
        self.hashed_at = Instant::now();
        self.needs_manual_save = false;
        Ok(())
    }

    /// The keys that are live in the place the keys are, as one row or two.
    /// The keys that are live, in the old program's order.
    ///
    /// The order is a decision, not the order the tables happen to be in: child and sibling first,
    /// then leaving and writing, then the edits, then the layout keys a reader reaches for least.
    /// It lives here because the bar is the one place a reader meets the whole keyboard at once,
    /// and a key that moves around from one screen to the next has to be found twice.
    #[must_use]
    pub fn footer(&self, width: i32) -> Vec<chrome::Row> {
        let hints = self.hints();
        // A prompt takes every key while it is up, so `info`, `config` and `help` would be three
        // keys promising something they cannot do; they are not drawn beside it. The bar keeps the
        // height the map's own keys need, corner and all, so nothing moves when the prompt closes.
        let pinned = if self.prompt.is_some() {
            Vec::new()
        } else {
            self.pinned()
        };
        // the bar keeps a column of air at each edge, as the reference does: the keys are packed
        // from the left of the column after it, not from the edge of the screen
        let rows = chrome::footer((width - 2).max(1), &hints, &pinned);
        rows.into_iter()
            .map(|row| {
                let mut padded: chrome::Row = vec![(" ".to_owned(), String::new())];
                padded.extend(row);
                padded.push((" ".to_owned(), String::new()));
                padded
            })
            .collect()
    }

    /// The hints for whatever has the keys right now.
    fn hints(&self) -> Vec<(String, String)> {
        if let Some(prompt) = self.prompt.as_ref() {
            // undo and redo are the ones a reader has while typing, which is the input mode's
            // keymap rather than the map's
            let chords = self.chords("input");
            let chord = |action: &str| {
                chords
                    .get(action)
                    .and_then(|listed| listed.first())
                    .cloned()
                    .unwrap_or_default()
            };
            return prompt_hints(prompt.kind, &chord("undo"), &chord("redo"));
        }
        if self.page.is_some() {
            return page_hints(self.page_top + 1 < self.page_rows());
        }
        if self.session.editing.is_some() {
            return edit_hints();
        }
        if self.session.find_mode {
            return find_hints();
        }
        self.command_hints()
    }

    /// The map's own bar: every key the tables mark as worth showing, ranked.
    fn command_hints(&self) -> Vec<(String, String)> {
        let panel = self.session.panel.is_some();
        let mut listed: Vec<(usize, usize, String, String)> = Vec::new();
        let mut order = 0;
        for binding in keys::SHARED.iter().chain(keys::COMMAND.iter()) {
            if !binding.show {
                continue;
            }
            // autosave writes for the reader until it cannot: a key that is not needed is a key
            // that takes the place of one that is
            if binding.action == "save" && self.autosave && !self.needs_manual_save {
                continue;
            }
            let Some(chord) = self
                .chords("command")
                .get(binding.action)
                .and_then(|listed| listed.first())
                .cloned()
            else {
                continue;
            };
            if chord.is_empty() {
                continue;
            }
            let label = if panel && binding.action == "toggle_stack" {
                "hide stack"
            } else {
                binding.label
            };
            let rank = BAR_ORDER
                .iter()
                .position(|known| *known == binding.id)
                .unwrap_or(BAR_ORDER.len());
            listed.push((rank, order, chrome::key_cap(&chord), label.to_owned()));
            order += 1;
        }
        listed.sort_by_key(|(rank, order, _, _)| (*rank, *order));
        listed
            .into_iter()
            .map(|(_, _, cap, label)| (cap, label))
            .collect()
    }

    /// How long the caret sits still before it starts blinking, and how long each half of the
    /// blink lasts. The reference's two numbers, so a caret looks the same in both.
    pub const CARET_IDLE: Duration = Duration::from_millis(600);
    pub const CARET_BLINK: Duration = Duration::from_millis(500);
    /// How often the loop wakes to look at the caret while one is being typed in.
    pub const BLINK_TICK: Duration = Duration::from_millis(100);

    /// Whether the caret is lit, which it is while it is being typed and after:
    /// solid for a moment, then one half-second on and one off.
    ///
    /// Worked out from the clock rather than remembered as a phase, so a keypress restarts the
    /// cycle exactly where the eye expects it: solid, immediately.
    #[must_use]
    pub fn caret_lit(&self) -> bool {
        if !self.blink_cursor || self.session.editing.is_none() {
            return true;
        }
        let still = self.caret_moved_at.elapsed();
        if still < Self::CARET_IDLE {
            return true;
        }
        let blinked = (still - Self::CARET_IDLE).as_millis() / Self::CARET_BLINK.as_millis();
        blinked % 2 == 0
    }

    /// When the loop next has to look at the caret, while one is blinking.
    #[must_use]
    pub fn blink_deadline(&self) -> Option<Instant> {
        (self.blink_cursor && self.session.editing.is_some())
            .then(|| Instant::now() + Self::BLINK_TICK)
    }

    /// Note that the caret moved: it is solid from here, and counts its stillness from now.
    pub fn caret_moved(&mut self) {
        self.caret_moved_at = Instant::now();
    }

    /// The grid with the caret taken out, when the blink has it dark this moment.
    fn lit(&self, mut grid: spoider_core::grid::Grid) -> spoider_core::grid::Grid {
        if !self.caret_lit() {
            grid.caret = None;
        }
        grid
    }

    /// The last place a page may start: where its final line reaches the bottom of the window.
    fn page_max_top(&self) -> usize {
        self.page_rows().saturating_sub(self.page_room.max(1))
    }

    /// Ask where to write, offering the name with the suffix already on it and the caret just
    /// before it, so the first keystroke edits the name and the suffix stays put.
    fn open_write_prompt(&mut self) {
        let name = if self.named() {
            self.path.to_string_lossy().into_owned()
        } else {
            ".spoider".to_owned()
        };
        let caret = name
            .strip_suffix(".spoider")
            .map_or(name.chars().count(), |head| head.chars().count());
        let mut prompt = Prompt::new(PromptKind::Write, "File name to write: ", &name);
        prompt.buffer.caret = caret;
        prompt.buffer.goal = None;
        self.prompt = Some(prompt);
    }

    /// The keymap as the tables take it.
    fn pairs(&self) -> Vec<(&str, &str)> {
        self.keymap
            .iter()
            .map(|(id, chords)| (id.as_str(), chords.as_str()))
            .collect()
    }

    /// Every chord an action answers to in one mode, the reader's own first.
    fn chords(&self, mode: &str) -> keys::Chords {
        keys::chords_by_id(&self.pairs(), mode)
    }

    /// The two keys that are always in the corner: what the map is made of, and how to leave.
    fn pinned(&self) -> Vec<(String, String)> {
        if self.page.is_some() {
            // a page answers every key: its own keys need the width more than three keys that
            // already work from anywhere
            return Vec::new();
        }
        PINNED
            .iter()
            .map(|(chord, label)| ((*chord).to_owned(), (*label).to_owned()))
            .collect()
    }

    /// The height above which a window has rows to spare, and so keeps a row of air under the header
    /// and above the keys. Below it every row is content and the air goes first.
    const ROOMY_HEIGHT: i32 = 30;

    /// How many rows the map's own bar needs at this width, which is how tall the bar area is
    /// whatever mode is showing in it.
    fn map_bar_rows(&self, width: i32) -> usize {
        let hints = self.command_hints();
        let pinned = self.pinned();
        chrome::footer((width - 2).max(1), &hints, &pinned).len()
    }

    /// How many rows the page holds, which is what tells the bar whether to name the page keys.
    fn page_rows(&self) -> usize {
        self.page.as_ref().map_or(0, |page| page.rows.len())
    }

    /// The line above the map: what this is, where it is, and how much of it there is.
    #[must_use]
    pub fn top(&self, width: i32) -> chrome::Row {
        // the cells while the map has the keys, the cuts while the panel does, the matches while
        // the find does: the colour is the reader's answer to "where am I"
        let panel = self.session.panel.is_some();
        let mut counts: Vec<(String, bool)> =
            vec![(worded(self.session.document.count(), "cell"), !panel)];
        // always shown, zero included: a count that comes and goes is harder to read than one that
        // sits at zero, and an empty stack is a fact about the document too
        let cuts = worded(self.session.stack_depth(), "cut");
        counts.push((format!("{cuts} in stack"), panel));
        if self.session.selection.is_set() {
            counts.push((
                format!("{} picked", self.session.selection.picks.len()),
                true,
            ));
        }
        if !self.session.query.trim().is_empty() {
            counts.push((
                worded_as(self.session.matches.len(), "match", "matches"),
                self.session.find_mode,
            ));
        }
        let where_ = if self.named() {
            self.path.to_string_lossy().into_owned()
        } else {
            "New Buffer".to_owned()
        };
        // the line keeps the same column of air at each edge as the keys below it, so the name and
        // the counts line up with the bar rather than with the screen
        let mut row = chrome::top_bar(
            (width - 2).max(1),
            env!("CARGO_PKG_VERSION"),
            &where_,
            &counts,
            self.session.dirty,
        );
        row.insert(0, (" ".to_owned(), String::new()));
        row
    }

    /// The picture, the panel beside it and the bars, at the size the terminal gave.
    pub fn frame(
        &mut self,
        out: &mut impl std::io::Write,
        size: (u16, u16),
    ) -> std::io::Result<()> {
        let width = i32::from(size.0.max(1));
        let height = i32::from(size.1.max(3));
        self.width = width;
        // a page is laid out for the width it is drawn at: a resize lays it out again
        if self.page.as_ref().is_some_and(|page| page.width != width) {
            self.page = Some(Page::help(width, &self.keymap));
        }
        // the row the last frame left a band or a prompt on is blanked first, so what is drawn
        // under it this time is what the reader sees rather than what was there before
        if let Some(row) = self.notice_row.take() {
            paint::paint_line(out, "", row, width, "")?;
        }
        // a reader who hid the bar gets those rows back for the map, and nothing is painted there
        let rows = if self.hide_footer {
            Vec::new()
        } else {
            self.footer(width)
        };
        // The bar keeps the height the map's own keys need, whatever it is showing: a mode with one
        // row of keys does not push the map down and up again every time it opens, and a bar that
        // grew into the row above it would hide what was there.
        let tall = i32::try_from(rows.len().max(self.map_bar_rows(width)).max(1)).unwrap_or(1);
        let tall = if self.hide_footer { 0 } else { tall };
        // A tall window keeps a row of air under the header and another above the keys: a map
        // pressed against either reads as part of the frame. Below that height every row is
        // content, so the air goes first.
        let air = i32::from(height > Self::ROOMY_HEIGHT);
        let first_footer = height - tall;
        let map_top = 1 + air;
        let picture = (first_footer - air - map_top).max(1);
        // The two rows of air belong to the frame and not to the map, so nothing else paints them:
        // they are cleared here, every frame. A window that grew would otherwise keep the cell that
        // sat in the air row a moment ago, and a window that shrank would keep the map's old last
        // row under the bar. The row above the keys is the band a notice or a prompt borrows, and it
        // is cleared first so a sentence that has gone cannot leave a tail beside the next one.
        if air > 0 {
            paint::paint_line(out, "", 1, width, "")?;
        }
        paint::paint_line(
            out,
            "",
            u16::try_from((first_footer - 1).max(1)).unwrap_or(1),
            width,
            "",
        )?;
        match self.page.as_ref() {
            Some(page) => {
                // a page is its own lines, the way the reference draws it: no frame, and the words
                // start at the top left of the map's own area
                let top = self.page_top.min(page.rows.len().saturating_sub(1));
                // a page starts where the map's cells start, which is below the row of air a tall
                // window keeps; the air stays, the page does not spend a line on it
                let first = u16::try_from(map_top).unwrap_or(1);
                // the page paints the map's own area, and stops there: the row above the keys is
                // the panel's own air, not a line of the page
                let height = usize::try_from(picture - 1 + air).unwrap_or(1).max(1);
                // scrolling counts one row more than is painted, which is the row the panel keeps
                // for air; that is why both programs come to rest on the same line at the end
                self.page_room = usize::try_from(picture + air).unwrap_or(1).max(1);
                for index in 0..height {
                    let row = page.rows.get(top + index);
                    match row {
                        Some(row) => paint::paint_segments(
                            out,
                            row,
                            first + u16::try_from(index).unwrap_or(0),
                            width,
                        )?,
                        None => paint::paint_line(
                            out,
                            "",
                            first + u16::try_from(index).unwrap_or(0),
                            width,
                            "",
                        )?,
                    }
                }
            }
            None => self.picture(out, width, picture, map_top)?,
        }
        if self.show_properties && self.page.is_none() {
            // the one thing in the program that floats: a panel that pushed the cells around would
            // cost the space it exists to describe
            let sections = spoider_session::properties::sections(
                &self.session,
                &self.path,
                self.autosave,
                self.hot_reload,
            );
            let body = spoider_session::properties::lines(&sections);
            paint::paint_box(out, &body, width, picture, map_top, "bright_black")?;
        }
        paint::paint_segments(out, &self.top(width), 0, width)?;
        let first = u16::try_from(first_footer).unwrap_or(0);
        for (index, row) in rows.iter().enumerate() {
            paint::paint_segments(out, row, first + u16::try_from(index).unwrap_or(0), width)?;
        }
        // a mode with fewer rows of keys leaves the rest of the bar's height empty, and empty means
        // empty: the keys of the mode before it would otherwise sit there as if they still worked
        for index in rows.len()..usize::try_from(tall).unwrap_or(0) {
            paint::paint_line(
                out,
                "",
                first + u16::try_from(index).unwrap_or(0),
                width,
                "",
            )?;
        }
        // the row above the bar, which a notice or a prompt borrows for one line at a time
        let band_row = u16::try_from((first_footer - 1).max(1)).unwrap_or(0);
        if let Some(notice) = self
            .notice
            .as_ref()
            .filter(|_| self.prompt.is_none())
            .cloned()
        {
            // a sentence that cannot fit is cut by an ellipsis rather than run off the edge: the
            // reader is told there is more, and the band stops where the window does
            let room = usize::try_from((width - 2).max(4)).unwrap_or(4);
            let text = if spoider_core::text_width(&notice.text) > room {
                spoider_core::clip_head(&notice.text, room)
            } else {
                notice.text.clone()
            };
            let band = (i32::try_from(spoider_core::text_width(&text)).unwrap_or(0) + 2).min(width);
            let x = u16::try_from(((width - band) / 2).max(0)).unwrap_or(0);
            paint::paint_at(
                out,
                &[(format!(" {text} "), notice.style.to_owned())],
                x,
                band_row,
                band,
            )?;
            self.notice_row = Some(band_row);
        }
        if let Some(prompt) = self.prompt.as_ref() {
            // The whole line is a band, so the question stands out against the map above it, and
            // the caret is the one cell of the band left plain: a hole you can see, where a
            // reversed caret on a reversed background would vanish.
            let text = prompt.text();
            let chars: Vec<char> = text.chars().collect();
            let caret = prompt.buffer.caret.min(chars.len());
            let before: String = chars[..caret].iter().collect();
            paint::paint_line(
                out,
                &format!(" {}{}", prompt.label, text),
                band_row,
                width,
                if prompt.preselect { "" } else { "reverse" },
            )?;
            // the label carries its own trailing space: the answer begins where the label ends
            let mut column =
                1 + spoider_core::text_width(&prompt.label) + spoider_core::text_width(&before);
            column = column.min(usize::try_from(width.saturating_sub(1)).unwrap_or(0));
            // the hole shows the letter under the caret, or a blank past the last one: a hole
            // that blanked the letter would read as the letter having been deleted
            let under: String = chars
                .get(caret)
                .map_or_else(String::new, |ch| ch.to_string());
            paint::paint_at(
                out,
                &[(format!("{under} "), String::new())],
                u16::try_from(column).unwrap_or(0),
                band_row,
                1,
            )?;
            self.notice_row = Some(band_row);
        }
        Ok(())
    }

    /// The map, and the panel beside it, starting `top` rows down from the first line.
    fn picture(
        &mut self,
        out: &mut impl std::io::Write,
        width: i32,
        height: i32,
        top: i32,
    ) -> std::io::Result<()> {
        let first = u16::try_from(top).unwrap_or(1);
        // a tall window keeps a row of air above the keys; a short one has no row to spare, and the
        // panel's list runs all the way down to the bar
        let air = i32::from(top > 1);
        let panel_width = self
            .session
            .panel
            .as_ref()
            .map_or(0, |panel| draw::stack_column(panel.layout().width, width));
        if panel_width <= 0 {
            let (grid, camera) = crate::draw::draw(&self.session, width, height);
            let grid = self.lit(grid);
            return paint::paint(out, &grid, camera, width, height, first);
        }
        // the map keeps the rest of the columns: the panel is a look at the stack, and the map it was
        // cut from is still the thing being worked on. The panel's own width includes the divider,
        // which is the first column of it.
        // the panel may take the whole window: at that width the wall is its first column and the
        // map is not on the screen at all, which is what the reference does rather than keeping a
        // column of map nobody can read
        let wall = (width - panel_width).max(0);
        // the last column of the panel is the scrollbar's: a stack taller than the screen puts a
        // track and a thumb there, and a stack that fits leaves it blank. The entries are laid out
        // and painted inside the columns before it, three short of the column's width, one for the
        // wall and one on each side of the words.
        let inner = (panel_width - 3).max(1);
        let Some((panel_grid, panel_camera)) = draw_panel(&self.session, inner, height - 2) else {
            let (grid, camera) = crate::draw::draw(&self.session, width, height);
            let grid = self.lit(grid);
            return paint::paint(out, &grid, camera, width, height, first);
        };
        let (grid, camera) = crate::draw::draw(&self.session, wall, height);
        let grid = self.lit(grid);
        paint::paint_region(out, &grid, camera, 0, wall, first, height)?;
        // the column is cleared before anything is drawn in it: the map was drawn across it a
        // moment ago, and a bubble that does not reach the edge would otherwise leave the map
        // showing through between the entries
        let blank: chrome::Row = vec![(
            " ".repeat(usize::try_from(panel_width.max(0)).unwrap_or(0)),
            String::new(),
        )];
        for row in 0..height - air {
            paint::paint_at(
                out,
                &blank,
                u16::try_from(wall).unwrap_or(0),
                first + u16::try_from(row).unwrap_or(0),
                panel_width,
            )?;
        }
        // the wall and one column of air: the panel keeps its text off the divider, and the air
        // also clears whatever the map drew there before the panel opened
        let seam: chrome::Row = vec![("│ ".to_owned(), "dim".to_owned())];
        for row in 0..height {
            let y = first + u16::try_from(row).unwrap_or(0);
            paint::paint_at(out, &seam, u16::try_from(wall).unwrap_or(0), y, 2)?;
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
            u16::try_from(wall + 2).unwrap_or(0),
            first,
            panel_width - 2,
        )?;
        // the row under the title is the panel's own air: nothing else paints it, and the map that
        // was drawn there before the panel opened would otherwise still be showing
        paint::paint_at(
            out,
            &[(
                " ".repeat(usize::try_from(panel_width - 2).unwrap_or(0)),
                String::new(),
            )],
            u16::try_from(wall + 2).unwrap_or(0),
            first + 1,
            panel_width - 2,
        )?;
        // the panel's rows begin under its title and one row of air, and neither is a row the list
        // may paint on: a list hard against its title reads as part of it
        // in a tall window the last row of the panel's column is the air above the keys, and the
        // list stops short of it; a short window has no such row and the list fills to the bar
        paint::paint_region(
            out,
            &panel_grid,
            panel_camera,
            u16::try_from(wall + 2).unwrap_or(0),
            inner,
            first + 2,
            height - 2 - air,
        )?;
        // A stack taller than the column gets a bar down its last column: a track for the whole
        // stack and a thumb for the part of it on the screen. A stack that fits has no bar at all,
        // because a bar that always sat there would say a picture continues when it does not.
        let stacked = self
            .session
            .panel
            .as_ref()
            .map(|panel| panel.layout().height);
        if let Some(stacked) = stacked.filter(|stacked| *stacked > height - 1) {
            let track = height - 1;

            let column = u16::try_from(width - 1).unwrap_or(0);
            for row in 1..height {
                paint::paint_at(
                    out,
                    &[("│".to_owned(), "bright_black".to_owned())],
                    column,
                    first + u16::try_from(row).unwrap_or(0),
                    1,
                )?;
            }
            // the thumb is as long a share of the track as the list is of the stack, and it stands
            // where the list stands: the first row on the screen over the last row the stack can
            // start on. Both are measured in the list's own rows, which is what the picture shows.
            let visible = (height - 2 - air).max(1);
            let length = (f64::from(track) * f64::from(visible) / f64::from(stacked))
                .round()
                .max(1.0) as i32;
            let span = (stacked - visible).max(1);
            let first_row = panel_camera.y.clamp(0, span);
            let at = 1
                + ((f64::from(track - length) * f64::from(first_row) / f64::from(span)).round()
                    as i32);
            for row in at..(at + length).min(height) {
                paint::paint_at(
                    out,
                    &[("█".to_owned(), "bright_white".to_owned())],
                    column,
                    first + u16::try_from(row).unwrap_or(0),
                    1,
                )?;
            }
        }
        Ok(())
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

/// The order the bar puts its hints in, most wanted first.
///
/// Child and sibling lead because a map is made of them; then leaving, saving and writing, because
/// they are the way out and the way back; then the edits; then the layout keys, which are reached
/// for least. A key missing from this list goes after the rest, in table order.
const BAR_ORDER: [&str; 23] = [
    "add_child",
    "add_sibling",
    "quit",
    "save",
    "write",
    "undo",
    "redo",
    "copy",
    "search",
    "edit",
    "mark",
    "set_marks",
    "justify",
    "delete",
    "cut",
    "paste",
    "toggle_stack",
    "fold",
    "select_all",
    "layout",
    "colours",
    "spacing_more",
    "spacing_less",
];

/// The keys in the bottom corner, whatever the bar says beside them: what the map is made of, what
/// the program is set to, and how to read the keys it cannot fit. They never move, so a reader
/// learns them once.
const PINNED: [(&str, &str); 3] = [(",", "info"), (".", "config"), ("?", "help")];

/// The bar while typing: every way out of the cell, and what the keys in it do.
///
/// All the chords of an action are shown, so a key that can be left two ways reads as both of them.
/// A row whose actions all lost their chords is dropped: a label with no key in front of it reads
/// as furniture.
const EDIT_HINTS: [(&[&str], &str); 8] = [
    (&["finish_cell"], "done"),
    (&["insert_line_break"], "new line"),
    (&["discard_cell"], "cancel"),
    (&["cut"], "cut"),
    (&["paste"], "paste"),
    (&["justify"], "justify"),
    (&["toggle_overwrite"], "overwrite"),
    (&["caret_left", "caret_right"], "move"),
];

/// The keys of a prompt, worded the way that prompt asked its question.
fn prompt_hints(kind: PromptKind, undo: &str, redo: &str) -> Vec<(String, String)> {
    let entry = |cap: &str, label: &str| (cap.to_owned(), label.to_owned());
    match kind {
        PromptKind::Search => vec![
            entry("⏎", "search"),
            entry("esc/^C", "cancel"),
            entry("↑↓", "earlier searches"),
        ],
        // a yes/no question is answered by the key itself, so the bar names the answers; escaping
        // the save question means staying, which is not the same as discarding, so the two keys
        // are named apart here and together on the question where they do the same thing
        PromptKind::Quit => vec![
            entry("y", "save"),
            entry("n", "discard"),
            entry("esc", "cancel"),
        ],
        PromptKind::Stale | PromptKind::Overwrite => {
            vec![entry("y", "overwrite"), entry("esc/n", "cancel")]
        }
        PromptKind::Write | PromptKind::Marks | PromptKind::Justify => {
            // the marks prompt saves a set, so its key says so; a write and a justify name the
            // thing they do
            let verb = match kind {
                PromptKind::Write => "write",
                PromptKind::Marks => "save",
                _ => "justify",
            };
            let mut hints = vec![entry("⏎", verb), entry("esc/^C", "cancel")];
            // the chords come from the input keymap, which is the one place either is written: an
            // empty chord is unbound, and an action with no key gets no cap rather than a guess
            for (chord, name) in [(undo, "undo"), (redo, "redo")] {
                if !chord.is_empty() {
                    hints.push((chrome::key_cap(chord), name.to_owned()));
                }
            }
            hints.push(entry("Sh-←→", "select"));
            hints
        }
    }
}

/// The bar while a page has the keys: how to close it, and how to read the rest.
///
/// Any key closes it, so the closing word is always there; the scroll keys are named only when the
/// page runs past the screen, since a page that fits needs no help being read.
fn page_hints(long: bool) -> Vec<(String, String)> {
    let mut hints = vec![("esc".to_owned(), "close".to_owned())];
    if long {
        hints.push(("pgup/pgdn".to_owned(), "scroll".to_owned()));
    }
    hints
}

/// The bar while a find is open: walk the matches, or leave and forget them.
fn find_hints() -> Vec<(String, String)> {
    let mut hints: Vec<(String, String)> = Vec::new();
    for (action, label) in [("next_match", "next"), ("previous_match", "prev")] {
        let binding = keys::SHARED
            .iter()
            .chain(keys::COMMAND.iter())
            .find(|binding| binding.action == action);
        if let Some(chord) = binding.and_then(|found| found.key.split(',').next()) {
            if !chord.is_empty() {
                hints.push((chrome::key_cap(chord), label.to_owned()));
            }
        }
    }
    hints.push(("esc".to_owned(), "done".to_owned()));
    hints
}

/// The bar while a cell is being typed into, with every chord read from the input table.
fn edit_hints() -> Vec<(String, String)> {
    let mut hints: Vec<(String, String)> = Vec::new();
    for (actions, label) in EDIT_HINTS {
        let mut caps: Vec<String> = Vec::new();
        for action in actions {
            for binding in keys::INPUT.iter().chain(keys::SHARED.iter()) {
                if binding.action != *action {
                    continue;
                }
                for chord in binding.key.split(',') {
                    if !chord.is_empty() {
                        caps.push(chrome::key_cap(chord));
                    }
                }
            }
        }
        if !caps.is_empty() {
            hints.push((caps.join("/"), label.to_owned()));
        }
    }
    hints
}

/// What a chord means to a prompt's line: the same verbs a cell's buffer answers.
///
/// The chords come from the tables, so a chord the reader rebound works in a prompt as it does in a
/// cell, rather than in the one spelling this file happens to carry.
fn prompt_action(chord: &str) -> Option<&'static str> {
    for binding in keys::SHARED.iter().chain(keys::INPUT.iter()) {
        if binding.key.split(',').any(|written| written == chord) {
            return Some(binding.action);
        }
    }
    None
}

/// One key against a prompt's line. Returns nothing: the caller redraws either way.
fn edit_prompt(prompt: &mut Prompt, chord: &str, character: Option<char>) {
    let buffer = &mut prompt.buffer;
    let extend = chord.starts_with("shift+");
    let bare = chord.strip_prefix("shift+").unwrap_or(chord);
    match chord {
        "backspace" => buffer.backspace(),
        "alt+backspace" => buffer.delete_word_before(),
        "delete" | "alt+d" | "alt+delete" => {
            if chord == "delete" {
                buffer.delete();
            } else {
                buffer.delete_word_after();
            }
        }
        "left" | "ctrl+b" => buffer.left(extend),
        "right" | "ctrl+f" => buffer.right(extend),
        "ctrl+left" => buffer.word_left(extend),
        "ctrl+right" => buffer.word_right(extend),
        "home" | "ctrl+a" | "ctrl+home" => buffer.home(extend),
        "end" | "ctrl+e" | "ctrl+end" => buffer.end(extend),
        "pageup" => buffer.page_up(extend),
        "pagedown" => buffer.page_down(extend),
        "up" | "down" => recall(prompt, chord == "up"),
        _ if extend && matches!(bare, "left" | "right" | "home" | "end") => {}
        _ => match prompt_action(chord) {
            Some("undo") => {
                buffer.undo();
            }
            Some("redo") => {
                buffer.redo();
            }
            _ => {
                if let Some(ch) = character {
                    if ch.is_control() {
                        return;
                    }
                    // the value offered was drawn selected: typing replaces it
                    if prompt.preselect {
                        buffer.select_all();
                        prompt.preselect = false;
                    }
                    buffer.insert(&ch.to_string());
                }
            }
        },
    }
}

/// Step through the earlier answers this prompt keeps, newest first, then back to a blank line.
fn recall(prompt: &mut Prompt, older: bool) {
    if prompt.recall.is_empty() {
        return;
    }
    let next = match (prompt.at, older) {
        (None, true) => Some(0),
        (Some(at), true) => Some((at + 1).min(prompt.recall.len() - 1)),
        (Some(at), false) => at.checked_sub(1),
        (None, false) => None,
    };
    prompt.at = next;
    let line = next
        .and_then(|at| prompt.recall.get(at).cloned())
        .unwrap_or_default();
    prompt.set_text(&line);
    prompt.buffer.document_end(false);
}

/// Whether two documents say the same thing, with the cursor left out.
///
/// A save writes the cursor as well as the map, so a peer's save moves this file even when nothing
/// in the map changed. Comparing content lets the cursor be copied over quietly instead of reloading
/// a buffer and taking its undo history for that.
fn same_map(a: &spoider_core::Document, b: &spoider_core::Document) -> bool {
    fn bare(mut document: spoider_core::Document) -> spoider_core::Document {
        document.cursor.clear();
        clear_previews(&mut document.root);
        document.cut.iter_mut().for_each(clear_previews);
        document
    }
    fn clear_previews(node: &mut spoider_core::Node) {
        node.preview = None;
        node.children.iter_mut().for_each(clear_previews);
    }
    bare(a.clone()) == bare(b.clone())
}

/// The name a path goes by, for a sentence about it.
fn name_of(path: &Path) -> String {
    path.file_name().map_or_else(
        || path.to_string_lossy().into_owned(),
        |name| name.to_string_lossy().into_owned(),
    )
}

/// A file that is too big to be a map: the reference's own ceiling, and its reason is that a file
/// this size is not one of ours to replace.
const NOT_A_MAP_LIMIT: u64 = 64 * 1024 * 1024;

/// What is wrong with an existing file, phrased to follow its name, or `None` when it is a map.
///
/// One clause, and no parser output: what the reader needs is that this is not a file of theirs to
/// replace, not what the JSON reader made of its first line.
fn not_a_map(path: &Path) -> Option<String> {
    if path.is_dir() {
        return Some("is a directory".to_owned());
    }
    match std::fs::metadata(path) {
        Ok(meta) if meta.len() > NOT_A_MAP_LIMIT => {
            Some("already exists and is too large to read".to_owned())
        }
        Ok(_) => match spoider_core::Document::load(path) {
            Ok(_) => None,
            Err(_) => Some("already exists and is NOT a spoider map".to_owned()),
        },
        Err(error) => Some(format!("already exists and cannot be read: {error}")),
    }
}

/// Whether two paths name the same file, as the filesystem decides it rather than as they are
/// spelled: a link and the file it names are one file.
fn same_file(one: &Path, other: &Path) -> bool {
    match (std::fs::canonicalize(one), std::fs::canonicalize(other)) {
        (Ok(one), Ok(other)) => one == other,
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn shell() -> Shell {
        let document = spoider_core::Document::empty(spoider_core::Node {
            id: "root".to_owned(),
            text: "a map".to_owned(),
            ..spoider_core::Node::default()
        });
        Shell::new_buffer(Session::new(document))
    }

    #[test]
    fn the_bar_lists_the_map_keys_in_the_old_programs_order() {
        let shell = shell();
        let caps: Vec<String> = shell.hints().into_iter().map(|(cap, _)| cap).collect();
        // the reference's own ranking: making cells first, then the way out, then the edits
        assert_eq!(
            caps,
            vec![
                "⇥", "⏎", "^X", "^S", "^O", "^Z", "^R", "M-6", "^F", "e", "w", "^W", "^J", "^D",
                "^K", "^U", "p", "t", "^L", "c", "=", "-"
            ],
            "the bar's keys and their order are a decision, not the table's own order"
        );
    }

    /// A shell whose map has a cut waiting, so the panel has something to open on.
    fn with_a_cut() -> Shell {
        let mut document = spoider_core::Document::empty(spoider_core::Node {
            id: "root".to_owned(),
            text: "a map".to_owned(),
            ..spoider_core::Node::default()
        });
        document.cut.push(spoider_core::Node {
            id: "cut1".to_owned(),
            text: "parked".to_owned(),
            ..spoider_core::Node::default()
        });
        Shell::new_buffer(Session::new(document))
    }

    #[test]
    fn the_bar_renames_the_stack_key_while_the_panel_has_the_keys() {
        let mut shell = with_a_cut();
        shell.session.open_stack();
        let labels: Vec<String> = shell.hints().into_iter().map(|(_, label)| label).collect();
        assert!(
            labels.iter().any(|label| label == "hide stack"),
            "{labels:?}"
        );
        assert!(
            shell
                .footer(200)
                .iter()
                .any(|row| row.iter().any(|(text, _)| text.contains("hide stack"))),
            "the panel's bar says what the key does now"
        );
    }

    #[test]
    fn a_count_wears_the_colour_of_the_place_that_has_the_keys() {
        let mut shell = with_a_cut();
        // a count is lit while its own place has the keys: the cells while the map does, the cuts
        // while the panel does
        let style_of = |row: &chrome::Row, ends: &str| {
            row.iter()
                .find(|(text, _)| text.ends_with(ends))
                .map(|(_, style)| style.clone())
                .unwrap_or_default()
        };
        let top = shell.top(120);
        assert_eq!(
            style_of(&top, " cell"),
            chrome::STAT_ACTIVE_STYLE.to_owned()
        );
        assert_eq!(style_of(&top, "in stack"), chrome::STAT_STYLE.to_owned());
        shell.session.open_stack();
        let top = shell.top(120);
        assert_eq!(style_of(&top, " cell"), chrome::STAT_STYLE.to_owned());
        assert_eq!(
            style_of(&top, "in stack"),
            chrome::STAT_ACTIVE_STYLE.to_owned()
        );
    }

    #[test]
    fn a_notice_is_one_line_in_the_colour_of_its_meaning() {
        let mut shell = shell();
        shell.say("two\nlines\tand a tab", Severity::Warning, NOTE);
        let notice = shell.notice.as_ref().expect("something was said");
        assert_eq!(notice.text, "two lines and a tab");
        assert_eq!(notice.style, "bright_yellow reverse");
        assert!(notice.until.is_some(), "it is taken back after its time");
    }

    #[test]
    fn a_notice_runs_out_and_says_the_screen_must_be_drawn_again() {
        let mut shell = shell();
        shell.say("gone in a moment", Severity::Information, 0.0);
        assert!(shell.notice.is_some());
        assert!(shell.expire_notice(), "the screen has to be redrawn");
        assert!(shell.notice.is_none());
        assert!(!shell.expire_notice(), "nothing left to expire");
    }

    /// A file of its own, so a test can change it underneath the shell.
    fn on_disk(name: &str) -> (Shell, PathBuf) {
        let path = std::env::temp_dir().join(format!(
            "spoider-shell-{}-{name}.spoider",
            std::process::id()
        ));
        std::fs::write(
            &path,
            "{\"version\":1,\"root\":{\"id\":\"r\",\"text\":\"a map\",\"children\":[]}}",
        )
        .unwrap();
        let document = spoider_core::Document::load(&path).unwrap();
        (Shell::new(Session::new(document), path.clone()), path)
    }

    #[test]
    fn a_file_changed_by_someone_else_is_noticed_and_writing_updates_what_we_saw() {
        let (mut shell, path) = on_disk("stale");
        assert!(!shell.disk_changed(), "it is the file we opened");
        std::fs::write(
            &path,
            "{\"version\":1,\"root\":{\"id\":\"r\",\"text\":\"theirs\",\"children\":[]}}",
        )
        .unwrap();
        assert!(shell.disk_changed(), "another instance has been at it");
        shell.session.dirty = true;
        assert!(shell.save().is_ok());
        assert!(!shell.disk_changed(), "what we wrote is what we remember");
        let _ = std::fs::remove_file(&path);
    }

    /// A map whose file says `on_disk`, with the buffer holding `in_buffer`: both sides changed it
    /// since the base they share, which is what a merge is for.
    fn both_sides_changed(name: &str, in_buffer: &str, on_disk: &str) -> (Shell, PathBuf) {
        let path = std::env::temp_dir().join(format!(
            "spoider-merge-{}-{name}.spoider",
            std::process::id()
        ));
        let map = |text: &str| {
            let mut json = String::from(
                "{\"version\":1,\"root\":{\"id\":\"r\",\"text\":\"root\",\"children\":[",
            );
            json.push_str("{\"id\":\"one\",\"text\":\"first\"},");
            json.push_str(&format!("{{\"id\":\"two\",\"text\":\"{text}\"}}"));
            json.push_str("]}}");
            json
        };
        std::fs::write(&path, map("plain")).unwrap();
        let document = spoider_core::Document::load(&path).unwrap();
        let mut shell = Shell::new(Session::new(document), path.clone());
        shell.base = Some(spoider_core::Document::load(&path).unwrap());
        // our side: the second cell, changed in the buffer
        if let Some(cell) = shell.session.document.root.children.get_mut(1) {
            cell.text = in_buffer.to_owned();
        }
        shell.session.dirty = true;
        // their side: the same file, with the second cell changed there instead
        std::fs::write(&path, map(on_disk)).unwrap();
        (shell, path)
    }

    #[test]
    fn a_reload_keeps_what_both_sides_changed() {
        let (mut shell, path) = both_sides_changed("merge", "second, ours", "second, theirs");
        shell.hot_reload = true;
        assert!(shell.adopt(), "the screen changes");

        let texts: Vec<&str> = shell
            .session
            .document
            .root
            .children
            .iter()
            .map(|child| child.text.as_str())
            .collect();
        assert_eq!(texts, vec!["first", "second, ours"], "ours is kept");
        let written = std::fs::read_to_string(&path).unwrap();
        assert!(
            written.contains("second, ours"),
            "and written back: {written}"
        );
        assert!(!shell.session.dirty, "the file holds what the buffer holds");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_reload_of_a_file_only_the_peer_changed_keeps_the_peers_work() {
        let (mut shell, path) = both_sides_changed("reload", "second, ours", "second, theirs");
        // our side made no change at all, so there is nothing of ours to keep
        shell.session.dirty = false;
        if let Some(cell) = shell.session.document.root.children.get_mut(1) {
            cell.text = "plain".to_owned();
        }
        shell.hot_reload = true;
        assert!(shell.adopt(), "the screen changes");
        assert_eq!(
            shell.session.document.root.children[1].text,
            "second, theirs"
        );
        let said = shell
            .notice
            .as_ref()
            .map(|notice| notice.text.clone())
            .unwrap_or_default();
        assert!(said.starts_with("reloaded "), "{said:?}");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_file_that_stopped_being_a_map_is_not_written_over() {
        let (mut shell, path) = on_disk("notamap");
        std::fs::write(&path, "this is not a map\n").unwrap();
        let refusal = shell.write_refusal().expect("a refusal");
        assert!(
            refusal.ends_with("already exists and is NOT a spoider map; write somewhere else"),
            "{refusal:?}"
        );
        assert!(!shell.write_here(), "nothing is written");
        assert_eq!(
            std::fs::read_to_string(&path).unwrap(),
            "this is not a map\n",
            "the file is left as it was"
        );
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_map_is_a_file_this_build_writes_without_asking() {
        let (shell, path) = on_disk("isamap");
        assert!(shell.write_refusal().is_none(), "a map is ours to write");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn writing_over_another_map_is_a_question_and_over_a_stranger_is_a_refusal() {
        let (shell, path) = on_disk("bury");
        let other = path.with_file_name("another-map.spoider");
        std::fs::copy(&path, &other).unwrap();
        let stranger = path.with_file_name("another.txt");
        std::fs::write(&stranger, "not a map at all").unwrap();

        assert!(
            shell.would_bury(&other),
            "a map that is not ours is a question"
        );
        assert!(!shell.would_bury(&path), "our own file is what ^S is for");
        assert!(
            !shell.would_bury(&stranger),
            "a file that is not a map is a refusal, not a question"
        );
        let fresh = path.with_file_name("nothing-here.spoider");
        assert!(
            !shell.would_bury(&fresh),
            "a name nothing lives at is written"
        );
        let _ = std::fs::remove_file(&other);
        let _ = std::fs::remove_file(&stranger);
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_directory_is_not_a_file_to_write() {
        let (shell, path) = on_disk("dir");
        let folder = path.with_file_name(format!("folder-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        assert_eq!(not_a_map(&folder).as_deref(), Some("is a directory"));
        let _ = std::fs::remove_dir_all(&folder);
        let _ = std::fs::remove_file(&path);
        let _ = shell;
    }

    #[test]
    fn an_autosave_over_someone_elses_file_refuses_and_says_so() {
        let (mut shell, path) = on_disk("autosave");
        std::fs::write(
            &path,
            "{\"version\":1,\"root\":{\"id\":\"r\",\"text\":\"theirs\",\"children\":[]}}",
        )
        .unwrap();
        shell.session.dirty = true;
        assert!(!shell.autosave(), "it does not write");
        let said = shell
            .notice
            .as_ref()
            .map(|notice| notice.text.clone())
            .unwrap_or_default();
        assert!(said.starts_with("autosave failed:"), "{said:?}");
        let _ = std::fs::remove_file(&path);
    }

    #[test]
    fn a_key_that_only_says_something_still_marks_the_screen_dirty() {
        let mut shell = shell();
        // `C-u` with nothing on the stack changes no document and says why
        assert_eq!(shell.press("ctrl+u", None), Outcome::Redraw);
        assert_eq!(
            shell.notice.as_ref().map(|n| n.text.as_str()),
            Some("nothing to paste")
        );
    }
}
