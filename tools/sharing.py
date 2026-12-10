#!/usr/bin/env python3
"""Two instances on one map, driven the same way through both programs.

The milestones asks for behaviour that matches the reference, and a lock is behaviour you cannot see
in a golden: it is a file that appears, a glyph that blinks, and a sentence in the bar. So this drives
the same keys at the same moments through the old program and the new one and compares what came out:
the map on disk, the lock directory at each checkpoint, and the words on the screen.

    python3 tools/sharing.py py     # run the reference
    python3 tools/sharing.py rs     # run this build
    python3 tools/sharing.py        # run both and compare

Nothing here is committed as a golden: a lock carries a host, a pid and a clock, so the files cannot
be compared byte for byte. What is compared is the shape of them, the map, and the sentence.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUST = ROOT / "target/release/spoider"
CHECK = Path("/tmp/sharing-check")
COLUMNS, ROWS = 100, 26


def program(name: str) -> list[str]:
    if name == "py":
        return ["uv", "run", "spoider"]
    return [str(RUST)]


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], capture_output=True, text=True).stdout


def start(session: str, name: str, map_path: Path, config: Path) -> None:
    tmux("kill-session", "-t", session)
    command = " ".join(program(name)) + f" {map_path}"
    tmux(
        "new-session",
        "-d",
        "-s",
        session,
        "-x",
        str(COLUMNS),
        "-y",
        str(ROWS),
        f"cd {ROOT} && XDG_CONFIG_HOME={config} {command}",
    )
    time.sleep(3.0)


def press(session: str, *keys: str) -> None:
    for key in keys:
        tmux("send-keys", "-t", session, key)
        time.sleep(0.25)


def type_text(session: str, text: str) -> None:
    tmux("send-keys", "-t", session, "-l", text)
    time.sleep(0.2)


def screen(session: str) -> list[str]:
    return tmux("capture-pane", "-p", "-t", session).splitlines()


def locks(map_path: Path) -> list[str]:
    where = map_path.parent / f".{map_path.name}.locks"
    if not where.exists():
        return []
    out = []
    for entry in sorted(where.iterdir()):
        try:
            out.append(f"{entry.name.split(':')[0]}:cell={entry.read_text().strip()[:4]}")
        except OSError:
            out.append(entry.name)
    return out


def stem(line: str) -> str:
    """A lock's name without the clock: host and a pid that says nothing about the run."""
    return re.sub(r":\d+:\d+$", "", line)


def run(name: str) -> dict:
    shutil.rmtree(CHECK / name, ignore_errors=True)
    work = CHECK / name
    work.mkdir(parents=True)
    config = work / "config"
    config.mkdir()
    (config / "spoider").mkdir()
    # a settings file of this program's own build, so nothing asks about migrating it
    stamp = "0.7.1" if name == "py" else "1.0.0"
    (config / "spoider" / "spoider.conf").write_text(
        f"created_by = {stamp}\ndesktop_asked = true\nhot_reload = true\n"
    )

    map_path = work / "map.spoider"
    shutil.copy(ROOT / "tests/corpus/maps/notes.spoider", map_path)
    before = json.loads(map_path.read_text())
    cell = before["root"]["children"][0]["id"]

    seen: dict = {"program": name, "cells": cell}

    start("a", name, map_path, config)
    press("a", "e")
    seen["a_locks_while_editing"] = locks(map_path)
    seen["a_screen_editing"] = [line for line in screen("a") if "write" in line or "cancel" in line]

    start("b", name, map_path, config)
    seen["b_sees_lock"] = any("🔒" in line for line in screen("b"))
    press("b", "e")
    seen["b_refusal"] = [line for line in screen("b") if "press again" in line]

    press("a", "Escape")
    time.sleep(0.6)
    seen["locks_after_escape"] = locks(map_path)

    start("a2", name, map_path, config)
    start("b2", name, map_path, config)
    press("b2", "e")
    type_text("b2", "beta, from b")
    press("b2", "Enter")
    time.sleep(1.6)
    seen["a2_followed"] = any("beta, from b" in line for line in screen("a2"))
    seen["a2_notice"] = [line for line in screen("a2") if "reloaded" in line or "merged" in line]

    for session in ("a", "b", "a2", "b2"):
        tmux("kill-session", "-t", session)
    time.sleep(0.3)

    after = json.loads(map_path.read_text())
    seen["map"] = [
        child.get("text") for child in after["root"]["children"]
    ]
    seen["locks_at_end"] = locks(map_path)
    seen["lock_dir_left"] = (map_path.parent / f".{map_path.name}.locks").exists()
    return seen


def fresh(name: str, tag: str) -> tuple[Path, Path]:
    """A map and a config of its own, so the two scenarios do not see each other's locks."""
    work = CHECK / name / tag
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    config = work / "config" / "spoider"
    config.mkdir(parents=True)
    stamp = "0.7.1" if name == "py" else "1.0.0"
    (config / "spoider.conf").write_text(
        f"created_by = {stamp}\ndesktop_asked = true\nhot_reload = true\n"
    )
    map_path = work / "map.spoider"
    shutil.copy(ROOT / "tests/corpus/maps/notes.spoider", map_path)
    return map_path, work / "config"


