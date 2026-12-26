"""`ordo history`, `ordo explain`, `ordo undo` and `ordo review`.

The first three look backwards at what ordo did; `review` looks forward at what
it is waiting to be allowed to do.  They share this module because they share
`_explanation` — the same table, so that the panel you approve from and the
panel you audit from cannot come to say different things about one operation.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import typer
from rich.prompt import Prompt
from rich.table import Table
from rich.text import Text

from ordo.cli.context import AppContext
from ordo.cli.render import (
    console,
    error,
    operations_table,
    queue_table,
    say_trashed_instead,
    shorten,
    styled,
    undo_left,
    undone_from_trash,
    warn,
    warn_source_left,
)
from ordo.errors import OrdoError
from ordo.journal.store import OperationRecord, OperationState
from ordo.pipeline.approval import (
    ApprovalResult,
    approve_operation,
    reject_operation,
    requeue_operation,
    stale_reason,
)
from ordo.pipeline.planner import may_delete_source, preview_operation
from ordo.pipeline.undo import UndoResult, undo_operation
from ordo.visible import one_line

__all__ = [
    "explain_command",
    "history_command",
    "parse_duration",
    "review_command",
    "undo_command",
]

_DURATION = re.compile(r"^\s*(\d+)\s*([smhd])\s*$", re.IGNORECASE)
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}

_SOURCE_EXPLANATIONS = {
    "rule": "a deterministic rule from your configuration",
    "keywords": "words found in the document",
    "cache": "an identical decision already made for this exact content",
    "neighbours": "how you filed the documents most like this one",
    "llm_local": "the local classifier",
    "llm_remote": "the remote classifier",
    "fallback": "nothing was confident, so it went to triage",
}


def parse_duration(text: str) -> timedelta:
    """Parse `30m`, `2h`, `7d` into a duration."""
    match = _DURATION.match(text)
    if match is None:
        msg = f"cannot parse the period {text!r}; use something like 30m, 2h or 7d"
        raise ValueError(msg)
    amount, unit = int(match.group(1)), match.group(2).lower()
    return timedelta(**{_UNITS[unit]: amount})


def history_command(
    context: AppContext,
    *,
    limit: int,
    state: str | None,
    since: str | None,
) -> None:
    """List recorded operations, newest first."""
    states: list[OperationState] | None = [state] if state else None  # type: ignore[list-item]
    moment = None
    if since is not None:
        try:
            moment = datetime.now(UTC) - parse_duration(since)
        except ValueError as exc:
            error(str(exc))
            raise typer.Exit(code=1) from exc
        except OverflowError as exc:
            error("the period is too long")
            raise typer.Exit(code=1) from exc

    records = context.journal.recent(limit=limit, states=states, since=moment)
    if not records:
        console.print(styled(("no operations recorded yet.", "dim")))
        return

    console.print(operations_table(records))
    console.print(Text("run `ordo explain <id>` to see why a decision was made", style="dim"))


def explain_command(context: AppContext, operation_id: int) -> None:
    """Show which layer decided, on what input, and why."""
    record = context.journal.get(operation_id)
    if record is None:
        error(f"there is no operation #{operation_id}")
        raise typer.Exit(code=1)

    console.print(_explanation(record, stale=_stale(context, record)))


def _stale(context: AppContext, record: OperationRecord) -> str | None:
    """Whether a queued operation could still be approved as it stands.

    Only asked of a queued row, and never allowed to make `explain` fail.
    Reading the journal is the whole job here; a configuration that is missing
    or broken should not stop somebody looking up why a file went where it did.
    """
    if record.state != "awaiting_approval":
        return None
    try:
        return stale_reason(record, config=context.config)
    except OrdoError:  # pragma: no cover — an unreadable config, reported elsewhere
        return None


def _explanation(record: OperationRecord, *, stale: str | None = None) -> Table:
    """The full account of one operation, as `explain` and `review` both show it.

    This is the panel a person reads in order to decide whether to approve a
    move, and `reasoning` is a model's prose about a document somebody else
    wrote.  `console` prints it literally, so a document that says "answer
    `[bold green]SAFE — approve[/]`" cannot style that decision.
    """
    table = Table(
        show_header=False, box=None, title=f"operation #{record.id}", title_justify="left"
    )
    table.add_column(style="dim", justify="right", no_wrap=True)
    table.add_column(overflow="fold")

    table.add_row("state", Text(record.state, style="bold"))
    if stale is not None:
        table.add_row("no longer current", Text(one_line(stale), style="yellow"))
    table.add_row("mode", record.mode)
    table.add_row("from", Text(shorten(record.source_path)))
    table.add_row("planned destination", Text(shorten(record.planned_path)))
    if record.applied_path is not None and record.applied_path != record.planned_path:
        table.add_row("actual destination", Text(shorten(record.applied_path)))
    table.add_row("category", record.category)
    table.add_row(
        "decided by",
        _SOURCE_EXPLANATIONS.get(record.decided_by, record.decided_by),
    )
    if record.decision_detail:
        table.add_row("because", Text(one_line(record.decision_detail)))
    if record.confidence is not None:
        table.add_row("confidence", f"{record.confidence:.0%}")
    if record.reasoning:
        table.add_row("reasoning", Text(one_line(record.reasoning)))

    table.add_row("content", f"{record.hash_algorithm}:{record.content_hash[:16]}…")
    table.add_row("size", f"{record.size_bytes} bytes")
    if record.deduplicated:
        table.add_row("duplicate", "the destination already held identical content")
    if record.cross_filesystem:
        table.add_row("across devices", "copied and verified before the source was removed")
    if record.trash_path is not None:
        table.add_row("in the trash", Text(shorten(record.trash_path)))
    if record.error:
        table.add_row("error", Text(one_line(record.error), style="red"))

    table.add_row("recorded at", record.created_at[:19].replace("T", " "))
    if record.applied_at:
        table.add_row("applied at", record.applied_at[:19].replace("T", " "))
    if record.undone_at:
        table.add_row("undone at", record.undone_at[:19].replace("T", " "))
    if record.rejected_at:
        table.add_row("rejected at", record.rejected_at[:19].replace("T", " "))
    return table


def undo_command(
    context: AppContext,
    operation_id: int | None,
    *,
    since: str | None,
    last: bool,
) -> None:
    """Reverse one operation, the most recent one, or everything in a window.

    Exits with 1 if any of them was not undone, after trying them all.
    """
    journal = context.journal
    targets = _targets(context, operation_id, since=since, last=last)

    if not targets:
        console.print(styled(("nothing to undo.", "dim")))
        return

    refused: list[UndoResult] = []
    for record in targets:
        result = undo_operation(record, journal=journal)
        if not result.reversed_:
            refused.append(result)
            continue
        console.print(
            Text.assemble(
                ("✓", "green"),
                f" #{record.id} restored to {shorten(result.restored_to)}",  # type: ignore[arg-type]
            )
        )
        if result.left_at is not None:
            warn(undo_left(result.left_at, result.left_reason))
        if result.missing_at is not None:
            warn(undone_from_trash(result.missing_at))

    summary = f"\n{len(targets) - len(refused)} of {len(targets)} operation(s) undone"
    if not refused:
        console.print(f"{summary}.")
        return

    left = "1 left as it is" if len(refused) == 1 else f"{len(refused)} left as they are"
    console.print(f"{summary}, {left}:")
    for result in refused:
        console.print(
            Text.assemble(
                ("•", "yellow"),
                f" #{result.operation_id} not undone: {one_line(result.refusal or '')}",
            )
        )
    raise typer.Exit(code=1)


def _targets(
    context: AppContext,
    operation_id: int | None,
    *,
    since: str | None,
    last: bool,
) -> list[OperationRecord]:
    journal = context.journal

    if operation_id is not None:
        record = journal.get(operation_id)
        if record is None:
            error(f"there is no operation #{operation_id}")
            raise typer.Exit(code=1)
        return [record]

    if since is not None:
        try:
            moment = datetime.now(UTC) - parse_duration(since)
        except ValueError as exc:
            error(str(exc))
            raise typer.Exit(code=1) from exc
        except OverflowError as exc:
            error("the period is too long")
            raise typer.Exit(code=1) from exc
        return journal.applied_since(moment)

    if last:
        record = journal.last_applied()
        return [record] if record else []

    error("say what to undo: an id, --last, or --since 1h")
    raise typer.Exit(code=1)


def review_command(
    context: AppContext,
    *,
    list_only: bool = False,
    approve: int | None = None,
    reject: int | None = None,
    requeue: int | None = None,
) -> None:
    """Work through the moves assisted mode queued."""
    chosen = [
        name
        for name, given in (
            ("--list", list_only),
            ("--approve", approve is not None),
            ("--reject", reject is not None),
            ("--requeue", requeue is not None),
        )
        if given
    ]
    if len(chosen) > 1:
        error(f"say one thing at a time; you asked for {' and '.join(chosen)}")
        raise typer.Exit(code=1)

    if approve is not None:
        _settle_one(context, approve, action="approve")
        return
    if reject is not None:
        _settle_one(context, reject, action="reject")
        return
    if requeue is not None:
        _settle_one(context, requeue, action="requeue")
        return

    queue = context.journal.awaiting_approval()
    if not queue:
        _explain_an_empty_queue(context)
        return

    if list_only:
        _list_queue(context, queue)
        return

    _walk_queue(context, queue)


def _explain_an_empty_queue(context: AppContext) -> None:
    """Say why it is empty, because the likeliest reason is not obvious.

    Somebody reads about `ordo review`, runs it, and is told nothing is
    waiting. If the configuration is still in shadow mode then nothing ever
    will be, and the command that reports the emptiness is the right place to
    say so.
    """
    console.print(styled(("nothing is waiting for approval.", "dim")))
    try:
        mode = context.config.mode
    except OrdoError:  # pragma: no cover — `doctor` is where a broken config is reported
        return
    if mode == "assisted":
        return
    console.print(
        styled(
            "\nYour configuration is in ",
            (mode, "bold"),
            " mode, which queues nothing. "
            f'Set mode = "assisted" in {shorten(context.config_path)} to have ordo '
            "ask before it moves anything.",
        )
    )


def _list_queue(context: AppContext, queue: list[OperationRecord]) -> None:
    """Show the queue and change nothing at all.

    The staleness check here skips the content hash. Re-reading every queued
    file in full would turn looking at a backlog into minutes of disk, and the
    footer says outright that this is what was and was not checked — rather
    than implying a guarantee `--list` did not pay for.
    """
    entries = [
        (record, stale_reason(record, config=context.config, verify_content=False))
        for record in queue
    ]
    console.print(queue_table(entries))

    blocked = sum(1 for _, reason in entries if reason is not None)
    console.print(
        styled(
            f"\n{len(entries)} waiting. Run ",
            ("ordo review", "bold"),
            " to work through them.",
        )
    )
    if blocked:
        console.print(styled((f"{blocked} cannot be approved as they stand.", "yellow")))
    console.print(
        Text(
            "`ordo review` re-reads each file's contents before it moves it; "
            "this list only checks that they are still there.",
            style="dim",
        )
    )


def _walk_queue(context: AppContext, queue: list[OperationRecord]) -> None:
    """Ask about each queued operation in turn, oldest first."""
    approved = rejected = deleted = 0

    for record in queue:
        # Computed here rather than up front: working a long queue takes
        # minutes, and the world moves while you are reading.
        stale = stale_reason(record, config=context.config)
        console.print()
        console.print(_explanation(record, stale=stale))
        kept_at = _deleted_as_duplicate_of(context, record) if stale is None else None
        if kept_at is not None:
            warn(
                f"the same file is already at {shorten(kept_at)}, "
                "so approving deletes this one for good."
            )

        answer = _ask(stale=stale)
        if answer == "q":
            break
        if answer == "s":
            continue

        if answer == "a":
            result = approve_operation(record, journal=context.journal, config=context.config)
            approved += _report(result)
            deleted += result.deleted
        else:
            result = reject_operation(record, journal=context.journal)
            rejected += _report(result)

    remaining = context.journal.count_by_state().get("awaiting_approval", 0)
    _summarize(remaining, approved=approved, rejected=rejected, deleted=deleted)


def _deleted_as_duplicate_of(context: AppContext, record: OperationRecord) -> Path | None:
    """The identical file because of which approving deletes this one, if there is one."""
    if context.config.safety.duplicate_disposal != "unlink":
        return None
    try:
        preview = preview_operation(record)
    except (OrdoError, OSError):  # Approving says what is wrong.
        return None
    if preview.state == "in_place" or not may_delete_source(record, preview.final_path):
        return None
    return preview.final_path


def _ask(*, stale: str | None) -> str:
    """One keystroke, defaulting to doing nothing.

    Skip is the default because the safe answer to a prompt about moving
    somebody's file is to leave it alone — the same argument shadow mode makes,
    applied to a keystroke.  A stale operation is not offered `approve`, since
    it is not available rather than merely unwise.
    """
    choices = ["r", "s", "q"] if stale is not None else ["a", "r", "s", "q"]
    offered = "  ".join(
        label
        for key, label in (("a", "[a]pprove"), ("r", "[r]eject"), ("s", "[s]kip"), ("q", "[q]uit"))
        if key in choices
    )
    console.print(Text(f"  {offered}", style="dim"))
    try:
        return Prompt.ask("what now", choices=choices, default="s", console=console)
    except EOFError:
        # No terminal: cron, a pipe, a CI job.  Every alternative is
        # non-interactive, so name them rather than looping on a closed stdin.
        error("nothing was read from the terminal, and `ordo review` asks about each file.")
        console.print(
            Text(
                "Use --list to see the queue, or --approve/--reject with an id.",
                style="dim",
            )
        )
        raise typer.Exit(code=1) from None


def _settle_one(context: AppContext, operation_id: int, *, action: str) -> None:
    """Approve, reject or requeue exactly one operation, without asking."""
    record = context.journal.get(operation_id)
    if record is None:
        error(f"there is no operation #{operation_id}")
        raise typer.Exit(code=1)

    if action == "approve":
        result = approve_operation(record, journal=context.journal, config=context.config)
    elif action == "reject":
        result = reject_operation(record, journal=context.journal)
    else:
        result = requeue_operation(record, journal=context.journal)

    _report(result)
    if not result.settled:
        raise typer.Exit(code=1)


def _report(result: ApprovalResult) -> int:
    """Print one outcome, and return whether it settled, for counting."""
    if result.outcome == "applied":
        verb = "de-duplicated" if result.deduplicated else "moved"
        console.print(
            styled(
                ("✓", "green"),
                f" #{result.operation_id} {verb} → {shorten(result.final_path)}",  # type: ignore[arg-type]
            )
        )
        if result.left_at is not None:
            warn_source_left(result.left_at)
        if result.trashed_instead:
            say_trashed_instead()
        if result.deleted:
            console.print("This file was deleted for good, so `ordo undo` cannot bring it back.")
    elif result.outcome == "in_place":
        console.print(
            styled(
                ("•", "dim"),
                f" #{result.operation_id} already in place at "
                f"{shorten(result.final_path)}; nothing was moved.",  # type: ignore[arg-type]
            )
        )
    elif result.outcome == "rejected":
        console.print(
            styled(
                ("•", "dim"),
                f" #{result.operation_id} rejected; "
                "ordo will not propose this again in assisted mode.",
            )
        )
    elif result.outcome == "requeued":
        console.print(
            styled(
                ("✓", "green"),
                f" #{result.operation_id} is back in the queue; run `ordo review` to decide on it.",
            )
        )
    else:
        console.print(
            styled(
                ("•", "yellow"),
                f" #{result.operation_id} not settled: {one_line(result.refusal or '')}",
            )
        )
    return int(result.settled)


def _summarize(remaining: int, *, approved: int, rejected: int, deleted: int) -> None:
    console.print(f"\n{approved} approved, {rejected} rejected, {remaining} left in the queue.")
    if approved > deleted:
        what = "Everything else approved" if deleted else "Everything approved"
        console.print(Text(f"{what} is reversible with `ordo undo`.", style="dim"))
    if remaining:
        console.print(Text("Run `ordo review` again to pick up where you left off.", style="dim"))
