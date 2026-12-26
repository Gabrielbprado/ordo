"""The values that flow through the pipeline.

A `Decision` is deliberately *not* a path.  Every layer of the cascade — rules,
keywords, a cache, a classifier — produces the same shape: a category
slug drawn from a closed set, plus the fields needed to name the file.  Turning
that into a filesystem path is the planner's job, and only the planner's, which
is what keeps a future LLM layer from being able to name a destination.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from ordo.errors import UnsafeNameError

__all__ = ["Decision", "DecisionSource", "FileCandidate"]

#: Which layer of the cascade produced a decision.  Recorded in the journal so
#: `ordo explain` can say why a file went where it did, and `ordo stats` can
#: show how often the expensive layers are needed at all.
DecisionSource = Literal[
    "rule", "keywords", "cache", "neighbours", "llm_local", "llm_remote", "fallback"
]


@dataclass(frozen=True, slots=True)
class FileCandidate:
    """A file being considered, with the cheap facts already gathered."""

    path: Path
    size_bytes: int
    mtime_ns: int

    @classmethod
    def from_path(cls, path: Path) -> FileCandidate:
        """Gather the facts, refusing a path the journal could not record.

        Linux allows any bytes in a name.  Python carries the ones that are not
        valid UTF-8 as lone surrogates, which SQLite cannot store, and nothing
        moves without a journal row to undo it by.
        """
        try:
            str(path).encode("utf-8")
        except UnicodeEncodeError as exc:
            msg = "the path is not valid UTF-8, so ordo cannot record it; rename it to organize it"
            raise UnsafeNameError(msg) from exc
        info = path.stat()
        return cls(path=path, size_bytes=info.st_size, mtime_ns=info.st_mtime_ns)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def extension(self) -> str:
        """The lowercase extension without its dot, or `''` if there is none."""
        return self.path.suffix.lstrip(".").lower()


@dataclass(frozen=True, slots=True)
class Decision:
    """Where a file should go, and why.

    `category` is always a slug the configuration declares, or the reserved
    triage slug.  Nothing downstream accepts anything else.
    """

    category: str
    decided_by: DecisionSource
    detail: str
    title_slug: str | None = None
    doc_date: date | None = None
    confidence: float | None = None
    reasoning: str = ""
