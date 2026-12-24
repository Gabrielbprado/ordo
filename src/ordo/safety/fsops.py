"""Atomic, non-destructive file movement.

This module works at the syscall level on purpose.  `shutil.move` is exactly
the kind of convenience that loses files: it silently overwrites, it follows
symlinks, and its cross-device fallback is a copy that can leave a truncated
file behind if the process dies halfway.

The guarantees implemented here:

* **Never overwrite.**  Names are claimed with `link()` or `O_EXCL`, so the
  kernel — not a prior existence check — is what rejects a collision.  There
  is no window between "the name is free" and "the name is mine".
* **Never follow a symlink into somewhere else.**  The source is opened with
  `O_NOFOLLOW` and every subsequent operation refers to that file descriptor
  through `/proc/self/fd`, so the file that gets moved is provably the file
  that got inspected and hashed.
* **Never lose data on a crash.**  A cross-device move copies to a temporary
  file, `fsync`s it, links it into place, and only then removes the source.
  A crash at any point leaves the content readable in at least one location.
* **Never delete without proof.**  The source of a cross-device move is
  removed only after the destination's hash has been verified to match.
* **Never mistake a file for its own duplicate.**  Matching content is only a
  duplicate when it is a second file.  Two names for one file are recognised by
  device and inode, and neither name is removed.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat as stat_module
import uuid
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, Protocol

from ordo.errors import FileSystemError, PathEscapeError, SafetyError, SymlinkError
from ordo.safety.forbidden import forbidden_reason
from ordo.safety.paths import numbered_variants
from ordo.trash import trash_file

__all__ = [
    "HASH_ALGORITHM",
    "MoveClaim",
    "MoveOutcome",
    "SourceDisposal",
    "ensure_directory",
    "fd_path",
    "hash_bytes",
    "hash_fd",
    "hash_file",
    "open_regular_file",
    "safe_move",
]

_CHUNK = 1024 * 1024

#: How the source of a cross-device move is disposed of once the copy is
#: verified.  `unlink` is the default: the bytes are provably preserved at the
#: destination, so keeping a second copy in the trash would fill it up for no
#: safety gain.  `trash` is available for people who want the belt as well as
#: the braces.
SourceDisposal = Literal["unlink", "trash"]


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

#: Chosen once at import.  Recorded alongside every hash in the journal, so a
#: machine without the optional blake3 wheel can still read entries written by
#: one that had it.
HASH_ALGORITHM: str = "blake3" if _blake3 is not None else "sha256"


def _new_hasher() -> _Hasher:
    if _blake3 is not None:
        return _blake3()
    return hashlib.sha256()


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


def hash_fd(fd: int) -> tuple[str, int]:
    """Return `(hex digest, bytes read)` for an already-open descriptor.

    A read can fail for ordinary reasons — `EIO` off failing media, `ENXIO` off
    a device that went away mid-move — and those are exactly what
    `FileSystemError` exists to carry.  Letting the bare `OSError` through
    would escape every caller's `except OrdoError` and surface as a traceback.
    """
    hasher = _new_hasher()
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


def hash_file(path: Path) -> tuple[str, int]:
    """Return `(hex digest, size)` for `path`, refusing to follow symlinks."""
    fd = open_regular_file(path)
    try:
        return hash_fd(fd)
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


def _existing_entry(name: str, dir_fd: int) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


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


def _copy_to_temp(source_fd: int, dir_fd: int, mode: int, mtime_ns: int) -> str:
    """Copy the source into a temporary file in `dir_fd` and return its name.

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
        os.fchmod(fd, mode & 0o777)
        os.utime(fd, ns=(mtime_ns, mtime_ns))
        os.fsync(fd)
    except OSError as exc:
        os.close(fd)
        _discard_entry(temp_name, dir_fd)
        msg = f"cannot copy to the destination filesystem: {exc.strerror}"
        raise FileSystemError(msg) from exc
    os.close(fd)
    return temp_name


