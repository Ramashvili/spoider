"""Write the properties box the reference draws, for a fixture, as data rather than as lines.

The box is the one piece of chrome no screen golden reaches: it floats over the map and is closed by
the same key that opens it, so a sweep sees it for a moment at one width. This writes the sections
themselves — titles and (label, value) rows — so a red comparison names the row that moved. The one
volatile value, the time the file was written, is normalised on both sides.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, "src")

from spoider import properties  # noqa: E402
from spoider.model import MindMap  # noqa: E402

TARGET = Path("tests/corpus/golden/box.json")
FIXTURE = Path("tests/corpus/maps/notes.spoider")
WHEN = re.compile(r"written \d{4}-\d\d-\d\d \d\d:\d\d")


def normalised(value: str) -> str:
    return WHEN.sub("written <when>", value)


def main() -> None:
    map_ = MindMap.load(FIXTURE)
    sections = properties.sections(
        map_,
        FIXTURE,
        map_.cursor or map_.root.id,
        1,
        None,
        dirty=False,
        autosave=False,
        hot_reload=False,
        place="main pane",
    )
    box = [
        [
            title,
            [
                [label, normalised(value).replace(str(FIXTURE), "<fixture>")]
                for label, value in rows
            ],
        ]
        for title, rows in sections
    ]
    TARGET.write_text(json.dumps(box, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {TARGET} ({sum(len(rows) for _, rows in box)} rows)")


if __name__ == "__main__":
    main()
