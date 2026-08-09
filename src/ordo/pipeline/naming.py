"""Composing the final filename.

The classifier never writes a filename.  It fills in fields, and this module
assembles them from a template the user controls.  That split is what makes
the result reviewable: given the same fields, the same name comes out every
time, and a model cannot smuggle a path separator into a filename because
every field is sanitized on its own before substitution.

The composed name then goes through `sanitize_filename` once more.  Belt and
braces, but this is the last thing that runs before a path is handed to the
kernel.
"""

from __future__ import annotations

from datetime import date, datetime

from ordo.config.models import NamingConfig
from ordo.errors import UnsafeNameError
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.safety.paths import sanitize_component, sanitize_filename, split_extension

__all__ = ["build_filename"]

#: Used when a title cannot be derived from either the classifier or the
#: original name — a file called `2026.pdf` sanitizes to something usable, but
#: one called `!!!.pdf` does not.
_FALLBACK_SLUG = "arquivo"


def build_filename(
    candidate: FileCandidate,
    decision: Decision,
    naming: NamingConfig,
) -> str:
    """Return the filename `candidate` should be given.

    With `rename = false` this is the original name, sanitized; nothing else
    in ordo trusts a name that came off the disk unexamined.
    """
    stem, extension = split_extension(candidate.name)

    if not naming.rename:
        return sanitize_filename(candidate.name)

    fields = {
        "date": _format_date(candidate, decision, naming),
        "category": sanitize_component(decision.category),
        "slug": _slug_for(decision, stem),
        "ext": _sanitized_extension(extension),
        "original": _token(stem, fallback=_FALLBACK_SLUG),
    }

    composed = naming.template.format(**fields)
    return sanitize_filename(composed)


def _token(value: str, *, fallback: str) -> str:
    """Sanitize a single template field, substituting `fallback` if nothing survives.

    Field values reach here from configuration, from filenames on disk, and
    eventually from a classifier.  None of those are trusted to produce a
    usable token, and none of them should be able to abort a move by being
    unusable — the file still has to go somewhere.
    """
    try:
        return sanitize_component(value)
    except UnsafeNameError:
        return fallback


def _format_date(candidate: FileCandidate, decision: Decision, naming: NamingConfig) -> str:
    """Prefer the date found *inside* the document over when it was downloaded.

    A bank statement downloaded in April is a March statement; filing it under
    April is the kind of small wrongness that erodes trust in the whole tool.
    """
    when: date = (
        decision.doc_date
        or datetime.fromtimestamp(candidate.mtime_ns / 1_000_000_000).astimezone().date()
    )
    return _token(when.strftime(naming.date_format), fallback="")


def _slug_for(decision: Decision, stem: str) -> str:
    if decision.title_slug:
        return _token(decision.title_slug, fallback=_FALLBACK_SLUG)
    return _token(stem, fallback=_FALLBACK_SLUG)


def _sanitized_extension(extension: str) -> str:
    """Sanitize `.tar.gz` without losing either dot."""
    parts = [_token(part, fallback="") for part in extension.split(".") if part]
    return "".join(f".{part}" for part in parts if part)
