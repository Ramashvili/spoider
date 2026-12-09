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

/// The way to a cell from the root, as the map numbers cells: `7.4.9`, and `s2.1` for a cell
/// waiting on the stack.
#[must_use]
pub fn address_of(session: &Session, wanted: &str) -> String {
    fn walk(node: &Node, wanted: &str, way: &mut Vec<usize>) -> Option<String> {
        if node.id == wanted {
            return Some(
                way.iter()
                    .map(usize::to_string)
                    .collect::<Vec<_>>()
                    .join("."),
            );
        }
        for (index, child) in node.children.iter().enumerate() {
            way.push(index);
            if let Some(found) = walk(child, wanted, way) {
                return Some(found);
            }
            way.pop();
        }
        None
    }
    let document = session
        .panel
        .as_ref()
        .map_or(&session.document, |panel| &panel.document);
    if let Some(path) = walk(&document.root, wanted, &mut Vec::new()) {
        return path;
    }
    for (index, entry) in session.document.cut.iter().enumerate() {
        if let Some(path) = walk(entry, wanted, &mut Vec::new()) {
            return format!("s{index}.{path}");
        }
    }
    "?".to_owned()
}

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

/// `2026-12-09 21:04`, without pulling in a date library for one line of a box.
fn stamp(seconds: u64) -> String {
    let (days, rest) = (seconds / 86_400, seconds % 86_400);
    let (hour, minute) = (rest / 3600, (rest % 3600) / 60);
    let (year, month, day) = civil(days as i64);
    format!("{year:04}-{month:02}-{day:02} {hour:02}:{minute:02}")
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

fn shape_name(shape: spoider_core::Shape) -> &'static str {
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
pub fn sections(session: &Session, path: &Path, autosave: bool) -> Vec<Section> {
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
    let deepest = tree_depth(&document.root).max(1);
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
        address_of(session, &live.selected),
        live.selected
    );
    if live.picks.len() + 1 > 1 {
        cursor.push_str(&format!("  run of {}", live.picks.len() + 1));
    }
    editor.push(("cursor".to_owned(), cursor));
    editor.push((
        "autosave".to_owned(),
        if autosave { "on" } else { "off" }.to_owned(),
    ));
    editor.push(("hot_reload".to_owned(), "off".to_owned()));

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
        body.push(format!(" {title}"));
        for (label, value) in rows {
            let clipped: String = value.chars().take(60).collect();
            body.push(format!("   {:<8} {clipped}", label));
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
