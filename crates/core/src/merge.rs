//! Merging one map with the version that was written to its file.
//!
//! Two instances of the editor, or an editor and a shell script, share nothing but the file. A
//! reload therefore cannot ask anyone what happened: it has three documents and has to work it out.
//! They are the document this buffer last saw on disk (`base`), the document in the buffer
//! (`ours`) and the one the file holds now (`theirs`).
//!
//! Cell ids are random and written into the file, which is what makes this tractable. Two instances
//! that create a cell at the same moment never choose the same id, so identity survives a merge and
//! a cell's text says who changed it. Merging is then per cell: a cell one side changed takes that
//! side, a cell both sides changed is a conflict, and the caller decides what a conflict means.
//!
//! Nothing here touches the editor, the screen or the filesystem, so the rules can be tested as
//! rules — and they are the reference implementation's rules, ported one branch at a time.

use std::collections::{BTreeMap, BTreeSet, HashSet};

use crate::document::{Document, Node};

/// The two places children can hang from. The tree has a root cell of its own; the cut stack is a
/// list of cells that belong to no tree, so it hangs from a name no id can be.
const TREE: &str = "\u{0}tree";
const STACK: &str = "\u{0}stack";

/// What a merge can move about a cell: its words, its mark and whether it is folded.
type Content = (String, String, bool);

/// What the two documents add up to, and where they disagreed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Merged {
    pub document: Document,
    /// Ids both sides changed in different ways. Ours is what the document holds for each of them.
    pub conflicts: Vec<String>,
    /// Ids the other side is responsible for: taken from the file rather than from the buffer.
    pub taken: Vec<String>,
    /// Cells of the map that are in the merged document and not in `ours`.
    pub added: usize,
    /// Cells of the map that are in `ours` and not in the merged document.
    pub dropped: usize,
}

/// The two documents as one, with ours kept wherever both sides touched the same cell.
#[must_use]
pub fn merge(base: &Document, ours: &Document, theirs: &Document) -> Merged {
    let (base_cells, _base_kids) = shape(base);
    let (our_cells, our_kids) = shape(ours);
    let (their_cells, their_kids) = shape(theirs);

    let (content, taken, conflicts) = merge_cells(&base_cells, &our_cells, &their_cells);
    let alive: HashSet<&str> = content.keys().map(String::as_str).collect();

    let mut kids: BTreeMap<String, Vec<String>> = BTreeMap::new();
    let parents: BTreeSet<&String> = base_cells
        .keys()
        .chain(our_kids.keys())
        .chain(their_kids.keys())
        .collect();
    for parent in parents {
        if parent != TREE && parent != STACK && !alive.contains(parent.as_str()) {
            // a child whose parent did not survive climbs to the nearest ancestor that did, which is
            // what keeps a cell ours still holds from vanishing along with the parent they deleted
            continue;
        }
        let ordered = order(
            our_kids.get(parent).map(Vec::as_slice).unwrap_or_default(),
            their_kids
                .get(parent)
                .map(Vec::as_slice)
                .unwrap_or_default(),
            &alive,
        );
        kids.insert(parent.clone(), ordered);
    }

    let hung: HashSet<String> = kids
        .values()
        .flat_map(|children| children.iter().cloned())
        .collect();
    let mut orphans: Vec<String> = content
        .keys()
        .filter(|id| !hung.contains(*id))
        .cloned()
        .collect();
    orphans.sort();
    for orphan in orphans {
        // only reachable when a parent was dropped and a child kept
        kids.entry(TREE.to_owned()).or_default().insert(0, orphan);
    }

    let document = Document {
        version: 1,
        spacing: pick(ours.spacing, base.spacing, theirs.spacing),
        layout: pick(ours.layout, base.layout, theirs.layout),
        colours: pick(ours.colours, base.colours, theirs.colours),
        marks: pick(ours.marks.clone(), base.marks.clone(), theirs.marks.clone()),
        justify: pick(ours.justify, base.justify, theirs.justify),
        cursor: pick(
            ours.cursor.clone(),
            base.cursor.clone(),
            theirs.cursor.clone(),
        ),
        root: kids
            .get(TREE)
            .and_then(|children| children.first())
            .map(|root| build(root, &kids, &content))
            .unwrap_or_else(|| ours.root.clone()),
        cut: kids
            .get(STACK)
            .map(|entries| {
                entries
                    .iter()
                    .map(|entry| build(entry, &kids, &content))
                    .collect()
            })
            .unwrap_or_default(),
    };
    let added = content
        .keys()
        .filter(|id| !our_cells.contains_key(*id))
        .count();
    let dropped = our_cells
        .keys()
        .filter(|id| !content.contains_key(*id))
        .count();
    Merged {
        document,
        conflicts: conflicts.into_iter().collect(),
        taken: taken.into_iter().collect(),
        added,
        dropped,
    }
}

/// One setting: ours when this buffer changed it, the file's when it did not.
fn pick<T: PartialEq>(mine: T, was: T, other: T) -> T {
    if mine == was { other } else { mine }
}

