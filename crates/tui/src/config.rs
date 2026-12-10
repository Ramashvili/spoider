//! The editor's settings: a flat rc file, the same one the first shell reads.
//!
//! One `key = value` per line, `#` starts a comment, no sections and no quoting — the shape of
//! `/etc/os-release`. The map file holds what makes a map *look* the same everywhere; this holds how
//! the editor behaves, which is a per-reader decision and belongs in the reader's home.
//!
//! Only the settings this shell honours are read. A line naming something it does not know is
//! ignored rather than refused, because the same file is read by the first shell, which knows more.

use std::path::PathBuf;

/// The words a true value may be spelled with.
const TRUE_WORDS: [&str; 4] = ["1", "true", "yes", "on"];

/// What the settings say, as far as this shell is concerned.
#[derive(Debug, Clone)]
pub struct Settings {
    /// Write the map back to its file after every change.
    pub autosave: bool,
    /// Where the settings were read from, for a page that has to name the file.
    pub path: Option<PathBuf>,
    /// What `^J` offers before the map has a width of its own.
    pub justify_width: u32,
    /// The chords the reader gave an action, as (id, `ctrl+z alt+u`).
    ///
    /// An id is the action *and* the place it acts on, which is how one file can bind the same word
    /// twice; a line naming an id the tables do not have is ignored, because the same file is read
    /// by the first shell, which may know more.
    pub keymap: Vec<(String, String)>,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            autosave: false,
            path: None,
            justify_width: 40,
            keymap: Vec::new(),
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
/// A missing file is not a problem — most readers never write one — and neither is a line nobody
/// can make sense of: a setting that cannot be read must not stop a map from opening.
#[must_use]
pub fn load() -> Settings {
    let mut settings = Settings::default();
    let Some(path) = config_path() else {
        return settings;
    };
    let Ok(text) = std::fs::read_to_string(&path) else {
        return settings;
    };
    settings.path = Some(path);
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some((name, value)) = line.split_once('=') else {
            continue;
        };
        let name = name.trim();
        let value = value.trim();
        if name == "autosave" {
            settings.autosave = truthy(value);
        } else if name == "justify_width_default" {
            if let Ok(width) = value.parse::<u32>() {
                settings.justify_width = width.clamp(10, 400);
            }
        } else if is_an_action(name) {
            // the chords arrive space separated and stay that way: the tables split them when the
            // key is pressed, and joining them back is the one shape both sides agree on
            settings.keymap.push((name.to_owned(), value.to_owned()));
        }
    }
    settings
}

/// Whether a name in the file is an action the key tables know, which is what makes a line a
/// keymap line rather than a setting.
fn is_an_action(name: &str) -> bool {
    ["command", "input"]
        .iter()
        .any(|mode| spoider_session::keys::chords_by_id(&[], mode).contains_key(name))
}

fn truthy(value: &str) -> bool {
    TRUE_WORDS.contains(&value.to_lowercase().as_str())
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
}
