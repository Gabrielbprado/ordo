"""End-to-end tests for reading a PDF that has no text layer.

These need poppler and tesseract, which are system packages rather than Python
dependencies, so they skip rather than fail where those are absent — the same
stance `pdftotext` gets everywhere else in this suite.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ordo.extract.base import ExtractLimits
from ordo.extract.builtins.ocr import OCR_TOOL, RASTER_TOOL, OcrExtractor
from ordo.extract.builtins.pdf import PdfExtractor
from ordo.extract.probe import probe_file
from ordo.extract.registry import builtin_extractors
from ordo.extract.sandbox import tool_available
from tests.integration.test_extract_real_files import build_pdf

pytestmark = pytest.mark.skipif(
    tool_available(RASTER_TOOL) is None or tool_available(OCR_TOOL) is None,
    reason=f"{RASTER_TOOL} and {OCR_TOOL} are required",
)

LIMITS = ExtractLimits(timeout_seconds=60.0, pdf_max_pages=2)


@pytest.fixture
def scanned(tmp_path: Path) -> Path:
    """A PDF whose rendered page carries the words, whatever its text layer.

    An ordinary text PDF is used rather than a real scan because OCR does not
    care: it rasterizes the page and recognises what it sees, which is exactly
    the path a scan takes.  Building a true image-only PDF would need an extra
    tool to prove a property this already proves.
    """
    path = tmp_path / "digitalizado.pdf"
    path.write_bytes(
        build_pdf(
            [
                "CERTIFICADO DE CONCLUSAO",
                "CURSO DE FORMACAO DE CABOS",
                "Tiro de Guerra 02-041",
            ]
        )
    )
    return path


class TestReadingAScan:
    extractor = OcrExtractor()

    @pytest.mark.slow
    def test_recognises_the_words_on_the_page(self, scanned: Path) -> None:
        result = self.extractor.extract(scanned, LIMITS)

        assert "CERTIFICADO" in result.text.upper()
        assert result.extractor == "ocr"

    @pytest.mark.slow
    def test_says_the_text_is_recognised_rather_than_authoritative(self, scanned: Path) -> None:
        """Everything downstream is reasoning about a guess, and should know."""
        result = self.extractor.extract(scanned, LIMITS)
        metadata = dict(result.metadata)

        assert metadata["recognised_by"].startswith(OCR_TOOL)
        assert "not authoritative" in metadata["note"]

    def test_no_stray_file_is_left_where_the_process_was_standing(
        self, scanned: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`pdftoppm` writes to a prefix, and `-` would mean a file called `-.png`.

        Handing it `-` the way `pdftotext` accepts it succeeds, writes into the
        current directory, and returns nothing on standard output — a silent
        failure that also litters wherever ordo happened to be running.
        """
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        monkeypatch.chdir(cwd)

        self.extractor.extract(scanned, LIMITS)

        assert list(cwd.iterdir()) == []


class TestOrdering:
    def test_ocr_is_tried_after_the_text_layer_never_before(self) -> None:
        """A real text layer is exact and costs milliseconds; OCR is a guess."""
        names = [extractor.name for extractor in builtin_extractors()]

        assert names.index("pdf") < names.index("ocr")

    def test_a_pdf_with_a_text_layer_never_reaches_ocr(self, tmp_path: Path) -> None:
        path = tmp_path / "texto.pdf"
        path.write_bytes(build_pdf(["NOTA FISCAL DE SERVICO"]))

        produced = PdfExtractor().extract(path, LIMITS)

        assert produced.extractor == "pdf"
        assert probe_file(path).media_type == "application/pdf"
