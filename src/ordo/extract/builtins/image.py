"""What a photograph says about itself.

No pixels are decoded here, and that is the design rather than a limitation.
Pillow's value is decoding images — the large, historically CVE-dense part,
all of it C: libjpeg-turbo, libtiff, libwebp, openjpeg, zlib.  ordo wants none
of it.  It wants a handful of metadata tags, which live in a small
table-structured block near the front of the file and can be read with
arithmetic over a buffer we already bounded.  Adding an image decoder to a
process that is deliberately fed hostile files, in order to reach a pure-Python
attribute, would be a poor trade — and worse, an in-process decode sits outside
the subprocess sandbox entirely, so it would be the one part of extraction with
no confinement at all.

The failure mode of a bug in the parser below is `ExtractionError`, not memory
corruption.  Every loop has an explicit bound, every offset is checked against
the buffer, and the pointers between directories are followed once each with a
visited set, so a self-referential file terminates rather than spinning.

The single most valuable tag is `Software`.  "Adobe Scan", "CamScanner",
"Microsoft Lens" means the image is a scanned *document* — an invoice, a
contract, a receipt — and not a photograph, which is exactly the distinction
ordo's whole reason for existing turns on.  `DateTimeOriginal` is next: it is
when the picture was taken, which is a far better date for a filename than when
the file happened to be written.

GPS coordinates are read but left out of the excerpt unless asked for.  They
are the most identifying thing an image carries, and the excerpt is precisely
what would be sent to a remote provider if one is ever configured.  Even when
included they are rounded to about a kilometre.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.privacy.redaction import LOOK_AHEAD, VALUE_LOOK_AHEAD, end_between_identifiers

__all__ = ["EXIF_TAGS", "IMAGE_MEDIA_TYPES", "ImageExtractor", "read_metadata"]

IMAGE_MEDIA_TYPES = frozenset({"image/jpeg", "image/tiff", "image/png"})
_EXTENSIONS = frozenset({"jpg", "jpeg", "tif", "tiff", "png"})

#: EXIF lives in the first APP1 segment, right after the start of the image.
#: A quarter of a megabyte covers that plus any embedded thumbnail.
_HEAD_BYTES = 256 * 1024

#: Tags worth reading, in the order they are printed.  A tuple rather than a
#: dict so the output order is the table's order and not an insertion accident.
EXIF_TAGS: tuple[tuple[int, str], ...] = (
    (0x0131, "Software"),
    (0x010F, "Make"),
    (0x0110, "Model"),
    (0xA434, "LensModel"),
    (0x9003, "DateTimeOriginal"),
    (0x9004, "DateTimeDigitized"),
    (0x0132, "DateTime"),
    (0x010E, "ImageDescription"),
    (0x013B, "Artist"),
    (0x8298, "Copyright"),
    (0x0112, "Orientation"),
)

_EXIF_IFD_POINTER = 0x8769
_GPS_IFD_POINTER = 0x8825
_PIXEL_X = 0xA002
_PIXEL_Y = 0xA003

#: TIFF value types, as `(struct code, bytes each)`.  An unknown type is
#: rejected rather than guessed at.
_TYPES: dict[int, tuple[str, int]] = {
    1: ("B", 1),  # BYTE
    2: ("s", 1),  # ASCII
    3: ("H", 2),  # SHORT
    4: ("I", 4),  # LONG
    5: ("II", 8),  # RATIONAL
    6: ("b", 1),  # SBYTE
    7: ("s", 1),  # UNDEFINED
    8: ("h", 2),  # SSHORT
    9: ("i", 4),  # SLONG
    10: ("ii", 8),  # SRATIONAL
    11: ("f", 4),  # FLOAT
    12: ("d", 8),  # DOUBLE
}

#: A directory with more entries than this is malformed or hostile; real ones
#: hold a few dozen.
_MAX_IFD_ENTRIES = 512
#: A single value longer than this is not a tag we want.
_MAX_VALUE_BYTES = 4096
#: How far the JPEG marker walk will go before giving up.
_MAX_SEGMENTS = 64
#: How many PNG chunks are inspected for text.
_MAX_PNG_CHUNKS = 32
_MAX_TEXT_CHARS = 256

_ENTRY_BYTES = 12
_INLINE_VALUE_BYTES = 4
_TIFF_HEADER_BYTES = 8

#: About a kilometre, which is enough to say "this was taken in São Paulo" and
#: not enough to say which building.
_GPS_DECIMALS = 2

#: Enough of a start-of-frame payload to hold the precision byte and both
#: dimensions.
_MIN_FRAME_PAYLOAD = 5

#: A PNG chunk header is a four-byte length and a four-byte kind.
_PNG_CHUNK_HEADER = 8

#: Degrees, minutes and seconds.
_COORDINATE_PARTS = 3

#: TIFF's literal magic number, which is the answer to everything.
_TIFF_MAGIC = 42

_ORIENTATION_TAG = 0x0112

#: The JPEG markers this walk cares about.  Everything else is skipped by its
#: declared length, which is what makes the walk bounded rather than a search.
#: Every JPEG marker starts with this byte.
_MARKER_PREFIX = 0xFF
_MARKER_APP1 = 0xE1
_MARKER_SOS = 0xDA
_MARKER_EOI = 0xD9
_FRAME_MARKERS = frozenset({0xC0, 0xC1, 0xC2})
_STANDALONE_MARKERS = frozenset({*range(0xD0, 0xD9), 0x01})

#: A PNG IHDR body is two four-byte dimensions and five bytes of format.
_MIN_IHDR_BYTES = 8

_ORIENTATIONS = {
    1: "normal",
    3: "rotated 180",
    6: "rotated 90 clockwise",
    8: "rotated 90 counter-clockwise",
}


@dataclass(frozen=True, slots=True)
class ImageExtractor:
    """Describe an image from its metadata, without decoding it."""

    name: str = "image"
    version: str = "1"
    extensions: frozenset[str] = _EXTENSIONS
    media_types: frozenset[str] = IMAGE_MEDIA_TYPES

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type in IMAGE_MEDIA_TYPES

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        raw = _read_head(path)
        if not raw:
            msg = "the image is empty"
            raise ExtractionError(msg)

        kind, pairs = read_metadata(raw, include_gps=limits.include_gps)
        lines = [kind, *(f"{key}: {value}" for key, value in pairs)]
        return ExtractedText(
            text="\n".join(lines),
            extractor=self.name,
            extractor_version=self.version,
            media_type=_MEDIA_TYPE_BY_KIND.get(kind.split(" ", 1)[0], "image/jpeg"),
            metadata=pairs,
        )


_MEDIA_TYPE_BY_KIND = {"JPEG": "image/jpeg", "PNG": "image/png", "TIFF": "image/tiff"}


def read_metadata(
    raw: bytes, *, include_gps: bool = False
) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Return `(description line, metadata pairs)` for image bytes.

    Never raises for malformed input: an image whose metadata cannot be read is
    still an image, and "PNG image, 1920x1080" is real, screenshot-shaped
    information that beats reporting nothing at all.
    """
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return _read_png(raw)
    if raw.startswith(b"\xff\xd8"):
        return _read_jpeg(raw, include_gps=include_gps)
    if raw[:4] in (b"II*\x00", b"MM\x00*"):
        pairs = _read_tiff(raw, include_gps=include_gps)
        return "TIFF image", pairs
    msg = "the image format is not one this extractor reads"
    raise ExtractionError(msg)


