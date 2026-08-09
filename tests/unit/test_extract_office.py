"""Unit tests for reading office documents without an XML parser.

The two that matter are the decompression bomb and the external entity.  Both
are built here rather than committed, so what makes them hostile is visible in
the test.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins.office import OfficeExtractor
from ordo.extract.probe import probe_file

LIMITS = ExtractLimits()

DOCX_BODY = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:body>"
    "<w:p><w:r><w:t>Contrato de prestação</w:t></w:r></w:p>"
    "<w:p><w:r><w:t>Cláusula primeira</w:t></w:r></w:p>"
    "</w:body></w:document>"
)

DOCX_PROPERTIES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<cp:coreProperties xmlns:cp="x" xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<dc:title>Contrato 2024</dc:title>"
    "<dc:creator>Maria Silva</dc:creator>"
    "<dc:date>2024-03-11</dc:date>"
    "</cp:coreProperties>"
)

ODT_BODY = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<office:document-content xmlns:office="x" xmlns:text="y">'
    "<office:body><office:text>"
    "<text:h>Recibo</text:h>"
    "<text:p>Valor total</text:p>"
    "</office:text></office:body></office:document-content>"
)


def build_docx(path: Path, body: str = DOCX_BODY, properties: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", body)
        if properties is not None:
            archive.writestr("docProps/core.xml", properties)
    return path


def build_odt(path: Path, body: str = ODT_BODY) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype"),
            "application/vnd.oasis.opendocument.text",
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr("content.xml", body)
    return path


class TestReading:
    extractor = OfficeExtractor()

    def test_reads_a_word_document(self, tmp_path: Path) -> None:
        result = self.extractor.extract(build_docx(tmp_path / "c.docx"), LIMITS)
        assert "Contrato de prestação" in result.text
        assert "Cláusula primeira" in result.text

    def test_paragraphs_become_separate_lines(self, tmp_path: Path) -> None:
        result = self.extractor.extract(build_docx(tmp_path / "c.docx"), LIMITS)
        lines = [line for line in result.text.splitlines() if line.strip()]
        assert lines == ["Contrato de prestação", "Cláusula primeira"]

    def test_reads_an_opendocument_file(self, tmp_path: Path) -> None:
        result = self.extractor.extract(build_odt(tmp_path / "r.odt"), LIMITS)
        assert "Recibo" in result.text
        assert "Valor total" in result.text

    def test_reads_the_document_properties(self, tmp_path: Path) -> None:
        path = build_docx(tmp_path / "c.docx", properties=DOCX_PROPERTIES)
        metadata = dict(self.extractor.extract(path, LIMITS).metadata)
        assert metadata["title"] == "Contrato 2024"
        assert metadata["author"] == "Maria Silva"
        assert metadata["date"] == "2024-03-11"

    def test_missing_properties_are_ordinary(self, tmp_path: Path) -> None:
        result = self.extractor.extract(build_docx(tmp_path / "c.docx"), LIMITS)
        assert result.metadata == ()

    def test_claims_what_the_probe_calls_a_document(self, tmp_path: Path) -> None:
        probe = probe_file(build_docx(tmp_path / "c.docx"))
        assert self.extractor.can_handle(probe)


class TestHostileDocuments:
    extractor = OfficeExtractor()

    def test_an_external_entity_reaches_nothing(self, tmp_path: Path) -> None:
        """No parser means no XXE to defend against, rather than one defended.

        The declaration is removed as markup and the reference is left as
        literal text, because nothing here resolves anything a document
        declares about itself.
        """
        body = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE w:document [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            "<w:document><w:body><w:p><w:t>&xxe;</w:t></w:p></w:body></w:document>"
        )
        result = self.extractor.extract(build_docx(tmp_path / "x.docx", body=body), LIMITS)
        assert "root:" not in result.text
        assert "/bin/" not in result.text
        assert "ENTITY" not in result.text
        assert "&xxe;" in result.text

    def test_a_billion_laughs_expands_to_nothing(self, tmp_path: Path) -> None:
        declarations = "".join(
            f'<!ENTITY lol{i} "&lol{i - 1};&lol{i - 1};&lol{i - 1};">' for i in range(1, 10)
        )
        body = (
            '<?xml version="1.0"?>'
            f'<!DOCTYPE w:document [<!ENTITY lol0 "aaaa">{declarations}]>'
            "<w:document><w:body><w:p><w:t>&lol9;</w:t></w:p></w:body></w:document>"
        )
        result = self.extractor.extract(build_docx(tmp_path / "l.docx", body=body), LIMITS)
        assert len(result.text) < 100
        assert "&lol9;" in result.text

    def test_a_decompression_bomb_costs_only_what_was_asked_for(self, tmp_path: Path) -> None:
        """The declared size is attacker-written; the bounded read is the defence."""
        path = tmp_path / "bomba.docx"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", "<w:t>" + "a" * 50_000_000 + "</w:t>")
        assert path.stat().st_size < 100_000

        limits = ExtractLimits(max_member_bytes=64 * 1024)
        result = self.extractor.extract(path, limits)
        assert len(result.text) <= 64 * 1024

    def test_a_flood_of_parts_is_refused_before_any_is_read(self, tmp_path: Path) -> None:
        path = tmp_path / "muitas.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", DOCX_BODY)
            for index in range(300):
                archive.writestr(f"media/{index}.bin", "x")
        limits = ExtractLimits(max_archive_entries=200)
        with pytest.raises(ExtractionError, match="more than the 200 allowed"):
            self.extractor.extract(path, limits)

    def test_a_body_cut_mid_tag_is_harmless(self, tmp_path: Path) -> None:
        """Truncation cannot desynchronize something that never parsed."""
        body = "<w:document><w:body><w:p><w:t>texto real</w:t></w:p><w:p><w:t>corta"
        result = self.extractor.extract(build_docx(tmp_path / "c.docx", body=body), LIMITS)
        assert "texto real" in result.text
        assert "corta" in result.text


class TestBrokenDocuments:
    extractor = OfficeExtractor()

    def test_a_file_that_is_not_a_zip(self, tmp_path: Path) -> None:
        path = tmp_path / "falso.docx"
        path.write_bytes(b"PK\x03\x04 nao e um zip de verdade")
        with pytest.raises(ExtractionError, match="not a readable zip container"):
            self.extractor.extract(path, LIMITS)

    def test_a_zip_without_a_document_body(self, tmp_path: Path) -> None:
        path = tmp_path / "vazio.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("outra/coisa.xml", "<a/>")
        with pytest.raises(ExtractionError, match="neither a Word nor an OpenDocument"):
            self.extractor.extract(path, LIMITS)

    def test_a_document_with_no_words(self, tmp_path: Path) -> None:
        body = "<w:document><w:body></w:body></w:document>"
        with pytest.raises(ExtractionError, match="no text"):
            self.extractor.extract(build_docx(tmp_path / "c.docx", body=body), LIMITS)
