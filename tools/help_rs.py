"""Write the help page's data into Rust: the rows, the legend, and the widths it is laid out with.

The page is a list of decisions, not code, and a second copy typed by hand is a second source of
truth with a typo in it. Run this when the Python page changes; `crates/tui/src/help.rs` reads the
table it writes.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, "src")

from spoider import screens  # noqa: E402

TARGET = Path("crates/tui/src/help_data.rs")


def rust_text(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def main() -> None:
    lines: list[str] = [
        "//! The help page's rows, generated from the Python implementation.",
        "//!",
        "//! Do not edit by hand: run `python3 tools/help_rs.py`. The page is a list of decisions, and",
        "//! a second copy typed by hand is a second source of truth with a typo in it.",
        "",
        "/// One row of the page: the actions it lists, and the words beside them.",
        "pub type Row = (&'static [&'static str], &'static str);",
        "",
        "/// One section: its heading, which may be empty, and its rows.",
        "pub type Section = (&'static str, &'static [Row]);",
        "",
        "pub const HELP: &[Section] = &[",
    ]
    for heading, rows in screens.HELP:
        lines.append(f"    ({rust_text(heading)}, &[")
        for actions, explanation in rows:
            if isinstance(actions, screens.Literal):
                # the editor's own keys, which have no binding id
                caps = actions.keys
                lines.append(f"        (&[{rust_text(caps)}], {rust_text(explanation)}),")
            else:
                ids = ", ".join(rust_text(action) for action in actions)
                lines.append(f"        (&[{ids}], {rust_text(explanation)}),")
        lines.append("    ]),")
    lines.append("];")
    lines.append("")
    lines.append(f"pub const LEGEND: &str = {rust_text(screens.LEGEND)};")
    lines.append("")
    lines.append(f"pub const NARROWEST_DESCRIPTION: usize = {screens.NARROWEST_DESCRIPTION};")
    lines.append(f"pub const KEY_COLUMN_SHARE: usize = {screens.KEY_COLUMN_SHARE};")
    lines.append(f"pub const KEY_COLUMN_FLOOR: usize = {screens.KEY_COLUMN_FLOOR};")
    lines.append(f"pub const WIDEST_PARAGRAPH: usize = {screens.WIDEST_PARAGRAPH};")
    lines.append("")
    TARGET.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {TARGET} ({len(screens.HELP)} sections)")


if __name__ == "__main__":
    main()
