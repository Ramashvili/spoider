//! The editor's settings: a flat rc file, the same one the first shell reads.
//!
//! One `key = value` per line, `#` starts a comment, no sections and no quoting — the shape of
//! `/etc/os-release`. The map file holds what makes a map *look* the same everywhere; this holds how
//! the editor behaves, which is a per-reader decision and belongs in the reader's home.
//!
//! The file is written and read by the same rules as the reference's: a setting the reader has not
//! touched stays commented with its default, a line they have touched is live, and the keys are
//! grouped under the sentence that names the run — so a file written here reads the way one written
//! there reads.

use std::io::Write;
use std::path::{Path, PathBuf};

use spoider_session::keys;

/// The words a true value may be spelled with.
const TRUE_WORDS: [&str; 4] = ["1", "true", "yes", "on"];

/// The version whose file shape this build writes, which is what `created_by` names.
pub const SHAPE_VERSION: &str = env!("CARGO_PKG_VERSION");

/// The marks a new map cycles before one of its own is set.
const MARKS_DEFAULT: [&str; 8] = ["⭐", "💡", "❓", "⚠️", "✅", "📌", "⌛", "🤡"];

/// One step in, under the comment that names the run.
const INDENT: &str = "    ";

/// What the settings say.
#[derive(Debug, Clone)]
pub struct Settings {
    /// Where the settings were read from, for a page that has to name the file.
    pub path: Option<PathBuf>,
    /// The version that wrote the file, empty when it does not say.
    pub created_by: String,
    /// Whether the first-run question about `.spoider` has been answered.
    pub desktop_asked: bool,
    /// Write the map back to its file after every change.
    pub autosave: bool,
    /// Watch the file and take up changes another program makes in it.
    pub hot_reload: bool,
    /// Follow the pointer. Parsed and written back; this shell ignores the pointer itself.
    pub mouse_enabled: bool,
    /// Turn the wheel the other way round.
    pub invert_mouse_scroll: bool,
    /// Move the picture under a held middle button rather than grabbing it.
    pub middle_button_autoscroll: bool,
    /// How fast a held middle button moves the picture, 0.1 to 10.
    pub autoscroll_speed: f32,
    /// Hide the bar of keys along the bottom.
    pub hide_footer: bool,
    /// Blink the caret once it has sat still.
    pub blink_cursor: bool,
    /// The marks a new map cycles.
    pub marks_default: Vec<String>,
    /// How wide a tab is drawn, 1 to 16.
    pub tab_width: usize,
    /// How far `PgUp` and `PgDn` move inside a cell, 1 to 200.
    pub page_lines: usize,
    /// What `^J` offers before the map has a width of its own.
    pub justify_width: u32,
    /// The chords the reader gave an action, as (id, `ctrl+z alt+u`).
    ///
    /// An id is the action *and* the place it acts on, which is how one file can bind the same word
    /// twice; a line naming an id the tables do not have is ignored, because the same file is read
    /// by the first shell, which may know more.
    pub keymap: Vec<(String, String)>,
    /// Why the file could not be read, when it could not.
    pub unreadable: Option<String>,
    /// Settings given more than once: the first line is the one dropped.
    pub repeated: Vec<String>,
    /// Chords that cannot be pressed, as (id, what was typed).
    pub bad: Vec<(String, String)>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            path: None,
            created_by: String::new(),
            desktop_asked: false,
            autosave: false,
            hot_reload: false,
            mouse_enabled: true,
            invert_mouse_scroll: false,
            middle_button_autoscroll: false,
            autoscroll_speed: 1.0,
            hide_footer: false,
            blink_cursor: true,
            marks_default: MARKS_DEFAULT
                .iter()
                .map(|mark| (*mark).to_owned())
                .collect(),
            tab_width: 4,
            page_lines: 10,
            justify_width: 40,
            keymap: Vec::new(),
            unreadable: None,
            repeated: Vec::new(),
            bad: Vec::new(),
        }
    }
}

/// The file the settings live in, if the reader has one.
#[must_use]
pub fn config_path() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".config")))?;
    Some(base.join("spoider").join("spoider.conf"))
}

