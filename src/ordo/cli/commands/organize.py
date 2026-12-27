"""`ordo run` and `ordo scan`."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

import typer
from rich.live import Live
from rich.table import Table
from rich.text import Text

from ordo.classify.layer import KeywordLayer, build_content_layer
from ordo.cli.context import AppContext
from ordo.cli.render import (
    console,
    decision_panel,
    error,
    say_trashed_instead,
    shorten,
    state_style,
    styled,
    warn,
    warn_source_left,
    warn_unfinished,
)
from ordo.config.models import Config, WatchFolder
from ordo.errors import HandledElsewhereError, OrdoError
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.disguise import disguise_warning
from ordo.pipeline.executor import execute
from ordo.pipeline.planner import PreviewOutcome, plan_operation, preview_operation
from ordo.pipeline.router import SkipReason, may_still_change, route, should_consider
from ordo.privacy.retention import enforce_retention
from ordo.safety.firefox import listed_once
from ordo.visible import one_line

__all__ = [
    "STILL_CHANGING",
    "PlannedFile",
    "folder_for",
    "plan_file",
    "preview_file",
    "run_command",
    "scan_command",
]


#: The code of a file left out because another program may not be done with it.
STILL_CHANGING = "still_changing"


@dataclass(frozen=True, slots=True)
class PlannedFile:
    """What should happen to one file, before anything is recorded or moved."""

    decision: Decision
    operation: PlannedOperation


@dataclass
class _ScanCounts:
    applied: int = 0
    failures: int = 0
    queued: int = 0
    declined: int = 0
    in_place: int = 0
    elsewhere: int = 0
    left: list[Path] = field(default_factory=list)
    trashed_instead: list[str] = field(default_factory=list)
    unfinished: list[str] = field(default_factory=list)


class _Progress:
    """One line that says what is being read, for somebody at a terminal.

    Nothing is written before there is a line to show.  It is gone when the
    reading ends, however it ends, and output that goes to a file or to another
    program never has it.
    """

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds
        self._number = 0
        self._total = 0
        self._name = ""
        self._live: Live | None = None

    @contextmanager
    def shown(self, total: int, name: str = "") -> Iterator[None]:
        """Show it from here on.  `name` is for one file, which needs no number."""
        self._total = total
        self._name = one_line(name)
        if not console.is_terminal:
            yield
            return
        # Without refreshing by itself, which would take a thread, and every tool
        # that reads a file is started with a fork.
        self._live = Live(console=console, auto_refresh=False, transient=True)
        try:
            yield
        finally:
            self._live.stop()
            self._live = None

    def reading(self, number: int) -> None:
        self._number = number
        self._say(f"Reading file {number} of {self._total}")

    def scanned(self) -> None:
        which = f" {self._name}" if self._name else f", file {self._number} of {self._total}"
        self._say(f"Reading scanned document{which} (up to {self._seconds:g} seconds)")

    def _say(self, line: str) -> None:
        if self._live is not None:
            self._live.start()
            self._live.update(Text(line, style="dim"), refresh=True)


def _shadowed(config: Config) -> Config:
    """Return `config` forced into shadow mode."""
    return config.model_copy(update={"mode": "shadow"})


def run_command(context: AppContext, path: Path, *, dry_run: bool, force: bool = False) -> None:
    """Show — and in a non-shadow mode, carry out — the decision for one file."""
    if dry_run:
        _warn_disguised(path)
    try:
        _run(context, path, dry_run=dry_run, force=force)
    except HandledElsewhereError as exc:
        console.print(styled((f"{one_line(str(exc))}; nothing was done here.", "dim")))


def _run(context: AppContext, path: Path, *, dry_run: bool, force: bool) -> None:
    # The directory is resolved, the final component is not.  A plain
    # `resolve()` follows a symlink to its target, which both defeats the
    # symlink guard below and leaves the user's link dangling after the target
    # is moved — `scan` refuses symlinks outright, and naming one explicitly is
    # not consent to have something else moved instead.
    path = path.expanduser()
    path = path.parent.resolve() / path.name
    if not path.is_file():
        error(f"{path} is not a file.")
        raise typer.Exit(code=1)

    config = _shadowed(context.config) if dry_run else context.config

    # The same guards `scan` applies, for the same reasons.  Without them a
    # half-written download named `filme.mkv.part` gets hashed and moved — and
    # `run` is the more dangerous of the two commands to skip them in, because
    # its default is to act while `scan`'s default is to plan.  Only `scan` asks
    # `may_still_change`: a file somebody names is one they consider finished.
    if not force:
        skip = should_consider(path, folder_for(config, path.parent))
        if skip is not None:
            context.journal.ensure_not_handled_elsewhere(path)
            warn(f"skipped {shorten(path)}: {skip.detail}")
            console.print(
                Text("Pass --force to organize it anyway.", style="dim"),
            )
            return

    _apply_retention(context, config)
    candidate = FileCandidate.from_path(path)
    progress = _Progress(config.extract.timeout_seconds)
    content = build_content_layer(
        config, context.journal, state_dir=context.state_dir, on_scan=progress.scanned
    )

    try:
        with progress.shown(1, path.name):
            outcome = route(candidate, config, content=content)
        decision = outcome.decision
        operation = plan_operation(candidate, decision, config, content_hash=outcome.content_hash)
        preview = preview_operation(operation) if config.mode != "auto" else None
    except OrdoError as exc:
        # `OrdoError` rather than `SafetyError`: both steps read the file, so an
        # unreadable source raises `FileSystemError`, which is not a
        # `SafetyError` and used to escape to `main()` instead of exiting here.
        context.journal.ensure_not_handled_elsewhere(path)
        error(str(exc))
        raise typer.Exit(code=1) from exc

    destination = preview.final_path if preview is not None else operation.planned_path
    console.print(decision_panel(path, decision, destination, preview=preview))

    result = execute(operation, journal=context.journal, config=config)

    console.print()
    if result.error is not None:
        error(result.error)
        raise typer.Exit(code=1)
    if result.moved:
        verb = "de-duplicated" if result.deduplicated else "moved"
        console.print(styled(("✓", "green"), f" {verb} → {shorten(result.record.final_path)}"))
        if result.source_left:
            warn_source_left(result.record.source_path)
        if result.trashed_instead:
            say_trashed_instead()
    elif result.already_in_place:
        console.print(
            styled(
                ("already in place", "dim"),
                f" {shorten(result.record.final_path)}; nothing was moved.",
            )
        )
    elif config.mode == "shadow":
        console.print(
            styled(
                ("shadow", "cyan"),
                f" nothing moved; recorded as operation #{result.record.id}",
            )
        )
    elif result.was_declined:
        # Without this branch a standing rejection falls through to "awaiting
        # approval" below, which is a lie: nothing was queued and nothing will
        # be until the file or its destination changes.
        console.print(
            styled(
                ("declined", "dim"),
                " you rejected this exact move earlier "
                f"(operation #{result.record.id}); nothing was queued.",
            )
        )
        console.print(
            Text(
                f"`ordo review --requeue {result.record.id}` puts it back in the queue.",
                style="dim",
            )
        )
    else:
        console.print(styled(("awaiting approval", "yellow"), f" operation #{result.record.id}"))
        console.print(Text("Run `ordo review` to approve it.", style="dim"))


def scan_command(
    context: AppContext,
    directory: Path,
    *,
    apply: bool,
    limit: int | None = None,
) -> int:
    """Run the whole pipeline over a directory that already has files in it.

    Without `--apply` this is shadow regardless of the configured mode: the
    point of scanning a backlog is to see the entire plan before any of it
    happens.

    A file that failed does not stop the others.  Returns how many did.
    """
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        error(f"{directory} is not a directory.")
        raise typer.Exit(code=1)

    config = context.config if apply else _shadowed(context.config)
    _apply_retention(context, config)
    folder = folder_for(config, directory)
    progress = _Progress(config.extract.timeout_seconds)
    content = build_content_layer(
        config, context.journal, state_dir=context.state_dir, on_scan=progress.scanned
    )

    rows: list[tuple[str, str, Text, str]] = []
    skipped: dict[str, int] = {}
    planned_targets: dict[Path, tuple[int, str]] = {}
    counts = _ScanCounts()

    disguised: list[str] = []
    paths = sorted(directory.iterdir())
    with listed_once(directory), progress.shown(len(paths)):
        for number, path in enumerate(paths, start=1):
            progress.reading(number)
            warning = disguise_warning(path.name)
            if warning is not None:
                with suppress(OSError):
                    if path.is_file() and not path.is_symlink():
                        disguised.append(warning)
            try:
                row = _scan_file(
                    path,
                    context=context,
                    config=config,
                    folder=folder,
                    content=content,
                    planned_targets=planned_targets,
                    skipped=skipped,
                    counts=counts,
                )
            except HandledElsewhereError:
                counts.elsewhere += 1
                continue
            if row is None:
                continue
            rows.append(row)
            if limit is not None and len(rows) >= limit:
                break

    _print_scan(
        rows,
        disguised=disguised,
        directory=directory,
        applied=counts.applied,
        in_place=counts.in_place,
        elsewhere=counts.elsewhere,
        failures=counts.failures,
        skipped=skipped,
        left=counts.left,
        trashed_instead=counts.trashed_instead,
        unfinished=counts.unfinished,
    )
    if rows:
        _print_next_step(
            context,
            config,
            directory,
            apply=apply,
            queued=counts.queued,
            declined=counts.declined,
        )
    return counts.failures


def plan_file(
    path: Path,
    *,
    journal: Journal,
    config: Config,
    folder: WatchFolder,
    content: KeywordLayer | None,
) -> PlannedFile | SkipReason:
    """Work out what should happen to one file, without recording or moving it.

    Another scan that is moving the file makes it look changed, and then gone.
    So whatever keeps a file from being moved here, `HandledElsewhereError` goes
    first.
    """
    skip = should_consider(path, folder)
    if skip is None and may_still_change(path, folder):
        skip = SkipReason(STILL_CHANGING, "it may still be changing")
    if skip is None:
        # `from_path` stats the file again, so it belongs inside the guard: a
        # file that vanishes between `should_consider` and here is one file to
        # skip, not a reason to abandon the rest of the directory.
        try:
            candidate = FileCandidate.from_path(path)
            outcome = route(candidate, config, content=content)
            operation = plan_operation(
                candidate, outcome.decision, config, content_hash=outcome.content_hash
            )
            return PlannedFile(outcome.decision, operation)
        except FileNotFoundError:
            skip = SkipReason("vanished", "it is not there any more")
        except (OrdoError, OSError):
            journal.ensure_not_handled_elsewhere(path)
            raise
    journal.ensure_not_handled_elsewhere(path)
    return skip


def preview_file(
    operation: PlannedOperation,
    *,
    journal: Journal,
    planned_targets: dict[Path, tuple[int, str]],
) -> PreviewOutcome:
    """Predict where a planned file would land, and reserve the name.

    `planned_targets` holds what the files before it in the same plan would take.
    """
    try:
        preview = preview_operation(operation, occupied=planned_targets)
    except OrdoError:
        journal.ensure_not_handled_elsewhere(operation.source_path)
        raise
    if preview.state != "in_use":
        planned_targets[preview.final_path] = (operation.size_bytes, operation.content_hash)
    return preview


def _scan_file(
    path: Path,
    *,
    context: AppContext,
    config: Config,
    folder: WatchFolder,
    content: KeywordLayer | None,
    planned_targets: dict[Path, tuple[int, str]],
    skipped: dict[str, int],
    counts: _ScanCounts,
) -> tuple[str, str, Text, str] | None:
    """Process one file, and return its row in the table if it gets one."""
    try:
        planned = plan_file(
            path, journal=context.journal, config=config, folder=folder, content=content
        )
    except HandledElsewhereError:
        raise
    except (OrdoError, OSError) as exc:
        counts.failures += 1
        return (path.name, "—", Text("error", style="red"), str(exc))
    if isinstance(planned, SkipReason):
        if planned.code == STILL_CHANGING:
            counts.unfinished.append(path.name)
        else:
            skipped[planned.code] = skipped.get(planned.code, 0) + 1
        return None

    decision, operation = planned.decision, planned.operation
    result = execute(operation, journal=context.journal, config=config)
    destination = result.record.final_path
    reason = result.error
    if result.error is not None:
        counts.failures += 1
        state = "failed"
    elif result.moved:
        counts.applied += 1
        counts.left += [path] if result.source_left else []
        counts.trashed_instead += [path.name] if result.trashed_instead else []
        state = "moved"
    else:
        # The state the journal actually holds, rather than a hardcoded
        # word: `planned` in shadow, `awaiting_approval` in assisted,
        # `rejected` for a move the user has already declined, and
        # `in_place` for a file that is already where it belongs.
        counts.queued += result.record.state == "awaiting_approval"
        counts.declined += result.was_declined
        counts.in_place += result.already_in_place
        state = result.record.state
        if state in ("planned", "awaiting_approval"):
            try:
                preview = preview_file(
                    operation, journal=context.journal, planned_targets=planned_targets
                )
            except HandledElsewhereError:
                raise
            except OrdoError as exc:
                counts.failures += 1
                return (path.name, decision.category, Text("error", style="red"), str(exc))
            destination = preview.final_path
            reason = preview.reason
            if state == "planned":
                state = preview.state
                counts.in_place += state == "in_place"

    return (
        path.name,
        decision.category,
        Text(state, style=state_style(state)),
        _where(state, destination, reason),
    )


def _where(state: str, destination: Path, reason: str | None) -> str:
    if reason is None:
        return shorten(destination)
    if state == "awaiting_approval":
        return (
            f"{shorten(destination)} (the move waits for approval; "
            "another program may still be writing to the file)"
        )
    # A file that stays has no destination to show, so this says why instead,
    # like a file that could not be planned at all.
    return reason


def _print_next_step(
    context: AppContext,
    config: Config,
    directory: Path,
    *,
    apply: bool,
    queued: int,
    declined: int,
) -> None:
    """Say what to do next, and never leave a no-op unexplained.

    Every branch here exists because somebody could otherwise reach the end of
    a scan, see that nothing moved, and have nothing to go on.
    """
    if not apply:
        console.print(
            styled(
                "\nNothing was moved. Review the plan above and, if it is right, run ",
                (f"ordo scan {shorten(directory)} --apply", "bold"),
                ".",
            )
        )
    elif config.mode == "shadow":
        # `--apply` means "use the configured mode", not "move regardless" — a
        # flag that could override shadow would defeat the point of shadow.
        # But the message above sends people here, so arriving and finding
        # nothing moved and nothing said is a dead end, and it is the first
        # thing a new user does.
        console.print(
            styled(
                "\n",
                ("Nothing was moved:", "yellow"),
                " your configuration is still in ",
                ("shadow", "bold"),
                " mode, which records decisions and carries none of "
                "them out. --apply follows that setting rather than overriding it.",
            )
        )
        unlink = config.safety.duplicate_disposal == "unlink"
        but = ', except a duplicate that "unlink" deletes for good' if unlink else ""
        console.print(
            Text(
                f'To let ordo act, set mode = "assisted" (it asks first) or "auto" '
                f"(it does not) in {shorten(context.config_path)}. "
                f"Everything above is reversible with `ordo undo`{but}.",
                style="dim",
            )
        )
    elif config.mode == "assisted" and queued:
        console.print(
            styled(
                "\n",
                ("Nothing was moved yet:", "yellow"),
                " your configuration is in ",
                ("assisted", "bold"),
                f" mode, so the {queued} move(s) above are waiting for you. Run ",
                ("ordo review", "bold"),
                " to work through them.",
            )
        )

    if declined:
        console.print(
            Text(
                f"{declined} file(s) you rejected earlier were left alone; "
                "`ordo review --requeue <id>` puts one back in the queue.",
                style="dim",
            )
        )


def folder_for(config: Config, directory: Path) -> WatchFolder:
    """Find the watch entry covering `directory`, or synthesize one.

    Scanning a folder that is not watched is legitimate — that is how you tidy
    an old archive — but the guards still need limits, so an unwatched
    directory borrows the first watch entry's limits, or the defaults.
    """
    for folder in config.watch:
        if directory == folder.path.resolve():
            return folder
    if config.watch:
        return config.watch[0].model_copy(update={"path": directory})
    return WatchFolder(path=directory)


def _warn_disguised(path: Path) -> None:
    """Warn when a program's name makes it look like a document."""
    message = disguise_warning(path.name)
    if message is None:
        return
    path = path.expanduser()
    path = path.parent.resolve() / path.name
    with suppress(OSError):
        if path.is_file():
            warn(message)


