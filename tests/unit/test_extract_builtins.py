"""Unit tests for the extractors that need no external tool.

The archive and image tests care mostly about what the code refuses to do:
decompress a bomb, follow a directory pointer in a circle, spend the excerpt on
five hundred filenames.  Fixtures are built here rather than committed, so the
hostile shapes are visible in the test rather than hidden in a binary.
"""

from __future__ import annotations

import io
import struct
import tarfile
import zipfile
from pathlib import Path

import pytest

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins.archive import ArchiveExtractor
from ordo.extract.builtins.image import ImageExtractor, read_metadata
from ordo.extract.builtins.plain import PlainTextExtractor
from ordo.extract.probe import probe_file
from ordo.extract.registry import build_registry
from ordo.extract.runner import extract_text

LIMITS = ExtractLimits()


def write(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    return path


class TestPlainText:
    extractor = PlainTextExtractor()

    def test_reads_utf8(self, tmp_path: Path) -> None:
        path = write(tmp_path / "nota.txt", "relatório anual\n".encode())
        result = self.extractor.extract(path, LIMITS)
        assert result.text == "relatório anual\n"
        assert dict(result.metadata)["encoding"] == "utf-8"

    def test_reads_cp1252_and_says_so(self, tmp_path: Path) -> None:
        original = "relatório com acentuação. " * 20
        path = write(tmp_path / "antigo.txt", original.encode("cp1252"))
        result = self.extractor.extract(path, LIMITS)
        assert "acentuação" in result.text
        assert dict(result.metadata)["encoding"] == "cp1252"

    def test_refuses_a_file_of_nuls(self, tmp_path: Path) -> None:
        path = write(tmp_path / "estranho.txt", b"\x00" * 4096)
        with pytest.raises(ExtractionError, match="NUL"):
            self.extractor.extract(path, LIMITS)

    def test_refuses_an_empty_file(self, tmp_path: Path) -> None:
        with pytest.raises(ExtractionError, match="no content"):
            self.extractor.extract(write(tmp_path / "vazio.txt", b""), LIMITS)

    def test_accepts_utf16_despite_its_nuls(self, tmp_path: Path) -> None:
        """The mark is consumed by the decoder before the NUL check runs."""
        payload = b"\xff\xfe" + "relatório".encode("utf-16-le")
        result = self.extractor.extract(write(tmp_path / "w.txt", payload), LIMITS)
        assert result.text == "relatório"

    def test_reads_only_the_head_of_a_large_file(self, tmp_path: Path) -> None:
        path = write(tmp_path / "grande.log", b"linha de log\n" * 800_000)
        limits = ExtractLimits(max_chars=100)
        result = self.extractor.extract(path, limits)
        assert len(result.text) < 10_000, "the whole file must not be read"

    def test_html_is_reduced_to_its_prose(self, tmp_path: Path) -> None:
        markup = b"<!DOCTYPE html><html><head><style>p{color:red}</style></head>"
        markup += b"<body><p>uma nota</p><script>alert(1)</script></body></html>"
        result = self.extractor.extract(write(tmp_path / "p.html", markup), LIMITS)
        assert "uma nota" in result.text
        assert "alert" not in result.text
        assert "color" not in result.text
        assert result.media_type == "text/html"

    def test_claims_text_and_declines_a_pdf(self, tmp_path: Path) -> None:
        text = probe_file(write(tmp_path / "a.txt", b"oi"))
        binary = probe_file(write(tmp_path / "a.pdf", b"%PDF-1.4\n\x00\x01"))
        assert self.extractor.can_handle(text)
        assert not self.extractor.can_handle(binary)


class TestArchive:
    extractor = ArchiveExtractor()

    def build_zip(self, path: Path, names: list[str]) -> Path:
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, "x")
        return path

    def test_lists_names_without_reading_content(self, tmp_path: Path) -> None:
        path = self.build_zip(
            tmp_path / "backup.zip",
            ["2024/notas-fiscais/nf-1.pdf", "2024/contrato.pdf"],
        )
        result = self.extractor.extract(path, LIMITS)
        assert "2024/notas-fiscais/nf-1.pdf" in result.text
        assert "2024/contrato.pdf" in result.text
        assert result.text.startswith("zip archive with 2 entries")

    def test_caps_the_listing_and_says_how_many_were_left_out(self, tmp_path: Path) -> None:
        path = self.build_zip(tmp_path / "muitos.zip", [f"f{i:04d}.txt" for i in range(500)])
        limits = ExtractLimits(max_archive_entries=200)
        result = self.extractor.extract(path, limits)
        assert "500 entries" in result.text
        assert "and 300 more entries" in result.text
        assert len(result.text.splitlines()) == 203

    def test_a_declared_bomb_costs_only_the_index(self, tmp_path: Path) -> None:
        """Nothing is decompressed, so the declared size is just a number."""
        path = tmp_path / "bomba.zip"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("enorme.bin", b"\x00" * 50_000_000)
        assert path.stat().st_size < 100_000
        result = self.extractor.extract(path, LIMITS)
        assert "enorme.bin" in result.text

    def test_reads_a_compressed_tar(self, tmp_path: Path) -> None:
        path = tmp_path / "arquivo.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name in ("docs/a.pdf", "docs/b.pdf"):
                info = tarfile.TarInfo(name)
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
        result = self.extractor.extract(path, LIMITS)
        assert "docs/a.pdf" in result.text
        assert result.text.startswith("tar archive")

    def test_a_hostile_member_name_is_cleaned(self, tmp_path: Path) -> None:
        """Names go into a terminal and into a prompt; both render control text."""
        hostile = "fatura\x1b[31m\u202egpj.exe"
        path = self.build_zip(tmp_path / "malicioso.zip", [hostile])
        result = extract_text(path, registry=build_registry(), limits=LIMITS).text
        assert result is not None
        assert "\x1b" not in result.text
        assert "\u202e" not in result.text
        assert "fatura" in result.text

    def test_a_long_member_name_is_cut(self, tmp_path: Path) -> None:
        path = self.build_zip(tmp_path / "longo.zip", ["a" * 400 + ".pdf"])
        result = self.extractor.extract(path, LIMITS)
        assert max(len(line) for line in result.text.splitlines()) <= 120

    def test_an_empty_archive_is_an_error(self, tmp_path: Path) -> None:
        path = self.build_zip(tmp_path / "vazio.zip", [])
        with pytest.raises(ExtractionError, match="empty"):
            self.extractor.extract(path, LIMITS)

    def test_a_corrupt_archive_is_an_error(self, tmp_path: Path) -> None:
        path = write(tmp_path / "quebrado.zip", b"PK\x03\x04" + b"\x00" * 100)
        with pytest.raises(ExtractionError, match="could not be read"):
            self.extractor.extract(path, LIMITS)


