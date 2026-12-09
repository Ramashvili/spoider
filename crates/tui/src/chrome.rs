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

/// The style a key's cap wears: the one colour a reader can look for without reading.
pub const CAP_STYLE: &str = "cyan";
/// The style of the divider before the pinned keys.
pub const DIVIDER_STYLE: &str = "dim";

/// One row of the bar: runs of text, each with the style it wears.
pub type Row = Vec<(String, String)>;

/// The keys that are live, as `^K cut` and `⇥ child`, packed from the left.
///
/// One row when they fit. When they do not, two, cut in pairs — the first `p` above the `p` under
/// them, the odd one out on the bottom — and every column as wide as its widest cap and its widest
/// name, so the names line up under one another. Pairs are dropped until the row fits, and if not
/// even one pair fits the bar says the first key and nothing else: a cap with half a word after it
/// says nothing, and the keys at the front are the ones most likely to be wanted.
#[must_use]
pub fn footer(width: i32, hints: &[(String, String)], pinned: &[(&str, &str)]) -> Vec<Row> {
    if width <= 0 {
        return Vec::new();
    }
    let width = width as usize;
    let cluster = if pinned.is_empty() {
        0
    } else {
        pinned
            .iter()
            .map(|(chord, label)| text_width(&key_cap(chord)) + 1 + text_width(label) + 1)
            .sum::<usize>()
            + 2 // the divider and the space after it
    };
    let avail = width.saturating_sub(cluster + 1);
    // a hint is drawn as ` cap label `: a space before the cap and one after the name
    let chunk = |chord: &str, label: &str| text_width(&key_cap(chord)) + text_width(label) + 3;
    let total: usize = hints.iter().map(|(chord, label)| chunk(chord, label)).sum();
    if total <= avail {
        return vec![one_row(hints, width, pinned, cluster)];
    }

    let count = hints.len();
    let pairs = count / 2;
    let mut kept = pairs;
    let mut widths: Vec<(usize, usize)> = Vec::new();
    while kept > 0 {
        widths = column_widths(hints, kept, count % 2 == 1);
        let used: usize = widths.iter().map(|(cap, label)| cap + 1 + label).sum();
        if used <= avail {
            break;
        }
        kept -= 1;
    }
    if kept == 0 {
        // not even one pair fits: one key, and that is the whole bar
        let kept: Vec<(String, String)> = hints
            .iter()
            .filter(|(chord, label)| chunk(chord, label) <= avail)
            .take(1)
            .cloned()
            .collect();
        return vec![one_row(&kept, width, pinned, cluster)];
    }
    let mut top: Vec<(String, String)> = hints[..kept].to_vec();
    let mut bottom: Vec<(String, String)> = hints[kept..2 * kept].to_vec();
    if count % 2 == 1 {
        if let Some(last) = hints.last() {
            bottom.push(last.clone());
        }
    }
    top.truncate(kept);
    let rows = [&mut top, &mut bottom];
    let mut out: Vec<Row> = Vec::new();
    for (index, row) in rows.into_iter().enumerate() {
        let last = index == 1;
        out.push(aligned_row(row, &widths, width, pinned, cluster, last));
    }
    out
}

/// Each column's cap width and name width: the widest of the two hints in it.
fn column_widths(hints: &[(String, String)], pairs: usize, odd: bool) -> Vec<(usize, usize)> {
    let mut widths = Vec::new();
    for index in 0..pairs {
        let top = &hints[index];
        let bottom = hints
            .get(pairs + index)
            .or(if odd { hints.last() } else { None });
        let cap = text_width(&key_cap(&top.0))
            .max(bottom.map_or(0, |(chord, _)| text_width(&key_cap(chord))));
        let label = text_width(&top.1).max(bottom.map_or(0, |(_, label)| text_width(label))) + 1;
        widths.push((cap, label));
    }
    widths
}

