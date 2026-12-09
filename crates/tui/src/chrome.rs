//! The two bars: what this map is, above, and what can be pressed, below.
//!
//! Both are one line of text, built here and painted by the loop. Everything in them is words a
//! reader already knows: the file's name, how many cells it holds, and the chords that are live in
//! the place the keys are.

use spoider_core::text::{clip_head, text_width};

/// The gap between two counts on the top bar.
pub const GAP: &str = "  ";
/// What parts the hints from the pinned cluster.
pub const DIVIDER: &str = "│";

/// Keys a person reads as a symbol rather than a word.
const KEY_GLYPHS: &[(&str, &str)] = &[
    ("tab", "⇥"),
    ("enter", "⏎"),
    ("space", "␣"),
    ("escape", "esc"),
    ("ctrl+/", "^/"),
];

/// Named keys keep the spelling a keyboard uses, not the terminal's.
const BAR_GLYPHS: &[(&str, &str)] = &[
    ("equals_sign", "="),
    ("minus", "-"),
    ("grave_accent", "`"),
    ("comma", ","),
    ("question_mark", "?"),
    ("full_stop", "."),
    ("ctrl+slash", "^/"),
    ("home", "Home"),
    ("end", "End"),
    ("pageup", "PgUp"),
    ("pagedown", "PgDn"),
    ("delete", "Del"),
    ("insert", "Ins"),
    ("escape", "esc"),
];

/// Modifiers, longest name first so a chord with several reads `M-^Z` rather than `M-^shift+…`.
const LEGEND: &[(&str, &str)] = &[("ctrl+", "^"), ("alt+", "M-"), ("shift+", "Sh-")];

/// The arrows, which are characters rather than words.
const ARROWS: &[(&str, &str)] = &[("up", "↑"), ("down", "↓"), ("left", "←"), ("right", "→")];

/// One chord as the bar shows it: `⇥`, `⏎`, `^D`, `M-↑`, `h`.
///
/// It takes one chord and never a list: a chord is spelled the way it is pressed, so a comma in
/// there is the key itself. A single letter stays itself — `h` is a letter, not a shifted capital.
#[must_use]
pub fn key_cap(chord: &str) -> String {
    if let Some((_, glyph)) = KEY_GLYPHS.iter().find(|(name, _)| *name == chord) {
        return (*glyph).to_owned();
    }
    if let Some((_, glyph)) = BAR_GLYPHS.iter().find(|(name, _)| *name == chord) {
        return (*glyph).to_owned();
    }
    // one modifier at a time, the longest name first
    let mut prefixes: Vec<(&str, &str)> = LEGEND.to_vec();
    prefixes.sort_by_key(|(name, _)| std::cmp::Reverse(name.len()));
    for (prefix, glyph) in prefixes {
        if let Some(rest) = chord.strip_prefix(prefix) {
            // a single character behind a modifier is a capital: ^Z, M-x keeps its case
            let body = if rest.chars().count() == 1 {
                rest.to_uppercase()
            } else {
                key_cap(rest)
            };
            return format!("{glyph}{body}");
        }
    }
    let mut characters = chord.chars();
    if let (Some(single), None) = (characters.next(), characters.next()) {
        if single.is_alphabetic() {
            return chord.to_owned();
        }
    }
    ARROWS
        .iter()
        .find(|(name, _)| *name == chord)
        .map_or_else(|| chord.to_uppercase(), |(_, arrow)| (*arrow).to_owned())
}

/// One line: the program and the file at the left, where the file is in the middle, the counts at
/// the right.
///
/// Every other count is a fact about the cells, so the cells stay longest; the matches go first
/// because they last only as long as a search, then the picked count, then the cuts. When even the
/// counts alone will not fit, the counts are what the bar says. The unsaved marker rides on the
/// location, because a window title is not something every reader can see.
#[must_use]
pub fn top_bar(
    width: i32,
    version: &str,
    location: &str,
    counts: &[String],
    dirty: bool,
) -> String {
    if width <= 0 {
        return String::new();
    }
    let width = width as usize;
    let mut counts: Vec<String> = counts.to_vec();
    let fits = |candidate: &str| width >= text_width(candidate) + 6;
    while counts.len() > 1 && !fits(&counts.join(GAP)) {
        counts.pop();
    }
    let joined = counts.join(GAP);
    if width < text_width(&joined) + 2 {
        return clip_head(&joined, width);
    }
    let right_width = text_width(&joined);
    let name = format!("spoider {version}");
    let location = if dirty {
        format!("{} *", location.trim_end())
    } else {
        location.to_owned()
    };
    let name = clip_head(&name, width.saturating_sub(right_width + 1));
    let band = width.saturating_sub(text_width(&name) + right_width + 2);
    let middle = if band >= 6 {
        if text_width(&location) <= band {
            location
        } else {
            let keep: String = location
                .chars()
                .rev()
                .take(band.saturating_sub(1))
                .collect::<Vec<char>>()
                .into_iter()
                .rev()
                .collect();
            format!("…{keep}")
        }
    } else {
        String::new()
    };
    let mut line = String::from(&name);
    if middle.is_empty() {
        line.push_str(&" ".repeat(width.saturating_sub(text_width(&name) + right_width)));
    } else {
        let pad = (band - text_width(&middle)) / 2;
        line.push_str(&" ".repeat(1 + pad));
        line.push_str(&middle);
        line.push_str(&" ".repeat(band - pad - text_width(&middle) + 1));
    }
    line.push_str(&joined);
    line
}

