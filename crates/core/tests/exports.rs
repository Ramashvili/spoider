//! Every corpus map exports to the same bytes the implementation being replaced writes.
//!
//! The goldens were produced by the old command line, so this compares documents rather than
//! intentions: a heading that drifts a column, a blank line that appears or goes, a label whose
//! mark moved, all of it shows up as bytes.

use std::path::{Path, PathBuf};

use spoider_core::{Document, export};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn maps() -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(root().join("tests/corpus/maps"))
        .expect("the corpus exists")
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .filter(|path| path.extension().is_some_and(|ext| ext == "spoider"))
        .collect();
    found.sort();
    found
}

#[test]
fn every_corpus_map_exports_as_it_did() {
    let mut failures = Vec::new();
    for path in maps() {
        let name = path
            .file_stem()
            .expect("a name")
            .to_string_lossy()
            .into_owned();
        let document = Document::load(&path).expect("the fixture loads");
        let golden = root().join("tests/corpus/golden").join(&name);
        let forms: [(&str, String, &str); 3] = [
            ("markdown", export::markdown(&document, true), "markdown.md"),
            ("plain", export::plain(&document, true), "text.txt"),
            ("mermaid", export::mermaid(&document), "mermaid.mmd"),
        ];
        for (form, ours, file) in forms {
            let want = std::fs::read_to_string(golden.join(file))
                .unwrap_or_else(|error| panic!("{name}/{file}: {error}"));
            if want != ours {
                let at = want
                    .lines()
                    .zip(ours.lines())
                    .position(|(a, b)| a != b)
                    .unwrap_or(0);
                let theirs = want.lines().nth(at).unwrap_or("<past the end>");
                let mine = ours.lines().nth(at).unwrap_or("<past the end>");
                failures.push(format!(
                    "{name} {form}: line {}\n  golden {theirs:?}\n  ours   {mine:?}",
                    at + 1
                ));
            }
        }
    }
    assert!(
        failures.is_empty(),
        "exports differ from the goldens:\n\n{}",
        failures.join("\n")
    );
}
