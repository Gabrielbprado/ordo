"""Shared terminal output.

Anything a command prints about a *decision* goes through here, so the
vocabulary stays consistent: the same word means the same thing in `run`,
`scan`, `history` and `explain`.

Interface text is English, matching the messages the library layers produce
and store in the journal.  User-facing documentation is bilingual; see
`README.md` and `README.pt-BR.md`.
"""

from __future__ import annotations

import codecs
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from rich.console import Console, ConsoleOptions, RenderableType
from rich.segment import Segment
from rich.table import Table
from rich.text import Text

from ordo.extract.runner import ExtractionOutcome
from ordo.journal.store import OperationRecord
from ordo.pipeline.decision import Decision
from ordo.pipeline.planner import PreviewOutcome
from ordo.privacy.outbound import Outbound
from ordo.visible import one_line, printable

__all__ = [
    "console",
    "decision_panel",
    "error",
    "extraction_panel",
    "operations_table",
    "queue_table",
    "say_trashed_instead",
    "shorten",
    "source_label",
    "state_style",
    "stdout_is_utf8",
    "styled",
    "undo_left",
    "undone_from_trash",
    "warn",
    "warn_source_left",
    "warn_unfinished",
]


def stdout_is_utf8() -> bool:
    """Closed stdout and in-memory text streams need no encoding fallback."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return codecs.lookup(encoding).name in {"utf-8", "utf-8-sig"}


class _Screen(Console):
    """A console that spells out the characters a terminal would obey.

    Here rather than in each command, so that a new one starts out right.  The
    styles ordo gives are not text yet at this point, so they are not affected.

    What this cannot know is where a line was meant to end.  A value that has to
    stay in its line, such as a name, goes through `one_line` or `shorten` first.
    """

    def render_str(self, text: str, **options: Any) -> Text:
        """Before the text is measured, so that columns fit what is shown."""
        return super().render_str(printable(text), **options)

    def render(
        self, renderable: RenderableType, options: ConsoleOptions | None = None
    ) -> Iterable[Segment]:
        """Everything that is printed comes through here, a `Text` included."""
        for segment in super().render(renderable, options):
            if segment.control:
                yield segment
            else:
                yield Segment(printable(segment.text), segment.style)


#: Prints every string as it is written.  Rich would otherwise read square
#: brackets as style tags and `:name:` as an emoji, and most of what ordo prints
#: was written by somebody else: file names, documents, a model's reasoning.
#: `nota[final].txt` would lose its `[final]`, `pasta[/a].txt` would end the
#: command in a traceback, and a document could restyle the very panel a person
#: reads before approving a move.  Styles are given apart from the text instead,
#: with `styled` or `Text`.
#:
#: This does not cover a prompt: rich reads the question of `Prompt` and
#: `Confirm` as markup whatever the console says, unless it is a `Text`.
console = _Screen(markup=False, emoji=False)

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
    "keywords": "words in the document",
    "cache": "cache",
    "neighbours": "resemblance",
    "llm_local": "local model",
    "llm_remote": "remote model",
    "fallback": "nothing was confident",
}

_PREVIEW_NOTES = {
    "collision": "another file already has the planned name",
    "duplicate": "identical content is already at the destination",
    "in_place": "already at its destination",
}


def styled(*parts: str | tuple[str, str]) -> Text:
    """A message out of plain strings and `(text, style)` pairs, all literal.

    Numbers and paths are coloured as they are in a string that is printed on
    its own.
    """
    text = Text.assemble(
        *(
            printable(part) if isinstance(part, str) else (printable(part[0]), part[1])
            for part in parts
        )
    )
    highlighted = console.highlighter(text.plain)
    highlighted.copy_styles(text)
    return highlighted


def error(message: str, *, multiline: bool = False) -> None:
    """Print what went wrong.

    `multiline` is for a message that ordo laid out in lines itself.  Any other
    may quote a name, and is kept in one.
    """
    shown = message if multiline else one_line(message)
    console.print(styled(("error:", "bold red"), f" {shown}"))


def warn(message: str) -> None:
    console.print(styled(("warning:", "bold yellow"), f" {one_line(message)}"))


def warn_source_left(path: Path) -> None:
    """Say that a file is still at the path one was just moved away from."""
    warn(
        f"{shorten(path)} was changed by another program, or one may still be "
        "writing to it, so what is there now was left alone."
    )


def say_trashed_instead(names: Sequence[str] = ()) -> None:
    """Say that `duplicate_disposal = "unlink"` did not delete these duplicates.

    Without names it is the one file that the line before was about.
    """
    who = f"{len(names)} file(s)" if names else "This file"
    which = f": {_some_of(names)}" if names else ""
    console.print(
        f"{who} went to the trash instead of being deleted, because the same file was "
        f"already there, on another device{which}."
    )


def undo_left(path: Path, reason: str | None) -> str:
    """That a file is still at the path an undo has just brought one back from.

    `reason` is a sentence that names the file.  It is not known for one that
    stays in the trash.
    """
    if reason is None:
        return (
            f"{shorten(path)} was changed by another program, or one may still be writing "
            "to it, or it could not be removed, so what is there now was left alone."
        )
    return f"there is still a file at {shorten(path)}: {reason.replace(str(path), 'it')}."


def undone_from_trash(missing_at: Path) -> str:
    """That an undo found nothing at `missing_at` and used the trash instead."""
    return (
        f"this file came from the trash, because it was no longer at {shorten(missing_at)}. "
        "There may be another copy of it, where it was moved to or on a disk that is not "
        "connected."
    )


def warn_unfinished(names: Sequence[str]) -> None:
    """Say which files were left alone because they may still be changing."""
    console.print(
        Text.assemble(
            ("warning: ", "bold yellow"),
            f"{len(names)} file(s) may still be changing and were left where they are: "
            f"{_some_of(names)}. Run this command again later to include them.",
        )
    )


def _some_of(names: Sequence[str]) -> str:
    shown = ", ".join(one_line(name) for name in names[:_NAMES_SHOWN])
    if len(names) > _NAMES_SHOWN:
        shown += f" and {len(names) - _NAMES_SHOWN} more"
    return shown


def shorten(path: Path, *, home: Path | None = None) -> str:
    """Render a path with `~` for the home directory, as the user would write it."""
    home = home or Path.home()
    try:
        return one_line(f"~/{path.relative_to(home)}")
    except ValueError:
        return one_line(str(path))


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


def decision_panel(
    source: Path,
    decision: Decision,
    destination: Path | None,
    *,
    preview: PreviewOutcome | None = None,
) -> Table:
    """A two-column explanation of one decision, used by `run` and `explain`."""
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="dim", justify="right", no_wrap=True)
    table.add_column(overflow="fold")

    table.add_row("file", shorten(source))
    table.add_row("category", Text(decision.category, style="bold"))
    table.add_row("decided by", decision_label(decision))
    table.add_row("because", one_line(decision.detail) or "—")
    if decision.confidence is not None:
        table.add_row("confidence", f"{decision.confidence:.0%}")
    if decision.reasoning:
        table.add_row("reasoning", one_line(decision.reasoning))
    if destination is not None:
        table.add_row("destination", Text(shorten(destination), style="bold"))
    if preview is not None and preview.state != "planned":
        note = (
            one_line(preview.reason)
            if preview.reason is not None
            else _PREVIEW_NOTES.get(preview.state, preview.state)
        )
        table.add_row(preview.state, Text(note, style=state_style(preview.state)))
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
        table.add_row("mismatch", Text(one_line(mismatch), style="yellow"))

    if outcome.text is None:
        table.add_row(
            "result", Text(one_line(outcome.failure or "nothing was extracted"), style="red")
        )
        for attempt in outcome.attempted:
            table.add_row("tried", Text(one_line(attempt)))
        return table

    table.add_row("extractor", Text(outcome.text.extractor, style="bold"))
    if outbound is not None:
        table.add_row("name sent", Text(one_line(outbound.name)))
    for key, value in outcome.text.metadata if outbound is None else outbound.metadata:
        table.add_row(one_line(key), Text(one_line(value)))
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
            Text(one_line(record.source_name)),
            Text(one_line(record.final_path.name)),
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
            else Text(one_line(_without_the_source_path(stale, record)), style="yellow")
        )
        table.add_row(
            str(record.id),
            Text(one_line(record.source_name)),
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