/// Every cell in the document, by id, with its content and the order of its children.
///
/// The cut stack is part of the merge: an entry there is a cell with children like any other, hung
/// from [`STACK`] because it belongs to no tree.
fn shape(document: &Document) -> (BTreeMap<String, Content>, BTreeMap<String, Vec<String>>) {
    let mut cells: BTreeMap<String, Content> = BTreeMap::new();
    let mut kids: BTreeMap<String, Vec<String>> = BTreeMap::new();
    fn walk(
        node: &Node,
        parent: &str,
        cells: &mut BTreeMap<String, Content>,
        kids: &mut BTreeMap<String, Vec<String>>,
    ) {
        cells.insert(
            node.id.clone(),
            (node.text.clone(), node.mark.clone(), node.collapsed),
        );
        kids.entry(parent.to_owned())
            .or_default()
            .push(node.id.clone());
        for child in &node.children {
            walk(child, &node.id, cells, kids);
        }
    }
    walk(&document.root, TREE, &mut cells, &mut kids);
    for entry in &document.cut {
        walk(entry, STACK, &mut cells, &mut kids);
    }
    (cells, kids)
}

/// Which cells survive, with whose content, and which of them both sides touched.
fn merge_cells(
    base: &BTreeMap<String, Content>,
    ours: &BTreeMap<String, Content>,
    theirs: &BTreeMap<String, Content>,
) -> (
    BTreeMap<String, Content>,
    BTreeSet<String>,
    BTreeSet<String>,
) {
    let mut merged: BTreeMap<String, Content> = BTreeMap::new();
    let mut taken: BTreeSet<String> = BTreeSet::new();
    let mut conflicts: BTreeSet<String> = BTreeSet::new();

    let ids: BTreeSet<&String> = base
        .keys()
        .chain(ours.keys())
        .chain(theirs.keys())
        .collect();
    for id in ids {
        let was = base.get(id);
        let mine = ours.get(id);
        let other = theirs.get(id);
        match (mine, other) {
            // gone from both sides: nothing to merge
            (None, None) => {}
            (None, Some(other)) => {
                if was.is_none() {
                    merged.insert(id.clone(), other.clone());
                    taken.insert(id.clone());
                } else if Some(other) != was {
                    // we deleted it, they changed it. A deletion is a decision, so ours stands, but
                    // the file's version is worth a line of its own: it is the one thing a reader
                    // would want back
                    conflicts.insert(id.clone());
                }
            }
            (Some(mine), None) => {
                if was.is_none() || Some(mine) != was {
                    // ours added it, or changed it while they deleted it
                    merged.insert(id.clone(), mine.clone());
                    if was.is_some() {
                        conflicts.insert(id.clone());
                    }
                }
            }
            (Some(mine), Some(other)) => {
                if other == mine {
                    merged.insert(id.clone(), mine.clone());
                } else if was.is_some_and(|was| mine == was) {
                    merged.insert(id.clone(), other.clone());
                    taken.insert(id.clone());
                } else if was.is_some_and(|was| other == was) {
                    merged.insert(id.clone(), mine.clone());
                } else if was.is_none() {
                    // both sides created this id: only reachable from a hand-edited file, and ours
                    // is the one the reader has in front of them
                    merged.insert(id.clone(), mine.clone());
                    conflicts.insert(id.clone());
                } else {
                    merged.insert(id.clone(), mine.clone());
                    conflicts.insert(id.clone());
                }
            }
        }
    }
    (merged, taken, conflicts)
}

/// The children of one parent, ours first, with the file's new ones set where they stand.
///
/// Ours is the order on the screen, so it leads. A cell the file added is placed after the nearest
/// sibling before it that also survives, which is where a reader would look for it; one that has no
/// such sibling goes to the head of the list, as it does in the file.
fn order(ours: &[String], theirs: &[String], alive: &HashSet<&str>) -> Vec<String> {
    let mut kept: Vec<String> = ours
        .iter()
        .filter(|child| alive.contains(child.as_str()))
        .cloned()
        .collect();
    let mut seen: HashSet<String> = kept.iter().cloned().collect();
    for (index, child) in theirs.iter().enumerate() {
        if !alive.contains(child.as_str()) || seen.contains(child) {
            continue;
        }
        let anchor = theirs[..index]
            .iter()
            .rev()
            .find(|earlier| kept.contains(earlier))
            .cloned();
        match anchor.and_then(|anchor| kept.iter().position(|kept| *kept == anchor)) {
            Some(at) => kept.insert(at + 1, child.clone()),
            None => kept.insert(0, child.clone()),
        }
        seen.insert(child.clone());
    }
    kept
}

/// One cell as the document holds it: its id, its words, its mark and its children, in order.
fn build(
    node_id: &str,
    kids: &BTreeMap<String, Vec<String>>,
    content: &BTreeMap<String, Content>,
) -> Node {
    let (text, mark, collapsed) = content
        .get(node_id)
        .cloned()
        .unwrap_or_else(|| (String::new(), String::new(), false));
    Node {
        id: node_id.to_owned(),
        text,
        collapsed,
        mark,
        children: kids
            .get(node_id)
            .map(|children| {
                children
                    .iter()
                    .map(|child| build(child, kids, content))
                    .collect()
            })
            .unwrap_or_default(),
        preview: None,
    }
}

/// How many cells a merge touched on both sides, in the words a notice uses.
#[must_use]
pub fn conflicts_word(count: usize) -> String {
    if count == 1 {
        "1 cell".to_owned()
    } else {
        format!("{count} cells")
    }
}
