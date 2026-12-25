"""Files that are already text.

The only interesting decision here is how much to read.  A two-gigabyte log
yields exactly the same four thousand characters as its first thirty-two
kilobytes, so reading the rest is pure cost paid for nothing.  The head is
sized from the character ceiling with generous slack for multibyte characters
and for whitespace that normalization will collapse away.  A little more is
read to see whether that cut goes through an identifier, and is never shown.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.extract.text import decode_text, strip_tags
from ordo.privacy.redaction import LOOK_AHEAD, end_between_identifiers

__all__ = ["PLAIN_EXTENSIONS", "PLAIN_MEDIA_TYPES", "PlainTextExtractor"]

#: Types this claims outright, beyond everything under `text/`.
PLAIN_MEDIA_TYPES = frozenset(
    {
        "application/json",
        "application/xml",
        "application/toml",
        "application/x-yaml",
    }
)

#: Extensions that make this extractor willing to try even when the content
#: sniffed as something else — as long as the file is not binary.  A `.csv`
#: that begins with a byte-order mark is still a `.csv`.
PLAIN_EXTENSIONS = frozenset(
    {
        "txt", "text", "md", "markdown", "rst", "log", "csv", "tsv",
        "json", "yaml", "yml", "toml", "ini", "cfg", "conf",
        "xml", "html", "htm", "srt", "vtt", "tex", "bib",
        "patch", "diff", "py", "sh", "sql", "js", "ts", "css",
    }
)  # fmt: skip

#: Types whose text is markup that should be reduced to its prose.  Tag soup
#: classifies acceptably at four thousand characters, but a page that is mostly
#: `<script>` does not, and the stripper already exists for office documents.
_MARKUP_TYPES = frozenset({"text/html", "application/xml"})

#: Worst case four bytes per character, times eight for the whitespace and
#: markup that will be collapsed or removed, plus a page of slack.
_BYTES_PER_CHAR = 8
_SLACK_BYTES = 4096


@dataclass(frozen=True, slots=True)
class PlainTextExtractor:
    """Read a text file, or refuse if it turns out not to be one."""

    name: str = "plain"
    version: str = "1"
    extensions: frozenset[str] = PLAIN_EXTENSIONS
    media_types: frozenset[str] = PLAIN_MEDIA_TYPES

    def can_handle(self, probe: FileProbe) -> bool:
        if probe.media_type.startswith("text/") or probe.media_type in PLAIN_MEDIA_TYPES:
            return True
        return probe.extension in PLAIN_EXTENSIONS and not probe.is_binary

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        wanted = min(
            limits.max_input_bytes,
            limits.max_chars * _BYTES_PER_CHAR + _SLACK_BYTES,
        )
        ahead = _read_head(path, wanted + LOOK_AHEAD)
        raw = ahead[:wanted]

        if not raw:
            msg = "the file has no content to read"
            raise ExtractionError(msg)

        text, encoding = decode_text(raw)
        # The NUL check comes after decoding rather than before it, because a
        # UTF-16 file is half NULs and would otherwise be rejected as binary
        # every time.  `decode_text` has already consumed the mark that says so.
        if "\x00" in text:
            msg = "the file contains NUL bytes, so it is not text"
            raise ExtractionError(msg)

        media_type = _media_type(text)
        markup = media_type in _MARKUP_TYPES
        if markup:
            text = strip_tags(text)
        if len(ahead) > wanted:
            unfinished = len(ahead) == wanted + LOOK_AHEAD
            beyond = ahead.decode(encoding, errors="replace")
            if markup:
                beyond = strip_tags(beyond, unfinished=unfinished)
            text = end_between_identifiers(
                text, beyond, max_chars=limits.max_chars, unfinished=unfinished
            )

        return ExtractedText(
            text=text,
            extractor=self.name,
            extractor_version=self.version,
            media_type=media_type,
            metadata=(("encoding", encoding),),
        )


def _read_head(path: Path, size: int) -> bytes:
    """Read at most `size` bytes from the start of `path`."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError as exc:
        msg = f"cannot read {path}: {exc.strerror}"
        raise ExtractionError(msg) from exc
    try:
        chunks: list[bytes] = []
        remaining = size
        while remaining > 0:
            chunk = os.read(fd, min(remaining, 1024 * 1024))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _media_type(text: str) -> str:
    """Re-derive the type from the decoded head.

    An extractor is handed a descriptor handle rather than a name, so it has no
    extension to consult.  Reading it out of the text is both what is available
    and what is honest: the file says what it is.
    """
    head = text.lstrip()[:1024].lower()
    if head.startswith("<!doctype html") or "<html" in head:
        return "text/html"
    if head.startswith("<?xml"):
        return "application/xml"
    return "text/plain"