def _print_scan(
    rows: list[tuple[str, str, Text, str]],
    *,
    disguised: list[str],
    directory: Path,
    applied: int,
    in_place: int,
    elsewhere: int,
    failures: int,
    skipped: dict[str, int],
    left: list[Path],
    trashed_instead: list[str],
    unfinished: list[str],
) -> None:
    """The plan, one row per file."""
    for message in disguised:
        warn(message)
    if not rows and not unfinished and not elsewhere:
        warn(f"no eligible files in {shorten(directory)}")
    if rows:
        table = Table(title=f"{shorten(directory)} — {len(rows)} file(s)", header_style="bold")
        table.add_column("file", overflow="fold")
        table.add_column("category", no_wrap=True)
        table.add_column("state", no_wrap=True)
        table.add_column("destination", overflow="fold")
        for name, category, status, destination in rows:
            table.add_row(Text(one_line(name)), category, status, Text(one_line(destination)))
        console.print(table)

    if skipped:
        summary = ", ".join(f"{count} {code}" for code, count in sorted(skipped.items()))
        console.print(Text(f"skipped: {summary}", style="dim"))
    if applied:
        console.print(styled((f"{applied} moved", "green")))
    if in_place:
        console.print(styled((f"{in_place} already in place", "dim")))
    if elsewhere:
        console.print(styled((f"{elsewhere} already taken care of by another run", "dim")))
    if failures:
        console.print(styled((f"{failures} failed", "red")))
    for path in left:
        warn_source_left(path)
    if trashed_instead:
        say_trashed_instead(trashed_instead)
    if unfinished:
        warn_unfinished(unfinished)


def _apply_retention(context: AppContext, config: Config) -> None:
    """Apply `retention_days` once, here, because there is no daemon yet.

    Only the commands that already open the journal to write do this — never
    `history`, `explain`, `stats` or `export`, where silently deleting rows
    somebody is about to read would be a bad surprise and, in the last case,
    indefensible.

    Silent unless something went, since "removed nothing" is not news.
    """
    report = enforce_retention(context.journal, config)
    if report is None:
        return
    console.print(
        styled(
            (
                f"retention: removed {report.operations} operation(s) and "
                f"{report.classifications} remembered classification(s) "
                f"older than {config.journal.retention_days} days",
                "dim",
            )
        )
    )
