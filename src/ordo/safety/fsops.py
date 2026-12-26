"""Atomic, non-destructive file movement.

This module works at the syscall level on purpose.  `shutil.move` is exactly
the kind of convenience that loses files: it silently overwrites, it follows
symlinks, and its cross-device fallback is a copy that can leave a truncated
file behind if the process dies halfway.

The guarantees implemented here:

* **Never overwrite.**  Names are claimed with `link()`, or on a disk without
  hard links with a rename that refuses to replace, so the kernel — not a prior
  existence check — is what rejects a collision.  There is no window between
  "the name is free" and "the name is mine".  See `ordo.safety.naming`.
* **Never follow a symlink into somewhere else.**  The source is opened with
  `O_NOFOLLOW` and every subsequent operation refers to that file descriptor
  through `/proc/self/fd`, so the file that gets moved is provably the file
  that got inspected and hashed.
* **Never lose data on a crash.**  A cross-device move copies to a temporary
  file, `fsync`s it, gives it its name, waits until that name is on the disk
  too, and only then removes the source.  A crash at any point, or a disk that
  is pulled out, leaves the content readable in at least one location.
* **Never delete without proof.**  The source of a cross-device move is
  removed only after the destination's hash has been verified to match.
* **Never remove somebody else's file.**  Just before the source is removed its
  name is looked up again, and it is removed only if it still leads to the file
  that was opened and hashed.  See `confirm_removable` for what that check can
  and cannot see.
* **Never remove a file that is still being written.**  Where only a copy would
  remain, the source stays unless the kernel says that no program has it open
  for writing.  See `ordo.safety.writers`.
* **Never mistake a file for its own duplicate.**  Matching content is only a
  duplicate when it is a second file.  Two names for one file are recognised by
  device and inode, and neither name is removed.  An overlay or a network
  mount can show one file as two, on two devices, so a duplicate on another
  device always goes to the trash.  See `may_delete_duplicate`.  It does not
  go if the other copy turns out to be the file itself, and it comes back if
  that copy is gone once it is there.  See `refuse_last_copy` and
  `confirm_kept`.
* **Never leave a file in two places without saying so.**  Whether the old name
  can be removed is asked before anything is placed.  If it turns out later that
  it cannot, the new name goes again, but only when the file is certain to be
  whole at the old one.  Otherwise both stay, and the error names both.  See
  `confirm_can_leave`.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat as stat_module
import uuid
from collections.abc import Callable, Sequence
from contextlib import nullcontext, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal, Protocol

from ordo import SOURCE
from ordo.errors import (
    FileSystemError,
    HashUnavailableError,
    LastCopyError,
    OrdoError,
    PathEscapeError,
    SafetyError,
    SourceChangedError,
    SourceInUseError,
    SymlinkError,
    TrashError,
)
from ordo.safety.forbidden import forbidden_reason
from ordo.safety.mounts import is_same_folder
from ordo.safety.naming import (
    CANNOT_LINK,
    flush_name,
    link_or_rename,
    rename_without_replacing,
)
from ordo.safety.paths import numbered_variants
from ordo.safety.writers import no_writers
from ordo.trash import restore_from_trash, trash_file

__all__ = [
    "HASH_ALGORITHM",
    "MoveClaim",
    "MoveOutcome",
    "SourceDisposal",
    "confirm_can_leave",
    "confirm_kept",
    "confirm_removable",
    "ensure_directory",
    "fd_path",
    "hash_bytes",
    "hash_fd",
    "hash_file",
    "may_delete_duplicate",
    "open_regular_file",
    "refuse_last_copy",
    "safe_move",
]

_CHUNK = 1024 * 1024

#: How the source of a cross-device move is disposed of once the copy is
#: verified.  `unlink` is the default: the bytes are provably preserved at the
#: destination, so keeping a second copy in the trash would fill it up for no
#: safety gain.  `trash` is available for people who want the belt as well as
#: the braces.
SourceDisposal = Literal["unlink", "trash"]

#: How often a move may lose the same name before it tries the next one.  A name
#: is only tried again if it has become free since, so this ends the wait for a
#: program that keeps taking it and giving it back.
_LOSSES_PER_NAME = 3


class _Hasher(Protocol):
    #: `update` returns `object` rather than `None` on purpose.  `hashlib`
    #: returns nothing and `blake3` returns itself for chaining, and a protocol
    #: demanding `None` rejects the second — which would be the type checker
    #: refusing a hasher that works, over a value this code never looks at.
    def update(self, data: bytes, /) -> object: ...
    def hexdigest(self) -> str: ...


#: Declared before the import so the fallback is an assignment to a known type
#: rather than a contradiction of the imported one.
_blake3: Callable[[], _Hasher] | None
try:
    from blake3 import blake3 as _blake3_impl

    _blake3 = _blake3_impl
except ImportError:  # pragma: no cover — depends on the optional extra
    _blake3 = None

#: What new hashes are made with, chosen once at import.  Recorded alongside
#: every hash in the journal, because the optional blake3 wheel can be installed
#: or removed later.  A recorded hash is only ever compared with one made by the
#: algorithm recorded with it.
HASH_ALGORITHM: str = "blake3" if _blake3 is not None else "sha256"


def _new_hasher(algorithm: str | None = None) -> _Hasher:
    algorithm = algorithm or HASH_ALGORITHM
    if algorithm == "sha256":
        return hashlib.sha256()
    if algorithm != "blake3":
        msg = f"it was recorded with {algorithm}, which this version of ordo does not have"
        raise HashUnavailableError(msg)
    if _blake3 is None:
        msg = (
            "it was recorded with blake3, which is not installed; "
            f"installing `ordo-files[fast-hash] @ {SOURCE}` makes it possible to compare"
        )
        raise HashUnavailableError(msg)
    return _blake3()


@dataclass(frozen=True, slots=True)
class MoveClaim:
    """What a move is about to do, stated while it has not been done yet.

    Once a move is over, a file ordo placed and one that was already there look
    exactly the same.  This is the only moment the difference can be written
    down.
    """

    destination: Path
    #: `destination` already holds this content and belongs to the user; only
    #: the source is about to change.  Otherwise the name is free and ordo is
    #: about to take it.
    deduplicated: bool
    #: Where the source is about to be trashed to, if it is.
    trash_path: Path | None = None
    #: The inode number of the file ordo is about to put, or has put, at
    #: `destination`.  Someone else's file there will show another one.
    placed_inode: int | None = None


@dataclass(frozen=True, slots=True)
class MoveOutcome:
    """What actually happened, in enough detail to journal and undo it."""

    source: Path
    destination: Path
    content_hash: str
    hash_algorithm: str
    size_bytes: int
    mtime_ns: int
    cross_filesystem: bool
    deduplicated: bool
    renamed_to_avoid_collision: bool
    #: Where the source ended up if it was trashed rather than unlinked.
    #: Recorded so `ordo undo` can put it back.
    trash_path: Path | None = None
    #: The destination already *is* the source, so nothing was moved, removed
    #: or trashed.  `destination` is the name it was found under.
    already_in_place: bool = False
    #: The file is at `destination`, and `source` was not removed: another
    #: program changed or replaced it during the move, or may still write to it.
    source_left: bool = False
    #: Which of these it was, as a sentence, if `source_left` is set.
    left_reason: str | None = None


def open_regular_file(path: Path) -> int:
    """Open a regular file read-only, without following symlinks.

    Every part of ordo that touches a file the user did not hand it directly
    starts here: moving it, hashing it, and reading it to extract text.
    Callers refer to the result through `fd_path` afterwards, so the bytes that
    get inspected are provably the bytes that get acted on, even if the name is
    re-pointed in between.

    The caller owns the descriptor and must close it.

    `O_NONBLOCK` is here so that a FIFO or a character device cannot make this
    hang: opening one read-only blocks until a peer shows up, which would turn
    `ordo extract /path/to/a/fifo` into a process that never returns.  It has
    no effect whatsoever on the regular files this is allowed to return, and
    anything else is rejected by the `S_ISREG` check below anyway.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.EMLINK):
            msg = f"refusing to open {path}: it is a symlink"
            raise SymlinkError(msg) from exc
        msg = f"cannot open {path}: {exc.strerror}"
        raise FileSystemError(msg) from exc

    info = os.fstat(fd)
    if not stat_module.S_ISREG(info.st_mode):
        os.close(fd)
        msg = f"refusing to open {path}: it is not a regular file"
        raise SafetyError(msg)
    return fd


