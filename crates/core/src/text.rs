//! Cells are counted, not measured.
//!
//! A cell's text is drawn on a character grid, so every question about text is a question about
//! columns: a box is as wide as its longest line, wrapping counts until the column budget is spent,
//! the caret is a column index. `len()` answers the wrong question and so does a font's advance:
//! `日本語` is three characters and six columns, `e` with an accent is two characters and one
//! column, and `⚠️` is two columns while `⚠` is one.
//!
//! The unit is the **cluster**: a base glyph and everything that decorates it. Joiners, variation
//! selectors, combining marks and skin-tone modifiers add nothing; a variation selector that asks
//! for emoji presentation makes the cluster two columns. Summing per codepoint instead would make
//! `👍🏽` four columns, wider than the box drawn around it.

use std::sync::atomic::{AtomicUsize, Ordering};

use unicode_width::UnicodeWidthChar;

/// The zero-width joiner, which glues two emoji into one glyph.
const ZWJ: char = '\u{200d}';
/// Emoji presentation: the cluster is drawn wide.
const VS16: char = '\u{fe0f}';
/// Text presentation: the cluster is drawn narrow, whatever the base would be alone.
const VS15: char = '\u{fe0e}';

/// The tab stop the editor is set to, until the settings file says otherwise.
pub const DEFAULT_TAB: usize = 4;

/// The tab stop in force.
///
/// A tab is measured wherever text is measured — a box's width, a wrap, a caret's column — so the
/// stop is one number for the whole program rather than a parameter on every function that counts
/// columns. The settings file sets it once, at startup and again whenever the file is read, which is
/// what the reference does with the same value.
static TAB_WIDTH: AtomicUsize = AtomicUsize::new(DEFAULT_TAB);

/// The tab stop in force, which is what every measurement of a line uses.
#[must_use]
pub fn tab_width() -> usize {
    TAB_WIDTH.load(Ordering::Relaxed).max(1)
}

/// Set the tab stop: the settings file's `tab_width`, from one cell to sixteen.
pub fn set_tab_width(width: usize) {
    TAB_WIDTH.store(width.clamp(1, 16), Ordering::Relaxed);
}

/// Whether this character decorates the one before it rather than taking columns of its own.
///
/// `unicode-width` already calls combining marks and format characters zero, so this only adds the
/// cases a table cannot decide alone: the joiner, the two variation selectors, and the skin-tone
/// modifiers, which are wide alone and invisible after a hand.
#[must_use]
pub fn is_continuation(ch: char) -> bool {
    ch == ZWJ
        || ch == VS15
        || ch == VS16
        || ('\u{1f3fb}'..='\u{1f3ff}').contains(&ch)
        || ch.width().is_none_or(|width| width == 0)
}

/// Split text into the units a terminal draws as one thing.
///
/// A cluster starts at a character that is not decoration, carries the decoration after it, and a
/// joiner also adopts the character that follows, so a joined emoji stays one glyph instead of
/// three. The pieces are slices of the original and no text is rebuilt.
#[must_use]
pub fn clusters(text: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut start = 0;
    let mut joined = false;
    for (offset, ch) in text.char_indices() {
        if offset > 0 && !(is_continuation(ch) || joined) {
            out.push(&text[start..offset]);
            start = offset;
        }
        joined = ch == ZWJ;
    }
    if start < text.len() {
        out.push(&text[start..]);
    }
    out
}

/// How many columns one cluster takes.
#[must_use]
pub fn cluster_width(cluster: &str) -> usize {
    if cluster.contains(VS16) {
        return 2; // emoji presentation, asked for by the selector
    }
    for ch in cluster.chars() {
        if is_continuation(ch) {
            continue;
        }
        return ch.width().unwrap_or(0);
    }
    0
}

/// How many columns a line of text takes, once its tabs are drawn.
#[must_use]
pub fn text_width(text: &str) -> usize {
    text_width_at(text, tab_width())
}

/// How many columns a line of text takes with tabs drawn to this stop.
#[must_use]
pub fn text_width_at(text: &str, tab: usize) -> usize {
    clusters(&expand_tabs(text, tab))
        .into_iter()
        .map(cluster_width)
        .sum()
}

/// The text with its tabs drawn out into spaces, one stop at a time.
#[must_use]
pub fn expand_tabs(text: &str, tab: usize) -> String {
    if !text.contains('\t') {
        return text.to_owned();
    }
    let tab = tab.max(1);
    let mut out = String::with_capacity(text.len() + tab);
    let mut column = 0;
    for ch in text.chars() {
        if ch == '\t' {
            let next = (column / tab + 1) * tab;
            for _ in column..next {
                out.push(' ');
            }
            column = next;
        } else {
            out.push(ch);
            column += ch.width().unwrap_or(0);
        }
    }
    out
}

