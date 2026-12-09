//! The keymap: which chord runs which action, and what a config line may change.
//!
//! The tables are data (`tables.rs`, generated from the implementation that wrote them) so that a
//! config line, the bar and the help screen all read one source. This is what reads them: the
//! spelling rules a terminal forces on us, the resolution of a key to an action, and the refusal of
//! a file that gives one key to two actions.

mod tables;

pub use tables::{Binding, COMMAND, GROUPS, Group, Groups, INPUT, MAP_KEYS, SHARED};

use std::collections::{HashMap, HashSet};

/// What Textual calls a key the reader presses as a character, and what it wants in a binding.
///
/// A person writes `,`; a key event says `comma`; a bare comma in a binding list is the separator
/// between two keys, so the name is what the table and the keymap must carry. This is the only
/// place the two vocabularies meet.
const PRESSED: &[(&str, &str)] = &[
    ("comma", ","),
    ("full_stop", "."),
    ("question_mark", "?"),
    ("equals_sign", "="),
    ("minus", "-"),
    ("grave_accent", "`"),
    ("ctrl+slash", "ctrl+/"),
];

/// Every chord each action answers to: action -> chords, in the order the table lists them.
pub type Chords = HashMap<String, Vec<String>>;

/// A chord that had to be refused, and the sentence that says why.
pub type Clash = (String, String);

/// The string a binding carries when every chord it had was refused.
///
/// An empty string will not do: a keymap lookup that finds `""` is a binding nobody can reach,
/// which is what unbound means, while a *missing* id quietly leaves the binding on the key it was
/// born with and so lies about it.
pub const UNBOUND: &str = "<unbound>";

/// The order a terminal names a chord's modifiers in, read off its own parser: `ctrl+alt+shift+e`
/// arrives as `alt+ctrl+shift+e`. A config line written the other way is a different string and can
/// never match a key event, so every chord read from a file is put in this order.
const MODIFIER_ORDER: &[&str] = &["alt", "ctrl", "shift", "super", "hyper", "meta"];

/// The words that name a modifier rather than a key.
const MODIFIERS: &[&str] = &["ctrl", "shift", "alt", "meta"];

fn pressed(name: &str) -> Option<&'static str> {
    PRESSED
        .iter()
        .find(|(held, _)| *held == name)
        .map(|(_, value)| *value)
}

fn wanted(value: &str) -> Option<&'static str> {
    PRESSED
        .iter()
        .find(|(_, held)| *held == value)
        .map(|(name, _)| *name)
}

/// A chord with its modifiers in the order the terminal will report them.
#[must_use]
pub fn ordered(chord: &str) -> String {
    let parts: Vec<&str> = chord.split('+').collect();
    if parts.len() < 2 {
        return chord.to_owned();
    }
    let (modifiers, key) = parts.split_at(parts.len() - 1);
    let rank = |word: &str| {
        MODIFIER_ORDER
            .iter()
            .position(|known| *known == word)
            .unwrap_or(MODIFIER_ORDER.len())
    };
    let mut ranked = modifiers.to_vec();
    ranked.sort_by_key(|word| rank(word));
    ranked.push(key[0]);
    ranked.join("+")
}

/// A chord as a person would write it: `,` rather than `comma`, modifiers in their order.
#[must_use]
pub fn shown(chord: &str) -> String {
    ordered(pressed(chord).unwrap_or(chord))
}

/// True when a chord is a shape a terminal can actually send.
///
/// Modifiers first, then exactly one key: `ctrl+alt+r` is fine, `e+r` is two keys with nothing
/// holding them together, and `r+alt` puts the modifier where the key belongs. Both of those are
/// stored happily by a parser and can never match a key event, so a line carrying one loses a key
/// silently — this is where they are caught.
#[must_use]
pub fn pressable(chord: &str) -> bool {
    let parts: Vec<&str> = chord.split('+').collect();
    if parts.iter().any(|part| part.is_empty())
        || parts.last().is_some_and(|key| MODIFIERS.contains(key))
    {
        return false;
    }
    parts[..parts.len() - 1]
        .iter()
        .all(|modifier| MODIFIERS.contains(modifier))
}

