"""Unit tests for content probing.

The guarantee under test is that the answer comes from the bytes, and that the
extension is only ever a second opinion.  Where the two disagree, the probe has
to say so — but only when the disagreement is real, because a warning that
fires on `.md` versus `.txt` is a warning nobody reads.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from ordo.errors import SafetyError, SymlinkError
from ordo.extract.probe import (
    OCTET_STREAM,
    PROBE_BYTES,
    TEXT_PLAIN,
    media_type_for_extension,
    probe_file,
    sniff_media_type,
)

#: The smallest byte strings that are supposed to be recognised, and what they
#: are.  Kept as a table so it can be checked against a magic-number reference
#: by eye rather than by reading control flow.
SIGNATURES: list[tuple[bytes, str]] = [
    (b"%PDF-1.7\n", "application/pdf"),
    (b"PK\x03\x04" + b"\x00" * 40, "application/zip"),
    (b"\x1f\x8b\x08\x00", "application/gzip"),
    (b"BZh9", "application/x-bzip2"),
    (b"\xfd7zXZ\x00\x00", "application/x-xz"),
    (b"\x28\xb5\x2f\xfd\x00", "application/zstd"),
    (b"7z\xbc\xaf\x27\x1c\x00", "application/x-7z-compressed"),
    (b"Rar!\x1a\x07\x00", "application/vnd.rar"),
    (b"\xff\xd8\xff\xe0", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF89a\x00", "image/gif"),
    (b"II*\x00\x08", "image/tiff"),
    (b"MM\x00*\x00", "image/tiff"),
    (b"BM\x00\x00", "image/bmp"),
    (b"{\\rtf1\\ansi", "application/rtf"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),
    (b"\x7fELF\x02\x01", "application/x-executable"),
    (b"SQLite format 3\x00", "application/vnd.sqlite3"),
    (b"OggS\x00", "audio/ogg"),
    (b"\x1aE\xdf\xa3\x00", "video/x-matroska"),
    (b"ID3\x03", "audio/mpeg"),
    (b"%!PS-Adobe-3.0\n", "application/postscript"),
    (b"\x00\x00\x00\x18ftypheic", "image/heif"),
    (b"\x00\x00\x00\x18ftypavif", "image/avif"),
    (b"\x00\x00\x00\x18ftypisom", "video/mp4"),
    (b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
]


def write(path: Path, payload: bytes) -> Path:
    path.write_bytes(payload)
    return path


class TestSniffing:
    @pytest.mark.parametrize(("header", "expected"), SIGNATURES)
    def test_recognises_a_signature(self, header: bytes, expected: str) -> None:
        # `ustar` sits at offset 257, so tar needs a padded buffer of its own.
        media_type, _ = sniff_media_type(header)
        assert media_type == expected

    def test_recognises_tar_at_its_offset(self) -> None:
        header = b"\x00" * 257 + b"ustar\x00" + b"\x00" * 100
        assert sniff_media_type(header)[0] == "application/x-tar"

    def test_a_longer_signature_wins_over_a_shorter_prefix(self) -> None:
        # `MZ` and `\xd0\xcf...` both start plausibly; the eight-byte OLE
        # signature must not be shadowed by anything shorter.
        header = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        assert sniff_media_type(header)[0] == "application/x-ole-storage"

    def test_plain_text_is_text(self) -> None:
        media_type, is_binary = sniff_media_type(b"uma nota fiscal\n")
        assert media_type == TEXT_PLAIN
        assert not is_binary

    def test_html_is_refined_within_the_text_family(self) -> None:
        assert sniff_media_type(b"<!DOCTYPE html>\n<html><body>oi</body></html>")[0] == "text/html"

    def test_xml_is_refined_within_the_text_family(self) -> None:
        assert sniff_media_type(b'<?xml version="1.0"?><nota/>')[0] == "application/xml"

    def test_an_empty_file_is_not_binary(self) -> None:
        """Nothing is not evidence of anything, least of all of being binary."""
        media_type, is_binary = sniff_media_type(b"")
        assert media_type == OCTET_STREAM
        assert not is_binary

    def test_a_file_of_nuls_is_binary(self) -> None:
        media_type, is_binary = sniff_media_type(b"\x00" * PROBE_BYTES)
        assert media_type == OCTET_STREAM
        assert is_binary

    @pytest.mark.parametrize(
        "bom",
        [b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00"],
    )
    def test_a_byte_order_mark_beats_the_nul_test(self, bom: bytes) -> None:
        """Half of UTF-16 is NULs, so the BOM has to be checked first."""
        payload = bom + "relatório".encode("utf-16-le")
        media_type, is_binary = sniff_media_type(payload)
        assert media_type == TEXT_PLAIN
        assert not is_binary

    def test_a_multibyte_sequence_cut_by_the_read_boundary_is_still_text(self) -> None:
        """The chopped character is a fact about our buffer, not the file."""
        payload = ("á" * 2048).encode()[: PROBE_BYTES - 1]
        assert payload[-1] == 0xC3, "the buffer must genuinely end mid-sequence"
        media_type, is_binary = sniff_media_type(payload)
        assert media_type == TEXT_PLAIN
        assert not is_binary

    def test_an_invalid_sequence_early_in_the_buffer_is_binary(self) -> None:
        """Only a failure at the very end is excused as a read boundary."""
        payload = b"\xc3" + b"a" * 400
        assert sniff_media_type(payload) == (OCTET_STREAM, True)

    def test_text_peppered_with_control_characters_is_binary(self) -> None:
        payload = b"".join(b"a\x01\x02\x03" for _ in range(200))
        assert sniff_media_type(payload) == (OCTET_STREAM, True)

    def test_latin1_bytes_that_do_not_decode_are_binary(self) -> None:
        assert sniff_media_type(b"\xe9\xe9\xe9\xe9" * 50) == (OCTET_STREAM, True)


class TestExtensionOpinions:
    def test_a_known_extension_has_an_opinion(self) -> None:
        assert media_type_for_extension("pdf") == "application/pdf"
        assert media_type_for_extension(".PDF") == "application/pdf"

    def test_an_unknown_extension_has_none(self) -> None:
        assert media_type_for_extension("qwerty") == ""


class TestProbeFile:
    def test_content_beats_the_name(self, tmp_path: Path) -> None:
        path = write(tmp_path / "leiame.txt", b"%PDF-1.4\n%\xc3\xa4\n")
        probe = probe_file(path)
        assert probe.media_type == "application/pdf"
        assert probe.declared_media_type == TEXT_PLAIN

    def test_a_zip_named_pdf_reports_the_disagreement(self, tmp_path: Path) -> None:
        path = tmp_path / "documento.pdf"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("a.txt", "oi")
        probe = probe_file(path)
        assert probe.media_type == "application/zip"
        mismatch = probe.mismatch
        assert mismatch is not None
        assert "application/zip" in mismatch
        assert "application/pdf" in mismatch

    def test_an_executable_named_pdf_is_binary_and_reported(self, tmp_path: Path) -> None:
        path = write(tmp_path / "relatorio.pdf", b"\x7fELF\x02\x01\x01" + b"\x00" * 64)
        probe = probe_file(path)
        assert probe.is_binary
        assert probe.mismatch is not None

    def test_no_disagreement_within_the_text_family(self, tmp_path: Path) -> None:
        """`.md` sniffing as text/plain is the extension being imprecise."""
        path = write(tmp_path / "leiame.md", b"# titulo\n\ncorpo\n")
        probe = probe_file(path)
        assert probe.media_type == TEXT_PLAIN
        assert probe.mismatch is None

    def test_no_disagreement_within_the_zip_family(self, tmp_path: Path) -> None:
        """A `.docx` is a zip; the container being honest is not a lie."""
        path = tmp_path / "contrato.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", "<w:p>oi</w:p>")
        probe = probe_file(path)
        assert probe.media_type.endswith("wordprocessingml.document")
        assert probe.mismatch is None

    def test_an_unknown_extension_never_disagrees(self, tmp_path: Path) -> None:
        path = write(tmp_path / "coisa.qwerty", b"%PDF-1.4\n")
        assert probe_file(path).mismatch is None

    def test_odf_is_recognised_from_its_uncompressed_manifest(self, tmp_path: Path) -> None:
        path = tmp_path / "carta.odt"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(
                zipfile.ZipInfo("mimetype"),
                "application/vnd.oasis.opendocument.text",
                compress_type=zipfile.ZIP_STORED,
            )
            archive.writestr("content.xml", "<text:p>oi</text:p>")
        assert probe_file(path).media_type == "application/vnd.oasis.opendocument.text"

    def test_a_plain_zip_stays_a_plain_zip(self, tmp_path: Path) -> None:
        path = tmp_path / "fotos.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("a.jpg", "\xff\xd8\xff")
        assert probe_file(path).media_type == "application/zip"

    def test_records_size_and_extension(self, tmp_path: Path) -> None:
        path = write(tmp_path / "nota.TXT", b"abc")
        probe = probe_file(path)
        assert probe.size_bytes == 3
        assert probe.extension == "txt"
        assert probe.header == b"abc"

    def test_a_file_without_an_extension(self, tmp_path: Path) -> None:
        probe = probe_file(write(tmp_path / "LEIAME", b"oi"))
        assert probe.extension == ""
        assert probe.declared_media_type == ""
        assert probe.mismatch is None

    def test_reads_at_most_one_page(self, tmp_path: Path) -> None:
        path = write(tmp_path / "grande.txt", b"a" * (PROBE_BYTES * 4))
        probe = probe_file(path)
        assert len(probe.header) == PROBE_BYTES
        assert probe.size_bytes == PROBE_BYTES * 4

    def test_refuses_to_follow_a_symlink(self, tmp_path: Path) -> None:
        target = write(tmp_path / "alvo.txt", b"oi")
        link = tmp_path / "atalho.txt"
        link.symlink_to(target)
        with pytest.raises(SymlinkError):
            probe_file(link)

    def test_refuses_a_directory(self, tmp_path: Path) -> None:
        with pytest.raises(SafetyError):
            probe_file(tmp_path)