def _discard_entry(name: str, dir_fd: int) -> None:
    """Roll back an entry we created, without letting the cleanup hide the cause.

    Only ever called while the source is still intact and an error is about to
    be raised, so removing the half-finished destination loses nothing.  If the
    unlink itself fails the filesystem is in worse shape than the error being
    reported — but reporting *that* would replace a precise cause ("no space
    left on device") with a confusing one, and `reconcile` sweeps leftovers
    anyway.
    """
    with suppress(OSError):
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
    on_claim: Callable[[MoveClaim], None] | None = None,
) -> MoveOutcome:
    """Move `source` to `destination`, never overwriting and never losing data.

    `destination` is the *preferred* path; if it is taken, a numbered variant
    is used and `renamed_to_avoid_collision` is set.  If the taken path already
    holds byte-identical content, the move becomes a de-duplication: the source
    is disposed of and `deduplicated` is set.

    If the taken path is the source itself, nothing happens at all and
    `already_in_place` is set.  That covers the same path, the same path
    reached through a symlinked directory, a filesystem that treats the two
    spellings as one name, and a hard link.  A hard link does have a second
    name that could be removed without losing the content, but somebody chose to
    have both, and the file is already where it was going.

    `on_claim` is called with each step just before it is taken, so the caller
    can record it.  If it raises, that step is not taken.

    The caller is responsible for having produced `destination` via
    `resolve_safe_destination`; the allow-list is re-checked here anyway,
    against the directory as actually opened.
    """
    source_fd = open_regular_file(source)
    try:
        source_info = os.fstat(source_fd)
        digest, size = hash_fd(source_fd)
        dir_fd = _open_destination_directory(destination.parent, allowed_roots)

        try:
            same_device = source_info.st_dev == os.fstat(dir_fd).st_dev
            for attempt, candidate in enumerate(
                numbered_variants(destination.name, limit=max_collisions)
            ):
                existing = _existing_entry(candidate, dir_fd)
                if existing is not None:
                    # Identity is settled before content, because any file has
                    # the same content as itself.
                    if os.path.samestat(existing, source_info):
                        return MoveOutcome(
                            source=source,
                            destination=destination.parent / candidate,
                            content_hash=digest,
                            hash_algorithm=HASH_ALGORITHM,
                            size_bytes=size,
                            mtime_ns=source_info.st_mtime_ns,
                            cross_filesystem=False,
                            deduplicated=False,
                            renamed_to_avoid_collision=False,
                            already_in_place=True,
                        )
                    if (
                        stat_module.S_ISREG(existing.st_mode)
                        and existing.st_size == size
                        and _hash_existing(candidate, dir_fd) == digest
                    ):
                        os.close(source_fd)
                        source_fd = -1
                        final = destination.parent / candidate
                        trashed = _dispose(
                            source,
                            on_duplicate_disposal,
                            MoveClaim(final, deduplicated=True),
                            on_claim,
                        )
                        return MoveOutcome(
                            source=source,
                            destination=final,
                            content_hash=digest,
                            hash_algorithm=HASH_ALGORITHM,
                            size_bytes=size,
                            mtime_ns=source_info.st_mtime_ns,
                            cross_filesystem=not same_device,
                            deduplicated=True,
                            renamed_to_avoid_collision=False,
                            trash_path=trashed,
                        )
                    continue

                final = destination.parent / candidate
                claim = MoveClaim(final, deduplicated=False)
                if on_claim is not None:
                    on_claim(claim)
                placed = _place(
                    source_fd=source_fd,
                    candidate=candidate,
                    dir_fd=dir_fd,
                    same_device=same_device,
                    mode=source_info.st_mode,
                    mtime_ns=source_info.st_mtime_ns,
                )
                if not placed:
                    continue  # lost the race for this name; try the next one

                # Durability of the *name*, not the content: the entry is what
                # a crash from here on must find.  It can still fail — EIO, or
                # ENOSPC on a filesystem that journals the directory write.
                try:
                    os.fsync(dir_fd)
                except OSError as exc:
                    _discard_entry(candidate, dir_fd)
                    msg = f"cannot flush the destination directory: {exc.strerror}"
                    raise FileSystemError(msg) from exc

                if not same_device:
                    verified = _hash_existing(candidate, dir_fd)
                    if verified != digest:
                        _discard_entry(candidate, dir_fd)
                        msg = f"copy of {source} to {final} did not verify; source left in place"
                        raise FileSystemError(msg)

                os.close(source_fd)
                source_fd = -1
                trashed = _dispose(
                    source, "unlink" if same_device else cross_fs_source_disposal, claim, on_claim
                )

                return MoveOutcome(
                    source=source,
                    destination=final,
                    content_hash=digest,
                    hash_algorithm=HASH_ALGORITHM,
                    size_bytes=size,
                    mtime_ns=source_info.st_mtime_ns,
                    cross_filesystem=not same_device,
                    deduplicated=False,
                    renamed_to_avoid_collision=attempt > 0,
                    trash_path=trashed,
                )

            msg = f"no free name for {destination} after {max_collisions} attempts"
            raise FileSystemError(msg)
        finally:
            os.close(dir_fd)
    finally:
        if source_fd >= 0:
            os.close(source_fd)


def _place(
    *,
    source_fd: int,
    candidate: str,
    dir_fd: int,
    same_device: bool,
    mode: int,
    mtime_ns: int,
) -> bool:
    """Put the source's content at `dir_fd/candidate`.

    Returns `False` if the name was taken between the check and the attempt,
    which means the caller should try the next candidate.  Raises on anything
    else.
    """
    if same_device:
        try:
            _link_from_fd(source_fd, candidate, dir_fd)
        except FileExistsError:
            return False
        except OSError as exc:
            # EXDEV here would mean st_dev lied; fall through to the copy path
            # rather than trusting the stat over the kernel's own answer.
            if exc.errno != errno.EXDEV:  # pragma: no cover
                msg = f"cannot link into place: {exc.strerror}"
                raise FileSystemError(msg) from exc
        else:
            return True

    temp_name = _copy_to_temp(source_fd, dir_fd, mode, mtime_ns)
    try:
        os.link(temp_name, candidate, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except FileExistsError:
        _discard_entry(temp_name, dir_fd)
        return False
    except OSError as exc:
        _discard_entry(temp_name, dir_fd)
        msg = f"cannot link temporary copy into place: {exc.strerror}"
        raise FileSystemError(msg) from exc
    # The content is at `candidate` now; the temporary name is a second link to
    # it and nothing more.  Failing to drop it would fail a move that already
    # succeeded, so it is left to `reconcile`'s sweep instead.
    _discard_entry(temp_name, dir_fd)
    return True


def _dispose(
    source: Path,
    disposal: SourceDisposal,
    claim: MoveClaim,
    on_claim: Callable[[MoveClaim], None] | None,
) -> Path | None:
    """Remove the source once its content is safe at the destination.

    Returns where it went if it was trashed, so undo can find it again.
    """

    def announce(trashed_path: Path | None = None) -> None:
        if on_claim is not None:
            on_claim(replace(claim, trash_path=trashed_path))

    if disposal == "trash":
        return trash_file(source, before_move=announce).trashed_path
    if claim.deduplicated:
        announce()
    try:
        source.unlink()
    except OSError as exc:
        msg = f"content is safe at the destination but {source} could not be removed: {exc}"
        raise FileSystemError(msg) from exc
    return None
