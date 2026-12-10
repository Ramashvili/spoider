//! Colours for an export, and the typefaces it can carry.
//!
//! The editor has no palette: every style it draws is an ANSI name, resolved by whichever terminal
//! is looking. A file has no terminal, so an export chooses, and this is where the choosing
//! happens. Four palettes ship, complete in themselves.

use std::borrow::Cow;
use std::path::{Path, PathBuf};

/// The ANSI order: the eight ordinary colours, then the eight bright ones.
pub const ANSI_NAMES: [&str; 16] = [
    "black",
    "red",
    "green",
    "yellow",
    "blue",
    "magenta",
    "cyan",
    "white",
    "bright_black",
    "bright_red",
    "bright_green",
    "bright_yellow",
    "bright_blue",
    "bright_magenta",
    "bright_cyan",
    "bright_white",
];

const VIVID: [&str; 16] = [
    "#1c1c1c", "#c0392b", "#1f8a4c", "#a97b00", "#2a5fd0", "#8e44ad", "#0e7c86", "#8a8a8a",
    "#5c5c5c", "#e05a4b", "#2fae63", "#c99700", "#4a7ef0", "#a868cd", "#17a2ad", "#d0d0d0",
];

const INK_ON_PAPER: [&str; 16] = [
    "#000000", "#9b1c1c", "#12662f", "#7a5600", "#1b3fa0", "#6b1e8a", "#0a5b63", "#555555",
    "#3a3a3a", "#c02a2a", "#1a8442", "#9c7000", "#2a55c0", "#8a35a8", "#0e7480", "#777777",
];

const GREYS_ON_PAPER: [&str; 16] = [
    "#000000", "#222222", "#1b1b1b", "#2a2a2a", "#151515", "#262626", "#1f1f1f", "#333333",
    "#555555", "#3a3a3a", "#444444", "#4e4e4e", "#303030", "#474747", "#404040", "#666666",
];

const GREYS_ON_INK: [&str; 16] = [
    "#f2f2f2", "#d8d8d8", "#e0e0e0", "#cfcfcf", "#e8e8e8", "#d2d2d2", "#dcdcdc", "#b8b8b8",
    "#9a9a9a", "#c4c4c4", "#b0b0b0", "#a6a6a6", "#cccccc", "#aeaeae", "#b6b6b6", "#8e8e8e",
];

/// Sixteen colours, a background, and a default foreground.
#[derive(Debug, Clone, Copy)]
pub struct Palette {
    pub name: &'static str,
    pub label: &'static str,
    pub background: &'static str,
    pub foreground: &'static str,
    pub ansi: &'static [&'static str; 16],
}

impl Palette {
    /// The hex a style name means, or None for the palette's own foreground.
    #[must_use]
    pub fn colour(&self, name: &str) -> Option<&'static str> {
        ANSI_NAMES
            .iter()
            .position(|known| *known == name)
            .map(|at| self.ansi[at])
    }
}

/// The palettes an export may name, in the order they are offered.
pub const PALETTES: [Palette; 4] = [
    Palette {
        name: "paper",
        label: "black on white",
        background: "#ffffff",
        foreground: "#111111",
        ansi: &GREYS_ON_PAPER,
    },
    Palette {
        name: "coloured-paper",
        label: "coloured on white",
        background: "#ffffff",
        foreground: "#111111",
        ansi: &INK_ON_PAPER,
    },
    Palette {
        name: "coloured-ink",
        label: "coloured on black",
        background: "#101014",
        foreground: "#e6e6e6",
        ansi: &VIVID,
    },
    Palette {
        name: "ink",
        label: "white on black",
        background: "#000000",
        foreground: "#f2f2f2",
        ansi: &GREYS_ON_INK,
    },
];

/// The palette a name means, or None when it names none.
#[must_use]
pub fn palette_by_name(name: &str) -> Option<&'static Palette> {
    PALETTES.iter().find(|palette| palette.name == name)
}

