"""Giving a finished file its name without ever replacing another one.

A hard link is the first choice: `link()` fails on a name that is taken, so the
kernel is what keeps the other file safe, and not a look taken beforehand.  FAT
and exFAT, which is how most USB sticks and memory cards are formatted, have no
hard links.  There a rename does the same, as long as it is `renameat2()` with
`RENAME_NOREPLACE`.  The plain `rename()` replaces whatever it finds.

A disk with neither offers nothing that rules out losing a file that another
program saves at the last moment, so nothing is placed on it.

See link(2) and rename(2).
"""

from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path

from ordo.errors import FileSystemError

__all__ = ["CANNOT_LINK", "link_or_rename", "rename_without_replacing"]

#: What `link()` answers when the two names cannot share one file: another
#: filesystem, a filesystem without hard links, or a file the kernel will not
#: let this user link.
CANNOT_LINK = frozenset({errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK})

#: What `renameat2()` answers when the kernel or the filesystem has no
#: `RENAME_NOREPLACE`.
_CANNOT_RENAME_SAFELY = frozenset({errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP})

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1


def link_or_rename(temporary: str | Path, name: str | Path, *, dir_fd: int | None = None) -> None:
    """Give the finished file at `temporary` its final `name`, on the same disk.

    `temporary` may still be there afterwards, as a second link.  Both are
    relative to `dir_fd`, if it is given.  Raises like
    `rename_without_replacing`.
    """
    try:
        os.link(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in CANNOT_LINK:
            raise
    else:
        return
    rename_without_replacing(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)


def rename_without_replacing(
    source: str | Path,
    destination: str | Path,
    *,
    src_dir_fd: int | None = None,
    dst_dir_fd: int | None = None,
) -> None:
    """Rename `source` to `destination`, which must be free.

    Raises `FileExistsError` if it is not, `FileSystemError` if this disk cannot
    promise to leave a file that is there alone, and `OSError` for the rest.
    Nothing has changed in any of these cases.
    """
    try:
        _renameat2(source, destination, src_dir_fd, dst_dir_fd)
    except OSError as exc:
        if exc.errno not in _CANNOT_RENAME_SAFELY:
            raise
        msg = (
            "the destination disk cannot guarantee that a file already there is not "
            "overwritten, so ordo does not write to it"
        )
        raise FileSystemError(msg) from exc


def _renameat2(
    source: str | Path, destination: str | Path, src_dir_fd: int | None, dst_dir_fd: int | None
) -> None:
    """`renameat2()` with `RENAME_NOREPLACE`, which Python has no function for."""
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        call = libc.renameat2
    except AttributeError:  # a C library older than the call
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS)) from None
    call.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    call.restype = ctypes.c_int
    result = call(
        _AT_FDCWD if src_dir_fd is None else src_dir_fd,
        os.fsencode(source),
        _AT_FDCWD if dst_dir_fd is None else dst_dir_fd,
        os.fsencode(destination),
        _RENAME_NOREPLACE,
    )
    if result != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(source), None, str(destination))
