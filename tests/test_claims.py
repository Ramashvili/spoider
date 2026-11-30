"""Who holds a cell: the directory beside the map, and the ghosts a crash leaves in it."""

import json
import os
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

from spoider import claims
from spoider.model import MindMap, Node

MINE = f"{socket.gethostname()}:{os.getpid()}:{int(time.time())}"


def a_map(tmp_path: Path) -> tuple[Path, MindMap]:
    mm = MindMap(Node("root"))
    mm.add_child(mm.root.id, "alpha")
    path = tmp_path / "map.spoider"
    mm.save(path)
    return path, mm


def a_dead_pid() -> int:
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    return gone.pid


def test_a_claim_names_its_host_its_pid_and_when_it_began():
    host, pid, started = claims.parse(MINE)
    assert host == socket.gethostname()
    assert pid.isdigit() and started.isdigit()


def test_a_lock_from_another_machine_is_never_dead():
    """Only a reader on that host can ask, and guessing would release a cell somebody is typing in."""
    assert claims.dead("elsewhere.example:1:0") is False


def test_a_lock_from_this_process_is_alive():
    assert claims.dead(MINE) is False


def test_a_lock_without_a_pid_is_left_alone():
    assert claims.dead("here-only") is False


def test_a_pid_a_newer_process_has_taken_is_not_ours(tmp_path: Path):
    """The pid alone would look alive, which is why the moment it began travels in the name."""
    reused = f"{socket.gethostname()}:{os.getpid()}:1"
    assert claims.dead(reused) is True, "this pid began long after second one"


def test_the_directory_sits_beside_the_map_and_is_hidden(tmp_path: Path):
    path, _mm = a_map(tmp_path)
    where = claims.directory(path)
    assert where.parent == path.parent
    assert where.name == f".{path.name}.locks"


def test_writing_a_lock_puts_the_cell_in_a_file_of_its_own(tmp_path: Path):
    path, mm = a_map(tmp_path)
    cell = mm.root.children[0].id

    claims.write(path, MINE, cell)

    assert (claims.directory(path) / MINE).read_text().strip() == cell
    assert claims.held(path) == {MINE: cell}
    assert "editing" not in path.read_text(), "the map itself is not touched"


