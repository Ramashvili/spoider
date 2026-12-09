//! One document, one spelling.
//!
//! Two maps that say the same thing can be written with their keys in a different order and their
//! whitespace in a different shape. Canonical JSON is the spelling that has neither: keys sorted,
//! no whitespace, numbers as written. It is what a comparison between two implementations should
//! be made on, because it compares the document and not the typography.

use serde_json::Value;

use crate::document::{Document, ParseError, parse_value};

/// The canonical spelling of a document that is already parsed.
#[must_use]
pub fn of_document(document: &Document) -> String {
    let value = serde_json::to_value(document).expect("a document always serialises");
    write(&value)
}

/// The canonical spelling of the text of a map file, read the way the loader reads it.
///
/// Reading through the same parser means a file four hundred levels deep is compared rather than
/// refused for being deeper than the JSON library's own patience.
pub fn of_text(text: &str) -> Result<String, ParseError> {
    Ok(write(&parse_value(text)?))
}

fn write(value: &Value) -> String {
    let mut out = String::new();
    push(&mut out, value);
    out
}

fn push(out: &mut String, value: &Value) {
    match value {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            out.push('{');
            for (index, key) in keys.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                out.push_str(&Value::String((*key).clone()).to_string());
                out.push(':');
                if key.as_str() == "mark" && map[*key].is_null() {
                    // a cell with no mark is written `null` by the current writer and `""` by an
                    // older one: both mean the same cell, so the comparison says so
                    out.push_str("\"\"");
                } else {
                    push(out, &map[*key]);
                }
            }
            out.push('}');
        }
        Value::Array(items) => {
            out.push('[');
            for (index, item) in items.iter().enumerate() {
                if index > 0 {
                    out.push(',');
                }
                push(out, item);
            }
            out.push(']');
        }
        other => out.push_str(&other.to_string()),
    }
}
