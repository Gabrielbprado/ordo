"""Tests for the warning about program names that look like documents."""

from __future__ import annotations

import pytest

from ordo.pipeline.disguise import disguise_warning


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("nota.pdf.exe", "a PDF"),
        ("foto.jpg.sh", "an image"),
        ("boleto.pdf.desktop", "a PDF"),
        ("song.mp3.scr", "an audio file"),
        ("clip.mp4.jar", "a video"),
        ("backup.zip.ps1", "an archive"),
        ("contract.docx.EXE", "a document"),
        ("planilha.xlsx.cmd", "a spreadsheet"),
        ("slides.pptx.bat", "a presentation"),
        ("nota.pdf      .exe", "a PDF"),
        ("nota.pdf .exe", "a PDF"),
        ("nota.pdf\u00a0.exe", "a PDF"),
        ("nota.pdf.exe   ", "a PDF"),
    ],
)
def test_a_program_named_like_a_document_is_flagged(name: str, kind: str) -> None:
    expected = f"{name.rstrip()} is a program, although its name looks like {kind}."
    assert disguise_warning(name) == expected


@pytest.mark.parametrize(
    "name",
    [
        "setup-1.2.exe",
        "app.v2.AppImage",
        "backup.tar.gz",
        "install.sh",
        "foto.png",
        "nota.pdf",
        "archive.exe",
        ".pdf.exe",
        "notes.pdf.exe.txt",
        "README.md",
        "exe",
        "nota.pdf.exe.",
        "",
        ".",
    ],
)
def test_ordinary_names_do_not_warn(name: str) -> None:
    assert disguise_warning(name) is None
