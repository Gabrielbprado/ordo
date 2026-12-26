"""What `ordo scan` shows while it reads, and to whom."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.cli.commands import organize
from ordo.cli.main import app
from ordo.cli.render import _Screen
from ordo.extract.probe import probe_file
from ordo.extract.runner import ExtractionOutcome

runner = CliRunner()


@pytest.fixture
def downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Three files, the second of them a scan."""
    root = tmp_path / "home"
    folder = root / "Downloads"
    folder.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    for name in ("a.txt", "b-scan.txt", "c.txt"):
        (folder / name).write_text("some words", encoding="utf-8")

    def read(path: Path, *, on_try: Callable[[str], None], **_: Any) -> ExtractionOutcome:
        on_try("ocr" if "scan" in path.name else "plain")
        return ExtractionOutcome(probe_file(path), None, "nothing to read", (), None, 0)

    monkeypatch.setattr("ordo.classify.layer.extract_text", read)
    assert runner.invoke(app, ["init", "--yes"]).exit_code == 0
    yield folder


def test_a_terminal_is_told_which_file_and_that_a_scan_takes_long(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TERM", "xterm")
    screen = io.StringIO()
    monkeypatch.setattr(
        organize, "console", _Screen(file=screen, force_terminal=True, width=200, color_system=None)
    )

    assert runner.invoke(app, ["scan", str(downloads)]).exit_code == 0

    shown = screen.getvalue()
    assert "Reading file 1 of 3" in shown
    assert "Reading scanned document, file 2 of 3 (up to 10 seconds)" in shown
    assert shown.count("scanned document") == 1
    assert "Reading file 3 of 3" in shown
    assert shown.index("Reading file 3 of 3") < shown.index("a.txt")


def test_output_that_goes_elsewhere_never_has_it(downloads: Path) -> None:
    result = runner.invoke(app, ["scan", str(downloads)])

    assert result.exit_code == 0
    assert "a.txt" in result.output
    assert "Reading" not in result.output
    assert "\x1b" not in result.output
