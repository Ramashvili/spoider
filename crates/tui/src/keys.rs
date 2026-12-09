//! A key event, turned into the name the tables use.
//!
//! The tables are written the way a person writes a chord — `ctrl+k`, `shift+enter`, `W` — and a
//! terminal reports a key event. This is the one place the two meet, and the only place that has to
//! know that a terminal says a shifted letter by capitalising it.

use crossterm::event::{KeyCode, KeyEvent, KeyModifiers};

/// A key event as the name the tables use: `left`, `ctrl+k`, `W`.
/// What a key types when shift is held, on the layout every terminal in the wild assumes for
/// punctuation. A layout that puts something else there types that something else, and the chord it
/// reports is the one the tables answer.
fn shifted(ch: char) -> Option<char> {
    const PAIRS: &[(char, char)] = &[
        ('`', '~'),
        ('1', '!'),
        ('2', '@'),
        ('3', '#'),
        ('4', '$'),
        ('5', '%'),
        ('6', '^'),
        ('7', '&'),
        ('8', '*'),
        ('9', '('),
        ('0', ')'),
        ('-', '_'),
        ('=', '+'),
        ('[', '{'),
        (']', '}'),
        ('\\', '|'),
        (';', ':'),
        ('\'', '"'),
        (',', '<'),
        ('.', '>'),
        ('/', '?'),
    ];
    PAIRS
        .iter()
        .find(|(plain, _)| *plain == ch)
        .map(|(_, glyph)| *glyph)
}

pub fn chord_of(key: KeyEvent) -> String {
    let mut modifiers: Vec<&str> = Vec::new();
    if key.modifiers.contains(KeyModifiers::ALT) {
        modifiers.push("alt");
    }
    if key.modifiers.contains(KeyModifiers::CONTROL) {
        modifiers.push("ctrl");
    }
    // a letter carries its shift in the capital it becomes; every other key has to say so, or
    // `shift+enter` arrives as `enter` and ends the cell instead of starting a line
    if key.modifiers.contains(KeyModifiers::SHIFT) && !matches!(key.code, KeyCode::Char(_)) {
        modifiers.push("shift");
    }
    let name = match key.code {
        KeyCode::Char(' ') => "space".to_owned(),
        KeyCode::Char(ch) => {
            // shift with a letter is the capital as far as a terminal is concerned, and shift with
            // punctuation is the glyph the reader sees: a terminal that reports the two apart says
            // `shift+/` for the key that types `?`, which is the key the tables name
            if key.modifiers.contains(KeyModifiers::SHIFT) {
                if ch.is_alphabetic() {
                    ch.to_uppercase().to_string()
                } else {
                    shifted(ch).map_or_else(|| ch.to_string(), |glyph| glyph.to_string())
                }
            } else {
                ch.to_string()
            }
        }
        KeyCode::Enter => "enter".to_owned(),
        KeyCode::Tab => "tab".to_owned(),
        KeyCode::Esc => "escape".to_owned(),
        KeyCode::Backspace => "backspace".to_owned(),
        KeyCode::Delete => "delete".to_owned(),
        KeyCode::Insert => "insert".to_owned(),
        KeyCode::Left => "left".to_owned(),
        KeyCode::Right => "right".to_owned(),
        KeyCode::Up => "up".to_owned(),
        KeyCode::Down => "down".to_owned(),
        KeyCode::Home => "home".to_owned(),
        KeyCode::End => "end".to_owned(),
        KeyCode::PageUp => "pageup".to_owned(),
        KeyCode::PageDown => "pagedown".to_owned(),
        KeyCode::F(number) => format!("f{number}"),
        _ => String::new(),
    };
    if modifiers.is_empty() {
        name
    } else {
        format!("{}+{}", modifiers.join("+"), name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(code: KeyCode, modifiers: KeyModifiers) -> KeyEvent {
        KeyEvent::new(code, modifiers)
    }

    #[test]
    fn a_plain_key_is_its_own_name() {
        assert_eq!(chord_of(key(KeyCode::Left, KeyModifiers::NONE)), "left");
        assert_eq!(chord_of(key(KeyCode::Tab, KeyModifiers::NONE)), "tab");
        assert_eq!(chord_of(key(KeyCode::Char('w'), KeyModifiers::NONE)), "w");
    }

    #[test]
    fn a_shifted_letter_is_the_capital() {
        assert_eq!(chord_of(key(KeyCode::Char('W'), KeyModifiers::SHIFT)), "W");
    }

    #[test]
    fn shift_on_a_key_that_has_no_capital_says_so() {
        // a terminal without the keyboard protocol cannot send this apart from a plain enter, which
        // is why the shell asks for the protocol before it starts listening
        assert_eq!(
            chord_of(key(KeyCode::Enter, KeyModifiers::SHIFT)),
            "shift+enter"
        );
        assert_eq!(
            chord_of(key(KeyCode::Left, KeyModifiers::SHIFT)),
            "shift+left"
        );
        assert_eq!(
            chord_of(key(KeyCode::PageDown, KeyModifiers::SHIFT)),
            "shift+pagedown"
        );
    }

    #[test]
    fn modifiers_come_in_the_order_a_terminal_names_them() {
        assert_eq!(
            chord_of(key(KeyCode::Char('k'), KeyModifiers::CONTROL)),
            "ctrl+k"
        );
        assert_eq!(
            chord_of(key(
                KeyCode::Left,
                KeyModifiers::CONTROL | KeyModifiers::SHIFT
            )),
            "ctrl+shift+left"
        );
        assert_eq!(
            chord_of(key(
                KeyCode::Char('e'),
                KeyModifiers::CONTROL | KeyModifiers::ALT
            )),
            "alt+ctrl+e"
        );
    }

    #[test]
    fn a_function_key_and_a_space_are_named() {
        assert_eq!(chord_of(key(KeyCode::F(9), KeyModifiers::NONE)), "f9");
        assert_eq!(
            chord_of(key(KeyCode::Char(' '), KeyModifiers::NONE)),
            "space"
        );
    }
}
