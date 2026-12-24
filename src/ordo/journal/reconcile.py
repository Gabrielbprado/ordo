"""Working out what happened when ordo died mid-operation.

A row left in `pending` means the process wrote its intent, and then stopped
before recording the outcome.  The filesystem holds the answer, and this
module reads it.

The invariant being restored is the one the whole design rests on: **the
content exists in exactly one live place**.  Never zero (lost), never two
(duplicated).  Every branch below either establishes that or reports honestly
that it could not.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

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
    landed = _find_landed_copy(record)
    source_exists = record.source_path.is_file() and not record.source_path.is_symlink()

    if landed is not None and not source_exists:
        # The move completed; only the bookkeeping was lost.
        journal.mark_applied(record.id, applied_path=landed)
        report.completed.append(ReconcileResult(record.id, "completed", f"already at {landed}"))
        return

    if landed is not None and source_exists and _is_only_name(record.source_path, landed):
        # What was found is the source itself, not a copy of it.
        journal.mark_failed(record.id, "interrupted before the move completed")
        report.rolled_back.append(
            ReconcileResult(record.id, "rolled_back", f"{record.source_path} is untouched")
        )
        return

    if landed is not None and source_exists:
        # The content reached the destination but the source was never
        # removed.  Verified by hash, so removing it now cannot lose anything.
        detail = _dispose_leftover_source(record, duplicate_disposal)
        journal.mark_applied(record.id, applied_path=landed)
        report.completed.append(
            ReconcileResult(record.id, "completed", f"landed at {landed}; {detail}")
        )
        return

    if source_exists:
        # Nothing was written, or what was written never verified.  The source
        # is intact, so this is simply a move that did not happen.
        journal.mark_failed(record.id, "interrupted before the move completed")
        report.rolled_back.append(
            ReconcileResult(record.id, "rolled_back", f"{record.source_path} is untouched")
        )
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


def _find_landed_copy(record: OperationRecord) -> Path | None:
    """Return the destination variant holding the recorded content, if any."""
    directory = record.planned_path.parent
    if not directory.is_dir():
        return None

    for name in numbered_variants(record.planned_path.name, limit=_VARIANT_SEARCH_DEPTH):
        candidate = directory / name
        if not candidate.is_file() or candidate.is_symlink():
            continue
        try:
            if candidate.stat().st_size != record.size_bytes:
                continue
            digest, _ = hash_file(candidate)
        except OSError:  # pragma: no cover — unreadable entry, treat as absent
            continue
        if digest == record.content_hash:
            return candidate
    return None


def _is_only_name(source: Path, landed: Path) -> bool:
    """Whether both paths lead to one file that has no other name.

    A same-filesystem move that stopped halfway also leaves one file under two
    paths, but as two hard links.  With a single link the paths are two routes
    to the same entry, so there is no leftover to clean up.
    """
    info = source.lstat()
    return info.st_nlink == 1 and os.path.samestat(info, landed.lstat())


def _dispose_leftover_source(record: OperationRecord, disposal: str) -> str:
    """Remove a source whose content is already verified at the destination."""
    try:
        digest, _ = hash_file(record.source_path)
    except OSError as exc:  # pragma: no cover — unreadable source
        return f"left {record.source_path} in place ({exc})"

    if digest != record.content_hash:
        # The source changed since the operation started.  It is no longer the
        # file this record describes, so it is not ours to remove.
        return f"left {record.source_path} in place: its content changed since the move began"

    if disposal == "trash":
        entry = trash_file(record.source_path)
        return f"leftover source sent to the trash at {entry.trashed_path}"

    record.source_path.unlink()
    return "leftover source removed"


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
