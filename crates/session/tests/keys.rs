//! The keymap answers what the implementation being replaced answers.
//!
//! Spelling is where a keymap goes quietly wrong: a chord whose modifiers are in the wrong order
//! never matches a key event, and one that lost its only chord keeps working on the key it was born
//! with. So the golden carries the spelling rules, three whole keymaps, the id-keyed chords the
//! config and the bar read, the clash a bad file earns, and the lookup of a pressed key in both
//! modes.

use std::collections::HashMap;
use std::path::Path;

use serde::Deserialize;
use spoider_session::keys;

#[derive(Deserialize)]
struct Golden {
    ordered: HashMap<String, String>,
    shown: HashMap<String, String>,
    pressable: HashMap<String, bool>,
    spellings: HashMap<String, Vec<String>>,
    keymap: HashMap<String, String>,
    keymap_input: HashMap<String, String>,
    keymap_overridden: HashMap<String, String>,
    binding_keymap: HashMap<String, String>,
    chords_by_id: HashMap<String, Vec<String>>,
    clashes: Vec<(String, String)>,
    action_for: HashMap<String, Option<String>>,
    input_for: HashMap<String, Option<String>>,
}

/// The lines of a file that overrides three keys and gives one of them away twice.
fn overrides() -> Vec<(&'static str, &'static str)> {
    vec![
        ("cut", "ctrl+x"),
        ("undo", "alt+z"),
        ("mark", "ctrl+x"),
        ("nothing_is_called_this", "ctrl+q"),
    ]
}

fn golden() -> Golden {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/corpus/golden/keys.json");
    serde_json::from_str(&std::fs::read_to_string(&path).expect("the golden exists"))
        .expect("the golden parses")
}

#[test]
fn every_rule_of_spelling_is_the_same() {
    let want = golden();
    for (chord, theirs) in &want.ordered {
        assert_eq!(&keys::ordered(chord), theirs, "ordered({chord})");
    }
    for (chord, theirs) in &want.shown {
        assert_eq!(&keys::shown(chord), theirs, "shown({chord})");
    }
    for (chord, theirs) in &want.pressable {
        assert_eq!(&keys::pressable(chord), theirs, "pressable({chord})");
    }
    for (chord, theirs) in &want.spellings {
        assert_eq!(&keys::spellings(chord), theirs, "spellings({chord})");
    }
}

#[test]
fn the_keymaps_are_the_same() {
    let want = golden();
    let compare = |ours: HashMap<String, String>, theirs: &HashMap<String, String>, what: &str| {
        let mut names: Vec<&String> = theirs.keys().collect();
        names.sort();
        for name in names {
            assert_eq!(ours.get(name), Some(&theirs[name]), "{what}: {name}");
        }
        assert_eq!(ours.len(), theirs.len(), "{what}: the same number of ids");
    };
    compare(
        keys::build_keymap(&[], "command"),
        &want.keymap,
        "the map's keymap",
    );
    compare(
        keys::build_keymap(&[], "input"),
        &want.keymap_input,
        "the input keymap",
    );
    compare(
        keys::build_keymap(&overrides(), "command"),
        &want.keymap_overridden,
        "the overridden keymap",
    );
    compare(
        keys::build_binding_keymap(&[]),
        &want.binding_keymap,
        "the shell's keymap",
    );
}

#[test]
fn the_chords_by_id_and_the_clashes_are_the_same() {
    let want = golden();
    let ours = keys::chords_by_id(&[], "command");
    let mut names: Vec<&String> = want.chords_by_id.keys().collect();
    names.sort();
    for name in names {
        assert_eq!(
            ours.get(name),
            Some(&want.chords_by_id[name]),
            "chords of {name}"
        );
    }
    assert_eq!(ours.len(), want.chords_by_id.len());

    let (_, clashes) = keys::resolve(&overrides(), "command");
    assert_eq!(
        clashes, want.clashes,
        "a file that gives one chord to two actions is refused"
    );
}

#[test]
fn a_pressed_key_reaches_the_same_action() {
    let want = golden();
    let map = keys::action_chords(&[], "command");
    for (key, theirs) in &want.action_for {
        assert_eq!(&keys::action_for(&map, key), theirs, "map: {key}");
    }
    for (key, theirs) in &want.input_for {
        assert_eq!(&keys::input_action(&[], key), theirs, "input: {key}");
    }
}

#[test]
fn every_key_is_in_the_file_once() {
    // the config file reads its keys by group, so a binding left out of GROUPS is a key nobody can
    // rebind; one listed twice would be printed twice
    let listed = |mode: &str, ids: &mut Vec<String>| {
        for (_, group) in keys::GROUPS
            .iter()
            .find(|(name, _)| *name == mode)
            .map_or(&[][..], |(_, groups)| *groups)
        {
            for id in *group {
                ids.push((*id).to_owned());
            }
        }
    };
    for (mode, table) in [
        ("shared", keys::SHARED),
        ("command", keys::COMMAND),
        ("input", keys::INPUT),
    ] {
        let mut ids: Vec<String> = Vec::new();
        listed(mode, &mut ids);
        let mut unique = ids.clone();
        unique.sort();
        unique.dedup();
        assert_eq!(
            unique.len(),
            ids.len(),
            "{mode}: a key is in the file twice"
        );
        let mut from_table: Vec<String> =
            table.iter().map(|binding| binding.id.to_owned()).collect();
        from_table.sort();
        unique.sort();
        assert_eq!(
            unique, from_table,
            "{mode}: the file and the table name the same keys"
        );
    }
}
