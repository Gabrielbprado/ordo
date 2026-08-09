"""Shared terminal output.

Anything a command prints about a *decision* goes through here, so the
vocabulary stays consistent: the same word means the same thing in `run`,
`scan`, `history` and `explain`.

Interface text is English, matching the messages the library layers produce
and store in the journal.  User-facing documentation is bilingual; see
`README.md` and `README.pt-BR.md`.
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from ordo.extract.runner import ExtractionOutcome
from ordo.journal.store import OperationRecord
from ordo.pipeline.decision import Decision

__all__ = [
    "console",
    "decision_panel",
    "error",
    "extraction_panel",
    "operations_table",
    "shorten",
    "source_label",
    "warn",
]

console = Console()

_STATE_STYLES = {
    "applied": "green",
    "planned": "cyan",
    "awaiting_approval": "yellow",
    "pending": "yellow",
    "failed": "red",
    "undone": "magenta",
    "rejected": "dim",
}

_SOURCE_LABELS = {
    "rule": "rule",
    "cache": "cache",
    "llm_local": "local model",
    "llm_remote": "remote model",
    "fallback": "nothing was confident",
}


def error(message: str) -> None:
    console.print(f"[bold red]error:[/bold red] {message}")


def warn(message: str) -> None:
    console.print(f"[bold yellow]warning:[/bold yellow] {message}")


def shorten(path: Path, *, home: Path | None = None) -> str:
    """Render a path with `~` for the home directory, as the user would write it."""
    home = home or Path.home()
    try:
        return f"~/{path.relative_to(home)}"
    except ValueError:
        return str(path)


def source_label(source: str) -> str:
    """The user-facing name of a cascade layer.

    One table, so `run`, `explain` and `stats` cannot drift into calling the
    same layer by different names.  An unknown source prints as itself rather
    than as a blank: a journal written by a future version should still read.
    """
    return _SOURCE_LABELS.get(source, source)


def decision_label(decision: Decision) -> str:
    return source_label(decision.decided_by)


def decision_panel(source: Path, decision: Decision, destination: Path | None) -> Table:
    """A two-column explanation of one decision, used by `run` and `explain`."""
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="dim", justify="right", no_wrap=True)
    table.add_column(overflow="fold")

    table.add_row("file", shorten(source))
    table.add_row("category", Text(decision.category, style="bold"))
    table.add_row("decided by", decision_label(decision))
    table.add_row("because", decision.detail or "—")
    if decision.confidence is not None:
        table.add_row("confidence", f"{decision.confidence:.0%}")
    if decision.reasoning:
        table.add_row("reasoning", decision.reasoning)
    if destination is not None:
        table.add_row("destination", Text(shorten(destination), style="bold"))
    return table


def extraction_panel(outcome: ExtractionOutcome) -> Table:
    """A two-column summary of what was read out of a file.

    Every value that came from the file itself — the excerpt, the archive
    member names, an EXIF field — is wrapped in `Text` rather than passed as a
    string.  Rich interprets square brackets as markup, so a document
    containing `[bold red]` would otherwise change how the rest of the output
    renders.  That is a display bug and a spoofing vector at once, since the
    content is exactly the part an attacker controls.
    """
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="dim", justify="right", no_wrap=True)
    table.add_column(overflow="fold")

    probe = outcome.probe
    table.add_row("file", shorten(probe.path))
    table.add_row("size", f"{probe.size_bytes} bytes")
    table.add_row("type", Text(probe.media_type, style="bold"))

    mismatch = probe.mismatch
    if mismatch is not None:
        table.add_row("mismatch", Text(mismatch, style="yellow"))

    if outcome.text is None:
        table.add_row("result", Text(outcome.failure or "nothing was extracted", style="red"))
        for attempt in outcome.attempted:
            table.add_row("tried", Text(attempt))
        return table

    table.add_row("extractor", Text(outcome.text.extractor, style="bold"))
    for key, value in outcome.text.metadata:
        table.add_row(key, Text(value))
    characters = f"{len(outcome.text.text)} characters"
    if outcome.text.truncated:
        characters += " (truncated to the configured ceiling)"
    table.add_row("excerpt", characters)
    return table


def operations_table(records: list[OperationRecord], *, title: str | None = None) -> Table:
    table = Table(title=title, header_style="bold")
    table.add_column("id", justify="right", no_wrap=True)
    table.add_column("state", no_wrap=True)
    table.add_column("from", overflow="fold")
    table.add_column("to", overflow="fold")
    table.add_column("category", no_wrap=True)
    table.add_column("when", no_wrap=True)

    for record in records:
        style = _STATE_STYLES.get(record.state, "")
        table.add_row(
            str(record.id),
            Text(record.state, style=style),
            record.source_name,
            record.final_path.name,
            record.category,
            record.created_at[:19].replace("T", " "),
        )
    return table
