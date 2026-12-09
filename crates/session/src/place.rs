//! Which place the keys are in, said in the words the cursor line uses.
//!
//! A screen whose keys mean different things in different places has to say which place is
//! listening, and it has to say it in one line: `main pane · find · multi-selection`. The first of
//! these that is true wins, the sub-states are listed in the order `esc` leaves them, and the count
//! of a set is not here — it is on the cursor line, where the reader looks to see what they picked.

use crate::selection::Selection;

/// The keymap in force: the map's, or a prompt's, or a page's.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub enum Mode {
    /// The map: arrows move, `^` chords act.
    #[default]
    Keys,
    /// The help page, which is read with arrows and left with `esc`.
    Help,
    /// A question with choices, waiting for an answer.
    Ask,
    /// Something went wrong, said in a line the reader has to acknowledge.
    Error,
    /// A one-line prompt that wants text, named after what it will do with it.
    Prompt(String),
}

impl Mode {
    /// The name the cursor line gives this mode.
    #[must_use]
    pub fn place(&self) -> String {
        match self {
            Self::Keys => String::new(),
            Self::Help => "help page".to_owned(),
            Self::Ask => "question".to_owned(),
            Self::Error => "error".to_owned(),
            Self::Prompt(what) => format!("prompt: {what}"),
        }
    }

    /// Whether the keys are the map's, which is the only mode where a cell can be typed into.
    #[must_use]
    pub fn is_map(&self) -> bool {
        *self == Self::Keys
    }
}

/// Everything the cursor line needs to name where the keys are.
#[derive(Debug, Clone, Default)]
pub struct Place {
    pub mode: Mode,
    /// A cell is open for typing.
    pub editing: bool,
    /// The cut stack is the pane in view.
    pub stack_open: bool,
    /// A find is running, as a sub-state of the pane.
    pub find: bool,
}

impl Place {
    /// Where the keys are, in words.
    #[must_use]
    pub fn words(&self, selection: &Selection) -> String {
        if !self.mode.is_map() {
            return self.mode.place();
        }
        if self.editing {
            return "cell edit".to_owned();
        }
        // a find and a set picked by hand are sub-states of the pane they run in, not places of
        // their own: the pane is still where the keys are, and they are listed in the order esc
        // leaves them
        let mut states = vec![if self.stack_open {
            "cut stack"
        } else {
            "main pane"
        }];
        if self.find {
            states.push("find");
        }
        if selection.is_set() {
            states.push("multi-selection"); // the count is on the cursor line, not here
        }
        states.join(" · ")
    }
}

/// Leave the innermost sub-state the pane is in, and say whether there was one.
///
/// A find and a set picked by hand are states of the pane rather than places of their own, and both
/// can be running at once. `words` names them left to right with the innermost last, and `esc` backs
/// out from the right: the picks go first, then the find, and the pane's own escape comes when
/// neither is left. A caller that gets `false` is the pane itself.
pub fn leave_sub_state(place: &mut Place, selection: &mut Selection) -> bool {
    if selection.is_set() || selection.anchor.is_some() {
        selection.anchor = None;
        selection.picks.clear();
        return true;
    }
    if place.find {
        place.find = false;
        return true;
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;

    fn selection(picked: bool) -> Selection {
        let mut selection = Selection::new("a");
        if picked {
            selection.hold(["a".to_owned(), "b".to_owned()]);
        }
        selection
    }

    #[test]
    fn the_map_is_the_pane_and_nothing_else() {
        let place = Place::default();
        assert_eq!(place.words(&selection(false)), "main pane");
        assert_eq!(
            Place {
                stack_open: true,
                ..Place::default()
            }
            .words(&selection(false)),
            "cut stack"
        );
    }

    #[test]
    fn sub_states_are_listed_in_the_order_esc_leaves_them() {
        let both = Place {
            find: true,
            ..Place::default()
        };
        assert_eq!(
            both.words(&selection(true)),
            "main pane · find · multi-selection"
        );
        assert_eq!(both.words(&selection(false)), "main pane · find");
        assert_eq!(
            Place::default().words(&selection(true)),
            "main pane · multi-selection"
        );
    }

    #[test]
    fn escape_backs_out_from_the_right() {
        let mut place = Place {
            find: true,
            ..Place::default()
        };
        let mut selection = selection(true);
        assert!(
            leave_sub_state(&mut place, &mut selection),
            "the picks go first"
        );
        assert!(!selection.is_set());
        assert_eq!(place.words(&selection), "main pane · find");
        assert!(leave_sub_state(&mut place, &mut selection), "then the find");
        assert_eq!(place.words(&selection), "main pane");
        assert!(
            !leave_sub_state(&mut place, &mut selection),
            "and then the pane itself answers"
        );
    }

    #[test]
    fn a_drawer_says_only_itself() {
        assert_eq!(
            Place {
                mode: Mode::Help,
                find: true,
                ..Place::default()
            }
            .words(&selection(true)),
            "help page"
        );
        assert_eq!(
            Place {
                mode: Mode::Ask,
                ..Place::default()
            }
            .words(&selection(false)),
            "question"
        );
        assert_eq!(
            Place {
                mode: Mode::Prompt("save as".to_owned()),
                ..Place::default()
            }
            .words(&selection(false)),
            "prompt: save as"
        );
        assert_eq!(
            Place {
                editing: true,
                stack_open: true,
                ..Place::default()
            }
            .words(&selection(true)),
            "cell edit",
            "typing into a cell beats the pane it is in"
        );
    }
}