fn one_row(
    hints: &[(String, String)],
    width: usize,
    pinned: &[(&str, &str)],
    cluster: usize,
) -> Row {
    // one row is packed, not spread: a hint keeps its own width and the slack stays at the end
    let mut row: Row = Vec::new();
    let mut used = 0;
    for (chord, label) in hints {
        let cap = key_cap(chord);
        used += text_width(&cap) + text_width(label) + 3;
        row.push((" ".to_owned(), String::new()));
        row.push((cap, CAP_STYLE.to_owned()));
        row.push((format!(" {label} "), String::new()));
    }
    row.push((
        " ".repeat(width.saturating_sub(used + cluster)),
        String::new(),
    ));
    if !pinned.is_empty() {
        row.push((format!("{DIVIDER} "), DIVIDER_STYLE.to_owned()));
        for (chord, label) in pinned {
            row.push((key_cap(chord), CAP_STYLE.to_owned()));
            row.push((format!(" {label} "), String::new()));
        }
    }
    row
}

/// Each column's cap width and name width: the widest of the two hints in it.
fn aligned_row(
    hints: &[(String, String)],
    widths: &[(usize, usize)],
    width: usize,
    pinned: &[(&str, &str)],
    cluster: usize,
    last: bool,
) -> Row {
    let mut row: Row = Vec::new();
    let mut used = 0;
    for (index, (chord, label)) in hints.iter().enumerate() {
        let (cap_width, label_width) = widths.get(index).copied().unwrap_or((0, 0));
        let cap = key_cap(chord);
        let cap_cells = text_width(&cap);
        row.push((" ".to_owned(), String::new()));
        row.push((cap, CAP_STYLE.to_owned()));
        row.push((
            " ".repeat(cap_width.saturating_sub(cap_cells) + 1),
            String::new(),
        ));
        row.push((label.clone(), String::new()));
        row.push((
            " ".repeat(label_width.saturating_sub(text_width(label))),
            String::new(),
        ));
        used += 1 + cap_width + 1 + label_width;
    }
    let _ = used;
    if last {
        let take: usize = row.iter().map(|(text, _)| text_width(text)).sum();
        row.push((
            " ".repeat(width.saturating_sub(take + cluster)),
            String::new(),
        ));
        if !pinned.is_empty() {
            row.push((format!("{DIVIDER} "), DIVIDER_STYLE.to_owned()));
            for (chord, label) in pinned {
                row.push((format!(" {} ", key_cap(chord)), CAP_STYLE.to_owned()));
                row.push((format!("{label} "), String::new()));
            }
        }
    }
    row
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

    fn joined(row: &Row) -> String {
        row.iter().map(|(text, _)| text.clone()).collect()
    }

    #[test]
    fn the_footer_packs_the_keys_and_pins_the_rest_to_the_right() {
        let hints = vec![
            ("ctrl+k".to_owned(), "cut".to_owned()),
            ("tab".to_owned(), "child".to_owned()),
        ];
        let rows = footer(40, &hints, &[("ctrl+s", "save")]);
        assert_eq!(rows.len(), 1);
        let line = joined(&rows[0]);
        assert!(
            line.starts_with(" ^K cut  ⇥ child"),
            "a cap is padded on both sides: {line:?}"
        );
        assert!(line.trim_end().ends_with("│ ^S save"), "{line:?}");
        assert_eq!(text_width(&line), 40);
    }

    #[test]
    fn a_key_reads_in_colour_and_its_name_does_not() {
        let rows = footer(40, &[("ctrl+k".to_owned(), "cut".to_owned())], &[]);
        let caps: Vec<&str> = rows[0]
            .iter()
            .filter(|(_, style)| style == CAP_STYLE)
            .map(|(text, _)| text.as_str())
            .collect();
        assert_eq!(
            caps,
            vec!["^K"],
            "the cap wears the colour, the word after it does not"
        );
    }

    #[test]
    fn a_footer_too_narrow_for_one_row_takes_two() {
        let hints: Vec<(String, String)> = (0..10)
            .map(|index| {
                (
                    format!("ctrl+{}", (b'a' + index) as char),
                    format!("thing{index}"),
                )
            })
            .collect();
        let rows = footer(40, &hints, &[]);
        assert_eq!(
            rows.len(),
            2,
            "the bar takes a second row rather than losing the keys"
        );
        for row in &rows {
            assert!(text_width(&joined(row)) <= 40, "{:?}", joined(row));
        }
        // the front keys are kept and the ones after them go to the second row
        let top = joined(&rows[0]);
        let bottom = joined(&rows[1]);
        assert!(top.starts_with(" ^A thing0"), "{top:?}");
        assert!(bottom.starts_with(" ^D thing3"), "{bottom:?}");
    }

    #[test]
    fn a_footer_drops_a_pair_before_it_cuts_a_key_in_half() {
        let hints: Vec<(String, String)> = (0..12)
            .map(|index| {
                (
                    format!("ctrl+{}", (b'a' + index) as char),
                    format!("thing{index}"),
                )
            })
            .collect();
        let rows = footer(24, &hints, &[]);
        assert!(rows.len() <= 2);
        for row in &rows {
            assert!(text_width(&joined(row)) <= 24, "{:?}", joined(row));
            assert!(
                !joined(row).contains("thing10"),
                "the tail is dropped whole"
            );
        }
    }
}

