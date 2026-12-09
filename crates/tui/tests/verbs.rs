//! The three scripting edits, run through the real binary and compared with the old program's
//! answers: what it prints, what it exits with, and the file it leaves behind.

use std::path::{Path, PathBuf};
use std::process::Command;

use serde::Deserialize;
use serde_json::Value;

fn corpus() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn every_scripting_edit_answers_as_the_old_program_does() {
    let text = std::fs::read_to_string(corpus().join("tests/corpus/golden/verbs.json")).unwrap();
    let mut reading = serde_json::Deserializer::from_str(&text);
    reading.disable_recursion_limit();
    let golden = Value::deserialize(&mut reading).unwrap();

    let binary: &str = env!("CARGO_BIN_EXE_spoider");
    let mut failures: Vec<String> = Vec::new();
    for (name, cases) in golden.as_object().unwrap() {
        for case in cases.as_array().unwrap() {
            let argv: Vec<&str> = case["argv"]
                .as_array()
                .unwrap()
                .iter()
                .map(|word| word.as_str().unwrap())
                .collect();
            let work = std::env::temp_dir().join(format!(
                "spoider-verbs-{}-{}.spoider",
                name,
                argv.join("_").replace(['/', ' '], "")
            ));
            std::fs::copy(
                corpus().join(format!("tests/corpus/maps/{name}.spoider")),
                &work,
            )
            .unwrap();

            let run = Command::new(binary)
                .arg(&work)
                .args(&argv)
                .output()
                .unwrap();
            let out = String::from_utf8_lossy(&run.stdout).into_owned();
            let code = run.status.code().unwrap_or(-1);
            let file = std::fs::read_to_string(&work).unwrap();

            if out != case["out"].as_str().unwrap() {
                failures.push(format!(
                    "{name} {argv:?}: printed {out:?}, the old program printed {:?}",
                    case["out"]
                ));
            }
            if code != case["code"].as_i64().unwrap() as i32 {
                failures.push(format!(
                    "{name} {argv:?}: exited {code}, the old program exited {}",
                    case["code"]
                ));
            }
            if file != case["file"].as_str().unwrap() {
                failures.push(format!("{name} {argv:?}: the file left behind differs"));
            }
        }
    }
    if !failures.is_empty() {
        panic!(
            "{} differences in the scripting edits:\n{}",
            failures.len(),
            failures.join("\n")
        );
    }
}
