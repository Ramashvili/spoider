//! The help page: rows of keys and words, laid out the way the reference lays them out.
//!
//! A row is either short enough for the key column or it is not. When it is, the keys sit in a
//! column of their own and the words start in the same place on every row, so the page reads down
//! its left edge. When a row's keys need more than the column may have, they take a line of their
//! own and the words begin under them: a key that is not shown is a key the reader does not have.
//! Below the width where a column and a block of words both fit, the column goes and each row
//! follows its own keys by two spaces.

use crate::chrome::{CAP_STYLE, key_cap};
use crate::help_data::{
    HELP, KEY_COLUMN_FLOOR, KEY_COLUMN_SHARE, LEGEND, NARROWEST_DESCRIPTION, WIDEST_PARAGRAPH,
};
use spoider_core::text_width;
use spoider_session::keys;

/// One row of the page as drawn: runs of text, each with the style it wears.
pub type Line = Vec<(String, String)>;

/// The whole page, at the width it has.
#[must_use]
pub fn page(width: usize, keymap: &[(&str, &str)]) -> Vec<Line> {
    // the panel keeps a column of air at each edge and lays its words out inside them, so a page
    // for a window of `width` is a page of `width - 2`
    let room = width.saturating_sub(2).max(4);
    let page = laid_out(room, keymap);
    // A page that cannot fit the window at all is laid out once more for two columns less, so the
    // margins a scrolling page needs come out of the window rather than out of the words: a page
    // laid out at the full width would have every row ending past the edge.
    let widest = page
        .iter()
        .map(|line| {
            let text: String = line.iter().map(|(text, _)| text.as_str()).collect();
            // the column of air the panel keeps beside its words is the panel's, not the page's:
            // the reference measures its own text, which has none
            text_width(text.strip_prefix(' ').unwrap_or(&text))
        })
        .max()
        .unwrap_or(0);
    if widest > room && room > 4 {
        return laid_out(room - 2, keymap);
    }
    page
}

/// The page at one width, with no second thought about whether it fits.
fn laid_out(width: usize, keymap: &[(&str, &str)]) -> Vec<Line> {
    let rows: Vec<(Vec<String>, &str)> = HELP
        .iter()
        .flat_map(|(_, rows)| {
            rows.iter()
                .map(|(actions, explanation)| (caps_for(actions, keymap), *explanation))
        })
        .collect();
    let widest = rows
        .iter()
        .map(|(caps, _)| {
            text_width(
                &key_cell(caps)
                    .iter()
                    .map(|(text, _)| text.as_str())
                    .collect::<String>(),
            )
        })
        .collect::<Vec<_>>();
    let keycol = key_column_width(&widest, width);
    // a column is worth having only when a block of words fits beside it
    let aligned = keycol + 4 + NARROWEST_DESCRIPTION <= width;

    // the drawer keeps a row of air above its words and a column of air beside them, and the page
    // opens with its own name: both are part of the page the reader sees
    let mut page: Vec<Line> = vec![vec![(
        "spoider — keys and options".to_owned(),
        String::new(),
    )]];
    for paragraph in wrapped(LEGEND, paragraph_width(width)) {
        page.push(legend_line(&paragraph));
    }
    page.push(Vec::new());
    for (heading, rows) in HELP {
        if !heading.is_empty() {
            // a heading is prose too, and the longest one would otherwise be the narrowest the page
            // could ever be: the table can fold, the name of its section could not
            page.push(Vec::new());
            for line in wrapped(heading, paragraph_width(width)) {
                page.push(vec![(line, "reverse".to_owned())]);
            }
        }
        for (actions, explanation) in rows.iter() {
            let caps = caps_for(actions, keymap);
            let keys = key_cell(&caps);
            let wide = text_width(
                &keys
                    .iter()
                    .map(|(text, _)| text.as_str())
                    .collect::<String>(),
            );
            let inline = wide <= keycol;
            // where this row's words begin: one column for every row, or two spaces after its own
            // keys when the window is too narrow to afford the column
            let start = if aligned {
                keycol + 4
            } else if inline {
                2 + wide + 2
            } else {
                4
            };
            let parts = wrapped(explanation, room(width, start));
            if !inline {
                // more keys than the column may hold: they take a line of their own, and the words
                // begin under them rather than beyond the right edge of the window
                let mut line: Line = vec![("  ".to_owned(), String::new())];
                line.extend(keys);
                page.push(line);
                for part in parts {
                    page.push(vec![(
                        format!("{}{part}", " ".repeat(start)),
                        String::new(),
                    )]);
                }
                continue;
            }
            let mut first = true;
            for part in parts {
                let mut line: Line = Vec::new();
                if first {
                    line.push(("  ".to_owned(), String::new()));
                    line.extend(keys.clone());
                    let pad = start.saturating_sub(2 + wide);
                    line.push((format!("{}{part}", " ".repeat(pad)), String::new()));
                    first = false;
                } else {
                    line.push((format!("{}{part}", " ".repeat(start)), String::new()));
                }
                page.push(line);
            }
        }
    }
    for line in &mut page {
        line.insert(0, (" ".to_owned(), String::new()));
    }
    // the page's own text ends with the newline that closes its last row, and the window's last
    // line is still a line: both count when the reader asks for the end, so the page ends with the
    // same air the reference ends with
    page.push(Vec::new());
    page.push(Vec::new());
    page
}

