"""What a file actually is, as opposed to what it is called.

Phase one routed entirely on extensions, which is fine for a rule that says
"put spreadsheets over there" and useless the moment the question is "can this
be read as text".  An extension is a claim made by whoever named the file, and
the two situations where it is wrong are exactly the two that matter: someone
renamed a download and lost the type, or someone chose the name specifically
to be misleading.

So the type is decided by the first `PROBE_BYTES` bytes of content, and the
extension is kept beside it as a second opinion.  Where they disagree,
`FileProbe.mismatch` says so.

The signature table is data rather than a chain of `if`s, scanned
longest-signature-first, because the interesting property of this module is
coverage and a table can be read against a reference by eye.  Everything here
works on a buffer that has already been read; nothing seeks, nothing re-opens,
and the whole probe costs one `read` regardless of how large the file is.
"""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

from ordo.extract.base import FileProbe
from ordo.safety.fsops import fd_path, open_regular_file

__all__ = [
    "PROBE_BYTES",
    "media_type_for_extension",
    "probe_fd",
    "probe_file",
    "sniff_media_type",
]

#: One page.  Every signature below fits inside it, `ustar` at offset 257 being
#: the deepest, and it is enough text to judge whether a file decodes.
PROBE_BYTES = 4096

OCTET_STREAM = "application/octet-stream"
TEXT_PLAIN = "text/plain"

