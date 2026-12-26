"""Carrying out a plan, or recording that it was not carried out.

The two-phase protocol lives here:

1. write the operation to the journal as `pending` and commit;
2. move the file;
3. record the outcome.

Everything between steps 1 and 3 is the crash window, and the `pending` row is
what lets `ordo.journal.reconcile` close it after the fact.  Nothing in this
module may touch the filesystem before step 1 has committed.

During step 2 the row also records each change just before it is made: which
name is being taken, or which existing file the source turned out to duplicate.
Afterwards the two are indistinguishable on disk, and undo must never treat a
file that was already there as one ordo put there.

The mode decides how far the protocol runs:

* `shadow`   — stop after recording the plan.  Nothing moves.
* `assisted` — record it as awaiting approval and stop.  `ordo review`
  resumes it later, unless the user already declined this exact move.
* `auto`     — run the whole thing.

The three modes treat a standing rejection differently, on purpose.  `shadow`
records the plan anyway, because shadow means "show me everything you would
do" and there is no queue for a repeat to silt up.  `assisted` suppresses it,
because that is the queue the rejection was about.  `auto` ignores it, because
switching to `auto` is a deliberate grant of authority and honouring a stale
"no" would make auto quietly not-auto with nothing on screen to explain why.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ordo.config.models import Config
from ordo.errors import OrdoError, SafetyError
from ordo.journal.store import Journal, OperationRecord, OperationState, PlannedOperation
from ordo.safety.fsops import MoveClaim, confirm_can_leave, ensure_directory, safe_move

__all__ = ["ExecutionResult", "apply_operation", "execute"]


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """What the executor did, in terms a CLI can report directly."""

    record: OperationRecord
    moved: bool
    final_path: Path | None
    deduplicated: bool = False
    #: The move succeeded, but another program had changed the original by
    #: then, or may still write to it, so what is at the old path was left there.
    source_left: bool = False
    #: The source is a duplicate that was to be deleted, and went to the trash
    #: because the same file is on another device.
    trashed_instead: bool = False
    error: str | None = None

    @property
    def was_recorded_only(self) -> bool:
        return not self.moved and self.error is None

    @property
    def was_declined(self) -> bool:
        """Whether this is a standing rejection rather than anything new.

        Derived from the record's own state so it cannot drift: the executor
        returns the rejected row itself, and nothing was written this time.
        """
        return self.record.state == "rejected"

    @property
    def already_in_place(self) -> bool:
        """Whether the file was already at its destination, so nothing moved."""
        return self.record.state == "in_place"


def execute(
    operation: PlannedOperation,
    *,
    journal: Journal,
    config: Config,
) -> ExecutionResult:
    """Record `operation` and, in `auto` mode, carry it out.

    Raises `HandledElsewhereError`, with nothing recorded or moved, if another
    ordo is carrying out a move of the same file or has just done it.
    """
    if config.mode == "shadow":
        record = _plan(journal, operation, "planned")
        return ExecutionResult(record=record, moved=False, final_path=None)

    if config.mode == "assisted":
        # A rejection is an answer, and re-asking a question somebody already
        # answered is how a queue becomes noise nobody reads.  Only in this
        # mode: `shadow` is "show me everything you would do", and `auto` is a
        # deliberate grant of authority that a stale "no" must not quietly
        # take back.
        declined = journal.standing_rejection(operation)
        if declined is not None:
            return ExecutionResult(record=declined, moved=False, final_path=None)
        record = _plan(journal, operation, "awaiting_approval")
        return ExecutionResult(record=record, moved=False, final_path=None)

    # Phase one: the write-ahead record, committed before anything moves.
    record = journal.record(operation, state="pending")
    return apply_operation(record, journal=journal, config=config)


def _plan(journal: Journal, operation: PlannedOperation, state: OperationState) -> OperationRecord:
    """Record a plan, or return the identical one already waiting.

    A mode that only records is a mode you run repeatedly — scanning the same
    folder twice in shadow is the normal way to use it, and the daemon will do
    it on every rescan.  Writing a fresh row each time says nothing new and
    buries the history it was supposed to be: four files scanned three times
    is twelve rows and four facts.

    Only an *unchanged* plan is reused, so this cannot hide anything.  Edit the
    file or change where it would go and the next scan records that, because
    it is genuinely different news.
    """
    standing = journal.standing_plan(operation, state=state)
    if standing is not None:
        return standing
    return journal.record(operation, state=state)


def apply_operation(
    record: OperationRecord,
    *,
    journal: Journal,
    config: Config,
) -> ExecutionResult:
    """Perform the move for an already-journaled operation.

    Used both by `execute` in auto mode and by `ordo review` when the user
    approves a queued operation, so approval and automation go through exactly
    the same code path.
    """
    if record.state not in ("pending", "awaiting_approval"):
        msg = f"operation {record.id} is {record.state}, not ready to be applied"
        raise OrdoError(msg)

    if record.state == "awaiting_approval" and not journal.claim_for_approval(record.id):
        msg = f"operation {record.id} is no longer waiting for approval"
        raise OrdoError(msg)

    # Held since the row became `pending`, so `ordo doctor` in another terminal
    # does not take this for a move that was interrupted.
    try:
        return _carry_out(record, journal=journal, config=config)
    finally:
        journal.release(record.id)


def _carry_out(record: OperationRecord, *, journal: Journal, config: Config) -> ExecutionResult:
    def note(claim: MoveClaim) -> None:
        journal.mark_claimed(
            record.id,
            destination=claim.destination,
            deduplicated=claim.deduplicated,
            trash_path=claim.trash_path,
            placed_inode=claim.placed_inode,
        )

    try:
        # Before the folder is created for nothing.  In one that exists the file
        # may already be where it belongs, and then it does not have to leave.
        if not record.planned_path.parent.exists():
            confirm_can_leave(record.source_path)
        ensure_directory(record.planned_path.parent, allowed_roots=config.allowed_roots)
        outcome = safe_move(
            record.source_path,
            record.planned_path,
            allowed_roots=config.allowed_roots,
            on_duplicate_disposal=config.safety.duplicate_disposal,
            cross_fs_source_disposal=config.safety.cross_fs_source_disposal,
            on_claim=note,
        )
    except (SafetyError, OrdoError) as exc:
        journal.mark_failed(record.id, str(exc))
        failed = journal.get(record.id)
        assert failed is not None
        return ExecutionResult(record=failed, moved=False, final_path=None, error=str(exc))

    if outcome.already_in_place:
        journal.mark_in_place(record.id, found_at=outcome.destination)
        settled = journal.get(record.id)
        assert settled is not None
        return ExecutionResult(record=settled, moved=False, final_path=outcome.destination)

    journal.mark_applied(
        record.id,
        applied_path=outcome.destination,
        deduplicated=outcome.deduplicated,
        cross_filesystem=outcome.cross_filesystem,
        trash_path=outcome.trash_path,
    )
    applied = journal.get(record.id)
    assert applied is not None

    return ExecutionResult(
        record=applied,
        moved=True,
        final_path=outcome.destination,
        deduplicated=outcome.deduplicated,
        source_left=outcome.source_left,
        trashed_instead=(
            outcome.deduplicated
            and outcome.trash_path is not None
            and config.safety.duplicate_disposal == "unlink"
        ),
    )
