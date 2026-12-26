"""One answer about several moves, of the plan or of the history, for the window.

Each file goes through `ordo.gui.settle` or `ordo.gui.history` by itself, as if it
had been the only one selected.  What is here is which of them an answer counts
for, the walk through them and the words for what became of them, without Qt.

**A move with a warning is not approved together with others.**  A warning is there
to be read before the answer, and nobody reads thirty of them.  It is decided here,
from `PlanRow.warning`, so a new kind of warning needs nothing else.  Rejecting
moves nothing, so there it makes no difference.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from ordo.errors import ConfigError, JournalError, OrdoError
from ordo.gui.history import HistoryRow, undo
from ordo.gui.plan import PlanRow, explain, in_use
from ordo.gui.settle import not_settled, settle

__all__ = [
    "Group",
    "UndoGroup",
    "about",
    "about_undo",
    "only_alone",
    "settle_group",
    "undo_group",
]

_NOT_UNDONE = "Not undone"


def only_alone(row: PlanRow) -> str:
    """Why this move is only approved by itself, or nothing if it is not."""
    return row.warning or ("You rejected this move." if row.state == "rejected" else "")


@dataclass(slots=True)
class Group:
    """The rows an answer is about, by their number in the plan, and what became of them."""

    selected: Mapping[int, PlanRow]
    approve: bool
    #: The ones the answer counts for.
    rows: dict[int, PlanRow] = field(init=False, default_factory=dict)
    #: The ones that need an answer of their own.
    alone: list[PlanRow] = field(init=False, default_factory=list)
    #: How many were taken up, and how many of those did what was asked.
    tried: int = field(init=False, default=0)
    done: int = field(init=False, default=0)
    trashed: int = field(init=False, default=0)
    #: The name and the reason of each one that did not.
    refused: list[str] = field(init=False, default_factory=list)
    unfinished: list[str] = field(init=False, default_factory=list)
    #: What else there is to know, and the names it is about.
    notes: dict[str, list[str]] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        for number, row in self.selected.items():
            if row.operation is None:
                continue
            if self.approve and only_alone(row):
                self.alone.append(row)
            elif self.approve or row.state != "rejected":
                self.rows[number] = row

    @property
    def left_out(self) -> str:
        """How many need an answer of their own and why, in a sentence, or nothing."""
        warned = sum(bool(row.warning) for row in self.alone)
        parts = [f"{warned} with a warning"] if warned else []
        if len(self.alone) > warned:
            parts.append(f"{len(self.alone) - warned} that you rejected")
        return f"Left out of Approve: {' and '.join(parts)}. Answer one at a time." if parts else ""

    def summary(self) -> str:
        """What became of them, in numbers."""
        total = len(self.rows)
        if self.approve:
            parts = [f"Moved {self.done} of {_files(total)}."]
            if self.trashed:
                parts.append(
                    f"To the trash, because the same file was already there: {self.trashed}."
                )
        else:
            parts = [f"Rejected {self.done} of {_moves(total)}."]
        if self.refused:
            parts.append(f"Not {'moved' if self.approve else 'rejected'}: {len(self.refused)}.")
        if self.unfinished:
            parts.append(f"Not finished: {len(self.unfinished)}.")
        if self.refused or self.unfinished:
            parts.append("The reasons are in the box below and in the list.")
        if self.tried < total:
            parts.append(f"Stopped. Left as before: {total - self.tried}.")
        if self.approve and self.done:
            parts.append("Each one that moved has its own Undo in History.")
        parts.append(self.left_out)
        return " ".join(part for part in parts if part)

    def report(self) -> str:
        """The reason of each one that did not do what was asked, and the notes."""
        return _lists(
            {
                "Not moved" if self.approve else "Not rejected": self.refused,
                "Not finished": self.unfinished,
                **self.notes,
                "Left out": _reasons(self.alone),
            }
        )


def about(selected: Mapping[int, PlanRow]) -> tuple[Group, Group, str, str]:
    """What Approve and what Reject would answer, in short, and by name."""
    approve = Group(selected, approve=True)
    reject = Group(selected, approve=False)
    nothing = [row for row in selected.values() if row.operation is None]
    parts = [
        f"Approve moves {_files(len(approve.rows))}." if approve.rows else "",
        f"Reject leaves {_files(len(reject.rows))} where "
        f"{'it is' if len(reject.rows) == 1 else 'they are'}, and ordo remembers that."
        if reject.rows
        else "",
        approve.left_out,
        f"Nothing to approve or reject: {len(nothing)}." if nothing else "",
    ]
    trash = [row.name for row in approve.rows.values() if row.state == "duplicate"]
    names = {
        "Left out of Approve": _reasons(approve.alone),
        "Approve puts these in the trash if the same file is there by then": trash,
        "Nothing to approve or reject": [f"{row.name}: {row.state}" for row in nothing],
    }
    text = f"{len(selected)} files selected."
    lists = _lists(names)
    return approve, reject, " ".join(filter(None, parts)), f"{text}\n{lists}" if lists else text


def settle_group(
    group: Group,
    *,
    config_path: Path,
    journal_path: Path,
    on_file: Callable[[int, str], None],
    on_row: Callable[[int, PlanRow], None],
    cancelled: Callable[[], bool],
) -> None:
    """Do what the person answered about each of `group.rows`, in their order.

    `cancelled` is asked between two files.  A file that fails does not stop the
    others, unless it is the configuration or the history that failed: that is not
    about the file, and the next one would only wait for the same.
    """
    for number, row in group.rows.items():
        if cancelled():
            return
        group.tried += 1
        on_file(group.tried, row.name)
        try:
            settled = settle(
                row, approve=group.approve, config_path=config_path, journal_path=journal_path
            )
        except (OrdoError, OSError, sqlite3.DatabaseError) as exc:
            known = not_settled(row, exc, approve=group.approve, journal_path=journal_path)
            group.unfinished.append(known or f"{row.name}: something went wrong inside ordo.")
            if group.approve:
                reason = known.removeprefix(f"{row.name}: ")
                on_row(number, replace(row, state="not finished", reason=reason))
            if not known:
                raise
            if _concerns_all(exc):
                return
            continue
        except Exception:
            group.unfinished.append(f"{row.name}: something went wrong inside ordo.")
            raise
        on_row(number, settled.row)
        if settled.row.state == ("moved" if group.approve else "rejected"):
            group.done += 1
            group.trashed += settled.trashed
        else:
            now = settled.row
            reason = now.hint if now.state == "in place" else now.reason
            group.refused.append(f"{row.name}: {reason}")
        if settled.note:
            group.notes.setdefault(settled.note, []).append(row.name)


@dataclass(slots=True)
class UndoGroup:
    """The rows of the history to undo, by their number in the list, and what became of them."""

    selected: Mapping[int, HistoryRow]
    #: The ones there is a way back for, in the order to undo them.
    rows: dict[int, HistoryRow] = field(init=False)
    #: What `ordo undo` calls the one that was taken up last, or that is next at first.
    current: int = field(init=False, default=0)
    tried: int = field(init=False, default=0)
    #: What was said about each one that is back.
    back: list[str] = field(init=False, default_factory=list)
    #: The name and the reason of each one that is not.
    refused: list[str] = field(init=False, default_factory=list)
    unfinished: list[str] = field(init=False, default_factory=list)

    def __post_init__(self) -> None:
        # The last one moved goes first, as with `ordo undo --since`: a file that moved
        # twice can only go back the way it came.
        self.rows = dict(
            sorted(
                ((number, row) for number, row in self.selected.items() if row.undoable),
                key=lambda item: (item[1].applied_at, item[1].number),
                reverse=True,
            )
        )
        self.current = next((row.number for row in self.rows.values()), 0)

    @property
    def without_a_way_back(self) -> list[str]:
        return [f"{row.name}: {row.hint}" for row in self.selected.values() if not row.undoable]

    def summary(self) -> str:
        """What became of them, in numbers."""
        parts = [f"Put back {len(self.back)} of {_files(len(self.rows))}."]
        if self.refused:
            parts.append(f"Not put back: {len(self.refused)}.")
        if self.unfinished:
            parts.append(f"Not finished: {len(self.unfinished)}.")
        if self.tried < len(self.rows):
            parts.append(f"Stopped. Left as before: {len(self.rows) - self.tried}.")
        parts.append("The box below says what became of each one.")
        return " ".join(parts)

    def report(self) -> str:
        """What became of each one, the ones to look at first."""
        return _lists(
            {
                "Not put back": self.refused,
                "Not finished": self.unfinished,
                "Put back": self.back,
                "Nothing to undo": self.without_a_way_back,
            }
        )


def about_undo(selected: Mapping[int, HistoryRow]) -> tuple[UndoGroup, str, str]:
    """What Undo would do with these, in short, and by name."""
    group = UndoGroup(selected)
    nothing = group.without_a_way_back
    parts = [
        f"Undo puts {_files(len(group.rows))} back, the last one that moved first."
        if group.rows
        else "",
        f"Nothing to undo: {len(nothing)}." if nothing else "",
    ]
    text = f"{len(selected)} lines selected."
    lists = _lists({"Nothing to undo": nothing})
    return group, " ".join(filter(None, parts)), f"{text}\n{lists}" if lists else text


def undo_group(
    group: UndoGroup,
    *,
    journal_path: Path,
    on_file: Callable[[int, str], None],
    on_row: Callable[[int, HistoryRow], None],
    cancelled: Callable[[], bool],
) -> None:
    """Undo each of `group.rows`, in their order.

    `cancelled` is asked between two files.  One that cannot go back stays where it
    is and does not stop the others.  If the history itself fails, the walk ends.
    """
    for number, row in group.rows.items():
        if cancelled():
            return
        group.tried += 1
        group.current = row.number
        on_file(group.tried, row.name)
        try:
            undone = undo(row, journal_path=journal_path)
        except (OrdoError, OSError, sqlite3.DatabaseError) as exc:
            # What is about one file is a refusal, so this is about all of them.
            known = (
                "another program is using the history of ordo. Nothing was changed. "
                "Try again in a moment."
                if in_use(exc)
                else explain(exc, journal_path)
            )
            reason = known or "something went wrong inside ordo."
            group.unfinished.append(f"{row.name}: {reason}")
            on_row(number, _with_reason(row, reason))
            if not known:
                raise
            return
        except Exception:
            group.unfinished.append(f"{row.name}: something went wrong inside ordo.")
            raise
        if undone.reason:
            group.refused.append(f"{row.name}: {undone.reason}")
            on_row(number, _with_reason(undone.row, undone.reason))
        else:
            group.back.append(undone.message)
            on_row(number, undone.row)


def _with_reason(row: HistoryRow, reason: str) -> HistoryRow:
    """This row, with why its file did not go back among its details."""
    more = tuple(detail for detail in row.more if detail[0] != _NOT_UNDONE)
    return replace(row, more=(*more, (_NOT_UNDONE, reason)))


def _concerns_all(exc: Exception) -> bool:
    # The history is said to fail for the sake of one file too, and has no cause then.
    return isinstance(exc, (ConfigError, sqlite3.Error)) or (
        isinstance(exc, JournalError) and exc.__cause__ is not None
    )


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count} files"


def _moves(count: int) -> str:
    return "1 move" if count == 1 else f"{count} moves"


def _reasons(rows: list[PlanRow]) -> list[str]:
    return [f"{row.name}: {only_alone(row)}" for row in rows]


def _lists(lists: Mapping[str, list[str]]) -> str:
    return "\n".join(
        f"{title}:\n" + "\n".join(f"  {line}" for line in lines)
        for title, lines in lists.items()
        if lines
    )
