"""`ordo scan` over a file that may not be finished yet (#44).

Nothing here waits.  A test can choose the mtime of a file, but the ctime is
always the moment of the last change, so the clock `ordo scan` reads is set to
some seconds after that instead.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.config.models import WatchFolder
from ordo.pipeline import router
from ordo.pipeline.router import may_still_change

SECOND = 10**9
SALT = "Xk3_9a-z"

Later = Callable[..., None]


@pytest.fixture
def later(monkeypatch: pytest.MonkeyPatch) -> Later:
    """Set the clock to so many seconds after a date of a file."""

    def set_clock(path: Path, seconds: float, date: str = "st_ctime_ns") -> None:
        now = getattr(path.stat(), date) + int(seconds * SECOND)
        monkeypatch.setattr(router, "time_ns", lambda: now)

    return set_clock


def set_mtime(path: Path, seconds: float) -> None:
    """Date the content so many seconds after the file was created."""
    date = path.stat().st_ctime_ns + int(seconds * SECOND)
    os.utime(path, ns=(date, date))


# -- the check ---------------------------------------------------------------


class TestAge:
    @pytest.fixture
    def path(self, tmp_path: Path) -> Path:
        path = tmp_path / "relatorio.pdf"
        path.write_text("x", encoding="utf-8")
        return path

    @pytest.mark.parametrize(("seconds", "expected"), [(0, True), (4.9, True), (5, False)])
    def test_the_default_is_five_seconds(
        self, path: Path, later: Later, seconds: float, expected: bool
    ) -> None:
        set_mtime(path, -3600)  # an old date, as `scp -p` leaves it
        later(path, seconds)

        assert may_still_change(path, WatchFolder(path=path.parent)) is expected

    @pytest.mark.parametrize(("seconds", "expected"), [(4.9, True), (5, False)])
    def test_the_newest_of_the_two_dates_counts(
        self, path: Path, later: Later, seconds: float, expected: bool
    ) -> None:
        set_mtime(path, 100)
        later(path, seconds, "st_mtime_ns")

        assert may_still_change(path, WatchFolder(path=path.parent)) is expected

    def test_a_date_in_the_future_does_not_hold_it_back(self, path: Path, later: Later) -> None:
        set_mtime(path, 86400)
        later(path, 5)
        assert not may_still_change(path, WatchFolder(path=path.parent))

        # The clock was put back after the file was written, so both are ahead.
        later(path, -3600)
        assert not may_still_change(path, WatchFolder(path=path.parent))

    def test_a_date_in_the_future_does_not_hide_a_recent_change(
        self, path: Path, later: Later
    ) -> None:
        set_mtime(path, 86400)
        later(path, 1)

        assert may_still_change(path, WatchFolder(path=path.parent))

    def test_zero_turns_it_off(self, path: Path, later: Later) -> None:
        later(path, 0)

        assert not may_still_change(path, WatchFolder(path=path.parent, stable_seconds=0))

    def test_a_file_that_is_gone_is_for_the_next_step_to_report(self, tmp_path: Path) -> None:
        assert not may_still_change(tmp_path / "gone.pdf", WatchFolder(path=tmp_path))


class TestPlaceholder:
    """The clock is an hour ahead here, like in every other test."""

    @pytest.mark.parametrize(
        ("name", "part"),
        [
            ("report.pdf", "report.pdf.part"),
            ("report.pdf", f"report.{SALT}.pdf.part"),
            ("backup.tar.gz", f"backup.{SALT}.tar.gz.part"),
            ("README", f"README.{SALT}.part"),
        ],
    )
    @pytest.mark.parametrize("stable_seconds", [0, 5])
    def test_an_empty_file_waits_for_its_download(
        self, tmp_path: Path, name: str, part: str, stable_seconds: float
    ) -> None:
        folder = WatchFolder(path=tmp_path, stable_seconds=stable_seconds)
        reserved = tmp_path / name
        reserved.touch()
        assert not may_still_change(reserved, folder)

        (tmp_path / part).write_text("x", encoding="utf-8")
        assert may_still_change(reserved, folder)

        reserved.write_text("x", encoding="utf-8")
        assert not may_still_change(reserved, folder)

    @pytest.mark.parametrize(
        "other", ["other.pdf.part", f"report.{SALT}.doc.part", "report.final.pdf.part"]
    )
    def test_the_download_of_another_file_does_not_hold_it(
        self, tmp_path: Path, other: str
    ) -> None:
        (tmp_path / "report.pdf").touch()
        (tmp_path / other).write_text("x", encoding="utf-8")

        assert not may_still_change(tmp_path / "report.pdf", WatchFolder(path=tmp_path))


# -- the command -------------------------------------------------------------


def ordo(*args: str) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


@pytest.fixture
def downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """An empty folder, with ordo set up to move what is in it."""
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    for name, value in {
        "HOME": home,
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_DATA_HOME": home / "share",
        "ORDO_STATE_DIR": home / "share" / "ordo",
        "COLUMNS": 1000,
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    ordo("init", "--yes")
    edit(home, 'mode = "shadow"', 'mode = "auto"')
    yield home / "Downloads"


def edit(home: Path, old: str, new: str) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    assert old in text
    config.write_text(text.replace(old, new), encoding="utf-8")


def write(folder: Path, *names: str) -> Path:
    for name in names:
        (folder / name).write_text(name, encoding="utf-8")
    return folder / names[-1]


APPLY = pytest.mark.parametrize("apply", [(), ("--apply",)], ids=["preview", "apply"])


@APPLY
def test_scan_leaves_them_names_five_and_says_to_run_it_again(
    downloads: Path, later: Later, apply: tuple[str, ...]
) -> None:
    names = ["[bold]a.png", "b.png", "c.png", "d.png", "e.png", "f.png", "g.png"]
    later(write(downloads, *names), 1)

    output = ordo("scan", str(downloads), *apply)

    assert (
        "warning: 7 file(s) may still be changing and were left where they are: "
        "[bold]a.png, b.png, c.png, d.png, e.png and 2 more. Run this command again later"
    ) in output
    assert output.count("may still be changing") == 1
    assert "no eligible files" not in output
    assert sorted(path.name for path in downloads.iterdir()) == names

    later(downloads / "g.png", 6)
    output = ordo("scan", str(downloads), "--apply")

    assert "7 moved" in output
    assert "may still be changing" not in output
    assert list(downloads.iterdir()) == []


@APPLY
def test_scan_carries_on_with_the_others(downloads: Path, apply: tuple[str, ...]) -> None:
    write(downloads, "done.png", "foto.png.part")
    (downloads / "foto.png").touch()

    output = ordo("scan", str(downloads), *apply)

    assert "1 file(s) may still be changing and were left where they are: foto.png." in output
    assert "Downloads — 1 file(s)" in output
    assert (downloads / "foto.png").exists()
    assert (downloads / "done.png").exists() is not bool(apply)


def test_zero_in_the_configuration_is_accepted(downloads: Path, later: Later) -> None:
    edit(downloads.parent, "stable_seconds = 5", "stable_seconds = 0")
    later(write(downloads, "foto.png"), 0)

    assert "1 moved" in ordo("scan", str(downloads), "--apply")


def test_run_moves_a_file_somebody_named(downloads: Path, later: Later) -> None:
    path = write(downloads, "foto.png")
    later(path, 0)

    assert "moved" in ordo("run", str(path))
    assert not path.exists()