/// What one cell is drawn with: a foreground, a background, and two attributes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Ink {
    pub foreground: &'static str,
    pub background: &'static str,
    pub reverse: bool,
    pub underline: bool,
}

impl Ink {
    /// (text colour, fill colour), with `reverse` already applied.
    #[must_use]
    pub fn resolved(&self) -> (&'static str, &'static str) {
        if self.reverse {
            (self.background, self.foreground)
        } else {
            (self.foreground, self.background)
        }
    }
}

/// The colours a grid style means in this palette.
///
/// Grid styles are what the renderer wrote: an ANSI name, nothing for the terminal's own
/// foreground, and the words `reverse` and `underline`.
#[must_use]
pub fn ink(palette: &Palette, style: Option<&str>) -> Ink {
    let words: Vec<&str> = style.unwrap_or("").split_while_whitespace();
    let mut foreground = palette.foreground;
    for word in &words {
        if let Some(colour) = palette.colour(word) {
            foreground = colour;
        }
    }
    Ink {
        foreground,
        background: palette.background,
        reverse: words.contains(&"reverse"),
        underline: words.contains(&"underline"),
    }
}

/// `split_whitespace` as a method so the call above reads like the Python it came from.
trait Words {
    fn split_while_whitespace(&self) -> Vec<&str>;
}

impl Words for str {
    fn split_while_whitespace(&self) -> Vec<&str> {
        self.split_whitespace().collect()
    }
}

/// Faces a map's marks may live in, in the order they are offered. The face a picture is drawn in
/// is a monospace, and a monospace almost never carries an emoji: without these in the chain the
/// cell a mark stands in comes out blank, which reads as a cell with nothing in it.
pub const EMOJI_FAMILIES: [&str; 5] = [
    "Noto Color Emoji",
    "Noto Emoji",
    "Apple Color Emoji",
    "Segoe UI Emoji",
    "Emoji",
];

/// The face an export is drawn in when the writer names none, shipped inside the binary: a machine
/// may have no monospace at all, and two machines rarely have the same one, so a picture that
/// depended on which is installed would be a picture nobody could compare.
pub const BUNDLED_FAMILY: &str = "DejaVu Sans Mono";

/// The shipped face, as bytes. The same file the Python build carries: one copy in the repository,
/// so the two programs cannot drift into two pictures.
const BUNDLED_FONT: &[u8] = include_bytes!("../../../src/spoider/data/DejaVuSansMono.ttf");

/// Where a face's glyphs come from.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Face {
    /// Carried inside the binary.
    Bundled,
    /// A file this machine has.
    File(PathBuf),
}

/// A typeface an export can carry: a name, a family, and the file behind it.
#[derive(Debug, Clone)]
pub struct Font {
    /// The slug a script names it by: `dejavu-sans-mono`.
    pub name: String,
    /// The family as fontconfig spells it.
    pub label: String,
    /// The family field fontconfig answered with, which may hold several names.
    pub family: String,
    pub face: Face,
}

impl Font {
    fn new(label: &str, family: &str, face: Face) -> Self {
        Self {
            name: label.casefold_slug(),
            label: label.to_owned(),
            family: family.to_owned(),
            face,
        }
    }

