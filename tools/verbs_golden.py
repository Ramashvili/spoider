"""The three edits a script makes without opening the editor, as the old program answers them.

Each case runs the real command line on a copy of the map: what it prints, what it exits with, and
the file it leaves behind. `--set-id` is given in every case where a cell is made, so the answer does
not depend on a random id.

    python tools/verbs_golden.py            # write tests/corpus/golden/verbs.json
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

MAPS = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "maps"
OUT = Path(__file__).resolve().parent.parent / "tests" / "corpus" / "golden" / "verbs.json"

CASES: list[list[str]] = [
    ["--add-child-to", "1", "--set-id", "a1", "--text", "hello", "--mark", "📌", "--collapsed", "true"],
    ["--add-to-cut-stack", "--set-id", "b2", "--text", "parked", "--justify", "20"],
    ["--edit", "1", "--text", "changed", "--mark", "", "--collapsed", "false", "--justify", "30"],
    ["--edit", "s1", "--text", "stacky"],
    ["--add-child-to", "0", "--set-id", "c3", "--collapsed", "yes"],
    ["--edit", "99", "--text", "x"],
    ["--edit", "1", "--justify", "5"],
    ["--edit", "0", "--text", ""],
    ["--add-child-to", "s1.1", "--set-id", "d4", "--text", "deep in a cut"],
]


def main() -> None:
    goldens: dict[str, list[dict[str, object]]] = {}
    for map_path in sorted(MAPS.glob("*.spoider")):
        answers = []
        for case in CASES:
            work = Path(tempfile.mkdtemp()) / "map.spoider"
            work.write_bytes(map_path.read_bytes())
            run = subprocess.run(
                ["spoider", str(work), *case],
                capture_output=True,
                text=True,
                check=False,
            )
            answers.append(
                {
                    "argv": case,
                    "out": run.stdout,
                    "code": run.returncode,
                    "file": work.read_text(encoding="utf-8"),
                }
            )
        goldens[map_path.stem] = answers
        print(f"{map_path.stem}: {len(answers)} cases")
    OUT.write_text(json.dumps(goldens, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(OUT.relative_to(OUT.parent.parent.parent.parent))


if __name__ == "__main__":
    main()