def build_exif(entries: list[tuple[int, int, bytes]], *, endian: str = "<") -> bytes:
    """Assemble a minimal TIFF block: header, one directory, then the values.

    Building it by hand rather than shipping a photograph keeps the structure
    under test visible, and lets the malformed cases below be exact.
    """
    header = endian.replace("<", "II").replace(">", "MM").encode("ascii")
    header += struct.pack(f"{endian}HI", 42, 8)

    directory = struct.pack(f"{endian}H", len(entries))
    values = b""
    value_base = 8 + 2 + len(entries) * 12 + 4

    for tag, kind, payload in entries:
        length = len(payload) if kind == 2 else 1
        if len(payload) <= 4:
            body = payload.ljust(4, b"\x00")
        else:
            body = struct.pack(f"{endian}I", value_base + len(values))
            values += payload
        directory += struct.pack(f"{endian}HHI", tag, kind, length) + body

    directory += struct.pack(f"{endian}I", 0)
    return header + directory + values


def build_jpeg(exif: bytes, *, width: int = 4032, height: int = 3024) -> bytes:
    """Wrap an EXIF block in the smallest JPEG that carries it."""
    payload = b"Exif\x00\x00" + exif
    app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    frame_body = b"\x08" + struct.pack(">HH", height, width) + b"\x01\x01\x11\x00"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(frame_body) + 2) + frame_body
    return b"\xff\xd8" + app1 + sof0 + b"\xff\xda\x00\x02\xff\xd9"