/// Read the settings, falling back to the defaults for anything unreadable.
///
/// A missing file is not a problem — most readers never write one — but a file that is there and
/// cannot be read is: the settings are missing from the screen for a reason the reader cannot see
/// by looking at their file, so the reason comes back with the defaults.
#[must_use]
pub fn load() -> Settings {
    let Some(path) = config_path() else {
        return Settings::default();
    };
    let text = match std::fs::read_to_string(&path) {
        Ok(text) => text,
        Err(error) => {
            if error.kind() == std::io::ErrorKind::NotFound {
                return Settings::default();
            }
            let settings = Settings {
                path: Some(path),
                unreadable: Some(format!(
                    "the config cannot be read: {}",
                    error.to_string().to_lowercase()
                )),
                ..Settings::default()
            };
            return settings;
        }
    };
    let mut settings = parse(&text);
    settings.path = Some(path);
    settings
}

/// The settings a file says, and what was wrong with it.
#[must_use]
pub fn parse(text: &str) -> Settings {
    let mut settings = Settings::default();
    let mut seen: Vec<String> = Vec::new();
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("").trim();
        if line.is_empty() {
            continue;
        }
        let Some((name, value)) = line.split_once('=') else {
            continue;
        };
        let name = name.trim();
        let value = value.trim();
        // the first line wins, and the one the reader cannot see taking effect is named
        if seen.iter().any(|other| other == name) {
            if !settings.repeated.iter().any(|other| other == name) {
                settings.repeated.push(name.to_owned());
            }
            continue;
        }
        seen.push(name.to_owned());
        match name {
            "created_by" => settings.created_by = value.to_owned(),
            "desktop_asked" => settings.desktop_asked = truthy(value),
            "autosave" => settings.autosave = truthy(value),
            "hot_reload" => settings.hot_reload = truthy(value),
            "mouse_enabled" => settings.mouse_enabled = truthy(value),
            "invert_mouse_scroll" => settings.invert_mouse_scroll = truthy(value),
            "middle_button_autoscroll" => settings.middle_button_autoscroll = truthy(value),
            "autoscroll_speed_multiplier" => {
                // two places, because that is how the file writes it back: a value the writer
                // would round is a value the file would not keep
                if let Ok(speed) = value.parse::<f32>() {
                    settings.autoscroll_speed = (speed.clamp(0.1, 10.0) * 100.0).round() / 100.0;
                }
            }
            "hide_footer" => settings.hide_footer = truthy(value),
            "blink_cursor" => settings.blink_cursor = truthy(value),
            "marks_default" => {
                let marks: Vec<String> = value
                    .split_whitespace()
                    .filter(|mark| !mark.is_empty() && mark.chars().count() <= 16)
                    .take(64)
                    .map(str::to_owned)
                    .collect();
                if !marks.is_empty() {
                    settings.marks_default = marks;
                }
            }
            "tab_width" => {
                if let Ok(width) = value.parse::<usize>() {
                    settings.tab_width = width.clamp(1, 16);
                }
            }
            "page_lines" => {
                if let Ok(lines) = value.parse::<usize>() {
                    settings.page_lines = lines.clamp(1, 200);
                }
            }
            "justify_width_default" => {
                if let Ok(width) = value.parse::<u32>() {
                    settings.justify_width = width.clamp(10, 400);
                }
            }
            _ if !value.is_empty() && is_an_action(name) => {
                // a line lists every chord for that action, separated by spaces; one that is not
                // a key at all is dropped and said, because the file looks right without it
                let mut chords: Vec<&str> = Vec::new();
                for token in value.split_whitespace() {
                    if is_a_chord(token) {
                        chords.push(token);
                    } else {
                        settings.bad.push((name.to_owned(), token.to_owned()));
                    }
                }
                if !chords.is_empty() {
                    settings.keymap.push((name.to_owned(), chords.join(" ")));
                }
            }
            _ => {}
        }
    }
    settings
}

/// Whether a name in the file is an action the key tables know, which is what makes a line a
/// keymap line rather than a setting.
fn is_an_action(name: &str) -> bool {
    ["command", "input"]
        .iter()
        .any(|mode| keys::chords_by_id(&[], mode).contains_key(name))
}

