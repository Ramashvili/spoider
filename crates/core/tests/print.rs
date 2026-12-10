//! `--print` is what a script reads, so it is compared against the old program's own answer for
//! every corpus map and for a few cells named by address.

use std::path::{Path, PathBuf};

use serde::Deserialize;
use serde_json::Value;
use spoider_core::Document;

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .join("tests/corpus")
}

#[test]
fn every_map_prints_the_document_the_old_program_prints() {
    // one fixture is four hundred levels deep, and a parsed JSON value of that depth needs more
    // stack than a test thread is given by default to compare and drop
    std::thread::Builder::new()
        .stack_size(32 * 1024 * 1024)
        .spawn(compare_every_map)
        .expect("a thread")
        .join()
        .expect("the comparison ran");
}

fn compare_every_map() {
    // the golden holds a map four hundred levels deep, and the default depth guard stops at 128
    let text = std::fs::read_to_string(corpus().join("golden/print.json")).unwrap();
    let mut reading = serde_json::Deserializer::from_str(&text);
    reading.disable_recursion_limit();
    let golden = Value::deserialize(&mut reading).unwrap();
    let mut failures: Vec<String> = Vec::new();
    for (name, entry) in golden.as_object().unwrap() {
        let document = Document::load(corpus().join(format!("maps/{name}.spoider"))).unwrap();

        match document.print_view(None) {
            Some(found) if found == entry["whole"] => {}
            Some(found) => failures.push(format!(
                "{name}: the whole map differs\n  old: {}\n  new: {}",
                entry["whole"], found
            )),
            None => failures.push(format!("{name}: printing the whole map answered nothing")),
        }

        for (address, wanted) in entry["cells"].as_object().unwrap() {
            let found = document.print_view(Some(address));
            match (wanted.is_null(), found) {
                (true, None) => {}
                (false, Some(found)) if found == *wanted => {}
                (false, Some(found)) => failures.push(format!(
                    "{name} at {address}: differs\n  old: {wanted}\n  new: {found}"
                )),
                (false, None) => {
                    failures.push(format!("{name} at {address}: printed nothing"));
                }
                (true, Some(found)) => {
                    failures.push(format!("{name} at {address}: named a cell\n  {found}"));
                }
            }
        }
    }
    if !failures.is_empty() {
        panic!(
            "{} differences in what --print says:\n{}",
            failures.len(),
            failures.join("\n")
        );
    }
}
