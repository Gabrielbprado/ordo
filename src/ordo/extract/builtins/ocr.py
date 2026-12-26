"""Scanned PDFs, through poppler and tesseract, through the sandbox.

This is the extractor `pdf.py` predicted when it chose to say "the PDF has no
extractable text; it is probably a scan" rather than something vaguer.  A
scanned document has no text layer at all — it is a photograph of paper — and
the only way to read one is to recognise the characters in the image.

**It runs second, never first.**  `PdfExtractor` is tried before this one and
usually wins, which is the right order for two reasons.  A PDF with a real text
layer gives back exactly what its author typed, while OCR gives back a guess
with errors in it; and `pdftotext` costs milliseconds where a page of OCR costs
seconds.  So this only ever sees the PDFs the cheap, exact reader gave up on.

**Two tools, chained, each caged separately.**  Tesseract cannot open a PDF, so
`pdftoppm` rasterizes one page to PNG on standard output and tesseract reads
that.  The intermediate image goes through a temporary file rather than a pipe,
because `run_tool` hands its child an already-open descriptor and that is the
property worth keeping: what tesseract reads is provably what poppler produced.
The file has no name, so there is nothing to re-point in between.

**The page budget is smaller than you might expect and the reason is time.**
OCR is seconds per page against milliseconds for everything else in this
package, and the deadline is shared across every extractor the runner tries.
So pages are done one at a time, the remaining budget is checked before each,
and whatever was recognised before the clock ran out is returned rather than
thrown away — a letterhead alone is usually enough to classify a document, and
half an answer beats an exception here.  Pages stop as soon as they hold as much
text as the excerpt may, because the rest would be cut off anyway.
"""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.sandbox import INPUT, run_tool, tool_available
from ordo.extract.text import decode_text

__all__ = ["OCR_NAME", "OCR_TOOL", "RASTER_TOOL", "TESSERACT_HINT", "OcrExtractor"]

#: What this extractor is called in `[extract] disabled_extractors`.
OCR_NAME = "ocr"
OCR_TOOL = "tesseract"
RASTER_TOOL = "pdftoppm"
PDF_MEDIA_TYPE = "application/pdf"

#: Named packages rather than "install tesseract", because the language pack is
#: a separate package everywhere and OCR without one reads Portuguese as noise.
TESSERACT_HINT = (
    "install tesseract-ocr and tesseract-ocr-por (Debian/Ubuntu) "
    "or tesseract and tesseract-langpack-por (Fedora)"
)

#: Portuguese first, English second.  Both are tried against every page, which
#: is what tesseract's `+` means; a document in either is read correctly and one
#: mixing them — a Brazilian CV listing English tooling — is read correctly too.
_LANGUAGES = "por+eng"

#: The longest side of the rasterized page, in pixels.  Roughly A4 at 150 dpi,
#: which is the shoulder of tesseract's accuracy curve — below it recognition
#: falls off sharply, above it the image grows quadratically for little gain.
#: Expressed as a size rather than a resolution so that the cost does not
#: depend on a page size the document gets to declare.
_LONGEST_SIDE = "2000"

#: A page of OCR that has not finished in this long is not going to produce
#: something worth the rest of the budget.
_PAGE_TIMEOUT_SECONDS = 20.0

#: What is left of the time a file may take, for everything around the reading:
#: starting ordo, deciding and writing the result down.
_SPARE_SECONDS = 1.5

#: With less than this left, a tool would only be started to be stopped.
_LEAST_SECONDS = 0.5


