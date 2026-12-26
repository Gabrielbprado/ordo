"""The `ordo` command-line interface."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOWrapper
from pathlib import Path
from typing import Annotated, Any

import typer
from typer.core import TyperGroup

from ordo import __version__
from ordo.cli.commands.gui import gui_command, menu_command
from ordo.cli.commands.inspect import extract_command
from ordo.cli.commands.organize import run_command, scan_command
from ordo.cli.commands.privacy import consent_command, export_command, purge_command
from ordo.cli.commands.report import stats_command
from ordo.cli.commands.review import (
    explain_command,
    history_command,
    review_command,
    undo_command,
)
from ordo.cli.commands.setup import doctor_command, init_command
from ordo.cli.context import AppContext, resolve_state_dir
from ordo.cli.render import console, error, stdout_is_utf8
from ordo.errors import ConfigError, NoWindowError, OrdoError, PrivilegeError
from ordo.visible import one_line


@contextmanager
def _quoting_visibly() -> Iterator[None]:
    """Spell out what a mistake in the command line quotes from it.

    Typer prints these itself, not through `console`.  `ordo run *` in a folder
    with two files is enough for one of them to quote a name.
    """
    try:
        yield
    except Exception as exc:
        format_message = getattr(exc, "format_message", None)
        if format_message is not None:
            message = one_line(format_message())
            exc.format_message = lambda: message  # type: ignore[attr-defined]
        raise


class _Commands(TyperGroup):
    def make_context(self, *args: Any, **kwargs: Any) -> Any:
        with _quoting_visibly():
            return super().make_context(*args, **kwargs)

    def invoke(self, *args: Any, **kwargs: Any) -> Any:
        with _quoting_visibly():
            return super().invoke(*args, **kwargs)


app = typer.Typer(
    cls=_Commands,
    name="ordo",
    help="Safe, auditable, reversible automatic organization of downloaded files.",
    no_args_is_help=True,
    add_completion=False,
)

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", "-c", help="Path to config.toml.", show_default=False),
]
StateOption = Annotated[
    Path | None,
    typer.Option("--state-dir", help="Where the operation history lives.", show_default=False),
]


def _refuse_root() -> None:
    """Abort when running as root.

    ordo moves files without being asked to each time.  Anything it does as
    root, it can do to the whole system, and its allow-list is a policy — not
    a permission boundary the kernel enforces.  Running unprivileged is what
    makes the blast radius of a mistake the user's own files.
    """
    if os.getuid() == 0:
        msg = (
            "ordo does not run as root.\n\n"
            "It moves files on its own, and as root that applies to the whole "
            "system. The list of allowed destinations is an ordo policy, not a "
            "boundary the kernel enforces.\n\n"
            "Run it as a normal user, or install the service with `systemctl --user`."
        )
        raise PrivilegeError(msg)


@app.callback()
def main_callback(
    ctx: typer.Context,
    config: ConfigOption = None,
    state_dir: StateOption = None,
) -> None:
    """Set up the shared context for every command."""
    _refuse_root()
    context = AppContext(state_dir=resolve_state_dir(state_dir))
    if config is not None:
        context.config_path = config.expanduser()
    ctx.obj = context
    ctx.call_on_close(context.close)


@app.command("init")
def init(
    ctx: typer.Context,
    force: Annotated[
        bool, typer.Option("--force", help="Overwrite an existing configuration.")
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Accept every default without asking.")
    ] = False,
) -> None:
    """Create the initial configuration, detecting your folders."""
    init_command(ctx.obj, force=force, accept_defaults=yes)


@app.command("doctor")
def doctor(ctx: typer.Context) -> None:
    """Check dependencies, permissions, configuration and history."""
    doctor_command(ctx.obj)


@app.command("run")
def run(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(help="File to classify.")],
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Only show the decision; move nothing."),
    ] = False,
    force: Annotated[
        bool,
        typer.Option("--force", help="Organize it even if the guards would skip it."),
    ] = False,
) -> None:
    """Show the decision for one file, and the reasoning behind it."""
    run_command(ctx.obj, path, dry_run=dry_run, force=force)


@app.command("scan")
def scan(
    ctx: typer.Context,
    directory: Annotated[Path, typer.Argument(help="Directory to walk.")],
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Carry the plan out. Without this, nothing moves."),
    ] = False,
    limit: Annotated[int | None, typer.Option("--limit", help="Stop after N files.")] = None,
) -> None:
    """Walk a directory that already has files in it and show the whole plan."""
    failures = scan_command(ctx.obj, directory, apply=apply, limit=limit)
    if apply and failures:
        raise typer.Exit(code=1)


@app.command("gui")
def gui(
    ctx: typer.Context,
    add_to_menu: Annotated[
        bool, typer.Option("--add-to-menu", help="Add ordo to the applications menu.")
    ] = False,
    remove_from_menu: Annotated[
        bool, typer.Option("--remove-from-menu", help="Take ordo out of the applications menu.")
    ] = False,
    from_menu: Annotated[bool, typer.Option("--from-menu", hidden=True)] = False,
) -> None:
    """Open a window to see the plan for a folder, and approve or reject each move."""
    if add_to_menu or remove_from_menu:
        menu_command(ctx.obj, add=add_to_menu, remove=remove_from_menu)
        return
    raise typer.Exit(code=gui_command(ctx.obj, from_menu=from_menu))


@app.command("history")
def history(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option("--limit", "-n", help="How many rows.")] = 20,
    state: Annotated[
        str | None, typer.Option("--state", help="Filter by state (applied, planned, ...).")
    ] = None,
    since: Annotated[
        str | None, typer.Option("--since", help="Only what happened since then (30m, 2h, 7d).")
    ] = None,
) -> None:
    """List recorded operations, newest first."""
    history_command(ctx.obj, limit=limit, state=state, since=since)


@app.command("explain")
def explain(
    ctx: typer.Context,
    operation_id: Annotated[int, typer.Argument(help="Operation id.")],
) -> None:
    """Show which layer decided, on what input, and why."""
    explain_command(ctx.obj, operation_id)


@app.command("undo")
def undo(
    ctx: typer.Context,
    operation_id: Annotated[int | None, typer.Argument(help="Id of the operation to undo.")] = None,
    last: Annotated[bool, typer.Option("--last", help="Undo the most recent operation.")] = False,
    since: Annotated[
        str | None, typer.Option("--since", help="Undo everything since then (30m, 2h, 7d).")
    ] = None,
) -> None:
    """Undo moves, verifying the file's hash before reversing anything."""
    undo_command(ctx.obj, operation_id, since=since, last=last)