/// The key names a chord may end with, besides a single character.
const KEY_NAMES: [&str; 20] = [
    "tab",
    "enter",
    "escape",
    "space",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "insert",
    "delete",
    "backspace",
    "pageup",
    "pagedown",
    "pause",
    "print_screen",
    "scroll_lock",
    "menu",
    "caps_lock",
];

/// Whether the right-hand side of a line could ever be pressed: a single character, a key by name,
/// or either behind modifiers.
///
/// This keeps a line that was once a setting — `justify = 12`, from before that setting was named
/// `justify_width` — from silently rebinding a key to "12", which no keyboard sends, and then
/// writing itself back into the file on every save.
fn is_a_chord(token: &str) -> bool {
    let lowered = token.trim().to_lowercase();
    let mut parts: Vec<&str> = lowered.split('+').collect();
    let Some(key) = parts.pop() else {
        return false;
    };
    let modifiers_are_known = parts
        .iter()
        .all(|part| ["ctrl", "alt", "shift", "meta", "super", "hyper"].contains(part));
    if !modifiers_are_known {
        return false;
    }
    let named = KEY_NAMES.contains(&key)
        || (key.starts_with('f') && key[1..].parse::<u8>().is_ok_and(|n| (1..=24).contains(&n)))
        || key == "num_lock";
    named || key.chars().count() == 1
}

fn truthy(value: &str) -> bool {
    TRUE_WORDS.contains(&value.to_lowercase().as_str())
}

/// What a rewrite of the settings file changed: the version it carried, and the one it got.
#[derive(Debug, Clone)]
pub struct Migration {
    pub was: String,
    pub now: String,
}

impl Migration {
    /// The sentence the command line prints, and the one the editor says after it starts.
    #[must_use]
    pub fn said(&self) -> String {
        let was = if self.was.is_empty() {
            "an older build"
        } else {
            &self.was
        };
        format!("settings migrated from {was} to {}", self.now)
    }
}

/// The first version whose settings file has this shape: everything before it is rewritten.
///
/// The shape is the reference's own at 0.7.1 — sections, the runs of keys under the sentence that
/// names them, the seven shared keys first — so a file from that version or later is already what
/// this build writes, and rewriting it would only move the reader's lines about.
const SHAPE_SINCE: &str = "0.7.1";

/// Whether a file written by `was` predates `since`, and so needs bringing up to the shape.
///
/// A file with no version at all is as old as it gets. Anything unreadable sorts below every
/// release, which is the safe direction: the reader's live lines survive a rewrite either way.
fn older_than(was: &str, since: &str) -> bool {
    fn key(text: &str) -> Vec<u32> {
        text.split('+')
            .next()
            .unwrap_or("")
            .split('.')
            .map_while(|part| part.parse::<u32>().ok())
            .collect()
    }
    key(was) < key(since)
}

/// Bring a settings file through the shape changes it predates, or leave it alone.
///
/// The step is one: a line under a name a setting used to have is read as the setting it became, and
/// the file is written once in the current shape with the reader's live lines in it. A line nothing
/// recognises is dropped, which is what it was doing all along.
pub fn migrate(path: &Path, settings: &mut Settings) -> std::io::Result<Option<Migration>> {
    if !older_than(&settings.created_by, SHAPE_SINCE) {
        return Ok(None);
    }
    let was = settings.created_by.clone();
    carry_renamed(settings, path);
    let mut written = settings.clone();
    written.created_by = SHAPE_VERSION.to_owned();
    write(&written, path)?;
    settings.created_by = written.created_by;
    Ok(Some(Migration {
        was,
        now: SHAPE_VERSION.to_owned(),
    }))
}

/// A line under a name a setting used to have is read as the setting it became.
///
/// Only a number is taken: `justify = ctrl+g` is a chord for the key that now carries the name, and
/// guessing a width from it would be inventing a setting nobody wrote.
fn carry_renamed(settings: &mut Settings, path: &Path) {
    const RENAMED: [&str; 2] = ["justify", "justify_width"];
    let Ok(text) = std::fs::read_to_string(path) else {
        return;
    };
    let named: Vec<&str> = text
        .lines()
        .map(|line| line.split('#').next().unwrap_or(""))
        .filter_map(|line| line.split_once('=').map(|(name, _)| name.trim()))
        .collect();
    if named.contains(&"justify_width_default") {
        return;
    }
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("");
        let Some((name, value)) = line.split_once('=') else {
            continue;
        };
        if !RENAMED.contains(&name.trim()) {
            continue;
        }
        if let Ok(number) = value.trim().parse::<u32>() {
            settings.justify_width = number.clamp(10, 400);
        }
        return;
    }
}

