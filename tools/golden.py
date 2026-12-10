"""Write what the current implementation makes of every corpus map.

  python3 tools/golden.py

Two kinds of golden, per fixture:

  layout.json      the geometry table, from `spoider.layout.compute` — one row per box in
                   document order, which is what the Rust layout has to answer exactly
  markdown.md      the four exports, produced by the real command line and its real defaults,
  text.txt         so the golden is what a user gets rather than what an internal function
  mermaid.mmd      happens to return
  svg.svg          (skipped for `deep` and `large`, where it is megabytes for no extra proof)

Regenerated only when the Python implementation changes on purpose; a difference in a golden is
then a reviewed commit, not a surprise in CI.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAPS = ROOT / "tests" / "corpus" / "maps"
GOLDEN = ROOT / "tests" / "corpus" / "golden"

#: The picture of these is enormous and proves nothing the text exports do not.
NO_SVG = {"deep", "large", "notes"}


def geometry(path: Path) -> dict:
    """The boxes the layout places, in document order, with the picture they fit in."""
    from spoider.layout import compute
    from spoider.model import MindMap

    document = MindMap.load(path)
    layout = compute(document.root, document.spacing, document.layout)
    boxes = []
    for node in document.root.walk():
        box = layout.box(node.id)
        if box is None:
            continue  # a folded cell's children are not drawn, and have no box
        boxes.append({
            "id": box.node.id,
            "x": box.x,
            "y": box.y,
            "w": box.w,
            "h": box.h,
            "depth": box.depth,
            "side": box.side,
            "flow": box.flow,
        })
    return {
        "layout": document.layout,
        "spacing": document.spacing,
        "colours": document.colours,
        "walls": layout.walls,
        "picture": {"width": layout.width, "height": layout.height},
        "boxes": boxes,
    }


#: The face travels inside every picture as base64, half a megabyte of it, and it is the same file
#: in all nineteen goldens. It is replaced by its own digest, so a font change is caught in one
#: line instead of stored twenty times.
FACE = re.compile(r"base64,[A-Za-z0-9+/=]+")


def normalised_svg(text: str) -> str:
    def digest(match: re.Match[str]) -> str:
        blob = match.group(0)[len("base64,"):]
        return f"base64,<sha256:{hashlib.sha256(blob.encode()).hexdigest()}>"

    return FACE.sub(digest, text)


def export(path: Path, form: str, target: Path) -> None:
    command = ["uv", "run", "spoider", str(path), "--export", form, "-o", str(target), "--force"]
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"{form} failed for {path.name}: {done.stderr.strip() or done.stdout.strip()}")


def main() -> int:
    names = sorted(path.stem for path in MAPS.glob("*.spoider"))
    if not names:
        raise SystemExit("no maps: run tools/corpus.py first")
    for name in names:
        source = MAPS / f"{name}.spoider"
        out = GOLDEN / name
        out.mkdir(parents=True, exist_ok=True)
        (out / "layout.json").write_text(
            json.dumps(geometry(source), indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        export(source, "markdown", out / "markdown.md")
        export(source, "text", out / "text.txt")
        export(source, "mermaid", out / "mermaid.mmd")
        if name not in NO_SVG:
            export(source, "svg", out / "svg.svg")
            picture = out / "svg.svg"
            picture.write_text(normalised_svg(picture.read_text(encoding="utf-8")), encoding="utf-8")
        sizes = ", ".join(f"{file.name} {file.stat().st_size}" for file in sorted(out.iterdir()))
        print(f"{name:20s} {sizes}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
