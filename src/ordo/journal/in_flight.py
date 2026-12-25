"""Telling a move that is being made right now from one that was interrupted.

Both are `pending` in the journal.  The difference is whether a process is
still behind the row, and the kernel knows: whoever carries out an operation
holds a lock for as long as it takes, and the kernel drops the lock when the
process ends, however it ends.  So nothing has to be cleaned up after a crash,
and there is no process id to be mistaken for another program's later.

Each operation is one byte of a file kept next to the journal, at the offset of
its id.  Nothing is ever written to that file.  A row from a version that took
no lock is simply one nobody holds.

These are the locks SQLite uses on the journal itself, so they work wherever
the journal does.  They belong to the process, not to the descriptor: they
never get in the way of the process that holds them, and closing *any*
descriptor of the file drops them all.  Keep one `Journal` per process while
operations are being carried out.
"""

from __future__ import annotations

import errno
import fcntl
import os
from contextlib import suppress
from pathlib import Path

from ordo.errors import JournalError

__all__ = ["OperationLocks"]


class OperationLocks:
    """The operations this process is working on, as other processes see them."""

    def __init__(self, journal_path: Path) -> None:
        # SQLite follows a link to the journal, so this has to as well, or two
        # names for one journal would mean two sets of locks.
        self._path = Path(os.path.realpath(journal_path) + ".lock")
        self._fd: int | None = None
        self._held: set[int] = set()

    def take(self, operation_id: int) -> bool:
        """Claim an operation; `False` if another process is working on it."""
        try:
            fcntl.lockf(self._open(), fcntl.LOCK_EX | fcntl.LOCK_NB, 1, operation_id)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN) and self._fd is not None:
                return False
            msg = f"cannot lock {self._path}: {exc.strerror}"
            raise JournalError(msg) from exc
        self._held.add(operation_id)
        return True

    def held_elsewhere(self, operation_id: int) -> bool:
        """Whether another process is working on an operation right now."""
        if operation_id in self._held:
            return False
        if not self.take(operation_id):
            return True
        self.release(operation_id)
        return False

    def release(self, operation_id: int) -> None:
        self._held.discard(operation_id)
        if self._fd is not None:
            fcntl.lockf(self._fd, fcntl.LOCK_UN, 1, operation_id)

    def close(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
            self._held.clear()

    def _open(self) -> int:
        if self._fd is None:
            self._fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
            with suppress(OSError):
                os.fchmod(self._fd, 0o600)  # whatever the umask took or left
        return self._fd
