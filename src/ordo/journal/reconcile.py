"""Working out what happened when ordo died mid-operation.

A row left in `pending` means the process wrote its intent, and then stopped
before recording the outcome.  The filesystem holds the answer, and this
module reads it.  A row whose process is still running is not left over, and is
skipped.

The invariant being restored is the one the whole design rests on: **the
content exists in exactly one live place**.  Never zero (lost), never two
(duplicated).  Every branch below either establishes that or reports honestly
that it could not.

One rule outranks it: a file that may have been there before ordo ran is not
ordo's to move or remove.  Where the journal does not show that ordo placed a
file, the source is left where it is, even if that leaves two copies.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Literal

from ordo.errors import HashUnavailableError, LastCopyError, OrdoError, SourceChangedError
from ordo.journal.store import Journal, OperationRecord
from ordo.safety.fsops import (
    HASH_ALGORITHM,
    confirm_can_leave,
    confirm_kept,
    confirm_removable,
    hash_fd,
    hash_file,
    may_delete_duplicate,
    open_regular_file,
    refuse_last_copy,
)
from ordo.safety.mounts import filesystem_type
from ordo.safety.naming import flush_name
from ordo.safety.paths import numbered_variants
from ordo.safety.writers import no_writers
from ordo.trash import trash_file

__all__ = ["ReconcileReport", "ReconcileResult", "reconcile"]

#: How far to look for the numbered variant a crashed move may have claimed.
#: `safe_move` counts upwards from the planned name, so the real destination is
#: always one of the first few.
_VARIANT_SEARCH_DEPTH = 32

#: Temporary files younger than this may belong to a move happening right now
#: in another process, so reconciliation leaves them alone.
_TEMP_GRACE_SECONDS = 3600

#: How much of two files is compared at a time.
_CHUNK = 1024 * 1024

_TEMP_PREFIX = ".ordo-tmp-"

#: The filesystems that number their files anew each time the disk is plugged in.
_FAT_TYPES = frozenset({"vfat", "msdos", "exfat"})

#: The steps in which they keep modification times, rounded down.
_FAT_MTIME_STEPS_NS = (2_000_000_000, 10_000_000)


@dataclass(frozen=True, slots=True)
class ReconcileResult:
    """What reconciliation concluded about one pending operation."""

    operation_id: int
    outcome: str
    detail: str
    #: The operation is settled, and a file another program changed, or may
    #: still be writing to, is still at the old path.
    left_at: Path | None = None
    #: Where a source that was still there went, if it was trashed just now.
    trashed_to: Path | None = None
    #: Where the source is in the trash, if something else has its old name now.
    original_at: Path | None = None
    #: The operation is undone, and `detail` says something the user should know.
    noteworthy: bool = False


@dataclass(slots=True)
class ReconcileReport:
    """The summary of a reconciliation pass."""

    completed: list[ReconcileResult] = field(default_factory=list)
    rolled_back: list[ReconcileResult] = field(default_factory=list)
    unresolved: list[ReconcileResult] = field(default_factory=list)
    #: Not interrupted: another process is carrying these out, so nothing was
    #: done about them and they are not part of `total`.
    running: list[ReconcileResult] = field(default_factory=list)
    removed_temp_files: list[Path] = field(default_factory=list)
    #: Temporary files left where they are, because the journal knows what they
    #: hold and it was found nowhere else.
    only_copies: list[Path] = field(default_factory=list)
    #: Old temporary files left where they are, because the journal does not know
    #: what they hold.
    unknown_files: list[Path] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.completed) + len(self.rolled_back) + len(self.unresolved)

    @property
    def is_clean(self) -> bool:
        return self.total == 0 and not (
            self.removed_temp_files or self.only_copies or self.unknown_files
        )


def reconcile(
    journal: Journal,
    *,
    duplicate_disposal: str = "unlink",
    now: float | None = None,
) -> ReconcileReport:
    """Resolve every interrupted operation against the filesystem.

    `duplicate_disposal` decides what happens to a source that survived a
    crash even though its content is already safe at the destination: unlink
    it (the default, since the bytes are provably preserved) or send it to the
    trash.  One on another device than that content goes to the trash either way.

    Every folder the journal has filed something into is also looked at for a
    copy that never got its name, so that one is reported until it is dealt with.
    """
    report = ReconcileReport()
    #: The operations that were interrupted, by the folders they were filing from
    #: and into.
    interrupted: dict[Path, list[OperationRecord]] = {}
    in_progress: set[Path] = set()

    for listed in journal.pending():
        if not journal.hold(listed.id):
            in_progress |= {listed.source_path.parent, listed.planned_path.parent}
            report.running.append(
                ReconcileResult(listed.id, "running", f"{listed.source_path} is being moved")
            )
            continue
        try:
            # It may have finished between being listed and being held.
            record = journal.get(listed.id)
            if record is not None and record.state == "pending":
                for folder in {record.source_path.parent, record.planned_path.parent}:
                    interrupted.setdefault(folder, []).append(record)
                _resolve_one(journal, record, report, duplicate_disposal=duplicate_disposal)
        except LastCopyError as exc:
            # As a move that was not interrupted ends.
            journal.mark_failed(listed.id, str(exc))
            if exc.trashed_at is None:
                report.rolled_back.append(
                    ReconcileResult(listed.id, "rolled_back", str(exc), noteworthy=True)
                )
            else:
                report.unresolved.append(ReconcileResult(listed.id, "unresolved", str(exc)))
        except HashUnavailableError as exc:
            # Whatever is there was not compared, so nothing was done.  The row
            # stays `pending`, and a pass that has the algorithm settles it.
            message = (
                f"ordo cannot tell whether {listed.source_path} was moved: {exc}. "
                "Nothing was changed"
            )
            report.unresolved.append(ReconcileResult(listed.id, "unresolved", message))
        finally:
            journal.release(listed.id)

    # On FAT a finished copy looks as old as the original in every way, so a
    # directory that something is being moved into, or put back into, has to wait.
    for directory in sorted((journal.destinations() | interrupted.keys()) - in_progress):
        _sweep_temp_files(journal, directory, report, interrupted.get(directory, []), now=now)

    return report


def _resolve_one(
    journal: Journal,
    record: OperationRecord,
    report: ReconcileReport,
    *,
    duplicate_disposal: str,
) -> None:
    """Raises `LastCopyError` if there turns out to be no second copy."""
    source_exists = record.source_path.is_file() and not record.source_path.is_symlink()
    placed = _placed_copy(record)
    landed_at = placed[0] if placed is not None else None
    trashed_at = _in_the_trash(record)
    replaced = (
        trashed_at is not None
        and os.path.lexists(record.source_path)
        and not (source_exists and _holds_content(record, record.source_path))
    )

    if source_exists and not replaced:
        if placed is None or _is_only_name(record.source_path, placed[1]):
            # Nothing was written, or what was written never verified, or what
            # is at the destination is not known to be ordo's.  The source is
            # intact, so this is simply a move that did not happen.
            journal.mark_failed(record.id, "interrupted before the move completed")
            report.rolled_back.append(
                ReconcileResult(record.id, "rolled_back", f"{record.source_path} is untouched")
            )
            return

        # The content reached the destination but the source was never
        # removed.  Verified by hash, so removing it now cannot lose anything.
        try:
            detail, trashed = _dispose_leftover_source(journal, record, *placed, duplicate_disposal)
            left_at = None
        except LastCopyError:
            raise
        except SourceChangedError as exc:
            # It is no longer the file this record describes, or may not be for
            # long, so it is not ours to remove, and the move itself is over.
            detail, trashed, left_at = str(exc), None, record.source_path
        except (OSError, OrdoError) as exc:
            # Both copies are intact.  The row stays `pending`, so the next
            # pass tries again, and the other operations still get their turn.
            message = f"landed at {landed_at}, but {record.source_path} could not be removed: {exc}"
            report.unresolved.append(ReconcileResult(record.id, "unresolved", message))
            return
        journal.mark_applied(record.id, applied_path=placed[0], trash_path=trashed)
        report.completed.append(
            ReconcileResult(
                record.id,
                "completed",
                f"landed at {landed_at}; {detail}",
                left_at=left_at,
                trashed_to=trashed,
            )
        )
        return

    if trashed_at is not None:
        # Stopped after the source went to the trash, and maybe before the
        # other copy was looked at again.
        confirm_kept(
            record.source_path,
            record.final_path,
            trashed_at,
            record.content_hash,
            record.hash_algorithm,
        )

    if placed is not None:
        # The move completed; only the bookkeeping was lost.
        journal.mark_applied(record.id, applied_path=placed[0], trash_path=record.trash_path)
        report.completed.append(
            ReconcileResult(
                record.id,
                "completed",
                f"already at {landed_at}",
                original_at=trashed_at if replaced else None,
            )
        )
        return

    original = _original_copy(record)
    if original is not None:
        # The content is safe, in a file that was there before or that may have
        # been.  Recorded as a de-duplication, because that is what keeps undo
        # from ever treating that file as ordo's to move.
        journal.mark_applied(
            record.id, applied_path=original, deduplicated=True, trash_path=record.trash_path
        )
        report.completed.append(
            ReconcileResult(
                record.id,
                "completed",
                f"already at {original}",
                original_at=trashed_at if replaced else None,
            )
        )
        return

    found_at = _unnamed_copy(record, record.final_path.parent) or trashed_at
    if found_at is not None:
        message = f"{record.source_path} is gone; its content is in {found_at}"
        journal.mark_failed(record.id, message)
        report.unresolved.append(ReconcileResult(record.id, "unresolved", message))
        return

    # Neither location holds the content.  ordo never removes a source before
    # verifying the destination, so something outside ordo moved it.  Say so
    # plainly rather than guessing.
    message = (
        f"neither {record.source_path} nor any variant of {record.planned_path} "
        f"holds the recorded content ({record.hash_algorithm}:{record.content_hash[:12]}); "
        "the file was moved by something other than ordo"
    )
    journal.mark_failed(record.id, message)
    report.unresolved.append(ReconcileResult(record.id, "unresolved", message))


def _in_the_trash(record: OperationRecord) -> Path | None:
    """Where the source is in the trash, if the operation got that far."""
    if record.trash_path is None or _holds_content(record, record.trash_path) is None:
        return None
    return record.trash_path


def _placed_copy(record: OperationRecord) -> tuple[Path, os.stat_result] | None:
    """The file ordo itself put at the destination, if it got that far.

    Only the journal can say.  `safe_move` announces a name before taking it,
    so a row that names none is one where nothing was placed, or one written by
    a version that did not record it.

    Holding the right content is not enough, because somebody else may have
    saved the same document under that name since.  It has to be the very file
    that was announced.  A row that does not say which one that was, or a
    filesystem that renumbers its files, proves nothing, and what is there is
    then left alone, unless it is still one and the same file as the source or
    can only be the source, moved.
    """
    if record.applied_path is None or record.deduplicated:
        return None
    found = _holds_content(record, record.applied_path)
    if found is None:
        return None
    if (
        found.st_ino != record.placed_inode
        and not _is_same_file(record.source_path, found)
        and not _is_moved_source(record, found)
    ):
        return None
    return record.applied_path, found


def _is_moved_source(record: OperationRecord, found: os.stat_result) -> bool:
    """Whether `found` is the source under its new name, going by its date.

    For FAT and exFAT, which number their files anew each time the disk is
    plugged in.  `found` has the recorded content, at a name that was free when
    it was announced.  If the source is gone and its date is on `found`, rounded
    the way those disks do it, then `found` was not saved there separately.

    Unless ordo's own copy still waits under its temporary name.  Then it never
    got the announced one, and somebody else finished the move by hand.
    """
    return (
        record.placed_inode is not None
        and not os.path.lexists(record.source_path)
        and found.st_mtime_ns
        in {record.mtime_ns - record.mtime_ns % step for step in _FAT_MTIME_STEPS_NS}
        and _is_on_fat(found)
        and _unnamed_copy(record, record.final_path.parent) is None
    )


def _is_on_fat(info: os.stat_result) -> bool:
    """Whether the file is on a disk that does not keep its inode numbers."""
    try:
        return filesystem_type(info) in _FAT_TYPES
    except OSError:  # pragma: no cover — /proc missing
        return False


def _unnamed_copy(record: OperationRecord, directory: Path) -> Path | None:
    """A finished copy of the source that never got its name."""
    for path in directory.glob(f"{_TEMP_PREFIX}*"):
        if _holds_content(record, path):
            return path
    return None


def _is_same_file(path: Path, other: os.stat_result) -> bool:
    try:
        return os.path.samestat(path.lstat(), other)
    except OSError:
        return False


def _original_copy(record: OperationRecord) -> Path | None:
    """A destination holding the content that ordo cannot claim to have placed."""
    if record.applied_path is not None:
        return record.applied_path if _holds_content(record, record.applied_path) else None

    # A row from a version that did not say which name it took, so every name
    # it could have taken is looked at.
    directory = record.planned_path.parent
    for name in numbered_variants(record.planned_path.name, limit=_VARIANT_SEARCH_DEPTH):
        if _holds_content(record, directory / name):
            return directory / name
    return None


def _holds_content(record: OperationRecord, path: Path) -> os.stat_result | None:
    """The file at `path`, if it is one with the recorded content.

    Raises `HashUnavailableError` if it may be, but cannot be compared.
    """
    if not path.is_file() or path.is_symlink():
        return None
    try:
        fd = open_regular_file(path)
    except OrdoError:  # pragma: no cover — unreadable entry, treat as absent
        return None
    try:
        info = os.fstat(fd)
        if info.st_size != record.size_bytes:
            return None
        if hash_fd(fd, record.hash_algorithm)[0] == record.content_hash:
            return info
    except HashUnavailableError:
        raise
    except OrdoError:  # pragma: no cover — unreadable entry, treat as absent
        return None
    finally:
        os.close(fd)
    return None


def _is_only_name(source: Path, placed: os.stat_result) -> bool:
    """Whether both paths lead to one file that has no other name.

    A same-filesystem move that stopped halfway also leaves one file under two
    paths, but as two hard links.  With a single link the paths are two routes
    to the same entry, so there is no leftover to clean up.
    """
    return placed.st_nlink == 1 and _is_same_file(source, placed)


def _dispose_leftover_source(
    journal: Journal, record: OperationRecord, placed: Path, kept: os.stat_result, disposal: str
) -> tuple[str, Path | None]:
    """Remove a source whose content is already verified at the destination.

    Returns what was done, and where the source went if it was trashed.  Raises
    `SourceChangedError` if it is not the file the move started from, stops
    being it before it is removed, or may still be written to,
    `FileSystemError` if its folder does not let it go, and `LastCopyError` if
    what is at the destination is not a second copy.
    """

    def note(trashed_path: Path) -> None:
        journal.mark_claimed(
            record.id,
            destination=placed,
            deduplicated=False,
            trash_path=trashed_path,
            placed_inode=record.placed_inode,
        )

    source = record.source_path
    fd = open_regular_file(source)
    try:
        opened = os.fstat(fd)
        linked = os.path.samestat(opened, kept)
        if not linked:
            with no_writers(fd, source):
                pass
        digest, _ = hash_fd(fd, record.hash_algorithm)
        if digest != record.content_hash:
            msg = f"left {source} in place: its content changed since the move began"
            raise SourceChangedError(msg)
        confirm_can_leave(source)
        confirm = partial(confirm_removable, source, opened, placed, kept, source_fd=fd)
        _flush_placed(placed, copied=not linked)

        # A second link to the file that was just placed is not a copy worth
        # keeping, which is why `safe_move` never trashes one either.
        #
        # On another device it may be the source itself, shown by an overlay
        # mounted since.  The journal has the inode number of what was placed and
        # not its device, so it cannot tell that from a copy ordo made.
        if not linked and (disposal == "trash" or not may_delete_duplicate(opened, kept)):
            refuse_last_copy(source, opened, placed)
            trashed = trash_file(source, before_move=note, confirm=confirm).trashed_path
            confirm_kept(source, placed, trashed, digest, record.hash_algorithm)
            return f"leftover source sent to the trash at {trashed}", trashed

        confirm()
        source.unlink()
    finally:
        os.close(fd)
    return "leftover source removed", None


def _flush_placed(placed: Path, *, copied: bool) -> None:
    """Make sure of the name at the destination, which the move may not have done.

    How a copy got its name is not on record, so the way that works on every
    disk is used.
    """
    dir_fd = os.open(placed.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        flush_name(dir_fd, renamed=copied)
    finally:
        os.close(dir_fd)


def _sweep_temp_files(
    journal: Journal,
    directory: Path,
    report: ReconcileReport,
    interrupted: list[OperationRecord],
    *,
    now: float | None = None,
) -> None:
    """Report the last copies among the `.ordo-tmp-*` files, and delete abandoned ones.

    `interrupted` are the operations that were cut off while filing something
    into this folder, or out of it.  Without any, nothing here is deleted.  If
    they were all filing out of it, a finished copy stays too: an `ordo undo` that
    is running now may have made it, and the journal does not say that one runs.

    A temporary file that is only seconds old may belong to a move happening
    right now in another process, so only clearly abandoned ones are removed.
    Its age comes from `st_ctime`: a finished copy already has the date of the
    original, which can be years ago.

    One that may be the last copy of a file is never deleted, however old.  The
    journal forgets, and a disk can come from another computer, so one that the
    journal does not know stays too, unless it is the beginning of a file that
    an interrupted operation was copying and that is still there.  It is
    reported once it is old enough not to be a running move's.
    """
    try:
        found = sorted(directory.glob(f"{_TEMP_PREFIX}*"))
    except OSError:  # pragma: no cover — a disk that went away
        return

    moment = now if now is not None else time.time()
    filing_into = any(record.planned_path.parent == directory for record in interrupted)
    for path in found:
        try:
            holds = _what_it_holds(journal, path)
            info = path.lstat()
            if holds == "only copy":
                report.only_copies.append(path)
                continue
            if moment - info.st_ctime < _TEMP_GRACE_SECONDS:
                continue
            if holds == "unknown" and not any(
                _is_cut_short(record, path, info.st_size) for record in interrupted
            ):
                report.unknown_files.append(path)
                continue
            if holds == "spare copy" and not filing_into:
                continue
            path.unlink()
        except OSError:  # pragma: no cover — raced with another process
            continue
        report.removed_temp_files.append(path)


def _what_it_holds(
    journal: Journal, temporary: Path
) -> Literal["only copy", "spare copy", "unknown"]:
    """What the journal says about `temporary`, and whether another file has the same.

    A copy that was cut short holds nothing the journal knows.  One that cannot
    be read, or not be compared, might be the only one.
    """
    if temporary.is_symlink():
        return "unknown"
    try:
        digest, size = hash_file(temporary)
    except OrdoError:
        return "only copy"
    digests: dict[str, str | None] = {HASH_ALGORITHM: digest}
    unsure = False
    records = []
    for record in journal.with_content(digest, size=size, algorithm=HASH_ALGORITHM):
        algorithm = record.hash_algorithm
        if algorithm not in digests:
            digests[algorithm] = _digest_or_none(temporary, algorithm)
        if digests[algorithm] is None:
            unsure = True
        elif digests[algorithm] == record.content_hash:
            records.append(record)
    if any(map(_is_safe_elsewhere, records)):
        return "spare copy"
    return "only copy" if records or unsure else "unknown"


def _digest_or_none(path: Path, algorithm: str) -> str | None:
    """The digest, or `None` if the file or the algorithm is out of reach."""
    try:
        return hash_file(path, algorithm)[0]
    except OrdoError:
        return None


def _is_cut_short(record: OperationRecord, temporary: Path, size: int) -> bool:
    """Whether `temporary` is the beginning of a source that is still whole."""
    source = record.source_path
    if temporary.is_symlink() or size >= record.size_bytes:
        return False
    try:
        if not _holds_content(record, source):
            return False
    except HashUnavailableError:
        return False
    with source.open("rb") as whole, temporary.open("rb") as part:
        while chunk := part.read(_CHUNK):
            if whole.read(len(chunk)) != chunk:
                return False
    return True


def _is_safe_elsewhere(record: OperationRecord) -> bool:
    known = (record.source_path, record.trash_path)
    return _original_copy(record) is not None or any(
        path is not None and _holds_content(record, path) for path in known
    )
