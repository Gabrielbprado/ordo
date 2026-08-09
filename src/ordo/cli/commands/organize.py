"""`ordo run` and `ordo scan`."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table
from rich.text import Text

from ordo.classify.layer import build_content_layer
from ordo.cli.context import AppContext
from ordo.cli.render import console, decision_panel, error, shorten, warn
from ordo.config.models import Config, WatchFolder
from ordo.errors import OrdoError, SafetyError
from ordo.pipeline.decision import FileCandidate
from ordo.pipeline.executor import execute
from ordo.pipeline.planner import plan_operation
from ordo.pipeline.router import route, should_consider
from ordo.privacy.retention import enforce_retention

__all__ = ["run_command", "scan_command"]


def _shadowed(config: Config) -> Config:
    """Return `config` forced into shadow mode."""
    return config.model_copy(update={"mode": "shadow"})


def run_command(context: AppContext, path: Path, *, dry_run: bool) -> None:
    """Show — and in a non-shadow mode, carry out — the decision for one file."""
    path = path.expanduser().resolve()
    if not path.is_file():
        error(f"{path} is not a file.")
        raise typer.Exit(code=1)

    config = _shadowed(context.config) if dry_run else context.config
    _apply_retention(context, config)
    candidate = FileCandidate.from_path(path)
    content = build_content_layer(config, context.journal, state_dir=context.state_dir)
    outcome = route(candidate, config, content=content)
    decision = outcome.decision

    try:
        operation = plan_operation(candidate, decision, config, content_hash=outcome.content_hash)
    except SafetyError as exc:
        error(str(exc))
        raise typer.Exit(code=1) from exc

    console.print(decision_panel(path, decision, operation.planned_path))

    result = execute(operation, journal=context.journal, config=config)

    console.print()
    if result.error is not None:
        error(result.error)
        raise typer.Exit(code=1)
    if result.moved:
        verb = "de-duplicated" if result.deduplicated else "moved"
        console.print(f"[green]✓[/green] {verb} → {shorten(result.record.final_path)}")
    elif config.mode == "shadow":
        console.print(
            f"[cyan]shadow[/cyan] nothing moved; recorded as operation #{result.record.id}"
        )
    else:
        console.print(f"[yellow]awaiting approval[/yellow] operation #{result.record.id}")


def scan_command(
    context: AppContext,
    directory: Path,
    *,
    apply: bool,
    limit: int | None = None,
) -> None:
    """Run the whole pipeline over a directory that already has files in it.

    Without `--apply` this is shadow regardless of the configured mode: the
    point of scanning a backlog is to see the entire plan before any of it
    happens.
    """
    directory = directory.expanduser().resolve()
    if not directory.is_dir():
        error(f"{directory} is not a directory.")
        raise typer.Exit(code=1)

    config = context.config if apply else _shadowed(context.config)
    _apply_retention(context, config)
    folder = _folder_for(config, directory)
    content = build_content_layer(config, context.journal, state_dir=context.state_dir)

    rows: list[tuple[str, str, str, str]] = []
    skipped: dict[str, int] = {}
    applied = 0
    failures = 0

    for path in sorted(directory.iterdir()):
        skip = should_consider(path, folder)
        if skip is not None:
            skipped[skip.code] = skipped.get(skip.code, 0) + 1
            continue

        candidate = FileCandidate.from_path(path)
        outcome = route(candidate, config, content=content)
        decision = outcome.decision
        try:
            operation = plan_operation(
                candidate, decision, config, content_hash=outcome.content_hash
            )
        except (SafetyError, OrdoError) as exc:
            failures += 1
            rows.append((path.name, "—", "[red]error[/red]", str(exc)))
            continue

        result = execute(operation, journal=context.journal, config=config)
        if result.error is not None:
            failures += 1
            status = "[red]failed[/red]"
        elif result.moved:
            applied += 1
            status = "[green]moved[/green]"
        else:
            status = "[cyan]planned[/cyan]"

        rows.append(
            (
                path.name,
                decision.category,
                status,
                shorten(result.record.final_path),
            )
        )
        if limit is not None and len(rows) >= limit:
            break

    _print_scan(rows, directory=directory, applied=applied, failures=failures, skipped=skipped)

    if not apply and rows:
        console.print(
            "\nNothing was moved. Review the plan above and, if it is right, run "
            f"[bold]ordo scan {shorten(directory)} --apply[/bold]."
        )


def _folder_for(config: Config, directory: Path) -> WatchFolder:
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


def _print_scan(
    rows: list[tuple[str, str, str, str]],
    *,
    directory: Path,
    applied: int,
    failures: int,
    skipped: dict[str, int],
) -> None:
    if not rows:
        warn(f"no eligible files in {shorten(directory)}")
    else:
        table = Table(title=f"{shorten(directory)} — {len(rows)} file(s)", header_style="bold")
        table.add_column("file", overflow="fold")
        table.add_column("category", no_wrap=True)
        table.add_column("state", no_wrap=True)
        table.add_column("destination", overflow="fold")
        for name, category, status, destination in rows:
            table.add_row(name, category, status, destination)
        console.print(table)

    if skipped:
        summary = ", ".join(f"{count} {code}" for code, count in sorted(skipped.items()))
        console.print(Text(f"skipped: {summary}", style="dim"))
    if applied:
        console.print(f"[green]{applied} moved[/green]")
    if failures:
        console.print(f"[red]{failures} failed[/red]")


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
        f"[dim]retention: removed {report.operations} operation(s) and "
        f"{report.classifications} remembered classification(s) "
        f"older than {config.journal.retention_days} days[/dim]"
    )
