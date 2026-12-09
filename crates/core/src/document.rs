//! The document: a tree of cells, the settings a map carries, and the file it lives in.
//!
//! The loader repairs rather than refuses, because a `.spoider` file is somebody's work and a
//! hand edit should not cost them the map: a missing or duplicated id gets a fresh one, an unknown
//! field is ignored, a mark that is not a string is dropped, and text is cleaned of the control
//! characters a terminal would act on. It refuses only a file that is not a map at all, or one
//! nested deeper than [`MAX_DEPTH`].

use std::collections::HashSet;
use std::fmt;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

/// The deepest nesting the loader accepts. A tree this deep is a file trying to break the loader
/// rather than a map somebody drew.
pub const MAX_DEPTH: usize = 400;

/// What a map file may say, and nothing more, so a field added by a newer build is ignored rather
/// than refused.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Node {
    pub id: String,
    #[serde(default, deserialize_with = "text_or_empty")]
    pub text: String,
    // a shipped manual written years ago carries `"mark": null`, so a missing or null mark is a
    // cell with no mark rather than a file that cannot be opened
    #[serde(default, deserialize_with = "text_or_empty")]
    pub mark: String,
    #[serde(default)]
    pub collapsed: bool,
    #[serde(default)]
    pub children: Vec<Node>,
}

/// The shapes a map can be drawn in, in the order `^L` cycles them.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "lowercase")]
pub enum Shape {
    #[default]
    Spider,
    Branch,
    #[serde(rename = "branch-left")]
    BranchLeft,
    Column,
    Pyramid,
    Bush,
}

impl Shape {
    /// The shape a word names, or the default for a word this build does not know.
    ///
    /// A typo in a hand-edited file is drawn as a spider rather than refused, which is what the
    /// Python loader has always done, and the word is written back as it was read until the file is
    /// saved again.
    #[must_use]
    pub fn named(word: &str) -> Self {
        match word {
            "branch" => Self::Branch,
            "branch-left" => Self::BranchLeft,
            "column" => Self::Column,
            "pyramid" => Self::Pyramid,
            "bush" => Self::Bush,
            _ => Self::Spider,
        }
    }

    /// The next shape in the cycle, which is what `^L` asks for.
    #[must_use]
    pub const fn next(self) -> Self {
        match self {
            Self::Spider => Self::Branch,
            Self::Branch => Self::BranchLeft,
            Self::BranchLeft => Self::Column,
            Self::Column => Self::Pyramid,
            Self::Pyramid => Self::Bush,
            Self::Bush => Self::Spider,
        }
    }
}

/// What the colours mean: one per branch, or one per level.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "lowercase")]
pub enum Colours {
    #[default]
    Family,
    Depth,
}

impl Colours {
    /// What a word means, with the default standing in for a word this build does not know.
    #[must_use]
    pub fn named(word: &str) -> Self {
        if word == "depth" {
            Self::Depth
        } else {
            Self::Family
        }
    }
}

/// The eight marks a map starts with, which is what a file that records none of its own gets.
#[must_use]
pub fn default_marks() -> Vec<String> {
    ["⭐", "💡", "❓", "⚠️", "✅", "📌", "⌛", "🤡"]
        .iter()
        .map(|mark| (*mark).to_owned())
        .collect()
}

/// A string that may be absent or null, which is a string in this format's oldest files.
fn text_or_empty<'de, D: serde::Deserializer<'de>>(input: D) -> Result<String, D::Error> {
    Ok(Option::<String>::deserialize(input)?.unwrap_or_default())
}

fn layout_of<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Shape, D::Error> {
    let word = String::deserialize(input)?;
    Ok(Shape::named(&word))
}

fn colours_of<'de, D: serde::Deserializer<'de>>(input: D) -> Result<Colours, D::Error> {
    let word = String::deserialize(input)?;
    Ok(Colours::named(&word))
}

/// Why a file could not be read as a map.
#[derive(Debug)]
pub enum MapError {
    /// The file could not be read at all.
    Read { path: PathBuf, reason: String },
    /// The file is not JSON.
    NotJson { path: PathBuf, reason: String },
    /// The JSON is not a map.
    NotAMap { path: PathBuf, reason: String },
    /// The tree nests deeper than [`MAX_DEPTH`].
    TooDeep { path: PathBuf },
}