/// The page's prose never runs wider than this, whatever the window: the eye loses the line it was
/// on across two hundred cells.
fn paragraph_width(width: usize) -> usize {
    WIDEST_PARAGRAPH.min(width.saturating_sub(2).max(NARROWEST_DESCRIPTION))
}

fn room(width: usize, start: usize) -> usize {
    WIDEST_PARAGRAPH.min(width.saturating_sub(start).max(NARROWEST_DESCRIPTION))
}

/// How wide the key column is: the widest row that fits in its share of the window.
///
/// Sizing the column to the single longest list would spend most of the width on the one row that
/// needs it and wrap every other row for no reason, so that row puts its keys on a line of their
/// own and the column is as wide as the rows that will actually use it.
fn key_column_width(wanted: &[usize], width: usize) -> usize {
    let cap = KEY_COLUMN_FLOOR.max(width * KEY_COLUMN_SHARE / 100);
    wanted
        .iter()
        .copied()
        .filter(|each| *each <= cap)
        .max()
        .unwrap_or_else(|| wanted.iter().copied().min().unwrap_or(KEY_COLUMN_FLOOR))
}

/// Every chord these actions answer to, as the bar draws them, in the binding's order.
///
/// All of them, because a second chord is as real as the first: `save` reads `^S (F2)`. A binding
/// whose chords were all refused says `none` rather than showing a key it no longer has.
fn caps_for(actions: &[&str], keymap: &[(&str, &str)]) -> Vec<String> {
    // both tables: an input id is as real a line in the help as a command one, and the ids are
    // unique across the modes, so one lookup answers for either
    let command = keys::chords_by_id(keymap, "command");
    let input = keys::chords_by_id(keymap, "input");
    let mut caps: Vec<String> = Vec::new();
    for action in actions {
        let listed: Vec<String> = command
            .get(*action)
            .or_else(|| input.get(*action))
            .cloned()
            .unwrap_or_default();
        if listed.is_empty() {
            caps.push("none".to_owned());
            continue;
        }
        for chord in listed {
            let cap = key_cap(&chord);
            if !caps.contains(&cap) {
                caps.push(cap);
            }
        }
    }
    group_arrows(caps)
}

/// Arrow caps that share a prefix read better as one: `M-↑↓`, `Sh-←↑↓→`.
///
/// Only when every cap is an arrow, so a row like `^P  ↑  k` keeps its shape.
fn group_arrows(caps: Vec<String>) -> Vec<String> {
    const ARROWS: &str = "←↑↓→";
    if caps.len() < 2 {
        return caps;
    }
    let tail = |cap: &String| cap.chars().last().is_some_and(|ch| ARROWS.contains(ch));
    if !caps.iter().all(tail) {
        return caps;
    }
    let prefix: String = {
        let mut chars = caps[0].chars().collect::<Vec<_>>();
        chars.pop();
        chars.into_iter().collect()
    };
    if !caps.iter().all(|cap| cap.starts_with(&prefix)) {
        return caps;
    }
    let mut arrows: Vec<char> = caps.iter().filter_map(|cap| cap.chars().last()).collect();
    arrows.sort_by_key(|ch| ARROWS.find(*ch).unwrap_or(0));
    let joined: String = arrows.into_iter().collect();
    vec![format!("{prefix}{joined}")]
}