    /// The bytes of the face, if it is there at all.
    #[must_use]
    pub fn bytes(&self) -> Option<Cow<'_, [u8]>> {
        match &self.face {
            Face::Bundled => Some(Cow::Borrowed(BUNDLED_FONT)),
            Face::File(path) => std::fs::read(path).ok().map(Cow::Owned),
        }
    }

    /// Whether the face is somewhere this machine can read it.
    #[must_use]
    pub fn available(&self) -> bool {
        self.bytes().is_some()
    }

    /// The face's own family names, as fontconfig spells them, without the fallbacks.
    #[must_use]
    pub fn named(&self) -> Vec<String> {
        self.family
            .split(',')
            .map(str::trim)
            .filter(|part| !part.is_empty())
            .map(str::to_owned)
            .collect()
    }

    /// What a `font-family` should say: this face, a generic monospace, then the emoji faces.
    ///
    /// The generic comes before the last of them so a machine without the face still gets a
    /// monospace rather than the default sans, which would pull every cell off the grid it was
    /// drawn on. The emoji faces come after it for the same kind of reason: a monospace face
    /// carries no mark, and a mark nobody can draw is a cell that reads as empty.
    #[must_use]
    pub fn families(&self) -> String {
        let mut names = self.named();
        names.push("monospace".to_owned());
        names.extend(EMOJI_FAMILIES.iter().map(|family| (*family).to_owned()));
        names.join(", ")
    }

    /// What a mark's own element should say: the emoji faces first, then the text faces.
    ///
    /// A mark is a wide glyph, and the face a map is drawn in is a monospace with no mark in it. A
    /// viewer that takes the first family it is offered would draw that face's empty box, so the
    /// emoji faces come first here, and the face itself is still there for whatever else the cell
    /// may hold.
    #[must_use]
    pub fn mark_families(&self) -> String {
        let mut names: Vec<String> = EMOJI_FAMILIES
            .iter()
            .map(|family| (*family).to_owned())
            .collect();
        names.extend(self.named());
        names.push("monospace".to_owned());
        names.join(", ")
    }

    /// The four-byte tags in a font file's table directory, which is all of it we need.
    #[must_use]
    pub fn tables(&self) -> Vec<[u8; 4]> {
        let Some(data) = self.bytes() else {
            return Vec::new();
        };
        if data.len() < 12 {
            return Vec::new();
        }
        let count = u16::from_be_bytes([data[4], data[5]]) as usize;
        let mut tags = Vec::new();
        for index in 0..count {
            let at = 12 + index * 16;
            if at + 4 > data.len() {
                break;
            }
            let tag = [data[at], data[at + 1], data[at + 2], data[at + 3]];
            if tag.iter().any(|byte| !byte.is_ascii_whitespace()) {
                tags.push(tag);
            }
        }
        tags
    }

    /// Whether this is a TrueType face, which is the only kind that travels in an SVG.
    ///
    /// A CFF face carries PostScript outlines: the file is a perfectly good font, and when it
    /// arrives through `@font-face` a browser draws nothing at all and the viewer substitutes a
    /// face nobody chose. A bitmap face cannot be scaled. Both are refused rather than embedded and
    /// hoped for.
    #[must_use]
    pub fn is_truetype(&self) -> bool {
        self.tables().contains(b"glyf")
    }

    /// (advance, line height) of a face, in ems, read from its own tables.
    ///
    /// A cell is as wide as the glyphs the face draws and as tall as its lines, so the grid the
    /// boxes are built on and the text inside them cannot disagree. 0.6 and 1.4 stand in only when
    /// the tables cannot be read: those are the usual figures for a monospace face.
    #[must_use]
    pub fn metrics(&self) -> (f64, f64) {
        const FALLBACK: (f64, f64) = (0.6, 1.4);
        let Some(data) = self.bytes() else {
            return FALLBACK;
        };
        if data.len() < 12 {
            return FALLBACK;
        }
        let count = u16::from_be_bytes([data[4], data[5]]) as usize;
        let mut offsets: std::collections::HashMap<[u8; 4], usize> =
            std::collections::HashMap::new();
        for index in 0..count {
            let at = 12 + index * 16;
            if at + 12 > data.len() {
                break;
            }
            let tag = [data[at], data[at + 1], data[at + 2], data[at + 3]];
            let offset =
                u32::from_be_bytes([data[at + 8], data[at + 9], data[at + 10], data[at + 11]])
                    as usize;
            offsets.insert(tag, offset);
        }
        let (Some(head), Some(hhea), Some(hmtx)) = (
            offsets.get(b"head"),
            offsets.get(b"hhea"),
            offsets.get(b"hmtx"),
        ) else {
            return FALLBACK;
        };
        let word = |at: usize| -> Option<u16> {
            data.get(at..at + 2)
                .map(|bytes| u16::from_be_bytes([bytes[0], bytes[1]]))
        };
        let pair = |at: usize| -> Option<i16> {
            data.get(at..at + 2)
                .map(|bytes| i16::from_be_bytes([bytes[0], bytes[1]]))
        };
        let units = word(head + 18).unwrap_or(0);
        let advance = word(*hmtx).unwrap_or(0);
        let ascent = pair(hhea + 4).unwrap_or(0);
        let descent = pair(hhea + 6).unwrap_or(0);
        if units == 0 || advance == 0 {
            return FALLBACK;
        }
        let units = f64::from(units);
        (
            f64::from(advance) / units,
            (f64::from(ascent) - f64::from(descent)) / units,
        )
    }

    /// The font file as base64, carried inside the picture.
    ///
    /// A named font is a suggestion: viewers without it substitute one, which is how an export came
    /// to be drawn in a face nobody chose. Carrying the face inside the file removes the question.
    #[must_use]
    pub fn embedded(&self) -> Option<String> {
        self.bytes().map(|bytes| base64(&bytes))
    }
}