impl fmt::Display for MapError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read { path, reason } => {
                write!(f, "cannot read the map; {}: {reason}", name_of(path))
            }
            Self::NotJson { path, reason } => {
                write!(f, "not a map; {}: {reason}", name_of(path))
            }
            Self::NotAMap { path, reason } => {
                write!(f, "not a map; {}: {reason}", name_of(path))
            }
            Self::TooDeep { path } => {
                write!(
                    f,
                    "not a map; {}: nested deeper than {MAX_DEPTH}",
                    name_of(path)
                )
            }
        }
    }
}

impl std::error::Error for MapError {}

fn name_of(path: &Path) -> String {
    path.file_name().map_or_else(
        || path.display().to_string(),
        |name| name.to_string_lossy().into_owned(),
    )
}

/// The whole document: one tree, the cut stack, and the settings that travel with the file.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Document {
    #[serde(default = "one")]
    pub version: u32,
    #[serde(default)]
    pub spacing: i32,
    #[serde(default, deserialize_with = "layout_of")]
    pub layout: Shape,
    #[serde(default, deserialize_with = "colours_of")]
    pub colours: Colours,
    #[serde(default = "default_marks")]
    pub marks: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub justify: Option<u32>,
    #[serde(default, deserialize_with = "text_or_empty")]
    pub cursor: String,
    pub root: Node,
    #[serde(default)]
    pub cut: Vec<Node>,
}

const fn one() -> u32 {
    1
}

impl Document {
    /// Read a map from a file.
    pub fn load(path: impl AsRef<Path>) -> Result<Self, MapError> {
        let path = path.as_ref();
        let text = std::fs::read_to_string(path).map_err(|error| MapError::Read {
            path: path.to_path_buf(),
            reason: error.to_string(),
        })?;
        Self::parse(&text).map_err(|error| match error {
            ParseError::NotJson(reason) => MapError::NotJson {
                path: path.to_path_buf(),
                reason,
            },
            ParseError::NotAMap(reason) => MapError::NotAMap {
                path: path.to_path_buf(),
                reason,
            },
            ParseError::TooDeep => MapError::TooDeep {
                path: path.to_path_buf(),
            },
        })
    }

    /// Read a map from text, with the repairs the loader makes.
    pub fn parse(text: &str) -> Result<Self, ParseError> {
        let value = parse_value(text)?;
        if !value.is_object() {
            return Err(ParseError::NotAMap("no root cell".to_owned()));
        }
        let mut seen = HashSet::new();
        let mut document: Self = serde_json::from_value(value)
            .map_err(|error| ParseError::NotAMap(error.to_string()))?;
        document.root.repair(&mut seen, 0)?;
        for entry in &mut document.cut {
            entry.repair(&mut seen, 0)?;
        }
        document.marks.retain(|mark| !mark.is_empty());
        Ok(document)
    }

    /// The document as the file it is written to: two-space indent, one trailing newline.
    #[must_use]
    pub fn to_json(&self) -> String {
        let mut body = serde_json::to_string_pretty(self).expect("a document always serialises");
        body.push('\n');
        body
    }

    /// Write the document, atomically, so an interrupted save leaves the old file whole.
    pub fn save(&self, path: impl AsRef<Path>) -> std::io::Result<()> {
        let path = path.as_ref();
        let temporary = path.with_extension("spoider.tmp");
        std::fs::write(&temporary, self.to_json())?;
        std::fs::rename(&temporary, path)
    }

    /// Every cell in document order: the root, then each branch's cells, depth first.
    pub fn walk(&self) -> Vec<&Node> {
        let mut out = Vec::new();
        self.root.collect(&mut out);
        out
    }

    /// How many cells the map holds, the root included.
    #[must_use]
    pub fn count(&self) -> usize {
        self.walk().len()
    }
}

impl Node {
    fn repair(&mut self, seen: &mut HashSet<String>, depth: usize) -> Result<(), ParseError> {
        if depth >= MAX_DEPTH {
            return Err(ParseError::TooDeep);
        }
        if self.id.is_empty() || !seen.insert(self.id.clone()) {
            self.id = fresh_id(seen);
            seen.insert(self.id.clone());
        }
        self.text = clean_text(&self.text);
        for child in &mut self.children {
            child.repair(seen, depth + 1)?;
        }
        Ok(())
    }

    /// Every node of this subtree, this one first, depth first.
    #[must_use]
    pub fn walk(&self) -> Vec<&Node> {
        let mut out = Vec::new();
        self.collect(&mut out);
        out
    }

    fn collect<'a>(&'a self, out: &mut Vec<&'a Node>) {
        out.push(self);
        for child in &self.children {
            child.collect(out);
        }
    }
}