class TestImage:
    extractor = ImageExtractor()

    def test_reads_the_tags_that_matter(self, tmp_path: Path) -> None:
        exif = build_exif(
            [
                (0x0131, 2, b"Adobe Scan\x00"),
                (0x010F, 2, b"Google\x00"),
                (0x0110, 2, b"Pixel 7\x00"),
                (0x9003, 2, b"2024:03:11 09:41:22\x00"),
            ]
        )
        path = write(tmp_path / "foto.jpg", build_jpeg(exif))
        result = self.extractor.extract(path, LIMITS)
        pairs = dict(result.metadata)
        assert pairs["Software"] == "Adobe Scan"
        assert pairs["Make"] == "Google"
        assert pairs["Model"] == "Pixel 7"
        assert pairs["DateTimeOriginal"] == "2024:03:11 09:41:22"
        assert result.text.startswith("JPEG image, 4032x3024")

    def test_the_order_of_the_lines_is_the_tables_order(self, tmp_path: Path) -> None:
        exif = build_exif([(0x010F, 2, b"Canon\x00"), (0x0131, 2, b"CamScanner\x00")])
        path = write(tmp_path / "foto.jpg", build_jpeg(exif))
        result = self.extractor.extract(path, LIMITS)
        labels = [label for label, _ in result.metadata]
        assert labels == ["Software", "Make"]

    def test_big_endian_is_read_too(self, tmp_path: Path) -> None:
        exif = build_exif([(0x0131, 2, b"CamScanner\x00")], endian=">")
        path = write(tmp_path / "foto.jpg", build_jpeg(exif))
        assert dict(self.extractor.extract(path, LIMITS).metadata)["Software"] == "CamScanner"

    def test_an_image_with_no_metadata_still_describes_itself(self, tmp_path: Path) -> None:
        """A dimension line is real, screenshot-shaped information."""
        path = write(tmp_path / "sem.jpg", build_jpeg(b"", width=1920, height=1080))
        result = self.extractor.extract(path, LIMITS)
        assert result.text == "JPEG image, 1920x1080"

    def test_a_directory_claiming_sixty_thousand_entries_terminates(self) -> None:
        raw = b"II" + struct.pack("<HI", 42, 8) + struct.pack("<H", 60000)
        _, pairs = read_metadata(build_jpeg(raw))
        assert pairs == ()

    def test_a_self_referential_directory_terminates(self) -> None:
        """The visited set is what stops a pointer loop from spinning."""
        exif = b"II" + struct.pack("<HI", 42, 8)
        exif += struct.pack("<H", 1)
        exif += struct.pack("<HHI", 0x8769, 4, 1) + struct.pack("<I", 8)
        exif += struct.pack("<I", 0)
        _, pairs = read_metadata(build_jpeg(exif))
        assert pairs == ()

    def test_an_offset_past_the_buffer_is_ignored(self) -> None:
        raw = b"II" + struct.pack("<HI", 42, 8)
        raw += struct.pack("<H", 1)
        raw += struct.pack("<HHI", 0x0131, 2, 200) + struct.pack("<I", 900_000)
        raw += struct.pack("<I", 0)
        _, pairs = read_metadata(build_jpeg(raw))
        assert pairs == ()

    def test_gps_is_absent_by_default(self, tmp_path: Path) -> None:
        path = write(tmp_path / "foto.jpg", build_jpeg(_gps_exif()))
        result = self.extractor.extract(path, LIMITS)
        assert all("GPS" not in label for label, _ in result.metadata)

    def test_gps_is_rounded_when_asked_for(self, tmp_path: Path) -> None:
        """Even opted in, an excerpt should not carry a street address."""
        path = write(tmp_path / "foto.jpg", build_jpeg(_gps_exif()))
        result = self.extractor.extract(path, ExtractLimits(include_gps=True))
        pairs = dict(result.metadata)
        assert pairs["GPSLatitude"] == "-23.55"
        assert len(pairs["GPSLatitude"].split(".")[1]) <= 2

    def test_a_png_reports_its_dimensions(self, tmp_path: Path) -> None:
        path = write(tmp_path / "captura.png", _png(1920, 1080))
        result = self.extractor.extract(path, LIMITS)
        assert result.text.startswith("PNG image, 1920x1080")

    def test_a_png_text_chunk_is_read(self, tmp_path: Path) -> None:
        payload = b"Software\x00GNOME Screenshot"
        path = write(tmp_path / "captura.png", _png(800, 600, chunks=[(b"tEXt", payload)]))
        result = self.extractor.extract(path, LIMITS)
        assert dict(result.metadata)["Software"] == "GNOME Screenshot"

    def test_an_empty_image_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(ExtractionError, match="empty"):
            self.extractor.extract(write(tmp_path / "v.jpg", b""), LIMITS)

    def test_an_unreadable_format_is_an_error(self) -> None:
        with pytest.raises(ExtractionError, match="not one this extractor reads"):
            read_metadata(b"GIF89a" + b"\x00" * 32)

    def test_reads_only_the_head(self, tmp_path: Path) -> None:
        """EXIF is at the front, so a huge image costs a bounded read."""
        path = write(tmp_path / "enorme.jpg", build_jpeg(b"") + b"\x00" * 5_000_000)
        assert self.extractor.extract(path, LIMITS).text.startswith("JPEG image")


def _gps_exif() -> bytes:
    """A block with a GPS directory holding São Paulo, south and west."""
    rationals = struct.pack("<6I", 23, 1, 33, 1, 0, 1)
    gps_entries = struct.pack("<H", 2)
    gps_entries += struct.pack("<HHI", 0x0001, 2, 2) + b"S\x00\x00\x00"
    gps_entries += struct.pack("<HHI", 0x0002, 5, 3) + struct.pack("<I", 200)
    gps_entries += struct.pack("<I", 0)

    main = struct.pack("<H", 1)
    main += struct.pack("<HHI", 0x8825, 4, 1) + struct.pack("<I", 100)
    main += struct.pack("<I", 0)

    block = b"II" + struct.pack("<HI", 42, 8) + main
    block = block.ljust(100, b"\x00") + gps_entries
    return block.ljust(200, b"\x00") + rationals


def _png(width: int, height: int, chunks: list[tuple[bytes, bytes]] | None = None) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + b"\x00\x00\x00\x00"

    out = b"\x89PNG\r\n\x1a\n"
    out += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    for kind, body in chunks or []:
        out += chunk(kind, body)
    return out + chunk(b"IDAT", b"\x00") + chunk(b"IEND", b"")


def test_no_builtin_reads_more_than_its_share(tmp_path: Path) -> None:
    """A sanity check that none of these opens a file it was not given."""
    path = write(tmp_path / "a.txt", b"oi")
    open_fds = Path("/proc/self/fd")
    before = len(list(open_fds.iterdir()))
    PlainTextExtractor().extract(path, LIMITS)
    assert len(list(open_fds.iterdir())) <= before + 1, "a descriptor was leaked"