@dataclass(frozen=True, slots=True)
class OcrExtractor:
    """Read a scanned PDF by rasterizing it and recognising the characters."""

    name: str = OCR_NAME
    version: str = "1"
    extensions: frozenset[str] = frozenset({"pdf"})
    media_types: frozenset[str] = frozenset({PDF_MEDIA_TYPE})

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type == PDF_MEDIA_TYPE

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        for tool, hint in (
            (RASTER_TOOL, "install poppler-utils or poppler"),
            (OCR_TOOL, TESSERACT_HINT),
        ):
            if tool_available(tool) is None:
                msg = f"{tool} is not installed; {hint} to read scanned PDFs"
                raise ExtractionError(msg)

        # Somebody who allows very little time still gets half of it for OCR.
        allowed = max(limits.timeout_seconds - _SPARE_SECONDS, limits.timeout_seconds / 2)
        deadline = time.monotonic() + allowed
        pages: list[str] = []
        read = 0
        stopped_early = False

        for number in range(1, limits.pdf_max_pages + 1):
            if sum(map(len, pages)) >= limits.max_chars:
                stopped_early = True
                break
            try:
                recognised = _read_page(path, number, limits, deadline=deadline)
            except ExtractionError:
                if not pages:
                    raise
                stopped_early = True
                break
            if recognised is None:
                break
            read += 1
            if recognised.strip():
                pages.append(recognised)

        text = "\n".join(pages)
        if not text.strip():
            msg = (
                "nothing could be recognised in this PDF, even as an image; "
                "its pages may be blank or the file may be damaged"
            )
            raise ExtractionError(msg)

        return ExtractedText(
            text=text,
            extractor=self.name,
            extractor_version=self.version,
            media_type=PDF_MEDIA_TYPE,
            truncated=stopped_early,
            metadata=(
                ("pages_read", str(read)),
                ("recognised_by", f"{OCR_TOOL} ({_LANGUAGES})"),
                # Said in the excerpt's own metadata rather than only in a log,
                # because everything downstream — the classifier, the filename,
                # `ordo explain` — is reasoning about a guess at this document
                # rather than about the document.
                ("note", "read by OCR from a scan; the text is recognised, not authoritative"),
            ),
        )


def _read_page(path: Path, number: int, limits: ExtractLimits, *, deadline: float) -> str | None:
    """Recognise one page, or `None` when there is no such page.

    A PDF's page count is not known here and asking would cost another tool
    run, so the end is found by walking off it: `pdftoppm` past the last page
    writes nothing, which not every version of it calls a success.

    The deadline is passed rather than a duration because two tools run inside
    here, and the second must be given what is left after the first, not what
    was left before it started.
    """
    raster = run_tool(
        RASTER_TOOL,
        [
            "-png",
            # Bounds the image by its longest side rather than by dots per
            # inch.  A PDF declaring a page the size of a football field is
            # a legal PDF, and `-r` would faithfully rasterize it into
            # gigabytes; `-scale-to` gives the same picture of an A4 page
            # and cannot be talked into more.
            "-scale-to",
            _LONGEST_SIDE,
            "-f",
            str(number),
            "-l",
            str(number),
            "-singlefile",
            # Nothing after the input, and the image comes out on standard
            # output.  The `-` that `pdftotext` accepts there would be taken as
            # a name, and leave a `-.png` wherever ordo happened to be running.
            INPUT,
        ],
        source=path,
        limits=limits,
        timeout_seconds=_budget(deadline),
    )
    # An image that hit the output ceiling is cut in the middle, and half a
    # picture is not a page to be recognised.
    if raster.exit_code != 0 or raster.truncated or not raster.stdout:
        return None

    try:
        with tempfile.TemporaryFile() as image:
            image.write(raster.stdout)
            image.flush()
            recognised = run_tool(
                OCR_TOOL,
                [INPUT, "-", "-l", _LANGUAGES],
                source=Path(f"/proc/self/fd/{image.fileno()}"),
                limits=limits,
                timeout_seconds=_budget(deadline),
            )
    except OSError as exc:  # no room for the image, or nowhere to put it
        msg = f"the page image could not be handed to {OCR_TOOL}: {exc.strerror}"
        raise ExtractionError(msg) from exc

    if recognised.exit_code != 0:
        detail = recognised.stderr.splitlines()[0] if recognised.stderr else "no further detail"
        msg = f"{OCR_TOOL} exited with {recognised.exit_code}: {detail}"
        raise ExtractionError(msg)

    text, _ = decode_text(recognised.stdout)
    return text


def _budget(deadline: float) -> float:
    """What one tool may have: whatever is left, capped, and never more than that."""
    left = deadline - time.monotonic()
    if left < _LEAST_SECONDS:
        msg = "there was no time left to read this PDF as an image"
        raise ExtractionError(msg)
    return min(left, _PAGE_TIMEOUT_SECONDS)
