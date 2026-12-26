"""Settling an operation that assisted mode queued, or that a person was shown.

Assisted mode's whole value is the gap between deciding and doing — and a gap
is a place where the world changes.  In `auto` the record handed to
`apply_operation` is microseconds old; here it may be a week old, and in the
meantime the file may have been edited, replaced, deleted or filed by hand, and
the category it was going to may have been renamed or pointed somewhere else.
Everything in this module exists because of that gap.

Two rules hold throughout, and they are the two `undo` holds:

* **Verify, then refuse.**  A stale record produces an `ApprovalResult` with a
  `refusal`, never an exception, so a queue of forty can report each one and
  carry on.
* **A refusal writes nothing.**  Deciding whether an operation is still current
  has to be read-only against the journal, because `ordo review --list` and
  `ordo doctor` both ask that question — and an evaluation that changed state
  would mean looking at the queue drains it.

`approve_plan` and `reject_plan` are for the window, where the person answers
while looking at the plan.  It is the answer `ordo review` asks for, so it goes
through the same queue with the same checks, and it counts in every mode.
"""

from __future__ import annotations

import stat
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from ordo.config.models import Config
from ordo.errors import FileSystemError, HashUnavailableError, OrdoError, SafetyError
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.executor import apply_operation, execute
from ordo.pipeline.planner import preview_operation
from ordo.safety.fsops import confirm_can_leave, hash_file
from ordo.safety.paths import resolve_safe_destination

__all__ = [
    "ApprovalOutcome",
    "ApprovalResult",
    "approve_operation",
    "approve_plan",
    "reject_operation",
    "reject_plan",
    "requeue_operation",
    "stale_reason",
]

#: What became of one queued operation.  Five endings rather than a boolean,
#: because "it moved", "it was already there", "you declined it", "it is back in
#: the queue" and "it could not be settled at all" are genuinely different
#: things to report.
ApprovalOutcome = Literal["applied", "in_place", "rejected", "requeued", "refused"]


@dataclass(frozen=True, slots=True)
class ApprovalResult:
    """The outcome of trying to settle one queued operation."""

    #: `None` when a plan was refused before anything was recorded.
    operation_id: int | None
    outcome: ApprovalOutcome
    final_path: Path | None = None
    deduplicated: bool = False
    #: Where a file is still sitting because another program changed it
    #: during the move, or may still be writing to it.
    left_at: Path | None = None
    #: As in `ExecutionResult`.
    trashed_instead: bool = False
    #: The file was a duplicate and was deleted for good, so undo cannot help.
    deleted: bool = False
    refusal: str | None = None

    @property
    def settled(self) -> bool:
        """Whether the operation left the queue."""
        return self.outcome != "refused"


def stale_reason(
    record: OperationRecord | PlannedOperation,
    *,
    config: Config,
    verify_content: bool = True,
) -> str | None:
    """Why this operation can no longer be carried out, or `None`.

    Read-only in every sense: it touches neither the journal nor the
    filesystem beyond `lstat` and a hash.

    The filesystem is checked before the configuration, because the file is
    what the user is being asked about — if it is gone, nothing else matters.

    `verify_content=False` skips the hash and keeps everything else.  It is for
    the callers that are describing the queue rather than acting on it —
    `ordo review --list` and `ordo doctor` — where re-reading every queued file
    in full would turn looking at a backlog into minutes of disk.  Those
    callers say so in what they print.  Approval never uses it.
    """
    return (
        _source_reason(record, verify_content=verify_content)
        or _destination_reason(record, config=config)
        or _stuck_reason(record)
    )


def _stuck_reason(record: OperationRecord | PlannedOperation) -> str | None:
    """Why the file may not be taken out of its folder, or `None`.

    A file that is already where it belongs does not have to be.
    """
    try:
        confirm_can_leave(record.source_path)
    except FileSystemError as exc:
        with suppress(OrdoError, OSError):
            if preview_operation(record).state == "in_place":
                return None
        return str(exc)
    return None