#: `(offset, signature, media type)`, scanned longest signature first so that a
#: more specific match cannot be shadowed by a shorter prefix.
_SIGNATURES: tuple[tuple[int, bytes, str], ...] = (
    (0, b"%PDF-", "application/pdf"),
    (0, b"PK\x03\x04", "application/zip"),
    (0, b"PK\x05\x06", "application/zip"),
    (0, b"PK\x07\x08", "application/zip"),
    (0, b"\x1f\x8b", "application/gzip"),
    (0, b"BZh", "application/x-bzip2"),
    (0, b"\xfd7zXZ\x00", "application/x-xz"),
    (0, b"\x28\xb5\x2f\xfd", "application/zstd"),
    (0, b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed"),
    (0, b"Rar!\x1a\x07", "application/vnd.rar"),
    (257, b"ustar", "application/x-tar"),
    (0, b"\xff\xd8\xff", "image/jpeg"),
    (0, b"\x89PNG\r\n\x1a\n", "image/png"),
    (0, b"GIF87a", "image/gif"),
    (0, b"GIF89a", "image/gif"),
    (0, b"II*\x00", "image/tiff"),
    (0, b"MM\x00*", "image/tiff"),
    (0, b"BM", "image/bmp"),
    (0, b"{\\rtf", "application/rtf"),
    (0, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),
    (0, b"\x7fELF", "application/x-executable"),
    (0, b"MZ", "application/vnd.microsoft.portable-executable"),
    (0, b"\xca\xfe\xba\xbe", "application/java-vm"),
    (0, b"SQLite format 3\x00", "application/vnd.sqlite3"),
    (0, b"OggS", "audio/ogg"),
    (0, b"\x1aE\xdf\xa3", "video/x-matroska"),
    (0, b"ID3", "audio/mpeg"),
    (0, b"\xff\xfb", "audio/mpeg"),
    (0, b"\xff\xf3", "audio/mpeg"),
    (0, b"%!PS", "application/postscript"),
)

#: Byte-order marks, checked *before* the NUL test.  Getting that order wrong
#: classifies every UTF-16 file as binary, since half its bytes are NUL.
_BOMS: tuple[tuple[bytes, str], ...] = (
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)

#: ISO base media files all start `....ftyp<brand>`; the brand decides.
_FTYP_IMAGE_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif"})

#: The `mimetype` member ODF places first and uncompressed, which puts the real
#: type inside the header we already read.  OOXML has no equivalent, so it
#: needs the central-directory look below.
_ODF_MARKER = b"mimetype"
_ODF_TYPES: tuple[str, ...] = (
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.spreadsheet",
    "application/vnd.oasis.opendocument.presentation",
    "application/vnd.oasis.opendocument.graphics",
    "application/epub+zip",
)

#: Which member proves which OOXML-ish format.  Checked in order.
_ZIP_MEMBERS: tuple[tuple[str, str], ...] = (
    (
        "word/document.xml",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
    (
        "xl/workbook.xml",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    (
        "ppt/presentation.xml",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ),
    ("META-INF/container.xml", "application/epub+zip"),
)

#: What an extension claims.  Deliberately not `mimetypes.guess_type`: that
#: reads `/etc/mime.types`, so the same file would be typed differently on two
#: machines, and a probe whose answer depends on the host is not a probe.
_BY_EXTENSION: dict[str, str] = {
    "txt": TEXT_PLAIN,
    "text": TEXT_PLAIN,
    "md": TEXT_PLAIN,
    "markdown": TEXT_PLAIN,
    "rst": TEXT_PLAIN,
    "log": TEXT_PLAIN,
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "srt": TEXT_PLAIN,
    "vtt": TEXT_PLAIN,
    "tex": TEXT_PLAIN,
    "bib": TEXT_PLAIN,
    "patch": TEXT_PLAIN,
    "diff": TEXT_PLAIN,
    "ini": TEXT_PLAIN,
    "cfg": TEXT_PLAIN,
    "conf": TEXT_PLAIN,
    "py": TEXT_PLAIN,
    "sh": TEXT_PLAIN,
    "sql": TEXT_PLAIN,
    "js": TEXT_PLAIN,
    "ts": TEXT_PLAIN,
    "css": TEXT_PLAIN,
    "json": "application/json",
    "toml": "application/toml",
    "yaml": "application/x-yaml",
    "yml": "application/x-yaml",
    "xml": "application/xml",
    "html": "text/html",
    "htm": "text/html",
    "pdf": "application/pdf",
    "zip": "application/zip",
    "gz": "application/gzip",
    "tgz": "application/gzip",
    "bz2": "application/x-bzip2",
    "xz": "application/x-xz",
    "zst": "application/zstd",
    "7z": "application/x-7z-compressed",
    "rar": "application/vnd.rar",
    "tar": "application/x-tar",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "webp": "image/webp",
    "heic": "image/heif",
    "heif": "image/heif",
    "avif": "image/avif",
    "bmp": "image/bmp",
    "rtf": "application/rtf",
    "ps": "application/postscript",
    "doc": "application/x-ole-storage",
    "xls": "application/x-ole-storage",
    "ppt": "application/x-ole-storage",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "odg": "application/vnd.oasis.opendocument.graphics",
    "epub": "application/epub+zip",
    "sqlite": "application/vnd.sqlite3",
    "db": "application/vnd.sqlite3",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "mkv": "video/x-matroska",
    "mp4": "video/mp4",
    "exe": "application/vnd.microsoft.portable-executable",
    "so": "application/x-executable",
}

#: Signature matches that are nonetheless text a human could read.  Everything
#: else that matched a magic number is binary by definition — it has a header.
_TEXTUAL_SIGNATURE_TYPES = frozenset({"application/postscript", "application/rtf"})

#: A file whose header decodes as UTF-8 but is peppered with control characters
#: is not prose.  One percent is generous: real text has none at all.
_CONTROL_TOLERANCE = 0.01
_FIRST_PRINTABLE = 0x20
_ALLOWED_CONTROLS = frozenset({0x09, 0x0A, 0x0D, 0x0C, 0x1B})

#: An ISO base media header is `<4 bytes of size>ftyp<4 bytes of brand>`, and a
#: RIFF header is `RIFF<4 bytes of size><4 bytes of form>`.  Both need twelve.
_CONTAINER_HEADER_BYTES = 12


def media_type_for_extension(extension: str) -> str:
    """What `extension` claims the file is, or `""` if we have no opinion."""
    return _BY_EXTENSION.get(extension.lower().lstrip("."), "")


def _match_signature(header: bytes) -> str | None:
    """Return the media type of the longest matching signature, if any."""
    best: tuple[int, str] | None = None
    for offset, signature, media_type in _SIGNATURES:
        end = offset + len(signature)
        matched = len(header) >= end and header[offset:end] == signature
        if matched and (best is None or len(signature) > best[0]):
            best = (len(signature), media_type)
    return None if best is None else best[1]


def _match_ftyp(header: bytes) -> str | None:
    """Classify an ISO base media file by its brand."""
    if len(header) < _CONTAINER_HEADER_BYTES or header[4:8] != b"ftyp":
        return None
    brand = header[8:12]
    if brand in _FTYP_IMAGE_BRANDS:
        return "image/avif" if brand == b"avif" else "image/heif"
    return "video/mp4"


def _match_riff(header: bytes) -> str | None:
    if len(header) < _CONTAINER_HEADER_BYTES or header[0:4] != b"RIFF":
        return None
    form = header[8:12]
    if form == b"WEBP":
        return "image/webp"
    if form == b"WAVE":
        return "audio/wav"
    return None


def _decodes_as_text(header: bytes) -> bool:
    """Whether `header` looks like the beginning of a text file.

    A strict UTF-8 decode is the test.  The one accommodation is for the read
    boundary: a multibyte sequence chopped in half by `PROBE_BYTES` is a fact
    about our buffer, not about the file, so a failure within the last three
    bytes is retried against the truncated prefix.
    """
    try:
        text = header.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(header) - 3:
            return False
        try:
            text = header[: exc.start].decode("utf-8")
        except UnicodeDecodeError:  # pragma: no cover — the prefix decoded once
            return False

    if not text:
        return True
    controls = sum(
        1 for char in text if ord(char) < _FIRST_PRINTABLE and ord(char) not in _ALLOWED_CONTROLS
    )
    return controls / len(text) <= _CONTROL_TOLERANCE


def _refine_text(header: bytes) -> str:
    """Pick a more specific type within the text family, or stay `text/plain`."""
    stripped = header.lstrip()
    lowered = stripped[:1024].lower()
    if lowered.startswith(b"<!doctype html") or b"<html" in lowered:
        return "text/html"
    if stripped.startswith(b"<?xml"):
        return "application/xml"
    return TEXT_PLAIN


def sniff_media_type(header: bytes) -> tuple[str, bool]:
    """Return `(media type, is_binary)` for the first bytes of a file.

    Order is load-bearing.  Byte-order marks are checked before the NUL test,
    because UTF-16 is half NULs and would otherwise be called binary every
    time.  Magic signatures come before either, because a signature is a
    stronger statement than a heuristic.
    """
    if not header:
        # An empty file is not evidence of anything, and calling it binary
        # would be a claim we cannot support.
        return OCTET_STREAM, False

    for marker, _ in _BOMS:
        if header.startswith(marker):
            return TEXT_PLAIN, False

    matched = _match_signature(header) or _match_ftyp(header) or _match_riff(header)
    if matched is not None:
        textual = matched.startswith("text/") or matched in _TEXTUAL_SIGNATURE_TYPES
        return matched, not textual

    if b"\x00" in header:
        return OCTET_STREAM, True

    if _decodes_as_text(header):
        return _refine_text(header), False

    return OCTET_STREAM, True


def _refine_zip(path: Path, header: bytes) -> str:
    """Tell a document container apart from a plain zip archive.

    ODF writes an uncompressed `mimetype` member first, so its real type is
    already inside the bytes we read.  OOXML has no such marker, so the central
    directory has to be opened — bounded work, since it only reads the index.

    Doing this once, here, is what stops the office and archive extractors from
    both claiming `application/zip` and having to negotiate.
    """
    if header[30 : 30 + len(_ODF_MARKER)] == _ODF_MARKER:
        declared = header[38:150]
        for candidate in _ODF_TYPES:
            if declared.startswith(candidate.encode("ascii")):
                return candidate

    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist()[:512])
    except (zipfile.BadZipFile, OSError, ValueError):
        return "application/zip"

    for member, media_type in _ZIP_MEMBERS:
        if member in names:
            return media_type
    return "application/zip"


def probe_fd(fd: int, path: Path) -> FileProbe:
    """Probe an already-open descriptor, leaving its offset at zero.

    The runner uses this so that a file is opened exactly once per extraction:
    the same descriptor that was checked for being a regular file is the one
    that gets sniffed and then handed to an extractor.
    """
    info = os.fstat(fd)
    os.lseek(fd, 0, os.SEEK_SET)
    header = os.read(fd, PROBE_BYTES)
    os.lseek(fd, 0, os.SEEK_SET)

    media_type, is_binary = sniff_media_type(header)
    if media_type == "application/zip":
        media_type = _refine_zip(Path(fd_path(fd)), header)

    extension = path.suffix.lstrip(".").lower()
    return FileProbe(
        path=path,
        size_bytes=info.st_size,
        extension=extension,
        media_type=media_type,
        declared_media_type=media_type_for_extension(extension),
        header=header,
        is_binary=is_binary,
    )


def probe_file(path: Path) -> FileProbe:
    """Probe `path`, refusing to follow a symlink or open anything unusual."""
    fd = open_regular_file(path)
    try:
        return probe_fd(fd, path)
    finally:
        os.close(fd)
