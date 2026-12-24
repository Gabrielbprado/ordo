"""Working out what happened when ordo died mid-operation.

A row left in `pending` means the process wrote its intent, and then stopped
before recording the outcome.  The filesystem holds the answer, and this
module reads it.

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
from pathlib import Path

from ordo.errors import OrdoError
from ordo.journal.store import Journal, OperationRecord
from ordo.safety.fsops import hash_file
from ordo.safety.paths import numbered_variants
from ordo.trash import trash_file

__all__ = ["ReconcileReport", "ReconcileResult", "reconcile"]

#: How far to look for the numbered variant a crashed move may have claimed.
#: `safe_move` counts upwards from the planned name, so the real destination is
#: always one of the first few.
_VARIANT_SEARCH_DEPTH = 32

#: Temporary files younger than this may belong to a move happening right now
#: in another process, so reconciliation leaves them alone.
_TEMP_GRACE_SECONDS = 3600

_TEMP_PREFIX = ".ordo-tmp-"


@dataclass(frozen=True, slots=True)
class ReconcileResult:
    """What reconciliation concluded about one pending operation."""

    operation_id: int
    outcome: str
    detail: str


@dataclass(slots=True)
class ReconcileReport:
    """The summary of a reconciliation pass."""

    completed: list[ReconcileResult] = field(default_factory=list)
    rolled_back: list[ReconcileResult] = field(default_factory=list)
    unresolved: list[ReconcileResult] = field(default_factory=list)
    removed_temp_files: list[Path] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.completed) + len(self.rolled_back) + len(self.unresolved)

    @property
    def is_clean(self) -> bool:
        return self.total == 0 and not self.removed_temp_files


def reconcile(
    journal: Journal,
    *,
    duplicate_disposal: str = "unlink",
    now: float | None = None,
) -> ReconcileReport:
    """Resolve every `pending` operation against the filesystem.

    `duplicate_disposal` decides what happens to a source that survived a
    crash even though its content is already safe at the destination: unlink
    it (the default, since the bytes are provably preserved) or send it to the
    trash.
    """
    report = ReconcileReport()
    directories: set[Path] = set()

    for record in journal.pending():
        directories.add(record.planned_path.parent)
        _resolve_one(journal, record, report, duplicate_disposal=duplicate_disposal)

    for directory in directories:
        report.removed_temp_files.extend(_sweep_temp_files(directory, now=now))

    return report


def _resolve_one(
    journal: Journal,
    record: OperationRecord,
    report: ReconcileReport,
    *,
    duplicate_disposal: str,
) -> None:
    source_exists = record.source_path.is_file() and not record.source_path.is_symlink()
    placed = _placed_copy(record)

    if source_exists:
        if placed is None or _is_only_name(record.source_path, placed):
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
            detail, trashed = _dispose_leftover_source(record, placed, duplicate_disposal)
        except (OSError, OrdoError) as exc:
            # Both copies are intact.  The row stays `pending`, so the next
            # pass tries again, and the other operations still get their turn.
            message = f"landed at {placed}, but {record.source_path} could not be removed: {exc}"
            report.unresolved.append(ReconcileResult(record.id, "unresolved", message))
            return
        journal.mark_applied(record.id, applied_path=placed, trash_path=trashed)
        report.completed.append(
            ReconcileResult(record.id, "completed", f"landed at {placed}; {detail}")
        )
        return

    if placed is not None:
        # The move completed; only the bookkeeping was lost.
        journal.mark_applied(record.id, applied_path=placed, trash_path=record.trash_path)
        report.completed.append(ReconcileResult(record.id, "completed", f"already at {placed}"))
        return

    original = _original_copy(record)
    if original is not None:
        # The content is safe, in a file that was there before or that may have
        # been.  Recorded as a de-duplication, because that is what keeps undo
        # from ever treating that file as ordo's to move.
        journal.mark_applied(
            record.id, applied_path=original, deduplicated=True, trash_path=record.trash_path
        )
        report.completed.append(ReconcileResult(record.id, "completed", f"already at {original}"))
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


def _placed_copy(record: OperationRecord) -> Path | None:
    """The file ordo itself put at the destination, if it got that far.

    Only the journal can say.  `safe_move` announces a name before taking it,
    so a row that names none is one where nothing was placed, or one written by
    a version that did not record it.
    """
    if record.applied_path is None or record.deduplicated:
        return None
    return record.applied_path if _holds_content(record, record.applied_path) else None


def _original_copy(record: OperationRecord) -> Path | None:
    """A destination holding the content that ordo cannot claim to have placed."""
    if record.applied_path is not None:
        trashed = record.trash_path is not None and _holds_content(record, record.trash_path)
        if record.deduplicated and (trashed or _holds_content(record, record.applied_path)):
            return record.applied_path
        return None

    # A row from a version that did not say which name it took, so every name
    # it could have taken is looked at.
    directory = record.planned_path.parent
    for name in numbered_variants(record.planned_path.name, limit=_VARIANT_SEARCH_DEPTH):
        if _holds_content(record, directory / name):
            return directory / name
    return None


def _holds_content(record: OperationRecord, path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        if path.stat().st_size != record.size_bytes:
            return False
        digest, _ = hash_file(path)
    except (OSError, OrdoError):  # pragma: no cover — unreadable entry, treat as absent
        return False
    return digest == record.content_hash


def _is_only_name(source: Path, placed: Path) -> bool:
    """Whether both paths lead to one file that has no other name.

    A same-filesystem move that stopped halfway also leaves one file under two
    paths, but as two hard links.  With a single link the paths are two routes
    to the same entry, so there is no leftover to clean up.
    """
    info = source.lstat()
    return info.st_nlink == 1 and os.path.samestat(info, placed.lstat())


def _dispose_leftover_source(
    record: OperationRecord, placed: Path, disposal: str
) -> tuple[str, Path | None]:
    """Remove a source whose content is already verified at the destination.

    Returns what was done, and where the source went if it was trashed.
    """
    source = record.source_path
    try:
        digest, _ = hash_file(source)
    except (OSError, OrdoError) as exc:  # pragma: no cover — unreadable source
        return f"left {source} in place ({exc})", None

    if digest != record.content_hash:
        # The source changed since the operation started.  It is no longer the
        # file this record describes, so it is not ours to remove.
        return f"left {source} in place: its content changed since the move began", None

    # A second link to the file that was just placed is not a copy worth
    # keeping, which is why `safe_move` never trashes one either.
    if disposal == "trash" and not source.samefile(placed):
        trashed = trash_file(source).trashed_path
        return f"leftover source sent to the trash at {trashed}", trashed

    source.unlink()
    return "leftover source removed", None


def _sweep_temp_files(directory: Path, *, now: float | None = None) -> list[Path]:
    """Delete abandoned `.ordo-tmp-*` files, leaving recent ones alone.

    A temporary file that is only seconds old may belong to a move happening
    right now in another process, so only clearly abandoned ones are removed.
    """
    if not directory.is_dir():
        return []

    moment = now if now is not None else time.time()
    removed: list[Path] = []
    for path in directory.glob(f"{_TEMP_PREFIX}*"):
        try:
            if moment - path.stat().st_mtime < _TEMP_GRACE_SECONDS:
                continue
            path.unlink()
        except OSError:  # pragma: no cover — raced with another process
            continue
        removed.append(path)
    return removed