/// The slug a face is named by: lower case, spaces to hyphens.
trait Slug {
    fn casefold_slug(&self) -> String;
}

impl Slug for str {
    fn casefold_slug(&self) -> String {
        self.to_lowercase().replace(' ', "-")
    }
}

/// The face that travels with the binary.
#[must_use]
pub fn bundled() -> Font {
    Font::new(BUNDLED_FAMILY, BUNDLED_FAMILY, Face::Bundled)
}

/// Every monospace family this machine has, and the one that ships with the binary.
///
/// Asking fontconfig what is installed beats naming a favourite and calling the rest "the system":
/// the machine the export runs on is the one that knows which faces are there. The bundled face is
/// in the list whatever fontconfig says, and it answers for its own family.
#[must_use]
pub fn fonts() -> Vec<Font> {
    let mut chosen: Vec<Font> = Vec::new();
    for (family_field, file) in fontconfig("list", ":spacing=mono") {
        // fontconfig answers several spellings for one family (`FiraCode Nerd Font, Fira Code Nerd
        // Font`): they are one face, so the first name is the key and a second spelling is not a
        // second choice
        let family = family_field
            .split(',')
            .next()
            .unwrap_or_default()
            .trim()
            .to_owned();
        let path = PathBuf::from(&file);
        if family.is_empty() || !path.exists() {
            continue;
        }
        // a family is one face with several styles; the regular one is the one to draw with
        match chosen
            .iter_mut()
            .find(|font| font.named().first().is_some_and(|first| *first == family))
        {
            Some(held) if rank(&path) < rank_of(held) => {
                *held = Font::new(&family, &family_field, Face::File(path));
            }
            Some(_) => {}
            None => chosen.push(Font::new(&family, &family_field, Face::File(path))),
        }
    }
    let shipped = bundled();
    chosen.retain(|font| font.named().first() != shipped.named().first());
    chosen.push(shipped);
    chosen.sort_by_key(|font| font.label.to_lowercase());
    chosen
}

/// How much a file name looks like the regular style of its family: 0 for it, 1 for anything else.
fn rank(path: &Path) -> u8 {
    let styling = path
        .file_name()
        .map(|name| name.to_string_lossy().to_lowercase())
        .unwrap_or_default();
    u8::from(
        !(styling.contains("regular")
            || !["bold", "italic", "light", "medium", "thin", "black"]
                .iter()
                .any(|word| styling.contains(word))),
    )
}

fn rank_of(font: &Font) -> u8 {
    match &font.face {
        Face::Bundled => 0,
        Face::File(path) => rank(path),
    }
}

/// The faces an export can actually draw with: the ones present, and TrueType.
#[must_use]
pub fn usable() -> Vec<Font> {
    fonts()
        .into_iter()
        .filter(|font| font.available() && font.is_truetype())
        .collect()
}

