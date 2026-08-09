"""The cascade: cheapest layer first, triage as the floor.

In this phase the cascade is short — guards, then rules, then triage — but the
shape is the one every later layer plugs into.  Each layer either returns a
`Decision` or declines, and the last word always belongs to triage.

The guards come first because they are about whether a file should be
*considered at all*, which is a different question from where it belongs.  A
half-finished download has no correct destination; the answer is to leave it
alone until it stops changing.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path

from ordo.config.models import TRIAGE_SLUG, Config, WatchFolder
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.rules import match_rules

__all__ = ["SkipReason", "route", "should_consider"]


@dataclass(frozen=True, slots=True)
class SkipReason:
    """Why a file is not a candidate for organizing at all."""

    code: str
    detail: str


def should_consider(path: Path, folder: WatchFolder) -> SkipReason | None:
    """Return why `path` should be left alone, or `None` if it is a candidate."""
    if path.is_symlink():
        return SkipReason("symlink", "symlinks are left where the user put them")
    if not path.is_file():
        return SkipReason("not_a_file", "only regular files are organized")

    name = path.name
    for pattern in folder.ignore_globs:
        if fnmatch.fnmatch(name, pattern):
            return SkipReason("ignored", f"name matches the ignore pattern {pattern!r}")

    try:
        size = path.stat().st_size
    except OSError as exc:
        return SkipReason("unreadable", f"cannot stat the file: {exc}")

    if size > folder.max_file_size_bytes:
        return SkipReason(
            "too_large",
            f"{size} bytes is over the {folder.max_file_size_mb} MB limit for this folder",
        )
    return None


def route(candidate: FileCandidate, config: Config) -> Decision:
    """Decide where `candidate` belongs.

    Always returns a decision: when no layer is confident, that decision is
    triage.  Callers never have to handle "no answer", which is what keeps the
    "on doubt, `_triagem`" rule from depending on every call site remembering
    to apply it.
    """
    by_rule = match_rules(candidate, config.rules)
    if by_rule is not None:
        return by_rule

    return Decision(
        category=TRIAGE_SLUG,
        decided_by="fallback",
        detail="no rule matched and no classifier is configured",
        confidence=0.0,
    )