/// The file as the reader sees it: overrides live, everything else commented with its default.
#[must_use]
pub fn render(settings: &Settings) -> String {
    let yes = |value: bool| if value { "true" } else { "false" };
    let banner = |heading: &[&str]| -> Vec<String> {
        // a one-line heading gets a rule one dash wider than itself; a heading of several lines is
        // ruled to the width of its longest line
        let longest = heading
            .iter()
            .map(|line| line.chars().count())
            .max()
            .unwrap_or(0);
        let width = longest + usize::from(heading.len() == 1);
        let rule = format!("#{}", "-".repeat(width));
        let mut lines = vec![rule];
        lines.extend(heading.iter().map(|line| (*line).to_owned()));
        lines.push(lines[0].clone());
        lines
    };
    let pairs: Vec<(&str, &str)> = settings
        .keymap
        .iter()
        .map(|(id, chords)| (id.as_str(), chords.as_str()))
        .collect();
    let mut lines: Vec<String> = vec![
        "# spoider — editor settings".to_owned(),
        String::new(),
        "# One setting per line. Text after # is a comment, so a line that starts".to_owned(),
        "# with # is doing nothing.".to_owned(),
        "# Undefined settings will fall back onto their defaults.".to_owned(),
        String::new(),
        "# An action can have more than one chord: they are separated by a space.".to_owned(),
        "# Uncomment a line to change it.".to_owned(),
        String::new(),
        "# the version of spoider that wrote this file; do not edit".to_owned(),
        format!(
            "{INDENT}created_by = {}",
            if settings.created_by.is_empty() {
                SHAPE_VERSION
            } else {
                &settings.created_by
            }
        ),
        String::new(),
        "# true or false: whether the first-run question about .spoider was answered".to_owned(),
        format!("{INDENT}desktop_asked = {}", yes(settings.desktop_asked)),
        String::new(),
    ];
    lines.extend(banner(&["# Editor behavior"]));
    lines.extend([
        "# true or false: save after every edit, and when quitting".to_owned(),
        format!("{INDENT}autosave = {}", yes(settings.autosave)),
        String::new(),
        "# true or false: keep an eye on the file and synchronize changes that were made in it"
            .to_owned(),
        "# by another instance of spoider or by another program. Two programs can work on a"
            .to_owned(),
        "# file at the same time. Implies autosave.".to_owned(),
        format!("{INDENT}hot_reload = {}", yes(settings.hot_reload)),
        String::new(),
    ]);
    lines.extend(banner(&["# Mouse"]));
    lines.extend([
        "# true or false: click, drag, double-click, scroll, move view.".to_owned(),
        format!("{INDENT}mouse_enabled = {}", yes(settings.mouse_enabled)),
        "# true or false: turn the wheel the other way round. Most terminals scroll down when the".to_owned(),
        "# wheel goes down; a few come out backwards, and this is the switch that puts them right".to_owned(),
        format!(
            "{INDENT}invert_mouse_scroll = {}",
            yes(settings.invert_mouse_scroll)
        ),
        "# true or false: if 'true', you can hold the middle mouse button down and the picture view".to_owned(),
        "# moves smoothly under it in a direction of the pointer.".to_owned(),
        "# If 'false', middle mouse button grabs the view".to_owned(),
        format!(
            "{INDENT}middle_button_autoscroll = {}",
            yes(settings.middle_button_autoscroll)
        ),
        "# value between 0.1 and 10; else it will be capped".to_owned(),
        format!("{INDENT}autoscroll_speed_multiplier = {:.2}", settings.autoscroll_speed),
        String::new(),
    ]);
    lines.extend(banner(&["# Appearance"]));
    lines.extend([
        "# true or false: hide the bar of keys along the bottom".to_owned(),
        format!("{INDENT}hide_footer = {}", yes(settings.hide_footer)),
        "# true or false: blink the caret once it has sat still in a cell for a moment".to_owned(),
        format!("{INDENT}blink_cursor = {}", yes(settings.blink_cursor)),
        String::new(),
    ]);
    lines.extend(banner(&["# Global action keys"]));
    lines.extend(shared_run(&pairs));
    lines.push(String::new());
    lines.extend(banner(&[
        "# Command mode: overview navigation and cell manipulation",
    ]));
    lines.extend([
        "# Marks:".to_owned(),
        "# characters with which a cell can be marked; these are defaults for a new mind map"
            .to_owned(),
        "# up to 64 of them, each up to 16 characters long, separated by spaces; a saved map"
            .to_owned(),
        "# keeps its own, which set_marks (^W by default) sets in the editor.".to_owned(),
        format!(
            "{INDENT}marks_default = {}",
            settings.marks_default.join(" ")
        ),
    ]);
    lines.extend(runs(&pairs, "command"));
    lines.push(String::new());
    lines.extend(banner(&[
        "# Input mode: applies to all places where user edits text",
        "# The same rule: space-separated chords, and a line left commented keeps its default.",
    ]));
    lines.extend([
        "# how wide a tab is drawn in a cell: the next stop of this many cells; 1 to 16".to_owned(),
        format!("{INDENT}tab_width = {}", settings.tab_width),
        "# how far PgUp and PgDn move inside a cell; a whole number, 1 to 200".to_owned(),
        format!("{INDENT}page_lines = {}", settings.page_lines),
        "# the column width ^J wraps to by default; a whole number, 10 to 400".to_owned(),
        format!("{INDENT}justify_width_default = {}", settings.justify_width),
    ]);
    lines.extend(runs(&pairs, "input"));
    let mut text = lines.join("\n");
    while text.ends_with('\n') {
        text.pop();
    }
    text.push('\n');
    text
}

