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
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq, Eq)]
pub struct Node {
    pub id: String,
    #[serde(default, deserialize_with = "text_or_empty")]
    pub text: String,
    #[serde(default)]
    pub collapsed: bool,
    // a cell with no mark writes `null`, which is what the first build wrote and what a file in
    // somebody's folder still says; a shipped manual carries a `null` mark for the same reason
    #[serde(
        default,
        deserialize_with = "text_or_empty",
        serialize_with = "null_mark"
    )]
    pub mark: String,
    #[serde(default)]
    pub children: Vec<Node>,
    /// What a cell is being typed as, while it is open. Not part of the file: a map says what its
    /// cells hold, not what somebody is in the middle of typing.
    #[serde(skip)]
    pub preview: Option<String>,
}

/// A mark that is no mark is written as `null`, which is how the file has always said it.
#[allow(clippy::ptr_arg)] // serde hands over exactly what the field is, and the field is a String
fn null_mark<S: serde::Serializer>(mark: &String, ser: S) -> Result<S::Ok, S::Error> {
    if mark.is_empty() {
        ser.serialize_none()
    } else {
        ser.serialize_str(mark)
    }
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

/// One cell and everything under it, in the shape a script reads: its id, its words with the wraps
/// joined, its mark when it wears one, and its children, always.
fn printed(node: &Node) -> serde_json::Value {
    let mut out = serde_json::Map::new();
    out.insert("id".to_owned(), node.id.clone().into());
    out.insert("text".to_owned(), crate::text::unwrapped(&node.text).into());
    if !node.mark.is_empty() {
        out.insert("mark".to_owned(), node.mark.clone().into());
    }
    out.insert(
        "children".to_owned(),
        serde_json::Value::Array(node.children.iter().map(printed).collect()),
    );
    serde_json::Value::Object(out)
}

fn name_of(path: &Path) -> String {
    path.file_name().map_or_else(
        || path.display().to_string(),
        |name| name.to_string_lossy().into_owned(),
    )
}

/// A cell's place in a document: its parent, its index among its siblings, its own words, and the
/// ids of the cells under it.
pub type Place = (Option<String>, usize, (String, bool, String), Vec<String>);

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
    #[serde(default)]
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
    /// A map that has never been written anywhere: a root, the settings a map starts with, and no
    /// stack. What a panel and a new buffer are built on.
    #[must_use]
    pub fn empty(root: Node) -> Self {
        Self::empty_with(root, &default_marks())
    }

    /// The same, with the marks the settings file names: a file that records none, and a new map,
    /// take the palette the editor was started with.
    #[must_use]
    pub fn empty_with(root: Node, marks: &[String]) -> Self {
        Self {
            version: 1,
            spacing: 0,
            layout: Shape::default(),
            colours: Colours::default(),
            marks: marks.to_vec(),
            justify: None,
            cursor: String::new(),
            root,
            cut: Vec::new(),
        }
    }

    /// Read a map from a file.
    pub fn load(path: impl AsRef<Path>) -> Result<Self, MapError> {
        Self::load_with(path, &default_marks())
    }

    /// Read a map, giving a file that records no marks of its own the palette it is handed.
    pub fn load_with(path: impl AsRef<Path>, marks: &[String]) -> Result<Self, MapError> {
        let path = path.as_ref();
        let text = std::fs::read_to_string(path).map_err(|error| MapError::Read {
            path: path.to_path_buf(),
            reason: error.to_string(),
        })?;
        Self::parse_with(&text, marks).map_err(|error| match error {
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
        Self::parse_with(text, &default_marks())
    }

    /// The same, for a file that records no marks of its own: the palette is the caller's, which is
    /// the settings file's `marks_default`.
    pub fn parse_with(text: &str, marks: &[String]) -> Result<Self, ParseError> {
        let value = parse_value(text)?;
        if !value.is_object() {
            return Err(ParseError::NotAMap("no root cell".to_owned()));
        }
        let mut seen = HashSet::new();
        let mut document: Self = serde_json::from_value(value)
            .map_err(|error| ParseError::NotAMap(error.to_string()))?;
        if document.marks.is_empty() {
            // a file that records none of its own takes the palette the editor was started with,
            // and so does one that was left with an empty list
            document.marks = marks.to_vec();
        }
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
    /// The address a person would type for this cell: `0` is the root, `7.4.9` a path of 1-based
    /// child numbers, and `s2.1` a cell on the cut stack, which is numbered the way the panel shows
    /// it — newest first.
    #[must_use]
    pub fn address_of(&self, id: &str) -> String {
        fn path_in(node: &Node, wanted: &str) -> Option<Vec<usize>> {
            for (index, child) in node.children.iter().enumerate() {
                if child.id == wanted {
                    return Some(vec![index + 1]);
                }
                if let Some(mut below) = path_in(child, wanted) {
                    below.insert(0, index + 1);
                    return Some(below);
                }
            }
            None
        }
        if id == self.root.id {
            return "0".to_owned();
        }
        if let Some(path) = path_in(&self.root, id) {
            return path
                .iter()
                .map(usize::to_string)
                .collect::<Vec<_>>()
                .join(".");
        }
        for (index, entry) in self.cut.iter().rev().enumerate() {
            if entry.id == id {
                return format!("s{}", index + 1);
            }
            if let Some(path) = path_in(entry, id) {
                return format!(
                    "s{}.{}",
                    index + 1,
                    path.iter()
                        .map(usize::to_string)
                        .collect::<Vec<_>>()
                        .join(".")
                );
            }
        }
        "?".to_owned()
    }

    /// The cell an address names, or None when it names nothing.
    ///
    /// A malformed address names nothing here; the command line falls back to the root, which is
    /// what an argument nobody typed should do.
    #[must_use]
    pub fn cell_at(&self, address: &str) -> Option<&Node> {
        let cleaned = address.trim().to_lowercase();
        let (stack, rest) = match cleaned.strip_prefix('s') {
            Some(rest) => (true, rest),
            None => (false, cleaned.as_str()),
        };
        let mut steps: Vec<usize> = Vec::new();
        for part in rest.split('.') {
            steps.push(part.parse::<usize>().ok()?);
        }
        if !stack {
            // a leading zero is the centre cell, named before the path that leaves it
            if steps.first() == Some(&0) {
                steps.remove(0);
            }
        }
        if steps.is_empty() {
            return if stack { None } else { Some(&self.root) };
        }
        if steps.contains(&0) {
            return None;
        }
        let mut node = if stack {
            let entries: Vec<&Node> = self.cut.iter().rev().collect();
            *entries.get(steps.remove(0) - 1)?
        } else {
            &self.root
        };
        for step in steps {
            node = node.children.get(step - 1)?;
        }
        Some(node)
    }

    /// The map as a script wants it: the whole tree, or one cell's subtree, with its stack.
    ///
    /// `path` says where the printed tree sits, so a subtree carries its address and a reader is not
    /// left to work out which one it was handed. The cut stack rides along with the whole map only:
    /// a cell printed from it needs no list of its neighbours. A field is there when it is set:
    /// `mark` when the cell wears one, and `children` always, so a leaf says it has none.
    #[must_use]
    pub fn print_view(&self, address: Option<&str>) -> Option<serde_json::Value> {
        let (node, on_stack) = match address {
            None => (&self.root, false),
            Some(where_) => (
                self.cell_at(where_).or_else(|| {
                    self.walk()
                        .into_iter()
                        .chain(self.cut.iter().flat_map(Node::walk))
                        .find(|node| node.id == where_.trim())
                })?,
                false,
            ),
        };
        let on_stack = on_stack || !std::ptr::eq(node, &self.root);
        let mut out = serde_json::Map::new();
        out.insert("path".to_owned(), self.address_of(&node.id).into());
        if let Some(fields) = printed(node).as_object() {
            for (key, value) in fields {
                out.insert(key.clone(), value.clone());
            }
        }
        let whole = !on_stack;
        if whole {
            out.insert(
                "stack".to_owned(),
                serde_json::Value::Array(self.cut.iter().map(printed).collect()),
            );
        }
        Some(serde_json::Value::Object(out))
    }

    /// Every cell by id: its parent, its place among its siblings, what it says itself, and the
    /// cells under it. The stack is a second top level, so its entries have no parent and are
    /// siblings of one another.
    #[must_use]
    pub fn places(&self) -> Vec<(String, Place)> {
        fn walk(node: &Node, parent: Option<&str>, index: usize, found: &mut Vec<(String, Place)>) {
            found.push((
                node.id.clone(),
                (
                    parent.map(str::to_owned),
                    index,
                    (node.text.clone(), node.collapsed, node.mark.clone()),
                    node.children.iter().map(|child| child.id.clone()).collect(),
                ),
            ));
            for (at, child) in node.children.iter().enumerate() {
                walk(child, Some(&node.id), at, found);
            }
        }
        let mut found = Vec::new();
        walk(&self.root, None, 0, &mut found);
        for (at, entry) in self.cut.iter().enumerate() {
            walk(entry, None, at, &mut found);
        }
        found
    }

    /// The cell the cursor belongs on now that this document has replaced `was`.
    ///
    /// An undo or a redo moves a few cells: one may have come back, one may be gone, or a cell may
    /// say what it said before. The reader wants to stand on the piece that moved, so this looks for
    /// a cell that came back, then for one that left and where it left from, then for a cell whose
    /// words or parent changed. Nothing worth following answers `None`, and the cursor stays.
    #[must_use]
    pub fn landing_from(&self, was: &Self) -> Option<String> {
        let now = self.places();
        let before = was.places();
        let here: std::collections::HashMap<&str, &Place> =
            now.iter().map(|(id, place)| (id.as_str(), place)).collect();
        let was_here: std::collections::HashMap<&str, &Place> = before
            .iter()
            .map(|(id, place)| (id.as_str(), place))
            .collect();
        let stack: Vec<String> = self.cut.iter().map(|entry| entry.id.clone()).collect();

        // a cell that came back to the map; one that only went back to the stack is not a place the
        // cursor can stand unless the panel is the thing that has the keys
        for (id, (parent, _, _, _)) in &now {
            if !was_here.contains_key(id.as_str()) && parent.is_some() {
                return Some(id.clone());
            }
        }
        for (id, (parent, index, _, _)) in &before {
            if here.contains_key(id.as_str()) {
                continue;
            }
            let mut at = parent.as_deref();
            while let Some(place) = at {
                if here.contains_key(place) {
                    break;
                }
                at = was_here.get(place).and_then(|place| place.0.as_deref());
            }
            return Self::stand_where(at.map(str::to_owned), *index, &here, &stack);
        }
        for (id, (parent, _, own, _)) in &now {
            let Some(old) = was_here.get(id.as_str()) else {
                continue;
            };
            if &old.2 != own {
                return Some(id.clone()); // its words went back
            }
            if &old.0 != parent {
                if parent.is_none() {
                    // it left the map for the cut stack: stand where it used to stand
                    return Self::stand_where(old.0.clone(), old.1, &here, &stack);
                }
                return Some(id.clone()); // it came back out of the stack
            }
        }
        None
    }

    /// Where to stand when a cell has gone from a place: the sibling that took its place, the one
    /// before it, and the parent it hung from when it had neither.
    fn stand_where(
        parent: Option<String>,
        index: usize,
        now: &std::collections::HashMap<&str, &Place>,
        stack: &[String],
    ) -> Option<String> {
        let Some(parent) = parent else {
            if index < stack.len() {
                return Some(stack[index].clone());
            }
            return index.checked_sub(1).map(|before| stack[before].clone());
        };
        let siblings = &now.get(parent.as_str())?.3;
        if index < siblings.len() {
            return Some(siblings[index].clone());
        }
        if index > 0 {
            return Some(siblings[index - 1].clone());
        }
        Some(parent)
    }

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

    /// A cell by id, or None when nothing in the map carries it.
    #[must_use]
    pub fn find(&self, id: &str) -> Option<&Node> {
        find_in(&self.root, id)
    }

    /// Put a new cell under `parent` as its last child, and hand back its id.
    ///
    /// A parent's branch is opened by the act of adding to it: a cell made inside a folded branch
    /// that stayed folded would be invisible, which reads as a key that did nothing.
    /// Hang a cell that was made elsewhere under `parent`, as its last child.
    ///
    /// The cell keeps the id it carries: a script that named one asked for that name, and two cells
    /// with one id is a map that cannot be saved.
    pub fn insert(&mut self, parent: &str, node: Node) -> bool {
        // the parent may be a cell waiting on the stack: the stack is part of the document, and a
        // script can name any cell in it
        let holder = match find_mut(&mut self.root, parent) {
            Some(holder) => holder,
            None => {
                let mut found = None;
                for entry in &mut self.cut {
                    if let Some(holder) = find_mut(entry, parent) {
                        found = Some(holder);
                        break;
                    }
                }
                match found {
                    Some(holder) => holder,
                    None => return false,
                }
            }
        };
        holder.collapsed = false; // a cell you cannot see is a bad surprise
        holder.children.push(node);
        true
    }

    /// Whether a cell with this id is anywhere in the document, stack included.
    #[must_use]
    pub fn holds_id(&self, id: &str) -> bool {
        id == self.root.id
            || self
                .cut
                .iter()
                .flat_map(Node::walk)
                .any(|node| node.id == id)
    }

    pub fn add_child(&mut self, parent: &str, text: &str) -> String {
        let id = new_id();
        let node = Node {
            id: id.clone(),
            text: clean_text(text),
            ..Node::default()
        };
        // a parent that is not there is the root: a key press cannot name a cell that is gone
        match find_mut(&mut self.root, parent) {
            Some(holder) => {
                holder.collapsed = false;
                holder.children.push(node);
            }
            None => {
                self.root.collapsed = false;
                self.root.children.push(node);
            }
        }
        id
    }

    /// Put a new cell just after `id` among its siblings, or None for the map's root.
    pub fn add_sibling(&mut self, id: &str, text: &str) -> Option<String> {
        let new = Node {
            id: new_id(),
            text: clean_text(text),
            ..Node::default()
        };
        let new_id_value = new.id.clone();
        let holder = siblings_of(&mut self.root, id)?;
        let index = holder.iter().position(|child| child.id == id)?;
        holder.insert(index + 1, new);
        Some(new_id_value)
    }

    /// Remove a cell and everything under it, saying where the cursor should stand.
    ///
    /// The successor is the cell that took its place, else the one before it, else the parent: the
    /// cursor never lands on nothing.
    pub fn delete(&mut self, id: &str) -> Option<(Node, String)> {
        let holder = siblings_of(&mut self.root, id)?;
        let index = holder.iter().position(|child| child.id == id)?;
        let removed = holder.remove(index);
        let successor = if index < holder.len() {
            holder[index].id.clone()
        } else if index > 0 {
            holder[index - 1].id.clone()
        } else {
            parent_of(&self.root, id)
                .map_or_else(|| self.root.id.clone(), |parent| parent.id.clone())
        };
        Some((removed, successor))
    }

    /// Fold or open a cell's branch.
    pub fn set_folded(&mut self, id: &str, folded: bool) -> bool {
        match find_mut(&mut self.root, id) {
            Some(node) => {
                node.collapsed = folded;
                true
            }
            None => false,
        }
    }

    /// The previous or next sibling, moving the cell among its own.
    pub fn move_sibling(&mut self, id: &str, delta: i32) -> bool {
        let Some(holder) = siblings_of(&mut self.root, id) else {
            return false;
        };
        let Some(index) = holder.iter().position(|child| child.id == id) else {
            return false;
        };
        let target = index as i64 + i64::from(delta);
        if target < 0 || target as usize >= holder.len() {
            return false;
        }
        let moved = holder.remove(index);
        holder.insert(target as usize, moved);
        true
    }

    /// Put cells on the stack, last in first out.
    ///
    /// A run is pushed newest-first so it pastes back in document order: the first cell cut is the
    /// first one a paste brings back.
    pub fn push_cut(&mut self, cells: Vec<Node>) {
        self.cut.extend(cells.into_iter().rev());
    }

    /// Take the most recent cut off the stack, or None when it is empty.
    pub fn pop_cut(&mut self) -> Option<Node> {
        self.cut.pop()
    }

    /// Append a copy of `cell` under `parent`, and hand back the copy's id.
    ///
    /// The original is untouched, so the same cut can be pasted again and again; the copy carries
    /// ids of its own all the way down, because two cells with one id in one map is a map that
    /// cannot be saved.
    pub fn paste(&mut self, parent: &str, cell: &Node) -> Option<String> {
        let copy = cell.fresh_copy();
        let id = copy.id.clone();
        let holder = find_mut(&mut self.root, parent)?;
        holder.collapsed = false; // a pasted branch you cannot see is a bad surprise
        holder.children.push(copy);
        Some(id)
    }

    /// The cells that can move under `target`, in the order they would arrive.
    ///
    /// Three cells cannot go where they are asked to: the root, which is the map and has no parent;
    /// a cell onto itself; and a cell onto anything inside its own subtree, which would cut the
    /// branch it hangs from and lose every cell in it. The rest may go, so a drag that carried a set
    /// delivers what it can.
    #[must_use]
    pub fn movable_under(&self, ids: &[String], target: &str) -> Vec<String> {
        let Some(holder) = self.find(target) else {
            return Vec::new();
        };
        let mut movable = Vec::new();
        for id in ids {
            let Some(node) = self.find(id) else {
                continue;
            };
            if node.id == self.root.id || node.id == target {
                continue;
            }
            if node.walk().iter().any(|inside| inside.id == holder.id) {
                continue;
            }
            if parent_of(&self.root, id).is_none() {
                continue;
            }
            movable.push(node.id.clone());
        }
        movable
    }

    /// Move the cells of `movable_under` to be `target`'s last children, in that order.
    pub fn reparent(&mut self, ids: &[String], target: &str) -> Vec<String> {
        let movable = self.movable_under(ids, target);
        let mut moved = Vec::new();
        for id in movable {
            // take it out first: the borrow that holds its siblings ends with the cell itself
            let detached = {
                let Some(holder) = siblings_of(&mut self.root, &id) else {
                    continue;
                };
                let Some(index) = holder.iter().position(|child| child.id == id) else {
                    continue;
                };
                holder.remove(index)
            };
            if let Some(place) = find_mut(&mut self.root, target) {
                place.collapsed = false; // a branch moved somewhere invisible is a surprise
                place.children.push(detached);
            }
            moved.push(id);
        }
        moved
    }
}

fn find_in<'a>(node: &'a Node, id: &str) -> Option<&'a Node> {
    if node.id == id {
        return Some(node);
    }
    node.children.iter().find_map(|child| find_in(child, id))
}

fn find_mut<'a>(node: &'a mut Node, id: &str) -> Option<&'a mut Node> {
    if node.id == id {
        return Some(node);
    }
    node.children
        .iter_mut()
        .find_map(|child| find_mut(child, id))
}

