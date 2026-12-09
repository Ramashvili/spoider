//! Every corpus map survives a round trip through this crate unchanged.
//!
//! The comparison is on canonical JSON (sorted keys, no whitespace), so the test says what it
//! means: the document that came out is the document that went in, field for field, and nothing
//! was dropped or repaired on the way.

use std::path::{Path, PathBuf};

use spoider_core::{Document, canonical};

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/corpus/maps")
        .canonicalize()
        .expect("the corpus is part of the repository")
}

fn maps() -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = std::fs::read_dir(corpus())
        .expect("the corpus directory exists")
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .filter(|path| path.extension().is_some_and(|ext| ext == "spoider"))
        .collect();
    found.sort();
    assert!(found.len() >= 19, "the corpus has {} maps", found.len());
    found
}

#[test]
fn every_corpus_map_round_trips_unchanged() {
    for path in maps() {
        let original = std::fs::read_to_string(&path).expect("a fixture is readable");
        let document = Document::parse(&original)
            .unwrap_or_else(|error| panic!("{} did not parse: {error:?}", path.display()));
        assert_eq!(
            canonical::of_text(&original).expect("the fixture reads"),
            canonical::of_document(&document),
            "{} changed in the round trip",
            path.display()
        );
    }
}

#[test]
fn a_map_survives_a_trip_through_disk() {
    let path = maps().into_iter().next().expect("at least one map");
    let document = Document::load(&path).expect("it loads");
    let copy = std::env::temp_dir().join("spoider-round-trip.spoider");
    document.save(&copy).expect("it saves");
    let again = Document::load(&copy).expect("it loads again");
    assert_eq!(document, again);
    std::fs::remove_file(&copy).ok();
}

#[test]
fn the_root_cell_is_the_first_one_walked() {
    let document = Document::load(maps().into_iter().next().expect("a map")).expect("it loads");
    let walked = document.walk();
    assert_eq!(walked.len(), document.count());
    assert_eq!(walked[0].id, document.root.id);
}
