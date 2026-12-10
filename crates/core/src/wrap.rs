//! Prose: justified to a width, and read back as paragraphs.
//!
//! A cell holds line breaks of two kinds and only one of them is content. A single break is where
//! the text was wrapped, which happened at whatever width it was drawn in; two or more in a row are
//! a paragraph the writer asked for. `reflow` writes the first kind, `unwrapped` reads the words
//! back, and both take the same view of what a paragraph is.

use crate::text::text_width;

/// A cell's text split at its paragraph breaks: the blocks between runs of blank lines.
///
/// A blank line is one with nothing but spaces and tabs on it, and any number of them in a row is
/// one break. Lines inside a block keep their own breaks, which is what lets `unwrapped` join a
/// wrapped sentence and `reflow` refill it.
#[must_use]
pub fn paragraphs(text: &str) -> Vec<String> {
    let mut blocks: Vec<Vec<&str>> = Vec::new();
    let mut current: Vec<&str> = Vec::new();
    for line in text.split('\n') {
        if line.trim_matches([' ', '\t']).is_empty() {
            if !current.is_empty() {
                blocks.push(std::mem::take(&mut current));
            }
        } else {
            current.push(line);
        }
    }
    if !current.is_empty() {
        blocks.push(current);
    }
    blocks.into_iter().map(|lines| lines.join("\n")).collect()
}

/// A cell's text as prose: its wraps joined, its paragraph breaks kept.
#[must_use]
pub fn unwrapped(value: &str) -> String {
    let joined: Vec<String> = paragraphs(value)
        .iter()
        .map(|block| {
            block
                .split('\n')
                .map(str::trim)
                .filter(|line| !line.is_empty())
                .collect::<Vec<&str>>()
                .join(" ")
        })
        .filter(|block| !block.is_empty())
        .collect();
    joined.join("\n\n")
}

/// `text` filled to `width` columns, keeping the blank lines between paragraphs.
///
/// The fill takes the text as prose: a tab, a run of spaces and a single break all become the one
/// space between two words, which is how a terminal editor justifies. A word wider than the width
/// stands on its own line rather than being broken.
#[must_use]
pub fn reflow(text: &str, width: usize) -> String {
    let width = width.max(1);
    let body = text.replace("\r\n", "\n").replace('\r', "\n");
    let mut wrapped: Vec<String> = Vec::new();
    for paragraph in paragraphs(&body) {
        let words: Vec<&str> = paragraph.split_whitespace().collect();
        if words.is_empty() {
            wrapped.push(String::new());
            continue;
        }
        let mut lines: Vec<String> = Vec::new();
        let mut current = words[0].to_owned();
        for word in &words[1..] {
            let candidate = format!("{current} {word}");
            if text_width(&candidate) <= width {
                current = candidate;
            } else {
                lines.push(current);
                current = (*word).to_owned();
            }
        }
        lines.push(current);
        wrapped.push(lines.join("\n"));
    }
    wrapped.join("\n\n")
}

/// `1 cut`, `2 cuts`: a sentence that says "1 cuts" reads like a bug.
#[must_use]
pub fn counted(number: usize, word: &str) -> String {
    if number == 1 {
        format!("{number} {word}")
    } else {
        format!("{number} {word}s")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_wrapped_line_is_joined_and_a_blank_line_is_kept() {
        assert_eq!(unwrapped("one\ntwo\n\nthree"), "one two\n\nthree");
        assert_eq!(unwrapped("  padded\n  lines  "), "padded lines");
        assert_eq!(
            unwrapped("a\n \n b"),
            "a\n\nb",
            "a blank line with a space is a break"
        );
    }

    #[test]
    fn justifying_fills_to_the_width() {
        let text = "the quick brown fox jumps over the lazy dog";
        let filled = reflow(text, 15);
        assert_eq!(filled, "the quick brown\nfox jumps over\nthe lazy dog");
        for line in filled.split('\n') {
            assert!(text_width(line) <= 15, "{line:?} is over fifteen");
        }
    }

    #[test]
    fn justifying_keeps_one_blank_line_between_paragraphs() {
        assert_eq!(reflow("first\n\n\n\nsecond", 40), "first\n\nsecond");
        assert_eq!(reflow("first\n \nsecond", 40), "first\n\nsecond");
    }

    #[test]
    fn justifying_turns_every_kind_of_space_into_one() {
        assert_eq!(reflow("a\tb   c\nd", 40), "a b c d");
    }

    #[test]
    fn a_word_wider_than_the_width_stands_on_its_own_line() {
        assert_eq!(reflow("short extraordinarily", 5), "short\nextraordinarily");
    }

    #[test]
    fn the_count_reads_as_a_sentence() {
        assert_eq!(counted(1, "cell"), "1 cell");
        assert_eq!(counted(2, "cell"), "2 cells");
    }
}
