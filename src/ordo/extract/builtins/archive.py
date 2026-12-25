"""What is inside an archive, by name only.

Reading member *content* would mean running extractors recursively over data
an attacker chose, inside a process that then has to bound each nested run
separately.  That is a large amplification surface bought for very little,
because the classification question an archive raises is answered by the names
alone: `backup.zip` holding `2024/notas-fiscais/*.pdf` is a folder of invoices,
and the paths say so without a byte of the invoices being decompressed.

The tar path uses streaming mode deliberately.  `tarfile.open(mode="r:*")`
decompresses the entire stream up front in order to build a member index, which
is exactly the mechanism a tar bomb relies on; `r|*` walks members one at a
time and can be stopped after a bounded number of them.  Nothing here is ever
asked to extract anything, so the extraction filters and their traversal
questions do not arise at all.

Member names are attacker-controlled text that ends up in a terminal and in a
model's prompt, so each goes through the same cleaning as any other extracted
text and is cut to a sensible length.  Nothing downstream may turn one of these
into a path; they are strings to be shown, and `resolve_safe_destination` is
the only thing in ordo permitted to produce a path that gets written to.
"""

from __future__ import annotations

import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractedText, ExtractLimits, FileProbe
from ordo.privacy.redaction import cut_value

__all__ = ["ARCHIVE_MEDIA_TYPES", "ArchiveExtractor"]

ARCHIVE_MEDIA_TYPES = frozenset(
    {
        "application/zip",
        "application/x-tar",
        "application/gzip",
        "application/x-bzip2",
        "application/x-xz",
    }
)

_EXTENSIONS = frozenset({"zip", "tar", "gz", "tgz", "bz2", "xz"})

#: Names longer than this are almost always generated, and spending the
#: excerpt's character budget on one is a poor trade.
_MAX_NAME_CHARS = 120

_KIB = 1024.0


@dataclass(frozen=True, slots=True)
class ArchiveExtractor:
    """List an archive's contents without decompressing any of them."""

    name: str = "archive"
    version: str = "1"
    extensions: frozenset[str] = _EXTENSIONS
    media_types: frozenset[str] = ARCHIVE_MEDIA_TYPES

    def can_handle(self, probe: FileProbe) -> bool:
        return probe.media_type in ARCHIVE_MEDIA_TYPES

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText:
        if zipfile.is_zipfile(path):
            kind, names, total, count = _read_zip(path, limits)
        else:
            kind, names, total, count = _read_tar(path, limits)

        if count == 0:
            msg = f"the {kind} archive is empty"
            raise ExtractionError(msg)

        return ExtractedText(
            text=_render(kind, names, total=total, count=count),
            extractor=self.name,
            extractor_version=self.version,
            media_type="application/zip" if kind == "zip" else "application/x-tar",
            metadata=(("entries", str(count)), ("uncompressed_bytes", str(total))),
        )


def _read_zip(path: Path, limits: ExtractLimits) -> tuple[str, list[str], int, int]:
    """Read a zip's central directory, which is an index and not the data."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = [
                _clean(info.filename)
                for info in entries[: limits.max_archive_entries]
                if not info.is_dir()
            ]
            total = sum(info.file_size for info in entries)
            return "zip", names, total, len(entries)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        msg = f"the archive could not be read: {exc}"
        raise ExtractionError(msg) from exc


def _read_tar(path: Path, limits: ExtractLimits) -> tuple[str, list[str], int, int]:
    """Walk a tar stream one member at a time, stopping at the entry cap.

    Streaming is the whole point.  A seekable open builds a full member index
    first, which for a compressed tar means decompressing all of it — and a tar
    bomb is precisely a small file that decompresses to something enormous.
    """
    names: list[str] = []
    total = 0
    count = 0
    try:
        with tarfile.open(path, mode="r|*") as archive:
            for member in archive:
                count += 1
                total += member.size
                if member.isfile() and len(names) < limits.max_archive_entries:
                    names.append(_clean(member.name))
                if count >= limits.max_archive_entries:
                    break
    except (tarfile.TarError, OSError, EOFError) as exc:
        msg = f"the archive could not be read: {exc}"
        raise ExtractionError(msg) from exc
    return "tar", names, total, count


def _clean(name: str) -> str:
    """Keep one member name on one line of the listing, and short.

    Invisible characters stay in it.  The runner deletes them from the whole
    listing, and it has to see them to know where they were.
    """
    return cut_value(" ".join(name.split()), max_chars=_MAX_NAME_CHARS)


def _render(kind: str, names: list[str], *, total: int, count: int) -> str:
    """Lay the listing out flat and sorted rather than as an indented tree.

    An indented tree spends the excerpt's character budget on whitespace, and
    a classifier reads the paths just as well with the directories repeated.
    """
    header = f"{kind} archive with {count} entries, {_size(total)} uncompressed"
    listed = sorted(set(names))
    lines = [header, "", *listed]
    hidden = count - len(listed)
    if hidden > 0:
        lines.append(f"... and {hidden} more entries")
    return "\n".join(lines)


def _size(total: int) -> str:
    value = float(total)
    for unit in ("B", "KB", "MB", "GB"):
        if value < _KIB or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= _KIB
    return f"{value:.1f} GB"  # pragma: no cover — the loop always returns
