"""What `ordo scan` and `ordo run` show while they read, and to whom."""

from __future__ import annotations

import io
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.cli.commands import organize
from ordo.cli.main import app
from ordo.cli.render import _Screen
from ordo.errors import FileSystemError
from ordo.extract.probe import probe_file
from ordo.extract.runner import ExtractionOutcome, extract_text
from tests.integration.test_extract_real_files import build_pdf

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


LINE = "Reading scanned document b-scan.txt (up to 10 seconds)"


@pytest.fixture
def screen(downloads: Path, monkeypatch: pytest.MonkeyPatch) -> io.StringIO:
    """What somebody at a terminal gets, escape codes and all."""
    monkeypatch.setenv("TERM", "xterm")
    written = io.StringIO()
    console = _Screen(file=written, force_terminal=True, width=200, color_system=None)
    monkeypatch.setattr(organize, "console", console)
    return written


def _is_gone(shown: str) -> bool:
    """Whether the line was erased and the cursor given back after its last drawing."""
    after = shown[shown.rindex(LINE) :]
    return "\x1b[2K" in after and "\x1b[?25h" in after


@pytest.mark.parametrize("options", [[], ["--dry-run"]])
def test_run_says_at_a_terminal_that_a_scan_takes_long(
    downloads: Path, screen: io.StringIO, options: list[str]
) -> None:
    assert runner.invoke(app, ["run", *options, str(downloads / "b-scan.txt")]).exit_code == 0

    shown = screen.getvalue()
    result = shown.rindex(LINE) + len(LINE)
    assert "b-scan.txt" in shown[result:]
    assert _is_gone(shown[: shown.index("b-scan.txt", result)])


def test_run_says_it_before_the_wait(
    downloads: Path, screen: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    during: list[str] = []

    def read(path: Path, *, on_try: Callable[[str], None], **_: Any) -> ExtractionOutcome:
        on_try("ocr")
        during.append(screen.getvalue())
        return ExtractionOutcome(probe_file(path), None, "nothing to read", (), None, 0)

    monkeypatch.setattr("ordo.classify.layer.extract_text", read)

    assert runner.invoke(app, ["run", str(downloads / "b-scan.txt")]).exit_code == 0
    assert len(during) == 1
    assert LINE in during[0]


def test_run_spells_out_what_a_name_would_do_to_the_screen(
    downloads: Path, screen: io.StringIO
) -> None:
    name = "[red]scan\n\x1b[31m\u202e.txt"
    (downloads / name).write_text("some words", encoding="utf-8")

    assert runner.invoke(app, ["run", str(downloads / name)]).exit_code == 0

    shown = screen.getvalue()
    assert "Reading scanned document [red]scan\\n\\x1b[31m\\u202e.txt (up to" in shown
    assert "\x1b[31m" not in shown
    assert "\u202e" not in shown


@pytest.mark.parametrize(
    ("setting", "said"),
    [
        ("enabled = true", True),
        ("enabled = false", False),
        ('disabled_extractors = ["ocr"]', False),
    ],
)
def test_run_says_nothing_of_a_scan_it_was_told_not_to_read(
    downloads: Path,
    screen: io.StringIO,
    monkeypatch: pytest.MonkeyPatch,
    setting: str,
    said: bool,
) -> None:
    """With the real reading, of a page without text, which gets as far as `ocr`."""
    monkeypatch.setattr("ordo.classify.layer.extract_text", extract_text)
    (downloads / "blank.pdf").write_bytes(build_pdf([]))
    config = downloads.parent / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("[extract]\n", f"[extract]\n{setting}\n"), encoding="utf-8")

    assert runner.invoke(app, ["run", str(downloads / "blank.pdf")]).exit_code == 0
    assert "blank.pdf" in screen.getvalue()
    assert ("Reading scanned document blank.pdf" in screen.getvalue()) is said


def test_run_shows_nothing_more_for_an_ordinary_file(downloads: Path, screen: io.StringIO) -> None:
    assert runner.invoke(app, ["run", str(downloads / "a.txt")]).exit_code == 0

    shown = screen.getvalue()
    assert "a.txt" in shown
    assert "Reading" not in shown
    assert "\x1b" not in shown


@pytest.mark.parametrize("options", [[], ["--dry-run"]])
def test_run_output_that_goes_elsewhere_never_has_it(downloads: Path, options: list[str]) -> None:
    result = runner.invoke(app, ["run", *options, str(downloads / "b-scan.txt")])

    assert result.exit_code == 0
    assert "b-scan.txt" in result.output
    assert "Reading" not in result.output
    assert "\x1b" not in result.output


@pytest.mark.parametrize("problem", [FileSystemError("it cannot be read"), KeyboardInterrupt()])
def test_the_line_of_run_is_gone_when_reading_stops_halfway(
    downloads: Path,
    screen: io.StringIO,
    monkeypatch: pytest.MonkeyPatch,
    problem: BaseException,
) -> None:
    def stop(path: Path, *, on_try: Callable[[str], None], **_: Any) -> ExtractionOutcome:
        on_try("ocr")
        raise problem

    monkeypatch.setattr("ordo.classify.layer.extract_text", stop)

    assert runner.invoke(app, ["run", str(downloads / "b-scan.txt")]).exit_code != 0
    assert _is_gone(screen.getvalue())


def test_the_line_of_run_takes_no_thread(
    downloads: Path, screen: io.StringIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tools that read a file are started with a fork."""
    before = threading.active_count()
    during: list[int] = []

    def read(path: Path, *, on_try: Callable[[str], None], **_: Any) -> ExtractionOutcome:
        on_try("ocr")
        during.append(threading.active_count())
        return ExtractionOutcome(probe_file(path), None, "nothing to read", (), None, 0)

    monkeypatch.setattr("ordo.classify.layer.extract_text", read)

    assert runner.invoke(app, ["run", str(downloads / "b-scan.txt")]).exit_code == 0
    assert LINE in screen.getvalue()
    assert during == [before]