/// One row's keys: the first bare, every other in brackets, and the brackets left plain.
fn key_cell(caps: &[String]) -> Line {
    let mut cell: Line = Vec::new();
    for (at, cap) in caps.iter().enumerate() {
        if at > 0 {
            cell.push((" (".to_owned(), String::new()));
        }
        cell.push((cap.clone(), CAP_STYLE.to_owned()));
        if at > 0 {
            cell.push((")".to_owned(), String::new()));
        }
    }
    cell
}

/// One line of the legend, with the marks it explains wearing the colour the bar gives keys.
fn legend_line(text: &str) -> Line {
    let mut line: Line = Vec::new();
    let mut rest = text.to_owned();
    while let Some(at) = ["'^'", "'M-'", "'Sh-'"]
        .iter()
        .filter_map(|quoted| rest.find(quoted))
        .min()
    {
        let (before, after) = rest.split_at(at);
        line.push((before.to_owned(), String::new()));
        let quoted = &after[..3.min(after.len())];
        // the quotes stay plain, the mark inside them wears the key colour
        line.push((quoted.to_owned(), String::new()));
        rest = after[quoted.len()..].to_owned();
    }
    line.push((rest, String::new()));
    // the marks inside the quotes: `'^'` is three characters, and the middle one is the cap
    for (index, (segment, style)) in line.iter_mut().enumerate() {
        if style.is_empty()
            && segment.len() == 3
            && segment.starts_with('\'')
            && segment.ends_with('\'')
        {
            let inner: String = segment.chars().skip(1).take(1).collect();
            *segment = "'".to_owned();
            line.insert(index + 1, (inner, CAP_STYLE.to_owned()));
            line.insert(index + 2, ("'".to_owned(), String::new()));
            break;
        }
    }
    line
}

/// `text` split into lines of at most `width`, never ending on a single word.
///
/// A line carrying one word reads as a mistake and costs a row on a page that scrolls; when the
/// last line would hold one word, a word is taken from the line before it, which is the only
/// rebalancing worth doing to a block this short.
#[must_use]
pub fn wrapped(text: &str, width: usize) -> Vec<String> {
    let width = width.max(1);
    let mut lines: Vec<String> = Vec::new();
    let mut line = String::new();
    for word in text.split_whitespace() {
        if line.is_empty() {
            line.push_str(word);
        } else if text_width(&line) + 1 + text_width(word) <= width {
            line.push(' ');
            line.push_str(word);
        } else {
            lines.push(std::mem::take(&mut line));
            line.push_str(word);
        }
    }
    if !line.is_empty() {
        lines.push(line);
    }
    if lines.is_empty() {
        lines.push(String::new());
    }
    if lines.len() > 1
        && lines
            .last()
            .is_some_and(|last| last.split_whitespace().count() == 1)
    {
        let before = &lines[lines.len() - 2];
        if before.split_whitespace().count() > 1 {
            if let Some((head, tail)) = before.rsplit_once(' ') {
                let moved = format!("{tail} {}", lines[lines.len() - 1]);
                if text_width(&moved) <= width {
                    let last = lines.len() - 1;
                    lines[last - 1] = head.to_owned();
                    lines[last] = moved;
                }
            }
        }
    }
    lines
}

#[cfg(test)]
mod tests {
    use super::*;

    fn plain(lines: &[Line]) -> Vec<String> {
        lines
            .iter()
            .map(|line| line.iter().map(|(text, _)| text.as_str()).collect())
            .collect()
    }

    #[test]
    fn the_page_starts_with_its_name_and_the_legend() {
        let page = plain(&page(100, &[]));
        assert_eq!(page[0].trim_start(), "spoider — keys and options");
        assert!(page[1].trim_start().starts_with("'^' stands for Ctrl"));
        assert!(
            page.iter().any(|line| line.contains("this help")),
            "{:?}",
            &page[..10]
        );
    }

    #[test]
    fn a_rebound_key_is_what_the_page_shows() {
        let keymap: Vec<(&str, &str)> = vec![("help", "? f1 ctrl+g")];
        let page = plain(&page(100, &keymap));
        assert!(
            page.iter().any(|line| line.contains("? (F1) (^G)")),
            "{:?}",
            &page[..10]
        );
    }

    #[test]
    fn a_wrapped_block_never_ends_on_a_single_word() {
        let lines = wrapped("one two three four five six seven", 12);
        assert!(lines.iter().all(|line| text_width(line) <= 12), "{lines:?}");
        assert_ne!(
            lines.last().map(|last| last.split_whitespace().count()),
            Some(1),
            "{lines:?}"
        );
    }
}
