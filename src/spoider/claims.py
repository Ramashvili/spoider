"""Who has which cell open, as a directory of small files beside the map.

An instance names itself `host:pid:started` and keeps one file in the map's lock directory while
it has a cell open, with the cell's id written inside it. Nothing here touches the map: a lock is
a note about who is typing where, and the document is written only when the document changes.

Liveness is asked of the machine that can answer it. On this host the pid and the moment that
process began are compared against the kernel's own record, which is exact and needs no clock at
all. For another host there is nothing to ask, so the file's mtime is refreshed every `BEAT` and a
stamp older than `LEASE` is nobody's. That mtime is written by whoever holds the filesystem, so it
is one clock for every reader of a shared map, and no instance's own clock can lie about it.
"""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from .files import write_atomic

#: How often a lock's time is refreshed, and how long one is trusted without it. Both exist for a
#: reader on another machine: on this host a pid answers at once, so the lease is only ever the
#: verdict for a claim the kernel cannot be asked about.
BEAT = 15.0
LEASE = 3 * BEAT

#: A pid whose process began this much later than the name says is a different process wearing the
#: same number. A recorded start is whole seconds, so a second or two of slack is ordinary; a pid
#: that came round again is minutes to days away. The comparison is one-sided on purpose: a name
#: that puts the start later than the kernel does is merely a name written loosely, and calling it
#: dead would hand a live editor's cell away.
START_SLACK = 5.0


def parse(instance: str) -> tuple[str, str, str]:
    """The host, the pid and the moment it began, as an instance names them, each possibly empty."""
    host, _, rest = instance.partition(":")
    pid, _, started = rest.partition(":")
    return host, pid, started


def directory(path: Path) -> Path:
    """Where a map's locks live: hidden, beside the file it names, one file per instance.

    The real path is what decides, so an instance that opened the map through a link and one that
    opened the file itself meet in the same directory: two names for one map would otherwise have
    two sets of locks and neither would see the other.
    """
    real = Path(os.path.realpath(path))
    return real.parent / f".{real.name}.locks"


def _began_at(pid: int) -> float | None:
    """When a process began, from the kernel's own record, or None where there is none to read.

    The stat line's second field is the command, in brackets and holding spaces of its own, so the
    fields are counted from the last bracket. Field 22 is that process's start in ticks since boot
    and `/proc/stat`'s `btime` is the epoch the boot began, which together give an epoch no user
    clock can move.
    """
    try:
        line = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        ticks = float(line.rsplit(")", 1)[1].split()[19])
        for row in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
            if row.startswith("btime "):
                return float(row.split()[1]) + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None
    return None


def dead(by: str) -> bool:
    """Whether this lock comes from a process on this machine that is no longer that process.

    A lock from another machine is never dead here: only a reader on that host can ask, and
    guessing would release a cell somebody is still typing into. A pid that a newer process has
    taken is the reason the moment it began travels in the name: the pid alone would look alive.
    """
    host, pid_text, started = parse(by)
    if host != socket.gethostname() or not pid_text.isdigit():
        return False
    pid = int(pid_text)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    began = _began_at(pid)
    if began is None or not started.isdigit():
        return False
    return began - int(started) > START_SLACK


def stale(stamp: float, now: float | None = None) -> bool:
    """Whether a lock's time is further than the lease from now, in either direction.

    Both directions matter: a stamp in the future is a timer running ahead of this reader, and
    treating it as fresh would let one crashed editor hold a cell for as long as its clock is off.
    """
    return abs((time.time() if now is None else now) - stamp) > LEASE


def expired(instance: str, stamp: float, now: float | None = None) -> bool:
    """Whether a lock is nobody's, judged by whoever can actually answer for it.

    On this host the kernel answers exactly, so a pid that is still running is a live editor even
    if its event loop has not run for a minute, which is what a suspended process looks like; the
    lease would otherwise take a cell away from somebody who is coming back. On another host there
    is nobody to ask, so the file's own time is the whole verdict.
    """
    if parse(instance)[0] == socket.gethostname():
        return dead(instance)
    return stale(stamp, now)


def held(path: Path, *, now: float | None = None) -> dict[str, str]:
    """Instance -> cell, for every lock still held, removing the expired ones as they are found.

    The sweep belongs to reading on purpose: a file left by a crash is the only thing that would
    make this directory grow, and a reader is already looking at the directory.
    """
    found: dict[str, str] = {}
    swept = False
    for entry, stamp, cell in _entries(path):
        if expired(entry.name, stamp, now):
            try:
                entry.unlink(missing_ok=True)
                swept = True
            except OSError:
                # a directory this reader may look into but not write in: the lock stays, which is
                # the safe way round, and nothing here is worth taking the editor down for
                pass
            continue
        if cell:
            found[entry.name] = cell
    if swept:
        _tidy(path)
    return found


def holders(path: Path, *, mine: str | None = None, now: float | None = None) -> dict[str, str]:
    """Cell -> instance, for every cell a live instance other than `mine` has open."""
    flipped: dict[str, str] = {}
    for instance, cell in held(path, now=now).items():
        if instance != mine:
            flipped[cell] = instance
    return flipped


def _entries(path: Path) -> list[tuple[Path, float, str]]:
    """Every lock file in the directory, with its time and what it says, and no half-written ones."""
    try:
        listing = list(directory(path).iterdir())
    except OSError:
        return []
    found: list[tuple[Path, float, str]] = []
    now = time.time()
    for entry in listing:
        try:
            stamp = entry.stat().st_mtime
            if entry.name.startswith("."):
                # a write on its way in, under its temporary name; one that has sat there longer
                # than a lease is the leavings of a crash in the middle of `write_atomic`
                if now - stamp > LEASE:
                    entry.unlink(missing_ok=True)
                continue
            found.append((entry, stamp, entry.read_text(encoding="utf-8").strip()))
        except OSError:
            continue
    return found


def _tidy(path: Path) -> None:
    """Take the directory away when the sweep left nothing in it. A peer still in there says no."""
    try:
        directory(path).rmdir()
    except OSError:
        pass


def write(path: Path, instance: str, cell: str) -> None:
    """Say that this instance has this cell open, creating the directory when it is not there."""
    where = directory(path)
    where.mkdir(parents=True, exist_ok=True)
    write_atomic(where / instance, cell + "\n")


def beat(path: Path, instance: str, cell: str) -> None:
    """Refresh this instance's lock: its time, or the whole file when it has gone missing."""
    try:
        os.utime(directory(path) / instance)
    except OSError:
        write(path, instance, cell)


def release(path: Path, instance: str) -> None:
    """Take this instance's lock out, and the directory with it when it was the last one."""
    where = directory(path)
    try:
        (where / instance).unlink(missing_ok=True)
        where.rmdir()
    except OSError:
        pass  # another instance is still in there, or there is nothing left to remove


def sweep(path: Path) -> int:
    """Remove every expired lock and say how many went, which a map's first reader does."""
    before = {entry.name for entry, _stamp, _cell in _entries(path)}
    held(path)
    after = {entry.name for entry, _stamp, _cell in _entries(path)}
    return len(before - after)


def began_at(pid: int) -> float | None:
    """When a process began, from the kernel's own record: the name's third field, clock-free.

    A reader decides liveness by comparing this with what an instance calls itself, so an instance
    that takes its name from here cannot be undone by a clock that steps backwards under it.
    """
    return _began_at(pid)