/// The ways a terminal may name one chord.
///
/// Shift with a letter is one event with two spellings: a terminal speaking the kitty protocol says
/// `shift+w`, and one that does not says the capital, `W`. Both are the same key, so a binding
/// answers to either.
#[must_use]
pub fn spellings(chord: &str) -> Vec<String> {
    if let Some(letter) = chord.strip_prefix("shift+") {
        let mut letters = letter.chars();
        if let (Some(single), None) = (letters.next(), letters.next()) {
            if single.is_alphabetic() {
                return vec![chord.to_owned(), single.to_uppercase().collect()];
            }
        }
    }
    let mut letters = chord.chars();
    if let (Some(single), None) = (letters.next(), letters.next()) {
        if single.is_alphabetic() && single.is_uppercase() {
            return vec![chord.to_owned(), format!("shift+{}", single.to_lowercase())];
        }
    }
    vec![chord.to_owned()]
}

fn every_spelling(chords: &[String]) -> HashSet<String> {
    chords.iter().flat_map(|chord| spellings(chord)).collect()
}

/// Which action a pressed chord belongs to, in whatever spelling the terminal used.
#[must_use]
pub fn action_for(chords: &Chords, key: &str) -> Option<String> {
    let wanted: HashSet<String> = spellings(&shown(key)).into_iter().collect();
    // the table's order decides, so the answer is the same every time
    let mut actions: Vec<&String> = chords.keys().collect();
    actions.sort();
    for action in actions {
        if !wanted.is_disjoint(&every_spelling(&chords[action])) {
            return Some(action.clone());
        }
    }
    None
}

/// The chords each action answers to, and the ones that had to be refused.
///
/// One chord belongs to one action. A file that gives `z` to both `mark` and `fold` is a mistake the
/// format cannot express — the key would run whichever action the table happens to reach first — so
/// the first claim stands, the later one is dropped from that action's list, and the pair is named.
/// Refusing it is the point: a key that does one of two things silently is worse than one that does
/// nothing and says so.
///
/// A line competes with another line; a default is a placeholder that gives way. `cut = ,` takes the
/// comma off the info key without a word, because nothing in the file disagreed — the default did,
/// and the file is the deliberate act.
#[must_use]
pub fn resolve(overrides: &[(&str, &str)], mode: &str) -> (Chords, Vec<Clash>) {
    let mut chords: Chords = HashMap::new();
    let mut action_of: HashMap<&str, &str> = HashMap::new();
    for binding in table(mode) {
        action_of.insert(binding.id, binding.action);
        let keys: Vec<String> = binding
            .key
            .split(',')
            .filter(|part| !part.is_empty())
            .map(shown)
            .collect();
        chords
            .entry(binding.action.to_owned())
            .or_default()
            .extend(keys);
    }

    // the order the file lists the lines decides which of two keeps a chord, so the lines are kept
    // in the order they were read rather than in a map where that order is lost
    let mut from_file: Vec<String> = Vec::new();
    for (id, value) in overrides {
        let Some(action) = action_of.get(id) else {
            continue; // a typo cannot take a key away from anyone
        };
        let listed: Vec<String> = value.split_whitespace().map(shown).collect();
        if listed.is_empty() {
            continue;
        }
        chords.insert((*action).to_owned(), listed);
        from_file.push((*action).to_owned());
    }
    let mut owner: HashMap<String, String> = HashMap::new();
    let mut clashes: Vec<Clash> = Vec::new();
    for action in &from_file {
        let mut kept: Vec<String> = Vec::new();
        for chord in chords.get(action).cloned().unwrap_or_default() {
            match owner.get(&chord) {
                None => {
                    owner.insert(chord.clone(), action.clone());
                    kept.push(chord);
                }
                Some(held) if held != action => {
                    clashes.push((
                        chord.clone(),
                        format!("{chord} is bound to both {held} and {action}"),
                    ));
                }
                Some(_) => {}
            }
        }
        chords.insert(action.clone(), kept);
    }
    let mut defaults: Vec<String> = chords.keys().cloned().collect();
    defaults.sort();
    for action in defaults {
        if from_file.contains(&action) {
            continue;
        }
        let listed = chords.get(&action).cloned().unwrap_or_default();
        let kept: Vec<String> = listed
            .into_iter()
            .filter(|chord| !owner.contains_key(chord))
            .collect();
        for chord in &kept {
            owner.entry(chord.clone()).or_insert_with(|| action.clone());
        }
        chords.insert(action, kept);
    }
    (chords, clashes)
}

