"""End-to-end tests for the PDF path, against the real poppler.

A mocked `pdftotext` proves that the mock was called.  It cannot show that the
argument list is one poppler accepts, that a descriptor handle survives being
passed to another process, or that the output comes back decodable — which is
the entire content of this extractor.  So these tests run the real tool, and
skip rather than pretend when it is not installed.

The PDF is assembled here rather than committed as a fixture, so that what
makes it a valid PDF is readable, and so that a hostile variant can be built by
changing one line.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from ordo.errors import ExtractionError
from ordo.extract.base import ExtractLimits
from ordo.extract.builtins.pdf import PDF_TOOL, PdfExtractor
from ordo.extract.probe import probe_file
from ordo.extract.sandbox import tool_available

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(tool_available(PDF_TOOL) is None, reason="poppler is not installed"),
]

LIMITS = ExtractLimits(timeout_seconds=15.0)


def build_pdf(lines: list[str], *, pages: int = 1) -> bytes:
    """Assemble the smallest PDF that renders `lines` on each of `pages`."""
    contents: list[bytes] = []
    for page in range(pages):
        parts = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
        for line in lines:
            text = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
            parts.append(f"(pagina {page + 1}: {text}) Tj")
            parts.append("T*")
        parts.append("ET")
        contents.append("\n".join(parts).encode("latin-1"))

    page_ids = [3 + index * 2 for index in range(pages)]
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids ["
        + b" ".join(f"{pid} 0 R".encode() for pid in page_ids)
        + f"] /Count {pages} >>".encode(),
    ]
    for index, stream in enumerate(contents):
        font_id = 3 + pages * 2
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            + f"/Resources << /Font << /F1 {font_id} 0 R >> >> ".encode()
            + f"/Contents {page_ids[index] + 1} 0 R >>".encode()
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n"
    ).encode()
    return bytes(out)


@pytest.fixture
def invoice(tmp_path: Path) -> Path:
    path = tmp_path / "nota.pdf"
    path.write_bytes(
        build_pdf(["NOTA FISCAL ELETRONICA", "Emitente: Padaria Central", "Total: R$ 42,50"])
    )
    return path


class TestRealPdf:
    extractor = PdfExtractor()

    def test_the_whole_path_works_against_the_real_tool(self, invoice: Path) -> None:
        result = self.extractor.extract(invoice, LIMITS)
        assert "NOTA FISCAL ELETRONICA" in result.text
        assert "Padaria Central" in result.text
        assert result.extractor == "pdf"
        assert result.media_type == "application/pdf"

    def test_the_probe_and_the_extractor_agree(self, invoice: Path) -> None:
        assert self.extractor.can_handle(probe_file(invoice))

    def test_the_page_limit_is_honoured(self, tmp_path: Path) -> None:
        path = tmp_path / "longo.pdf"
        path.write_bytes(build_pdf(["conteudo"], pages=5))
        result = self.extractor.extract(path, replace(LIMITS, pdf_max_pages=2))
        assert "pagina 1" in result.text
        assert "pagina 2" in result.text
        assert "pagina 4" not in result.text

    def test_a_damaged_pdf_says_so(self, tmp_path: Path) -> None:
        path = tmp_path / "quebrado.pdf"
        path.write_bytes(b"%PDF-1.4\nnada disso e um pdf de verdade\n%%EOF\n")
        with pytest.raises(ExtractionError, match=r"damaged|no extractable text"):
            self.extractor.extract(path, LIMITS)

    def test_a_pdf_with_no_text_is_reported_as_probably_a_scan(self, tmp_path: Path) -> None:
        """The honest answer, and the hook a future OCR extractor plugs into."""
        path = tmp_path / "escaneado.pdf"
        path.write_bytes(build_pdf([]))
        with pytest.raises(ExtractionError, match="probably a scan"):
            self.extractor.extract(path, LIMITS)

    def test_accented_text_survives_the_round_trip(self, tmp_path: Path) -> None:
        """`-enc UTF-8` on the way out, the decode ladder on the way back."""
        path = tmp_path / "acentos.pdf"
        path.write_bytes(build_pdf(["Cl\\341usula de rescis\\343o"]))
        result = self.extractor.extract(path, LIMITS)
        assert "usula" in result.text

    def test_a_tiny_time_budget_is_refused_rather_than_ignored(self, invoice: Path) -> None:
        with pytest.raises(ExtractionError, match="no time left"):
            self.extractor.extract(invoice, replace(LIMITS, timeout_seconds=0))


def test_a_missing_tool_would_name_the_package(monkeypatch: pytest.MonkeyPatch) -> None:
    """Absence has to produce a sentence the user can act on."""
    monkeypatch.setattr("ordo.extract.builtins.pdf.tool_available", lambda _: None)
    with pytest.raises(ExtractionError, match="poppler-utils"):
        PdfExtractor().extract(Path("/dev/null"), LIMITS)
