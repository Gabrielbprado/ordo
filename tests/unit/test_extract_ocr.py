"""How the OCR extractor spends its time, without the tools it needs."""

from __future__ import annotations

from pathlib import Path

import pytest

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins import ocr
from ordo.extract.builtins.ocr import OcrExtractor

SCAN = Path("digitalizado.pdf")


class _Pages:
    """A scan whose pages take as long, and hold as much, as a test says."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *pages: str | Exception) -> None:
        self.now = 100.0
        self.seconds = 0.0
        self.read: list[int] = []
        self.deadlines: list[float] = []
        self._pages = pages
        monkeypatch.setattr(ocr, "tool_available", lambda tool: f"/usr/bin/{tool}")
        monkeypatch.setattr(ocr, "_read_page", self._read)
        monkeypatch.setattr("ordo.extract.builtins.ocr.time.monotonic", lambda: self.now)

    def _read(
        self, path: Path, number: int, limits: ExtractLimits, *, deadline: float
    ) -> str | None:
        ocr._budget(deadline)
        self.read.append(number)
        self.deadlines.append(deadline)
        self.now += self.seconds
        if number > len(self._pages):
            return None
        page = self._pages[number - 1]
        if isinstance(page, Exception):
            raise page
        return page


def test_the_time_around_the_reading_is_left_over(monkeypatch: pytest.MonkeyPatch) -> None:
    """The limit is on the file: starting ordo and writing the result down count too."""
    pages = _Pages(monkeypatch, "Contrato de locação")

    OcrExtractor().extract(SCAN, ExtractLimits(timeout_seconds=10.0))

    assert pages.deadlines[0] == pytest.approx(108.5)


def test_somebody_who_allows_little_time_still_gets_half(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = _Pages(monkeypatch, "Contrato de locação")

    OcrExtractor().extract(SCAN, ExtractLimits(timeout_seconds=2.0))

    assert pages.deadlines[0] == pytest.approx(101.0)


def test_a_page_is_not_started_without_the_time_for_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """It used to get one second more, however late it was."""
    pages = _Pages(monkeypatch, *["Contrato de locação"] * 5)
    pages.seconds = 4.1

    result = OcrExtractor().extract(SCAN, ExtractLimits(timeout_seconds=10.0, pdf_max_pages=5))

    assert pages.read == [1, 2]
    assert dict(result.metadata)["pages_read"] == "2"
    assert result.truncated


def test_what_was_read_survives_a_page_that_ran_out_of_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Pages(monkeypatch, "Contrato de locação", ExtractionError("tesseract did not finish"))

    result = OcrExtractor().extract(SCAN, ExtractLimits())

    assert result.text == "Contrato de locação"
    assert result.truncated


def test_the_reason_is_kept_when_no_page_was_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _Pages(monkeypatch, ExtractionError("tesseract did not finish"))

    with pytest.raises(ExtractionError, match="did not finish"):
        OcrExtractor().extract(SCAN, ExtractLimits())


def test_no_page_is_read_for_text_that_would_be_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = _Pages(monkeypatch, *["palavra " * 100] * 5)

    result = OcrExtractor().extract(SCAN, ExtractLimits(max_chars=1000, pdf_max_pages=5))

    assert pages.read == [1, 2]
    assert result.truncated


def test_a_scan_read_to_its_end_is_not_called_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    _Pages(monkeypatch, "Contrato de locação")

    assert not OcrExtractor().extract(SCAN, ExtractLimits(pdf_max_pages=5)).truncated