def fd_path(fd: int) -> str:
    """A path that refers to an open descriptor rather than a name on disk.

    Everything after the initial `O_NOFOLLOW` open goes through this, which is
    what makes the file being acted on immune to being swapped underneath us.
    """
    return f"/proc/self/fd/{fd}"


def hash_bytes(data: bytes) -> str:
    """Return the hex digest of `data` under `HASH_ALGORITHM`.

    For callers that already hold their bytes in memory — an extracted excerpt,
    say — rather than a file to stream.  It lives here so that the choice of
    algorithm is made in exactly one place and the journal's `hash_algorithm`
    column stays true of every digest ordo records.
    """
    hasher = _new_hasher()
    hasher.update(data)
    return hasher.hexdigest()


def hash_fd(fd: int, algorithm: str | None = None) -> tuple[str, int]:
    """Return `(hex digest, bytes read)` for an already-open descriptor.

    To compare with a recorded hash, pass the algorithm recorded with it.
    Raises `HashUnavailableError` if that one is not installed.

    A read can fail for ordinary reasons — `EIO` off failing media, `ENXIO` off
    a device that went away mid-move — and those are exactly what
    `FileSystemError` exists to carry.  Letting the bare `OSError` through
    would escape every caller's `except OrdoError` and surface as a traceback.
    """
    hasher = _new_hasher(algorithm)
    size = 0
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        while chunk := os.read(fd, _CHUNK):
            hasher.update(chunk)
            size += len(chunk)
        os.lseek(fd, 0, os.SEEK_SET)
    except OSError as exc:
        msg = f"cannot read the file being hashed: {exc.strerror}"
        raise FileSystemError(msg) from exc
    return hasher.hexdigest(), size


def hash_file(path: Path, algorithm: str | None = None) -> tuple[str, int]:
    """Return `(hex digest, size)` for `path`, refusing to follow symlinks.

    `algorithm` is as in `hash_fd`.
    """
    fd = open_regular_file(path)
    try:
        return hash_fd(fd, algorithm)
    finally:
        os.close(fd)


