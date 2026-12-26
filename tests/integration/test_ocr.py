"""End-to-end tests for reading a PDF that has no text layer.

These need poppler and tesseract, which are system packages rather than Python
dependencies, so they skip rather than fail where those are absent — the same
stance `pdftotext` gets everywhere else in this suite.
"""

from __future__ import annotations

import errno
import os
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins import ocr
from ordo.extract.builtins.ocr import OCR_TOOL, RASTER_TOOL, OcrExtractor
from ordo.extract.builtins.pdf import PdfExtractor
from ordo.extract.probe import probe_file
from ordo.extract.registry import builtin_extractors
from ordo.extract.sandbox import ToolResult, run_tool, tool_available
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

    def test_the_page_image_has_no_name(
        self, scanned: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        temporary = tmp_path / "temporarios"
        temporary.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temporary))
        seen: dict[str, list[Path]] = {}

        def run(tool: str, arguments: Sequence[str], **options: Any) -> ToolResult:
            result = run_tool(tool, arguments, **options)
            seen[tool] = list(temporary.iterdir())
            return result

        monkeypatch.setattr(ocr, "run_tool", run)
        result = self.extractor.extract(scanned, replace(LIMITS, pdf_max_pages=1))

        assert "CERTIFICADO" in result.text.upper()
        assert seen == {RASTER_TOOL: [], OCR_TOOL: []}

    def test_half_an_image_is_not_recognised(
        self, scanned: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The output ceiling cuts the picture; what is left is not the page.

        The exit code is no help: a tool that had written everything by then
        may have ended well before it could be stopped.
        """
        ran: list[str] = []

        def run(tool: str, arguments: Sequence[str], **options: Any) -> ToolResult:
            ran.append(tool)
            return replace(run_tool(tool, arguments, **options), exit_code=0)

        monkeypatch.setattr(ocr, "run_tool", run)
        with pytest.raises(ExtractionError, match="nothing could be recognised"):
            self.extractor.extract(scanned, replace(LIMITS, max_output_bytes=4096))
        assert ran == [RASTER_TOOL]

    def test_no_room_for_the_image_is_said_and_not_a_crash(
        self, scanned: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def full() -> None:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        monkeypatch.setattr(tempfile, "TemporaryFile", full)
        with pytest.raises(ExtractionError, match="No space left"):
            self.extractor.extract(scanned, LIMITS)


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
