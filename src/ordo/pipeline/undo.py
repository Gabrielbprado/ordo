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
from dataclasses import dataclass, replace
from pathlib import Path

from ordo.errors import HashUnavailableError, OrdoError, SafetyError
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
    #: Where a file is still sitting although the original is back: another
    #: program changed it meanwhile or may still be writing to it, or it could
    #: not be removed.
    left_at: Path | None = None
    #: Which of these it was, as a sentence that names the file, if that is known.
    left_reason: str | None = None
    #: Where ordo had filed it, if nothing was there and the file came back from
    #: the trash instead.  A copy that was moved, or whose disk is not
    #: connected, may still exist, and ordo cannot tell.
    missing_at: Path | None = None
    refusal: str | None = None


def undo_operation(record: OperationRecord, *, journal: Journal) -> UndoResult:
    """Put the file back where it came from, if that is still safe to do.

    Returns a refusal instead of raising for the ordinary "this is no longer
    reversible" cases, so a bulk undo can report each one and carry on.  Raises
    before touching anything if the journal could not take note of it.
    """
    if record.state != "applied":
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=f"only applied operations can be undone; this one is {record.state}",
        )

    journal.check_writable()  # better to know before the file is back
    undo = _undo_deduplication if record.deduplicated else _undo_move
    try:
        result = undo(record)
    except (OrdoError, OSError) as exc:
        return UndoResult(record.id, reversed_=False, refusal=str(exc))
    # Not a refusal if this fails: the file is back by now.
    if result.reversed_:
        journal.mark_undone(record.id)
    return result


def _unusable_folder(*, leaving: Path, returning_to: Path) -> str | None:
    """Why the file cannot leave one folder for the other, if a permission is why.

    Asked before anything is touched.  A file can be placed in one folder and
    then turn out to be stuck in the other, which would leave it in both.
    """
    folder = _without_access(leaving, os.W_OK | os.X_OK)
    if folder is None:
        folder = _without_access(
            returning_to, os.R_OK | os.W_OK | os.X_OK, to_create=os.W_OK | os.X_OK
        )
    if folder is None:
        return None
    return (
        f"ordo cannot use the folder {folder}; check its permissions and undo again. "
        "Nothing was changed"
    )


def _without_access(folder: Path, needed: int, *, to_create: int | None = None) -> Path | None:
    """The first folder on the way to `folder`, itself included, that keeps ordo out.

    A folder that does not exist keeps nobody out, unless it has to be created:
    `to_create` is then what the last one that does exist must allow.
    """
    last = Path(folder.anchor)
    for step in (*reversed(folder.parents), folder):
        # Told apart from "not allowed to look", because every folder above
        # this one can be entered.
        if not step.is_dir():
            if to_create is None:
                return None
            needed = to_create
            break
        if not os.access(step, os.X_OK):
            return step
        last = step
    return None if os.access(last, needed) else last


def _undo_move(record: OperationRecord) -> UndoResult:
    current = record.final_path
    destination_root = record.source_path.parent

    unusable = _unusable_folder(leaving=current.parent, returning_to=destination_root)
    if unusable is not None:
        return UndoResult(record.id, reversed_=False, refusal=unusable)

    if not os.path.lexists(current):
        done = _undo_without_the_filed_one(record)
        if done is not None:
            return done

    if not current.is_file() or current.is_symlink():
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=f"{current} is no longer there; something moved it after ordo did",
        )

    if not _is_what_ordo_moved(record, current):
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=(
                f"{current} has changed since ordo moved it; "
                "undoing would overwrite work done since then"
            ),
        )

    ensure_directory(destination_root, allowed_roots=[destination_root])
    outcome = safe_move(
        current,
        record.source_path,
        allowed_roots=[destination_root],
        # Some disks cannot say whether a file is in use, and undo has to
        # work there too.  The file goes back, and the other one stays.
        copy_if_in_use=True,
    )
    if outcome.already_in_place and _have_two_names(current, outcome.destination):
        return UndoResult(
            record.id,
            reversed_=False,
            refusal=(
                f"the file is back at {outcome.destination}, but {current} is still there. "
                "Both names are the same file; keep one of them"
            ),
        )
    return UndoResult(
        record.id,
        reversed_=True,
        restored_to=outcome.destination,
        left_at=current if outcome.source_left else None,
        left_reason=outcome.left_reason,
    )


