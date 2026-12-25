"""Turning a file into an excerpt, under limits nothing else can widen.

This is where the guarantee lives.  Every ceiling — how many bytes are read,
how long the whole attempt may take, how much text can come out the far end —
is applied here, *after* an extractor has returned, rather than being each
extractor's responsibility.  The reason is not tidiness: `max_chars` is the
number ordo's privacy promise rests on, and a promise that depends on every
extractor, including ones installed from outside this repository, remembering
to honour it is not a promise.

Three further rules, each with a consequence worth stating.

**The deadline belongs to the call, not to the attempt.**  When one extractor
fails and another is tried, the second gets whatever is left rather than a
fresh budget, so a chain of fallbacks cannot multiply the time a single file
may cost.

**`extract_text` never raises `ExtractionError`.**  A file that cannot be read
is a normal outcome that ends in triage, and making every call site remember a
`try/except` to get there would be the same mistake as making `route()` return
`None` when it is unsure.  Failure comes back inside the result.

**`SafetyError` is never caught.**  `errors.py` says a safety violation is
never retried, never downgraded and never swallowed by a fallback path, and a
symlink or a non-regular file where a document was expected is exactly that.
It propagates, and there is a test that pins it.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from ordo.config.models import Config
from ordo.errors import ExtractionError, SafetyError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.probe import probe_fd
from ordo.extract.registry import Registry
from ordo.extract.text import clean_text
from ordo.privacy.redaction import cut_between_identifiers
from ordo.safety.fsops import fd_path, hash_bytes, open_regular_file

__all__ = ["ExtractionOutcome", "extract_text", "limits_from_config"]

_MILLISECONDS = 1000


@dataclass(frozen=True, slots=True)
class ExtractionOutcome:
    """What came of trying to read one file.

    Either `text` is set or `failure` is, never both and never neither.
    `attempted` lists what was tried and why each one gave up, which is what
    lets a user be told something more useful than "extraction failed".
    """

    probe: FileProbe
    text: ExtractedText | None
    failure: str | None
    attempted: tuple[str, ...]
    #: A digest of the final excerpt.  Costs one hash of at most a few thousand
    #: characters, and fixes the key a later decision cache will be built on
    #: before anything depends on it.
    excerpt_hash: str | None
    duration_ms: int

    @property
    def succeeded(self) -> bool:
        return self.text is not None


def limits_from_config(config: Config) -> ExtractLimits:
    """Translate the `[extract]` section into the limits extractors see."""
    section = config.extract
    return ExtractLimits(
        max_input_bytes=section.max_input_bytes,
        timeout_seconds=section.timeout_seconds,
        max_chars=section.max_chars,
        max_output_bytes=section.max_output_bytes,
        max_memory_bytes=section.max_memory_bytes,
        max_cpu_seconds=section.max_cpu_seconds,
        max_archive_entries=section.max_archive_entries,
        max_member_bytes=section.max_member_bytes,
        pdf_max_pages=section.pdf_max_pages,
        include_gps=section.image_include_gps,
    )


def extract_text(
    path: Path,
    *,
    registry: Registry,
    limits: ExtractLimits,
    on_try: Callable[[str], None] | None = None,
) -> ExtractionOutcome:
    """Read at most `limits.max_chars` characters of text out of `path`.

    `on_try` is told the name of each extractor before it starts, for somebody
    who is waiting: one of them takes seconds where the others take milliseconds.

    The file is opened once, with the same guarantees moving it would get, and
    every extractor is handed a `/proc/self/fd` handle on that one descriptor
    rather than the name — so nothing can substitute the file between the probe
    and the read.
    """
    started = time.monotonic()
    deadline = started + limits.timeout_seconds

    fd = open_regular_file(path)
    try:
        probe = probe_fd(fd, path)

        # Both of these refuse before any extractor is asked, so an oversized
        # or empty file costs one open and one stat rather than a dispatch.
        if probe.size_bytes == 0:
            return _failed(probe, "the file is empty", started)
        if probe.size_bytes > limits.max_input_bytes:
            reason = (
                f"the file is {probe.size_bytes} bytes, over the "
                f"{limits.max_input_bytes} byte limit for extraction"
            )
            return _failed(probe, reason, started)

        return _try_each(
            probe,
            Path(fd_path(fd)),
            registry=registry,
            limits=limits,
            deadline=deadline,
            started=started,
            on_try=on_try,
        )
    finally:
        os.close(fd)


def _try_each(
    probe: FileProbe,
    handle: Path,
    *,
    registry: Registry,
    limits: ExtractLimits,
    deadline: float,
    started: float,
    on_try: Callable[[str], None] | None,
) -> ExtractionOutcome:
    """Try each candidate in turn, sharing one deadline between them."""
    attempted: list[str] = []
    candidates = registry.for_probe(probe)

    for extractor in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            attempted.append(f"{extractor.name}: no time left")
            break

        if on_try is not None:
            on_try(extractor.name)
        try:
            produced = extractor.extract(handle, replace(limits, timeout_seconds=remaining))
        except SafetyError:
            # Never caught, never downgraded.  See the module docstring.
            raise
        except ExtractionError as exc:
            attempted.append(f"{extractor.name}: {exc}")
            continue
        except Exception as exc:
            # An extractor that crashes is a degradation like any other, not a
            # reason to lose the file.  Third-party ones especially.
            attempted.append(f"{extractor.name} crashed: {exc!r}")
            continue

        whole, seams = clean_text(produced.text)
        cleaned, truncated = cut_between_identifiers(whole, max_chars=limits.max_chars, seams=seams)
        if not cleaned.strip():
            attempted.append(f"{extractor.name}: produced no text")
            continue

        final = replace(
            produced,
            text=cleaned,
            truncated=produced.truncated or truncated,
            seams=tuple(seam for seam in seams if seam < len(cleaned)),
        )
        return ExtractionOutcome(
            probe=probe,
            text=final,
            failure=None,
            attempted=tuple(attempted),
            excerpt_hash=hash_bytes(cleaned.encode()),
            duration_ms=_elapsed(started),
        )

    reason = attempted[-1] if attempted else f"no extractor handles {probe.media_type}"
    return ExtractionOutcome(
        probe=probe,
        text=None,
        failure=reason,
        attempted=tuple(attempted),
        excerpt_hash=None,
        duration_ms=_elapsed(started),
    )


def _elapsed(started: float) -> int:
    return int((time.monotonic() - started) * _MILLISECONDS)


def _failed(probe: FileProbe, reason: str, started: float) -> ExtractionOutcome:
    """A refusal that happened before any extractor was asked."""
    return ExtractionOutcome(
        probe=probe,
        text=None,
        failure=reason,
        attempted=(),
        excerpt_hash=None,
        duration_ms=_elapsed(started),
    )
