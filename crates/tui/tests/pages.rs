//! The help page, compared with the page the old program draws.
//!
//! `tools/page_golden.py` writes `golden/pages.json`: the reference's page at nine widths, one entry
//! per width, each a list of lines with the right-hand spaces taken off. The page is decided by a
//! table and a layout rule, and neither shows in a golden of the whole screen, so the comparison is
//! of the page's own lines: a red test names the row that moved rather than the frame around it.

use std::collections::BTreeMap;

use spoider_tui::help;

/// One page as it is compared: plain lines, no styles.
fn plain(width: usize) -> Vec<String> {
    help::page(width, &[])
        .iter()
        .map(|line| {
            let text: String = line.iter().map(|(text, _)| text.as_str()).collect();
            // the panel keeps one column of air beside its words; the reference's page text has
            // none, so the column comes off before the two are compared
            text.strip_prefix(' ')
                .unwrap_or(&text)
                .trim_end()
                .to_owned()
        })
        .collect()
}

#[test]
fn every_width_is_the_page_the_old_program_draws() {
    let text = std::fs::read_to_string(concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../tests/corpus/golden/pages.json"
    ))
    .expect("the page golden");
    let pages: BTreeMap<String, Vec<String>> = serde_json::from_str(&text).expect("valid json");
    assert!(
        pages.len() >= 9,
        "the golden holds every width it was written at"
    );
    let mut compared = 0;
    for (width, wanted) in &pages {
        let width: usize = width.parse().expect("a width");
        let mine = plain(width);
        // the page ends with the air the panel keeps under it, which the reference's text does not
        // carry: a line past the end of the golden must be one of those
        for (at, line) in mine.iter().enumerate() {
            match wanted.get(at) {
                Some(theirs) => assert_eq!(
                    line,
                    theirs,
                    "width {width}, line {}: {:?} against {:?}",
                    at + 1,
                    line,
                    theirs
                ),
                None => assert!(
                    line.is_empty(),
                    "width {width}, line {}: {line:?} is past the end of the page",
                    at + 1
                ),
            }
        }
        assert!(
            mine.len() >= wanted.len(),
            "width {width}: the page stops at {} of {} lines",
            mine.len(),
            wanted.len()
        );
        compared += 1;
    }
    assert_eq!(compared, pages.len());
}
