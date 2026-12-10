//! A map this build saves is the file the old program saves.
//!
//! The reference writes `json.dumps(document, indent=2, ensure_ascii=False)` with its keys in a
//! fixed order: the settings, then `cursor`, then the tree, then the stack; a cell is its id, its
//! words, its fold, its mark (`null` when it wears none) and its children. A reader who saves a map
//! here and opens it there — or reads it with `git diff` — should see nothing move, so every corpus
//! map is written back and compared byte for byte against the golden the old program produced.

use std::path::{Path, PathBuf};

use spoider_core::Document;

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn every_corpus_map_writes_back_as_the_same_bytes() {
    let mut differences: Vec<String> = Vec::new();
    let mut maps: Vec<PathBuf> = std::fs::read_dir(corpus().join("tests/corpus/golden/saved"))
        .unwrap()
        .map(|entry| entry.unwrap().path())
        .filter(|path| path.extension().is_some_and(|ext| ext == "spoider"))
        .collect();
    maps.sort();
    for path in maps {
        let wanted = std::fs::read_to_string(&path).unwrap();
        let map = corpus()
            .join("tests/corpus/maps")
            .join(path.file_name().unwrap());
        let document = match Document::load(&map) {
            Ok(document) => document,
            Err(error) => {
                differences.push(format!("{}: {error}", path.display()));
                continue;
            }
        };
        let written = document.to_json();
        if written != wanted {
            differences.push(first_difference(&path, &wanted, &written));
        }
    }
    if !differences.is_empty() {
        panic!(
            "{} maps do not write back as they came:\n{}",
            differences.len(),
            differences.join("\n")
        );
    }
}

/// The first line that moved, with both versions, so a failure says what to look at.
fn first_difference(path: &Path, wanted: &str, found: &str) -> String {
    for (number, (a, b)) in wanted.lines().zip(found.lines()).enumerate() {
        if a != b {
            return format!(
                "{}: line {} of the golden is {a:?} and the write is {b:?}",
                path.display(),
                number + 1
            );
        }
    }
    format!(
        "{}: {} lines in the golden, {} written",
        path.display(),
        wanted.lines().count(),
        found.lines().count()
    )
}
