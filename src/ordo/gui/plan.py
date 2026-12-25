"""What `ordo scan` would do with a folder, for the window to show.

Every decision comes from the functions `ordo scan` itself uses.  What is here is
the walk through the folder and the words for the result, without Qt.

Nothing is moved, and no operation is recorded: looking at a plan is not a
decision about it.  With a model on, its answers are remembered as they are for
`ordo scan`, or every look would ask the model about every file again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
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
from ordo.errors import FileSystemError, HandledElsewhereError, OrdoError
from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision
from ordo.pipeline.planner import PreviewOutcome
from ordo.pipeline.router import SkipReason
from ordo.privacy.retention import enforce_retention
from ordo.visible import one_line

__all__ = ["PlanRow", "PlanSummary", "plain", "plan_folder", "words"]

#: Qt starts a new line at these two, which a terminal does not.
_LINE_BREAKS = {0x2028: "\\u2028", 0x2029: "\\u2029"}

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
    with Journal(journal_path) as journal:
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
                preview = preview_file(
                    planned.operation, journal=journal, planned_targets=planned_targets
                )
            except HandledElsewhereError:
                summary.elsewhere += 1
                continue
            except (OrdoError, OSError) as exc:
                summary.failures += 1
                on_row(_left_alone(path, "error", str(exc)))
                continue
            summary.files += 1
            on_row(_row(path, decision, preview))
    return summary


def _left_alone(path: Path, state: str, reason: str) -> PlanRow:
    return PlanRow(plain(path.name), "", "", words(state), plain(reason))


def _row(path: Path, decision: Decision, preview: PreviewOutcome) -> PlanRow:
    if preview.state == "in_use":
        return _left_alone(path, preview.state, preview.reason or "")
    parts = (_STATE_REASONS.get(preview.state), decision.detail, decision.reasoning)
    return PlanRow(
        name=plain(path.name),
        new_name=plain(preview.final_path.name),
        destination=plain(shorten(preview.final_path.parent)),
        state=words(preview.state),
        reason=plain(" ".join(part for part in parts if part)),
        category=plain(decision.category),
        decided_by=source_label(decision.decided_by),
    )