fn table(mode: &str) -> &'static [Binding] {
    tables::TABLES
        .iter()
        .find(|(name, _)| *name == mode)
        .map_or(MAP_KEYS, |(_, table)| *table)
}

/// Every chord each action answers to, in the order the bindings list them.
#[must_use]
pub fn action_chords(overrides: &[(&str, &str)], mode: &str) -> Chords {
    resolve(overrides, mode).0
}

/// id -> every chord that action answers to: what the config file, the help screen and the panel bar
/// read. Ids are named after the action *and* the situation it acts on, so this is the only lookup
/// keyed by id.
#[must_use]
pub fn chords_by_id(overrides: &[(&str, &str)], mode: &str) -> Chords {
    let chords = action_chords(overrides, mode);
    let mut by_id: Chords = HashMap::new();
    for binding in table(mode) {
        let listed = chords.get(binding.action).cloned().unwrap_or_else(|| {
            binding
                .key
                .split(',')
                .map(str::trim)
                .filter(|part| !part.is_empty())
                .map(str::to_owned)
                .collect()
        });
        by_id.insert(binding.id.to_owned(), listed);
    }
    by_id
}

/// id -> the first chord its action answers to, which is what the bars show.
///
/// A refused chord leaves its action with nothing to press, and the keymap says so with an empty
/// string rather than a missing id, so nothing quietly falls back to the default and lies.
#[must_use]
pub fn build_keymap(overrides: &[(&str, &str)], mode: &str) -> HashMap<String, String> {
    let chords = action_chords(overrides, mode);
    let mut keymap: HashMap<String, String> = HashMap::new();
    for binding in table(mode) {
        let listed = chords
            .get(binding.action)
            .cloned()
            .unwrap_or_else(|| vec![binding.key.to_owned()]);
        keymap
            .entry(binding.id.to_owned())
            .or_insert_with(|| listed.first().cloned().unwrap_or_default());
    }
    keymap
}

/// binding id -> `"a,b"`, which is the shape a Textual keymap wants.
///
/// Keyed by id, because that is what a shell looks a binding up by and what a config line names.
/// An action-keyed map agrees with that only where an id happens to equal its action name, so
/// `left` and `right` would move the bar and nothing else for as long as it was passed.
#[must_use]
pub fn build_binding_keymap(overrides: &[(&str, &str)]) -> HashMap<String, String> {
    let chords = action_chords(overrides, "command");
    let mut keymap: HashMap<String, String> = HashMap::new();
    for binding in MAP_KEYS {
        let listed = chords.get(binding.action).cloned();
        keymap.insert(
            binding.id.to_owned(),
            match listed {
                Some(listed) if !listed.is_empty() => listed
                    .iter()
                    .flat_map(|chord| spellings(chord))
                    .map(|spelling| wanted(&spelling).unwrap_or(&spelling).to_owned())
                    .collect::<Vec<String>>()
                    .join(","),
                _ => UNBOUND.to_owned(),
            },
        );
    }
    keymap
}

/// Which input action a pressed key belongs to, or None while the key belongs to nobody.
#[must_use]
pub fn input_action(overrides: &[(&str, &str)], key: &str) -> Option<String> {
    action_for(&action_chords(overrides, "input"), key)
}
