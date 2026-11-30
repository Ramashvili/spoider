"""Who has which cell open, as the map file records it.

An instance names itself `host:pid:started`, and its claim says which cell it is typing into. The
claim is advisory: it is how one instance knows to stay out of another's way and how the panel
draws a lock, not a lock at the filesystem's level.

A claim is a heartbeat: it carries a time, its holder rewrites it every `BEAT` seconds while the cell
is open, and one that has been quiet for `LEASE` is nobody's. A claim whose process is gone from this
machine is nobody's at once, since that answer is exact and free. Reading skips the expired ones and
saving drops them, so a file does not collect the ghosts of every crash.
"""

from __future__ import annotations

import os
import socket
import time

from .model import MindMap


def parse(instance: str) -> tuple[str, str]:
    """The host and the pid an instance names, either possibly empty text."""
    host, _, rest = instance.partition(":")
    return host, rest.partition(":")[0]


def dead(by: str) -> bool:
    """Whether this claim comes from a process on this machine that is no longer running.

    A claim from another machine is never dead here: only a reader on that host can say, and
    guessing would release a cell somebody is still typing into.
    """
    host, pid_text = parse(by)
    if host != socket.gethostname() or not pid_text.isdigit():
        return False
    try:
        os.kill(int(pid_text), 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


#: How often a claim is rewritten while its cell is open, and how long one is trusted without a beat.
#:
#: The beat is not a keystroke: the claim lives in the map file, so a write per key would rewrite the
#: document and wake every other instance's watch on every letter typed. Three beats are the lease,
#: which is room for a missed beat and for the ordinary difference between two machines' clocks, and
#: short enough that an editor that died on another host stops holding its cell.
BEAT = 15.0
LEASE = 3 * BEAT


def stale(claim: object, now: float | None = None) -> bool:
    """Whether a claim has been quiet for longer than the lease.

    The stamp is the writer's own clock, so two machines are compared, and the three beats are what
    absorbs the difference between them. A claim with no time in it was never a heartbeat, and is
    nobody's.
    """
    stamp = claim.get("at") if isinstance(claim, dict) else None
    try:
        at = float(stamp)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return True
    return (time.time() if now is None else now) - at > LEASE


def expired(instance: str, claim: object, now: float | None = None) -> bool:
    """Whether a claim is nobody's: its process is gone on this host, or it has gone quiet too long.

    The pid check answers at once for the common crash on this machine, and the lease is the only
    thing that can answer for an instance on another one.
    """
    return dead(instance) or stale(claim, now)


def holders(mm: MindMap, *, mine: str | None = None) -> dict[str, str]:
    """Cell -> instance, for every cell a live instance other than `mine` has open."""
    held: dict[str, str] = {}
    for instance, claim in mm.editing.items():
        if instance == mine or expired(instance, claim):
            continue
        cell = claim.get("cell") if isinstance(claim, dict) else None
        if isinstance(cell, str):
            held[cell] = instance
    return held


def prune(mm: MindMap) -> int:
    """Drop the claims of dead instances from the document, and say how many went.

    Called before a save, so the file is written with the ghosts taken out of it: otherwise a
    map opened after a crash goes on claiming cells for a process that is not there.
    """
    gone = [instance for instance, claim in mm.editing.items() if expired(instance, claim)]
    for instance in gone:
        del mm.editing[instance]
    return len(gone)
