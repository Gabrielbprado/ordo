"""What `ordo scan` would do with a folder, for the window to show.

Every decision comes from the functions `ordo scan` itself uses.  What is here is
the walk through the folder and the words for the result, without Qt.

Nothing is moved, and no operation is recorded: looking at a plan is not a
decision about it.  With a model on, its answers are remembered as they are for
`ordo scan`, or every look would ask the model about every file again.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from ordo.classify.layer import build_content_layer
from ordo.cli.commands.organize import (
    STILL_CHANGING,
    folder_for,
    plan_file,
    preview_file,
)
from ordo.cli.render import shorten, source_label
from ordo.config.loader import load_config
from ordo.config.models import Config
from ordo.errors import FileSystemError, HandledElsewhereError, OrdoError
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.decision import Decision
from ordo.pipeline.planner import PreviewOutcome
from ordo.pipeline.router import SkipReason
from ordo.privacy.retention import enforce_retention
from ordo.safety.firefox import listed_once
from ordo.safety.fsops import may_delete_duplicate
from ordo.visible import one_line

__all__ = ["DELETED_FOR_GOOD", "PlanRow", "PlanSummary", "plain", "plan_folder", "words"]

#: Qt starts a new line at these two, which a terminal does not.
_LINE_BREAKS = {0x2028: "\\u2028", 0x2029: "\\u2029"}

#: What Reject does, at the end of the hint of every move it is offered for.
_REJECT = "Reject leaves it where it is, and ordo remembers that."

#: Said about every move when `duplicate_disposal` is "unlink", because the same
#: file can get there between the plan and the click.  `ordo undo` cannot help then.
DELETED_FOR_GOOD = (
    "If the same file is already at the destination by then, on the same device, "
    "Approve deletes this one for good."
)

#: What a state means, for the ones whose name does not say why.
_STATE_REASONS = {
    "collision": "Another file has the name it would get, so it gets a number.",
    "duplicate": "The same file is already there.",
    "in_place": "It is already where it belongs.",
}


def plain(text: str) -> str:
    """Text for the window: in one line, with nothing in it left to obey."""
    return one_line(text).translate(_LINE_BREAKS)


def words(code: str) -> str:
    """`in_place` as it is said in a sentence."""
    return code.replace("_", " ")


@dataclass(frozen=True, slots=True)
class PlanRow:
    """One file of the plan, ready to be shown."""

    name: str
    new_name: str
    destination: str
    #: What `ordo scan` calls it for the same file.
    state: str
    reason: str
    #: As in `ordo run`, for the details of one file.
    category: str = ""
    decided_by: str = ""
    #: What Approve and Reject would do, or why there is nothing to approve.
    hint: str = ""
    #: The move the person can approve or reject, if there is one.
    operation: PlannedOperation | None = None
    #: That Approve may delete this file for good, if it may.
    warning: str = ""

    def rejected(self) -> PlanRow:
        """This row once the person has said no to its move."""
        return replace(
            self,
            state="rejected",
            hint=f"You rejected this move. {self.hint.removesuffix(_REJECT)}".rstrip(),
        )


@dataclass(slots=True)
class PlanSummary:
    """What is not a row of the plan, and how the walk ended."""

    files: int = 0
    elsewhere: int = 0
    failures: int = 0
    unfinished: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    cancelled: bool = False
    #: What `retention_days` removed, if anything.
    retention: str = ""


def plan_folder(
    directory: Path,
    *,
    config_path: Path,
    state_dir: Path,
    journal_path: Path,
    on_row: Callable[[PlanRow], None],
    on_progress: Callable[[int, int], None],
    on_scan: Callable[[int, int], None],
    cancelled: Callable[[], bool],
) -> PlanSummary:
    """Work out the plan for `directory`, one file at a time.

    The configuration is read again each time, so that a change to it counts
    without closing the window.  `cancelled` is asked between two files.

    `on_progress` and `on_scan` get how many files are done and how many there
    are.  The second is called when the next one is a scan, which takes seconds.
    """
    summary = PlanSummary()
    config = load_config(config_path)
    directory = directory.expanduser().resolve()
    try:
        paths = sorted(directory.iterdir())
    except OSError as exc:
        msg = f"cannot read {shorten(directory)}: {exc.strerror}"
        raise FileSystemError(msg) from exc

    folder = folder_for(config, directory)
    planned_targets: dict[Path, tuple[int, str]] = {}
    done = 0
    with Journal(journal_path) as journal, listed_once(directory):
        content = build_content_layer(
            config, journal, state_dir=state_dir, on_scan=lambda: on_scan(done, len(paths))
        )
        if content is not None and content.model is not None:
            # Answers of the model may be written below, so this is one of the
            # commands that keep `retention_days`.  Otherwise nothing is
            # written, and looking at a plan is no reason to delete history.
            report = enforce_retention(journal, config)
            if report is not None:
                summary.retention = (
                    f"Removed {report.operations} operation(s) and {report.classifications} "
                    f"remembered classification(s) older than {config.journal.retention_days} days."
                )
        for done, path in enumerate(paths):
            if cancelled():
                summary.cancelled = True
                break
            on_progress(done, len(paths))
            decision: Decision | None = None
            try:
                planned = plan_file(
                    path, journal=journal, config=config, folder=folder, content=content
                )
                if isinstance(planned, SkipReason):
                    if planned.code == STILL_CHANGING:
                        summary.unfinished += 1
                        on_row(_left_alone(path, "still changing", planned.detail))
                    else:
                        summary.skipped[planned.code] = summary.skipped.get(planned.code, 0) + 1
                    continue
                decision = planned.decision
                rejected = journal.standing_rejection(planned.operation) is not None
                preview = preview_file(
                    planned.operation,
                    journal=journal,
                    # A move that was rejected keeps no name from the others.
                    planned_targets=dict(planned_targets) if rejected else planned_targets,
                )
            except HandledElsewhereError:
                summary.elsewhere += 1
                continue
            except (OrdoError, OSError) as exc:
                summary.failures += 1
                on_row(_left_alone(path, "error", str(exc)))
                continue
            summary.files += 1
            row = _row(path, decision, preview, planned.operation, config)
            on_row(row.rejected() if rejected and row.operation is not None else row)
    return summary


def _left_alone(path: Path, state: str, reason: str) -> PlanRow:
    reason = plain(reason)
    return PlanRow(
        plain(path.name),
        "",
        "",
        words(state),
        reason,
        hint=f"There is no move to approve or reject: {reason}",
    )


def _row(
    path: Path,
    decision: Decision,
    preview: PreviewOutcome,
    operation: PlannedOperation,
    config: Config,
) -> PlanRow:
    if preview.state == "in_use":
        return _left_alone(path, preview.state, preview.reason or "")
    new_name = plain(preview.final_path.name)
    destination = plain(shorten(preview.final_path.parent))
    parts = (_STATE_REASONS.get(preview.state), decision.detail, decision.reasoning)
    return PlanRow(
        name=plain(path.name),
        new_name=new_name,
        destination=destination,
        state=words(preview.state),
        reason=plain(" ".join(part for part in parts if part)),
        category=plain(decision.category),
        decided_by=source_label(decision.decided_by),
        hint=_hint(preview, operation, destination, new_name, config),
        operation=None if preview.state == "in_place" else operation,
        warning=_warning(preview, operation, config),
    )


def _warning(preview: PreviewOutcome, operation: PlannedOperation, config: Config) -> str:
    if preview.state == "in_place" or config.safety.duplicate_disposal != "unlink":
        return ""
    if _already_there(preview) and not _on_another_device(preview, operation):
        return "The same file is already there, so Approve deletes this one for good."
    return DELETED_FOR_GOOD


def _already_there(preview: PreviewOutcome) -> bool:
    """The same file may also be in this plan, and not have been approved."""
    return preview.state == "duplicate" and os.path.lexists(preview.final_path)


def _on_another_device(preview: PreviewOutcome, operation: PlannedOperation) -> bool:
    """Whether `duplicate_disposal = "unlink"` would not delete this file now."""
    try:
        source, kept = operation.source_path.lstat(), preview.final_path.lstat()
    except OSError:
        return False
    return not may_delete_duplicate(source, kept)


def _hint(
    preview: PreviewOutcome,
    operation: PlannedOperation,
    destination: str,
    new_name: str,
    config: Config,
) -> str:
    if preview.state == "in_place":
        return "There is no move to approve or reject: it is already where it belongs."
    for_good = config.safety.duplicate_disposal == "unlink"
    approve = f"Approve moves this file to {destination} as {new_name}."
    if preview.state == "collision":
        approve += " If the name is free by then, it gets no number."
    if _already_there(preview):
        where = "already there"
        if for_good:
            if not _on_another_device(preview, operation):
                return _REJECT  # `_warning` says the rest
            where = "already there, on another device"
        approve = f"The same file is {where}, so Approve puts this one in the trash."
    elif preview.state == "duplicate" and not for_good:
        approve += " If the same file is there by then, Approve puts this one in the trash."
    return f"{approve} {_REJECT}"