/// The keys that are live, as `^K cut` and `⇥ child`, packed from the left with the cluster of pins
/// hard against the right edge.
///
/// A hint that does not fit is dropped rather than halved: a cap with half a word after it says
/// nothing, and the keys at the front are the ones most likely to be wanted.
#[must_use]
pub fn footer(width: i32, hints: &[(String, String)], pinned: &str) -> String {
    if width <= 0 {
        return String::new();
    }
    let width = width as usize;
    let cluster = if pinned.is_empty() {
        String::new()
    } else {
        format!(" {DIVIDER} {pinned}")
    };
    let room = width.saturating_sub(text_width(&cluster) + 1);
    let mut used = 0;
    let mut line = String::new();
    for (chord, label) in hints {
        let entry = format!(" {} {label}", key_cap(chord));
        let size = text_width(&entry);
        if used + size > room {
            break;
        }
        line.push_str(&entry);
        used += size;
    }
    let pad = width.saturating_sub(used + text_width(&cluster));
    line.push_str(&" ".repeat(pad));
    line.push_str(&cluster);
    line
}

#[cfg(test)]
mod tests {
    use super::*;

    fn counts(cells: &str, cuts: &str, picked: &str, matches: &str) -> Vec<String> {
        [cells, cuts, picked, matches]
            .iter()
            .filter(|text| !text.is_empty())
            .map(|text| (*text).to_owned())
            .collect()
    }

    #[test]
    fn a_chord_reads_as_it_is_pressed() {
        assert_eq!(key_cap("tab"), "⇥");
        assert_eq!(key_cap("enter"), "⏎");
        assert_eq!(key_cap("ctrl+k"), "^K");
        assert_eq!(key_cap("alt+6"), "M-6");
        assert_eq!(key_cap("shift+left"), "Sh-←");
        assert_eq!(key_cap("left"), "←");
        assert_eq!(key_cap("h"), "h", "a bare letter stays a letter");
        assert_eq!(key_cap("comma"), ",");
        assert_eq!(key_cap("f9"), "F9");
    }

    #[test]
    fn the_top_bar_says_the_name_the_file_and_the_counts() {
        let line = top_bar(
            80,
            "1.0.0",
            "map.spoider",
            &counts("11 cells", "", "", ""),
            false,
        );
        assert!(line.starts_with("spoider 1.0.0"), "{line:?}");
        assert!(line.contains("map.spoider"), "{line:?}");
        assert!(line.ends_with("11 cells"), "{line:?}");
        assert_eq!(text_width(&line), 80, "the bar fills the width exactly");
    }

    #[test]
    fn an_unsaved_map_says_so_beside_its_name() {
        let line = top_bar(
            80,
            "1.0.0",
            "map.spoider",
            &counts("11 cells", "", "", ""),
            true,
        );
        assert!(line.contains("map.spoider *"), "{line:?}");
    }

    #[test]
    fn a_narrow_bar_sheds_its_counts_from_the_end() {
        let wide = top_bar(
            80,
            "1.0.0",
            "map.spoider",
            &counts("11 cells", "2 cuts", "3 picked", "4 matches"),
            false,
        );
        assert!(wide.contains("4 matches"), "{wide:?}");
        let narrow = top_bar(
            40,
            "1.0.0",
            "map.spoider",
            &counts("11 cells", "2 cuts", "3 picked", "4 matches"),
            false,
        );
        assert!(
            !narrow.contains("matches"),
            "the matches go first: {narrow:?}"
        );
        assert!(narrow.contains("11 cells"), "the cells stay: {narrow:?}");
    }

    #[test]
    fn a_bar_too_narrow_even_for_that_says_the_counts() {
        // at eight columns not even the counts and their gaps fit, so the counts are the bar
        let line = top_bar(
            8,
            "1.0.0",
            "a-very-long-file-name.spoider",
            &counts("11 cells", "", "", ""),
            false,
        );
        assert_eq!(line, "11 cells");
    }

    #[test]
    fn the_footer_packs_the_keys_and_pins_the_rest_to_the_right() {
        let hints = vec![
            ("ctrl+k".to_owned(), "cut".to_owned()),
            ("tab".to_owned(), "child".to_owned()),
        ];
        let line = footer(40, &hints, "^S save");
        assert!(line.starts_with(" ^K cut ⇥ child"), "{line:?}");
        assert!(line.ends_with("│ ^S save"), "{line:?}");
        assert_eq!(text_width(&line), 40);
    }

    #[test]
    fn a_footer_drops_a_key_that_would_be_cut_in_half() {
        let mut hints = Vec::new();
        for index in 0..40 {
            hints.push((
                format!("ctrl+{}", (b'a' + (index % 26) as u8) as char),
                format!("thing{index}"),
            ));
        }
        let line = footer(30, &hints, "");
        assert!(text_width(&line) <= 30, "{line:?}");
        assert!(
            !line.trim_end().ends_with(' '),
            "the last entry is whole: {line:?}"
        );
    }
}