/// The list of children holding this cell, for a cell that is not the root.
fn siblings_of<'a>(node: &'a mut Node, id: &str) -> Option<&'a mut Vec<Node>> {
    if node.children.iter().any(|child| child.id == id) {
        return Some(&mut node.children);
    }
    node.children
        .iter_mut()
        .find_map(|child| siblings_of(child, id))
}

fn parent_of<'a>(node: &'a Node, id: &str) -> Option<&'a Node> {
    if node.children.iter().any(|child| child.id == id) {
        return Some(node);
    }
    node.children.iter().find_map(|child| parent_of(child, id))
}

impl Node {
    /// A detached copy carrying ids of its own, all the way down.
    #[must_use]
    pub fn fresh_copy(&self) -> Self {
        Self {
            id: new_id(),
            text: crate::text::clean_text(&self.text),
            mark: self.mark.clone(),
            collapsed: self.collapsed,
            preview: None,
            children: self.children.iter().map(Self::fresh_copy).collect(),
        }
    }
}

/// A fresh id: twelve hex characters, the shape every map in the corpus already carries.
///
/// It does not have to be a UUID; it has to be a string no other cell in this map has, and one that
/// cannot be spotted as new in a file. The counter keeps two calls in the same nanosecond apart, and
/// the clock keeps two runs apart.
#[must_use]
pub fn new_id() -> String {
    use std::cell::Cell;
    use std::hash::{Hash, Hasher};
    thread_local! {
        static COUNT: Cell<u64> = const { Cell::new(0) };
    }
    let count = COUNT.with(|cell| {
        let value = cell.get().wrapping_add(1);
        cell.set(value);
        value
    });
    let mut hasher = std::collections::hash_map::DefaultHasher::new();
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|since| since.as_nanos())
        .unwrap_or_default()
        .hash(&mut hasher);
    count.hash(&mut hasher);
    format!("{:012x}", hasher.finish() & 0x0000_ffff_ffff_ffff)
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
            preview: None,
            children: Vec::new(),
        };
        let mut walking = &mut deep;
        for level in 0..MAX_DEPTH {
            walking.children.push(Node {
                id: format!("{level:012x}"),
                text: format!("level {level}"),
                mark: String::new(),
                collapsed: false,
                preview: None,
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