@app.command("extract")
def extract(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(help="File to read text out of.")],
    *,
    as_json: Annotated[
        bool, typer.Option("--json", help="Emit one JSON object instead of a table.")
    ] = False,
    raw: Annotated[
        bool, typer.Option("--raw", help="Print only the extracted text, unstyled.")
    ] = False,
    redact: Annotated[
        bool,
        typer.Option("--redact", help="Show it as it would leave the machine, with counts."),
    ] = False,
    max_chars: Annotated[
        int | None,
        typer.Option("--max-chars", help="Look at more or less than the configured ceiling."),
    ] = None,
) -> None:
    """Show exactly what ordo would read out of a file, and nothing more."""
    extract_command(ctx.obj, path, as_json=as_json, raw=raw, redact=redact, max_chars=max_chars)


@app.command("review")
def review(
    ctx: typer.Context,
    list_only: Annotated[
        bool, typer.Option("--list", help="Show the queue and change nothing.")
    ] = False,
    approve: Annotated[
        int | None,
        typer.Option("--approve", metavar="ID", help="Approve one operation.", show_default=False),
    ] = None,
    reject: Annotated[
        int | None,
        typer.Option("--reject", metavar="ID", help="Reject one operation.", show_default=False),
    ] = None,
    requeue: Annotated[
        int | None,
        typer.Option(
            "--requeue",
            metavar="ID",
            help="Put a rejected operation back in the queue.",
            show_default=False,
        ),
    ] = None,
) -> None:
    """Work through the moves assisted mode queued for your approval."""
    review_command(ctx.obj, list_only=list_only, approve=approve, reject=reject, requeue=requeue)


@app.command("stats")
def stats(ctx: typer.Context) -> None:
    """Show which layer of the cascade has been doing the work."""
    stats_command(ctx.obj)


@app.command("consent")
def consent(
    ctx: typer.Context,
    show: Annotated[
        bool, typer.Option("--show", help="Report the current record and whether it still holds.")
    ] = False,
    revoke: Annotated[
        bool, typer.Option("--revoke", help="Withdraw it. A remote provider then refuses to run.")
    ] = False,
) -> None:
    """Show exactly what a remote provider would be sent, and agree to it."""
    consent_command(ctx.obj, show=show, revoke=revoke)


@app.command("purge")
def purge(
    ctx: typer.Context,
    everything: Annotated[
        bool, typer.Option("--all", help="Erase every operation and every remembered answer.")
    ] = False,
    older_than: Annotated[
        int | None,
        typer.Option(
            "--older-than",
            help="Erase finished operations and plans older than N days (1 or more).",
        ),
    ] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
) -> None:
    """Erase what ordo recorded. Without a scope it erases nothing and reports."""
    purge_command(ctx.obj, everything=everything, older_than=older_than, yes=yes)


@app.command("export")
def export(
    ctx: typer.Context,
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Write here instead of stdout, mode 0600.")
    ] = None,
    redact: Annotated[
        bool, typer.Option("--redact", help="Strip personal data, for attaching to a bug report.")
    ] = False,
    force: Annotated[bool, typer.Option("--force", help="Replace an existing file.")] = False,
) -> None:
    """Write out everything ordo has recorded, as one JSON document."""
    export_command(ctx.obj, output=output, redact=redact, force=force)


@app.command("version")
def version() -> None:
    """Show the installed version."""
    console.print(f"ordo {__version__}")


def main() -> None:
    """Entry point that turns ordo's errors into readable messages."""
    if isinstance(sys.stdout, TextIOWrapper) and not stdout_is_utf8():
        # In the C locale, Python can default to ASCII with surrogateescape:
        # that still raises for ordinary Unicode. Keep a caller's chosen
        # handler (including surrogateescape) rather than replacing it.
        implicit_surrogateescape = (
            sys.stdout is sys.__stdout__
            and sys.stdout.errors == "surrogateescape"
            and (
                sys.flags.ignore_environment
                or not os.environ.get("PYTHONIOENCODING", "").partition(":")[2]
            )
        )
        if sys.stdout.errors == "strict" or implicit_surrogateescape:
            sys.stdout.reconfigure(errors="replace")
    try:
        app()
    except OrdoError as exc:
        # These are laid out in lines, and spell out the names they quote.
        error(str(exc), multiline=isinstance(exc, ConfigError | PrivilegeError | NoWindowError))
        raise SystemExit(1) from exc


if __name__ == "__main__":  # pragma: no cover
    main()