def test_holder_flips_the_reading_and_leaves_out_mine(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    claims.write(path, MINE, "000000000000")
    claims.write(path, "elsewhere.example:1:0", alpha.id)

    assert claims.holders(path, mine=MINE) == {alpha.id: "elsewhere.example:1:0"}


def test_a_lock_whose_process_is_gone_is_taken_out_as_it_is_read(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    gone = a_dead_pid()
    claims.write(path, f"{socket.gethostname()}:{gone}:1", alpha.id)
    claims.write(path, MINE, "000000000000")

    assert claims.held(path) == {MINE: "000000000000"}
    assert not (claims.directory(path) / f"{socket.gethostname()}:{gone}:1").exists()


def test_a_lock_from_another_machine_lives_out_its_lease(tmp_path: Path):
    """The mtime is the reader's clock as much as the writer's, so the lease is the whole verdict."""
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    elsewhere = "elsewhere.example:1:0"
    claims.write(path, elsewhere, alpha.id)
    entry = claims.directory(path) / elsewhere

    now = time.time()
    assert claims.held(path, now=now) == {elsewhere: alpha.id}

    old = now - claims.LEASE - 1
    os.utime(entry, (old, old))
    assert claims.held(path, now=now) == {}
    assert not entry.exists(), "and it is cleared away, not just ignored"


def test_a_beat_moves_the_time_without_rewriting_the_file(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    claims.write(path, MINE, alpha.id)
    entry = claims.directory(path) / MINE
    old = time.time() - claims.LEASE - 1
    os.utime(entry, (old, old))

    claims.beat(path, MINE, alpha.id)

    assert entry.stat().st_mtime > old + claims.LEASE
    assert entry.read_text().strip() == alpha.id


def test_a_beat_puts_the_file_back_when_it_has_gone(tmp_path: Path):
    path, mm = a_map(tmp_path)
    alpha = mm.root.children[0]
    claims.write(path, MINE, alpha.id)
    (claims.directory(path) / MINE).unlink()

    claims.beat(path, MINE, alpha.id)

    assert claims.held(path) == {MINE: alpha.id}


def test_release_takes_the_last_lock_and_the_directory_with_it(tmp_path: Path):
    path, mm = a_map(tmp_path)
    claims.write(path, MINE, mm.root.children[0].id)

    claims.release(path, MINE)

    assert not claims.directory(path).exists()
    assert claims.held(path) == {}


def test_release_leaves_the_directory_when_a_peer_is_still_in_it(tmp_path: Path):
    path, mm = a_map(tmp_path)
    claims.write(path, MINE, mm.root.children[0].id)
    claims.write(path, "elsewhere.example:1:0", "000000000000")

    claims.release(path, MINE)

    assert claims.held(path) == {"elsewhere.example:1:0": "000000000000"}


def test_a_sweep_says_how_many_locks_it_cleared(tmp_path: Path):
    path, mm = a_map(tmp_path)
    claims.write(path, MINE, mm.root.children[0].id)
    claims.write(path, f"{socket.gethostname()}:{a_dead_pid()}:1", "000000000000")

    assert claims.sweep(path) == 1
    assert claims.sweep(path) == 0


def test_a_map_with_no_lock_directory_reads_as_nobody_holding_anything(tmp_path: Path):
    path, _mm = a_map(tmp_path)
    assert claims.held(path) == {}
    assert claims.holders(path) == {}
    assert claims.sweep(path) == 0


def test_a_map_written_by_an_older_build_loses_its_claims_and_keeps_its_cells(tmp_path: Path):
    """`editing` was a key in the map once: reading it is not an error, and a save drops it."""
    path, mm = a_map(tmp_path)
    data = json.loads(path.read_text())
    data["editing"] = {"elsewhere.example:1:0": {"cell": mm.root.children[0].id, "at": 1}}
    path.write_text(json.dumps(data))

    loaded = MindMap.load(path)
    assert loaded.root.children[0].text == "alpha", "the cells are all there"
    assert not hasattr(loaded, "editing")

    loaded.save(path)
    assert "editing" not in json.loads(path.read_text())


def test_a_link_and_the_file_it_names_share_their_locks(tmp_path: Path):
    """Two names for one map are one map: a lock written through the link is read at the file."""
    path, mm = a_map(tmp_path)
    link = tmp_path / "shortcut.spoider"
    link.symlink_to(path)

    claims.write(link, MINE, mm.root.children[0].id)

    assert claims.held(path) == {MINE: mm.root.children[0].id}
    assert not (tmp_path / f".{link.name}.locks").exists()


def test_a_lock_on_this_machine_is_judged_by_its_process_and_nothing_else(tmp_path: Path):
    """A suspended editor is still an editor: its event loop stops, its process does not."""
    path, mm = a_map(tmp_path)
    cell = mm.root.children[0].id
    claims.write(path, MINE, cell)
    entry = claims.directory(path) / MINE
    old = time.time() - claims.LEASE - 60
    os.utime(entry, (old, old))

    assert claims.held(path) == {MINE: cell}, "the pid is running, so the cell is theirs"
    assert entry.exists()


def test_a_lock_from_another_machine_whose_time_runs_ahead_is_nobody_s(tmp_path: Path):
    """The mtime can be ahead of this reader too, and a stamp from the future never goes quiet."""
    path, mm = a_map(tmp_path)
    cell = mm.root.children[0].id
    elsewhere = "elsewhere.example:1:0"
    claims.write(path, elsewhere, cell)
    entry = claims.directory(path) / elsewhere
    ahead = time.time() + claims.LEASE + 60
    os.utime(entry, (ahead, ahead))

    assert claims.held(path) == {}
    assert not entry.exists()


def test_a_directory_that_cannot_be_written_degrades_to_no_locks(tmp_path: Path):
    """A read-only lock directory is a directory this reader cannot tidy, not a crash."""
    path, mm = a_map(tmp_path)
    cell = mm.root.children[0].id
    claims.write(path, "elsewhere.example:1:0", cell)
    entry = claims.directory(path) / "elsewhere.example:1:0"
    old = time.time() - claims.LEASE - 5
    os.utime(entry, (old, old))
    where = claims.directory(path)
    os.chmod(where, stat.S_IRUSR | stat.S_IXUSR)
    try:
        assert claims.held(path) == {}, "the lock is nobody's, though it cannot be removed"
        assert claims.sweep(path) == 0
        assert entry.exists(), "left where it is, since this reader may not remove it"
    finally:
        os.chmod(where, stat.S_IRWXU)


def test_a_sweep_that_clears_the_last_lock_takes_the_directory_too(tmp_path: Path):
    path, mm = a_map(tmp_path)
    claims.write(path, f"{socket.gethostname()}:{a_dead_pid()}:1", mm.root.children[0].id)

    assert claims.sweep(path) == 1
    assert not claims.directory(path).exists()


def test_leavings_of_an_interrupted_write_are_cleared_once_they_are_old(tmp_path: Path):
    """`write_atomic` cleans up after itself, but a process killed mid-write cannot."""
    path, mm = a_map(tmp_path)
    claims.write(path, MINE, mm.root.children[0].id)
    leavings = claims.directory(path) / f".{MINE}.abcd1234.tmp"
    leavings.write_text("half a cell id")
    old = time.time() - claims.LEASE - 5
    os.utime(leavings, (old, old))

    claims.held(path)

    assert not leavings.exists()
