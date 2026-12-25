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

Word and OpenDocument text documents came first.  Spreadsheets and
presentations are here now, and they needed the extra handling this module
originally declined to write.

**A spreadsheet is read as vocabulary, not as a grid.**  A `.xlsx` keeps its
text in `xl/sharedStrings.xml`, a flat table that every cell references by
index, so reading it yields every distinct string in the workbook and no
layout: no coordinates, no rows, no idea which heading sits above which value.
That is a real limitation and it is the right trade for this purpose.  The
question ordo asks is "what is this document about", and "ESCALA DE SERVIÇO,
ATIRADOR, PELOTÃO, 2026" answers it completely; reconstructing the grid would
mean resolving references cell by cell, which is a great deal of code in
service of a question nobody here is asking.  Numbers stay in the sheet parts
and are left there — a column of bare figures is noise to a classifier.

**A presentation is read slide by slide.**  `.pptx` spreads its text across
`ppt/slides/slideN.xml`, so unlike every other format here the body is not one
member but all of them, concatenated in slide order and bounded in total.

The formats that are still absent are the pre-2007 binaries, `.doc` and `.xls`.
Those are OLE2 compound files rather than zips, and nothing in this module
applies to them: there is no archive to open and no markup to strip. They need
either a separate reader or an external tool, and until one exists they route
to triage by name.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.text import strip_tags
from ordo.privacy.redaction import LOOK_AHEAD, cut_value, end_between_identifiers

__all__ = ["OFFICE_MEDIA_TYPES", "OfficeExtractor"]

_OOXML = "application/vnd.openxmlformats-officedocument"
_DOCX = f"{_OOXML}.wordprocessingml.document"
_XLSX = f"{_OOXML}.spreadsheetml.sheet"
_PPTX = f"{_OOXML}.presentationml.presentation"
_ODT = "application/vnd.oasis.opendocument.text"
_ODS = "application/vnd.oasis.opendocument.spreadsheet"
_ODP = "application/vnd.oasis.opendocument.presentation"

OFFICE_MEDIA_TYPES = frozenset({_DOCX, _XLSX, _PPTX, _ODT, _ODS, _ODP})
_EXTENSIONS = frozenset({"docx", "xlsx", "pptx", "odt", "ods", "odp"})


@dataclass(frozen=True, slots=True)
class _Body:
    """Where a format keeps its prose.

    `members` are tried in order and the first that opens wins — the shape
    every single-part format has.  `prefix` is the fallback, and it is a
    different shape: *every* member under it, concatenated.  A presentation
    needs that because its text is one part per slide; a workbook needs it only
    when there is no shared-string table to read, which happens when a producer
    writes its strings inline instead.
    """

    members: tuple[str, ...] = ()
    prefix: str | None = None


#: Adding a format is still adding a row.
_BODIES: dict[str, _Body] = {
    _DOCX: _Body(members=("word/document.xml",)),
    _ODT: _Body(members=("content.xml",)),
    _ODS: _Body(members=("content.xml",)),
    _ODP: _Body(members=("content.xml",)),
    _XLSX: _Body(members=("xl/sharedStrings.xml",), prefix="xl/worksheets/"),
    _PPTX: _Body(prefix="ppt/slides/slide"),
}

#: Where each format keeps its title, author and date.  Missing is normal.
_PROPERTIES: dict[str, str] = {
    _DOCX: "docProps/core.xml",
    _XLSX: "docProps/core.xml",
    _PPTX: "docProps/core.xml",
    _ODT: "meta.xml",
    _ODS: "meta.xml",
    _ODP: "meta.xml",
}