def _source_reason(
    record: OperationRecord | PlannedOperation, *, verify_content: bool
) -> str | None:
    """Why the file itself is no longer the one that was queued, or `None`."""
    try:
        info = record.source_path.lstat()
    except OSError:
        return (
            f"{record.source_path} is no longer there; "
            "it was moved, renamed or removed after ordo planned this"
        )

    if stat.S_ISLNK(info.st_mode):
        return f"{record.source_path} is now a symlink; ordo leaves those where the user put them"
    if not stat.S_ISREG(info.st_mode):
        return f"{record.source_path} is no longer a regular file"

    # A size that no longer matches cannot become a match on closer reading, so
    # this can only ever short-circuit *to* a refusal — never to an approval.
    # That is what makes skipping the hash here safe rather than a shortcut.
    if info.st_size != record.size_bytes:
        return (
            f"{record.source_path} has changed since ordo planned this "
            f"({record.size_bytes} bytes then, {info.st_size} now)"
        )

    return _content_reason(record) if verify_content else None


def _content_reason(record: OperationRecord | PlannedOperation) -> str | None:
    """Why the bytes are no longer the bytes that were queued, or `None`.

    Never mtime: `cp -p`, rsync and several editors preserve it, and the
    premise of assisted mode is a person vouching for a decision about specific
    bytes.
    """
    try:
        digest, _ = hash_file(record.source_path, record.hash_algorithm)
    except HashUnavailableError as exc:
        return (
            f"ordo cannot tell whether {record.source_path} is still the file it planned to move: "
            f"{exc}"
        )
    except (SafetyError, OrdoError, OSError) as exc:
        return f"{record.source_path} could not be read: {exc}"

    if digest != record.content_hash:
        return (
            f"{record.source_path} has changed since ordo planned this; "
            "approving would file a document ordo has not read"
        )
    return None


def _destination_reason(
    record: OperationRecord | PlannedOperation, *, config: Config
) -> str | None:
    """Why where it was going is no longer where it would go, or `None`."""
    try:
        root = config.destination_for(record.category)
    except ValueError:
        return f"category {record.category!r} is no longer declared in your configuration"

    # A pre-flight courtesy, not the enforcement point.  `safe_move` remains
    # the only thing that resolves a destination with no TOCTOU window, and if
    # the two ever disagree it wins and the record is marked failed.  What this
    # catches is the case worth catching early: someone edits a category's
    # `destination`, approves a week-old queue item, and the file is filed
    # where they no longer want it without a word.
    try:
        resolved = resolve_safe_destination(
            root=root,
            filename=record.planned_path.name,
            allowed_roots=config.allowed_roots,
        )
    except SafetyError as exc:
        return str(exc)

    if resolved.parent != record.planned_path.parent:
        return (
            f"category {record.category!r} now goes to {resolved.parent}, "
            f"not {record.planned_path.parent}; scan again to plan it afresh"
        )

    return None


def approve_operation(
    record: OperationRecord,
    *,
    journal: Journal,
    config: Config,
) -> ApprovalResult:
    """Carry out a queued move, if the world still matches the record.

    A refusal leaves the row in the queue rather than marking it failed.
    `mark_failed` says a move was attempted and did not finish; nothing was
    attempted here, and the row still describes a question the user has not
    answered.  The cost is that a stale row lingers — `awaiting_approval` is
    not a terminal state, so retention never sweeps it — which is why every
    place that shows the queue also shows which entries have gone stale.
    """
    if record.state != "awaiting_approval":
        return ApprovalResult(
            record.id,
            outcome="refused",
            refusal=f"only a queued operation can be approved; this one is {record.state}",
        )

    stale = stale_reason(record, config=config)
    if stale is not None:
        return ApprovalResult(record.id, outcome="refused", refusal=stale)
    return _carry_out(record, journal=journal, config=config)