def _open_destination_directory(directory: Path, allowed_roots: Sequence[Path]) -> int:
    """Open the destination directory and re-check the allow-list afterwards.

    Validating a path and then writing to it is a time-of-check/time-of-use
    bug waiting to happen: the directory can be replaced by a symlink in
    between.  Opening it first and then asking the kernel where the descriptor
    actually points closes that window — from here on, every write goes
    through this descriptor, never through the name again.
    """
    try:
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as exc:
        msg = f"cannot open destination directory {directory}: {exc.strerror}"
        raise FileSystemError(msg) from exc

    try:
        real = Path(os.readlink(fd_path(dir_fd)))
    except OSError:  # pragma: no cover — /proc missing
        real = directory.resolve()

    resolved_roots = [r.resolve() for r in allowed_roots]
    if not any(real.is_relative_to(root) or real == root for root in resolved_roots):
        os.close(dir_fd)
        msg = f"destination directory {real} is outside the allowed roots"
        raise PathEscapeError(msg)

    reason = forbidden_reason(real)
    if reason is not None:
        os.close(dir_fd)
        msg = f"destination directory {real} is forbidden: {reason}"
        raise PathEscapeError(msg)

    return dir_fd


def _existing_entry(name: str, dir_fd: int | None) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def may_delete_duplicate(source: os.stat_result, kept: os.stat_result) -> bool:
    """Whether `source` can be deleted for good because `kept` has the same content.

    Only on one device do different inode numbers mean different files.  An
    overlay or an `sshfs` mount shows a file of another folder under a device
    number of its own, and deleting that file would delete both.
    """
    return source.st_dev == kept.st_dev


def refuse_last_copy(source: Path, source_info: os.stat_result, kept_at: Path) -> None:
    """Raise `LastCopyError` if `kept_at` leads to `source`, by way of another mount.

    To be called before `source` goes to the trash as a duplicate of `kept_at`.
    An overlay that already holds a copy of its own under that name looks the
    same, and the source then stays without need.
    """
    try:
        shown = is_same_folder(source.parent, kept_at.parent)
    except OSError as exc:
        msg = (
            f"{source} was left in place, because ordo cannot tell whether {kept_at} "
            f"is a second copy or the same file: {exc.strerror}"
        )
        raise LastCopyError(msg) from exc
    if shown and _leads_to(source.with_name(kept_at.name), source_info):
        msg = (
            f"{source} was left in place: {kept_at} is in the same folder, seen through "
            "another mount, so ordo takes it for the same file"
        )
        raise LastCopyError(msg)


def confirm_kept(
    source: Path, kept_at: Path, trashed_at: Path, digest: str, algorithm: str
) -> None:
    """Make sure of the copy at `kept_at`, now that `source` is in the trash.

    `digest` is what it has to hold.  If it is gone, or cannot be read, the file
    at `trashed_at` goes back to `source`, over nothing, and `LastCopyError` is
    raised.  That one has its `trashed_at` set if the file could not go back.
    """
    if _is_kept(source, kept_at, digest, algorithm):
        return
    gone = f"{kept_at} could not be read any more once {source} was in the trash"
    try:
        restore_from_trash(trashed_at, destination=source)
    except TrashError as exc:
        msg = f"{gone}, so the only copy ordo knows of is in the trash, at {trashed_at}: {exc}"
        raise LastCopyError(msg, trashed_at=trashed_at) from exc
    msg = f"{gone}, so ordo put the file back"
    raise LastCopyError(msg)


def _is_kept(source: Path, kept_at: Path, digest: str, algorithm: str) -> bool:
    """Whether `kept_at` holds `digest` and does so without `source`.

    Opening a file makes a network mount ask its server, whatever it remembers
    about names and dates.  An overlay may still open a file that is gone, so if
    it shows the folder of the source, that folder is asked as well.  A file saved
    there since, under the same name, is not that copy.
    """
    try:
        if hash_file(kept_at, algorithm)[0] != digest:
            return False
        return (
            not is_same_folder(source.parent, kept_at.parent)
            or hash_file(source.with_name(kept_at.name), algorithm)[0] == digest
        )
    except HashUnavailableError:
        raise
    except (OSError, OrdoError):
        return False


def _leads_to(path: Path, info: os.stat_result) -> bool:
    try:
        return os.path.samestat(path.lstat(), info)
    except OSError:
        return False


def confirm_can_leave(source: Path) -> None:
    """Raise `FileSystemError` if `source` may not be taken out of its folder.

    To be called before anything is put at the destination.  It asks what the
    kernel asks first when a name is removed.  A network folder can still refuse
    later, and so can a file that the administrator locked.

    A source that is not there is no concern of this one: opening it says so.
    """
    folder = source.parent
    try:
        info = folder.stat()
        if not os.access(folder, os.W_OK | os.X_OK):
            read_only = os.statvfs(folder).f_flag & os.ST_RDONLY
            why = "its disk is read-only" if read_only else "its permissions do not allow it"
        elif info.st_mode & stat_module.S_ISVTX and os.geteuid() not in (
            0,
            info.st_uid,
            source.lstat().st_uid,
        ):
            why = "the file belongs to another user, and only its owner may take it from there"
        else:
            return
    except OSError:
        return
    msg = f"ordo cannot take this file out of the folder {folder}, because {why}"
    raise FileSystemError(msg)