/// A page over the map: a title, then lines of text, inside a box.
///
/// The same mechanism serves the help, the properties and the settings: each is a list of things to
/// read, and none of them is a place where the map is edited. A page is drawn where the picture
/// would be and closed by any key, so it can never trap a reader.
#[must_use]
pub fn page(width: i32, height: i32, title: &str, lines: &[(String, String)]) -> Vec<Row> {
    let mut rows: Vec<Row> = Vec::new();
    if width < 4 || height < 3 {
        return rows;
    }
    // `clip_head` keeps the tail and puts an ellipsis in front of it, which costs a column of its own
    let room = (width as usize).saturating_sub(7).max(1);
    let title = if text_width(title) > room {
        clip_head(title, room)
    } else {
        title.to_owned()
    };
    rows.push(vec![
        ("╭─ ".to_owned(), String::new()),
        (title.clone(), CAP_STYLE.to_owned()),
        (
            format!(
                " {}",
                "─".repeat((width as usize).saturating_sub(text_width(&title) + 5))
            ),
            String::new(),
        ),
        ("╮".to_owned(), String::new()),
    ]);
    let inner = (width - 4) as usize;
    for index in 0..(height - 2) {
        let row = match lines.get(index as usize) {
            Some((label, value)) => {
                let left = format!(" {label}");
                let pad = inner.saturating_sub(text_width(&left) + text_width(value) + 1);
                vec![
                    ("│".to_owned(), String::new()),
                    (left, String::new()),
                    (" ".repeat(pad + 1), String::new()),
                    (value.clone(), String::new()),
                    (" │".to_owned(), String::new()),
                ]
            }
            None => vec![
                ("│".to_owned(), String::new()),
                (" ".repeat(inner + 1), String::new()),
                ("│".to_owned(), String::new()),
            ],
        };
        rows.push(row);
    }
    rows.push(vec![(
        format!("╰{}╯", "─".repeat((width - 2) as usize)),
        String::new(),
    )]);
    rows
}

#[cfg(test)]
mod page_tests {
    use super::*;

    #[test]
    fn a_page_is_a_box_with_the_title_on_top() {
        let rows = page(30, 5, "help", &[("a".to_owned(), "first".to_owned())]);
        assert_eq!(rows.len(), 5);
        let first: String = rows[0].iter().map(|(text, _)| text.clone()).collect();
        assert!(first.contains("help"), "{first:?}");
        assert!(first.starts_with('╭') && first.ends_with('╮'), "{first:?}");
        let second: String = rows[1].iter().map(|(text, _)| text.clone()).collect();
        assert!(second.contains("first"), "{second:?}");
    }

    #[test]
    fn a_page_never_draws_wider_than_the_screen() {
        let rows = page(20, 4, "a long title that will not fit", &[]);
        for row in &rows {
            let width: usize = row.iter().map(|(text, _)| text_width(text)).sum();
            assert!(width <= 20, "{width}: {row:?}");
        }
    }
}
