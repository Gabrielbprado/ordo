"""The cascade: cheapest layer first, triage as the floor.

Guards, then rules, then — if one is configured — content, then triage.  Each
layer either answers or declines, and the last word always belongs to triage.

The guards come first because they are about whether a file should be
*considered at all*, which is a different question from where it belongs.  A
half-finished download has no correct destination; the answer is to leave it
alone until it stops changing.

Rules come before content for a reason that is about cost rather than quality:
a rule is a regular expression against a name, and content classification reads
the file, runs a parser and asks a model.  When the cheap layer is certain,
paying for the expensive one buys nothing.

**This module knows nothing about classification.**  The content layer arrives
through the `ContentLayer` protocol below, which is why `ordo.pipeline` does
not import `ordo.classify` — the same one-way arrangement that keeps
`ordo.safety` unaware that a model exists.  A reader of the cascade can see its
shape without any of the machinery underneath.
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from time import time_ns
from typing import Protocol

from ordo.config.models import TRIAGE_SLUG, Config, WatchFolder
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.rules import match_rules

__all__ = [
    "ContentLayer",
    "RouteOutcome",
    "SkipReason",
    "may_still_change",
    "route",
    "should_consider",
]

#: How many random characters Firefox puts in the name of an unfinished download.
_FIREFOX_SALT = 8


@dataclass(frozen=True, slots=True)
class RouteOutcome:
    """Where a file goes, and anything the cascade computed on the way.

    `content_hash` exists so the planner does not read the file a second time.
    A layer that needed the digest — the classification cache is keyed on it —
    has already paid for it, and hashing a large file twice per decision is a
    cost with nothing to show for it.  It is `None` when no layer needed one,
    which is every rule match.
    """

    decision: Decision
    content_hash: str | None = None


class ContentLayer(Protocol):
    """A layer that decides by looking inside the file.

    Returns `None` to decline, in which case the cascade falls through to
    triage.  Declining is different from answering "triage": the first says
    this layer has nothing to offer, the second is a judgement.
    """

    def decide(self, candidate: FileCandidate) -> RouteOutcome | None: ...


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
        # Whatever the case: qBittorrent writes `.!qB`, and Windows users `.PART`.
        if fnmatch.fnmatchcase(name.lower(), pattern.lower()):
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


def may_still_change(path: Path, folder: WatchFolder) -> bool:
    """Whether another program seems not to be done with `path` yet.

    Either the file changed in the last `stable_seconds`, or it is empty and
    holds the name of a download that is still running.  A program that pauses
    for longer than that is not noticed.
    """
    try:
        info = path.stat()
    except OSError:
        return False  # whatever reads the file next says what is wrong with it

    # The ctime as well, because some programs give a file the date it had where
    # it came from.  A date in the future says nothing about when it was written.
    now = time_ns()
    ages = [now - date for date in (info.st_mtime_ns, info.st_ctime_ns) if date <= now]
    if ages and min(ages) < folder.stable_seconds * 1e9:
        return True
    return info.st_size == 0 and _is_placeholder(path)


def _is_placeholder(path: Path) -> bool:
    """Whether the empty file at `path` reserves the name of a Firefox download.

    The content goes to `report.pdf.part` after "Save Link As", and to a name
    with eight random characters, `report.Xk3_9aBz.pdf.part`, after a click.
    """
    stem, dot, extensions = path.name.partition(".")
    start, end = f"{stem}.", f"{dot}{extensions}.part"
    length = len(start) + _FIREFOX_SALT + len(end)
    try:
        names = [entry.name for entry in path.parent.iterdir()]
    except OSError:
        return False
    return any(
        name == f"{path.name}.part"
        or (len(name) == length and name.startswith(start) and name.endswith(end))
        for name in names
    )


def route(
    candidate: FileCandidate,
    config: Config,
    *,
    content: ContentLayer | None = None,
) -> RouteOutcome:
    """Decide where `candidate` belongs.

    Always returns an outcome: when no layer is confident, its decision is
    triage.  Callers never have to handle "no answer", which is what keeps the
    "on doubt, `_triagem`" rule from depending on every call site remembering
    to apply it.
    """
    by_rule = match_rules(candidate, config.rules)
    if by_rule is not None:
        return RouteOutcome(decision=by_rule)

    if content is not None:
        by_content = content.decide(candidate)
        if by_content is not None:
            return by_content

    detail = (
        "no rule matched and nothing looks inside files"
        if content is None
        else "no rule matched and nothing could be decided from the content"
    )
    return RouteOutcome(
        decision=Decision(
            category=TRIAGE_SLUG,
            decided_by="fallback",
            detail=detail,
            confidence=0.0,
        )
    )
