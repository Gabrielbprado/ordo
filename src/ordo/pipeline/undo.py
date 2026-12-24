"""Reversing an operation.

Undo is the feature that makes the rest of ordo safe to try, so it is
deliberately conservative: it verifies that the file it is about to move back
is still the file it moved, and refuses rather than guessing when it is not.

The one place undo widens the allow-list is the destination of the reversal
itself.  It restores to the exact path the file came from, recorded in the
journal before the move happened — not to somewhere a caller chose now.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import OrdoError, SafetyError, TrashError
from ordo.journal.store import Journal, OperationRecord
from ordo.safety.fsops import ensure_directory, hash_file, safe_move
from ordo.trash import restore_from_trash

__all__ = ["UndoResult", "undo_operation"]


@dataclass(frozen=True, slots=True)
class UndoResult:
    """The outcome of trying to reverse one operation."""

    operation_id: int
    reversed_: bool
    restored_to: Path | None = None
    #: Where a file is still sitting because another program changed it while
    #: the original was being restored, or may still be writing to it.
    left_at: Path | None = None
    refusal: str | None = None


def undo_operation(record: OperationRecord, *, journal: Journal) -> UndoResult:
    """Put the file back where it came from, if that is still safe to do.

    Returns a refusal instead of raising for the ordinary "this is no longer
    reversible" cases, so a bulk undo can report each one and carry on.
    """
    if record.state != "applied":
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=f"only applied operations can be undone; this one is {record.state}",
        )

    if record.deduplicated:
        return _undo_deduplication(record, journal=journal)

    return _undo_move(record, journal=journal)


def _undo_move(record: OperationRecord, *, journal: Journal) -> UndoResult:
    current = record.final_path

    if not current.is_file() or current.is_symlink():
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=f"{current} is no longer there; something moved it after ordo did",
        )

    digest, _ = hash_file(current)
    if digest != record.content_hash:
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=(
                f"{current} has changed since ordo moved it; "
                "undoing would overwrite work done since then"
            ),
        )

    destination_root = record.source_path.parent
    try:
        ensure_directory(destination_root, allowed_roots=[destination_root])
        outcome = safe_move(
            current,
            record.source_path,
            allowed_roots=[destination_root],
            # Some disks cannot say whether a file is in use, and undo has to
            # work there too.  The file goes back, and the other one stays.
            copy_if_in_use=True,
        )
    except (SafetyError, OrdoError) as exc:
        return UndoResult(record.id, reversed_=False, refusal=str(exc))

    journal.mark_undone(record.id)
    return UndoResult(
        record.id,
        reversed_=True,
        restored_to=outcome.destination,
        left_at=current if outcome.source_left else None,
    )


def _undo_deduplication(record: OperationRecord, *, journal: Journal) -> UndoResult:
    """Reverse a de-duplication by fetching the source back out of the trash.

    The destination file was never ordo's to begin with — it was already there
    and held identical content — so it stays exactly where it is.
    """
    if record.trash_path is None:
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=(
                "ordo kept no copy of the source, either because "
                'safety.duplicate_disposal is "unlink" or because the run was '
                "interrupted, so there is nothing to restore; "
                f"{record.final_path} may have been there already and is left alone"
            ),
        )

    try:
        restored = restore_from_trash(record.trash_path, destination=record.source_path)
    except TrashError as exc:
        return UndoResult(record.id, reversed_=False, refusal=str(exc))

    journal.mark_undone(record.id)
    return UndoResult(
        record.id,
        reversed_=True,
        restored_to=restored,
        left_at=record.trash_path if os.path.lexists(record.trash_path) else None,
    )
