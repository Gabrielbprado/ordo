"""Shared terminal output.

Anything a command prints about a *decision* goes through here, so the
vocabulary stays consistent: the same word means the same thing in `run`,
`scan`, `history` and `explain`.

Interface text is English, matching the messages the library layers produce
and store in the journal.  User-facing documentation is bilingual; see
`README.md` and `README.pt-BR.md`.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from ordo.extract.runner import ExtractionOutcome
from ordo.journal.store import OperationRecord
from ordo.pipeline.decision import Decision
from ordo.privacy.outbound import Outbound

__all__ = [
    "console",
    "decision_panel",
    "error",
    "extraction_panel",
    "operations_table",
    "printable",
    "queue_table",
    "shorten",
    "source_label",
    "state_style",
    "styled",
    "warn",
    "warn_source_left",
    "warn_unfinished",
]

#: Prints every string exactly as it is.  Rich would otherwise read square
#: brackets as style tags and `:name:` as an emoji, and most of what ordo prints
#: was written by somebody else: file names, documents, a model's reasoning.
#: `nota[final].txt` would lose its `[final]`, `pasta[/a].txt` would end the
#: command in a traceback, and a document could restyle the very panel a person
#: reads before approving a move.  Styles are given apart from the text instead,
#: with `styled` or `Text`.
#:
#: This does not cover a prompt: rich reads the question of `Prompt` and
#: `Confirm` as markup whatever the console says, unless it is a `Text`.
console = Console(markup=False, emoji=False)

#: How many file names a notice spells out before it only counts them.
_NAMES_SHOWN = 5

_STATE_STYLES = {
    "applied": "green",
    "moved": "green",
    "planned": "cyan",
    "collision": "yellow",
    "duplicate": "dim",
    "awaiting_approval": "yellow",
    "pending": "yellow",
    "failed": "red",
    "undone": "magenta",
    "rejected": "dim",
    "in_place": "dim",
    "in_use": "yellow",
}

_SOURCE_LABELS = {
    "rule": "rule",
    "cache": "cache",
    "neighbours": "resemblance",
    "llm_local": "local model",
    "llm_remote": "remote model",
    "fallback": "nothing was confident",
}

#: Bytes of a file name that are not valid UTF-8, as Python carries them, and
#: how they are shown.
_UNDECODABLE = {0xDC00 + byte: f"\\x{byte:02x}" for byte in range(0x80, 0x100)}


def printable(text: str) -> str:
    """Show the bytes of a name that are not valid UTF-8 as `\\xe9`.

    Printing them as they are raises `UnicodeEncodeError`.
    """
    return text.translate(_UNDECODABLE)


def styled(*parts: str | tuple[str, str]) -> Text:
    """A message out of plain strings and `(text, style)` pairs, all literal.

    Numbers and paths are coloured as they are in a string that is printed on
    its own.
    """
    text = Text.assemble(*parts)
    highlighted = console.highlighter(text.plain)
    highlighted.copy_styles(text)
    return highlighted


def error(message: str) -> None:
    console.print(styled(("error:", "bold red"), f" {printable(message)}"))


def warn(message: str) -> None:
    console.print(styled(("warning:", "bold yellow"), f" {printable(message)}"))


def warn_source_left(path: Path, *, maybe_stuck: bool = False) -> None:
    """Say that a file is still at the path one was just moved away from.

    `maybe_stuck` adds that it may be there because it could not be removed.
    """
    stuck = ", or it could not be removed" if maybe_stuck else ""
    console.print(
        Text.assemble(
            ("warning: ", "bold yellow"),
            f"{shorten(path)} was changed by another program, or one may still be "
            f"writing to it{stuck}, so what is there now was left alone.",
        )
    )


def warn_unfinished(names: Sequence[str]) -> None:
    """Say which files were left alone because they may still be changing."""
    shown = ", ".join(printable(name) for name in names[:_NAMES_SHOWN])
    if len(names) > _NAMES_SHOWN:
        shown += f" and {len(names) - _NAMES_SHOWN} more"
    console.print(
        Text.assemble(
            ("warning: ", "bold yellow"),
            f"{len(names)} file(s) may still be changing and were left where they are: {shown}. "
            "Run this command again later to include them.",
        )
    )


def shorten(path: Path, *, home: Path | None = None) -> str:
    """Render a path with `~` for the home directory, as the user would write it."""
    home = home or Path.home()
    try:
        return printable(f"~/{path.relative_to(home)}")
    except ValueError:
        return printable(str(path))


def state_style(state: str) -> str:
    """The colour a journal state is printed in.

    One table, for the same reason `source_label` is one: `scan`, `history` and
    `review` all print states, and three copies of this mapping would drift
    into colouring the same word differently in the same session.  An unknown
    state prints unstyled rather than not at all.
    """
    return _STATE_STYLES.get(state, "")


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


def extraction_panel(outcome: ExtractionOutcome, outbound: Outbound | None = None) -> Table:
    """A two-column summary of what was read out of a file.

    With `outbound`, the metadata is shown as it would leave the machine, and so
    is the file's name, on a row of its own: `file` stays the path that was
    asked about.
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
    if outbound is not None:
        table.add_row("name sent", Text(outbound.name))
    for key, value in outcome.text.metadata if outbound is None else outbound.metadata:
        table.add_row(key, Text(value))
    characters = f"{len(outcome.text.text)} characters"
    if outcome.text.truncated:
        characters += " (truncated to the configured ceiling)"
    table.add_row("excerpt", characters)
    return table


def operations_table(records: list[OperationRecord], *, title: str | None = None) -> Table:
    """Journal rows, one per line."""
    table = Table(title=title, header_style="bold")
    table.add_column("id", justify="right", no_wrap=True)
    table.add_column("state", no_wrap=True)
    table.add_column("from", overflow="fold")
    table.add_column("to", overflow="fold")
    table.add_column("category", no_wrap=True)
    table.add_column("when", no_wrap=True)

    for record in records:
        table.add_row(
            str(record.id),
            Text(record.state, style=state_style(record.state)),
            Text(record.source_name),
            Text(record.final_path.name),
            record.category,
            record.created_at[:19].replace("T", " "),
        )
    return table


def queue_table(entries: Sequence[tuple[OperationRecord, str | None]]) -> Table:
    """The approval queue: one row per waiting operation, with its status.

    Deliberately not `operations_table`.  Every row here reads
    `awaiting_approval`, so a state column would carry no information at all;
    what the reader needs instead is whether each one can still be approved,
    which is the `str | None` half of each entry.
    """
    table = Table(header_style="bold")
    table.add_column("id", justify="right", no_wrap=True)
    table.add_column("from", overflow="fold")
    table.add_column("to", overflow="fold")
    table.add_column("category", no_wrap=True)
    table.add_column("queued", no_wrap=True)
    table.add_column("status", overflow="fold")

    for record, stale in entries:
        status = (
            Text("ready", style="green")
            if stale is None
            else Text(_without_the_source_path(stale, record), style="yellow")
        )
        table.add_row(
            str(record.id),
            Text(record.source_name),
            Text(shorten(record.planned_path)),
            record.category,
            record.created_at[:19].replace("T", " "),
            status,
        )
    return table


def _without_the_source_path(reason: str, record: OperationRecord) -> str:
    """Drop the leading path from a staleness reason, for a table cell.

    The reasons name the file because they are also printed on their own, where
    nothing else says which file is meant.  In a row that already has a `from`
    column, repeating an absolute path costs three wrapped lines and adds
    nothing.
    """
    prefix = f"{record.source_path} "
    return reason[len(prefix) :] if reason.startswith(prefix) else reason
