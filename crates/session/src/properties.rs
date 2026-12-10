//! The properties overlay: the file on disk, and the state of this editing session.
//!
//! Read-only and cheap: it looks at the document, the path and a few session fields and turns them
//! into titled sections of `(label, value)` rows. Nothing here draws; the shell paints the box over
//! the map, which is the one place in the program where something floats, because a panel that
//! pushed the cells around would cost the space it exists to describe.
//!
//! The split is deliberate: **file state** is what a person opening the file would find, and
//! **editor state** is where this session is looking.

use std::path::Path;
use std::time::{SystemTime, UNIX_EPOCH};

use spoider_core::Node;

use crate::Session;

/// A titled group of `(label, value)` rows.
pub type Section = (String, Vec<(String, String)>);

pub const FILE_TITLE: &str = "file state";
pub const EDITOR_TITLE: &str = "editor state";

fn size(path: &Path) -> String {
    let Ok(meta) = path.metadata() else {
        return "-".to_owned();
    };
    let bytes = meta.len();
    let body = if bytes < 1024 {
        format!("{bytes} B")
    } else if bytes < 1024 * 1024 {
        format!("{:.1} KB", bytes as f64 / 1024.0)
    } else {
        format!("{:.1} MB", bytes as f64 / (1024.0 * 1024.0))
    };
    match meta.modified() {
        Ok(when) => {
            let seconds = when
                .duration_since(UNIX_EPOCH)
                .map_or(0, |since| since.as_secs());
            format!("{body}, written {}", stamp(seconds))
        }
        Err(_) => body,
    }
}

/// `2026-12-09 21:04`, in the reader's own time, without pulling in a date library for one line.
///
/// The epoch is counted from Greenwich, and a file written at ten in the evening should say ten,
/// not nine: the offset is what the machine's clock is set to, asked once and kept. `date` is on
/// every machine this runs on, and asking it is smaller than carrying a calendar with its own copy
/// of the time zone rules.
fn stamp(seconds: u64) -> String {
    let local = seconds as i64 + offset();
    let days = local.div_euclid(86_400);
    let rest = local.rem_euclid(86_400);
    let (hour, minute) = (rest / 3600, (rest % 3600) / 60);
    let (year, month, day) = civil(days);
    format!("{year:04}-{month:02}-{day:02} {hour:02}:{minute:02}")
}

/// Seconds this machine's clock is ahead of Greenwich, as `+0100` is 3600.
fn offset() -> i64 {
    static OFFSET: std::sync::OnceLock<i64> = std::sync::OnceLock::new();
    *OFFSET.get_or_init(|| {
        let Ok(done) = std::process::Command::new("date").arg("+%z").output() else {
            return 0;
        };
        let text = String::from_utf8_lossy(&done.stdout);
        let text = text.trim();
        let bytes = text.as_bytes();
        if bytes.len() != 5 || !(bytes[0] == b'+' || bytes[0] == b'-') {
            return 0;
        }
        let Ok(hours) = text[1..3].parse::<i64>() else {
            return 0;
        };
        let Ok(minutes) = text[3..5].parse::<i64>() else {
            return 0;
        };
        let sign = if bytes[0] == b'-' { -1 } else { 1 };
        sign * (hours * 3600 + minutes * 60)
    })
}

/// Days since the epoch to a calendar date, by the usual civil-from-days arithmetic.
fn civil(days: i64) -> (i64, i64, i64) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

/// How many levels the map has, counting the root as one.
fn tree_depth(node: &Node) -> usize {
    1 + node.children.iter().map(tree_depth).max().unwrap_or(0)
}

#[must_use]
pub fn shape_name(shape: spoider_core::Shape) -> &'static str {
    match shape {
        spoider_core::Shape::Spider => "spider",
        spoider_core::Shape::Branch => "branch right",
        spoider_core::Shape::BranchLeft => "branch left",
        spoider_core::Shape::Column => "column",
        spoider_core::Shape::Pyramid => "pyramid",
        spoider_core::Shape::Bush => "bush",
    }
}

