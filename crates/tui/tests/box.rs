//! The properties box, compared with the one the old program draws.
//!
//! `tools/box_golden.py` writes `golden/box.json`: the sections the reference fills in for a fixture
//! map — titles and (label, value) rows. The box floats over the map and is closed by the key that
//! opened it, so no screen sweep can hold it; this compares the rows themselves, and the two values
//! that change under a reader's feet (where the file is, and when it was written) are normalised on
//! both sides.

use std::path::{Path, PathBuf};

use spoider_core::document::Document;
use spoider_session::Session;

/// The value of a row with the path or the clock taken out of it.
fn normalised(value: &str, path: &Path) -> String {
    let value = value.replace(&path.to_string_lossy().into_owned(), "<fixture>");
    let mut out = String::new();
    let mut rest = value.as_str();
    // `written 2026-12-10 09:34` is the one field that moves without anybody touching the map
    while let Some(at) = rest.find("written ") {
        let after = &rest[at + "written ".len()..];
        let mut chars = after.char_indices();
        let digits = chars
            .by_ref()
            .take_while(|(_, ch)| ch.is_ascii_digit() || *ch == '-' || *ch == ':' || *ch == ' ')
            .map(|(index, _)| index)
            .last();
        match digits {
            Some(last) if after[..=last].trim().len() >= 16 => {
                out.push_str(&rest[..at]);
                out.push_str("written <when>");
                rest = &after[last + 1..];
            }
            _ => {
                out.push_str(&rest[..at + "written ".len()]);
                rest = after;
            }
        }
    }
    out.push_str(rest);
    out
}

fn fixture() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/corpus/maps/notes.spoider")
}

#[test]
fn the_box_says_what_the_old_box_says() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../tests/corpus/golden/box.json"
    ))
    .expect("the box golden");
    let golden: Vec<(String, Vec<(String, String)>)> = serde_json::from_str(&text).expect("json");

    let path = fixture();
    let document = Document::load(&path).expect("the fixture loads");
    let session = Session::new(document);
    let mine = spoider_session::properties::sections(&session, &path, false, false);

    assert_eq!(
        mine.len(),
        golden.len(),
        "two sections: the file and the session"
    );
    for ((title, rows), (wanted_title, wanted)) in mine.iter().zip(golden.iter()) {
        assert_eq!(title, wanted_title, "section title");
        assert_eq!(
            rows.len(),
            wanted.len(),
            "{title}: {} rows against {}",
            rows.len(),
            wanted.len()
        );
        for ((label, value), (wanted_label, wanted_value)) in rows.iter().zip(wanted.iter()) {
            assert_eq!(label, wanted_label, "{title}: label");
            assert_eq!(&normalised(value, &path), wanted_value, "{title}: {label}");
        }
    }
}
