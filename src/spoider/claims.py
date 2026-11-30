"""Who has which cell open, as the map file records it.

An instance names itself `host:pid:started`, and its claim says which cell it is typing into. The
claim is advisory: it is how one instance knows to stay out of another's way and how the panel
draws a lock, not a lock at the filesystem's level.

A claim left behind by a process on this machine that is no longer running is nobody's. Reading
skips those, and saving drops them, so a file does not collect the ghosts of every crash.
"""

from __future__ import annotations

import os
import socket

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


def holders(mm: MindMap, *, mine: str | None = None) -> dict[str, str]:
    """Cell -> instance, for every cell a live instance other than `mine` has open."""
    held: dict[str, str] = {}
    for instance, claim in mm.editing.items():
        if instance == mine or dead(instance):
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
    gone = [instance for instance in mm.editing if dead(instance)]
    for instance in gone:
        del mm.editing[instance]
    return len(gone)
