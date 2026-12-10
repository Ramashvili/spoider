//! The map as a document: markdown, plain text, and Mermaid.
//!
//! Nothing here knows about the screen, the palette or the typeface, which is why a text export
//! cannot come out looking wrong on another machine. Markdown gives the root `#`, its children
//! `##`, theirs `###`, and everything below a list; plain text is the same tree with one tab per
//! level; Mermaid is the one written for a renderer rather than a reader, so it carries no cut
//! stack: a published mind map is the map.

use crate::document::{Colours, Document, Node};

/// One level in plain text.
pub const TAB: char = '\t';
/// One nested list level in markdown: two spaces, which CommonMark reads at any depth.
pub const STEP: &str = "  ";
/// The heading the cut stack gets in markdown: a second part of the document, not a child.
pub const STACK_HEADING: &str = "Cut stack";
/// The keyword Mermaid's mindmap parser wants above the tree.
pub const MINDMAP: &str = "mindmap";
/// What a label holds when the cell holds nothing, because the parser refuses an empty one.
pub const EMPTY_LABEL: &str = " ";
/// Mermaid's own spelling of a quote inside a label.
pub const QUOTED: &str = "#quot;";

/// A cell's text on one line, because a heading with a newline in it stops being one.
#[must_use]
pub fn one_line(text: &str) -> String {
    text.split('\n')
        .map(str::trim)
        .filter(|part| !part.is_empty())
        .collect::<Vec<&str>>()
        .join(" ")
}

/// A cell as the document shows it: its mark, a space, then its text.
#[must_use]
pub fn label(node: &Node) -> String {
    let text = one_line(&node.text);
    let mark = one_line(&node.mark);
    if mark.is_empty() {
        return text;
    }
    format!("{mark} {text}").trim_end().to_owned()
}

/// Every node under these, depth first, with its depth below the first level.
///
/// Iterative on purpose: a map may be four hundred deep, and a recursive walk would end in a stack
/// overflow instead of a file.
#[must_use]
pub fn forest(nodes: &[Node]) -> Vec<(&Node, usize)> {
    let mut out = Vec::new();
    let mut stack: Vec<(&Node, usize)> = nodes.iter().rev().map(|node| (node, 0)).collect();
    while let Some((node, depth)) = stack.pop() {
        out.push((node, depth));
        for child in node.children.iter().rev() {
            stack.push((child, depth + 1));
        }
    }
    out
}

/// The finished file: one blank line where a break was asked for, none at either end.
fn document(lines: Vec<String>) -> String {
    let mut tidy: Vec<String> = Vec::new();
    for line in lines {
        if line.is_empty() && tidy.last().is_none_or(String::is_empty) {
            continue;
        }
        tidy.push(line);
    }
    while tidy.last().is_some_and(String::is_empty) {
        tidy.pop();
    }
    let mut body = tidy.join("\n");
    body.push('\n');
    body
}

/// The map as markdown: headings down to the grandchildren, lists below.
#[must_use]
pub fn markdown(map: &Document, with_stack: bool) -> String {
    let root = &map.root;
    let mut lines: Vec<String> = vec![
        format!("# {}", label(root)).trim_end().to_owned(),
        String::new(),
    ];
    for child in &root.children {
        lines.push(format!("## {}", label(child)).trim_end().to_owned());
        lines.push(String::new());
        for grandchild in &child.children {
            lines.push(format!("### {}", label(grandchild)).trim_end().to_owned());
            lines.push(String::new());
            for (node, depth) in forest(&grandchild.children) {
                lines.push(
                    format!("{}- {}", STEP.repeat(depth), label(node))
                        .trim_end()
                        .to_owned(),
                );
            }
            lines.push(String::new());
        }
        if child.children.is_empty() {
            lines.push(String::new());
        }
    }
    if with_stack && !map.cut.is_empty() {
        lines.push(format!("# {STACK_HEADING}"));
        lines.push(String::new());
        for (node, depth) in forest(&map.cut) {
            lines.push(
                format!("{}- {}", STEP.repeat(depth), label(node))
                    .trim_end()
                    .to_owned(),
            );
        }
    }
    document(lines)
}

