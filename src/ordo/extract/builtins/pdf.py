"""PDF text, through poppler, through the sandbox.

Nothing here parses a PDF.  Writing a PDF parser is a multi-year project whose
failure mode is memory corruption, and poppler already exists and is already
maintained; the useful thing ordo can add is not a better parser but a better
cage.  So `pdftotext` runs under `sandbox.run_tool`, with a memory ceiling, a
CPU ceiling, a wall clock, a stripped environment, its own session, and the
file handed over as an already-open descriptor rather than a name.

Two choices in the invocation are worth explaining.

`-layout` preserves the visual arrangement of the page instead of emitting
text in reading order.  ordo's motivating document is a Brazilian nota fiscal,
whose useful fields — issuer, date, total — sit in a table; reading order
interleaves the columns into something no classifier can use, while `-layout`
keeps them aligned at the cost of padding spaces that normalization collapses
anyway.

The page limit is small on purpose.  The first two pages of almost any
document carry the letterhead, the date and the subject, which is what
classification turns on; the remaining forty pages of a contract cost time and
add nothing the excerpt has room for.

`can_handle` claims PDFs whether or not poppler is installed, and the missing
tool is reported from inside `extract`.  Declining instead would make the
runner say "no extractor handles application/pdf", which tells the user nothing
they can act on — where "install poppler-utils" is a sentence they can follow.
Graceful absence means a useful message, not silence.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.sandbox import INPUT, run_tool, tool_available
from ordo.extract.text import decode_text
from ordo.privacy.redaction import LOOK_AHEAD, end_between_identifiers

__all__ = ["PDF_MEDIA_TYPE", "PDF_TOOL", "POPPLER_HINT", "PdfExtractor"]

PDF_TOOL = "pdftotext"
PDF_MEDIA_TYPE = "application/pdf"

#: Named packages rather than "install poppler", because the package is called
#: something different everywhere and guessing wrong wastes the user's time.
POPPLER_HINT = "install poppler-utils (Debian/Ubuntu/Fedora) or poppler (Arch)"

#: poppler's documented exit codes.  Anything else falls through to a generic
#: message carrying whatever the tool said for itself.
_EXIT_MESSAGES: dict[int, str] = {
    1: "the PDF could not be opened; it may be damaged",
    2: "the PDF's output file could not be written",
    3: "the PDF forbids text extraction",
}


@dataclass(frozen=True, slots=True)
class PdfExtractor:
    """Read a PDF's first pages by running poppler in the sandbox."""

    name: str = "pdf"
    version: str = "1"
    extensions: frozenset[str] = frozenset({"pdf"})
    media_types: frozenset[str] = frozenset({PDF_MEDIA_TYPE})

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type == PDF_MEDIA_TYPE

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        if tool_available(PDF_TOOL) is None:
            msg = f"{PDF_TOOL} is not installed; {POPPLER_HINT} to read PDFs by content"
            raise ExtractionError(msg)

        arguments = [
            "-q",
            "-layout",
            "-enc",
            "UTF-8",
            "-eol",
            "unix",
            "-nopgbrk",
            "-f",
            "1",
            "-l",
            str(limits.pdf_max_pages),
            INPUT,
            "-",
        ]
        wanted = limits.max_output_bytes
        # A little more, to see whether the ceiling goes through an identifier.
        ceiling = replace(limits, max_output_bytes=wanted + LOOK_AHEAD)
        result = run_tool(PDF_TOOL, arguments, source=path, limits=ceiling)

        if result.exit_code != 0:
            raise ExtractionError(_failure(result.exit_code, result.stderr))

        text, encoding = decode_text(result.stdout[:wanted])
        truncated = len(result.stdout) > wanted
        if truncated:
            text = end_between_identifiers(
                text,
                result.stdout.decode(encoding, errors="replace"),
                max_chars=limits.max_chars,
                unfinished=result.truncated,
            )
        if not text.strip():
            # Honest rather than vague, and the hook a future OCR extractor
            # plugs into: this is exactly the case OCR would answer.
            msg = "the PDF has no extractable text; it is probably a scan"
            raise ExtractionError(msg)

        return ExtractedText(
            text=text,
            extractor=self.name,
            extractor_version=self.version,
            media_type=PDF_MEDIA_TYPE,
            truncated=truncated,
            metadata=(("pages_read", str(limits.pdf_max_pages)),),
        )


def _failure(exit_code: int, stderr: str) -> str:
    """Turn poppler's exit code into something a person can act on."""
    if exit_code < 0:
        return (
            f"{PDF_TOOL} was killed by signal {-exit_code}; "
            "it exceeded its memory or CPU limit reading this file"
        )
    known = _EXIT_MESSAGES.get(exit_code)
    if known is not None:
        return known
    detail = stderr.splitlines()[0] if stderr else "no further detail"
    return f"{PDF_TOOL} exited with {exit_code}: {detail}"
