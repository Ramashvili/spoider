//! A script of keystrokes edits a cell's text the way the old buffer edits it.
//!
//! Text, caret and selection after every step: that is the whole of the editing behaviour, and none
//! of it needs a screen. The scripts cover typing and its undo runs, word jumps and word deletes, a
//! caret that keeps its column down a short line, a selection that a move grows or drops, overwrite,
//! the cell's character limit, and a joined emoji.

use std::collections::HashMap;
use std::path::Path;

use serde::Deserialize;
use serde_json::Value;
use spoider_session::buffer::Buffer;

#[derive(Deserialize)]
struct Script {
    start: String,
    steps: Vec<Step>,
}

#[derive(Deserialize)]
struct Step {
    op: String,
    argument: Value,
    text: String,
    caret: usize,
    selection: Option<(usize, usize)>,
}

fn golden() -> HashMap<String, Script> {
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/corpus/golden/buffer.json");
    serde_json::from_str(&std::fs::read_to_string(&path).expect("the golden exists"))
        .expect("the golden parses")
}

fn flag(step: &Step) -> bool {
    step.argument.as_bool().unwrap_or(false)
}

fn number(step: &Step) -> usize {
    step.argument.as_u64().unwrap_or(0) as usize
}

#[test]
fn every_scripted_keystroke_lands_where_it_did() {
    let scripts = golden();
    let mut names: Vec<&String> = scripts.keys().collect();
    names.sort();
    assert!(!names.is_empty(), "the golden holds scripts");

    let mut checked = 0;
    for name in names {
        let script = &scripts[name];
        let mut buffer = Buffer::new(&script.start);
        for (index, step) in script.steps.iter().enumerate() {
            match step.op.as_str() {
                "insert" => buffer.insert(step.argument.as_str().unwrap_or_default()),
                "backspace" => buffer.backspace(),
                "delete" => buffer.delete(),
                "delete_word_before" => buffer.delete_word_before(),
                "delete_word_after" => buffer.delete_word_after(),
                "undo" => {
                    buffer.undo();
                }
                "redo" => {
                    buffer.redo();
                }
                "select_all" => buffer.select_all(),
                "drop_selection" => buffer.drop_selection(),
                "select_word" => buffer.select_word(number(step)),
                "set_caret" => buffer.set_caret(number(step)),
                "set_caret_from" => {
                    let pair = step.argument.as_array().cloned().unwrap_or_default();
                    let line = pair.first().and_then(Value::as_u64).unwrap_or(0) as usize;
                    let column = pair.get(1).and_then(Value::as_u64).unwrap_or(0) as usize;
                    buffer.set_caret_from(line, column);
                }
                "overwrite" => buffer.overwrite = flag(step),
                "limit" => buffer.limit = number(step),
                "left" => buffer.left(flag(step)),
                "right" => buffer.right(flag(step)),
                "up" => buffer.up(flag(step)),
                "down" => buffer.down(flag(step)),
                "home" => buffer.home(flag(step)),
                "end" => buffer.end(flag(step)),
                "page_up" => buffer.page_up(flag(step)),
                "page_down" => buffer.page_down(flag(step)),
                "word_left" => buffer.word_left(flag(step)),
                "word_right" => buffer.word_right(flag(step)),
                "document_home" => buffer.document_home(flag(step)),
                "document_end" => buffer.document_end(flag(step)),
                other => panic!("{name}: a step this test does not know: {other}"),
            }

            assert_eq!(
                buffer.text(),
                step.text,
                "{name}: step {} ({}) left different words",
                index + 1,
                step.op
            );
            assert_eq!(
                buffer.caret,
                step.caret,
                "{name}: step {} ({}) left the caret elsewhere",
                index + 1,
                step.op
            );
            assert_eq!(
                buffer.selection(),
                step.selection,
                "{name}: step {} ({}) selected differently",
                index + 1,
                step.op
            );
            checked += 1;
        }
    }
    assert!(checked >= 60, "the scripts ran: {checked} steps");
}