fn state_text(path: &Path, dirty: bool) -> String {
    if !path.exists() {
        return "new unsaved".to_owned();
    }
    if dirty { "unsaved" } else { "saved" }.to_owned()
}

/// The two sections, in the order the box shows them.
#[must_use]
pub fn sections(session: &Session, path: &Path, autosave: bool, hot_reload: bool) -> Vec<Section> {
    let document = &session.document;
    let mut file = Vec::new();
    if path.as_os_str().is_empty() {
        file.push(("file".to_owned(), "not named yet".to_owned()));
    } else if path.exists() {
        file.push(("file".to_owned(), path.to_string_lossy().into_owned()));
        file.push(("size".to_owned(), size(path)));
    } else {
        file.push((
            "file".to_owned(),
            format!("{}  (not on disk)", path.to_string_lossy()),
        ));
    }
    file.push(("format".to_owned(), document.version.to_string()));
    file.push(("spacing".to_owned(), document.spacing.to_string()));
    file.push(("shape".to_owned(), shape_name(document.layout).to_owned()));
    file.push((
        "colours".to_owned(),
        match document.colours {
            spoider_core::Colours::Depth => "depth",
            spoider_core::Colours::Family => "family",
        }
        .to_owned(),
    ));
    // the deepest cell's distance from the root, not the number of levels: a map with one cell is
    // nought deep, and one with a child is one deep
    let deepest = tree_depth(&document.root).saturating_sub(1);
    file.push((
        "totals".to_owned(),
        format!(
            "{} cells, {deepest} deep, {} cuts",
            document.count(),
            document.cut.len()
        ),
    ));
    let marks = if document.marks.is_empty() {
        "-".to_owned()
    } else {
        document.marks.join(" ")
    };
    file.push(("marks".to_owned(), marks));
    file.push((
        "justify".to_owned(),
        document
            .justify
            .map_or_else(|| "-".to_owned(), |width| width.to_string()),
    ));
    file.push(("state".to_owned(), state_text(path, session.dirty)));

    let mut editor = Vec::new();
    let place = session.places.words(&session.selection);
    if !place.is_empty() {
        editor.push(("place".to_owned(), place));
    }
    let live = session
        .panel
        .as_ref()
        .map_or(&session.selection, |panel| &panel.selection);
    let mut cursor = format!(
        "{}  id {}",
        session.document.address_of(&live.selected),
        live.selected
    );
    if live.picks.len() + 1 > 1 {
        cursor.push_str(&format!("  run of {}", live.picks.len() + 1));
    }
    editor.push(("cursor".to_owned(), cursor));
    // the cell a change last happened in: its address, and as much of its words as fits
    let edited = session
        .last_edited
        .as_ref()
        .and_then(|id| session.document.find(id).map(|node| (id, node)))
        .map_or_else(
            || "-".to_owned(),
            |(id, node)| {
                let words: String = node.text.lines().next().unwrap_or_default().to_owned();
                let short: String = words.chars().take(22).collect();
                format!("{}  {short:?}", session.document.address_of(id))
            },
        );
    editor.push(("edited".to_owned(), edited));
    editor.push((
        "autosave".to_owned(),
        if autosave { "on" } else { "off" }.to_owned(),
    ));
    editor.push((
        "hot_reload".to_owned(),
        if hot_reload { "on" } else { "off" }.to_owned(),
    ));

    vec![
        (FILE_TITLE.to_owned(), file),
        (EDITOR_TITLE.to_owned(), editor),
    ]
}

/// The box's lines, ready to be framed: a title alone, its rows indented, sections parted by one
/// empty line.
#[must_use]
pub fn lines(sections: &[Section]) -> Vec<String> {
    let mut body: Vec<String> = Vec::new();
    for (index, (title, rows)) in sections.iter().enumerate() {
        if index > 0 {
            body.push(String::new());
        }
        body.push(title.to_owned());
        for (label, value) in rows {
            let clipped: String = value.chars().take(60).collect();
            body.push(format!("  {:<8} {clipped}", label));
        }
    }
    body
}

/// Seconds since the epoch, for a caller that wants the clock without a dependency.
#[must_use]
pub fn now_seconds() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |since| since.as_secs())
}