/// The keys both modes answer to: the sentence first, a blank line, then the lines.
///
/// The first run of the file is written that way and the rest are not, because this run is one
/// group and the others are several: a heading over a single run reads as a title, and the blank
/// line keeps it off the lines it names.
fn shared_run(keymap: &[(&str, &str)]) -> Vec<String> {
    let chords = keys::chords_by_id(keymap, "shared");
    let mut lines: Vec<String> = Vec::new();
    for (sentence, members) in keys::GROUPS
        .iter()
        .filter(|(mode_of, _)| *mode_of == "shared")
        .flat_map(|(_, groups)| groups.iter())
    {
        let listed: Vec<&str> = members
            .iter()
            .copied()
            .filter(|id| chords.contains_key(*id))
            .collect();
        if listed.is_empty() {
            continue;
        }
        lines.push(format!("# {sentence}"));
        lines.push(String::new());
        for id in listed {
            let Some(spelled) = chords.get(id) else {
                continue;
            };
            let live = keymap.iter().any(|(name, _)| *name == id);
            let spelled = spelled.join(" ");
            lines.push(if live {
                format!("{INDENT}{id} = {spelled}")
            } else {
                format!("#{INDENT}{id} = {spelled}")
            });
        }
    }
    lines
}

/// One mode's keys, grouped under the sentence that names each run.
///
/// A key line has no note of its own: the help page describes every one, and the run it belongs to
/// is named once above it.
fn runs(keymap: &[(&str, &str)], mode: &str) -> Vec<String> {
    let chords = keys::chords_by_id(keymap, mode);
    let mut lines: Vec<String> = Vec::new();
    let mut shown = "";
    for (group, members) in keys::GROUPS
        .iter()
        .filter(|(mode_of, _)| *mode_of == mode)
        .flat_map(|(_, groups)| groups.iter())
    {
        for id in *members {
            let Some(listed) = chords.get(*id) else {
                continue; // refused by a collision, so it has no chord to offer
            };
            if *group != shown {
                lines.push(String::new());
                lines.push(format!("# {group}"));
                shown = group;
            }
            let live = keymap.iter().any(|(name, _)| name == id);
            let spelled = listed.join(" ");
            lines.push(if live {
                format!("{INDENT}{id} = {spelled}")
            } else {
                format!("#{INDENT}{id} = {spelled}")
            });
        }
    }
    lines
}