def _read_head(path: Path) -> bytes:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError as exc:
        msg = f"cannot read {path}: {exc.strerror}"
        raise ExtractionError(msg) from exc
    try:
        return os.read(fd, _HEAD_BYTES)
    finally:
        os.close(fd)


def _read_jpeg(raw: bytes, *, include_gps: bool) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Walk JPEG markers for the EXIF segment and the frame header."""
    exif: bytes = b""
    width = height = 0
    offset = 2

    for _ in range(_MAX_SEGMENTS):
        if offset + 4 > len(raw) or raw[offset] != _MARKER_PREFIX:
            break
        marker = raw[offset + 1]
        if marker in (_MARKER_EOI, _MARKER_SOS):
            # Pixel data starts here; nothing past it is metadata.
            break
        if marker in _STANDALONE_MARKERS:
            offset += 2
            continue

        (length,) = struct.unpack_from(">H", raw, offset + 2)
        payload = raw[offset + 4 : offset + 2 + length]
        if marker == _MARKER_APP1 and payload.startswith(b"Exif\x00\x00"):
            exif = payload[6:]
        elif marker in _FRAME_MARKERS and len(payload) >= _MIN_FRAME_PAYLOAD:
            height, width = struct.unpack_from(">HH", payload, 1)
        offset += 2 + length

    pairs = _read_tiff(exif, include_gps=include_gps) if exif else ()
    return _describe("JPEG", width, height, pairs), pairs


def _read_png(raw: bytes) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Read IHDR for dimensions, then a bounded walk for text chunks.

    PNG carries no EXIF traditionally, but desktop screenshot tools write
    `Software` into a `tEXt` chunk — and "this is a screenshot" is a strong
    classification signal for very little code.
    """
    width = height = 0
    found: list[tuple[str, str]] = []
    offset = 8

    for _ in range(_MAX_PNG_CHUNKS):
        if offset + _PNG_CHUNK_HEADER > len(raw):
            break
        (length,) = struct.unpack_from(">I", raw, offset)
        kind = raw[offset + 4 : offset + 8]
        # A little more than is shown, to see what the cut goes through.
        body = raw[offset + 8 : offset + 8 + min(length, _MAX_VALUE_BYTES + LOOK_AHEAD)]

        if kind == b"IHDR" and len(body) >= _MIN_IHDR_BYTES:
            width, height = struct.unpack_from(">II", body, 0)
        elif kind in (b"tEXt", b"iTXt") and b"\x00" in body:
            key, _, value = body.partition(b"\x00")
            name = key.decode("latin-1", errors="replace")
            if name in ("Software", "Description", "Title", "Author"):
                value = value.lstrip(b"\x00")
                shown = max(_MAX_VALUE_BYTES - (len(body) - len(value)), 0)
                cleaned = _clean_value(value, shown=shown, cut=len(body) < length)
                found.append((name, cleaned))
        elif kind == b"IDAT":
            break  # pixel data starts; nothing textual follows that we want

        offset += 12 + length

    pairs = tuple(found)
    return _describe("PNG", width, height, pairs), pairs


