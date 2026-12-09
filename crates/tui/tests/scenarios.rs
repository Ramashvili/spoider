//! The two programs, given the same keys, should say the same thing.
//!
//! Each script in `tests/corpus/golden/scenarios.json` was replayed through the Python app — the
//! program this is a port of — and the state after every key written down. Here the same keys go
//! through the Rust shell, and every state is compared. A difference is either a bug in the port or a
//! decision written down in `tests/corpus/known-differences.md`; it is never something to paper over
//! by regenerating the golden, because the golden is the old program's answer.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};
use spoider_core::Document;
use spoider_core::document::Node;
use spoider_session::Session;
use spoider_tui::shell::Shell;

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .join("tests/corpus")
}

/// The way to a cell from the root: `2.0` is the first child of the third branch.
fn path_of(root: &Node, wanted: &str) -> Option<String> {
    fn walk(node: &Node, wanted: &str, way: &mut Vec<usize>) -> Option<String> {
        if node.id == wanted {
            return Some(
                way.iter()
                    .map(usize::to_string)
                    .collect::<Vec<_>>()
                    .join("."),
            );
        }
        for (index, child) in node.children.iter().enumerate() {
            way.push(index);
            if let Some(found) = walk(child, wanted, way) {
                return Some(found);
            }
            way.pop();
        }
        None
    }
    walk(root, wanted, &mut Vec::new())
}

/// The word the file uses for a shape and a colouring: `branch-left`, not `BranchLeft`.
fn layout_word(shape: spoider_core::Shape) -> &'static str {
    match shape {
        spoider_core::Shape::Spider => "spider",
        spoider_core::Shape::Branch => "branch",
        spoider_core::Shape::BranchLeft => "branch-left",
        spoider_core::Shape::Column => "column",
        spoider_core::Shape::Pyramid => "pyramid",
        spoider_core::Shape::Bush => "bush",
    }
}

fn colours_word(colours: spoider_core::Colours) -> &'static str {
    match colours {
        spoider_core::Colours::Depth => "depth",
        spoider_core::Colours::Family => "family",
    }
}

fn shape(node: &Node) -> Value {
    json!({
        "text": node.text,
        // the old program keeps an unmarked cell's mark as nothing at all, and the port as an empty
        // string: the picture is the same, so the comparison says so
        "mark": if node.mark.is_empty() { Value::Null } else { json!(node.mark) },
        "collapsed": node.collapsed,
        "children": node.children.iter().map(shape).collect::<Vec<_>>(),
    })
}

fn state(shell: &Shell) -> Value {
    let session = &shell.session;
    let (document, focus, picks) = match session.panel.as_ref() {
        Some(panel) => (
            &panel.document,
            panel.selection.selected.clone(),
            panel.selection.picks.clone(),
        ),
        None => (
            &session.document,
            session.selection.selected.clone(),
            session.selection.picks.clone(),
        ),
    };
    let document_settings = document;
    let picks: BTreeSet<String> = picks
        .iter()
        .filter_map(|picked| path_of(&document.root, picked))
        .collect();
    json!({
        "focus": path_of(&document.root, &focus),
        "picks": picks,
        "find": session.find_mode,
        "query": session.query,
        "doc": shape(&document.root),
        "map": shape(&session.document.root),
        "stack": session
            .document
            .cut
            .iter()
            .map(shape)
            .collect::<Vec<_>>(),
        "spacing": document_settings.spacing,
        "layout": layout_word(document_settings.layout),
        "colours": colours_word(document_settings.colours),
    })
}

/// The keys a script entry stands for: a named key or a chord is one press, and a word is typed one
/// character at a time, because that is what the golden recorded — a state after every key.
fn parts_of(key: &str) -> Vec<String> {
    const NAMED: &[&str] = &[
        "tab",
        "enter",
        "escape",
        "backspace",
        "delete",
        "insert",
        "space",
        "home",
        "end",
        "pageup",
        "pagedown",
        "left",
        "right",
        "up",
        "down",
        "minus",
        "plus",
        "f1",
        "f2",
        "f3",
        "f4",
        "f5",
        "f6",
        "f7",
        "f8",
        "f9",
        "f10",
        "f11",
        "f12",
    ];
    if key.chars().count() == 1 || key.contains('+') || NAMED.contains(&key) {
        return vec![key.to_owned()];
    }
    key.chars().map(String::from).collect()
}

