"""Word and OpenDocument files, read without an XML parser.

A `.docx` is a zip holding XML, and the obvious way to read one is to parse
that XML.  This module deliberately does not, and the reason deserves to be
stated plainly rather than left to be inferred.

An XML parser handed a document from the internet has a standing list of ways
to be attacked: external entity expansion reaching a local file or a network
address, billion-laughs expansion turning a kilobyte into gigabytes, quadratic
blowup, parameter entities, external DTD fetches.  `defusedxml` exists to
mitigate all of them, and mitigating is genuinely worse than not being subject
to them.  Reducing markup to its prose with bounded pattern replacement makes
every one of those attacks *inapplicable*: nothing ever resolves a declaration,
so there is no expansion to bound and no fetch to disable.  The price is that
the document tree cannot be queried, and we never want to query it — the whole
requirement is "the words, in order".

The decompression bomb is handled separately and does need bounding, since it
lives in the zip layer rather than the XML.  Each member is read through a
bounded `read`, which for a member declaring fifty megabytes of zeros costs
exactly the bytes asked for.

Phase two ships Word and OpenDocument text documents.  Spreadsheets and
presentations are absent on purpose rather than forgotten: a spreadsheet's text
lives in a shared-string table referenced by cell, so it needs its own handling
to produce anything a reader would recognise, and doing that badly is worse
than routing it to triage.  Adding a format is a row in `_MEMBERS`.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.text import strip_tags

__all__ = ["OFFICE_MEDIA_TYPES", "OfficeExtractor"]

_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_ODT = "application/vnd.oasis.opendocument.text"

OFFICE_MEDIA_TYPES = frozenset({_DOCX, _ODT})
_EXTENSIONS = frozenset({"docx", "odt"})

#: Which member carries the prose, per format.  Adding a format is adding a row.
_MEMBERS: dict[str, tuple[str, ...]] = {
    _DOCX: ("word/document.xml",),
    _ODT: ("content.xml",),
}

#: Where each format keeps its title, author and date.  Missing is normal.
_PROPERTIES: dict[str, str] = {
    _DOCX: "docProps/core.xml",
    _ODT: "meta.xml",
}

#: Names that identify a format when the container sniffed as a plain zip.
_BY_MEMBER: tuple[tuple[str, str], ...] = (
    ("word/document.xml", _DOCX),
    ("content.xml", _ODT),
)

#: Document properties worth carrying, as `(element name, label)`.  Read with
#: the same bounded replacement as everything else, never with a parser.
_PROPERTY_FIELDS: tuple[tuple[str, str], ...] = (
    ("dc:title", "title"),
    ("dc:creator", "author"),
    ("dc:date", "date"),
    ("dcterms:created", "created"),
    ("meta:creation-date", "created"),
)

_MAX_PROPERTY_CHARS = 200
_MAX_PROPERTY_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class OfficeExtractor:
    """Read the prose out of a Word or OpenDocument file."""

    name: str = "office"
    version: str = "1"
    extensions: frozenset[str] = _EXTENSIONS
    media_types: frozenset[str] = OFFICE_MEDIA_TYPES

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type in OFFICE_MEDIA_TYPES

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        try:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                if len(names) > limits.max_archive_entries:
                    msg = (
                        f"the document declares {len(names)} parts, more than the "
                        f"{limits.max_archive_entries} allowed"
                    )
                    raise ExtractionError(msg)

                media_type = _identify(names)
                body = _read_body(archive, media_type, limits)
                metadata = _read_properties(archive, media_type)
        except zipfile.BadZipFile as exc:
            msg = f"the document is not a readable zip container: {exc}"
            raise ExtractionError(msg) from exc
        except OSError as exc:
            msg = f"the document could not be read: {exc}"
            raise ExtractionError(msg) from exc

        text = strip_tags(body)
        if not text.strip():
            msg = "the document contains no text"
            raise ExtractionError(msg)

        return ExtractedText(
            text=text,
            extractor=self.name,
            extractor_version=self.version,
            media_type=media_type,
            metadata=metadata,
        )


def _identify(names: list[str]) -> str:
    """Work out which format this is from the parts it contains."""
    present = set(names)
    for member, media_type in _BY_MEMBER:
        if member in present:
            return media_type
    msg = "the container holds neither a Word nor an OpenDocument body"
    raise ExtractionError(msg)


def _read_body(archive: zipfile.ZipFile, media_type: str, limits: ExtractLimits) -> str:
    """Read the prose-bearing member, bounded.

    `ZipInfo.file_size` is checked first, but it is only a cheap gate: the
    number is written by whoever built the archive, so a bomb simply lies about
    it.  The defence that actually holds is the bounded `read` below, which for
    a member declaring fifty megabytes costs exactly what is asked for.

    Over-length is truncation rather than failure.  A long document is normal,
    and a cut in the middle of a tag is harmless to something that removes tags
    by pattern rather than by parsing.
    """
    last: Exception | None = None
    for member in _MEMBERS[media_type]:
        try:
            with archive.open(member) as stream:
                return stream.read(limits.max_member_bytes).decode("utf-8", errors="replace")
        except KeyError as exc:
            last = exc
    msg = f"the document is missing its body part: {last}"
    raise ExtractionError(msg)


def _read_properties(archive: zipfile.ZipFile, media_type: str) -> tuple[tuple[str, str], ...]:
    """Pull title, author and date out of the properties part, if there is one.

    Absent properties are ordinary, so nothing here raises; the metadata simply
    comes back shorter.
    """
    member = _PROPERTIES.get(media_type)
    if member is None:  # pragma: no cover — every declared format has one
        return ()

    try:
        with archive.open(member) as stream:
            raw = stream.read(_MAX_PROPERTY_BYTES).decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile, OSError, ValueError):
        return ()

    found: dict[str, str] = {}
    for element, label in _PROPERTY_FIELDS:
        value = _between(raw, element)
        if value and label not in found:
            found[label] = value[:_MAX_PROPERTY_CHARS]
    return tuple(sorted(found.items()))


def _between(raw: str, element: str) -> str:
    """Return the text inside the first `<element ...>...</element>`, or `""`.

    A string search rather than a parse, for the same reason as everything else
    in this module: there is no document tree to walk, only a value to lift out.
    """
    opening = raw.find(f"<{element}")
    if opening < 0:
        return ""
    start = raw.find(">", opening)
    closing = raw.find(f"</{element}>", start)
    if start < 0 or closing < 0:
        return ""
    return strip_tags(raw[start + 1 : closing]).strip()