def _read_tiff(raw: bytes, *, include_gps: bool) -> tuple[tuple[str, str], ...]:
    """Read the tags we care about out of a TIFF header and its directories."""
    if len(raw) < _TIFF_HEADER_BYTES:
        return ()
    if raw[:2] == b"II":
        endian = "<"
    elif raw[:2] == b"MM":
        endian = ">"
    else:
        return ()

    magic, first = struct.unpack_from(endian + "HI", raw, 2)
    if magic != _TIFF_MAGIC:
        return ()

    collected: dict[int, object] = {}
    gps: dict[int, object] = {}
    visited: set[int] = set()

    _read_ifd(raw, first, endian, collected, visited)
    for pointer, target in ((_EXIF_IFD_POINTER, collected), (_GPS_IFD_POINTER, gps)):
        offset = collected.get(pointer)
        if isinstance(offset, int):
            _read_ifd(raw, offset, endian, target, visited)

    return _select(collected, gps, include_gps=include_gps)


def _read_ifd(
    raw: bytes,
    offset: int,
    endian: str,
    into: dict[int, object],
    visited: set[int],
) -> None:
    """Read one image file directory into `into`.

    `visited` is what keeps a file whose directories point at each other — or
    at themselves — from looping.  IFD1, the thumbnail directory, is
    deliberately never followed: it describes a smaller copy of the same image
    and has nothing to add.
    """
    if offset in visited or offset <= 0 or offset + 2 > len(raw):
        return
    visited.add(offset)

    (count,) = struct.unpack_from(endian + "H", raw, offset)
    count = min(count, _MAX_IFD_ENTRIES)

    for index in range(count):
        entry = offset + 2 + index * _ENTRY_BYTES
        if entry + _ENTRY_BYTES > len(raw):
            return
        tag, kind, length = struct.unpack_from(endian + "HHI", raw, entry)
        value = _read_value(raw, entry + 8, endian, kind, length)
        if value is not None:
            into[tag] = value