/// A face by its slug (`liberation-mono`) or by the family as fontconfig spells it.
#[must_use]
pub fn font_by_name(name: &str) -> Option<Font> {
    let wanted = name.trim().to_lowercase();
    fonts()
        .into_iter()
        .find(|font| wanted == font.name || wanted == font.label.to_lowercase())
}

/// The faces a writer may name, in order, with the one an export takes by itself marked.
#[must_use]
pub fn offered() -> String {
    let shipped = bundled();
    usable()
        .iter()
        .map(|font| {
            if font.label == shipped.label {
                format!("{} (the default)", font.name)
            } else {
                font.name.clone()
            }
        })
        .collect::<Vec<_>>()
        .join(", ")
}

/// (family, file) for each answer from fontconfig, or nothing when it cannot be asked.
fn fontconfig(kind: &str, query: &str) -> Vec<(String, String)> {
    let program = if kind == "list" {
        "fc-list"
    } else {
        "fc-match"
    };
    let Ok(done) = std::process::Command::new(program)
        .arg("-f")
        .arg("%{family}\t%{file}\n")
        .arg(query)
        .output()
    else {
        return Vec::new();
    };
    let text = String::from_utf8_lossy(&done.stdout);
    let mut answers = Vec::new();
    for line in text.lines() {
        if let Some((family, file)) = line.split_once('\t') {
            if !file.trim().is_empty() {
                answers.push((family.trim().to_owned(), file.trim().to_owned()));
            }
        }
    }
    answers
}

/// base64, as a font file needs it: no line breaks, the usual alphabet.
#[must_use]
pub fn base64(data: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let first = u32::from(chunk[0]);
        let second = chunk.get(1).map_or(0, |byte| u32::from(*byte));
        let third = chunk.get(2).map_or(0, |byte| u32::from(*byte));
        let joined = (first << 16) | (second << 8) | third;
        out.push(ALPHABET[(joined >> 18) as usize & 63] as char);
        out.push(ALPHABET[(joined >> 12) as usize & 63] as char);
        if chunk.len() > 1 {
            out.push(ALPHABET[(joined >> 6) as usize & 63] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(ALPHABET[joined as usize & 63] as char);
        } else {
            out.push('=');
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn base64_matches_the_known_vectors() {
        assert_eq!(base64(b""), "");
        assert_eq!(base64(b"f"), "Zg==");
        assert_eq!(base64(b"fo"), "Zm8=");
        assert_eq!(base64(b"foo"), "Zm9v");
        assert_eq!(base64(b"foob"), "Zm9vYg==");
        assert_eq!(base64(b"fooba"), "Zm9vYmE=");
        assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    }

    #[test]
    fn the_shipped_face_is_a_truetype_monospace_with_its_own_metrics() {
        let shipped = bundled();
        assert!(shipped.available());
        assert!(
            shipped.is_truetype(),
            "constant-width glyphs, TrueType tables"
        );
        let (advance, line) = shipped.metrics();
        assert!(
            (advance - 0.6).abs() < 0.05,
            "a monospace advance: {advance}"
        );
        assert!(line > 1.0 && line < 2.0, "a line height in ems: {line}");
        assert!(
            shipped
                .families()
                .starts_with("DejaVu Sans Mono, monospace")
        );
        assert!(shipped.mark_families().starts_with("Noto Color Emoji, "));
    }

    #[test]
    fn a_style_becomes_an_ink_in_the_palette_it_is_drawn_in() {
        let paper = palette_by_name("paper").expect("a palette");
        let plain = ink(paper, None);
        assert_eq!(plain.resolved(), ("#111111", "#ffffff"));
        let cyan = ink(paper, Some("cyan"));
        assert_eq!(cyan.foreground, paper.colour("cyan").expect("a colour"));
        let reversed = ink(paper, Some("black reverse"));
        assert_eq!(
            reversed.resolved(),
            ("#ffffff", "#000000"),
            "reverse swaps them"
        );
        assert!(ink(paper, Some("underline")).underline);
    }
}
