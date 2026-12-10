"""Write the key tables into Rust, taken from the tables that are in force.

  python3 tools/keys_rs.py

The tables are data: five hundred lines of decisions about which chord answers to what, written
once and read by the config, the bar and the help screen. Re-typing them into Rust by hand would
be a second source of truth with a typo in it, so they are generated, and the generated file says
so. The logic that reads them is written by hand, in `keys/mod.rs`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from spoider import keys  # noqa: E402


def text(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def binding(b) -> str:
    return (
        f'    Binding {{ id: {text(b.id)}, action: {text(b.action)}, '
        f'key: {text(b.key)}, label: {text(b.description or "")}, show: {str(b.show).lower()} }},'
    )


def main() -> int:
    out = [
        "//! The key tables, generated from the implementation that wrote them.",
        "//!",
        "//! Do not edit by hand: run `python3 tools/keys_rs.py`. The tables are decisions rather than",
        "//! code, and a second copy typed by hand is a second source of truth with a typo in it.",
        "",
        "/// One action, the chords it answers to, and the words the bar prints for it.",
        "#[derive(Debug, Clone, Copy)]",
        "pub struct Binding {",
        "    /// What a config line names. Ids are named after the action *and* the place it acts on.",
        "    pub id: &'static str,",
        "    /// What the shell runs. Several ids may share one action.",
        "    pub action: &'static str,",
        "    /// The chords, comma separated, in the spelling the terminal uses.",
        "    pub key: &'static str,",
        "    /// The words the bar shows, when it shows the key at all.",
        "    pub label: &'static str,",
        "    /// Whether the bar lists it: a reader who is typing knows what Backspace does.",
        "    pub show: bool,",
        "}",
        "",
        "pub const SHARED: &[Binding] = &[",
        *[binding(b) for b in keys.SHARED_BINDINGS],
        "];",
        "",
        "pub const COMMAND: &[Binding] = &[",
        *[binding(b) for b in keys.COMMAND_BINDINGS],
        "];",
        "",
        "pub const INPUT: &[Binding] = &[",
        *[binding(b) for b in keys.INPUT_BINDINGS],
        "];",
        "",
        "/// The map's keys: what both modes share, then what only a map can answer.",
        "pub const MAP_KEYS: &[Binding] = &[",
        *[binding(b) for b in keys.BINDINGS],
        "];",
        "",
        "/// What a cell being typed into answers: the shared chords, then the text's own.",
        "pub const INPUT_KEYS: &[Binding] = &[",
        *[binding(b) for b in keys.TABLES["input"]],
        "];",
        "",
        "pub const TABLES: &[(&str, &[Binding])] = &[",
        '    ("command", MAP_KEYS),',
        '    ("input", INPUT_KEYS),',
        "];",
        "",
        "/// The order the config file reads in, and the words that group it: what is reached for most,",
        "/// first. A structure of its own rather than the table's order, because this is how the file",
        "/// reads, while the table carries the comments that belong to the code.",
        "pub const GROUPS: &[(&str, &[(&str, &[&str])])] = &[",
    ]
    for mode, groups in keys.GROUPS.items():
        out.append(f'    ("{mode}", &[')
        for comment, ids in groups:
            out.append(f"        ({text(comment)}, &[{', '.join(text(i) for i in ids)}]),")
        out.append("    ]),")
    out.append("];")
    out.append("")
    path = Path(__file__).resolve().parent.parent / "crates" / "session" / "src" / "keys" / "tables.rs"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"{path.relative_to(path.parents[4])}: {len(keys.SHARED_BINDINGS)} shared, "
          f"{len(keys.COMMAND_BINDINGS)} command, {len(keys.INPUT_BINDINGS)} input")
    return 0


if __name__ == "__main__":
    sys.exit(main())