def children(map_path: Path) -> list[str]:
    return [child.get("text") for child in json.loads(map_path.read_text())["root"]["children"]]


def scenario_merge(name: str) -> dict:
    """Both sides changed the map while the other was writing: nothing is lost."""
    map_path, config = fresh(name, "merge")
    start("m1", name, map_path, config)
    start("m2", name, map_path, config)
    # one opens a cell and holds it, so its buffer stops following the file
    press("m1", "Down", "e")
    # the other renames a different cell, which writes the file under the first one
    press("m2", "e")
    type_text("m2", " (from b)")
    press("m2", "Enter")
    time.sleep(0.8)
    # and the first one commits what it has, on top of a file that moved
    type_text("m1", " (from a)")
    press("m1", "Enter")
    time.sleep(1.6)
    out = {
        "children": children(map_path),
        "m1_notice": [line for line in screen("m1") if "merged" in line or "reloaded" in line],
        "m2_followed": any("from a" in line for line in screen("m2")),
    }
    tmux("kill-session", "-t", "m1")
    tmux("kill-session", "-t", "m2")
    time.sleep(0.3)
    return out


def scenario_conflict(name: str) -> dict:
    """Both sides changed the same cell: ours is kept, and the bar says so."""
    map_path, config = fresh(name, "conflict")
    start("c1", name, map_path, config)
    start("c2", name, map_path, config)
    press("c1", "e")
    # the second press within five seconds takes the claim over
    press("c2", "e")
    time.sleep(0.3)
    press("c2", "e")
    type_text("c2", " (b took it)")
    press("c2", "Enter")
    time.sleep(0.8)
    type_text("c1", " (a kept it)")
    press("c1", "Enter")
    time.sleep(1.6)
    out = {
        "children": children(map_path),
        "c1_notice": [
            line
            for line in screen("c1")
            if "both sides" in line or "merged" in line or "reloaded" in line
        ],
        "c2_reloaded": any("(a kept it)" in line for line in screen("c2")),
    }
    tmux("kill-session", "-t", "c1")
    tmux("kill-session", "-t", "c2")
    time.sleep(0.3)
    return out


def scenario_lock_glyph(name: str) -> dict:
    """A cell another instance has open wears a lock, and the lock blinks."""
    map_path, config = fresh(name, "glyph")
    start("g1", name, map_path, config)
    press("g1", "e")
    start("g2", name, map_path, config)
    time.sleep(1.2)
    frames = []
    for _ in range(6):
        frames.append(any("🔒" in line for line in screen("g2")))
        time.sleep(0.25)
    tmux("kill-session", "-t", "g1")
    tmux("kill-session", "-t", "g2")
    time.sleep(0.3)
    return {"lit_in_some_frame": any(frames), "frames": frames}


def main() -> int:
    wanted = sys.argv[1:] or ["py", "rs"]
    results = {}
    for name in wanted:
        results[name] = run(name)
        print(f"--- {name}")
        print(json.dumps(results[name], indent=2, ensure_ascii=False))
    extra = {"merge": {}, "conflict": {}, "glyph": {}}
    for name in wanted:
        extra["merge"][name] = scenario_merge(name)
        extra["conflict"][name] = scenario_conflict(name)
        extra["glyph"][name] = scenario_lock_glyph(name)
        print(f"--- {name} sharing")
        print(json.dumps(extra, indent=2, ensure_ascii=False)[:1200])
    if len(results) == 2:
        for what in ("merge", "conflict", "glyph"):
            py, rs = extra[what]["py"], extra[what]["rs"]
            if what == "glyph":
                # the blink's phase depends on when the frames are taken, so only its presence counts
                py = {"lit_in_some_frame": py.get("lit_in_some_frame")}
                rs = {"lit_in_some_frame": rs.get("lit_in_some_frame")}
            if py == rs:
                print(f"--- {what}: same in both")
            else:
                print(f"--- DIFFERS {what}:\n  py: {py!r}\n  rs: {rs!r}")
    if len(results) == 2:
        py, rs = results["py"], results["rs"]
        same = []
        differ = []
        for key in py:
            if key == "program":
                continue
            a, b = py.get(key), rs.get(key)
            # a lock's name carries a pid and a clock, which differ between two runs by nature
            if key.startswith("lock") or key == "a_locks_while_editing":
                a = [stem(line) for line in a] if isinstance(a, list) else a
                b = [stem(line) for line in b] if isinstance(b, list) else b
            if a == b:
                same.append(key)
            else:
                differ.append(f"{key}:\n  py: {a!r}\n  rs: {b!r}")
        print(f"--- same in both: {len(same)}")
        for line in differ:
            print(f"--- DIFFERS {line}")
        return 1 if differ else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
