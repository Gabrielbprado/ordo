"""Keeping what ordo remembers readable only by its owner.

The journal holds file names, folders and the reason behind each decision.  On
a computer with several accounts, the usual umask of 022 would let every one of
them read it.  So the permissions are set here rather than left to the umask,
and corrected on the way in, which is what brings an older installation up to
date without anyone having to run anything.

**Only what is ordo's is touched.**  The files are always ordo's.  The folder
is when ordo creates it, or when it is the default one, whose name is ordo's
own.  A folder that already existed and that the person pointed ordo at may be
shared on purpose, so it keeps the permissions it has.

Tightening never fails a command.  A filesystem without permissions, or a file
that belongs to someone else, is no reason to refuse to open the journal.
"""

from __future__ import annotations

import os
import stat
from contextlib import suppress
from pathlib import Path

from ordo.config.defaults import default_state_dir

__all__ = ["prepare_database", "prepare_state_dir"]

_PRIVATE_DIR = 0o700
_PRIVATE_FILE = 0o600
_EVERYONE_ELSE = 0o077

#: What SQLite keeps next to a database in WAL mode.  Both hold its content.
_SIDECARS = ("-wal", "-shm")


def prepare_state_dir(directory: Path) -> None:
    """Create `directory` if it is missing, private to its owner."""
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        directory.mkdir(mode=_PRIVATE_DIR)
    except FileExistsError:
        if not directory.is_dir():
            raise
        # A link at the default place leads to a folder the person chose.
        if directory.absolute() == default_state_dir().absolute() and not directory.is_symlink():
            _drop_everyone_else(directory)
    else:
        with suppress(OSError):
            directory.chmod(_PRIVATE_DIR)  # a strict umask can take the owner's bits


def prepare_database(path: Path) -> None:
    """Make sure the database at `path` is private before SQLite opens it.

    SQLite gives the write-ahead log and the shared memory file the mode of the
    database, so a private database is enough for the ones still to come.

    An existing database is changed by name and never opened here: closing any
    descriptor of a file drops the locks this process holds on it, and another
    connection may be relying on them.
    """
    # SQLite follows a link and keeps the other two next to what it leads to.
    database = os.path.realpath(path)
    try:
        fd = os.open(database, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, _PRIVATE_FILE)
    except FileExistsError:
        for name in (database, *(database + suffix for suffix in _SIDECARS)):
            if Path(name).is_file():
                _drop_everyone_else(Path(name))
    except OSError:
        return  # SQLite is about to hit the same thing, and says it better
    else:
        with suppress(OSError):
            os.fchmod(fd, _PRIVATE_FILE)
        os.close(fd)


def _drop_everyone_else(path: Path) -> None:
    """Take the group's and the others' access away, and leave the owner's."""
    with suppress(OSError):
        mode = stat.S_IMODE(path.stat().st_mode)
        if mode & _EVERYONE_ELSE:
            path.chmod(mode & ~_EVERYONE_ELSE)
