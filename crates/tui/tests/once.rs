//! The program, run as a program: a map goes in, a picture comes out.
//!
//! This is the only test that starts the binary, and it is here because everything below it is a
//! function — the picture, the grid, the camera, the styles — and none of them proves that the pieces
//! are wired to each other. `--once` draws the same screen the terminal would get and writes it to
//! standard output, which is what makes the wiring checkable without a terminal.

use std::path::Path;
use std::process::Command;

fn map(name: &str) -> String {
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/corpus/maps")
        .join(format!("{name}.spoider"));
    path.to_string_lossy().into_owned()
}

#[test]
fn a_map_drawn_once_comes_out_as_a_picture() {
    let output = Command::new(env!("CARGO_BIN_EXE_spoider"))
        .arg("--once")
        .arg(map("spacing-default"))
        .output()
        .expect("the binary runs");
    assert!(output.status.success(), "it exited {:?}", output.status);
    let screen = String::from_utf8_lossy(&output.stdout);
    let lines: Vec<&str> = screen.lines().collect();
    assert_eq!(lines.len(), 24, "a screen of twenty-four rows");
    for line in &lines {
        assert!(
            u32::try_from(line.chars().count()).unwrap_or(0) <= 80,
            "a row is no wider than the screen: {line:?}"
        );
    }
    let picture = lines.join("\n");
    assert!(picture.contains('╭'), "boxes are drawn");
    assert!(picture.contains('─'), "and their walls");
    assert!(
        picture.contains("spoider") || picture.contains("cell"),
        "and their words"
    );
}

#[test]
fn a_file_that_is_not_a_map_is_refused_with_a_reason() {
    let output = Command::new(env!("CARGO_BIN_EXE_spoider"))
        .arg("--once")
        .arg("/dev/null")
        .output()
        .expect("the binary runs");
    assert!(!output.status.success());
    let complaint = String::from_utf8_lossy(&output.stderr);
    assert!(
        complaint.starts_with("spoider:"),
        "the complaint names the program: {complaint:?}"
    );
}

#[test]
fn a_map_without_a_terminal_says_so() {
    // no file means a new buffer, which needs a screen: a pipe gets a sentence naming what does work
    let output = Command::new(env!("CARGO_BIN_EXE_spoider"))
        .output()
        .expect("the binary runs");
    assert!(
        !output.status.success(),
        "it cannot open a buffer in a pipe"
    );
    let said = String::from_utf8_lossy(&output.stderr);
    assert!(
        said.contains("terminal") && said.contains("--print"),
        "it says what is wrong and what to use: {said:?}"
    );
}