def confirm_removable(
    source: Path,
    source_info: os.stat_result,
    kept_at: Path,
    kept: os.stat_result,
    *,
    source_fd: int | None,
    in_use: SourceInUseError | None = None,
    dir_fd: int | None = None,
) -> None:
    """Raise unless `source` can go without losing anything.

    To be called right before the source is removed.  `source_info` is the
    `fstat` of a descriptor the caller keeps open meanwhile, so that its inode
    number cannot be handed to a new file.  `source_fd` is that descriptor, or
    `None` if `kept` is known to be a hard link to the source.  `in_use` is why
    the source had to stay when it was read, if there was a reason.  `kept` is
    the file at `kept_at`, which was verified to hold the same content; `dir_fd`
    is its directory, for a caller that has it open.

    Raises `SourceChangedError` if the source is another file by now, or was
    written to, or may still be, and `FileSystemError` if what changed is the
    file being kept.  When both names lead to one file, a write through either
    is there under the other, so only its identity matters.

    Linux has no call that removes a name only if it still leads to a given
    file.  A replacement that lands between this check and the `unlink` or
    `rename` right after it is therefore not seen, which is why the source is
    looked at last.

    Writes that are over are noticed by size and timestamps.  One made through
    a memory mapping may not have been timestamped, so a caller that keeps a
    copy must also use `no_writers` between taking `source_info` and reading the
    source.  `ordo.safety.writers` lists the writers that cannot be seen.
    """
    if in_use is not None:
        raise in_use
    linked = os.path.samestat(kept, source_info)
    alone = nullcontext() if linked or source_fd is None else no_writers(source_fd, source)
    with alone:
        _confirm_unchanged(source, source_info, kept_at, kept, linked=linked, dir_fd=dir_fd)


def _confirm_unchanged(
    source: Path,
    source_info: os.stat_result,
    kept_at: Path,
    kept: os.stat_result,
    *,
    linked: bool,
    dir_fd: int | None,
) -> None:
    try:
        found = _existing_entry(str(kept_at) if dir_fd is None else kept_at.name, dir_fd)
        current = source.lstat()
    except FileNotFoundError as exc:
        msg = f"{source} is no longer there"
        raise SourceChangedError(msg) from exc
    except OSError as exc:
        msg = f"cannot check {source} before removing it: {exc.strerror}"
        raise FileSystemError(msg) from exc

    if found is None or not _is_same_file(found, kept, unedited=not linked):
        msg = f"{kept_at} was changed by another program; {source} was left in place"
        raise FileSystemError(msg)
    if not _is_same_file(current, source_info, unedited=not linked) or (
        # Catches a write that put the old mtime back.  Only here, because the
        # copy's own ctime moves when its temporary name is dropped.
        not linked and current.st_ctime_ns != source_info.st_ctime_ns
    ):
        msg = f"{source} was changed by another program during the move and was left in place"
        raise SourceChangedError(msg)


def _is_same_file(found: os.stat_result, expected: os.stat_result, *, unedited: bool) -> bool:
    return os.path.samestat(found, expected) and (
        not unedited
        or (found.st_size, found.st_mtime_ns) == (expected.st_size, expected.st_mtime_ns)
    )


