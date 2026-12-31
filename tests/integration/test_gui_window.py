"""The window of `ordo gui`, with a real Qt and no screen.

Skipped without the `gui` extra.  A Qt that is installed and does not load fails
instead, so that the job of CI that has it cannot skip these by accident.
"""

from __future__ import annotations

import errno
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip("PySide6.QtWidgets", exc_type=ModuleNotFoundError)

from PySide6.QtCore import QEventLoop, QModelIndex, Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QWidget,
)

from ordo.cli.commands import organize
from ordo.cli.context import AppContext
from ordo.cli.main import app
from ordo.cli.render import shorten
from ordo.errors import OrdoError
from ordo.extract.probe import probe_file
from ordo.extract.runner import ExtractionOutcome
from ordo.gui import group as group_module
from ordo.gui import history as history_module
from ordo.gui import plan
from ordo.gui import window as window_module
from ordo.gui.menu import APP_ID, add_to_menu
from ordo.gui.settle import settle
from ordo.gui.widgets import selected_rows
from ordo.gui.window import PlanWindow, create_application
from ordo.journal.store import Journal
from ordo.safety import firefox
from ordo.safety.fsops import safe_move

#: Nothing listens there, so a model that is on fails at once.
CLOSED = "http://127.0.0.1:1"

#: For something that takes milliseconds, on a computer that is busy.
PATIENCE = 30.0


@pytest.fixture(scope="session")
def qt() -> QApplication:
    # There can be one in a process, and another file with this fixture may have made it.
    already = QApplication.instance()
    if isinstance(already, QApplication):
        return already
    # Whatever the environment says: no test may open a real window.
    return create_application("offscreen")


@pytest.fixture
def new_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Of somebody who has never used ordo."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    return root


@pytest.fixture
def home(new_home: Path) -> Path:
    invoke("init", "--yes")
    return new_home


@pytest.fixture
def window(qt: QApplication, home: Path) -> Iterator[PlanWindow]:
    window = PlanWindow(AppContext())
    window.show()
    window.activateWindow()
    qt.processEvents()
    yield window
    window.close()
    assert window.wait(int(PATIENCE * 1000))
    window.deleteLater()
    qt.processEvents()


def invoke(*args: str) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def until(condition: Callable[[], bool]) -> None:
    """Keep the window running until `condition` holds."""
    deadline = time.monotonic() + PATIENCE
    while not condition():
        assert time.monotonic() < deadline, "it did not happen in time"
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.002)
    QApplication.processEvents()


def shown(window: PlanWindow, folder: Path) -> list[tuple[str, ...]]:
    """The table of the window for `folder`, as somebody would read it."""
    window.show_plan(folder)
    until(lambda: not window.busy)
    return table(window)


def table(window: PlanWindow) -> list[tuple[str, ...]]:
    model = window.table.model()
    return [
        tuple(str(model.index(row, column).data()) for column in range(model.columnCount()))
        for row in range(model.rowCount())
    ]