def _read_value(raw: bytes, at: int, endian: str, kind: int, length: int) -> object | None:
    """Read one entry's value, inline or through its offset, or `None`."""
    if kind not in _TYPES:
        return None
    code, size = _TYPES[kind]
    total = size * length
    if total <= 0 or total > _MAX_VALUE_BYTES:
        return None

    if total > _INLINE_VALUE_BYTES:
        (pointer,) = struct.unpack_from(endian + "I", raw, at)
        if pointer <= 0 or pointer + total > len(raw):
            return None
        start = pointer
    else:
        start = at

    if code == "s":
        return _clean_value(raw[start : start + total])
    if code in ("II", "ii"):
        return _read_rationals(raw, start, endian, code, length)
    values = struct.unpack_from(f"{endian}{length}{code}", raw, start)
    return values[0] if length == 1 else values


def _read_rationals(raw: bytes, start: int, endian: str, code: str, length: int) -> object:
    """Read `length` rationals as floats, treating a zero denominator as zero."""
    signed = "i" if code == "ii" else "I"
    out: list[float] = []
    for index in range(length):
        numerator, denominator = struct.unpack_from(f"{endian}2{signed}", raw, start + index * 8)
        out.append(numerator / denominator if denominator else 0.0)
    return out[0] if length == 1 else tuple(out)


def _clean_value(raw: bytes, *, shown: int = _MAX_VALUE_BYTES, cut: bool = False) -> str:
    """Decode an ASCII tag value, stopping at its first NUL.

    Only the first `shown` bytes of it may be returned.  `cut` says that `raw`
    is not the whole value.
    """
    value, ended, _ = raw.partition(b"\x00")
    text = value.decode("utf-8", errors="replace").strip()
    head = value[:shown].decode("utf-8", errors="replace").strip()[:_MAX_TEXT_CHARS]
    if head == text and (ended or not cut):
        return text
    ahead = text[: len(head) + VALUE_LOOK_AHEAD]
    unfinished = len(ahead) < len(text) or (cut and not ended)
    return end_between_identifiers(head, ahead, max_chars=_MAX_TEXT_CHARS, unfinished=unfinished)


def _select(
    collected: dict[int, object],
    gps: dict[int, object],
    *,
    include_gps: bool,
) -> tuple[tuple[str, str], ...]:
    """Turn raw tags into the printable pairs, in the table's order."""
    pairs: list[tuple[str, str]] = []
    for tag, label in EXIF_TAGS:
        value = collected.get(tag)
        if value is None or value == "":
            continue
        if tag == _ORIENTATION_TAG:
            described = _ORIENTATIONS.get(int(value) if isinstance(value, int) else 0)
            if described is None:
                continue
            pairs.append((label, described))
            continue
        pairs.append((label, str(value)))

    width = collected.get(_PIXEL_X)
    height = collected.get(_PIXEL_Y)
    if isinstance(width, int) and isinstance(height, int) and width and height:
        pairs.append(("PixelDimensions", f"{width}x{height}"))

    if include_gps:
        pairs.extend(_gps_pairs(gps))
    return tuple(pairs)


def _gps_pairs(gps: dict[int, object]) -> list[tuple[str, str]]:
    """Render coordinates, rounded, or nothing if they are not both present."""
    out: list[tuple[str, str]] = []
    for tag, label in ((0x0002, "GPSLatitude"), (0x0004, "GPSLongitude")):
        value = gps.get(tag)
        if not isinstance(value, tuple) or len(value) != _COORDINATE_PARTS:
            continue
        degrees, minutes, seconds = (float(part) for part in value)
        decimal = degrees + minutes / 60 + seconds / 3600
        reference = gps.get(tag - 1)
        if isinstance(reference, str) and reference.upper() in ("S", "W"):
            decimal = -decimal
        out.append((label, f"{round(decimal, _GPS_DECIMALS)}"))
    return out


def _describe(kind: str, width: int, height: int, pairs: tuple[tuple[str, str], ...]) -> str:
    """The first line: format and size, which is information even with no tags."""
    if not width or not height:
        for label, value in pairs:
            if label == "PixelDimensions":
                return f"{kind} image, {value}"
        return f"{kind} image"
    return f"{kind} image, {width}x{height}"