/// A key, as the golden spells it: one of the terminal's named keys, or a character.
fn press(shell: &mut Shell, key: &str) {
    let named = match key {
        "minus" => Some(("-", Some('-'))),
        "space" => Some((" ", Some(' '))),
        _ => None,
    };
    let (chord, character) = match named {
        Some(pair) => pair,
        None => {
            let mut chars = key.chars();
            match (chars.next(), chars.next()) {
                (Some(ch), None) if !key.starts_with("ctrl+") => (key, Some(ch)),
                _ => (key, None),
            }
        }
    };
    shell.press(chord, character);
}

fn differences(wanted: &Value, found: &Value, at: &str, out: &mut Vec<String>) {
    match (wanted, found) {
        (Value::Object(wanted), Value::Object(found)) => {
            for (key, value) in wanted {
                match found.get(key) {
                    Some(other) => differences(value, other, &format!("{at}.{key}"), out),
                    None => out.push(format!("{at}.{key}: missing")),
                }
            }
            for key in found.keys() {
                if !wanted.contains_key(key) {
                    out.push(format!("{at}.{key}: unexpected"));
                }
            }
        }
        (Value::Array(wanted), Value::Array(found)) => {
            if wanted.len() != found.len() {
                out.push(format!(
                    "{at}: {} entries where the old program has {}",
                    found.len(),
                    wanted.len()
                ));
                return;
            }
            for (index, (value, other)) in wanted.iter().zip(found).enumerate() {
                differences(value, other, &format!("{at}[{index}]"), out);
            }
        }
        (wanted, found) if wanted != found => {
            out.push(format!("{at}: {found} where the old program has {wanted}"));
        }
        _ => {}
    }
}

#[test]
fn the_same_keys_reach_the_same_map() {
    let golden: Value = serde_json::from_str(
        &std::fs::read_to_string(corpus().join("golden/scenarios.json")).unwrap(),
    )
    .unwrap();
    let mut failures: Vec<String> = Vec::new();
    for (name, script) in golden.as_object().unwrap() {
        let fixture = script["fixture"].as_str().unwrap();
        let keys: Vec<&str> = script["keys"]
            .as_array()
            .unwrap()
            .iter()
            .map(|key| key.as_str().unwrap())
            .collect();
        let states = script["states"].as_array().unwrap();

        // every script runs on its own copy, because a script may save
        let work = std::env::temp_dir().join(format!(
            "spoider-scenario-{}.spoider",
            name.replace(' ', "-")
        ));
        std::fs::copy(corpus().join(format!("maps/{fixture}.spoider")), &work).unwrap();
        let document = Document::load(&work).unwrap();
        let mut shell = Shell::new(Session::new(document), work);

        let mut steps: Vec<String> = Vec::new();
        differences(
            &states[0],
            &state(&shell),
            &format!("{name}[0]"),
            &mut steps,
        );
        // the golden holds a state after every key, and a word is several keys: the same expansion
        // the generator makes, so an index into one is an index into the other
        let mut at = 1;
        for key in &keys {
            for part in parts_of(key) {
                press(&mut shell, &part);
                match states.get(at) {
                    Some(wanted) => differences(
                        wanted,
                        &state(&shell),
                        &format!("{name}[{at}: {part}]"),
                        &mut steps,
                    ),
                    None => steps.push(format!("{name}[{at}: {part}]: no such state")),
                }
                at += 1;
                if !steps.is_empty() {
                    break;
                }
            }
            if !steps.is_empty() {
                break;
            }
        }
        if steps.is_empty() && at != states.len() {
            steps.push(format!(
                "{name}: {} states in the golden, {at} keys replayed",
                states.len()
            ));
        }
        failures.extend(steps);
    }
    if !failures.is_empty() {
        let shown: Vec<String> = failures.iter().take(40).cloned().collect();
        panic!(
            "{} differences between the two programs:\n{}",
            failures.len(),
            shown.join("\n")
        );
    }
}