/// Write the file, keeping the old contents until the new ones are safely down.
pub fn write(settings: &Settings, path: &Path) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let text = render(settings);
    let temp = path.with_extension("tmp");
    {
        let mut file = std::fs::File::create(&temp)?;
        file.write_all(text.as_bytes())?;
        file.sync_all()?;
    }
    std::fs::rename(&temp, path)
}

/// Set the given keys in the file, leaving every other line exactly as it was.
///
/// A config is the reader's text: comments, ordering and commented-out blocks survive a setting
/// written here. Missing keys are appended, not regenerated.
pub fn update(path: &Path, changes: &[(&str, &str)]) -> std::io::Result<()> {
    let text = match std::fs::read_to_string(path) {
        Ok(text) => text,
        Err(error) => {
            // a file that is there but not readable text is the reader's file, not ours to
            // replace: one setting is not worth the rest of it
            if path.exists() {
                return Ok(());
            }
            if error.kind() != std::io::ErrorKind::NotFound {
                return Err(error);
            }
            String::new()
        }
    };
    let mut pending: Vec<(&str, &str)> = changes.to_vec();
    let mut lines: Vec<String> = text.lines().map(str::to_owned).collect();
    for line in &mut lines {
        let stripped = line.trim();
        if stripped.starts_with('#') || !line.contains('=') {
            continue;
        }
        let name = line.split('=').next().unwrap_or("").trim().to_owned();
        if let Some(at) = pending.iter().position(|(change, _)| *change == name) {
            let indent = &line[..line.len() - line.trim_start().len()];
            *line = format!("{indent}{name} = {}", pending.remove(at).1);
        }
    }
    for (name, value) in pending {
        lines.push(format!("{INDENT}{name} = {value}"));
    }
    let mut text = lines.join("\n");
    while text.ends_with('\n') {
        text.pop();
    }
    text.push('\n');
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let temp = path.with_extension("tmp");
    std::fs::write(&temp, text)?;
    std::fs::rename(&temp, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_flat_line_is_a_setting() {
        assert!(truthy("true"));
        assert!(truthy("YES"));
        assert!(truthy("1"));
        assert!(!truthy("false"));
        assert!(!truthy(""));
    }

    #[test]
    fn the_file_is_the_one_the_first_shell_reads() {
        let path = config_path().expect("a home to put it in");
        assert!(path.ends_with("spoider/spoider.conf"), "{path:?}");
    }

    #[test]
    fn a_setting_given_twice_keeps_the_first_line_and_says_so() {
        let settings = parse("autosave = true\nautosave = false\n");
        assert!(settings.autosave);
        assert_eq!(settings.repeated, ["autosave"]);
    }

    #[test]
    fn a_chord_no_keyboard_can_send_is_dropped_and_named() {
        let settings = parse("undo = ctrl+z notakey 12\n");
        assert_eq!(
            settings.bad,
            [
                ("undo".to_owned(), "notakey".to_owned()),
                ("undo".to_owned(), "12".to_owned())
            ]
        );
        assert_eq!(settings.keymap[0].1, "ctrl+z");
    }

    #[test]
    fn one_setting_is_set_without_touching_the_rest_of_the_file() {
        let dir = std::env::temp_dir().join(format!("spoider-config-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("spoider.conf");
        std::fs::write(
            &path,
            "# a comment\n    autosave = false\n    desktop_asked = false\n",
        )
        .unwrap();
        update(&path, &[("desktop_asked", "true")]).unwrap();
        let text = std::fs::read_to_string(&path).unwrap();
        assert_eq!(
            text,
            "# a comment\n    autosave = false\n    desktop_asked = true\n"
        );
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn the_written_file_opens_with_the_reader_s_values_and_comments_the_rest() {
        let mut settings = Settings::default();
        settings
            .keymap
            .push(("undo".to_owned(), "ctrl+z alt+u".to_owned()));
        settings.tab_width = 8;
        let text = render(&settings);
        assert!(text.contains(&format!("{INDENT}tab_width = 8")));
        assert!(
            text.contains(&format!("{INDENT}undo = ctrl+z alt+u")),
            "{text}"
        );
        assert!(text.contains(&format!("#{INDENT}redo =")));
        assert!(text.contains("created_by = "));
    }
}
