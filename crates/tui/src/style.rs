//! A style string, turned into what a terminal understands.
//!
//! The picture writes styles as the words a person would use — `cyan`, `reverse`, `bright_black` —
//! because the terminal's own palette decides the colour and nothing here may name a hex value. This
//! is the one place those words become a `crossterm` style, and the one place that knows the
//! vocabulary: everything above it speaks words.

use crossterm::style::{Attribute, Color};

/// The attributes a picture may ask for, in the order they are turned on.
const ATTRIBUTES: [(&str, Attribute); 4] = [
    ("reverse", Attribute::Reverse),
    ("underline", Attribute::Underlined),
    ("bold", Attribute::Bold),
    ("dim", Attribute::Dim),
];

/// The palette a picture may name, by the word it uses.
fn colour(word: &str) -> Option<Color> {
    let colour = match word {
        "black" => Color::Black,
        "red" => Color::DarkRed,
        "green" => Color::DarkGreen,
        "yellow" => Color::DarkYellow,
        "blue" => Color::DarkBlue,
        "magenta" => Color::DarkMagenta,
        "cyan" => Color::DarkCyan,
        "white" => Color::Grey,
        "bright_black" => Color::DarkGrey,
        "bright_red" => Color::Red,
        "bright_green" => Color::Green,
        "bright_yellow" => Color::Yellow,
        "bright_blue" => Color::Blue,
        "bright_magenta" => Color::Magenta,
        "bright_cyan" => Color::Cyan,
        "bright_white" => Color::White,
        _ => return None,
    };
    Some(colour)
}

/// What a style string means: a foreground, an optional background, and attributes.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Paint {
    pub foreground: Option<Color>,
    pub background: Option<Color>,
    pub attributes: Vec<Attribute>,
}

/// Read a style string: `cyan`, `cyan reverse`, `green on bright_black`, `bright_black underline`.
///
/// A word nobody knows is ignored rather than refused: a style is a hint about how to draw, and a
/// hint this build cannot honour should leave the text readable rather than blank.
#[must_use]
pub fn parse(style: &str) -> Paint {
    let mut paint = Paint::default();
    let mut words = style.split_whitespace();
    let mut background = false;
    while let Some(word) = words.next() {
        if word == "on" {
            background = true;
            continue;
        }
        if let Some((_, attribute)) = ATTRIBUTES.iter().find(|(name, _)| *name == word) {
            paint = paint.with(*attribute);
            continue;
        }
        if word == "not" {
            // `not reverse` turns one off again, which a picture uses to keep a mark out of the block
            if let Some(next) = words.next() {
                if let Some((_, attribute)) = ATTRIBUTES.iter().find(|(name, _)| *name == next) {
                    paint.attributes.retain(|held| held != attribute);
                }
            }
            continue;
        }
        if let Some(named) = colour(word) {
            if background {
                paint.background = Some(named);
            } else {
                paint.foreground = Some(named);
            }
        }
    }
    paint
}

impl Paint {
    #[must_use]
    fn with(mut self, attribute: Attribute) -> Self {
        if !self.attributes.contains(&attribute) {
            self.attributes.push(attribute);
        }
        self
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_colour_is_a_foreground() {
        let paint = parse("cyan");
        assert_eq!(paint.foreground, Some(Color::DarkCyan));
        assert!(paint.background.is_none());
    }

    #[test]
    fn the_word_bright_is_its_own_colour() {
        assert_eq!(parse("bright_black").foreground, Some(Color::DarkGrey));
        assert_eq!(
            parse("bright_black").foreground,
            parse("cyan").foreground.map(|_| Color::DarkGrey)
        );
    }

    #[test]
    fn attributes_ride_along() {
        let paint = parse("cyan reverse");
        assert_eq!(paint.foreground, Some(Color::DarkCyan));
        assert_eq!(paint.attributes, vec![Attribute::Reverse]);
    }

    #[test]
    fn a_background_says_on() {
        let paint = parse("green on black");
        assert_eq!(paint.foreground, Some(Color::DarkGreen));
        assert_eq!(paint.background, Some(Color::Black));
    }

    #[test]
    fn not_turns_one_off_again() {
        assert!(parse("cyan reverse not reverse").attributes.is_empty());
    }

    #[test]
    fn a_word_nobody_knows_is_ignored() {
        let paint = parse("cyan sideways");
        assert_eq!(paint.foreground, Some(Color::DarkCyan));
    }

    #[test]
    fn nothing_is_a_default_foreground() {
        assert_eq!(parse(""), Paint::default());
    }
}