/// The same tree with no headings and no dashes, one tab per level.
#[must_use]
pub fn plain(map: &Document, with_stack: bool) -> String {
    let mut lines: Vec<String> = forest(std::slice::from_ref(&map.root))
        .into_iter()
        .map(|(node, depth)| format!("{}{}", TAB.to_string().repeat(depth), label(node)))
        .collect();
    if with_stack && !map.cut.is_empty() {
        lines.push(String::new());
        for (node, depth) in forest(&map.cut) {
            lines.push(format!("{}{}", TAB.to_string().repeat(depth), label(node)));
        }
    }
    document(lines)
}

/// A cell's text as one Mermaid label: a break inside a paragraph is a space, and a blank line
/// stays one, which Mermaid spells `<br/><br/>`.
#[must_use]
pub fn mermaid_paragraphs(text: &str) -> String {
    crate::wrap::paragraphs(text)
        .iter()
        .map(|block| {
            block
                .split('\n')
                .map(str::trim)
                .filter(|part| !part.is_empty())
                .collect::<Vec<&str>>()
                .join(" ")
        })
        .filter(|block| !block.is_empty())
        .collect::<Vec<String>>()
        .join("<br/><br/>")
}

/// A cell as one Mermaid label: its mark, a space, then its text.
#[must_use]
pub fn mermaid_label(node: &Node) -> String {
    let text = mermaid_paragraphs(&node.text);
    let mark = mermaid_paragraphs(&node.mark);
    if mark.is_empty() {
        text
    } else {
        format!("{mark} {text}").trim_end().to_owned()
    }
}

/// A label as the parser takes it: bare when that is safe, shaped and quoted when not.
///
/// A bare line is what a mind map should look like when its text is a sentence, but a bracket ends
/// the line the moment the parser meets it. Quoting alone is not enough: the renderer takes
/// `"a (label)"` as a parse error and `n1["a (label)"]` as a cell, so those few carry an id that
/// exists only to hold the quotes and a square.
#[must_use]
pub fn mermaid_node(node: &Node, number: usize) -> String {
    let label = mermaid_label(node);
    let shaped = label.chars().any(|ch| "()[]{}\"".contains(ch));
    if !label.is_empty() && !shaped {
        return label;
    }
    let quoted = label.replace('"', QUOTED);
    let body = if quoted.is_empty() {
        EMPTY_LABEL.to_owned()
    } else {
        quoted
    };
    format!("n{number}[\"{body}\"]")
}

/// The map as a Mermaid mind map: one root, every cell, no cut stack.
#[must_use]
pub fn mermaid(map: &Document) -> String {
    // Mermaid's own layout draws a wide map's nodes over one another; the tidy tree keeps them
    // apart. The colour mode rides along, because Mermaid colours a branch at a time unless told.
    let mut head: Vec<String> = vec![
        "---".to_owned(),
        "config:".to_owned(),
        "  layout: tidy-tree".to_owned(),
    ];
    if map.colours == Colours::Depth {
        head.push("  mindmap:".to_owned());
        head.push("    colorBy: depth".to_owned());
    }
    head.push("---".to_owned());
    // the root is always inside its circle, so it is always quoted, and an empty one needs the
    // space the parser refuses to do without
    let root_label = mermaid_label(&map.root).replace('"', QUOTED);
    let root = if root_label.is_empty() {
        EMPTY_LABEL.to_owned()
    } else {
        root_label
    };
    let mut lines: Vec<String> = head;
    lines.push(MINDMAP.to_owned());
    lines.push(format!("{STEP}root((\"{root}\"))"));
    for (number, (node, depth)) in forest(&map.root.children).into_iter().enumerate() {
        lines.push(format!(
            "{}{}",
            STEP.repeat(depth + 2),
            mermaid_node(node, number + 1)
        ));
    }
    document(lines)
}
