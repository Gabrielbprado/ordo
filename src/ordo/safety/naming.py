"""Giving a finished file its name, for good, without ever replacing another one.

A hard link is the first choice: `link()` fails on a name that is taken, so the
kernel is what keeps the other file safe, and not a look taken beforehand.  FAT
and exFAT, which is how most USB sticks and memory cards are formatted, have no
hard links.  There a rename does the same, as long as it is `renameat2()` with
`RENAME_NOREPLACE`.  The plain `rename()` replaces whatever it finds.

A disk with neither offers nothing that rules out losing a file that another
program saves at the last moment, so nothing is placed on it.

A name is only as good as the disk it is on.  Before anything is removed because
the file is safe under its new name, `flush_name` makes sure that name would
still be there if the disk were pulled out.

See link(2), rename(2) and syncfs(2).
"""

from __future__ import annotations

import ctypes
import errno
import os
from pathlib import Path

from ordo.errors import FileSystemError

__all__ = ["CANNOT_LINK", "flush_name", "link_or_rename", "rename_without_replacing"]

#: What `link()` answers when the two names cannot share one file: another
#: filesystem, a filesystem without hard links, or a file the kernel will not
#: let this user link.
CANNOT_LINK = frozenset({errno.EXDEV, errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK})

#: What `renameat2()` answers when the kernel or the filesystem has no
#: `RENAME_NOREPLACE`.
_CANNOT_RENAME_SAFELY = frozenset({errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP})

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1


def link_or_rename(temporary: str | Path, name: str | Path, *, dir_fd: int | None = None) -> bool:
    """Give the finished file at `temporary` its final `name`, on the same disk.

    `temporary` may still be there afterwards, as a second link.  Both are
    relative to `dir_fd`, if it is given.  Returns whether it took a rename,
    which is what `flush_name` needs to know.  Raises like
    `rename_without_replacing`.
    """
    try:
        os.link(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
    except OSError as exc:
        if exc.errno not in CANNOT_LINK:
            raise
    else:
        return False
    rename_without_replacing(temporary, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    return True


def flush_name(dir_fd: int, *, renamed: bool) -> None:
    """Wait until a name just given in the directory `dir_fd` is on the disk.

    To be called before whatever else holds the content is removed.  The content
    itself has to be flushed before it gets the name.

    `renamed` says that the name came from a rename, because a hard link was not
    possible.  On FAT, flushing the directory does not write such a name, which
    can take another half minute to reach the disk.  Only flushing everything
    that waits for that disk does.  That can be a lot, so a disk with hard links
    is spared it.

    Raises `OSError` if it failed or cannot be done here.  The name may be lost
    then, so nothing may be removed.
    """
    os.fsync(dir_fd)
    if renamed:
        _syncfs(dir_fd)


def _syncfs(fd: int) -> None:
    """`syncfs()`, which Python has no function for."""
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        call = libc.syncfs
    except AttributeError:  # a C library older than the call
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS)) from None
    call.argtypes = (ctypes.c_int,)
    call.restype = ctypes.c_int
    if call(fd) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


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