def _hash_existing(name: str, dir_fd: int) -> str | None:
    """Hash an entry already sitting at the destination, or `None` if unusable."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        if not stat_module.S_ISREG(os.fstat(fd).st_mode):
            return None
        digest, _ = hash_fd(fd)
    finally:
        os.close(fd)
    return digest


def _link_from_fd(source_fd: int, name: str, dir_fd: int) -> None:
    """Hard-link the open source into `dir_fd/name`, failing if the name exists."""
    os.link(fd_path(source_fd), name, dst_dir_fd=dir_fd, follow_symlinks=True)


def _copy_to_temp(
    source_fd: int, dir_fd: int, mode: int, mtime_ns: int
) -> tuple[str, os.stat_result]:
    """Copy the source into a temporary file in `dir_fd`.

    Returns its name, and what it is, so it can be recognised later.

    This is the cross-device path, and it is where a full destination shows up:
    `ENOSPC` lands on one of the writes below, and `EDQUOT` on a quota'd home
    does the same.  Both become `FileSystemError`, which is what `errors.py`
    names them for — a bare `OSError` here would sail past `apply_operation`'s
    `except (SafetyError, OrdoError)` and leave the journal row stuck in
    `pending` behind a traceback.  The partial copy is removed first, so a
    failed move leaves nothing behind but the untouched source.
    """
    temp_name = f".ordo-tmp-{uuid.uuid4().hex}"
    try:
        fd = os.open(
            temp_name,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC,
            mode & 0o777,
            dir_fd=dir_fd,
        )
    except OSError as exc:
        msg = f"cannot create a temporary file at the destination: {exc.strerror}"
        raise FileSystemError(msg) from exc

    try:
        os.lseek(source_fd, 0, os.SEEK_SET)
        while chunk := os.read(source_fd, _CHUNK):
            written = 0
            while written < len(chunk):
                written += os.write(fd, chunk[written:])
        # FAT keeps no permissions.  Mounted for every user, it refuses this.
        with suppress(PermissionError):
            os.fchmod(fd, mode & 0o777)
        os.utime(fd, ns=(mtime_ns, mtime_ns))
        os.fsync(fd)
        info = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        _discard_entry(temp_name, dir_fd)
        msg = f"cannot copy to the destination filesystem: {exc.strerror}"
        raise FileSystemError(msg) from exc
    os.close(fd)
    return temp_name, info


def _discard_entry(name: str, dir_fd: int, placed: os.stat_result | None = None) -> None:
    """Roll back an entry we created, without letting the cleanup hide the cause.

    Only ever called while the source is still intact and an error is about to
    be raised, so removing the half-finished destination loses nothing.  If the
    unlink itself fails the filesystem is in worse shape than the error being
    reported — but reporting *that* would replace a precise cause ("no space
    left on device") with a confusing one, and `reconcile` sweeps leftovers
    anyway.

    A name the user can see may have been taken over since, so for those
    `placed` says what ordo put there, and anything else is left alone.  Only
    the temporary names, which nobody else uses, go without it.
    """
    with suppress(OSError):
        if placed is not None:
            found = _existing_entry(name, dir_fd)
            if found is None or not _is_same_file(found, placed, unedited=True):
                return
        os.unlink(name, dir_fd=dir_fd)


def ensure_directory(directory: Path, *, allowed_roots: Sequence[Path]) -> Path:
    """Create `directory` if needed, refusing anything outside the allow-list.

    ordo only ever creates directories that the configuration declares — never
    ones derived from a classifier's answer.  The allow-list check here is the
    backstop for that rule, not a substitute for it.
    """
    resolved = directory.resolve()
    resolved_roots = [r.resolve() for r in allowed_roots]
    if not any(resolved.is_relative_to(root) for root in resolved_roots):
        msg = f"refusing to create {resolved}: outside the allowed roots"
        raise PathEscapeError(msg)

    reason = forbidden_reason(resolved)
    if reason is not None:
        msg = f"refusing to create {resolved}: {reason}"
        raise PathEscapeError(msg)

    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        msg = f"cannot create {resolved}: {exc.strerror}"
        raise FileSystemError(msg) from exc
    return resolved


def safe_move(
    source: Path,
    destination: Path,
    *,
    allowed_roots: Sequence[Path],
    on_duplicate_disposal: SourceDisposal = "trash",
    cross_fs_source_disposal: SourceDisposal = "unlink",
    max_collisions: int = 1000,
    copy_if_in_use: bool = False,
    on_claim: Callable[[MoveClaim], None] | None = None,
) -> MoveOutcome:
    """Move `source` to `destination`, never overwriting and never losing data.

    `destination` is the *preferred* path; if it is taken, a numbered variant
    is used and `renamed_to_avoid_collision` is set.  If the taken path already
    holds byte-identical content, the move becomes a de-duplication: the source
    is disposed of and `deduplicated` is set.  `on_duplicate_disposal` says how,
    except that a source on another device than that content goes to the trash
    whatever it says.  `LastCopyError` is raised if that content turns out to be
    the source itself, or is gone once the source is in the trash.

    If the taken path is the source itself, nothing happens at all and
    `already_in_place` is set.  That covers the same path, the same path
    reached through a symlinked directory, a filesystem that treats the two
    spellings as one name, and a hard link.  A hard link does have a second
    name that could be removed without losing the content, but somebody chose to
    have both, and the file is already where it was going.

    A path that is taken at the last moment is looked at again in the same way,
    so that two moves of one file at the same time do not leave it with two
    names.

    If another program changes or replaces the source meanwhile, what is there
    now is left alone.  A move that already placed the file still succeeds,
    with `source_left` set; a de-duplication, which places nothing, raises
    `SourceChangedError`.

    If another program may still be writing to the source, a move that needs a
    copy raises `SourceInUseError` before anything is placed.  With
    `copy_if_in_use` it copies what is there and leaves the source, with
    `source_left` set.  A de-duplication raises either way.  A move that only
    links is not affected: what is written next is there under the new name.

    Within a disk that has no hard links the file itself is renamed, once it is
    clear that no program has it open for writing.

    Raises `FileSystemError`, with nothing placed, if the source may not be taken
    out of its folder.  If that only shows once the file has been placed, the new
    name is removed again when the source is certain to be whole.  Otherwise both
    stay, and the error names both.

    `on_claim` is called with each step just before it is taken, so the caller
    can record it.  If it raises, that step is not taken.

    The caller is responsible for having produced `destination` via
    `resolve_safe_destination`; the allow-list is re-checked here anyway,
    against the directory as actually opened.
    """
    source_fd = open_regular_file(source)
    try:
        source_info = os.fstat(source_fd)
        in_use = _in_use(source_fd, source)
        digest, size = hash_fd(source_fd)
        dir_fd = _open_destination_directory(destination.parent, allowed_roots)

        try:
            same_device = source_info.st_dev == os.fstat(dir_fd).st_dev
            for attempt, candidate in enumerate(
                numbered_variants(destination.name, limit=max_collisions)
            ):
                final = destination.parent / candidate
                placement = _claim_name(
                    candidate,
                    dir_fd,
                    settle=partial(
                        _settle_on_existing,
                        source=source,
                        source_fd=source_fd,
                        source_info=source_info,
                        digest=digest,
                        size=size,
                        final=final,
                        dir_fd=dir_fd,
                        disposal=on_duplicate_disposal,
                        in_use=in_use,
                        on_claim=on_claim,
                    ),
                    place=partial(
                        _place,
                        source=source,
                        source_fd=source_fd,
                        folder=destination.parent,
                        candidate=candidate,
                        dir_fd=dir_fd,
                        same_device=same_device,
                        source_info=source_info,
                        in_use=in_use,
                        copy_if_in_use=copy_if_in_use,
                        announce=partial(_announce, on_claim, final),
                    ),
                )
                if placement is None:
                    continue  # the name belongs to another file; try the next one
                if isinstance(placement, MoveOutcome):
                    return placement
                created = placement.info

                # Asked of the files rather than of `same_device`: two mounts of
                # one filesystem share a device number and still need a copy, and
                # some network filesystems number a file by its name, so that a
                # link does not look like one.  Those are verified like copies.
                placed = _existing_entry(candidate, dir_fd) or created
                linked = placement.renamed or os.path.samestat(placed, source_info)
                copied = not os.path.samestat(created, source_info)

                _flush_name(final, dir_fd, placement, source)
                if not linked:
                    verified = _hash_existing(candidate, dir_fd)
                    if verified != digest:
                        _discard_entry(candidate, dir_fd, created)
                        msg = f"copy of {source} to {final} did not verify; source left in place"
                        raise FileSystemError(msg)

                source_left = False
                left_reason = None
                trashed = None
                # After a rename, whatever is at the old name now is not the
                # file that was moved, so there is nothing left to remove.
                if not placement.renamed:
                    try:
                        trashed = _dispose_or_take_back(
                            source,
                            source_info,
                            "unlink" if linked else cross_fs_source_disposal,
                            MoveClaim(final, deduplicated=False, placed_inode=placed.st_ino),
                            placed=placed,
                            dir_fd=dir_fd,
                            on_claim=on_claim,
                            confirm=partial(
                                confirm_removable,
                                source,
                                # Linking changed the source's own ctime.
                                source_info if copied else created,
                                final,
                                placed,
                                source_fd=source_fd if copied else None,
                                in_use=in_use if copied else None,
                                dir_fd=dir_fd,
                            ),
                        )
                    except SourceChangedError as exc:
                        # The file that was asked for is at the destination, and
                        # may exist nowhere else by now, so the move stands.
                        source_left = os.path.lexists(source)
                        left_reason = str(exc) if source_left else None

                return MoveOutcome(
                    source=source,
                    destination=final,
                    content_hash=digest,
                    hash_algorithm=HASH_ALGORITHM,
                    size_bytes=size,
                    mtime_ns=source_info.st_mtime_ns,
                    cross_filesystem=not linked,
                    deduplicated=False,
                    renamed_to_avoid_collision=attempt > 0,
                    trash_path=trashed,
                    source_left=source_left,
                    left_reason=left_reason,
                )

            msg = f"no free name for {destination} after {max_collisions} attempts"
            raise FileSystemError(msg)
        finally:
            os.close(dir_fd)
    finally:
        os.close(source_fd)


def _claim_name(
    name: str,
    dir_fd: int,
    *,
    settle: Callable[[os.stat_result, bool], MoveOutcome | None],
    place: Callable[[], _Placement | None],
) -> MoveOutcome | _Placement | None:
    """Look who has `name`, and take it if nobody does.

    The name can be taken between the two, by another ordo with this very file
    too.  So after losing it `settle` looks at it again, or two moves of one
    file at the same time would leave it with two names.

    Returns `None` if the file needs another name.
    """
    for losses in range(_LOSSES_PER_NAME + 1):
        existing = _existing_entry(name, dir_fd)
        if existing is not None:
            return settle(existing, losses > 0)
        # The last round only looks, so that no loss goes without one.
        placement = place() if losses < _LOSSES_PER_NAME else None
        if placement is not None:
            return placement
    return None


def _settle_on_existing(
    existing: os.stat_result,
    just_placed: bool,
    *,
    source: Path,
    source_fd: int,
    source_info: os.stat_result,
    digest: str,
    size: int,
    final: Path,
    dir_fd: int,
    disposal: SourceDisposal,
    in_use: SourceInUseError | None,
    on_claim: Callable[[MoveClaim], None] | None,
) -> MoveOutcome | None:
    """End the move at `final`, where `existing` is, if that is the same file.

    Also if it is another file with the same content.  The source is a
    duplicate then, and is disposed of.  Returns `None` if it is neither, and
    the source needs another name.

    `just_placed` says that the name was free a moment ago.
    """
    outcome = MoveOutcome(
        source=source,
        destination=final,
        content_hash=digest,
        hash_algorithm=HASH_ALGORITHM,
        size_bytes=size,
        mtime_ns=source_info.st_mtime_ns,
        cross_filesystem=False,
        deduplicated=False,
        renamed_to_avoid_collision=False,
    )
    # Identity is settled before content, because any file has the same content
    # as itself.
    if os.path.samestat(existing, source_info):
        return replace(outcome, already_in_place=True)
    if (
        not stat_module.S_ISREG(existing.st_mode)
        or existing.st_size != size
        or _hash_existing(final.name, dir_fd) != digest
    ):
        return None
    confirm_can_leave(source)
    if not may_delete_duplicate(source_info, existing):
        disposal = "trash"
    if just_placed and disposal == "unlink":
        _flush_existing(final, dir_fd)
    confirm = partial(
        confirm_removable,
        source,
        source_info,
        final,
        existing,
        source_fd=source_fd,
        in_use=in_use,
        dir_fd=dir_fd,
    )
    if disposal == "trash":
        confirm()
        refuse_last_copy(source, source_info, final)
    trashed = _dispose(source, disposal, MoveClaim(final, deduplicated=True), on_claim, confirm)
    if trashed is not None:
        confirm_kept(source, final, trashed, digest, HASH_ALGORITHM)
    return replace(
        outcome,
        cross_filesystem=source_info.st_dev != os.fstat(dir_fd).st_dev,
        deduplicated=True,
        trash_path=trashed,
    )


def _flush_existing(final: Path, dir_fd: int) -> None:
    """Make a file somebody else has just put at `final` durable, name included.

    It is about to be the only copy, and whoever put it there may not have got
    that far yet.
    """
    try:
        fd = os.open(final.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        # Whether it got its name from a rename is not known here.
        flush_name(dir_fd, renamed=True)
    except OSError as exc:
        msg = f"cannot flush the destination disk: {exc.strerror}"
        raise FileSystemError(msg) from exc


def _in_use(source_fd: int, source: Path) -> SourceInUseError | None:
    """Why the source cannot be replaced by a copy of what it holds now, if so."""
    try:
        with no_writers(source_fd, source):
            return None
    except SourceInUseError as exc:
        return exc


def _announce(
    on_claim: Callable[[MoveClaim], None] | None, final: Path, about_to_place: os.stat_result
) -> None:
    if on_claim is not None:
        on_claim(MoveClaim(final, deduplicated=False, placed_inode=about_to_place.st_ino))


@dataclass(frozen=True, slots=True)
class _Placement:
    """What got the name at the destination."""

    info: os.stat_result
    #: The source itself has the new name now, and its old one is gone.
    renamed: bool = False
    #: The name came from a rename, of the source or of a copy.  See `flush_name`.
    by_rename: bool = False


def _place(
    *,
    source: Path,
    source_fd: int,
    folder: Path,
    candidate: str,
    dir_fd: int,
    same_device: bool,
    source_info: os.stat_result,
    in_use: SourceInUseError | None,
    copy_if_in_use: bool,
    announce: Callable[[os.stat_result], None],
) -> _Placement | None:
    """Put the source's content at `dir_fd/candidate`, and return the file used.

    Returns `None` if the name was taken between the check and the attempt,
    which means the caller should look again at who has it.  Raises on anything
    else, and raises `in_use`, if given, when a link is not possible and
    `copy_if_in_use` does not allow for a copy.

    `announce` is told which file is about to get the name, right before it
    does.  A copy is therefore finished first: until it exists there is nothing
    to tell it apart by, and a crash meanwhile leaves the name untouched.
    """
    confirm_can_leave(source)

    # Links are refused with EXDEV between two mounts of one filesystem, and so
    # are renames; only a copy is left then.
    can_rename = False
    if same_device:
        announce(source_info)
        try:
            _link_from_fd(source_fd, candidate, dir_fd)
        except FileExistsError:
            return None
        except OSError as exc:
            if exc.errno not in CANNOT_LINK:
                msg = f"cannot write to the folder {folder}: {exc.strerror}"
                raise FileSystemError(msg) from exc
            can_rename = exc.errno != errno.EXDEV
        else:
            return _Placement(os.fstat(source_fd))

    if in_use is not None:
        if not copy_if_in_use:
            raise in_use
        can_rename = False
    if can_rename:
        return _rename_into_place(source, source_fd, source_info, candidate, dir_fd)

    temp_name, copied = _copy_to_temp(
        source_fd, dir_fd, source_info.st_mode, source_info.st_mtime_ns
    )
    # Once the copy has its name, the temporary one is gone or is a second link
    # to it and nothing more.  Failing to drop it would fail a move that already
    # succeeded, so it is left to `reconcile`'s sweep instead.
    try:
        announce(copied)
        try:
            by_rename = link_or_rename(temp_name, candidate, dir_fd=dir_fd)
        except FileExistsError:
            return None
        except OSError as exc:
            msg = f"cannot give the copy its name at the destination: {exc.strerror}"
            raise FileSystemError(msg) from exc
    finally:
        _discard_entry(temp_name, dir_fd)
    return _Placement(copied, by_rename=by_rename)


def _flush_name(final: Path, dir_fd: int, placement: _Placement, source: Path) -> None:
    """Make the new name durable, or take it back.

    The name, not the content: the entry is what a crash from here on must find.
    It can still fail — EIO, or ENOSPC on a filesystem that journals the
    directory write.  After a rename that entry is the only one there is, so it
    is moved back and never removed.
    """
    try:
        flush_name(dir_fd, renamed=placement.by_rename)
    except OSError as exc:
        msg = f"cannot flush the destination disk: {exc.strerror}"
        if not placement.renamed:
            _discard_entry(final.name, dir_fd, placement.info)
        elif not _rename_back(final.name, dir_fd, source):
            msg += f"; the file is at {final}"
        raise FileSystemError(msg) from exc


def _rename_into_place(
    source: Path, source_fd: int, source_info: os.stat_result, candidate: str, dir_fd: int
) -> _Placement | None:
    """Move the source itself to `dir_fd/candidate`, on a disk without hard links.

    One step, so the content is never at two names or at none, and a crash
    leaves it at one of them.  Unlike a link it goes by the source's name and
    not by its descriptor, so a file that took over that name in the last
    instant is moved instead.  That is noticed right after, and undone.
    """
    with no_writers(source_fd, source):
        try:
            current = source.lstat()
        except OSError as exc:
            msg = f"{source} is no longer there"
            raise SourceChangedError(msg) from exc
        if (
            not _is_same_file(current, source_info, unedited=True)
            or current.st_ctime_ns != source_info.st_ctime_ns
        ):
            msg = f"{source} was changed by another program and was left in place"
            raise SourceChangedError(msg)

    try:
        rename_without_replacing(source, candidate, dst_dir_fd=dir_fd)
    except FileExistsError:
        return None
    except OSError as exc:
        msg = f"cannot move {source} into place: {exc.strerror}"
        raise FileSystemError(msg) from exc

    # Asked of the descriptor again, because some filesystems number a file by
    # its name.
    moved = _existing_entry(candidate, dir_fd)
    if moved is None or not os.path.samestat(moved, os.fstat(source_fd)):
        msg = f"{source} was replaced by another program during the move"
        if moved is not None and not _rename_back(candidate, dir_fd, source):
            msg += f"; the new file is now called {candidate}, in the destination folder"
        raise SourceChangedError(msg)
    return _Placement(moved, renamed=True, by_rename=True)


def _rename_back(name: str, dir_fd: int, source: Path) -> bool:
    """Undo `_rename_into_place`, unless something took the old name since."""
    try:
        rename_without_replacing(name, source, src_dir_fd=dir_fd)
    except (OSError, FileSystemError):
        return False
    return True


def _dispose_or_take_back(
    source: Path,
    source_info: os.stat_result,
    disposal: SourceDisposal,
    claim: MoveClaim,
    *,
    placed: os.stat_result,
    dir_fd: int,
    on_claim: Callable[[MoveClaim], None] | None,
    confirm: Callable[[], None],
) -> Path | None:
    """`_dispose` of a source that ordo has just placed at `claim.destination`.

    If the source cannot be removed, the file is in both places.  `placed` then
    goes again, but only if removing the source was not allowed, which means that
    nothing was done to it, and if another look finds both files as they were.
    After any other error, one from the disk for example, the copy may be the
    better of the two.

    Raises `SourceChangedError` as `_dispose` does, also when it is that second
    look that finds another file.
    """
    try:
        return _dispose(source, disposal, claim, on_claim, confirm)
    except SourceChangedError:
        raise
    except OrdoError as exc:
        failure = exc

    final = claim.destination
    whole = False
    try:
        confirm()
        whole = _opens_as(source, source_info)
    except SourceChangedError:
        raise
    except OrdoError:
        pass
    refused = isinstance(failure.__cause__, PermissionError)
    if whole and refused:
        with suppress(OSError):
            os.unlink(final.name, dir_fd=dir_fd)

    cause = failure.__cause__
    why = cause.strerror if isinstance(cause, OSError) else None
    if isinstance(failure, TrashError) or why is None:
        why = str(failure)
    if _may_be_there(final.name, dir_fd, placed):
        msg = (
            f"the file is at {final}, but it is still at {source} too, "
            f"which could not be removed: {why}"
        )
        raise FileSystemError(msg) from failure
    if not whole:
        raise failure  # It says what became of the file at the destination.
    confirm_can_leave(source)
    msg = f"{source} could not be removed, so it was left in place: {why}"
    raise FileSystemError(msg) from failure


def _opens_as(path: Path, info: os.stat_result) -> bool:
    """Whether opening `path` gives the file `info` describes.

    Unlike a look at the name, this makes a network mount ask its server.
    """
    try:
        fd = open_regular_file(path)
    except OrdoError:
        return False
    try:
        return os.path.samestat(os.fstat(fd), info)
    finally:
        os.close(fd)


def _may_be_there(name: str, dir_fd: int, placed: os.stat_result) -> bool:
    try:
        found = _existing_entry(name, dir_fd)
    except OSError:
        return True
    return found is not None and os.path.samestat(found, placed)


def _dispose(
    source: Path,
    disposal: SourceDisposal,
    claim: MoveClaim,
    on_claim: Callable[[MoveClaim], None] | None,
    confirm: Callable[[], None],
) -> Path | None:
    """Remove the source once its content is safe at the destination.

    Returns where it went if it was trashed, so undo can find it again.
    `confirm` raises if the source is no longer the file that was checked.  It
    is called last, after anything that takes time.
    """

    def announce(trashed_path: Path | None = None) -> None:
        if on_claim is not None:
            on_claim(replace(claim, trash_path=trashed_path))

    if disposal == "trash":
        confirm()  # before anything looks at the name to pick a trash for it
        return trash_file(source, before_move=announce, confirm=confirm).trashed_path
    if claim.deduplicated:
        announce()
    confirm()
    try:
        source.unlink()
    except OSError as exc:
        msg = (
            f"the file is at {claim.destination}, but it is still at {source} too, "
            f"which could not be removed: {exc.strerror}"
        )
        raise FileSystemError(msg) from exc
    return None
