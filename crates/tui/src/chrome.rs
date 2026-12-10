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
///
/// A count wears a colour while its own place has the keys: the cells while the map does, the cuts
/// while the panel does, the matches while the find does. That is the whole of the top bar's
/// meaning as a picture of where the reader is, and it is why a count is a segment and not a word.
#[must_use]
pub fn top_bar(
    width: i32,
    version: &str,
    location: &str,
    counts: &[(String, bool)],
    dirty: bool,
) -> Row {
    if width <= 0 {
        return Vec::new();
    }
    let width = width as usize;
    let mut counts: Vec<(String, bool)> = counts.to_vec();
    let texts = |items: &[(String, bool)]| {
        items
            .iter()
            .map(|(text, _)| text.clone())
            .collect::<Vec<_>>()
            .join(GAP)
    };
    let fits = |candidate: &str| width >= text_width(candidate) + 6;
    while counts.len() > 1 && !fits(&texts(&counts)) {
        counts.pop();
    }
    let joined = texts(&counts);
    let plain = |text: String| vec![(text, String::new())];
    if width < text_width(&joined) + 2 {
        return plain(clip_head(&joined, width));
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
    let mut row: Row = vec![(name.clone(), String::new())];
    if middle.is_empty() {
        let pad = width.saturating_sub(text_width(&name) + right_width);
        row.push((" ".repeat(pad), String::new()));
    } else {
        let used = text_width(&middle);
        let pad = (band - used) / 2;
        row.push((" ".repeat(1 + pad), String::new()));
        row.push((middle, String::new()));
        row.push((" ".repeat(band - pad - used + 1), String::new()));
    }
    for (index, (text, active)) in counts.into_iter().enumerate() {
        if index > 0 {
            row.push((GAP.to_owned(), String::new()));
        }
        let style = if active {
            STAT_ACTIVE_STYLE
        } else {
            STAT_STYLE
        };
        row.push((text, style.to_owned()));
    }
    row
}

/// A count that is only a number: the terminal's own foreground, like the body of the line.
pub const STAT_STYLE: &str = "";
/// A count whose place has the keys: black on the one colour a reader can find without reading.
pub const STAT_ACTIVE_STYLE: &str = "black on yellow";

/// The style a key's cap wears: the one colour a reader can look for without reading.
pub const CAP_STYLE: &str = "cyan";
/// The style of the divider before the pinned keys.
pub const DIVIDER_STYLE: &str = "dim";

/// One row of the bar: runs of text, each with the style it wears.
pub type Row = Vec<(String, String)>;

/// The keys that are live, as `(cap, name)`: `("^K", "cut")`, `("⇥", "child")`.
///
/// The cap comes in as text rather than as a chord because a bar is not always made of chords:
/// `⏎` and `esc/^C` name keys no table carries, and a prompt's bar has to be able to say them.
///
/// One row when they fit. When they do not, two, cut in pairs — the first `p` above the `p` under
/// them, the odd one out on the bottom — and every column as wide as its widest cap and its widest
/// name, so the names line up under one another. Pairs are dropped until the row fits, and if not
/// even one pair fits the bar says the first key and nothing else: a cap with half a word after it
/// says nothing, and the keys at the front are the ones most likely to be wanted.
///
/// A cap is drawn as ` cap ` and a name as `name `, so a column is its cap, a space either side of
/// it, its name, and the space after it. Every row fills the width exactly and the pinned cluster
/// keeps the bottom right corner.
#[must_use]
pub fn footer(width: i32, hints: &[(String, String)], pinned: &[(String, String)]) -> Vec<Row> {
    if width <= 0 {
        return Vec::new();
    }
    let width = width as usize;
    let cluster = if pinned.is_empty() {
        0
    } else {
        pinned
            .iter()
            .map(|(cap, label)| text_width(cap) + text_width(label) + 3)
            .sum::<usize>()
            + 2 // the divider and the space after it
    };
    let avail = width.saturating_sub(cluster + 1).max(1);
    let chunk = |cap: &str, label: &str| text_width(cap) + text_width(label) + 3;
    let total: usize = hints.iter().map(|(cap, label)| chunk(cap, label)).sum();
    if total <= avail {
        // one row has no columns to line up with, so each hint is drawn as it stands
        let widths: Vec<(usize, usize)> = hints
            .iter()
            .map(|(cap, label)| (text_width(cap) + 2, text_width(label) + 1))
            .collect();
        return vec![row_of(hints, &widths, width, pinned, cluster, true)];
    }

    let count = hints.len();
    let balance = count / 2;
    let mut pairs = balance;
    let mut widths: Vec<(usize, usize)> = Vec::new();
    while pairs > 0 {
        widths = column_widths(hints, pairs, pairs == balance && count % 2 == 1);
        let used: usize = widths.iter().map(|(cap, label)| cap + label).sum();
        if used <= avail {
            break;
        }
        pairs -= 1;
    }
    if pairs == 0 {
        // not even one pair fits: one key, and that is the whole bar
        let kept: Vec<(String, String)> = hints
            .iter()
            .filter(|(cap, label)| chunk(cap, label) <= avail)
            .take(1)
            .cloned()
            .collect();
        let widths: Vec<(usize, usize)> = kept
            .iter()
            .map(|(cap, label)| (text_width(cap) + 2, text_width(label) + 2))
            .collect();
        return vec![row_of(&kept, &widths, width, pinned, cluster, true)];
    }
    let mut top: Vec<(String, String)> = hints[..pairs].to_vec();
    let mut bottom: Vec<(String, String)> = hints[pairs..2 * pairs].to_vec();
    if pairs == balance && count % 2 == 1 {
        if let Some(last) = hints.last() {
            bottom.push(last.clone());
        }
    }
    top.truncate(pairs);
    // both rows share one set of columns, or the names would not line up under one another
    vec![
        row_of(&top, &widths, width, pinned, cluster, false),
        row_of(&bottom, &widths, width, pinned, cluster, true),
    ]
}

/// Each column's cap width and name width: the widest of the two hints in it, plus the spaces
/// around each — a cap is drawn inside two of them, a name inside one and a trailing one.
fn column_widths(hints: &[(String, String)], pairs: usize, odd: bool) -> Vec<(usize, usize)> {
    // The odd hint sits alone under the last column, so that column is a column of its own: a row
    // drawn with a hint nothing measured comes out wider than the bar was told it would be, and the
    // width it takes is the width that pushes the corner off the end.
    let columns = pairs + usize::from(odd);
    let mut widths = Vec::new();
    for index in 0..columns {
        let mut caps: Vec<usize> = Vec::new();
        let mut labels: Vec<usize> = Vec::new();
        for hint in [hints.get(index), hints.get(pairs + index)]
            .into_iter()
            .flatten()
        {
            caps.push(text_width(&hint.0));
            labels.push(text_width(&hint.1));
        }
        widths.push((
            caps.into_iter().max().unwrap_or(0) + 2,
            labels.into_iter().max().unwrap_or(0) + 2,
        ));
    }
    widths
}

/// One row: every hint in its column, padded to the width, the pinned cluster on the last row.
fn row_of(
    hints: &[(String, String)],
    widths: &[(usize, usize)],
    width: usize,
    pinned: &[(String, String)],
    cluster: usize,
    last: bool,
) -> Row {
    let mut row: Row = Vec::new();
    let mut used = 0;
    for (index, (cap, label)) in hints.iter().enumerate() {
        let (cap_width, label_width) = widths.get(index).copied().unwrap_or((0, 0));
        row.push((format!(" {cap} "), CAP_STYLE.to_owned()));
        let gap = cap_width.saturating_sub(text_width(cap) + 2);
        if gap > 0 {
            row.push((" ".repeat(gap), String::new()));
        }
        row.push((format!("{label} "), String::new()));
        let gap = label_width.saturating_sub(text_width(label) + 1);
        if gap > 0 {
            row.push((" ".repeat(gap), String::new()));
        }
        used += cap_width + label_width;
    }
    if last {
        if pinned.is_empty() {
            row.push((" ".repeat(width.saturating_sub(used)), String::new()));
            return row;
        }
        row.push((
            " ".repeat(width.saturating_sub(cluster + used).max(1)),
            String::new(),
        ));
        row.push((format!("{DIVIDER} "), DIVIDER_STYLE.to_owned()));
        for (cap, label) in pinned {
            row.push((format!(" {cap} "), CAP_STYLE.to_owned()));
            row.push((format!("{label} "), String::new()));
        }
    } else {
        row.push((" ".repeat(width.saturating_sub(used)), String::new()));
    }
    // a row that came out wider than the bar is cut at the bar, not at the screen: the pinned keys
    // are drawn after this and a bar that walked over them would lose them
    let mut kept: Row = Vec::new();
    let mut room = width;
    for (text, style) in row {
        let cells = text_width(&text);
        if cells <= room {
            room -= cells;
            kept.push((text, style));
        } else {
            let clipped: String = text.chars().take(room).collect();
            if !clipped.is_empty() {
                kept.push((clipped, style));
            }
            break;
        }
    }
    kept
}

#[cfg(test)]
mod tests {
    use super::*;

    fn counts(cells: &str, cuts: &str, picked: &str, matches: &str) -> Vec<(String, bool)> {
        [cells, cuts, picked, matches]
            .iter()
            .filter(|text| !text.is_empty())
            .map(|text| ((*text).to_owned(), false))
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

    /// Five hints are two rows and an odd one. The odd hint sits alone under the last column, so
    /// that column must be measured like the rest: a row that draws a hint it did not measure comes
    /// out wider than the bar and pushes the corner off the end.
    #[test]
    fn an_odd_hint_keeps_the_corner_on_every_width() {
        let hints: Vec<(String, String)> = [
            ("⏎", "done"),
            ("Sh-⏎", "new line"),
            ("^C", "cancel"),
            ("^K", "cut"),
            ("^U", "paste"),
        ]
        .iter()
        .map(|(cap, label)| ((*cap).to_owned(), (*label).to_owned()))
        .collect();
        let pinned: Vec<(String, String)> = [(",", "info"), (".", "config"), ("?", "help")]
            .iter()
            .map(|(cap, label)| ((*cap).to_owned(), (*label).to_owned()))
            .collect();
        // the corner's own width, which is the narrowest bar that can hold it and one key
        let corner: usize = pinned
            .iter()
            .map(|(cap, label)| text_width(cap) + text_width(label) + 3)
            .sum::<usize>()
            + 2;
        for width in 20..160 {
            let rows = footer(width, &hints, &pinned);
            for row in &rows {
                let cells: usize = row.iter().map(|(text, _)| text_width(text)).sum();
                assert!(
                    cells <= width as usize,
                    "width {width}: a row of {cells} cells: {row:?}"
                );
            }
            if width as usize <= corner + 2 {
                // narrower than the corner itself: something has to give, and what gives is the
                // corner's own tail rather than a row that runs past the bar
                continue;
            }
            let last = rows.last().expect("a bar");
            let text: String = last.iter().map(|(text, _)| text.as_str()).collect();
            assert!(
                text.contains("info") && text.contains("config") && text.contains("help"),
                "width {width}: the corner is gone: {text:?}"
            );
        }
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
        let line = joined(&line);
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
        let line = joined(&line);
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
        let wide = joined(&wide);
        assert!(wide.contains("4 matches"), "{wide:?}");
        let narrow = top_bar(
            40,
            "1.0.0",
            "map.spoider",
            &counts("11 cells", "2 cuts", "3 picked", "4 matches"),
            false,
        );
        let narrow = joined(&narrow);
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
        assert_eq!(joined(&line), "11 cells");
    }

    fn joined(row: &Row) -> String {
        row.iter().map(|(text, _)| text.clone()).collect()
    }

    #[test]
    fn the_footer_packs_the_keys_and_pins_the_rest_to_the_right() {
        let hints = vec![
            ("^K".to_owned(), "cut".to_owned()),
            ("⇥".to_owned(), "child".to_owned()),
        ];
        let rows = footer(40, &hints, &[("^S".to_owned(), "save".to_owned())]);
        assert_eq!(rows.len(), 1);
        let line = joined(&rows[0]);
        assert!(
            line.starts_with(" ^K cut  ⇥ child"),
            "a cap is padded on both sides: {line:?}"
        );
        assert!(line.trim_end().ends_with("│  ^S save"), "{line:?}");
        assert_eq!(text_width(&line), 40);
    }

    #[test]
    fn a_key_reads_in_colour_and_its_name_does_not() {
        let rows = footer(40, &[("^K".to_owned(), "cut".to_owned())], &[]);
        let caps: Vec<&str> = rows[0]
            .iter()
            .filter(|(_, style)| style == CAP_STYLE)
            .map(|(text, _)| text.as_str())
            .collect();
        assert_eq!(
            caps,
            vec![" ^K "],
            "the cap wears the colour, the word after it does not"
        );
    }

    #[test]
    fn a_footer_too_narrow_for_one_row_takes_two() {
        let hints: Vec<(String, String)> = (0..10)
            .map(|index| {
                (
                    key_cap(&format!("ctrl+{}", (b'a' + index) as char)),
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
                    key_cap(&format!("ctrl+{}", (b'a' + index) as char)),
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
