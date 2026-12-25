"""No cut made while a file is read leaves the start of an identifier behind.

Half a card number is something no detector recognises, so it would be shown.
`max_chars` is the runner's and is tested there.  These are the earlier ones:
each test puts the cut at every position inside the identifier.
"""

from __future__ import annotations

import io
import struct
import tarfile
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from ordo.extract.base import ExtractedText, ExtractLimits, Extractor
from ordo.extract.builtins import pdf
from ordo.extract.builtins.archive import ArchiveExtractor
from ordo.extract.builtins.image import ImageExtractor
from ordo.extract.builtins.office import OfficeExtractor
from ordo.extract.builtins.pdf import PdfExtractor
from ordo.extract.builtins.plain import PlainTextExtractor
from ordo.extract.sandbox import ToolResult
from ordo.extract.text import normalize_text
from ordo.privacy.redaction import LOOK_AHEAD

IDENTIFIERS = [
    "4111 1111 1111 1111",
    "529.982.247-25",
    "529 982 247 25",
    "ana.silva@example.com",
    "GB82 WEST 1234 5698 7654 32",
]

#: What stands right after the cut, in the middle of the identifier.  The last
#: one fills all that is read past the cut, so the rest is never seen.
AT_THE_CUT = {"nothing": "", "invisible": "\u200b", "far": "\u200b" * LOOK_AHEAD}

LIMITS = ExtractLimits(max_member_bytes=5000, max_output_bytes=5000)

#: The type of a reader: a place to write to, and the text around a cut, as what
#: comes before it and what comes after.  Returns what the extractor shows.
Reader = Callable[[Path, str, str], str]


def _extract(extractor: Extractor, path: Path) -> ExtractedText:
    return extractor.extract(path, LIMITS)


def _package(path: Path, parts: dict[str, str]) -> ExtractedText:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return _extract(OfficeExtractor(), path)


def _property(tmp_path: Path, before: str, after: str) -> str:
    title = f"{before.rjust(200, 'a')}{after}"
    parts = {
        "word/document.xml": "<w:p>texto</w:p>",
        "docProps/core.xml": f"<dc:title>{title}</dc:title>",
    }
    return dict(_package(tmp_path / "a.docx", parts).metadata)["title"].lstrip("a")


def _zip_name(tmp_path: Path, before: str, after: str) -> str:
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{before.rjust(120, 'a')}{after}", "x")
    return _extract(ArchiveExtractor(), path).text.splitlines()[2].lstrip("a")


def _tar_name(tmp_path: Path, before: str, after: str) -> str:
    path = tmp_path / "a.tar"
    with tarfile.open(path, "w") as archive:
        info = tarfile.TarInfo(f"{before.rjust(120, 'a')}{after}")
        archive.addfile(info, io.BytesIO())
    return _extract(ArchiveExtractor(), path).text.splitlines()[2].lstrip("a")


def _png(tmp_path: Path, value: bytes) -> str:
    chunks = [(b"IHDR", struct.pack(">II", 1, 1) + bytes(5)), (b"tEXt", b"Title\0" + value)]
    body = b"".join(struct.pack(">I", len(data)) + kind + data + bytes(4) for kind, data in chunks)
    path = tmp_path / "a.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + body)
    return dict(_extract(ImageExtractor(), path).metadata).get("Title", "")


def _image_field(tmp_path: Path, before: str, after: str) -> str:
    return _png(tmp_path, f"{before.rjust(256, 'a')}{after}".encode()).lstrip("a")


def _image_chunk(tmp_path: Path, before: str, after: str) -> str:
    """The value is cut at 4096 bytes first, with the six of its name."""
    return _png(tmp_path, before.encode().rjust(4090) + after.encode())


def _plain(tmp_path: Path, before: str, after: str) -> str:
    path = tmp_path / "a.txt"
    path.write_bytes(b"x\n" + before.encode().rjust(4000 * 8 + 4096 - 2) + after.encode())
    return _extract(PlainTextExtractor(), path).text.removeprefix("x\n")


def _utf16(tmp_path: Path, before: str, after: str) -> str:
    path = tmp_path / "a.txt"
    head = f"x\n{before.rjust((4000 * 8 + 4096) // 2 - 3)}"
    path.write_bytes(b"\xff\xfe" + f"{head}{after}".encode("utf-16-le"))
    return _extract(PlainTextExtractor(), path).text.removeprefix("x\n")


def _html(tmp_path: Path, before: str, after: str) -> str:
    path = tmp_path / "a.html"
    start = b"<html>x\n"
    head = before.encode().rjust(4000 * 8 + 4096 - len(start))
    path.write_bytes(start + head + after.encode())
    return _extract(PlainTextExtractor(), path).text.removeprefix("x\n")


def _body(tmp_path: Path, before: str, after: str) -> str:
    parts = {"word/document.xml": before.rjust(5000) + after}
    return _package(tmp_path / "a.docx", {**parts}).text


def _slides(tmp_path: Path, before: str, after: str) -> str:
    first = "<a:p>x</a:p>".ljust(2000)
    parts = {
        "ppt/presentation.xml": "",
        "ppt/slides/slide1.xml": first,
        "ppt/slides/slide2.xml": before.rjust(3000) + after,
    }
    return _package(tmp_path / "a.pptx", parts).text.lstrip().removeprefix("x")


