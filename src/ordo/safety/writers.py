"""Asking the kernel whether another program can still write to a file.

Needed before a file is removed because its content exists somewhere else.  A
program that still has the file open keeps writing to it after its name is
gone, and everything it writes from then on is lost.  Size and timestamps do
not show such a program while it is between two writes, however long that is.

A read lease does: Linux grants one only while nobody has the file open for
writing.  That includes a program that closed the file and kept it mapped in
memory.  See fcntl(2), `F_SETLEASE`.

What it does not see:

* a program that opens the file after the last look and before the removal,
  which no call on Linux can rule out;
* a program that will open the file again later, such as a download that was
  paused and closed its file;
* on a FUSE mount such as sshfs, a program on another computer;
* a program writing to the copy that is being kept.

A lease is refused for reasons other than a writer: the file belongs to another
user, or the filesystem has no leases, which some network ones do not.  Whether
somebody is writing is then unknown, and unknown counts as yes.
"""

from __future__ import annotations

import errno
import fcntl
import signal
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from ordo.errors import SourceInUseError

__all__ = ["no_writers"]


@contextmanager
def no_writers(fd: int, path: Path) -> Iterator[None]:
    """Raise `SourceInUseError` unless nobody can write to `fd` in this block.

    `fd` is `path`, opened read-only.  A program that opens the file for writing
    meanwhile waits until the block ends, so keep it short.  It is noticed at
    the end, and that raises too.
    """
    _take_lease(fd, path)
    try:
        yield
        _take_lease(fd, path)
    finally:
        with suppress(OSError):
            fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_UNLCK)


def _take_lease(fd: int, path: Path) -> None:
    try:
        # The kernel signals the holder when somebody else wants the file.  The
        # default, SIGIO, would kill ordo; SIGURG is ignored unless handled.
        fcntl.fcntl(fd, fcntl.F_SETSIG, signal.SIGURG)
        fcntl.fcntl(fd, fcntl.F_SETLEASE, fcntl.F_RDLCK)
    except OSError as exc:
        if exc.errno == errno.EAGAIN:
            msg = f"another program may still be writing to {path}, so it was left in place"
        else:
            msg = (
                f"cannot tell whether another program is still writing to {path} "
                f"({exc.strerror}), so it was left in place"
            )
        raise SourceInUseError(msg) from exc
