"""`ordo extract`: what ordo would read out of a file, and nothing else.

The justification for this command is not convenience.  Phase three will put a
classifier behind the extraction layer, and the honest way to answer "what
exactly are you going to send to a model?" is to let the user run this against
their most sensitive document and read the precise excerpt.  That makes it a
privacy feature rather than a debugging aid, which is why it prints the whole
text rather than a preview, and why it writes nothing anywhere.

Read-only by construction: no journal row, no destination, no `--apply`.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import typer
from rich.text import Text

from ordo.cli.context import AppContext
from ordo.cli.render import console, error, extraction_panel, stdout_is_utf8, styled
from ordo.errors import OrdoError
from ordo.extract.base import ExtractLimits
from ordo.extract.registry import build_registry
from ordo.extract.runner import ExtractionOutcome, extract_text, limits_from_config
from ordo.privacy.outbound import Outbound, prepare_outbound
from ordo.privacy.redaction import Redactor
from ordo.visible import decodable, printable, visible_json

__all__ = ["extract_command"]

#: The schema's own bounds for `max_chars`, so `--max-chars` cannot ask for
#: something the configuration would have refused.
_MIN_CHARS = 200
_MAX_CHARS = 32_000


def extract_command(
    context: AppContext,
    path: Path,
    *,
    as_json: bool = False,
    raw: bool = False,
    redact: bool = False,
    max_chars: int | None = None,
) -> None:
    """Show the excerpt ordo would produce for one file."""
    path = path.expanduser().resolve()
    if not path.is_file():
        error(f"{path} is not a file.")
        raise typer.Exit(code=1)

    config = context.config
    if not config.extract.enabled:
        error("extraction is disabled in your configuration ([extract] enabled = false).")
        raise typer.Exit(code=1)

    limits = limits_from_config(config)
    if max_chars is not None:
        limits = _with_ceiling(limits, max_chars)

    registry = build_registry(
        allow_plugins=config.extract.allow_plugins,
        disabled=config.extract.disabled_extractors,
    )

    try:
        outcome = extract_text(path, registry=registry, limits=limits)
    except OrdoError as exc:
        # A `SafetyError` reaching here means the file is not something ordo
        # will read at all, which is a refusal rather than a failure to parse.
        error(str(exc))
        raise typer.Exit(code=1) from exc

    outbound = _outbound_of(outcome, redact=redact, max_chars=limits.max_chars)

    if as_json:
        # Plain `print` rather than the rich console, for the same reason as
        # `--raw` below: this output is for another program, so it must be the
        # bytes and nothing else — no styling, no reflowing to the terminal.
        # What a terminal would obey is escaped, which JSON reads back the same.
        encoded = json.dumps(_as_json(outcome, outbound), ensure_ascii=not stdout_is_utf8())
        print(visible_json(encoded))
        if not outcome.succeeded:
            raise typer.Exit(code=1)
        return

    if raw:
        if outcome.text is None:
            error(outcome.failure or "nothing was extracted")
            raise typer.Exit(code=1)
        # `--raw` exists so that piping the excerpt somewhere gives exactly the
        # excerpt: no wrapping, no styling, no truncation to the terminal.
        _print_raw(outcome.text.text if outbound is None else outbound.excerpt)
        return

    console.print(extraction_panel(outcome, outbound))
    if outcome.text is None:
        raise typer.Exit(code=1)

    console.print()
    # As `Text`, so that nothing in the document is coloured either.
    console.print(Text(printable(outcome.text.text if outbound is None else outbound.excerpt)))
    if outbound is not None:
        console.print()
        summary = outbound.summary or "nothing was recognised as personal data"
        console.print(styled((f"redacted: {summary}", "dim")))


def _print_raw(text: str) -> None:
    """Report lossy replacement without adding anything to the piped excerpt."""
    print(text)
    if sys.stderr is not None and getattr(sys.stdout, "errors", None) == "replace":
        try:
            text.encode(sys.stdout.encoding)
        except UnicodeEncodeError:
            print("Warning: characters not supported by stdout were replaced.", file=sys.stderr)


def _with_ceiling(limits: ExtractLimits, requested: int) -> ExtractLimits:
    """Apply `--max-chars`, clamped to the bounds the schema itself allows.

    Widening the ceiling for one read-only look is reasonable — this command
    sends the excerpt nowhere — but it should not be a way to reach a value the
    configuration file would have rejected.
    """
    return replace(limits, max_chars=min(max(requested, _MIN_CHARS), _MAX_CHARS))


def _outbound_of(outcome: ExtractionOutcome, *, redact: bool, max_chars: int) -> Outbound | None:
    """What would leave the machine, or `None` if not asked for.

    This is what makes `--redact` an honest answer to "what exactly do you send
    a remote provider?": it is the function the engine calls, on the same name,
    text and metadata, so the two cannot drift.
    """
    if not redact or outcome.text is None:
        return None
    return prepare_outbound(outcome.probe.path.name, outcome.text, Redactor(), max_chars=max_chars)


def _as_json(outcome: ExtractionOutcome, outbound: Outbound | None) -> dict[str, object]:
    """One flat object, with the same keys whether or not it worked."""
    probe = outcome.probe
    payload: dict[str, object] = {
        "path": decodable(str(probe.path)),
        "size_bytes": probe.size_bytes,
        "media_type": probe.media_type,
        "declared_media_type": probe.declared_media_type,
        "mismatch": probe.mismatch,
        "duration_ms": outcome.duration_ms,
        "attempted": list(outcome.attempted),
    }
    if outcome.text is None:
        payload["failure"] = outcome.failure
        return payload

    payload.update(
        {
            "failure": None,
            "extractor": outcome.text.extractor,
            "extractor_version": outcome.text.extractor_version,
            "truncated": outcome.text.truncated,
            "chars": len(outcome.text.text),
            # Of the text as read, not as redacted: it identifies this file's
            # excerpt, and making it depend on a flag would give one file two.
            "excerpt_hash": outcome.excerpt_hash,
            "metadata": dict(outcome.text.metadata if outbound is None else outbound.metadata),
            "text": outcome.text.text if outbound is None else outbound.excerpt,
        }
    )
    if outbound is not None:
        payload["redacted"] = {
            # `path` above is the one that was typed; this is the name as sent.
            "name": outbound.name,
            "spans": outbound.total,
            "by_kind": dict(outbound.counts),
        }
    return payload
