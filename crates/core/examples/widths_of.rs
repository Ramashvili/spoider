//! Print the width of every string in a JSON array, one per line. Hand-run, for comparing this
//! crate's counting against the implementation it is replacing.

use spoider_core::text_width;

fn main() {
    let path = std::env::args().nth(1).expect("a JSON file of strings");
    let body = std::fs::read_to_string(path).expect("the file reads");
    let texts: Vec<String> = serde_json::from_str(&body).expect("an array of strings");
    for text in texts {
        println!("{}", text_width(&text));
    }
}
