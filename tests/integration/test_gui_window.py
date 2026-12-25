"""The window of `ordo gui`, with a real Qt and no screen.

Skipped without the `gui` extra.  A Qt that is installed and does not load fails
instead, so that the job of CI that has it cannot skip these by accident.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip("PySide6.QtWidgets", exc_type=ModuleNotFoundError)

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QWidget

from ordo.cli.commands import organize
from ordo.cli.context import AppContext
from ordo.cli.main import app
from ordo.extract.probe import probe_file
from ordo.extract.runner import ExtractionOutcome
from ordo.gui import plan
from ordo.gui.window import PlanWindow, create_application
from ordo.journal.store import Journal

#: Nothing listens there, so a model that is on fails at once.
CLOSED = "http://127.0.0.1:1"

#: For something that takes milliseconds, on a computer that is busy.
PATIENCE = 30.0


@pytest.fixture(scope="session")
def qt() -> QApplication:
    # Whatever the environment says: no test may open a real window.
    return create_application("offscreen")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    invoke("init", "--yes")
    return root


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
        assert window.status.text() == "cannot read ~/gone: No such file or directory"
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
        assert not window.cancel.isEnabled()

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

        # And Tab goes through all of the window, and out of the list and the text.
        visited = []
        for _ in range(8):
            current = window.focusWidget()
            assert current is not None
            visited.append(current)
            QTest.keyClick(current, Qt.Key.Key_Tab)
        assert {window.table, window.details, window.choose, window.folder, window.status} <= set(
            visited
        )

    def test_the_dialog_can_be_left_without_a_folder(self, window: PlanWindow) -> None:
        QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
        until(lambda: bool(window.findChildren(QFileDialog)))
        dialog = window.findChildren(QFileDialog)[0]
        until(dialog.isVisible)

        QTest.keyClick(dialog, Qt.Key.Key_Escape)

        until(lambda: not window.findChildren(QFileDialog))
        assert not window.busy
        assert window.folder.text() == ""

    def test_it_opens_when_a_watched_folder_may_not_be_looked_at(
        self, window: PlanWindow, home: Path
    ) -> None:
        closed = home / "closed"
        (closed / "Downloads").mkdir(parents=True)
        edit_config(home, ('path = "~/Downloads"', 'path = "~/closed/Downloads"'))
        closed.chmod(0)
        try:
            QTest.keyClick(window, Qt.Key.Key_F, Qt.KeyboardModifier.AltModifier)
            until(lambda: bool(window.findChildren(QFileDialog)))
            dialog = window.findChildren(QFileDialog)[0]
            until(dialog.isVisible)
            assert dialog.directory().absolutePath() == str(home)
            dialog.reject()
        finally:
            closed.chmod(0o700)


#: Opens the window as `ordo gui` does.  `{first}` runs once it is on the screen.
PROGRAM = """
import sys, time
from pathlib import Path
from PySide6.QtCore import QTimer
from ordo.cli.main import main
from ordo.gui import plan, window

def first(shown):
    {first}

show = window.PlanWindow.show
def show_and_say_so(self):
    show(self)
    QTimer.singleShot(0, lambda: first(self))
window.PlanWindow.show = show_and_say_so
sys.argv = ["ordo", "gui"]
main()
"""


def opened(first: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", PROGRAM.format(first=first)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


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
