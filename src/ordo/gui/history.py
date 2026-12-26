"""What ordo has done, and undoing one move of it, for the window.

Several at once are undone here too, one after the other: see `ordo.gui.group`.

The rows are those of `ordo history`, so what was done in the terminal is here
too.  Nothing here decides whether a file may go back: `ordo.pipeline.undo` does.
What is here is the words for its answer, without Qt.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ordo.cli.render import shorten, source_label, undo_left, undone_from_trash
from ordo.gui.plan import in_use, plain, words
from ordo.journal.store import Journal, OperationRecord
from ordo.pipeline.undo import UndoResult, undo_operation

__all__ = ["LISTED", "History", "HistoryRow", "Undone", "read_history", "undo"]

#: How many operations the window lists.  Each one takes time to read, and takes
#: memory for as long as the window is open.
LISTED = 2_000

#: Why there is nothing to undo, for every state but `applied`.
_NOTHING_TO_UNDO = {
    "planned": "This was only a plan, and nothing was moved.",
    "awaiting_approval": "This move is waiting for your answer, and nothing was moved yet.",
    "pending": (
        "This move was interrupted, or ordo is making it right now. "
        "Run ordo doctor in the terminal to find out."
    ),
    "failed": "This move failed, and the file stayed where it was.",
    "undone": "This was already undone.",
    "rejected": "You rejected this move, so the file stayed where it was.",
    "in_place": "It was already where it belongs, so nothing was moved.",
}


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """One operation, ready to be shown."""

    #: What `ordo undo` and `ordo explain` call it.
    number: int
    name: str
    source: str
    destination: str
    when: str
    state: str
    #: What Undo would do, or why there is nothing to undo.
    hint: str
    undoable: bool
    #: When the file moved, as the journal has it, or nothing if it did not.  An
    #: approved move may have been recorded long before that.
    applied_at: str
    #: The rest, for the details of one row: a name for each value.
    more: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class History:
    rows: list[HistoryRow]
    #: Whether there are older ones, which are not in `rows`.
    older: bool = False


@dataclass(frozen=True, slots=True)
class Undone:
    """The row as it is now, and what to tell the person."""

    row: HistoryRow
    message: str
    #: Why the file was not put back, or nothing if it was.
    reason: str = ""


def read_history(journal_path: Path) -> History:
    """The newest operations, the last one first, as `ordo history` lists them."""
    try:
        journal_path.stat()
    except FileNotFoundError:
        return History([])  # looking is no reason to create it
    with Journal(journal_path) as journal:
        records = journal.recent(limit=LISTED + 1)
    return History([_row(record) for record in records[:LISTED]], older=len(records) > LISTED)


def undo(row: HistoryRow, *, journal_path: Path) -> Undone:
    """Undo the operation of `row`, as it is in the history by now."""
    with Journal(journal_path) as journal:
        with journal.transaction():
            pass  # if another program keeps it locked, better to know before the file is back
        record = journal.get(row.number)
        if record is None:
            return _not_undone(row, "it is no longer in the history of ordo")
        row = _row(record)
        if not row.undoable:
            return _not_undone(row, row.hint)
        try:
            result = undo_operation(record, journal=journal)
        except sqlite3.OperationalError as exc:
            if not in_use(exc):
                raise
            return _not_undone(
                row,
                "another program is using the history of ordo, so ordo could not finish. The "
                f"file may be in {row.source} already. Try again in a moment",
            )
        after = journal.get(row.number)
    if not result.reversed_:
        return _not_undone(row, result.refusal or "")
    return Undone(row if after is None else _row(after), _put_back(record, result))


def _not_undone(row: HistoryRow, reason: str) -> Undone:
    reason = f"{plain(reason).removesuffix('.')}."
    return Undone(row, f"{row.name} was not put back: {reason}", reason)


def _put_back(record: OperationRecord, result: UndoResult) -> str:
    restored = result.restored_to or record.source_path
    message = f"Put {plain(record.source_name)} back in {_folder(restored)}"
    if restored.name != record.source_name:
        message += f" as {plain(restored.name)}, because another file has its old name"
    message += "."
    if result.left_at is not None:
        message += f" Warning: {undo_left(result.left_at, result.left_reason)}"
    if result.missing_at is not None:
        message += f" Warning: {undone_from_trash(result.missing_at)}"
    return plain(message)


def _row(record: OperationRecord) -> HistoryRow:
    undoable, hint = _way_back(record)
    more = (
        ("Category", plain(record.category)),
        ("Decided by", source_label(record.decided_by)),
        ("Reason", plain(record.decision_detail)),
        ("What went wrong", plain(record.error or "")),
        ("Moved", _moment(record.applied_at)),
        ("Undone", _moment(record.undone_at)),
        ("Rejected", _moment(record.rejected_at)),
    )
    return HistoryRow(
        number=record.id,
        name=plain(record.source_name),
        source=_folder(record.source_path),
        destination=plain(shorten(record.final_path)),
        when=_moment(record.created_at),
        state="moved" if record.state == "applied" else words(record.state),
        hint=hint,
        undoable=undoable,
        applied_at=record.applied_at or "",
        more=tuple((name, value) for name, value in more if value),
    )


def _way_back(record: OperationRecord) -> tuple[bool, str]:
    """Whether to offer Undo, and what it would do or why not."""
    if record.state != "applied":
        return False, _NOTHING_TO_UNDO[record.state]
    folder = _folder(record.source_path)
    if not record.deduplicated:
        return True, f"Undo puts this file back in {folder}."
    if record.trash_path is None:
        return False, (
            "The same file was already there and ordo kept no copy of this one, so there is "
            "nothing to put back."
        )
    return True, (
        "The same file was already there, so this one went to the trash. "
        f"Undo puts it back in {folder}."
    )


def _folder(path: Path) -> str:
    return plain(shorten(path.parent))


def _moment(recorded: str | None) -> str:
    """A date of the journal, which has them in UTC, as the clock on the wall had it."""
    if recorded is None:
        return ""
    return datetime.fromisoformat(recorded).astimezone().strftime("%Y-%m-%d %H:%M")