def _undo_without_the_filed_one(record: OperationRecord) -> UndoResult | None:
    """Reverse a move whose file is not where ordo filed it, if that is possible."""
    if _is_back(record):
        return UndoResult(record.id, reversed_=True, restored_to=record.source_path)
    if record.trash_path is not None:
        # The source went to the trash after a move to another disk, because of
        # `cross_fs_source_disposal` or when an interrupted run was cleaned up.
        # The filed one was deleted or moved since, its disk is not connected,
        # or it was that same file on another mount.
        result = _restore_from_trash(record, record.trash_path)
        return replace(result, missing_at=record.final_path) if result.reversed_ else result
    return None


def _is_back(record: OperationRecord) -> bool:
    """Whether the file is where it came from, now that the filed one is gone.

    So it is after an undo that found it under both names, once somebody has
    deleted the filed one.
    """
    original = record.source_path
    return (
        original.is_file() and not original.is_symlink() and _is_what_ordo_moved(record, original)
    )


def _is_what_ordo_moved(record: OperationRecord, path: Path) -> bool:
    try:
        return hash_file(path, record.hash_algorithm)[0] == record.content_hash
    except HashUnavailableError as exc:
        msg = f"ordo cannot tell whether {path} is the file it moved: {exc}. Nothing was changed"
        raise HashUnavailableError(msg) from exc


def _have_two_names(filed: Path, original: Path) -> bool:
    """Whether these paths, which lead to one file, are two names of it.

    An undo that could not remove the filed name leaves two.  So did two scans
    at once, in versions that gave one file two names.  It is only one name if
    the paths differ by a linked folder, or by case on a disk that ignores it.
    Deleting either would delete the file then.
    """
    if filed.stat().st_nlink == 1:
        return False
    if not filed.parent.samefile(original.parent):
        return True
    listed = {path.name for path in original.parent.iterdir()}
    return len({filed.name, original.name} & listed) > 1


def _undo_deduplication(record: OperationRecord) -> UndoResult:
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

    return _restore_from_trash(record, record.trash_path)


def _restore_from_trash(record: OperationRecord, trashed: Path) -> UndoResult:
    unusable = _unusable_folder(leaving=trashed.parent, returning_to=record.source_path.parent)
    if unusable is not None:
        return UndoResult(record.id, reversed_=False, refusal=unusable)

    # One that is gone is told by `restore_from_trash`.
    if os.path.lexists(trashed):
        refusal = _not_what_ordo_trashed(record, trashed)
        if refusal is not None:
            return UndoResult(record.id, reversed_=False, refusal=refusal)

    restored = restore_from_trash(trashed, destination=record.source_path)
    return UndoResult(
        record.id,
        reversed_=True,
        restored_to=restored,
        left_at=trashed if os.path.lexists(trashed) else None,
    )


def _not_what_ordo_trashed(record: OperationRecord, trashed: Path) -> str | None:
    """Why `trashed` cannot be taken for the file ordo sent to the trash, if so.

    Once the trash is emptied, the next file with that name takes the same path.
    """
    unsure = f"ordo cannot tell whether {trashed} is the file it sent to the trash"
    try:
        same = hash_file(trashed, record.hash_algorithm)[0] == record.content_hash
    except SafetyError:  # A link or a folder, and ordo only files regular files.
        same = False
    except OrdoError as exc:
        return f"{unsure}: {exc}. Nothing was changed"
    if same:
        return None
    return (
        f"what is now at {trashed} is not the file that ordo sent to the trash, "
        "so it was left there. Nothing was changed"
    )
