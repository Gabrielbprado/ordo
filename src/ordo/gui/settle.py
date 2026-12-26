"""Approving or rejecting one move of the plan, for the window.

Nothing here moves a file.  `ordo.pipeline.approval` does, after the checks of
`ordo review`, and records it where `ordo history` and `ordo undo` look.  What is
here is the last look at whether the file is still being written, and the words
for what happened, without Qt.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path

from ordo.cli.commands.organize import folder_for
from ordo.cli.render import shorten
from ordo.config.loader import load_config
from ordo.config.models import Config
from ordo.errors import ConfigError
from ordo.gui.plan import (
    DELETED_FOR_GOOD,
    DELETED_NOW,
    PlanRow,
    explain,
    in_use,
    plain,
    warns_of_deleting,
)
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.approval import ApprovalResult, approve_plan, reject_plan
from ordo.pipeline.router import may_still_change

__all__ = ["Settled", "not_settled", "settle"]


@dataclass(frozen=True, slots=True)
class Settled:
    """The row as it is now, and what to tell the person."""

    row: PlanRow
    message: str
    #: What to know besides that it was done, for a list of the files it is true of.
    note: str = ""
    trashed: bool = False


def settle(row: PlanRow, *, approve: bool, config_path: Path, journal_path: Path) -> Settled:
    """Do what the person answered about the move of `row`.

    The configuration is read again, so what it allows now is what counts.  Its
    `mode` does not: the person is looking at this very move and has answered.
    """
    operation = row.operation
    if operation is None:
        return Settled(row, row.hint)
    config = load_config(config_path)
    if approve and config.safety.duplicate_disposal == "unlink" and not warns_of_deleting(row):
        return _not_warned(row)
    with Journal(journal_path) as journal:
        if not approve:
            result = reject_plan(operation, journal=journal, config=config)
        elif may_still_change(
            operation.source_path, folder_for(config, operation.source_path.parent)
        ):
            return _not_moved(row, "it may still be changing. Try again in a moment.")
        else:
            result = approve_plan(operation, journal=journal, config=config)
    return _settled(row, operation, result, config)


def not_settled(row: PlanRow, exc: Exception, *, approve: bool, journal_path: Path) -> str:
    """What to say when `settle` ended in `exc`, or nothing if it is a mistake in ordo."""
    if in_use(exc):
        return f"{row.name}: another program is using the history of ordo, so " + (
            "ordo could not finish. The file may have been moved already. Run ordo doctor "
            "in the terminal to find out."
            if approve
            else "your answer was not saved. Try again in a moment."
        )
    known = explain(exc, journal_path)
    if not known or isinstance(exc, ConfigError):
        return known
    if isinstance(exc, sqlite3.Error) and row.operation is not None:
        # SQLite itself failed, which can happen after the move too.
        here = os.path.lexists(row.operation.source_path)
        known += (
            " The file is still where it was." if here else " The file may have been moved already."
        )
    return f"{row.name}: {known}"


def _settled(
    row: PlanRow, operation: PlannedOperation, result: ApprovalResult, config: Config
) -> Settled:
    if result.outcome == "rejected":
        note = ""
        message = (
            f"Rejected. {row.name} stays where it is, and ordo remembers this until the "
            "file or its destination changes."
        )
        if config.mode == "auto":
            message += (
                " Your configuration is in auto mode, where ordo scan --apply moves it anyway."
            )
            note = "Your configuration is in auto mode, where ordo scan --apply moves these anyway"
        return Settled(row.rejected(), message, note)
    if result.final_path is None:
        # What the file is called comes first in the sentence, so not again here.
        # Further on in the reason, only the path tells it from another file.
        reason = result.refusal or ""
        if reason.startswith(f"{operation.source_path} "):
            reason = f"it{reason.removeprefix(str(operation.source_path))}"
        return _not_moved(row, plain(reason))

    row = replace(
        row,
        new_name=plain(result.final_path.name),
        destination=plain(shorten(result.final_path.parent)),
        operation=None,
        warning="",
    )
    if result.outcome == "in_place":
        hint = "It was already where it belongs, so nothing was moved."
        return Settled(replace(row, state="in place", hint=hint), f"{row.name}: {hint}")

    undo = f"To put it back, select number {result.operation_id} in History and press Undo."
    if not result.deduplicated:
        message = f"Moved {row.name} to {row.destination} as {row.new_name}. {undo}"
        hint = f"This file was moved. {undo}"
    elif result.trashed_instead:
        hint = (
            "The same file was already there, on another device, so this one went to the "
            f"trash. {undo}"
        )
        message = f"{row.name}: {hint}"
    elif config.safety.duplicate_disposal == "trash":
        hint = f"The same file was already there, so this one went to the trash. {undo}"
        message = f"{row.name}: {hint}"
    else:
        hint = (
            "The same file was already there, so this one was deleted, as your configuration says."
        )
        message = f"{row.name}: {hint}"
    note = ""
    if result.left_at is not None:
        note = (
            "Another program changed the original or may still be writing to it, so there is "
            f"still a file at {plain(shorten(result.left_at))}"
        )
        message += f" {note}."
    trashed = result.deduplicated and not result.deleted
    return Settled(replace(row, state="moved", hint=hint), message, note, trashed)


def _not_warned(row: PlanRow) -> Settled:
    """Approve could delete this file for good, and the plan did not say so."""
    reason = (
        "your configuration now deletes a file for good if the same file is already "
        "at its destination, on the same device, and this plan did not say so."
    )
    return Settled(
        replace(
            row,
            state="not moved",
            reason=reason,
            hint="Approve and Reject are off because your configuration has changed. "
            "Choose the folder again for a new plan.",
            operation=None,
        ),
        f"{row.name} was not moved: {reason} Choose the folder again for a new plan.",
    )


def _not_moved(row: PlanRow, reason: str) -> Settled:
    """The move did not happen.  It can be tried again, with the same checks."""
    return Settled(
        replace(
            row,
            state="not moved",
            reason=reason,
            hint="Approve tries again. For a new plan, choose the folder again.",
            warning=row.warning.replace(DELETED_NOW, DELETED_FOR_GOOD),
        ),
        f"{row.name} was not moved: {reason}",
    )