#: Names that identify a format when the container sniffed as a plain zip.
#: ODF formats all share `content.xml`, so the mimetype member decides between
#: them and the bare name is the last resort.
_BY_MEMBER: tuple[tuple[str, str], ...] = (
    ("word/document.xml", _DOCX),
    ("xl/workbook.xml", _XLSX),
    ("ppt/presentation.xml", _PPTX),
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

#: A ceiling on the container's total part count, deliberately not
#: `max_archive_entries`.  That limit is tuned for the archive extractor, which
#: lists every member for a person to read, so a couple of hundred is generous.
#: A document container is a different thing: a forty-slide deck with eight
#: images a slide is three hundred parts and entirely ordinary, and ordo reads
#: a handful of them regardless of how many there are.  What actually bounds
#: the work here is `max_member_bytes`, shared across the parts that are read;
#: this only rejects a container too pathological to be a document at all.
_MAX_CONTAINER_PARTS = 4096

_MAX_MIMETYPE_BYTES = 256
_MAX_PROPERTY_CHARS = 200
#: A value that this cuts has no closing tag left, and is not used at all.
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
                if len(names) > _MAX_CONTAINER_PARTS:
                    msg = (
                        f"the document declares {len(names)} parts, more than the "
                        f"{_MAX_CONTAINER_PARTS} a document container should have"
                    )
                    raise ExtractionError(msg)

                media_type = _identify(archive, names)
                body, wanted = _read_body(archive, media_type, limits)
                metadata = _read_properties(archive, media_type)
        except zipfile.BadZipFile as exc:
            msg = f"the document is not a readable zip container: {exc}"
            raise ExtractionError(msg) from exc
        except OSError as exc:
            msg = f"the document could not be read: {exc}"
            raise ExtractionError(msg) from exc

        text = strip_tags(body[:wanted].decode("utf-8", errors="replace"))
        if len(body) > wanted:
            unfinished = len(body) == wanted + LOOK_AHEAD
            beyond = strip_tags(body.decode("utf-8", errors="replace"), unfinished=unfinished)
            text = end_between_identifiers(
                text, beyond, max_chars=limits.max_chars, unfinished=unfinished
            )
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


def _identify(archive: zipfile.ZipFile, names: list[str]) -> str:
    """Work out which format this is from the parts it contains.

    ODF is asked first and asked properly: a text document, a spreadsheet and a
    presentation all keep their prose in `content.xml`, so the member list
    cannot tell them apart, while the `mimetype` member states the answer.  It
    is one short stored entry at the front of every conforming ODF package.
    """
    present = set(names)
    if "mimetype" in present:
        declared = _read_odf_mimetype(archive)
        if declared in OFFICE_MEDIA_TYPES:
            return declared

    for member, media_type in _BY_MEMBER:
        if member in present:
            return media_type
    msg = "the container holds no Office or OpenDocument body"
    raise ExtractionError(msg)


def _read_odf_mimetype(archive: zipfile.ZipFile) -> str:
    """The declared type of an ODF package, or `""` when it cannot be read."""
    try:
        with archive.open("mimetype") as stream:
            return stream.read(_MAX_MIMETYPE_BYTES).decode("ascii", errors="replace").strip()
    except (KeyError, zipfile.BadZipFile, OSError, ValueError):
        return ""


def _read_body(
    archive: zipfile.ZipFile, media_type: str, limits: ExtractLimits
) -> tuple[bytes, int]:
    """Read the prose-bearing member or members, bounded.

    Returns what was read and how much of it may be shown.  The rest, never more
    than `LOOK_AHEAD`, is there to see what the cut goes through.

    `ZipInfo.file_size` is never trusted: the number is written by whoever
    built the archive, so a bomb simply lies about it.  The defence that
    actually holds is the bounded `read`, which for a member declaring fifty
    megabytes costs exactly what is asked for — and for the multi-part formats
    the budget is shared across every part, so a presentation with a thousand
    slides costs the same ceiling as one with two.

    Over-length is truncation rather than failure.  A long document is normal,
    and a cut in the middle of a tag is harmless to something that removes tags
    by pattern rather than by parsing.
    """
    body = _BODIES[media_type]

    for member in body.members:
        try:
            with archive.open(member) as stream:
                wanted = limits.max_member_bytes
                return stream.read(wanted + LOOK_AHEAD), wanted
        except KeyError:
            continue

    if body.prefix is not None:
        joined, wanted = _read_all_under(archive, body.prefix, limits)
        if joined:
            return joined, wanted

    msg = "the document is missing its body part"
    raise ExtractionError(msg)


def _read_all_under(
    archive: zipfile.ZipFile, prefix: str, limits: ExtractLimits
) -> tuple[bytes, int]:
    """Concatenate every member under `prefix`, in order, within one budget.

    Sorted with the trailing number read as a number, so `slide10` follows
    `slide9` instead of `slide1`.  A presentation read out of order is a
    presentation whose argument no longer holds together, and the excerpt is
    the only thing a classifier ever sees of it.
    """
    members = sorted(
        (name for name in archive.namelist() if name.startswith(prefix) and name.endswith(".xml")),
        key=_natural_key,
    )[: limits.max_archive_entries]

    parts: list[bytes] = []
    remaining = limits.max_member_bytes
    for member in members:
        if remaining <= 0:
            break
        try:
            with archive.open(member) as stream:
                raw = stream.read(remaining + LOOK_AHEAD)
        except (KeyError, zipfile.BadZipFile, OSError, ValueError):
            continue
        remaining -= len(raw)
        parts.append(raw)

    joined = b"\n".join(parts)
    # Below zero is what was read of the last part past the budget.
    return joined, len(joined) + min(remaining, 0)


def _natural_key(name: str) -> tuple[int, str]:
    """Sort `slide2` before `slide10`, which a plain string sort does not."""
    digits = "".join(takewhile(str.isdigit, reversed(Path(name).stem)))[::-1]
    return (int(digits) if digits else 0, name)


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
            found[label] = cut_value(value, max_chars=_MAX_PROPERTY_CHARS)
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