def tree(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    return {
        str(path.relative_to(folder)): (
            path.lstat().st_ino,
            path.lstat().st_mtime_ns,
            path.read_bytes() if path.is_file() else b"",
        )
        for path in sorted(folder.rglob("*"))
    }


def invented(home: Path) -> Path:
    """A folder with every kind of row in it."""
    downloads = home / "Downloads"
    for name in (
        "photo (1).jpg",
        "photo 1.jpg",  # gets the same name as the one above, so it gets a number
        "setup.deb",
        "notes.qwerty",
        "[a]<b>.png",
        "half.zip.part",
    ):
        (downloads / name).write_text(name, encoding="utf-8")
    (downloads / "copy.png").write_text("[a]<b>.png", encoding="utf-8")
    (downloads / "gone.png").symlink_to(downloads / "nothing")
    (downloads / "a folder").mkdir()
    return downloads


def edit_config(home: Path, *changes: tuple[str, str]) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    body = config.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in body
        body = body.replace(old, new)
    config.write_text(body, encoding="utf-8")


def history() -> dict[str, int]:
    with Journal(AppContext().journal_path) as journal:
        return journal.count_by_state()


def select(window: PlanWindow, name: str) -> None:
    window.table.selectRow([row[0] for row in table(window)].index(name))


def answer(window: PlanWindow, name: str, key: Qt.Key) -> tuple[str, ...]:
    """Approve (`Key_A`) or reject (`Key_R`) the move of `name`, and return its row."""
    select(window, name)
    said = window.status.text()
    QTest.keyClick(window, key, Qt.KeyboardModifier.AltModifier)
    until(lambda: window.status.text() != said and not window.busy)
    return next(row for row in table(window) if row[0] == name)


class TestThePlan:
    def test_it_is_the_plan_of_scan(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads = invented(home)
        printed: list[tuple[Any, ...]] = []
        monkeypatch.setattr(organize, "_print_scan", lambda rows, **_kwargs: printed.extend(rows))

        rows = shown(window, downloads)
        invoke("scan", str(downloads))

        assert len(rows) == 6
        assert [(name, state, f"{folder}/{new}") for name, new, folder, state, _ in rows] == [
            (name, str(state).replace("_", " "), place) for name, _, state, place in printed
        ]
        assert {state for _, _, _, state, _ in rows} >= {"planned", "collision"}
        assert all(reason for *_, reason in rows)
        assert "Skipped: 1 ignored, 1 not a file, 1 symlink." in window.status.text()

    def test_looking_moves_nothing_and_records_nothing(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        before = tree(downloads), tree(home / "Documents")

        shown(window, downloads)

        assert (tree(downloads), tree(home / "Documents")) == before
        assert "Nothing was moved." in window.status.text()
        with Journal(AppContext().journal_path) as journal:
            assert journal.count_by_state() == {}

    @pytest.mark.parametrize("model", [False, True])
    def test_history_is_only_swept_when_a_model_may_be_asked(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch, model: bool
    ) -> None:
        """`retention_days` is kept by whatever writes, and only then does this write."""
        swept: list[object] = []
        monkeypatch.setattr(plan, "enforce_retention", lambda *args: swept.append(args))
        if model:
            edit_config(
                home,
                ("enabled = false", "enabled = true"),
                ('host = "http://127.0.0.1:11434"', f'host = "{CLOSED}"'),
            )

        rows = shown(window, invented(home))

        assert len(rows) == 6
        assert bool(swept) == model

    def test_a_file_that_may_still_be_changing_is_shown_with_the_reason(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ordo.pipeline.router.time_ns", time.time_ns)
        (home / "Downloads" / "new.png").write_text("x", encoding="utf-8")

        rows = shown(window, home / "Downloads")

        assert rows == [("new.png", "", "", "still changing", "it may still be changing")]
        assert "1 may still be changing" in window.status.text()

    @pytest.mark.skipif(os.getuid() == 0, reason="root reads everything")
    def test_a_file_that_cannot_be_read_does_not_stop_the_others(
        self, window: PlanWindow, home: Path
    ) -> None:
        for name in ("a.qwerty", "b.qwerty"):
            (home / "Downloads" / name).write_text("x", encoding="utf-8")
        (home / "Downloads" / "a.qwerty").chmod(0)

        rows = shown(window, home / "Downloads")

        assert [(name, state) for name, _, _, state, _ in rows] == [
            ("a.qwerty", "error"),
            ("b.qwerty", "planned"),
        ]
        assert "1 could not be planned." in window.status.text()

    def test_an_empty_folder(self, window: PlanWindow, home: Path) -> None:
        assert shown(window, home / "Downloads") == []
        assert "There are no files to organize here." in window.status.text()

    def test_a_second_folder_replaces_the_first(self, window: PlanWindow, home: Path) -> None:
        shown(window, invented(home))
        other = home / "Other"
        other.mkdir()

        assert shown(window, other) == []
        assert window.folder.text() == "~/Other"
        assert window.details.toPlainText() == ""


class TestWhatGoesWrong:
    def test_a_folder_that_is_gone(self, window: PlanWindow, home: Path) -> None:
        shown(window, home / "gone")
        assert window.status.text() == (
            "cannot read ~/gone: No such file or directory. If it is on a disk that is not "
            "connected, connect it and choose the folder again."
        )
        assert window.choose.isEnabled()

    def test_a_configuration_that_broke_meanwhile(self, window: PlanWindow, home: Path) -> None:
        (home / ".config" / "ordo" / "config.toml").write_text("mode = [", encoding="utf-8")
        shown(window, home / "Downloads")
        assert "is not valid TOML" in window.status.text()

    def test_a_remote_model_without_consent_is_refused(
        self, window: PlanWindow, home: Path
    ) -> None:
        edit_config(
            home,
            ("enabled = false", "enabled = true"),
            ('provider = "local"', 'provider = "remote"'),
            ('host = "http://127.0.0.1:11434"', 'host = "https://127.0.0.1:1"'),
        )
        assert shown(window, invented(home)) == []
        assert "ordo consent" in window.status.text()

    def test_a_mistake_in_ordo_does_not_leave_the_window_waiting(
        self,
        window: PlanWindow,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        def broken(*_args: object, **_kwargs: object) -> None:
            raise ZeroDivisionError

        monkeypatch.setattr(plan, "plan_file", broken)
        shown(window, invented(home))
        assert "Something went wrong inside ordo" in window.status.text()
        assert "ZeroDivisionError" in capfd.readouterr().err


class TestNames:
    NAMES = (
        "<b>bold<img src=x>.png",
        "line\nbreak\u2028and\u2029more.png",
        "\x1b[31mred.png",
        "\u202egpj.png",
        "&amp;.png",
    )

    def test_they_are_shown_as_plain_text(self, window: PlanWindow, home: Path) -> None:
        folder = home / "<i>odd\u2028"
        folder.mkdir()
        for name in self.NAMES:
            (folder / name).write_text(name, encoding="utf-8")

        rows = shown(window, folder)

        assert {row[0] for row in rows} == {
            "<b>bold<img src=x>.png",
            "line\\nbreak\\u2028and\\u2029more.png",
            "\\x1b[31mred.png",
            "\\u202egpj.png",
            "&amp;.png",
        }
        assert window.folder.text() == "~/<i>odd\\u2028"
        for row, cells in enumerate(rows):
            window.table.selectRow(row)
            lines = window.details.toPlainText().split("\n")
            assert lines[0] == f"File: {cells[0]}"
            assert len(lines) == 7

    def test_nothing_in_the_window_guesses_about_markup(self, window: PlanWindow) -> None:
        labels = window.findChildren(QLabel)
        assert window.status in labels
        assert {label.textFormat() for label in labels} == {Qt.TextFormat.PlainText}
        assert [w for w in window.findChildren(QWidget) if w.toolTip()] == []

    def test_a_message_that_quotes_a_name(self, window: PlanWindow, home: Path) -> None:
        shown(window, home / ("<b>gone\n" + "x" * 200))
        assert window.status.text().startswith("cannot read ~/<b>gone\\nxxx")
        assert window.width() <= 1040

    def test_a_name_that_is_not_valid_text(self, window: PlanWindow, home: Path) -> None:
        downloads = home / "Downloads"
        Path(os.fsdecode(os.fsencode(downloads) + b"/caf\xe9.png")).write_text("x")

        rows = shown(window, downloads)

        assert [row[0] for row in rows] == ["caf\\xe9.png"]


class _SlowFiles:
    """`plan_file`, waiting to be let go at every file."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.reading = threading.Event()
        self.go_on = threading.Event()
        self.files = 0
        self._real = organize.plan_file
        monkeypatch.setattr(plan, "plan_file", self)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.files += 1
        self.reading.set()
        assert self.go_on.wait(PATIENCE)
        return self._real(*args, **kwargs)


class TestWhileItWorks:
    @pytest.fixture
    def slow(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[_SlowFiles]:
        slow = _SlowFiles(monkeypatch)
        yield slow
        slow.go_on.set()

    def test_the_window_keeps_answering(
        self, window: PlanWindow, home: Path, slow: _SlowFiles
    ) -> None:
        window.show_plan(invented(home))
        until(slow.reading.is_set)
        ticks: list[int] = []
        timer = QTimer()
        timer.timeout.connect(lambda: ticks.append(1))
        timer.start(1)

        until(lambda: len(ticks) >= 20)

        timer.stop()
        assert window.busy
        assert window.status.text() == "Working out the plan: 0 of 9…"
        assert not window.choose.isEnabled()

    def test_it_says_when_a_scan_is_being_read(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        go_on = threading.Event()

        def ocr(path: Path, *, on_try: Callable[[str], None], **_: Any) -> ExtractionOutcome:
            on_try("ocr")
            assert go_on.wait(PATIENCE)
            return ExtractionOutcome(probe_file(path), None, "a scan", (), None, 0)

        monkeypatch.setattr("ordo.classify.layer.extract_text", ocr)
        window.show_plan(invented(home))

        until(lambda: "scanned document" in window.status.text())
        go_on.set()

        until(lambda: not window.busy)
        assert "scanned document" not in window.status.text()

    def test_it_can_be_cancelled(self, window: PlanWindow, home: Path, slow: _SlowFiles) -> None:
        window.show_plan(invented(home))
        until(slow.reading.is_set)

        QTest.keyClick(window, Qt.Key.Key_C, Qt.KeyboardModifier.AltModifier)

        until(lambda: "Stopping" in window.status.text())
        slow.go_on.set()
        until(lambda: not window.busy)
        assert slow.files == 1
        assert "Cancelled, so the plan is not complete." in window.status.text()
        assert window.choose.isEnabled()
        assert not window.cancel.isVisible()

    def test_closing_hides_it_at_once_and_ends_after_the_file(
        self, window: PlanWindow, home: Path, slow: _SlowFiles
    ) -> None:
        window.show_plan(invented(home))
        until(slow.reading.is_set)

        window.close()

        assert not window.isVisible()
        assert not window.wait(50)
        slow.go_on.set()
        assert window.wait(int(PATIENCE * 1000))
        assert slow.files == 1


class TestApprovingAndRejecting:
    @pytest.mark.parametrize("mode", ["shadow", "assisted", "auto"])
    def test_approving_moves_that_file_only_and_the_terminal_undoes_it(
        self, window: PlanWindow, home: Path, mode: str
    ) -> None:
        edit_config(home, ('mode = "shadow"', f'mode = "{mode}"'))
        config = (home / ".config" / "ordo" / "config.toml").read_bytes()
        downloads = invented(home)
        before = tree(downloads)
        shown(window, downloads)

        row = answer(window, "setup.deb", Qt.Key.Key_A)

        assert row[3] == "moved"
        moved = Path(row[2].replace("~", str(home))) / row[1]
        assert moved.read_text(encoding="utf-8") == "setup.deb"
        assert tree(downloads) == {k: v for k, v in before.items() if k != "setup.deb"}
        assert history() == {"applied": 1}
        assert (home / ".config" / "ordo" / "config.toml").read_bytes() == config
        assert "select number 1 in History" in window.status.text()
        assert "setup.deb" in invoke("history")
        assert not window.approve.isEnabled()

        invoke("undo", "1")

        assert tree(downloads) == before
        assert history() == {"undone": 1}

    def test_a_move_that_was_queued_leaves_the_queue(self, window: PlanWindow, home: Path) -> None:
        edit_config(home, ('mode = "shadow"', 'mode = "assisted"'))
        downloads = invented(home)
        invoke("scan", str(downloads), "--apply")
        assert history() == {"awaiting_approval": 6}
        shown(window, downloads)

        answer(window, "setup.deb", Qt.Key.Key_A)
        answer(window, "copy.png", Qt.Key.Key_R)

        assert history() == {"awaiting_approval": 4, "applied": 1, "rejected": 1}

    def test_a_rejection_is_remembered_here_and_in_the_terminal(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        before = tree(downloads)
        shown(window, downloads)

        assert answer(window, "setup.deb", Qt.Key.Key_R)[3] == "rejected"
        assert tree(downloads) == before
        assert "stays where it is" in window.status.text()

        states = {row[0]: row[3] for row in shown(window, downloads)}
        assert [name for name, state in states.items() if state == "rejected"] == ["setup.deb"]
        select(window, "setup.deb")
        assert not window.reject.isEnabled()
        assert "You rejected this move." in window.hint.text()
        edit_config(home, ('mode = "shadow"', 'mode = "assisted"'))
        assert "1 file(s) you rejected earlier" in invoke("scan", str(downloads), "--apply")

        # The person may change their mind.
        assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "moved"
        assert not (downloads / "setup.deb").exists()
        assert "rejected" not in history()

    def test_in_auto_mode_it_says_that_a_rejection_does_not_bind_scan(
        self, window: PlanWindow, home: Path
    ) -> None:
        edit_config(home, ('mode = "shadow"', 'mode = "auto"'))
        shown(window, invented(home))
        answer(window, "setup.deb", Qt.Key.Key_R)
        assert "ordo scan --apply moves it anyway" in window.status.text()

    @pytest.mark.parametrize(
        ("change", "said"),
        [
            (lambda path: path.write_text("SETUP.DEB"), "it has changed since ordo planned this"),
            (lambda path: path.write_text("longer than before"), "it has changed since"),
            (lambda path: path.unlink(), "it is no longer there"),
            (lambda path: (path.unlink(), path.symlink_to("copy.png")), "it is now a symlink"),
        ],
    )
    def test_a_file_that_is_not_the_one_of_the_plan_stays(
        self, window: PlanWindow, home: Path, change: Callable[[Path], object], said: str
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)
        change(downloads / "setup.deb")
        before = tree(home / "Downloads")

        row = answer(window, "setup.deb", Qt.Key.Key_A)

        assert row[3] == "not moved"
        assert window.status.text().startswith(f"setup.deb was not moved: {said}")
        assert tree(downloads) == before
        assert history() == {}
        assert window.isVisible()

    def test_a_file_that_is_still_being_written_stays_until_it_is_done(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)
        with monkeypatch.context() as now:
            now.setattr("ordo.pipeline.router.time_ns", time.time_ns)
            assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "not moved"
        assert "it may still be changing" in window.status.text()
        assert (downloads / "setup.deb").exists()
        assert history() == {}

        assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "moved"

    def test_another_file_with_the_name_stays_and_the_real_name_is_shown(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        taken = Path(planned[2].replace("~", str(home))) / planned[1]
        taken.parent.mkdir(parents=True, exist_ok=True)
        taken.write_text("somebody else's", encoding="utf-8")

        row = answer(window, "setup.deb", Qt.Key.Key_A)

        assert taken.read_text(encoding="utf-8") == "somebody else's"
        assert row[1] != planned[1]
        assert (taken.parent / row[1]).read_text(encoding="utf-8") == "setup.deb"
        assert row[1] in window.status.text()

    def test_the_same_file_at_the_destination_sends_this_one_to_the_trash(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        there = Path(planned[2].replace("~", str(home))) / planned[1]
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text("setup.deb", encoding="utf-8")
        shown(window, downloads)
        select(window, "setup.deb")
        assert "Approve puts this one in the trash" in window.hint.text()

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert "went to the trash" in window.status.text()
        assert not (downloads / "setup.deb").exists()
        invoke("undo", "--last")
        assert (downloads / "setup.deb").exists()
        assert there.exists()

    def test_a_copy_in_the_same_plan_is_not_said_to_be_there_already(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = home / "Downloads"
        for name in ("a (1).png", "a 1.png"):
            (downloads / name).write_text("same", encoding="utf-8")
        shown(window, downloads)
        select(window, "a 1.png")
        assert window.hint.text().startswith("Approve moves this file to ")
        assert "Approve puts this one in the trash" in window.hint.text()

    def test_a_copy_that_would_be_deleted_for_good_is_announced(
        self, window: PlanWindow, home: Path
    ) -> None:
        edit_config(home, ('duplicate_disposal = "trash"', 'duplicate_disposal = "unlink"'))
        downloads = home / "Downloads"
        for name in ("a (1).png", "a 1.png"):
            (downloads / name).write_text("same", encoding="utf-8")
        shown(window, downloads)
        answer(window, "a (1).png", Qt.Key.Key_A)
        shown(window, downloads)
        assert window.warning.text() == (
            "The same file is already there, so Approve deletes this one for good."
        )

        answer(window, "a 1.png", Qt.Key.Key_A)

        assert "was deleted, as your configuration says" in window.status.text()
        assert "undo" not in window.status.text()

    def test_the_configuration_of_now_decides_what_is_allowed(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        edit_config(home, (f'"{planned[2]}"', '"~/Elsewhere"'))

        assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "not moved"

        assert "now goes to" in window.status.text()
        assert (downloads / "setup.deb").exists()

    def test_a_configuration_that_broke_meanwhile_moves_nothing(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = invented(home)
        before = tree(downloads)
        rows = shown(window, downloads)
        (home / ".config" / "ordo" / "config.toml").write_text("mode = [", encoding="utf-8")

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert "is not valid TOML" in window.status.text()
        assert tree(downloads) == before
        assert table(window) == rows
        assert window.approve.isEnabled()

    def test_a_mistake_in_ordo_does_not_leave_the_window_waiting(
        self,
        window: PlanWindow,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        def broken(*_args: object, **_kwargs: object) -> None:
            raise ZeroDivisionError

        shown(window, invented(home))
        monkeypatch.setattr(window_module, "settle", broken)
        answer(window, "setup.deb", Qt.Key.Key_A)
        assert "Something went wrong inside ordo" in window.status.text()
        assert "ZeroDivisionError" in capfd.readouterr().err
        assert window.choose.isEnabled()

    def test_a_folder_is_listed_once_for_all_of_its_empty_files(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for number in range(5):
            (home / "Downloads" / f"{number}.pdf").touch()
        listed: list[Path] = []
        real = firefox._reserved_in

        def counted(folder: Path) -> set[str]:
            listed.append(folder)
            return real(folder)

        monkeypatch.setattr(firefox, "_reserved_in", counted)
        assert len(shown(window, home / "Downloads")) == 5
        assert listed == [home / "Downloads"]


class TestDeletingForGood:
    """With `duplicate_disposal = "unlink"`, no file goes without a word about it."""

    WARNING = "Approve deletes this one for good."
    TO_UNLINK = ('duplicate_disposal = "trash"', 'duplicate_disposal = "unlink"')

    @staticmethod
    def put_a_copy_there(home: Path, planned: tuple[str, ...], text: str) -> Path:
        there = Path(planned[2].replace("~", str(home))) / planned[1]
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text(text, encoding="utf-8")
        return there

    def test_a_setting_that_changed_after_the_plan_deletes_nothing(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = home / "Downloads"
        (downloads / "a.png").write_text("same", encoding="utf-8")
        there = self.put_a_copy_there(home, shown(window, downloads)[0], "same")
        shown(window, downloads)
        assert "Approve puts this one in the trash." in window.hint.text()
        edit_config(home, self.TO_UNLINK)

        assert answer(window, "a.png", Qt.Key.Key_A)[3] == "not moved"

        assert window.status.text() == (
            "a.png was not moved: your configuration now deletes a file for good if the same "
            "file is already at its destination, on the same device, and this plan did not "
            "say so. "
            "Choose the folder again for a new plan."
        )
        assert (downloads / "a.png").exists()
        assert history() == {}
        assert not window.approve.isEnabled()
        assert "Choose the folder again" in window.hint.text()

        shown(window, downloads)
        assert window.warning.text().endswith(self.WARNING)
        answer(window, "a.png", Qt.Key.Key_A)
        assert not (downloads / "a.png").exists()
        assert there.read_text(encoding="utf-8") == "same"

    def test_a_setting_that_changed_after_the_plan_stops_a_plain_move_too(
        self, window: PlanWindow, home: Path
    ) -> None:
        """The same file can get there at any time, so it is not looked for."""
        shown(window, invented(home))
        edit_config(home, self.TO_UNLINK)

        assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "not moved"
        assert (home / "Downloads" / "setup.deb").exists()

        # No is still no.
        assert answer(window, "copy.png", Qt.Key.Key_R)[3] == "rejected"

    def test_two_copies_approved_in_the_other_order(self, window: PlanWindow, home: Path) -> None:
        edit_config(home, self.TO_UNLINK)
        downloads = home / "Downloads"
        for name in ("a (1).png", "a 1.png"):
            (downloads / name).write_text("same", encoding="utf-8")
        states = {row[0]: row[3] for row in shown(window, downloads)}
        assert states == {"a (1).png": "planned", "a 1.png": "duplicate"}

        select(window, "a (1).png")
        assert window.hint.text().startswith("Approve moves this file to ")
        assert window.warning.text().endswith(self.WARNING)
        assert answer(window, "a 1.png", Qt.Key.Key_A)[3] == "moved"
        select(window, "a (1).png")
        assert window.warning.text().endswith(self.WARNING)
        assert (downloads / "a (1).png").exists()

        row = answer(window, "a (1).png", Qt.Key.Key_A)

        assert "this one was deleted" in window.status.text()
        assert not (downloads / "a (1).png").exists()
        kept = Path(row[2].replace("~", str(home))) / row[1]
        assert kept.read_text(encoding="utf-8") == "same"

    def test_a_copy_that_got_there_after_the_plan(self, window: PlanWindow, home: Path) -> None:
        edit_config(home, self.TO_UNLINK)
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        there = self.put_a_copy_there(home, planned, "setup.deb")
        select(window, "setup.deb")
        assert planned[3] == "planned"
        assert window.warning.text().endswith(self.WARNING)

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert "this one was deleted" in window.status.text()
        assert not (downloads / "setup.deb").exists()
        assert there.read_text(encoding="utf-8") == "setup.deb"

    @pytest.mark.parametrize("why", ["still changing", "refused", "rejected"])
    def test_the_warning_is_still_there_the_second_time(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch, why: str
    ) -> None:
        edit_config(home, self.TO_UNLINK)
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        there = self.put_a_copy_there(home, planned, "setup.deb")
        if why == "still changing":
            with monkeypatch.context() as now:
                now.setattr("ordo.pipeline.router.time_ns", time.time_ns)
                row = answer(window, "setup.deb", Qt.Key.Key_A)
            assert "it may still be changing" in window.status.text()
        elif why == "refused":
            (downloads / "setup.deb").write_text("changed", encoding="utf-8")
            row = answer(window, "setup.deb", Qt.Key.Key_A)
            (downloads / "setup.deb").write_text("setup.deb", encoding="utf-8")
        else:
            row = answer(window, "setup.deb", Qt.Key.Key_R)
        assert row[3] == ("rejected" if why == "rejected" else "not moved")
        assert window.warning.text().endswith(self.WARNING)
        assert (downloads / "setup.deb").exists()

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert "this one was deleted" in window.status.text()
        assert not (downloads / "setup.deb").exists()
        assert there.exists()

    def test_the_warning_goes_with_the_plan_and_comes_back_with_it(
        self, window: PlanWindow, home: Path
    ) -> None:
        edit_config(home, self.TO_UNLINK)
        planned = {row[0]: row for row in shown(window, invented(home))}["setup.deb"]
        self.put_a_copy_there(home, planned, "setup.deb")
        select(window, "setup.deb")
        answer(window, "setup.deb", Qt.Key.Key_R)
        assert window.warning.isVisible()

        past(window)
        assert not window.warning.isVisible()
        QTest.mouseClick(window.switch, Qt.MouseButton.LeftButton)

        assert window.history.isHidden()
        assert window.approve.isEnabled()
        assert window.warning.isVisible()
        assert window.warning.text().endswith(self.WARNING)

    def test_the_trash_is_not_announced_for_every_move(
        self, window: PlanWindow, home: Path
    ) -> None:
        """`ordo undo` brings a file back from there, so the message afterwards will do."""
        downloads = invented(home)
        planned = {row[0]: row for row in shown(window, downloads)}["setup.deb"]
        self.put_a_copy_there(home, planned, "setup.deb")
        select(window, "setup.deb")
        assert "for good" not in window.hint.text()
        assert window.warning.isHidden()
        assert "trash" not in window.hint.text()

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert (
            "went to the trash. To put it back, select number 1 in History " in window.status.text()
        )

    LONG = (
        "Comprovante de pagamento da fatura do cartao de credito de dezembro de 2026 - "
        "via do cliente"
    )

    @pytest.fixture
    def points(self, qt: QApplication, request: pytest.FixtureRequest) -> Iterator[int]:
        """The size of the letters, as somebody can set it for the desktop."""
        before = qt.font()
        font = QFont(before)
        font.setPointSize(request.param)
        qt.setFont(font)
        yield request.param
        qt.setFont(before)

    @staticmethod
    def is_seen(window: PlanWindow) -> bool:
        """Whether the warning is on the screen up to its last word."""
        (label,) = (
            label
            for label in window.findChildren(QLabel)
            if label.isVisible() and "for good." in label.text()
        )
        words = QLabel(label.text().partition("for good.")[0] + "for good.")
        words.setFont(label.font())
        words.setWordWrap(True)
        seen = label.visibleRegion().boundingRect()
        needed = words.heightForWidth(label.width())
        return bool(
            seen.topLeft().isNull() and seen.width() == label.width() and seen.height() >= needed
        )

    @pytest.mark.parametrize("points", [10, 16, 20], indirect=True)
    def test_the_warning_is_whole_in_every_size(
        self, points: int, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        edit_config(home, self.TO_UNLINK)
        downloads = home / "Downloads"
        for name in ("planned", "there", "again"):
            (downloads / f"{name} {self.LONG}.pdf").write_text(name, encoding="utf-8")
        rows = {row[0].split()[0]: row for row in shown(window, downloads)}
        self.put_a_copy_there(home, rows["there"], "there")
        rows = {row[0].split()[0]: row for row in shown(window, downloads)}
        assert rows["there"][3] == "duplicate"
        with monkeypatch.context() as now:
            now.setattr("ordo.pipeline.router.time_ns", time.time_ns)
            assert answer(window, rows["again"][0], Qt.Key.Key_A)[3] == "not moved"

        cut = []
        for row in rows.values():
            for width in (1, 400, 640, 1040, 1366):
                for height in (1, 400, 540, 768):
                    # As small as the window accepts with nothing to say, and then the row.
                    window.table.setCurrentIndex(QModelIndex())
                    QApplication.processEvents()
                    window.resize(width, height)
                    QApplication.processEvents()
                    select(window, row[0])
                    QApplication.processEvents()
                    if not self.is_seen(window):
                        cut.append((row[0].split()[0], window.width(), window.height()))
                    assert window.width() <= 1366
                    assert window.height() <= 768
        assert cut == []

        # Without a warning, the window takes the size it always took.
        window.table.setCurrentIndex(QModelIndex())
        window.resize(1, 1)
        QApplication.processEvents()
        layout = window.layout()
        assert layout is not None
        assert window.height() == window.minimumHeight() == layout.minimumSize().height() > 1

    def test_nothing_is_deleted_while_the_warning_does_not_fit(
        self, window: PlanWindow, home: Path
    ) -> None:
        """A full screen or a desktop with tiles decides the size, not the window."""
        edit_config(home, self.TO_UNLINK)
        downloads = home / "Downloads"
        (downloads / f"{self.LONG}.pdf").write_text("same", encoding="utf-8")
        planned = shown(window, downloads)[0]
        self.put_a_copy_there(home, planned, "same")
        handle = window.windowHandle()
        handle.resize(400, 120)
        QApplication.processEvents()
        assert window.height() == 120
        assert not self.is_seen(window)

        assert answer(window, planned[0], Qt.Key.Key_A)[3] == "planned"

        assert "the window is too small to show the whole warning" in window.status.text()
        assert (downloads / planned[0]).exists()
        assert history() == {}

        # Qt clicks the button a moment after pressing it.
        until(lambda: not window.approve.isDown() and not window.busy)
        assert (downloads / planned[0]).exists()
        assert history() == {}

        handle.resize(1040, 620)
        QApplication.processEvents()
        assert self.is_seen(window)
        answer(window, planned[0], Qt.Key.Key_A)
        assert not (downloads / planned[0]).exists()


class TestTheHistoryIsInUse:
    """Another program keeps the history locked for longer than ordo waits."""

    @pytest.fixture
    def other(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        history()  # creates it
        other = sqlite3.connect(
            AppContext().journal_path, isolation_level=None, check_same_thread=False
        )
        yield other
        other.close()

    def test_while_the_plan_is_worked_out(
        self, window: PlanWindow, home: Path, other: sqlite3.Connection
    ) -> None:
        other.execute("BEGIN IMMEDIATE")
        shown(window, invented(home))
        assert window.status.text() == (
            "Another program is using the history of ordo, so the plan is not complete. "
            "Nothing was moved. Try again in a moment."
        )

    @pytest.mark.parametrize(
        ("key", "said"),
        [
            (Qt.Key.Key_A, "The file may have been moved already. Run ordo doctor "),
            (Qt.Key.Key_R, "your answer was not saved. Try again in a moment."),
        ],
    )
    def test_before_the_move(
        self, window: PlanWindow, home: Path, other: sqlite3.Connection, key: Qt.Key, said: str
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)
        other.execute("BEGIN IMMEDIATE")

        answer(window, "setup.deb", key)

        assert window.status.text().startswith("setup.deb: another program is using the history")
        assert said in window.status.text()
        assert (downloads / "setup.deb").exists()
        other.execute("ROLLBACK")
        assert history() == {}
        assert answer(window, "setup.deb", Qt.Key.Key_A)[3] == "moved"

    def test_after_the_move_doctor_knows(
        self,
        window: PlanWindow,
        home: Path,
        other: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)

        def move_and_lock(*args: Any, **kwargs: Any) -> Any:
            outcome = safe_move(*args, **kwargs)
            other.execute("BEGIN IMMEDIATE")
            return outcome

        monkeypatch.setattr("ordo.pipeline.executor.safe_move", move_and_lock)

        answer(window, "setup.deb", Qt.Key.Key_A)

        assert "The file may have been moved already. Run ordo doctor " in window.status.text()
        assert not (downloads / "setup.deb").exists()
        other.execute("ROLLBACK")
        assert history() == {"pending": 1}
        CliRunner().invoke(app, ["doctor"])
        assert history() == {"applied": 1}


class TestTheHistoryIsBroken:
    """It cannot be read or written, and the window says so without a word of Python."""

    DAMAGED = "The history of ordo is damaged, so ordo could not finish. It is the file "
    NOT_ALLOWED = (
        "ordo is not allowed to write to its history, so it could not finish. "
        "Check the permissions of the folder "
    )

    @pytest.fixture(autouse=True)
    def no_traceback(self, capfd: pytest.CaptureFixture[str]) -> Iterator[None]:
        yield
        assert "Traceback" not in capfd.readouterr().err

    @staticmethod
    def damage(*, whole: bool = False) -> None:
        """Write over it: all of it, or all but the page that says what it is."""
        journal = AppContext().journal_path
        with closing(sqlite3.connect(journal)) as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        content = journal.read_bytes()
        kept = 0 if whole else 4096
        journal.write_bytes(content[:kept] + b"x" * (len(content) - kept))

    @pytest.mark.parametrize("whole", [False, True])
    def test_a_damaged_one(self, window: PlanWindow, home: Path, whole: bool) -> None:
        downloads = invented(home)
        shown(window, downloads)
        self.damage(whole=whole)
        where = shorten(AppContext().journal_path)
        assert where.startswith("~/")

        row = answer(window, "setup.deb", Qt.Key.Key_A)
        assert row[3] == "planned"
        assert window.status.text().startswith(f"setup.deb: {self.DAMAGED}{where}.")
        assert (downloads / "setup.deb").exists()
        if not whole:
            assert window.status.text().endswith(". The file is still where it was.")

        assert past(window) == []
        assert window.status.text() == f"{self.DAMAGED}{where}."
        QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        until(window.history.isHidden)

        shown(window, downloads)
        assert window.status.text() == f"{self.DAMAGED}{where}."

    def test_one_that_breaks_after_the_move(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)

        def broken(*_args: object, **_kwargs: object) -> None:
            exc = sqlite3.DatabaseError("database disk image is malformed")
            exc.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
            raise exc

        monkeypatch.setattr("ordo.journal.store.Journal.mark_applied", broken)
        answer(window, "setup.deb", Qt.Key.Key_A)

        assert window.status.text().endswith(". The file may have been moved already.")
        assert not (downloads / "setup.deb").exists()

    @pytest.mark.parametrize("folder", [False, True])
    def test_a_read_only_one(self, window: PlanWindow, home: Path, folder: bool) -> None:
        downloads = scanned(home, "a.png")
        (downloads / "b.png").write_text("b", encoding="utf-8")
        shown(window, downloads)
        past(window)
        journal = AppContext().journal_path
        closed = journal.parent if folder else journal
        mode = closed.stat().st_mode
        closed.chmod(0o500 if folder else 0o400)
        try:
            assert undo_first(window).startswith(f"{self.NOT_ALLOWED}{shorten(journal.parent)} ")
            assert not (downloads / "a.png").exists()
            QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
            until(window.history.isHidden)
            for key in (Qt.Key.Key_A, Qt.Key.Key_R):
                window.status.clear()  # both say the same
                assert answer(window, "b.png", key)[3] == "planned"
                assert window.status.text().startswith(f"b.png: {self.NOT_ALLOWED}")
            assert (downloads / "b.png").exists()
        finally:
            closed.chmod(mode)
            for beside in journal.parent.glob("journal.sqlite3-*"):
                beside.chmod(0o600)  # SQLite gives them the mode of the history
        assert answer(window, "b.png", Qt.Key.Key_A)[3] == "moved"


class TestTheButtons:
    def test_they_say_why_they_are_off(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def off(reason: str) -> bool:
            return (
                not window.approve.isEnabled()
                and not window.reject.isEnabled()
                and window.hint.isVisible()
                and reason in window.hint.text()
                and window.approve.accessibleDescription() == window.hint.text()
                and window.reject.accessibleDescription() == window.hint.text()
            )

        assert off("there is no plan")

        slow = _SlowFiles(monkeypatch)
        downloads = invented(home)
        window.show_plan(downloads)
        assert off("until the plan is complete")
        slow.go_on.set()
        until(lambda: not window.busy)
        assert window.approve.isEnabled()
        assert window.reject.isEnabled()

        with monkeypatch.context() as now:
            now.setattr("ordo.pipeline.router.time_ns", time.time_ns)
            shown(window, downloads)
        assert off("it may still be changing")

        shown(window, downloads)
        row = answer(window, "copy.png", Qt.Key.Key_A)
        assert off("This file was moved.")

        edit_config(home, ("rename = true", "rename = false"))
        shown(window, Path(row[2].replace("~", str(home))))
        assert off("already where it belongs")

    def test_one_answers_about_the_file_selected_when_it_was_pressed(
        self, window: PlanWindow, home: Path
    ) -> None:
        """With its Alt key, Qt clicks a button a moment after pressing it."""
        rows = shown(window, invented(home))
        window.table.selectRow(0)

        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
        QTest.keyClick(window.table, Qt.Key.Key_Down)

        until(lambda: "Moved" in window.status.text())
        until(lambda: not window.busy)
        assert [row[3] == "moved" for row in table(window)] == [True] + [False] * (len(rows) - 1)
        assert window.table.currentIndex().row() == 1
        assert window.approve.isEnabled()

    def test_none_answers_about_what_is_not_selected(self, window: PlanWindow) -> None:
        texts = {button.text() for button in window.findChildren(QPushButton)}
        assert texts == {
            "Choose &folder…",
            "Configured f&olders",
            "&Cancel",
            "&Approve",
            "&Reject",
            "Select a&ll",
            "&History",
            "&Undo",
        }


class _SlowMove:
    """`settle`, waiting to be let go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.started = threading.Event()
        self.go_on = threading.Event()
        monkeypatch.setattr(window_module, "settle", self)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.started.set()
        assert self.go_on.wait(PATIENCE)
        return settle(*args, **kwargs)


class TestWhileItMoves:
    @pytest.fixture
    def slow(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[_SlowMove]:
        slow = _SlowMove(monkeypatch)
        yield slow
        slow.go_on.set()

    def test_the_window_keeps_answering_and_takes_one_at_a_time(
        self, window: PlanWindow, home: Path, slow: _SlowMove
    ) -> None:
        downloads = invented(home)
        rows = shown(window, downloads)
        window.table.selectRow(0)
        QTest.mouseClick(window.approve, Qt.MouseButton.LeftButton)
        until(slow.started.is_set)

        assert window.status.text() == f"Checking and moving {rows[0][0]}…"
        assert not window.approve.isEnabled()
        assert not window.choose.isEnabled()
        assert window.hint.text() == f"The buttons are off until ordo is done with {rows[0][0]}."
        QTest.keyClick(window.table, Qt.Key.Key_Down)
        assert window.details.toPlainText().startswith(f"File: {rows[1][0]}\n")
        QTest.mouseClick(window.approve, Qt.MouseButton.LeftButton)
        window.show_plan(home)
        assert window.folder.text() == "~/Downloads"
        slow.go_on.set()
        until(lambda: not window.busy)
        assert history() == {"applied": 1}
        assert window.approve.isEnabled()

    def test_closing_hides_it_at_once_and_the_move_is_finished(
        self, window: PlanWindow, home: Path, slow: _SlowMove
    ) -> None:
        downloads = invented(home)
        shown(window, downloads)
        select(window, "setup.deb")
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
        until(slow.started.is_set)
        window.close()
        assert not window.isVisible()
        assert not window.wait(50)
        slow.go_on.set()

        assert window.wait(int(PATIENCE * 1000))
        assert not (downloads / "setup.deb").exists()
        assert history() == {"applied": 1}


class _StepByStep:
    """`settle` for a group, which waits to be let go before each file."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = ""
        self.fail_at = ""
        self._go_on = threading.Semaphore(0)
        monkeypatch.setattr(group_module, "settle", self)

    def __call__(self, row: plan.PlanRow, **kwargs: Any) -> Any:
        self.at = row.name
        assert self._go_on.acquire(timeout=PATIENCE)
        if row.name == self.fail_at:
            raise OSError("invented")
        return settle(row, **kwargs)

    def go_on(self, files: int = 1) -> None:
        self._go_on.release(files)


def pictures(home: Path, count: int) -> Path:
    downloads = home / "Downloads"
    for number in range(count):
        (downloads / f"{number:03}.png").write_text(f"invented {number}", encoding="utf-8")
    return downloads


def press(window: PlanWindow, key: Qt.Key) -> None:
    QTest.keyClick(window, key, Qt.KeyboardModifier.AltModifier)


def click_row(
    window: PlanWindow, row: int, keys: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
) -> None:
    point = window.table.visualRect(window.model.index(row, 0)).center()
    QTest.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton, keys, point)


def select_all(window: PlanWindow) -> None:
    window.table.setFocus()
    QTest.keyClick(window.table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)


class TestSeveralAtOnce:
    @pytest.fixture
    def step(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[_StepByStep]:
        step = _StepByStep(monkeypatch)
        yield step
        step.go_on(1000)

    def test_nothing_is_selected_beforehand_and_the_buttons_say_how_many(
        self, window: PlanWindow, home: Path
    ) -> None:
        shown(window, pictures(home, 5))
        assert [index.row() for index in window.table.selectionModel().selectedRows()] == [0]
        assert (window.approve.text(), window.reject.text()) == ("&Approve", "&Reject")

        table = window.table
        keys = Qt.KeyboardModifier
        table.setFocus()
        for _ in range(2):
            QTest.keyClick(table, Qt.Key.Key_Down, keys.ShiftModifier)
        assert (window.approve.text(), window.reject.text()) == ("&Approve 3", "&Reject 3")
        # Ctrl goes past one without selecting it, and Space adds the next one.
        QTest.keyClick(table, Qt.Key.Key_Down, keys.ControlModifier)
        QTest.keyClick(table, Qt.Key.Key_Down, keys.ControlModifier)
        QTest.keyClick(table, Qt.Key.Key_Space, keys.ControlModifier)
        assert window.approve.text() == "&Approve 4"
        assert window.hint.text().startswith("Approve moves 4 files. Reject leaves 4 files")
        assert window.approve.accessibleDescription() == window.hint.text()

        click_row(window, 1)
        assert window.approve.text() == "&Approve"
        assert window.details.toPlainText().startswith("File: 001.png\n")
        click_row(window, 3, keys.ShiftModifier)
        assert window.approve.text() == "&Approve 3"
        click_row(window, 2, keys.ControlModifier)
        assert window.approve.text() == "&Approve 2"
        click_row(window, 1, keys.ControlModifier)
        click_row(window, 3, keys.ControlModifier)
        assert not window.approve.isEnabled()
        assert not window.reject.isEnabled()
        assert "until you select a file" in window.hint.text()
        assert window.details.toPlainText() == ""
        select_all(window)
        assert window.approve.text() == "&Approve 5"
        assert history() == {}

    def test_with_the_keyboard_alone_and_undone_one_by_one(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = pictures(home, 5)
        shown(window, downloads)
        select_all(window)
        press(window, Qt.Key.Key_A)
        until(lambda: "Moved 5 of 5 files." in window.status.text())
        assert window.focusWidget() is window.table
        assert window.cancel.isHidden()
        assert list(downloads.iterdir()) == []
        assert history() == {"applied": 5}

        # The third of the five, and only that one.
        press(window, Qt.Key.Key_H)
        until(lambda: "in the history" in window.status.text())
        for _ in range(2):
            QTest.keyClick(window.history.table, Qt.Key.Key_Down)
        press(window, Qt.Key.Key_U)
        until(lambda: "Put 002.png back" in window.status.text())
        assert [path.name for path in downloads.iterdir()] == ["002.png"]
        invoke("undo", "--since", "1h")
        assert len(list(downloads.iterdir())) == 5
        assert history() == {"undone": 5}

    def test_one_with_a_warning_in_the_middle_is_left_out(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Whatever the warning is about.  One selected alone shows it, and then it counts."""
        monkeypatch.setattr(
            plan,
            "_warning",
            lambda _, operation, *__: (
                "It is not what it looks like." if operation.source_path.name == "001.png" else ""
            ),
        )
        downloads = pictures(home, 3)
        shown(window, downloads)
        select_all(window)
        assert (window.approve.text(), window.reject.text()) == ("&Approve 2", "&Reject 3")
        assert "Left out of Approve: 1 with a warning. Answer one at a time." in window.hint.text()
        assert "001.png: It is not what it looks like." in window.details.toPlainText()
        press(window, Qt.Key.Key_A)
        until(lambda: "Moved 2 of 2 files." in window.status.text())
        assert "Left out of Approve: 1 with a warning." in window.status.text()
        assert "001.png: It is not what it looks like." in window.details.toPlainText()
        assert [path.name for path in downloads.iterdir()] == ["001.png"]
        # All three are still selected, and still none of them can be approved.
        assert window.approve.text() == "&Approve 0"
        assert not window.approve.isEnabled()
        press(window, Qt.Key.Key_A)
        assert not window.busy

        assert answer(window, "001.png", Qt.Key.Key_A)[3] == "moved"

    def test_rejecting_many_moves_nothing_and_takes_the_ones_with_a_warning(
        self, window: PlanWindow, home: Path
    ) -> None:
        edit_config(home, ('duplicate_disposal = "trash"', 'duplicate_disposal = "unlink"'))
        downloads = pictures(home, 3)
        shown(window, downloads)
        before = tree(downloads)
        select_all(window)
        assert (window.approve.text(), window.reject.text()) == ("&Approve 0", "&Reject 3")
        assert window.warning.isHidden()
        press(window, Qt.Key.Key_R)
        until(lambda: window.status.text() == "Rejected 3 of 3 moves.")
        assert tree(downloads) == before
        assert history() == {"rejected": 3}
        assert [row[3] for row in shown(window, downloads)] == ["rejected"] * 3

    def test_progress_a_failure_in_the_middle_and_the_reason(
        self, window: PlanWindow, home: Path, step: _StepByStep
    ) -> None:
        downloads = pictures(home, 4)
        shown(window, downloads)
        select_all(window)
        step.fail_at = "001.png"
        press(window, Qt.Key.Key_A)
        until(lambda: window.status.text() == "Checking and moving 1 of 4: 000.png…")
        assert window.cancel.isVisible()
        assert window.cancel.text() == "&Stop"
        for button in (window.approve, window.reject, window.choose, window.switch):
            assert not button.isEnabled()
        assert "Stop finishes the current one" in window.hint.text()
        step.go_on(2)
        until(lambda: window.status.text() == "Checking and moving 3 of 4: 002.png…")
        assert [row[3] for row in table(window)][:2] == ["moved", "not finished"]
        step.go_on(2)
        until(lambda: not window.busy)
        assert "Moved 3 of 4 files. Not finished: 1." in window.status.text()
        assert window.details.toPlainText() == "Not finished:\n  001.png: invented"
        assert [path.name for path in downloads.iterdir()] == ["001.png"]
        # The ones that moved have nothing left to approve, and it can be tried again.
        assert window.approve.text() == "&Approve 1"

    def test_a_stop_in_the_middle_leaves_the_rest_and_can_go_on(
        self, window: PlanWindow, home: Path, step: _StepByStep
    ) -> None:
        downloads = pictures(home, 4)
        before = shown(window, downloads)
        select_all(window)
        press(window, Qt.Key.Key_A)
        step.go_on()
        until(lambda: step.at == "001.png")
        press(window, Qt.Key.Key_S)
        until(lambda: window.status.text() == "Stopping after the current file…")
        step.go_on()
        until(lambda: not window.busy)
        assert "Moved 2 of 4 files. Stopped. Left as before: 2." in window.status.text()
        assert table(window)[2:] == before[2:]
        assert history() == {"applied": 2}
        assert window.cancel.isHidden()
        assert window.approve.text() == "&Approve 2"
        press(window, Qt.Key.Key_A)
        step.go_on(2)
        until(lambda: "Moved 2 of 2 files." in window.status.text())

    def test_closing_in_the_middle_finishes_the_current_file_only(
        self, window: PlanWindow, home: Path, step: _StepByStep
    ) -> None:
        downloads = pictures(home, 4)
        shown(window, downloads)
        select_all(window)
        press(window, Qt.Key.Key_A)
        step.go_on()
        until(lambda: step.at == "001.png")
        window.close()
        assert not window.isVisible()
        assert not window.wait(50)
        step.go_on(4)
        assert window.wait(int(PATIENCE * 1000))
        assert sorted(path.name for path in downloads.iterdir()) == ["002.png", "003.png"]
        assert history() == {"applied": 2}

    def test_it_is_about_what_was_selected_when_it_was_pressed(
        self, window: PlanWindow, home: Path, step: _StepByStep
    ) -> None:
        """Neither the selection nor a file that arrives meanwhile changes what is done."""
        downloads = pictures(home, 5)
        shown(window, downloads)
        window.table.setFocus()
        QTest.keyClick(window.table, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
        press(window, Qt.Key.Key_A)
        select_all(window)  # before Qt clicks it, and again while it works
        until(lambda: step.at == "000.png")
        (downloads / "0005.png").write_text("later", encoding="utf-8")
        click_row(window, 4)
        press(window, Qt.Key.Key_A)
        window.show_plan(downloads)
        step.go_on(5)
        until(lambda: not window.busy)
        assert "Moved 2 of 2 files." in window.status.text()
        left = sorted(path.name for path in downloads.iterdir())
        assert left == ["0005.png", "002.png", "003.png", "004.png"]
        # The selection is still where the person put it.
        assert [index.row() for index in window.table.selectionModel().selectedRows()] == [4]

    def test_a_button_pressed_before_a_new_plan_does_nothing(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = pictures(home, 3)
        shown(window, downloads)
        select_all(window)
        press(window, Qt.Key.Key_A)
        window.show_plan(downloads)
        until(lambda: not window.busy)
        QTest.qWait(300)
        assert not window.busy
        assert history() == {}

    def test_a_mistake_in_ordo_says_what_was_done_before_it(
        self,
        window: PlanWindow,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        def broken(row: plan.PlanRow, **kwargs: Any) -> Any:
            if row.name == "001.png":
                raise ValueError("invented")
            return settle(row, **kwargs)

        monkeypatch.setattr(group_module, "settle", broken)
        shown(window, pictures(home, 3))
        select_all(window)
        press(window, Qt.Key.Key_A)
        until(lambda: "went wrong" in window.status.text() and not window.busy)
        assert "ValueError: invented" in capfd.readouterr().err
        assert "Moved 1 of 3 files. Not finished: 1." in window.status.text()
        assert "Left as before: 1." in window.status.text()
        assert window.approve.isEnabled()


def warn_about(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    monkeypatch.setattr(
        plan,
        "_warning",
        lambda _, operation, *__: "Look first." if operation.source_path.name in names else "",
    )


def selected(window: PlanWindow) -> list[str]:
    return [window.model.rows[number].name for number in selected_rows(window.table)]


class TestSelectAll:
    def test_it_selects_what_can_be_approved_together_and_says_what_it_left(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        warn_about(monkeypatch, "001.png")
        downloads = pictures(home, 6)
        (downloads / "locked.qwerty").write_text("x", encoding="utf-8")
        shown(window, downloads)
        answer(window, "003.png", Qt.Key.Key_R)
        answer(window, "004.png", Qt.Key.Key_A)
        window.table.clearSelection()

        QTest.mouseClick(window.select_all, Qt.MouseButton.LeftButton)

        assert selected(window) == ["000.png", "002.png", "005.png", "locked.qwerty"]
        assert window.status.text() == (
            "Selected 4 of the 7 files in the list. Left out of Approve: 1 with a warning and "
            "1 that you rejected. Answer one at a time. Nothing to approve: 1."
        )
        assert window.approve.text() == "&Approve 4"
        assert history() == {"applied": 1, "rejected": 1}, "selecting answers nothing"

        press(window, Qt.Key.Key_A)
        until(lambda: "Moved 4 of 4 files." in window.status.text())
        assert sorted(path.name for path in downloads.iterdir()) == ["001.png", "003.png"]

    def test_with_the_keyboard(self, window: PlanWindow, home: Path) -> None:
        shown(window, pictures(home, 3))
        window.table.setFocus()
        for button in (window.approve, window.reject, window.select_all):
            focused = window.focusWidget()
            assert focused is not None
            QTest.keyClick(focused, Qt.Key.Key_Tab)
            assert window.focusWidget() is button
        QTest.keyClick(window.select_all, Qt.Key.Key_Space)
        assert window.approve.text() == "&Approve 3"
        assert window.focusWidget() is window.table

        QTest.keyClick(window.table, Qt.Key.Key_Down)
        assert window.approve.text() == "&Approve"
        press(window, Qt.Key.Key_L)
        until(lambda: window.approve.text() == "&Approve 3")

    def test_there_is_nothing_to_select(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert not window.select_all.isEnabled(), "without a plan"
        warn_about(monkeypatch, "000.png", "001.png")
        shown(window, pictures(home, 2))
        assert selected(window) == ["000.png"]
        window.select_all.click()
        assert selected(window) == ["000.png"], "as it was"
        assert window.status.text() == (
            "Nothing was selected: no move here can be approved together with others. "
            "Left out of Approve: 2 with a warning. Answer one at a time."
        )

    def test_files_that_are_not_in_the_list_yet_are_not_passed_over_in_silence(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        slow = _SlowFiles(monkeypatch)
        window.show_plan(pictures(home, 4))
        until(slow.reading.is_set)
        assert not window.select_all.isEnabled()
        press(window, Qt.Key.Key_L)
        press(window, Qt.Key.Key_C)
        until(lambda: window.status.text() == "Stopping after the current file…")
        slow.go_on.set()
        until(lambda: not window.busy)
        assert window.model.rowCount() == 1
        window.select_all.click()
        assert window.status.text() == (
            "Selected 1 of the 1 files in the list. "
            "The plan is not complete, so the folder may have more files than this list."
        )
        shown(window, home / "Downloads")
        window.select_all.click()
        assert window.status.text() == "Selected 4 of the 4 files in the list."

    def test_the_ones_out_of_sight_are_pointed_out(self, window: PlanWindow, home: Path) -> None:
        shown(window, pictures(home, 60))
        window.select_all.click()
        assert window.status.text() == (
            "Selected 60 of the 60 files in the list. Scroll to see them all."
        )
        assert len(selected(window)) == 60


class TestTheConfiguredFolder:
    @staticmethod
    def configure(home: Path, *folders: str, off: str = "") -> None:
        config = home / ".config" / "ordo" / "config.toml"
        head, _, rest = config.read_text(encoding="utf-8").partition("[[watch]]")
        _, _, rest = rest.partition("\n[[")
        watched = "\n".join(
            f'[[watch]]\npath = "{folder}"\nenabled = {str(folder != off).lower()}\n'
            for folder in folders
        )
        config.write_text(f"{head}{watched}\n[[{rest}", encoding="utf-8")

    @pytest.fixture
    def gui(
        self, qt: QApplication, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> Callable[[Callable[[PlanWindow], None]], None]:
        """Run `ordo gui`, and hand its window over once it is on the screen."""

        def run(then: Callable[[PlanWindow], None]) -> None:
            problems: list[BaseException] = []

            class Shown(PlanWindow):
                def showEvent(self, event: Any) -> None:  # noqa: N802
                    super().showEvent(event)
                    QTimer.singleShot(50, self.look)

                def look(self) -> None:
                    try:
                        then(self)
                    except BaseException as exc:
                        problems.append(exc)
                    self.close()

            monkeypatch.setattr(window_module, "PlanWindow", Shown)
            monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
            monkeypatch.setattr(window_module, "create_application", lambda _platform: qt)
            invoke("gui")
            if problems:
                raise problems[0]

        return run

    def test_one_is_opened_with_its_plan_and_nothing_is_moved(self, gui: Any, home: Path) -> None:
        downloads = invented(home)
        edit_config(home, ('mode = "shadow"', 'mode = "auto"'))
        before = tree(downloads), tree(home / "Documents")

        def look(window: PlanWindow) -> None:
            until(lambda: window.model.rowCount() == 6 and not window.busy)
            assert window.folder.text() == "~/Downloads"
            assert "Nothing was moved." in window.status.text()
            assert window.focusWidget() is window.table

        gui(look)

        assert (tree(downloads), tree(home / "Documents")) == before
        assert history() == {}

    def test_several_are_two_keys_away(self, gui: Any, home: Path) -> None:
        pictures(home, 2)
        (home / "Tom & Ana").mkdir()
        (home / "Off").mkdir()
        self.configure(home, "~/Downloads", "~/Tom & Ana", "~/Off", "~/Downloads", off="~/Off")

        def look(window: PlanWindow) -> None:
            assert not window.busy
            assert window.folder.text() == ""
            assert "Choose one of your 2 configured folders" in window.status.text()
            assert window.focusWidget() is window.configured
            menu = window.configured.menu()
            names = [action.text() for action in menu.actions()]
            assert names == ["~/Downloads", "~/Tom && Ana"]

            def choose() -> None:
                QTest.keyClick(menu, Qt.Key.Key_Down)
                QTest.keyClick(menu, Qt.Key.Key_Return)

            QTimer.singleShot(200, choose)
            QTest.keyClick(window.configured, Qt.Key.Key_Space)  # returns once it is closed
            until(lambda: not window.busy and window.folder.text() != "")
            assert window.folder.text() == "~/Downloads"
            assert window.model.rowCount() == 2

        gui(look)
        assert len(list((home / "Downloads").iterdir())) == 2

    def test_there_may_be_none(self, gui: Any, home: Path) -> None:
        config = home / ".config" / "ordo" / "config.toml"
        self.configure(home, "~/Downloads", off="~/Downloads")

        def look(window: PlanWindow) -> None:
            assert not window.busy
            assert window.configured.isHidden()
            assert window.status.text().startswith("Choose a folder to see")

        gui(look)
        assert "enabled = false" in config.read_text(encoding="utf-8")

    def test_one_that_is_not_there_is_explained_and_can_be_tried_again(
        self, gui: Any, home: Path
    ) -> None:
        """As with a disk that is not connected."""
        self.configure(home, "~/disk/Inbox")

        def look(window: PlanWindow) -> None:
            until(lambda: "cannot read" in window.status.text())
            assert window.isVisible()
            assert window.status.text() == (
                "cannot read ~/disk/Inbox: No such file or directory. If it is on a disk that "
                "is not connected, connect it and choose the folder again."
            )
            (home / "disk" / "Inbox").mkdir(parents=True)
            (home / "disk" / "Inbox" / "a.png").write_text("a", encoding="utf-8")
            (again,) = window.configured.menu().actions()
            again.trigger()
            until(lambda: window.model.rowCount() == 1 and not window.busy)

        gui(look)

    @pytest.mark.skipif(os.getuid() == 0, reason="root reads everything")
    @pytest.mark.parametrize("closed", ["Downloads", "."])
    def test_one_that_may_not_be_read_is_explained(self, gui: Any, home: Path, closed: str) -> None:
        (home / "outer" / "Downloads").mkdir(parents=True)
        self.configure(home, "~/outer/Downloads")

        def look(window: PlanWindow) -> None:
            until(lambda: "cannot read" in window.status.text())
            assert window.status.text() == "cannot read ~/outer/Downloads: Permission denied"
            assert window.choose.isEnabled()

        (home / "outer" / closed).chmod(0)
        try:
            gui(look)
        finally:
            (home / "outer" / closed).chmod(0o700)

    def test_the_window_comes_before_the_plan_and_answers_meanwhile(
        self, gui: Any, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """However long the folder takes."""
        slow = _SlowFiles(monkeypatch)
        pictures(home, 50)

        def look(window: PlanWindow) -> None:
            assert window.isVisible()
            until(slow.reading.is_set)
            assert "0 of 50" in window.status.text()
            press(window, Qt.Key.Key_C)
            until(lambda: window.status.text() == "Stopping after the current file…")
            slow.go_on.set()
            until(lambda: not window.busy)
            assert "Cancelled" in window.status.text()

        try:
            gui(look)
        finally:
            slow.go_on.set()
        assert slow.files == 1

    def test_nothing_starts_in_a_window_that_was_closed(
        self, window: PlanWindow, home: Path
    ) -> None:
        window.close()
        window.open_configured()
        assert not window.busy


def scanned(home: Path, *names: str) -> Path:
    """A folder whose files were moved by `ordo scan --apply`, the last one last."""
    edit_config(home, ('mode = "shadow"', 'mode = "auto"'))
    for name in names:
        (home / "Downloads" / name).write_text(name, encoding="utf-8")
        invoke("scan", "--apply", str(home / "Downloads"))
        assert not (home / "Downloads" / name).exists()
    return home / "Downloads"


def past(window: PlanWindow) -> list[tuple[str, str]]:
    """Open the history: the file and the state of every row."""
    QTest.keyClick(window, Qt.Key.Key_H, Qt.KeyboardModifier.AltModifier)
    until(lambda: not window.history.isHidden() and not window.busy)
    return listed(window)


def listed(window: PlanWindow) -> list[tuple[str, str]]:
    return [(row.name, row.state) for row in window.history.model.rows]


def undo_first(window: PlanWindow) -> str:
    """Undo the newest move, and return what the window says about it."""
    window.history.table.selectRow(0)
    QTest.mouseClick(window.history.undo, Qt.MouseButton.LeftButton)
    until(lambda: not window.busy)
    said: str = window.status.text()
    return said


class _SlowUndo:
    """`undo`, waiting to be let go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.started = threading.Event()
        self.go_on = threading.Event()
        self.calls = 0
        monkeypatch.setattr(window_module, "undo", self)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        self.started.set()
        assert self.go_on.wait(PATIENCE)
        return history_module.undo(*args, **kwargs)


class TestTheHistory:
    @pytest.fixture
    def slow(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[_SlowUndo]:
        slow = _SlowUndo(monkeypatch)
        yield slow
        slow.go_on.set()

    def test_a_move_approved_here_is_undone_here(self, window: PlanWindow, home: Path) -> None:
        downloads = invented(home)
        before = tree(downloads)["setup.deb"]
        shown(window, downloads)
        answer(window, "setup.deb", Qt.Key.Key_A)
        assert "select number 1 in History and press Undo." in window.status.text()
        assert not (downloads / "setup.deb").exists()

        assert past(window) == [("setup.deb", "moved")]
        assert window.history.hint.text() == "Undo puts this file back in ~/Downloads."
        assert undo_first(window) == "Put setup.deb back in ~/Downloads."

        assert tree(downloads)["setup.deb"] == before
        assert history() == {"undone": 1}
        assert listed(window) == [("setup.deb", "undone")]
        assert window.history.hint.text() == "This was already undone."
        assert not window.history.undo.isEnabled()
        QTest.mouseClick(window.switch, Qt.MouseButton.LeftButton)
        assert window.history.isHidden()
        assert window.table.isVisible()
        assert "Choose the folder again for a new plan." in window.status.text()

    def test_what_the_terminal_did_newest_first(self, window: PlanWindow, home: Path) -> None:
        downloads = scanned(home, "a.png", "b.png")

        assert past(window) == [("b.png", "moved"), ("a.png", "moved")]
        assert window.status.text() == (
            "2 operation(s) in the history, the newest first. "
            "Undo puts the files of the selected ones back, if there is a way. "
            "Select several with Shift or Ctrl."
        )
        assert undo_first(window) == "Put b.png back in ~/Downloads."

        assert (downloads / "b.png").read_text(encoding="utf-8") == "b.png"
        assert not (downloads / "a.png").exists()
        assert history() == {"applied": 1, "undone": 1}

    def test_the_same_file_that_went_to_the_trash(self, window: PlanWindow, home: Path) -> None:
        downloads = scanned(home, "a.png")
        (downloads / "a.png").write_text("a.png", encoding="utf-8")
        shown(window, downloads)
        answer(window, "a.png", Qt.Key.Key_A)
        assert not (downloads / "a.png").exists()

        past(window)
        assert "went to the trash" in window.history.hint.text()
        assert undo_first(window) == "Put a.png back in ~/Downloads."

        assert (downloads / "a.png").read_text(encoding="utf-8") == "a.png"

    def test_a_row_without_a_way_back_says_why(self, window: PlanWindow, home: Path) -> None:
        downloads = invented(home)
        shown(window, downloads)
        answer(window, "setup.deb", Qt.Key.Key_A)
        answer(window, "notes.qwerty", Qt.Key.Key_R)

        assert past(window) == [("notes.qwerty", "rejected"), ("setup.deb", "moved")]

        view = window.history
        assert not view.undo.isEnabled()
        assert view.hint.text() == "You rejected this move, so the file stayed where it was."
        assert view.undo.accessibleDescription() == view.hint.text()
        assert "State: rejected\n" in view.details.toPlainText()
        QTest.mouseClick(view.undo, Qt.MouseButton.LeftButton)
        QTest.keyClick(window, Qt.Key.Key_U, Qt.KeyboardModifier.AltModifier)
        assert not window.busy
        QTest.keyClick(view.table, Qt.Key.Key_Down)
        assert view.undo.isEnabled()

    def test_a_refusal_is_said_and_can_be_tried_again(self, window: PlanWindow, home: Path) -> None:
        scanned(home, "a.png")
        past(window)
        (there,) = (home / "Documents").rglob("*a.png")
        aside = there.rename(home / "aside")

        assert undo_first(window).startswith("a.png was not put back: ")

        assert listed(window) == [("a.png", "moved")]
        aside.rename(there)
        assert undo_first(window) == "Put a.png back in ~/Downloads."

    def test_nothing_there(self, window: PlanWindow, home: Path) -> None:
        state = AppContext().state_dir
        before = tree(home)
        assert not AppContext().journal_path.exists()

        assert past(window) == []

        assert window.status.text().startswith("The history is empty.")
        assert window.history.hint.text() == "Undo is off because no move is selected."
        assert not window.history.undo.isEnabled()
        assert tree(home) == before
        assert not (state / "journal.sqlite3").exists()
        QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        until(window.history.isHidden)
        assert "Choose a folder" in window.status.text()

    def test_a_long_one_says_that_it_goes_on(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(history_module, "LISTED", 1)
        scanned(home, "a.png", "b.png")

        assert past(window) == [("b.png", "moved")]

        assert window.status.text().startswith(
            "The newest 1 operations of the history. For an older one, use ordo history and "
            "ordo undo in the terminal."
        )

    def test_names_are_shown_as_plain_text(self, window: PlanWindow, home: Path) -> None:
        for name in TestNames.NAMES:
            (home / "Downloads" / name).write_text(name, encoding="utf-8")
        edit_config(home, ('mode = "shadow"', 'mode = "auto"'))
        invoke("scan", "--apply", str(home / "Downloads"))

        assert {name for name, _ in past(window)} == {
            "<b>bold<img src=x>.png",
            "line\\nbreak\\u2028and\\u2029more.png",
            "\\x1b[31mred.png",
            "\\u202egpj.png",
            "&amp;.png",
        }
        for label in window.findChildren(QLabel):
            assert label.textFormat() is Qt.TextFormat.PlainText
        for row in range(len(TestNames.NAMES)):
            window.history.table.selectRow(row)
            assert window.history.details.toPlainText().split("\n")[1].startswith("File: ")

    def test_another_program_has_it(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads = scanned(home, "a.png")
        past(window)
        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        other = sqlite3.connect(AppContext().journal_path, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            assert undo_first(window) == (
                "a.png was not put back: another program is using the history of ordo. "
                "Nothing was changed. Try again in a moment."
            )
            assert not (downloads / "a.png").exists()
            other.execute("ROLLBACK")
        finally:
            other.close()
        assert undo_first(window) == "Put a.png back in ~/Downloads."

    def test_a_mistake_in_ordo_does_not_leave_the_window_waiting(
        self,
        window: PlanWindow,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        def broken(*_args: object, **_kwargs: object) -> None:
            raise ZeroDivisionError

        scanned(home, "a.png")
        past(window)
        monkeypatch.setattr(window_module, "undo", broken)
        assert "Something went wrong inside ordo" in undo_first(window)
        assert "ZeroDivisionError" in capfd.readouterr().err
        assert window.history.undo.isEnabled()

    def test_two_clicks_undo_once_and_nothing_else_starts_meanwhile(
        self, window: PlanWindow, home: Path, slow: _SlowUndo
    ) -> None:
        scanned(home, "a.png", "b.png")
        (home / "Downloads" / "c.png").write_text("c.png", encoding="utf-8")
        shown(window, home / "Downloads")
        past(window)
        view = window.history
        QTest.mouseClick(view.undo, Qt.MouseButton.LeftButton)
        QTest.mouseClick(view.undo, Qt.MouseButton.LeftButton)
        until(slow.started.is_set)

        assert window.status.text() == "Putting b.png back…"
        assert view.hint.text() == "Undo is off until ordo is done with b.png."
        QTest.keyClick(view.table, Qt.Key.Key_Down)
        assert "File: a.png\n" in view.details.toPlainText()
        assert not view.undo.isEnabled()
        QTest.keyClick(window, Qt.Key.Key_U, Qt.KeyboardModifier.AltModifier)
        view.undo_asked.emit([1])
        # Neither a plan nor an answer can start.
        assert not window.switch.isEnabled()
        assert not window.choose.isEnabled()
        assert not window.approve.isEnabled()
        QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        QTest.keyClick(window, Qt.Key.Key_A, Qt.KeyboardModifier.AltModifier)
        window.approve.click()
        window.show_plan(home)
        assert not view.isHidden()
        slow.go_on.set()
        until(lambda: not window.busy)

        assert slow.calls == 1
        assert history() == {"applied": 1, "undone": 1}
        assert view.undo.isEnabled(), "for the row that is selected now"

    def test_undo_is_about_the_row_selected_when_it_was_pressed(
        self, window: PlanWindow, home: Path
    ) -> None:
        scanned(home, "a.png", "b.png")
        past(window)
        QTest.keyClick(window, Qt.Key.Key_U, Qt.KeyboardModifier.AltModifier)
        QTest.keyClick(window.history.table, Qt.Key.Key_Down)
        until(lambda: "Put " in window.status.text() and not window.busy)
        assert listed(window) == [("b.png", "undone"), ("a.png", "moved")]

    def test_there_is_no_undo_while_a_move_is_approved(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        slow = _SlowMove(monkeypatch)
        shown(window, invented(home))
        try:
            QTest.mouseClick(window.approve, Qt.MouseButton.LeftButton)
            until(slow.started.is_set)
            assert not window.switch.isEnabled()
            QTest.keyClick(window, Qt.Key.Key_H, Qt.KeyboardModifier.AltModifier)
            window.show_history()
            assert window.history.isHidden()
        finally:
            slow.go_on.set()
        until(lambda: not window.busy)
        assert window.switch.isEnabled()

    def test_undo_is_off_when_the_history_opens_just_before_a_move_starts(
        self, window: PlanWindow, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """With its Alt key, Qt clicks Approve a moment after pressing it."""
        downloads = scanned(home, "a.png")
        (downloads / "b.png").write_text("b", encoding="utf-8")
        shown(window, downloads)
        slow = _SlowMove(monkeypatch)
        view = window.history
        try:
            window.approve.pressed.emit()
            past(window)
            assert view.undo.isEnabled()
            window.approve.clicked.emit()
            until(slow.started.is_set)
            assert not view.undo.isEnabled()
            assert view.hint.text() == "Undo is off until ordo is done with b.png."
            assert view.undo.accessibleDescription() == view.hint.text()
        finally:
            slow.go_on.set()
        until(lambda: not window.busy)
        assert view.undo.isEnabled()
        assert not (downloads / "b.png").exists()

    def test_closing_hides_it_at_once_and_the_undo_is_finished(
        self, window: PlanWindow, home: Path, slow: _SlowUndo
    ) -> None:
        downloads = scanned(home, "a.png")
        past(window)
        QTest.mouseClick(window.history.undo, Qt.MouseButton.LeftButton)
        until(slow.started.is_set)
        window.close()
        assert not window.isVisible()
        assert not window.wait(50)
        slow.go_on.set()

        assert window.wait(int(PATIENCE * 1000))
        assert (downloads / "a.png").exists()
        assert history() == {"undone": 1}

    def test_the_keyboard_is_enough(self, window: PlanWindow, home: Path) -> None:
        downloads = scanned(home, "a.png", "b.png")
        past(window)
        view = window.history
        assert window.focusWidget() is view.table
        QTest.keyClick(view.table, Qt.Key.Key_Down)
        QTest.keyClick(view.table, Qt.Key.Key_Tab)
        assert window.focusWidget() is view.undo
        QTest.keyClick(view.undo, Qt.Key.Key_Space)
        until(lambda: not window.busy)
        assert (downloads / "a.png").exists()
        assert window.focusWidget() is view.table

        QTest.keyClick(view.table, Qt.Key.Key_Up)
        visited = []
        for _ in range(14):
            current = window.focusWidget()
            assert current is not None
            visited.append(current)
            QTest.keyClick(current, Qt.Key.Key_Tab)
        assert {
            view.table,
            view.undo,
            view.hint,
            view.details,
            window.choose,
            window.configured,
            window.folder,
            window.switch,
            window.status,
        } == set(visited)

        QTest.keyClick(window, Qt.Key.Key_U, Qt.KeyboardModifier.AltModifier)
        until(lambda: (downloads / "b.png").exists() and not window.busy)
        QTest.keyClick(window, Qt.Key.Key_P, Qt.KeyboardModifier.AltModifier)
        until(view.isHidden)


class _UndoByStep:
    """`undo` for a group, which waits to be let go before each file."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = ""
        self._go_on = threading.Semaphore(0)
        monkeypatch.setattr(group_module, "undo", self)

    def __call__(self, row: history_module.HistoryRow, **kwargs: Any) -> Any:
        self.at = row.name
        assert self._go_on.acquire(timeout=PATIENCE)
        return history_module.undo(row, **kwargs)

    def go_on(self, files: int = 1) -> None:
        self._go_on.release(files)


class TestUndoingSeveral:
    @pytest.fixture
    def step(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[_UndoByStep]:
        step = _UndoByStep(monkeypatch)
        yield step
        step.go_on(1000)

    @staticmethod
    def all_of(window: PlanWindow) -> None:
        window.history.table.setFocus()
        QTest.keyClick(window.history.table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)

    def test_with_the_keyboard_alone(self, window: PlanWindow, home: Path) -> None:
        downloads = scanned(home, "a.png", "b.png", "c.png")
        shown(window, downloads)
        past(window)
        view = window.history
        QTest.keyClick(view.table, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
        assert view.undo.text() == "&Undo 2"
        assert view.hint.text() == "Undo puts 2 files back, the last one that moved first."
        assert view.undo.accessibleDescription() == view.hint.text()
        assert view.details.toPlainText() == "2 lines selected."
        press(window, Qt.Key.Key_U)
        until(lambda: "Put back 2 of 2 files." in window.status.text())
        assert view.details.toPlainText() == (
            "Put back:\n  Put c.png back in ~/Downloads.\n  Put b.png back in ~/Downloads."
        )
        assert listed(window) == [("c.png", "undone"), ("b.png", "undone"), ("a.png", "moved")]
        assert sorted(path.name for path in downloads.iterdir()) == ["b.png", "c.png"]
        assert history() == {"applied": 1, "undone": 2}
        assert not view.undo.isEnabled()
        assert window.focusWidget() is view.table
        assert window.cancel.isHidden()

    def test_one_that_cannot_go_back_stays_with_its_reason(
        self, window: PlanWindow, home: Path
    ) -> None:
        downloads = scanned(home, "a.png", "b.png", "c.png")
        shown(window, pictures(home, 1))
        answer(window, "000.png", Qt.Key.Key_R)
        (filed,) = (home / "Documents").rglob("*b.png")
        filed.write_text("changed since", encoding="utf-8")

        past(window)
        self.all_of(window)
        view = window.history
        assert view.undo.text() == "&Undo 3"
        assert "Nothing to undo: 1." in view.hint.text()
        press(window, Qt.Key.Key_U)
        until(lambda: "Put back 2 of 3 files. Not put back: 1." in window.status.text())

        said = view.details.toPlainText()
        assert "Not put back:\n  b.png: " in said
        assert "has changed since ordo moved it" in said
        assert "Nothing to undo:\n  000.png: You rejected this move" in said
        assert filed.read_text(encoding="utf-8") == "changed since"
        assert {path.name for path in downloads.iterdir()} == {"000.png", "a.png", "c.png"}
        assert listed(window)[2] == ("b.png", "moved")
        view.table.selectRow(2)
        assert "Not undone: " in view.details.toPlainText()
        assert view.undo.isEnabled(), "it can be tried again"

    def test_a_stop_in_the_middle_leaves_the_rest(
        self, window: PlanWindow, home: Path, step: _UndoByStep
    ) -> None:
        scanned(home, "a.png", "b.png", "c.png", "d.png")
        past(window)
        self.all_of(window)
        press(window, Qt.Key.Key_U)
        until(lambda: window.status.text() == "Putting back 1 of 4: d.png…")
        assert window.cancel.isVisible()
        assert window.cancel.text() == "&Stop"
        assert not window.history.undo.isEnabled()
        assert "Stop finishes the current one" in window.history.hint.text()
        assert not window.switch.isEnabled()
        press(window, Qt.Key.Key_U)
        window.history.undo_asked.emit([0, 1])
        step.go_on()
        until(lambda: step.at == "c.png")
        press(window, Qt.Key.Key_S)
        until(lambda: window.status.text() == "Stopping after the current file…")
        step.go_on()
        until(lambda: not window.busy)
        assert "Put back 2 of 4 files. Stopped. Left as before: 2." in window.status.text()
        assert history() == {"applied": 2, "undone": 2}
        assert window.history.undo.text() == "&Undo 2"
        press(window, Qt.Key.Key_U)
        step.go_on(2)
        until(lambda: "Put back 2 of 2 files." in window.status.text())

    def test_closing_in_the_middle_finishes_the_current_file_only(
        self, window: PlanWindow, home: Path, step: _UndoByStep
    ) -> None:
        downloads = scanned(home, "a.png", "b.png", "c.png")
        past(window)
        self.all_of(window)
        press(window, Qt.Key.Key_U)
        step.go_on()
        until(lambda: step.at == "b.png")
        window.close()
        assert not window.isVisible()
        assert not window.wait(50)
        step.go_on(3)
        assert window.wait(int(PATIENCE * 1000))
        assert sorted(path.name for path in downloads.iterdir()) == ["b.png", "c.png"]
        assert history() == {"applied": 1, "undone": 2}

    def test_a_mistake_in_ordo_says_what_was_done_before_it(
        self,
        window: PlanWindow,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        def broken(row: history_module.HistoryRow, **kwargs: Any) -> Any:
            if row.name == "b.png":
                raise ValueError("invented")
            return history_module.undo(row, **kwargs)

        monkeypatch.setattr(group_module, "undo", broken)
        scanned(home, "a.png", "b.png", "c.png")
        past(window)
        self.all_of(window)
        press(window, Qt.Key.Key_U)
        until(lambda: "went wrong" in window.status.text() and not window.busy)
        assert "ValueError: invented" in capfd.readouterr().err
        assert "Put back 1 of 3 files. Not finished: 1." in window.status.text()
        assert "Left as before: 1." in window.status.text()


class TestTheKeyboard:
    def test_it_is_enough_for_everything(self, window: PlanWindow, home: Path) -> None:
        downloads = invented(home)

        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)
        field = dialog.focusWidget()
        assert field is not None
        QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(field, str(downloads))
        QTest.keyClick(field, Qt.Key.Key_Return)
        until(lambda: window.model.rowCount() > 0 and not window.busy)

        # The list has the focus as soon as there is something in it.
        rows = table(window)
        assert window.focusWidget() is window.table
        assert window.details.toPlainText().startswith(f"File: {rows[0][0]}\n")
        for number in range(1, len(rows)):
            QTest.keyClick(window.table, Qt.Key.Key_Down)
            assert window.details.toPlainText().startswith(f"File: {rows[number][0]}\n")

        # From the list, Tab leads to the buttons, and Space presses them.
        window.table.selectRow(0)
        QTest.keyClick(window.table, Qt.Key.Key_Tab)
        assert window.focusWidget() is window.approve
        QTest.keyClick(window.approve, Qt.Key.Key_Space)
        until(lambda: not window.busy)
        assert table(window)[0][3] == "moved"
        assert window.focusWidget() is window.table

        # And Tab goes through all of the window, and out of the list and the text.
        window.table.selectRow(1)
        visited = []
        for _ in range(14):
            current = window.focusWidget()
            assert current is not None
            visited.append(current)
            QTest.keyClick(current, Qt.Key.Key_Tab)
        assert {
            window.table,
            window.approve,
            window.reject,
            window.select_all,
            window.hint,
            window.details,
            window.choose,
            window.configured,
            window.folder,
            window.switch,
            window.status,
        } == set(visited)

    def test_the_folder_that_was_typed_is_the_one_that_counts(
        self, window: PlanWindow, home: Path
    ) -> None:
        """The dialog may still have a folder selected that is on the way to it."""
        downloads = invented(home)
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)

        dialog.filesSelected.emit([str(home), str(downloads)])
        dialog.reject()

        until(lambda: window.model.rowCount() > 0 and not window.busy)
        assert window.folder.text() == "~/Downloads"

    def test_a_typed_path_that_goes_up_opens_the_folder_above(
        self, window: PlanWindow, home: Path
    ) -> None:
        inside = invented(home) / "a folder" / "another"
        inside.mkdir()
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)
        field = dialog.focusWidget()
        assert field is not None

        QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClicks(field, f"{inside}/../..")
        QTest.keyClick(field, Qt.Key.Key_Return)

        until(lambda: bool(window.folder.text()) and not window.busy)
        assert window.folder.text() == "~/Downloads"

    def test_the_dialog_can_be_left_without_a_folder(self, window: PlanWindow) -> None:
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)

        QTest.keyClick(dialog, Qt.Key.Key_Escape)

        until(lambda: not window.findChildren(QFileDialog))
        assert not window.busy
        assert window.folder.text() == ""

    @pytest.fixture
    def closed(self, home: Path) -> Iterator[Path]:
        """The folder above the configured one may not be looked at."""
        folder = home / "closed"
        (folder / "Downloads").mkdir(parents=True)
        edit_config(home, ('path = "~/Downloads"', 'path = "~/closed/Downloads"'))
        folder.chmod(0)
        yield folder
        folder.chmod(0o700)

    def test_it_opens_when_a_watched_folder_may_not_be_looked_at(
        self, closed: Path, window: PlanWindow, home: Path
    ) -> None:
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)
        assert dialog.directory().absolutePath() == str(home)
        dialog.reject()


#: Opens the window as `ordo gui` does.  `{first}` runs once `{window}` is on the screen.
PROGRAM = """
import sys, time
from pathlib import Path
from PySide6.QtCore import QTimer
from ordo.cli.main import main
from ordo.gui import plan, window

def first(shown):
    {first}

show = window.{window}.show
def show_and_say_so(self):
    show(self)
    QTimer.singleShot(0, lambda: first(self))
window.{window}.show = show_and_say_so
sys.argv = ["ordo", "gui"]
main()
"""


def opened(first: str, window: str = "PlanWindow") -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", PROGRAM.format(first=first, window=window)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


@contextmanager
def reading_messages(qt: QApplication) -> Iterator[list[tuple[str, str]]]:
    """Close every message box that opens meanwhile, and keep what it said."""
    texts: list[tuple[str, str]] = []
    formats: list[Qt.TextFormat] = []

    def read_and_close() -> None:
        for box in qt.topLevelWidgets():
            if isinstance(box, QMessageBox) and box.isVisible():
                texts.append((box.text(), box.informativeText()))
                formats.append(box.textFormat())
                box.close()

    timer = QTimer()
    timer.timeout.connect(read_and_close)
    timer.start(20)
    try:
        yield texts
    finally:
        timer.stop()
    # Here, because an assertion inside the timer would leave the box open for good.
    assert formats == [Qt.TextFormat.PlainText] * len(texts)


class TestOpenedFromTheMenu:
    """There is no terminal to read an error in, so a window shows it."""

    @staticmethod
    def said(qt: QApplication) -> tuple[str, str]:
        """Open it, and read the message that comes instead of the window."""
        with reading_messages(qt) as texts:
            result = CliRunner().invoke(app, ["gui", "--from-menu"])
        assert result.exit_code == 1
        assert isinstance(result.exception, OrdoError)  # which the terminal gets too
        (text,) = texts
        return text

    def test_with_a_configuration_that_is_not_valid(self, qt: QApplication, home: Path) -> None:
        edit_config(home, ('mode = "shadow"', 'mode = "<b>nope</b>"'))
        folder = invented(home)
        before = tree(folder)

        what, advice = self.said(qt)

        assert what == "ordo did not open, and no file was moved."
        assert "config.toml" in advice
        assert "mode" in advice
        assert tree(folder) == before

    def test_what_a_terminal_would_obey_is_spelled_out(self, qt: QApplication) -> None:
        with reading_messages(qt) as texts:
            window_module.show_problem("what", "a \x1b[31mred\x1b[0m name\nand a line")

        ((_, advice),) = texts
        assert "\x1b" not in advice
        assert "red" in advice
        assert advice.endswith("\nand a line")

    @pytest.mark.parametrize("shortcut", ["none", "ours", "theirs"])
    def test_the_desktop_is_told_the_name_of_a_shortcut_that_exists(
        self, home: Path, shortcut: str
    ) -> None:
        """It finds the icon by that name, and refuses one that it does not know."""
        if shortcut != "none":
            entry, _ = add_to_menu(Path("/bin/sh"), [])
            if shortcut == "theirs":
                entry.write_text("[Desktop Entry]", encoding="utf-8")
        name = "sys.modules['PySide6.QtGui'].QGuiApplication.desktopFileName()"
        with opened(f"print('name:', {name}, flush=True); shown.close()") as program:
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert (f"name: {APP_ID}\n" in out) == (shortcut == "ours"), out + err
        assert "name: " in out


class TestTheProgram:
    def test_it_ends_when_the_window_is_closed(self, home: Path) -> None:
        with opened("shown.close()") as program:
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert "Traceback" not in err

    def test_ctrl_c_in_the_terminal_closes_it(self, home: Path) -> None:
        with opened('print("ready", flush=True)') as program:
            assert program.stdout is not None
            assert program.stdout.readline() == "ready\n"
            program.send_signal(signal.SIGINT)
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert "Traceback" not in err

    @pytest.mark.parametrize("apart", [0.0, 0.3, 2.0])
    def test_a_second_ctrl_c_stops_at_once(self, home: Path, apart: float) -> None:
        """Before and after the message about the file, and with no traceback."""
        invented(home)
        first = (
            'plan.plan_file = lambda path, **_: (print("ready", flush=True), time.sleep(20)); '
            'shown.show_plan(Path.home() / "Downloads")'
        )
        with opened(first) as program:
            assert program.stdout is not None
            assert program.stdout.readline() == "ready\n"
            started = time.monotonic()
            program.send_signal(signal.SIGINT)
            time.sleep(apart)
            # Two that arrive together count as one, so press until it is over.
            while program.poll() is None and time.monotonic() - started < 15:
                program.send_signal(signal.SIGINT)
                time.sleep(0.2)
            out, err = program.communicate(timeout=60)
        assert program.returncode == -signal.SIGINT, out + err
        assert "Traceback" not in err
        assert "QThread" not in err

    def test_closing_in_the_middle_waits_for_the_file_and_says_so(self, home: Path) -> None:
        invented(home)
        first = (
            "plan.plan_file = lambda path, **_: (time.sleep(2.5), "
            'plan.SkipReason("ignored", ""))[1]; '
            'shown.show_plan(Path.home() / "Downloads"); '
            "QTimer.singleShot(300, shown.close)"
        )
        started = time.monotonic()
        with opened(first) as program:
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert "finishing the file it was reading" in out + err
        assert "Traceback" not in err
        # One file, and not the nine there are.
        assert time.monotonic() - started < 9 * 2.5

    def test_closing_in_the_middle_of_a_move_finishes_it_and_says_so(self, home: Path) -> None:
        downloads = invented(home)
        edit_config(home, ("stable_seconds = 5", "stable_seconds = 0"))
        first = """
    from ordo.pipeline import approval
    real = approval.apply_operation
    approval.apply_operation = lambda *a, **k: (time.sleep(2.5), real(*a, **k))[1]
    shown.show_plan(Path.home() / "Downloads")
    def approve():
        if shown.busy:
            return
        timer.stop()
        shown.table.selectRow([row.name for row in shown.model.rows].index("setup.deb"))
        shown.approve.click()
        QTimer.singleShot(300, shown.close)
    timer = QTimer(shown)
    timer.timeout.connect(approve)
    timer.start(20)
"""
        with opened(first) as program:
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert "Traceback" not in err
        assert "finishing the move" in out + err
        assert "Moved setup.deb to " in out
        assert not (downloads / "setup.deb").exists()
        assert history() == {"applied": 1}

    #: Approves four files together, and calls `{then}` in the middle of the second.
    GROUP = """
    from ordo.pipeline import approval
    real = approval.apply_operation
    calls = []
    def slow(record, **kwargs):
        calls.append(record)
        if len(calls) == 2:
            print("ready", flush=True)
            time.sleep(2.5)
        return real(record, **kwargs)
    approval.apply_operation = slow
    shown.show_plan(Path.home() / "Downloads")
    def approve():
        if shown.busy:
            return
        timer.stop()
        shown.table.selectAll()
        shown.approve.click()
    timer = QTimer(shown)
    timer.timeout.connect(approve)
    timer.start(20)
"""

    @pytest.mark.parametrize(
        "signals", [[signal.SIGINT], [signal.SIGINT, signal.SIGINT], [signal.SIGKILL]]
    )
    def test_a_signal_in_the_middle_of_a_group(
        self, home: Path, signals: list[signal.Signals]
    ) -> None:
        """Ctrl+C finishes the current file.  Any more leaves it to `ordo doctor`."""
        downloads = pictures(home, 4)
        before = {path.read_bytes() for path in downloads.iterdir()}
        edit_config(home, ("stable_seconds = 5", "stable_seconds = 0"))
        with opened(self.GROUP) as program:
            assert program.stdout is not None
            assert program.stdout.readline() == "ready\n"
            for one in signals:
                program.send_signal(one)
                time.sleep(0.5)
            out, err = program.communicate(timeout=60)
        assert "Traceback" not in err
        assert "QThread" not in err
        pictures_now = [path for path in home.rglob("*.png") if path.is_file()]
        assert {path.read_bytes() for path in pictures_now} == before
        assert len(pictures_now) == 4
        assert (downloads / "002.png").exists()
        assert (downloads / "003.png").exists()
        if signals == [signal.SIGINT]:
            assert program.returncode == 0, out + err
            assert "finishing the current file, and leaves the others" in out + err
            assert "Moved 2 of 4 files. Stopped. Left as before: 2." in out
            assert history() == {"applied": 2}
        else:
            assert program.returncode == -signals[-1], out + err
            assert (downloads / "001.png").exists()
            assert history() == {"applied": 1, "pending": 1}
            assert "1 interrupted operation(s): 0 completed, 1 rolled back" in invoke("doctor")
            assert history() == {"applied": 1, "failed": 1}
            assert "interrupted" not in invoke("doctor")

    def test_closing_in_the_middle_of_an_undo_finishes_it_and_says_so(self, home: Path) -> None:
        downloads = scanned(home, "a.png")
        first = """
    from ordo.gui import history
    real = history.undo_operation
    history.undo_operation = lambda *a, **k: (time.sleep(2.5), real(*a, **k))[1]
    shown.show_history()
    def undo():
        if shown.busy:
            return
        timer.stop()
        shown.history.undo.click()
        QTimer.singleShot(300, shown.close)
    timer = QTimer(shown)
    timer.timeout.connect(undo)
    timer.start(20)
"""
        with opened(first) as program:
            out, err = program.communicate(timeout=60)
        assert program.returncode == 0, out + err
        assert "Traceback" not in err
        assert "finishing the undo. After Ctrl+C, run ordo undo 1." in out + err
        assert "Put a.png back in ~/Downloads." in out
        assert (downloads / "a.png").exists()
        assert history() == {"undone": 1}

    #: Undoes three moves together, and is in the middle of the second when it is `ready`.
    UNDO_GROUP = """
    from ordo.gui import history
    real = history.undo_operation
    calls = []
    def slow(record, **kwargs):
        calls.append(record)
        if len(calls) == 2:
            print("ready", flush=True)
            time.sleep(2.5)
        return real(record, **kwargs)
    history.undo_operation = slow
    shown.show_history()
    def undo():
        if shown.busy:
            return
        timer.stop()
        shown.history.table.selectAll()
        shown.history.undo.click()
    timer = QTimer(shown)
    timer.timeout.connect(undo)
    timer.start(20)
"""

    @pytest.mark.parametrize("one", [signal.SIGINT, signal.SIGKILL])
    def test_a_signal_in_the_middle_of_undoing_several(
        self, home: Path, one: signal.Signals
    ) -> None:
        """The history says what happened, and what is left can be undone afterwards."""
        downloads = scanned(home, "a.png", "b.png", "c.png")
        with opened(self.UNDO_GROUP) as program:
            assert program.stdout is not None
            assert program.stdout.readline() == "ready\n"
            program.send_signal(one)
            out, err = program.communicate(timeout=60)
        assert "Traceback" not in err
        there = sorted(path.name for path in downloads.iterdir())
        if one == signal.SIGINT:
            assert program.returncode == 0, out + err
            assert "finishing the undo of the current file, and leaves the others" in out + err
            assert "After Ctrl+C, run ordo undo 2." in out + err
            assert "Put back 2 of 3 files. Stopped. Left as before: 1." in out
            assert "Put b.png back in ~/Downloads." in out
            assert there == ["b.png", "c.png"]
            assert history() == {"applied": 1, "undone": 2}
        else:
            assert there == ["c.png"]
            assert history() == {"applied": 2, "undone": 1}
        invoke("undo", "--since", "1h")
        assert sorted(path.name for path in downloads.iterdir()) == ["a.png", "b.png", "c.png"]
        assert history() == {"undone": 3}


@pytest.mark.skipif(os.geteuid() == 0, reason="no folder is closed to root")
class TestAFolderThatDoesNotLetGo:
    @pytest.fixture
    def closed(self, home: Path) -> Iterator[Path]:
        folder = pictures(home, 3)
        yield folder
        folder.chmod(0o700)

    def test_nothing_moves_until_it_does(
        self, window: PlanWindow, home: Path, closed: Path
    ) -> None:
        shown(window, closed)
        before = tree(closed)
        closed.chmod(0o500)

        assert answer(window, "000.png", Qt.Key.Key_A)[3] == "not moved"

        assert window.status.text() == (
            f"000.png was not moved: ordo cannot take this file out of the folder {closed}, "
            "because its permissions do not allow it"
        )
        assert tree(closed) == before
        assert not [path for path in (home / "Documents").rglob("*") if path.is_file()]
        assert "applied" not in history()

        closed.chmod(0o700)
        assert answer(window, "000.png", Qt.Key.Key_A)[3] == "moved"
        assert past(window)[0] == ("000.png", "moved")
        assert undo_first(window) == "Put 000.png back in ~/Downloads."
        assert tree(closed) == before

    def test_the_others_of_the_group_go_on(
        self, window: PlanWindow, home: Path, closed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """It closes for the second file only."""
        shown(window, closed)

        def closing_first(row: plan.PlanRow, **kwargs: Any) -> Any:
            closed.chmod(0o500 if row.name == "001.png" else 0o700)
            return settle(row, **kwargs)

        monkeypatch.setattr(group_module, "settle", closing_first)
        select_all(window)
        press(window, Qt.Key.Key_A)
        until(lambda: window.status.text().startswith("Moved 2 of 3 files. Not moved: 1."))

        assert f"001.png: ordo cannot take this file out of the folder {closed}, because" in (
            window.details.toPlainText()
        )
        assert [path.name for path in closed.iterdir()] == ["001.png"]

    def test_a_file_in_two_places_is_told_with_both_paths(
        self, window: PlanWindow, home: Path, closed: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shown(window, closed)
        source, real = closed / "000.png", Path.unlink

        def unlink(path: Path, missing_ok: bool = False) -> None:
            if path == source:
                raise OSError(errno.EIO, os.strerror(errno.EIO), str(path))
            real(path, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
        answer(window, "000.png", Qt.Key.Key_A)

        [there] = [path for path in (home / "Documents").rglob("*") if path.is_file()]
        assert window.status.text() == (
            f"000.png was not moved: the file is at {there}, but it is still at {source} too, "
            "which could not be removed: Input/output error"
        )
        assert there.read_bytes() == source.read_bytes()