/// Why a map could not be parsed, separated from the file the caller named.
#[derive(Debug, PartialEq, Eq)]
pub enum ParseError {
    NotJson(String),
    NotAMap(String),
    TooDeep,
}

/// A cell's text with the control characters a terminal would act on removed.
///
/// A cell holds more than one line and may hold a tab, so both survive; carriage returns become
/// line breaks. Format characters are kept, because the zero-width joiner and the variation
/// selector are how an emoji is spelled.
/// Parse JSON without the parser's own depth limit, on a stack that grows as it goes.
///
/// A map may nest four hundred deep and `serde_json` refuses past a hundred and twenty eight; the
/// limit is lifted and `serde_stacker` moves the frames to the heap, so a deep file is read rather
/// than refused for the wrong reason.
pub(crate) fn parse_value(text: &str) -> Result<serde_json::Value, ParseError> {
    use serde::Deserialize as _;

    let mut deserializer = serde_json::Deserializer::from_str(text);
    deserializer.disable_recursion_limit();
    let deserializer = serde_stacker::Deserializer::new(&mut deserializer);
    serde_json::Value::deserialize(deserializer)
        .map_err(|error| ParseError::NotJson(error.to_string()))
}

#[must_use]
pub fn clean_text(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut chars = text.chars().peekable();
    while let Some(ch) = chars.next() {
        match ch {
            '\r' => {
                if chars.peek() == Some(&'\n') {
                    chars.next();
                }
                out.push('\n');
            }
            '\n' | '\t' => out.push(ch),
            control if control.is_control() => {}
            other => out.push(other),
        }
    }
    out
}

fn fresh_id(seen: &HashSet<String>) -> String {
    use std::time::{SystemTime, UNIX_EPOCH};
    let mut state = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .ok()
        .and_then(|span| u64::try_from(span.as_nanos()).ok())
        .unwrap_or(0x9e37_79b9_7f4a_7c15);
    loop {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        let candidate = format!("{:012x}", state & 0xffff_ffff_ffff);
        if !seen.contains(&candidate) {
            return candidate;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SMALL: &str = r#"{
      "version": 1, "spacing": 0, "layout": "branch", "colours": "family",
      "marks": ["⭐"], "cursor": "", "cut": [],
      "root": {"id": "000000000001", "text": "root", "mark": "", "collapsed": false, "children": []}
    }"#;

    #[test]
    fn a_null_mark_is_a_cell_with_no_mark() {
        let text = SMALL.replace(r#""mark": """#, r#""mark": null"#);
        let document = Document::parse(&text).expect("a null mark is repaired, not refused");
        assert_eq!(document.root.mark, "");
    }

    #[test]
    fn a_duplicated_id_gets_a_fresh_one() {
        let text = SMALL.replace(
            r#""children": []"#,
            r#""children": [{"id": "000000000001", "text": "child", "mark": "", "collapsed": false, "children": []}]"#,
        );
        let document = Document::parse(&text).expect("it parses");
        assert_ne!(document.root.id, document.root.children[0].id);
        assert_eq!(document.root.children[0].text, "child");
    }

    #[test]
    fn an_unknown_layout_is_drawn_as_a_spider() {
        let text = SMALL.replace(r#""layout": "branch""#, r#""layout": "hexagon""#);
        let document = Document::parse(&text).expect("it parses");
        assert_eq!(document.layout, Shape::Spider);
    }

    #[test]
    fn a_tree_past_the_depth_guard_is_refused() {
        let mut deep = Node {
            id: "000000000001".to_owned(),
            text: "root".to_owned(),
            mark: String::new(),
            collapsed: false,
            children: Vec::new(),
        };
        let mut walking = &mut deep;
        for level in 0..MAX_DEPTH {
            walking.children.push(Node {
                id: format!("{level:012x}"),
                text: format!("level {level}"),
                mark: String::new(),
                collapsed: false,
                children: Vec::new(),
            });
            walking = walking.children.last_mut().expect("just pushed");
        }
        let mut seen = HashSet::new();
        assert_eq!(deep.repair(&mut seen, 0), Err(ParseError::TooDeep));
    }

    #[test]
    fn control_characters_go_and_line_breaks_stay() {
        assert_eq!(clean_text("a\rb\n\tc"), "a\nb\n\tc");
        assert_eq!(clean_text("bell\u{7} here"), "bell here");
        assert_eq!(clean_text("joined\u{200d}emoji"), "joined\u{200d}emoji");
    }
}
