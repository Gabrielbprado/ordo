"""Which empty files hold the name of a Firefox download that is still running.

The content goes to `report.pdf.part` after "Save Link As", and to a name with
eight random characters, `report.Xk3_9aBz.pdf.part`, after a click.  Finding the
second one takes a listing of the folder, so a scan makes one listing for all of
its files instead of one for each.

A listing gets old.  The kernel is therefore asked to report what arrives in the
folder from just before the listing until the scan ends, and every answer takes
that into account.  When the kernel cannot do so, an empty file is left alone.
"""

from __future__ import annotations

import ctypes
import os
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

__all__ = ["is_reserved", "listed_once"]

#: How many random characters Firefox puts in the name of an unfinished download.
_SALT = 8

# From <sys/inotify.h>.
_IN_MOVED_TO = 0x080
_IN_CREATE = 0x100
_IN_DELETE_SELF = 0x400
_IN_MOVE_SELF = 0x800
_EVENT = struct.Struct("iIII")  # watch, mask, cookie, length of the name after it


def is_reserved(path: Path) -> bool:
    """Whether the empty file at `path` reserves the name of a Firefox download."""
    listing = _current.get()
    if listing is not None and listing.folder == path.parent:
        return listing.reserves(path.name)
    try:
        return path.name in _reserved_in(path.parent)
    except OSError:
        return False


@contextmanager
def listed_once(folder: Path) -> Iterator[None]:
    """List `folder` at most once for every `is_reserved` in this block."""
    listing = _Listing(folder)
    token = _current.set(listing)
    try:
        yield
    finally:
        _current.reset(token)
        listing.close()


class _Listing:
    """The reserved names in a folder, up to date whenever it is asked.

    A name stays reserved when its `.part` file goes away: a download that ended
    has filled the file, and one that was cancelled has removed it.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._listed = False
        self._names: set[str] = set()
        self._events: int | None = None
        self._unsure = False

    def reserves(self, name: str) -> bool:
        try:
            if not self._listed:
                self._listed = True
                # In this order, so that nothing arrives unnoticed in between.
                self._events = _watch(self.folder)
                self._names |= _reserved_in(self.folder)
            self._read_events()
        except OSError:
            self._unsure = True
        return self._unsure or name in self._names

    def _read_events(self) -> None:
        while self._events is not None:
            try:
                events = os.read(self._events, 65536)
            except BlockingIOError:
                return
            while events:
                *_, length = _EVENT.unpack_from(events)
                name = events[_EVENT.size : _EVENT.size + length].rstrip(b"\0")
                events = events[_EVENT.size + length :]
                if name:
                    self._names |= _reserved_by(os.fsdecode(name))
                else:
                    # Events were lost, or the folder itself was moved or removed.
                    self._unsure = True

    def close(self) -> None:
        if self._events is not None:
            os.close(self._events)
            self._events = None


_current: ContextVar[_Listing | None] = ContextVar("listing", default=None)


def _reserved_in(folder: Path) -> set[str]:
    return {name for entry in folder.iterdir() for name in _reserved_by(entry.name)}


def _reserved_by(part: str) -> set[str]:
    """The names that `part` would be the unfinished download of."""
    if not part.endswith(".part"):
        return set()
    name = part.removesuffix(".part")
    stem, _, salted = name.partition(".")
    extensions = salted[_SALT:]
    if len(salted) >= _SALT and extensions[:1] in ("", "."):
        return {name, stem + extensions}
    return {name}


def _watch(folder: Path) -> int:
    """Return a descriptor from which to read what arrives in `folder`."""
    libc = ctypes.CDLL(None, use_errno=True)
    events: int = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if events >= 0:
        mask = _IN_CREATE | _IN_MOVED_TO | _IN_DELETE_SELF | _IN_MOVE_SELF
        if libc.inotify_add_watch(events, os.fsencode(folder), mask) >= 0:
            return events
    code = ctypes.get_errno()
    if events >= 0:
        os.close(events)
    raise OSError(code, os.strerror(code), str(folder))
