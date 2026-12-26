"""One answer about several moves of the plan, for the window.

Each file goes through `ordo.gui.settle` by itself, as if it had been the only one
selected.  What is here is which of them an answer counts for, the walk through
them and the words for what became of them, without Qt.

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
from ordo.gui.plan import PlanRow
from ordo.gui.settle import not_settled, settle

__all__ = ["Group", "about", "only_alone", "settle_group"]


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
