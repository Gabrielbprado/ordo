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
from ordo.extract.builtins.office import _MAX_CONTAINER_PARTS, OfficeExtractor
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
        """The ceiling is on being a document at all, not on being tidy.

        Three hundred parts is an ordinary deck with pictures in it; what this
        rejects is a container nothing would produce.
        """
        path = tmp_path / "muitas.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", DOCX_BODY)
            for index in range(_MAX_CONTAINER_PARTS + 10):
                archive.writestr(f"media/{index}.bin", "x")

        with pytest.raises(ExtractionError, match="a document container should have"):
            self.extractor.extract(path, LIMITS)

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
        with pytest.raises(ExtractionError, match="holds no Office or OpenDocument body"):
            self.extractor.extract(path, LIMITS)

    def test_a_document_with_no_words(self, tmp_path: Path) -> None:
        body = "<w:document><w:body></w:body></w:document>"
        with pytest.raises(ExtractionError, match="no text"):
            self.extractor.extract(build_docx(tmp_path / "c.docx", body=body), LIMITS)


SHARED_STRINGS = (
    '<?xml version="1.0"?><sst xmlns="x" count="3">'
    "<si><t>ESCALA DE SERVIÇO</t></si>"
    "<si><t>Atirador</t></si>"
    "<si><t>Pelotão</t></si>"
    "</sst>"
)

#: A worksheet as Google Sheets writes one: strings inline, no shared table,
#: and a formula in every cell.
INLINE_SHEET = (
    '<?xml version="1.0"?><worksheet xmlns="x"><sheetData>'
    '<row r="1"><c r="A1" t="inlineStr"><is><t>Nome</t></is></c>'
    '<c r="B1" t="inlineStr"><is><t>Situação</t></is></c></row>'
    '<row r="2"><c r="A2"><f>IF(D2="sv",1,D2+1)</f><v>1</v></c></row>'
    "</sheetData></worksheet>"
)


def build_xlsx(path: Path, *, shared: str | None = SHARED_STRINGS, sheets: int = 1) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", "<workbook/>")
        if shared is not None:
            archive.writestr("xl/sharedStrings.xml", shared)
        for index in range(1, sheets + 1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", INLINE_SHEET)
    return path


def build_pptx(path: Path, slides: int = 2) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ppt/presentation.xml", "<presentation/>")
        for index in range(1, slides + 1):
            archive.writestr(
                f"ppt/slides/slide{index}.xml",
                '<?xml version="1.0"?><p:sld xmlns:p="x" xmlns:a="y"><p:cSld><p:spTree>'
                f"<a:p><a:t>Slide {index} título</a:t></a:p>"
                f"<a:p><a:t>corpo do slide {index}</a:t></a:p>"
                "</p:spTree></p:cSld></p:sld>",
            )
    return path


class TestSpreadsheets:
    extractor = OfficeExtractor()

    def test_reads_the_shared_string_table(self, tmp_path: Path) -> None:
        """A workbook's text lives there, referenced by cell rather than inline."""
        result = self.extractor.extract(build_xlsx(tmp_path / "escala.xlsx"), LIMITS)

        assert "ESCALA DE SERVIÇO" in result.text
        assert "Atirador" in result.text
        assert result.media_type.endswith("spreadsheetml.sheet")

    def test_adjacent_strings_do_not_run_together(self, tmp_path: Path) -> None:
        """Without a break per entry, two cells become one word nobody wrote."""
        result = self.extractor.extract(build_xlsx(tmp_path / "escala.xlsx"), LIMITS)

        assert "SERVIÇOAtirador" not in result.text

    def test_falls_back_to_the_sheets_when_there_is_no_shared_table(self, tmp_path: Path) -> None:
        """Google Sheets writes strings inline and no shared table at all."""
        result = self.extractor.extract(build_xlsx(tmp_path / "g.xlsx", shared=None), LIMITS)

        assert "Nome" in result.text
        assert "Situação" in result.text

    def test_formulas_are_dropped_rather_than_read_as_prose(self, tmp_path: Path) -> None:
        """A rota sheet carries one per cell; they would fill the whole excerpt."""
        result = self.extractor.extract(build_xlsx(tmp_path / "g.xlsx", shared=None), LIMITS)

        assert "IF(" not in result.text
        assert "sv" not in result.text


class TestContainerLimits:
    extractor = OfficeExtractor()

    def test_a_deck_with_more_parts_than_the_archive_limit_still_reads(
        self, tmp_path: Path
    ) -> None:
        """`max_archive_entries` is tuned for listing an archive, not for this.

        A forty-slide deck with eight images a slide is three hundred parts and
        entirely ordinary; ordo reads a handful of them regardless.
        """
        path = build_pptx(tmp_path / "grande.pptx", slides=3)
        with zipfile.ZipFile(path, "a") as archive:
            for index in range(400):
                archive.writestr(f"ppt/media/image{index}.png", b"\x89PNG")

        result = self.extractor.extract(path, LIMITS)

        assert "Slide 1 título" in result.text

    def test_the_number_of_parts_actually_read_is_still_bounded(self, tmp_path: Path) -> None:
        path = build_pptx(tmp_path / "muitos.pptx", slides=LIMITS.max_archive_entries + 5)

        result = self.extractor.extract(path, LIMITS)

        assert f"Slide {LIMITS.max_archive_entries + 5} título" not in result.text


class TestPresentations:
    extractor = OfficeExtractor()

    def test_reads_every_slide(self, tmp_path: Path) -> None:
        """Unlike every other format here, the body is not one member."""
        result = self.extractor.extract(build_pptx(tmp_path / "a.pptx", slides=3), LIMITS)

        for index in (1, 2, 3):
            assert f"Slide {index} título" in result.text

    def test_slides_are_read_in_order_not_alphabetically(self, tmp_path: Path) -> None:
        """`slide10` follows `slide9`, which a plain string sort gets wrong."""
        result = self.extractor.extract(build_pptx(tmp_path / "a.pptx", slides=11), LIMITS)

        positions = [result.text.index(f"Slide {index} título") for index in range(1, 12)]
        assert positions == sorted(positions)

    def test_slide_paragraphs_do_not_run_together(self, tmp_path: Path) -> None:
        result = self.extractor.extract(build_pptx(tmp_path / "a.pptx", slides=1), LIMITS)

        assert "títulocorpo" not in result.text


class TestOpenDocumentVariants:
    extractor = OfficeExtractor()

    def test_a_spreadsheet_is_told_apart_from_a_text_document(self, tmp_path: Path) -> None:
        """All three ODF formats keep their prose in `content.xml`.

        Only the `mimetype` member says which one this is, so identifying by
        member list alone would call every one of them a text document.
        """
        path = tmp_path / "planilha.ods"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(
                zipfile.ZipInfo("mimetype"),
                "application/vnd.oasis.opendocument.spreadsheet",
                compress_type=zipfile.ZIP_STORED,
            )
            archive.writestr("content.xml", ODT_BODY)

        result = self.extractor.extract(path, LIMITS)

        assert result.media_type == "application/vnd.oasis.opendocument.spreadsheet"
        assert "Recibo" in result.text
