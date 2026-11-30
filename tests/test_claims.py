"""Who holds a cell, and the ghosts a crash leaves in the file."""

import os
import socket
from pathlib import Path

from spoider import claims
from spoider.model import MindMap, Node

MINE = f"{socket.gethostname()}:{os.getpid()}:1"


def a_map(tmp_path: Path) -> tuple[Path, MindMap]:
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "alpha")
    path = tmp_path / "map.spoider"
    mm.save(path)
    return path, mm


def test_a_claim_from_this_machine_names_its_pid():
    host, pid = claims.parse(MINE)
    assert host and pid.isdigit()


def test_a_claim_from_another_machine_is_never_dead():
    """Only a reader on that host can say, and guessing would release a cell somebody is typing in."""
    assert claims.dead("elsewhere.example:1:0") is False


def test_a_claim_from_this_process_is_alive():
    assert claims.dead(MINE) is False


def test_a_claim_without_a_pid_is_left_alone():
    assert claims.dead("here-only") is False


def test_holders_names_the_live_ones_and_skips_mine(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    mm.editing = {
        MINE: {"cell": "000000000000", "at": 1},
        "elsewhere.example:1:0": {"cell": alpha.id, "at": 1},
    }

    held = claims.holders(mm, mine=MINE)

    assert held == {alpha.id: "elsewhere.example:1:0"}


def test_pruning_drops_a_dead_instance_and_keeps_the_living(tmp_path: Path, monkeypatch):
    _path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    mm.editing = {
        MINE: {"cell": "000000000000", "at": 1},
        "gone.example:1:0": {"cell": alpha.id, "at": 1},
    }
    monkeypatch.setattr(claims, "dead", lambda by: by.startswith("gone."))

    assert claims.prune(mm) == 1
    assert list(mm.editing) == [MINE]


def test_nothing_to_prune_says_so(tmp_path: Path):
    _path, mm = a_map(tmp_path)
    mm.editing = {MINE: {"cell": "000000000000", "at": 1}}
    assert claims.prune(mm) == 0


def test_a_save_takes_the_claims_of_dead_instances_out(tmp_path):
    """Otherwise a file collects a ghost for every crash, and nothing ever calls it a ghost."""
    import os
    import socket
    import subprocess
    import sys

    from spoider.model import MindMap, Node

    mm = MindMap(Node("root"))
    cell = mm.add_child(mm.root.id, "one")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()

    mm.editing[f"{socket.gethostname()}:{gone.pid}:1"] = {"cell": cell.id, "at": 0}
    mm.editing[f"{socket.gethostname()}:{os.getpid()}:1"] = {"cell": cell.id, "at": 0}

    path = tmp_path / "map.spoider"
    mm.save(path)
    kept = MindMap.load(path).editing

    assert f"{socket.gethostname()}:{gone.pid}:1" not in kept, "the dead claim went with the save"
    assert f"{socket.gethostname()}:{os.getpid()}:1" in kept, "a live one stays where it is"