def approve_plan(
    operation: PlannedOperation,
    *,
    journal: Journal,
    config: Config,
) -> ApprovalResult:
    """Carry out a move that a person approved in the plan they were shown.

    A refusal records nothing.  The person may have rejected this same move
    before; approving it is the newer answer, so it is the one that counts.

    Raises `HandledElsewhereError` as `execute` does.
    """
    journal.ensure_not_handled_elsewhere(operation.source_path)
    stale = stale_reason(operation, config=config)
    if stale is not None:
        return ApprovalResult(None, outcome="refused", refusal=stale)

    record = _queued(operation, journal=journal, config=config)
    if record.state == "rejected" and not journal.mark_requeued(record.id):
        return ApprovalResult(
            record.id,
            outcome="refused",
            refusal="something else settled this operation first",
        )
    return _carry_out(record, journal=journal, config=config)


def _queued(operation: PlannedOperation, *, journal: Journal, config: Config) -> OperationRecord:
    """The row that asks about this move, as `assisted` mode would record it.

    It is the rejected one if the person already said no.
    """
    asked = replace(
        operation,
        mode="assisted",
        reasoning=operation.reasoning if config.privacy.keep_reasoning else "",
    )
    assisted = config.model_copy(update={"mode": "assisted"})
    return execute(asked, journal=journal, config=assisted).record


def _carry_out(record: OperationRecord, *, journal: Journal, config: Config) -> ApprovalResult:
    """Take the operation out of the queue and move the file."""
    if not journal.claim_for_approval(record.id):
        return ApprovalResult(
            record.id,
            outcome="refused",
            refusal="something else settled this operation first",
        )

    claimed = journal.get(record.id)
    if claimed is None:  # pragma: no cover — the row was just updated
        return ApprovalResult(
            record.id, outcome="refused", refusal=f"operation {record.id} vanished mid-approval"
        )

    result = apply_operation(claimed, journal=journal, config=config)
    if result.error is not None:
        return ApprovalResult(record.id, outcome="refused", refusal=result.error)

    return ApprovalResult(
        record.id,
        outcome="in_place" if result.already_in_place else "applied",
        final_path=result.final_path,
        deduplicated=result.deduplicated,
        left_at=record.source_path if result.source_left else None,
        trashed_instead=result.trashed_instead,
        deleted=result.deduplicated and result.record.trash_path is None,
    )


def reject_operation(record: OperationRecord, *, journal: Journal) -> ApprovalResult:
    """Decline a queued move, and remember having declined it.

    Nothing on the filesystem is touched — that is the whole content of a
    rejection. What it changes is the future: `Journal.standing_rejection`
    stops assisted mode from proposing the same move again.
    """
    if record.state != "awaiting_approval":
        return ApprovalResult(
            record.id,
            outcome="refused",
            refusal=f"only a queued operation can be rejected; this one is {record.state}",
        )

    if not journal.mark_rejected(record.id):
        return ApprovalResult(
            record.id, outcome="refused", refusal="this operation is no longer queued"
        )
    return ApprovalResult(record.id, outcome="rejected")


def reject_plan(
    operation: PlannedOperation,
    *,
    journal: Journal,
    config: Config,
) -> ApprovalResult:
    """Decline a move in the plan a person was shown, and remember that."""
    record = _queued(operation, journal=journal, config=config)
    if record.state == "rejected":
        return ApprovalResult(record.id, outcome="rejected")
    return reject_operation(record, journal=journal)


def requeue_operation(record: OperationRecord, *, journal: Journal) -> ApprovalResult:
    """Put a rejected operation back in the queue.

    The undo for the only sticky thing `ordo review` does.  A rejection is
    remembered until the file or its destination changes, so a mistyped `r`
    would otherwise have no remedy at all.
    """
    if record.state != "rejected":
        return ApprovalResult(
            record.id,
            outcome="refused",
            refusal=f"only a rejected operation can be requeued; this one is {record.state}",
        )

    if not journal.mark_requeued(record.id):
        return ApprovalResult(
            record.id, outcome="refused", refusal="this operation is no longer rejected"
        )
    return ApprovalResult(record.id, outcome="requeued")