/// `value` as prose: its wraps joined, its paragraph breaks kept.
///
/// A cell holds line breaks of two kinds and only one of them is content. A single break is where
/// the cell was wrapped, which happened at whatever width it was drawn in and means nothing to a
/// reader elsewhere; two or more in a row are a paragraph the writer asked for.
#[must_use]
pub fn unwrapped(value: &str) -> String {
    let mut paragraphs: Vec<String> = Vec::new();
    let mut block: Vec<&str> = Vec::new();
    let push = |block: &mut Vec<&str>, paragraphs: &mut Vec<String>| {
        let joined: Vec<&str> = block
            .iter()
            .map(|line| line.trim())
            .filter(|l| !l.is_empty())
            .collect();
        if !joined.is_empty() {
            paragraphs.push(joined.join(" "));
        }
        block.clear();
    };
    for line in value.split('\n') {
        if line.trim().is_empty() {
            push(&mut block, &mut paragraphs);
        } else {
            block.push(line);
        }
    }
    push(&mut block, &mut paragraphs);
    paragraphs.join("\n\n")
}

/// `text` with control characters removed, except the line break and the tab.
///
/// A cell holds more than one line, so a newline is content, and a tab is one of the things a
/// person pastes out of a table: both stay, and `expand_tabs` decides how wide the tab is drawn.
#[must_use]
pub fn clean_text(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut chars = text.chars().peekable();
    while let Some(ch) = chars.next() {
        match ch {
            '\r' => {
                if chars.peek() == Some(&'\n') {
                    chars.next();
                }
                out.push('\n');
            }
            '\n' | '\t' => out.push(ch),
            control if control.is_control() => {}
            other => out.push(other),
        }
    }
    out
}

/// Keep the start of `text`, ellipsised, never wider than `limit` columns.
#[must_use]
pub fn clip_head(text: &str, limit: usize) -> String {
    if limit == 0 {
        return String::new();
    }
    if text_width(text) <= limit {
        return text.to_owned();
    }
    let mut kept = String::new();
    let mut used = 0;
    for cluster in clusters(text) {
        let width = cluster_width(cluster);
        if used + width > limit - 1 {
            break;
        }
        kept.push_str(cluster);
        used += width;
    }
    kept.push('…');
    kept
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn plain_text_is_one_column_a_character() {
        assert_eq!(text_width("abc"), 3);
        assert_eq!(text_width(""), 0);
    }

    #[test]
    fn wide_glyphs_take_two_columns() {
        assert_eq!(text_width("日本語"), 6);
        assert_eq!(text_width("한국어"), 6);
    }

    #[test]
    fn a_combining_mark_rides_on_its_base() {
        assert_eq!(text_width("e\u{301}"), 1);
        assert_eq!(clusters("e\u{301}").len(), 1);
    }

    #[test]
    fn emoji_presentation_is_asked_for_by_the_selector() {
        assert_eq!(text_width("\u{26a0}"), 1, "a warning sign alone is narrow");
        assert_eq!(
            text_width("\u{26a0}\u{fe0f}"),
            2,
            "and wide when it asks to be an emoji"
        );
    }

    #[test]
    fn an_emoji_with_a_skin_tone_stays_two_columns() {
        assert_eq!(text_width("\u{1f44d}"), 2);
        assert_eq!(
            text_width("\u{1f44d}\u{1f3fd}"),
            2,
            "the modifier adds nothing"
        );
        assert_eq!(clusters("\u{1f44d}\u{1f3fd}").len(), 1);
    }

    #[test]
    fn a_joined_emoji_is_one_glyph_and_two_columns() {
        let family = "\u{1f468}\u{200d}\u{1f469}\u{200d}\u{1f467}";
        assert_eq!(clusters(family).len(), 1, "the joiner makes it one cluster");
        assert_eq!(text_width(family), 2);
    }

    #[test]
    fn a_flag_is_two_regional_indicators_and_two_columns() {
        assert_eq!(text_width("\u{1f1ef}\u{1f1f5}"), 2);
    }

    #[test]
    fn a_zero_width_space_takes_nothing() {
        assert_eq!(text_width("a\u{200b}b"), 2);
    }

    #[test]
    fn tabs_advance_to_the_next_stop() {
        assert_eq!(expand_tabs("a\tb", 4), "a   b");
        assert_eq!(expand_tabs("abcd\tb", 4), "abcd    b");
        assert_eq!(text_width_at("a\tb", 4), 5);
        assert_eq!(text_width_at("a\tb", 8), 9);
    }

    #[test]
    fn clipping_keeps_the_columns_and_ends_in_an_ellipsis() {
        assert_eq!(clip_head("abcdefgh", 4), "abc…");
        assert_eq!(clip_head("abc", 4), "abc");
        assert_eq!(clip_head("日本語日本", 4), "日…");
    }

    #[test]
    fn control_characters_go_and_the_line_break_stays() {
        assert_eq!(clean_text("bell\u{7} here"), "bell here");
        assert_eq!(clean_text("one\r\ntwo"), "one\ntwo");
        assert_eq!(clean_text("kept\u{200d}joined"), "kept\u{200d}joined");
    }
}
