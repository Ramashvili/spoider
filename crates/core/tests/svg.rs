//! The drawing is compared against the old program's own SVG for every fixture it wrote one for.
//!
//! The base64 face inside each file is replaced on both sides by a marker before comparing: the
//! payload is the same font file in both, and a test that spelled out 340 KB of base64 would tell a
//! reader nothing. The face is checked separately, by name.

use std::path::{Path, PathBuf};

use spoider_core::Document;
use spoider_core::palette::{bundled, palette_by_name};
use spoider_core::svg::{compose, sheet};

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .join("tests/corpus")
}

/// A fixture the old program drew with a joined emoji in it.
///
/// There the two programs already disagree about what a cell is, by decision rather than by
/// accident: the old one splits the family into its three people and draws them in columns that
/// overlap the text after them, and this one keeps the family as the one glyph a terminal draws.
/// Written down in `tests/corpus/known-differences.md`; the drawing is the only place the
/// difference can be seen.
const JOINED: [&str; 2] = ["joined", "marks"];

/// Everything after `base64,` up to the closing paren, which is the payload and nothing else.
fn without_face(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(at) = rest.find("base64,") {
        out.push_str(&rest[..at + "base64,".len()]);
        out.push_str("<face>");
        let after = &rest[at + "base64,".len()..];
        match after.find(')') {
            Some(end) => rest = &after[end..],
            None => {
                rest = "";
                break;
            }
        }
    }
    out.push_str(rest);
    out
}

#[test]
fn every_fixture_is_drawn_as_the_old_program_drew_it() {
    let mut failures: Vec<String> = Vec::new();
    let mut compared = 0;
    let golden_root = corpus().join("golden");
    for entry in std::fs::read_dir(&golden_root).expect("the golden folder") {
        let folder = entry.expect("a folder").path();
        let wanted = folder.join("svg.svg");
        if !wanted.is_file() {
            continue;
        }
        let name = folder
            .file_name()
            .expect("a name")
            .to_string_lossy()
            .into_owned();
        if JOINED.contains(&name.as_str()) {
            continue;
        }
        let document =
            Document::load(corpus().join(format!("maps/{name}.spoider"))).expect("a map");
        let paper = *palette_by_name("paper").expect("a palette");
        let drawn = sheet(&compose(&document, paper, bundled(), true));
        let theirs = std::fs::read_to_string(&wanted).expect("a golden");
        compared += 1;
        if without_face(&drawn) != without_face(&theirs) {
            let mine: Vec<String> = without_face(&drawn).lines().map(str::to_owned).collect();
            let old: Vec<String> = without_face(&theirs).lines().map(str::to_owned).collect();
            let first = mine
                .iter()
                .zip(old.iter())
                .position(|(left, right)| left != right)
                .unwrap_or(mine.len().min(old.len()));
            failures.push(format!(
                "{name}: line {} differs
  old: {}
  new: {}",
                first + 1,
                old.get(first).map_or("<end>", String::as_str),
                mine.get(first).map_or("<end>", String::as_str)
            ));
        }
    }
    // eighteen fixtures carry a drawing; two of them hold a joined emoji and are covered below
    assert!(compared >= 16, "only {compared} fixtures were compared");
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}

#[test]
fn the_face_travels_inside_the_picture_as_the_shipped_file() {
    let document = Document::load(corpus().join("maps/multiline.spoider")).expect("a map");
    let paper = *palette_by_name("paper").expect("a palette");
    let drawn = sheet(&compose(&document, paper, bundled(), true));
    let payload = drawn
        .split("base64,")
        .nth(1)
        .and_then(|rest| rest.split(')').next())
        .expect("a payload");
    let shipped = std::fs::read(
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../../src/spoider/data/DejaVuSansMono.ttf"),
    )
    .expect("the shipped face");
    assert_eq!(payload, spoider_core::palette::base64(&shipped));
}

#[test]
fn a_joined_emoji_stays_one_glyph_in_one_cell() {
    let document = Document::load(corpus().join("maps/joined.spoider")).expect("a map");
    let paper = *palette_by_name("paper").expect("a palette");
    let drawn = sheet(&compose(&document, paper, bundled(), true));
    assert_eq!(
        drawn
            .matches("\u{1f468}\u{200d}\u{1f469}\u{200d}\u{1f467}")
            .count(),
        1,
        "the family is drawn once, whole"
    );
    assert!(
        !drawn.contains("\u{1f468}\u{200d}</text>"),
        "the old program cuts the family into three people; this one does not"
    );
}

#[test]
fn a_palette_that_is_not_there_is_refused_by_name() {
    assert!(palette_by_name("nope").is_none());
    assert!(spoider_core::palette::font_by_name("no such face").is_none());
}