def _pdf(tmp_path: Path, before: str, after: str) -> str:
    output = (before.rjust(5000) + after).encode()

    def run_tool(*_: object, limits: ExtractLimits, **__: object) -> ToolResult:
        kept = output[: limits.max_output_bytes]
        return ToolResult(kept, "", 0, 1, truncated=len(kept) < len(output))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pdf, "run_tool", run_tool)
        patch.setattr(pdf, "tool_available", lambda name: name)
        return _extract(PdfExtractor(), tmp_path).text


READERS: dict[str, Reader] = {
    "document property": _property,
    "zip name": _zip_name,
    "tar name": _tar_name,
    "image field": _image_field,
    "image chunk": _image_chunk,
    "plain text": _plain,
    "utf-16": _utf16,
    "html": _html,
    "document body": _body,
    "slides": _slides,
    "pdf output": _pdf,
}

every_reader = pytest.mark.parametrize("read", READERS.values(), ids=READERS.keys())


@every_reader
@pytest.mark.parametrize("between", AT_THE_CUT.values(), ids=AT_THE_CUT.keys())
@pytest.mark.parametrize("identifier", IDENTIFIERS)
def test_no_cut_goes_through_an_identifier(
    tmp_path: Path, read: Reader, identifier: str, between: str
) -> None:
    for at in range(1, len(identifier)):
        shown = read(tmp_path, f" nota {identifier[:at]}", f"{between}{identifier[at:]} fim")
        assert normalize_text(shown) == "nota", at


@pytest.mark.parametrize(
    ("before", "identifier", "after"),
    [
        ("", "4111 1111 1111 1111", " 12/27 123"),
        ("2024 ", "5555 5555 5555 4444", ""),
        ("", "3782 822463 10005", " 1234"),
        ("", "GB82 WEST 1234 5698 7654 32", " BIC CGDIPTPL"),
        ("NF12 ", "GB82 WEST 1234 5698 7654 32", ""),
    ],
)
@every_reader
def test_a_neighbour_does_not_hide_what_the_cut_goes_through(
    tmp_path: Path, read: Reader, *, before: str, identifier: str, after: str
) -> None:
    for at in range(1, len(identifier)):
        shown = read(tmp_path, f" nota {before}{identifier[:at]}", f"{identifier[at:]}{after} fim")
        assert normalize_text(shown) == f"nota {before}".strip(), at


@every_reader
def test_an_ordinary_text_is_cut_where_it_always_was(tmp_path: Path, read: Reader) -> None:
    for at in range(1, len("palavra")):
        before = f" nota de 2024, {'palavra'[:at]}"
        shown = read(tmp_path, before, f"{'palavra'[at:]} fim " * 2000)
        assert normalize_text(shown) == before.strip()


@every_reader
def test_an_identifier_that_ends_at_the_cut_stays(tmp_path: Path, read: Reader) -> None:
    shown = read(tmp_path, " nota 529.982.247-25", " fim")
    assert normalize_text(shown) == "nota 529.982.247-25"


@pytest.mark.parametrize("read", [_html, _body, _slides], ids=["html", "body", "slides"])
@pytest.mark.parametrize(
    "between",
    [
        "</b><b>",
        "<!-- 1 > 0 -->",
        f'<b title="{"x " * LOOK_AHEAD}">',
        f"<b></b>{'<b> </b><b c=' * LOOK_AHEAD}",
        f"<!-- {'> x ' * LOOK_AHEAD}-->",
    ],
    ids=["tags", "comment", "long tag", "many tags", "long comment"],
)
def test_markup_in_an_identifier_does_not_hide_it(
    tmp_path: Path, read: Reader, between: str
) -> None:
    """Whether the cut is in front of the markup or inside it."""
    first, rest = "4111 1111", " 1111 1111 fim"
    for inside in range(min(len(between), 12)):
        shown = read(tmp_path, f" nota {first}{between[:inside]}", between[inside:] + rest)
        assert normalize_text(shown) == "nota", inside


def test_an_entity_in_an_identifier_does_not_hide_it(tmp_path: Path) -> None:
    for at in range(1, len("&#64;")):
        shown = _html(tmp_path, f" nota ana.silva{'&#64;'[:at]}", f"{'&#64;'[at:]}example.com")
        assert normalize_text(shown) == "nota", at


def test_many_invisible_characters_neither_hide_it_nor_take_long(tmp_path: Path) -> None:
    """To look for an identifier between every two of them would take minutes."""
    identifier = "\u200b".join("4111 1111 1111 1111")
    names = [
        f"{index:03}{identifier[:21].rjust(117)}{identifier[21:]}\u200b" for index in range(200)
    ]
    noise = "1\u200b" * 10_000
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as archive:
        for name in names:
            archive.writestr(f"{name.replace('  ', 'a ')}{noise}", "")
    start = time.monotonic()
    shown = _extract(ArchiveExtractor(), tmp_path / "a.zip").text
    assert time.monotonic() - start < 4
    assert "4" not in "".join(line[3:] for line in shown.splitlines()[2:])


def test_what_was_deleted_is_still_known_after_a_cut(tmp_path: Path) -> None:
    """An identifier that starts at a seam needs it to be recognised."""
    shown = _property(tmp_path, " x\u200b529.982.247-25 nota 4111 1111", " 1111 1111 fim")
    assert shown == " x\u200b529.982.247-25 nota"
